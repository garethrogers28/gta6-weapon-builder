"""Evaluate a customised build.

POST is used because the request describes a build in its body, but nothing
is saved: the same request always produces the same evaluation for the same
catalogue.
"""

from fastapi import APIRouter, HTTPException

from app.api.catalogue import DatabasePath, build_scope_request, catalogue_connection
from app.schemas.build_api import BuildEvaluation, BuildEvaluationRequest
from app.services.builds import SelectionError, evaluate_build

router = APIRouter(prefix="/builds", tags=["builds"])


@router.post("/evaluate")
def evaluate(build: BuildEvaluationRequest, database_path: DatabasePath) -> BuildEvaluation:
    """Return the ratings a weapon has with the selected attachments, as far as the evidence establishes them."""
    with catalogue_connection(database_path) as connection:
        request = build_scope_request(connection, build.version_id, build.platform_id)
        try:
            evaluation = evaluate_build(connection, build.weapon_id, build.attachment_ids, request)
        except SelectionError as error:
            raise HTTPException(status_code=422, detail=str(error))

    if evaluation is None:
        raise HTTPException(
            status_code=404,
            detail=f"No weapon with id {build.weapon_id} is confirmed for this request.",
        )
    return evaluation
