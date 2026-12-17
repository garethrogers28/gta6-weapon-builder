"""Read-only catalogue endpoints.

Every endpoint opens its own database connection and closes it before the
response is returned. Nothing here changes the catalogue.
"""

import logging
import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.connection import BACKEND_DIRECTORY, DEFAULT_DATABASE_PATH, open_connection
from app.metaforge import ModificationMetadata, SnapshotError, read_modification_metadata
from app.schemas.catalogue_api import (
    CategoryResponse,
    GameVersionResponse,
    PlatformResponse,
    WeaponDetail,
    WeaponSummary,
)
from app.services import catalogue
from app.services.evidence import ScopeRequest

router = APIRouter(prefix="/catalogue", tags=["catalogue"])
logger = logging.getLogger(__name__)
DEFAULT_METAFORGE_SNAPSHOT_PATH = BACKEND_DIRECTORY / "provider-cache" / "metaforge-gta6.json"


def get_database_path() -> Path:
    """Return the catalogue database path. Tests replace this to use a temporary database."""
    return DEFAULT_DATABASE_PATH


DatabasePath = Annotated[Path, Depends(get_database_path)]


def get_snapshot_path() -> Path:
    override = os.environ.get("METAFORGE_SNAPSHOT_PATH")
    return Path(override) if override else DEFAULT_METAFORGE_SNAPSHOT_PATH


# file_version is part of the cache key, so a snapshot replaced by a refresh
# is read again on the next request without restarting the backend.
@lru_cache(maxsize=1)
def load_modification_metadata(path: Path, file_version: tuple[int, int] | None) -> ModificationMetadata:
    try:
        return read_modification_metadata(path)
    except SnapshotError as error:
        if not isinstance(error.__cause__, FileNotFoundError):
            raise
        logger.warning(
            "MetaForge snapshot not found at %s. Imported attachments with unknown categories "
            "cannot be selected, and MetaForge modification notes are unavailable. "
            "Restore the snapshot, run 'python -m app.refresh_metaforge --force' "
            "or set METAFORGE_SNAPSHOT_PATH.",
            path,
        )
        return ModificationMetadata(categories={}, notes={})


def get_modification_metadata() -> ModificationMetadata:
    path = get_snapshot_path()
    try:
        stat = path.stat()
        # Size as well as time, in case a replacement keeps the same timestamp.
        file_version = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        file_version = None
    try:
        return load_modification_metadata(path, file_version)
    except SnapshotError as error:
        logger.error("Could not load MetaForge modification metadata: %s", error)
        raise HTTPException(status_code=503, detail="The configured MetaForge snapshot could not be loaded.") from error


VersionId = Annotated[int | None, Query(description="Only use evidence that applies to this game version.")]
PlatformId = Annotated[int | None, Query(description="Only use evidence that applies to this platform.")]


@contextmanager
def catalogue_connection(database_path: Path) -> Iterator[sqlite3.Connection]:
    """Open the catalogue for one request, and always close it afterwards."""
    try:
        connection = open_connection(database_path)
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail="The catalogue database has not been created. Run 'python -m app.db.initialise'.",
        )

    try:
        yield connection
    finally:
        connection.close()


@contextmanager
def catalogue_and_metadata(database_path: Path) -> Iterator[tuple[sqlite3.Connection, ModificationMetadata]]:
    """Open the catalogue and the MetaForge metadata as one consistent snapshot.

    A MetaForge refresh adds catalogue rows and replaces the snapshot file
    while holding SQLite's exclusive lock. This request reads both inside one
    read transaction, whose shared lock the refresh must wait for, so it sees
    either the old database and snapshot or the new ones, never a mixture.
    """
    with catalogue_connection(database_path) as connection:
        connection.execute("BEGIN")
        # The first read takes the shared lock, held until the connection closes.
        connection.execute("SELECT count(*) FROM sqlite_master").fetchone()
        yield connection, get_modification_metadata()


def build_scope_request(
    connection: sqlite3.Connection, version_id: int | None, platform_id: int | None
) -> ScopeRequest:
    """Check the requested version and platform exist and are verified."""
    if version_id is not None:
        verified_version_ids = [version.id for version in catalogue.list_game_versions(connection)]
        if version_id not in verified_version_ids:
            raise HTTPException(status_code=422, detail=f"No verified game version has id {version_id}.")

    if platform_id is not None:
        verified_platform_ids = [platform.id for platform in catalogue.list_platforms(connection)]
        if platform_id not in verified_platform_ids:
            raise HTTPException(status_code=422, detail=f"No verified platform has id {platform_id}.")

    return ScopeRequest(version_id=version_id, platform_id=platform_id)


@router.get("/versions")
def list_versions(database_path: DatabasePath) -> list[GameVersionResponse]:
    """List game versions whose labels are verified."""
    with catalogue_connection(database_path) as connection:
        return catalogue.list_game_versions(connection)


@router.get("/platforms")
def list_platforms(database_path: DatabasePath) -> list[PlatformResponse]:
    """List platforms whose names are verified."""
    with catalogue_connection(database_path) as connection:
        return catalogue.list_platforms(connection)


@router.get("/categories")
def list_categories(
    database_path: DatabasePath, version_id: VersionId = None, platform_id: PlatformId = None
) -> list[CategoryResponse]:
    """List categories whose labels are verified for the requested version and platform."""
    with catalogue_connection(database_path) as connection:
        request = build_scope_request(connection, version_id, platform_id)
        return catalogue.list_categories(connection, request)


@router.get("/weapons")
def list_weapons(
    database_path: DatabasePath,
    search: Annotated[
        str | None,
        Query(min_length=1, max_length=100, description="Part of a verified weapon name, ignoring case."),
    ] = None,
    category_id: Annotated[int | None, Query(description="Only weapons verified to be in this category.")] = None,
    version_id: VersionId = None,
    platform_id: PlatformId = None,
) -> list[WeaponSummary]:
    """List confirmed weapons, with each weapon's name, category and main image."""
    with catalogue_connection(database_path) as connection:
        request = build_scope_request(connection, version_id, platform_id)

        if category_id is not None:
            category_ids = [category.id for category in catalogue.list_categories(connection, request)]
            if category_id not in category_ids:
                raise HTTPException(
                    status_code=422,
                    detail=f"No category with id {category_id} is verified for this request.",
                )

        return catalogue.list_weapons(connection, request, search=search, category_id=category_id)


@router.get("/weapons/{weapon_id}")
def get_weapon(
    weapon_id: int, database_path: DatabasePath, version_id: VersionId = None, platform_id: PlatformId = None,
) -> WeaponDetail:
    """Return one confirmed weapon with its ratings, images and attachments."""
    with catalogue_and_metadata(database_path) as (connection, metadata):
        request = build_scope_request(connection, version_id, platform_id)
        weapon = catalogue.get_weapon_detail(
            connection, weapon_id, request, metadata.categories, metadata.notes,
        )

    if weapon is None:
        raise HTTPException(
            status_code=404,
            detail=f"No weapon with id {weapon_id} is confirmed for this request.",
        )
    return weapon
