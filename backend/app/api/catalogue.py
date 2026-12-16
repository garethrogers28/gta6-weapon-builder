"""Read-only catalogue endpoints.

Every endpoint opens its own database connection and closes it before the
response is returned. Nothing here changes the catalogue.
"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query

from app.db.connection import DEFAULT_DATABASE_PATH, open_connection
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


def get_database_path() -> Path:
    """Return the catalogue database path. Tests replace this to use a temporary database."""
    return DEFAULT_DATABASE_PATH


DatabasePath = Annotated[Path, Depends(get_database_path)]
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
    weapon_id: int, database_path: DatabasePath, version_id: VersionId = None, platform_id: PlatformId = None
) -> WeaponDetail:
    """Return one confirmed weapon with its ratings, images and attachments."""
    with catalogue_connection(database_path) as connection:
        request = build_scope_request(connection, version_id, platform_id)
        weapon = catalogue.get_weapon_detail(connection, weapon_id, request)

    if weapon is None:
        raise HTTPException(
            status_code=404,
            detail=f"No weapon with id {weapon_id} is confirmed for this request.",
        )
    return weapon
