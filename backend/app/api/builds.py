"""Evaluate a customised build.

POST is used because the request describes a build in its body, but nothing
is saved: the same request always produces the same evaluation for the same
catalogue.
"""

import sqlite3

from fastapi import APIRouter, HTTPException

from app.api.catalogue import DatabasePath, ModificationCategories, build_scope_request, catalogue_connection
from app.schemas.build_api import BuildComparison, BuildEvaluation, BuildEvaluationRequest, BuildSelection, ComparisonRequest
from app.services.builds import SelectionError, evaluate_build
from app.services.comparison import compare_builds
from app.services.evidence import ScopeRequest

router = APIRouter(prefix="/builds", tags=["builds"])


@router.post("/evaluate")
def evaluate(
    build: BuildEvaluationRequest, database_path: DatabasePath, modification_categories: ModificationCategories,
) -> BuildEvaluation:
    """Return the ratings a weapon has with the selected attachments, as far as the evidence establishes them."""
    with catalogue_connection(database_path) as connection:
        request = build_scope_request(connection, build.version_id, build.platform_id)
        return evaluate_selection(connection, build, request, modification_categories)


@router.post("/compare")
def compare(
    body: ComparisonRequest, database_path: DatabasePath, modification_categories: ModificationCategories,
) -> BuildComparison:
    """Evaluate both selections against one catalogue snapshot and scope."""
    with catalogue_connection(database_path) as connection:
        connection.execute("BEGIN")
        request = build_scope_request(connection, body.version_id, body.platform_id)
        first = evaluate_selection(connection, body.build_a, request, modification_categories, "Build A: ")
        second = evaluate_selection(connection, body.build_b, request, modification_categories, "Build B: ")
        return compare_builds(connection, first, second, request)


def evaluate_selection(
    connection: sqlite3.Connection, build: BuildSelection, request: ScopeRequest,
    modification_categories: dict[str, str], prefix: str = "",
) -> BuildEvaluation:
    try:
        evaluation = evaluate_build(connection, build.weapon_id, build.attachment_ids, request, modification_categories)
    except SelectionError as error:
        raise HTTPException(status_code=422, detail=prefix + str(error)) from error

    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail=f"{prefix}No weapon with id {build.weapon_id} is confirmed for this request.",
        )
    return evaluation
