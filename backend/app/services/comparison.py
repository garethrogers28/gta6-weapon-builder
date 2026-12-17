"""Compare evaluated game ratings without inferring any missing values."""

import sqlite3
from decimal import Decimal

from app.schemas.build_api import BuildComparison, BuildEvaluation, StatComparison
from app.services.builds import add_exactly
from app.services.catalogue import describe_evidence
from app.services.evidence import ScopeRequest, is_usable, load_evidence


def compare_builds(
    connection: sqlite3.Connection, first: BuildEvaluation, second: BuildEvaluation, request: ScopeRequest
) -> BuildComparison:
    valid = first.build_valid and second.build_valid
    ratings_a = {rating.stat_id: rating for rating in first.ratings}
    ratings_b = {rating.stat_id: rating for rating in second.ratings}
    stats = []
    for stat_id, rating in (ratings_a | ratings_b).items():
        row = StatComparison(
            stat_id=stat_id, stat_name=rating.stat_name,
            rating_a=ratings_a.get(stat_id), rating_b=ratings_b.get(stat_id),
        )
        if valid:
            compare_stat(connection, row, request)
        else:
            row.reason = "An incompatible build cannot be compared."
        stats.append(row)
    return BuildComparison(build_a=first, build_b=second, comparison_valid=valid, stats=stats)


def compare_stat(connection: sqlite3.Connection, row: StatComparison, request: ScopeRequest) -> None:
    for side, rating in (("A", row.rating_a), ("B", row.rating_b)):
        if rating is None or not rating.available or rating.value is None:
            row.reason = f"Build {side}: {rating.reason if rating else 'Stat not recorded'}"
            return
        if rating.verification != "verified":
            row.reason = f"Build {side}'s rating is community sourced, so it is not compared numerically."
            return
        value = rating.value
        if value.presentation != "value" or value.numeric_value is None or not value.numbers_and_scales_agree:
            row.reason = f"Build {side} has no agreed numerical rating."
            return
        if not value.scale_verified or value.scale_id is None:
            row.reason = f"Build {side} has no verified scale."
            return

    a, b = row.rating_a.value, row.rating_b.value
    if a.scale_id != b.scale_id:
        row.reason = "The ratings use different scales."
        return
    scale_evidence_id, direction, direction_id = connection.execute(
        "SELECT evidence_id, better_direction, direction_evidence_id FROM rating_scales WHERE id = ?",
        (a.scale_id,),
    ).fetchone()
    row.scale_evidence = describe_evidence(load_evidence(connection, scale_evidence_id))
    # Unary minus can round under the default Decimal context; copy_negate never does.
    difference = add_exactly(a.numeric_value, str(Decimal(b.numeric_value).copy_negate()))
    if difference is None:
        row.reason = "The difference cannot be calculated exactly."
        return
    delta = Decimal(difference)
    if delta == 0:
        row.difference = "0"
        row.winner = "No difference"
        return
    row.difference = difference
    evidence = load_evidence(connection, direction_id) if direction_id is not None else None
    if evidence is None or not is_usable(evidence, request):
        row.reason = "Better direction not verified. No winner can be declared."
        return
    row.direction_evidence = describe_evidence(evidence)
    row.better_direction = direction
    a_is_better = delta > 0 if direction == "higher" else delta < 0
    row.winner = "A" if a_is_better else "B"
