"""Compare evaluated game ratings without inferring any missing values."""

import re
import sqlite3
from decimal import Decimal

from app.metaforge import SOURCE_URL
from app.schemas.build_api import BuildComparison, BuildEvaluation, CommunityScale, EvaluatedRating, StatComparison
from app.services.builds import add_exactly
from app.services.catalogue import describe_evidence
from app.services.evidence import ScopeRequest, is_usable, load_evidence


SCALE_GUIDE = "https://metaforge.app/gta-6/best-weapons-gta-6"
COMMUNITY_SCALES = {
    field: CommunityScale(field=field, unit="points_out_of_10", source_url=SCALE_GUIDE)
    for field in ("damage", "accuracy", "handling", "range")
}
COMMUNITY_SCALES["magazine"] = CommunityScale(field="magazine", unit="rounds", source_url=SCALE_GUIDE)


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
    if row.rating_a is None or row.rating_b is None:
        side = "A" if row.rating_a is None else "B"
        row.reason = f"Build {side}: Stat not recorded"
        return
    for side, rating in (("A", row.rating_a), ("B", row.rating_b)):
        if not rating.available or rating.value is None:
            row.reason = f"Build {side}: {rating.reason}"
            return
    if row.rating_a.verification != row.rating_b.verification:
        row.reason = "Verified and community ratings cannot be compared together."
        return
    if row.rating_a.verification == "community":
        compare_community(connection, row, row.rating_a, row.rating_b)
        return

    for side, rating in (("A", row.rating_a), ("B", row.rating_b)):
        if rating.verification != "verified":
            row.reason = f"Build {side} has no verified rating."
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
    delta = record_difference(row, a.numeric_value, b.numeric_value)
    if delta is None or delta == 0:
        return
    evidence = load_evidence(connection, direction_id) if direction_id is not None else None
    if evidence is None or not is_usable(evidence, request):
        row.reason = "Better direction not verified. No winner can be declared."
        return
    row.direction_evidence = describe_evidence(evidence)
    row.better_direction = direction
    a_is_better = delta > 0 if direction == "higher" else delta < 0
    row.winner = "A" if a_is_better else "B"


def community_value(connection: sqlite3.Connection, rating: EvaluatedRating) -> tuple[CommunityScale, str] | None:
    """Only accept resolved, unmodified importer claims, never a number inferred from a label or bar."""
    value = rating.value
    if rating.value_source != "base_rating" or rating.effect_kind is not None:
        return None
    if value is None or value.presentation != "value" or not value.numbers_and_scales_agree:
        return None
    text = value.display_value
    if not text or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        return None
    number = Decimal(text)
    scale = None
    for source in rating.evidence:
        if source.source_type != "community_source" or source.source_url != SOURCE_URL:
            return None
        match = re.fullmatch(r"MetaForge weapons/[^:]+: provider stats\.([a-z_]+)", source.notes or "")
        documented = COMMUNITY_SCALES.get(match[1]) if match else None
        if documented is None or (scale is not None and documented != scale):
            return None
        scale = documented
        # The public catalogue deliberately withholds numeric fields for community claims.
        stored = connection.execute(
            "SELECT numeric_value, scale_id FROM base_ratings WHERE stat_id = ? AND evidence_id = ?",
            (rating.stat_id, source.evidence_id),
        ).fetchone()
        if stored is None or stored[0] != text or stored[1] is not None:
            return None
    if scale is None:
        return None
    if scale.unit == "rounds":
        if number != number.to_integral_value():
            return None
    elif number > 10:
        return None
    return scale, text


def compare_community(connection: sqlite3.Connection, row: StatComparison, a: EvaluatedRating, b: EvaluatedRating) -> None:
    first = community_value(connection, a)
    second = community_value(connection, b)
    if first is None or second is None:
        row.reason = "A valid base value and documented MetaForge scale are required for both ratings."
        return
    scale_a, value_a = first
    scale_b, value_b = second
    if scale_a != scale_b:
        row.reason = "The ratings use different community scales."
        return
    row.community_scale = scale_a
    delta = record_difference(row, value_a, value_b)
    if delta is not None and delta != 0:
        row.higher_build = "A" if delta > 0 else "B"
        row.reason = "The community scale does not establish which value is better."


def record_difference(row: StatComparison, first: str, second: str) -> Decimal | None:
    # Unary minus can round under the default Decimal context; copy_negate never does.
    difference = add_exactly(first, str(Decimal(second).copy_negate()))
    if difference is None:
        row.reason = "The difference cannot be calculated exactly."
        return None
    delta = Decimal(difference)
    if delta == 0:
        row.difference = "0"
        row.difference_a = row.difference_b = "0"
        row.winner = "No difference"
    else:
        row.difference = difference
        # Each build's value relative to the other, with an explicit sign.
        # copy_negate only flips the sign, so B − A is as exact as A − B.
        row.difference_a = format(delta, "+f")
        row.difference_b = format(delta.copy_negate(), "+f")
    return delta
