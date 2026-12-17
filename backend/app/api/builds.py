"""Evaluate a customised build.

POST is used because the request describes a build in its body, but nothing
is saved: the same request always produces the same evaluation for the same
catalogue.
"""

import sqlite3

from fastapi import APIRouter, HTTPException

from app.api.catalogue import DatabasePath, build_scope_request, catalogue_and_metadata
from app.schemas.build_api import BuildComparison, BuildEvaluation, BuildEvaluationRequest, BuildSelection, ComparisonRequest
from app.services.builds import SelectionError, evaluate_build
from app.services.comparison import compare_builds
from app.services.evidence import ScopeRequest

router = APIRouter(prefix="/builds", tags=["builds"])


@router.post("/evaluate")
def evaluate(build: BuildEvaluationRequest, database_path: DatabasePath) -> BuildEvaluation:
    """Return the ratings a weapon has with the selected attachments, as far as the evidence establishes them."""
    with catalogue_and_metadata(database_path) as (connection, metadata):
        request = build_scope_request(connection, build.version_id, build.platform_id)
        return evaluate_selection(connection, build, request, metadata.categories, metadata.notes)


@router.post("/compare")
def compare(body: ComparisonRequest, database_path: DatabasePath) -> BuildComparison:
    """Evaluate both selections against one catalogue snapshot and scope."""
    with catalogue_and_metadata(database_path) as (connection, metadata):
        request = build_scope_request(connection, body.version_id, body.platform_id)
        first = evaluate_selection(
            connection, body.build_a, request, metadata.categories, metadata.notes, "Build A: ",
        )
        second = evaluate_selection(
            connection, body.build_b, request, metadata.categories, metadata.notes, "Build B: ",
        )
        return compare_builds(connection, first, second, request)


def evaluate_selection(
    connection: sqlite3.Connection, build: BuildSelection, request: ScopeRequest,
    modification_categories: dict[str, str], modification_notes: dict[tuple[str, str], str], prefix: str = "",
) -> BuildEvaluation:
    try:
        evaluation = evaluate_build(
            connection, build.weapon_id, build.attachment_ids, request, modification_categories, modification_notes,
        )
    except SelectionError as error:
        raise HTTPException(status_code=422, detail=prefix + str(error)) from error

    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail=f"{prefix}No weapon with id {build.weapon_id} is confirmed for this request.",
        )
    return evaluation
