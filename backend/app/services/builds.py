"""Evaluate a customised build: a weapon with a set of selected attachments.

The rules follow "How the backend evaluates a build" in
docs/database-design.md:

- Only individually confirmed, or community-reported, attachments can be
  selected. A community-reported attachment never has effects applied.
- Effects and compatibility are looked up for the exact set selected. Effects
  recorded for individual attachments are never combined or stacked.
- A combination's effects are used only once that exact combination is
  verified as compatible.
- A missing effect never means "unchanged".
- A rating is calculated only when the change, its scale, the calculation
  method and the base rating are all verified, using exact Decimal arithmetic.
  A community-sourced base rating is never used for this.
- Community estimates are a separate, labelled path. They apply only to a
  stat that has no verified result and a MetaForge base rating on a
  documented community scale. The project owner's gameplay observation that
  modification effects add together is the basis for summing the numerical
  changes in the selected modifications' MetaForge notes. Stats a numerical
  note does not mention gain nothing from it, which is an estimation
  assumption. A modification with no numerical note makes every estimate
  unavailable, because its effect is unknown. Nothing is rounded or capped.
"""

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, Inexact, Rounded, localcontext

from app.metaforge import SOURCE_URL, parse_note_changes
from app.schemas.build_api import (
    BuildEvaluation,
    CombinationStatus,
    CommunityChange,
    CommunityEstimate,
    CommunityScale,
    DisplayedChange,
    EvaluatedRating,
)
from app.schemas.catalogue_api import AttachmentOption, BaseRatingField, RatingValue
from app.services.catalogue import (
    describe_evidence_list,
    describe_rating_value,
    get_weapon_detail,
    resolve_set_compatibility,
)
from app.services.evidence import NO_EVIDENCE, Claim, ScopeRequest, is_usable, load_evidence, resolve_claims

NO_COMBINATION_RECORD = "No compatibility record for this exact combination"
COMBINATION_NOT_VERIFIED = "Combination not verified"
NOT_POSSIBLE_IN_GAME = "Not possible in game"
COMBINATION_COMMUNITY_ONLY = "Combination reported by MetaForge only; not verified in game"
COMMUNITY_ATTACHMENT_NO_EFFECTS = "Attachment compatibility is community sourced; effects are not applied"

EFFECT_NOT_RESEARCHED = "Effect not yet researched"
EFFECT_NOT_ESTABLISHED = "Effect reviewed; not established"
UNCHANGED_BASE_NOT_VERIFIED = "Unchanged; base rating not verified"
EFFECT_BASE_NOT_CURRENT = "Effect was recorded against a base rating that is not currently verified"

SOURCES_DIFFER = "Sources record different changes, scales, methods or base ratings"
SCALE_NOT_VERIFIED = "Scale not verified"
METHOD_NOT_ESTABLISHED = "Calculation method not established"
BASE_NOT_VERIFIED = "Base rating not verified"
BASE_NOT_ON_SAME_SCALE = "Base rating is not a verified number on the same scale"
NOT_EXACT = "The result cannot be calculated exactly"
ESTIMATE_OUT_OF_RANGE = "Calculated estimate exceeds the supported rating range."

SCALE_GUIDE = "https://metaforge.app/gta-6/best-weapons-gta-6"
COMMUNITY_SCALES = {
    field: CommunityScale(field=field, unit="points_out_of_10", source_url=SCALE_GUIDE)
    for field in ("damage", "accuracy", "handling", "range")
}
COMMUNITY_SCALES["magazine"] = CommunityScale(field="magazine", unit="rounds", source_url=SCALE_GUIDE)

# The most digits a calculated result may have. Decimal raises an error,
# rather than rounding, if a result would need more.
CALCULATION_PRECISION = 100


class SelectionError(ValueError):
    """The selected attachments cannot be evaluated, for example because one is not confirmed."""


@dataclass
class RecordedEffect:
    """One row of attachment_effects, with named fields so the rules below are readable."""

    effect_kind: str
    base_rating_id: int | None
    final_display_value: str | None
    final_numeric_value: str | None
    final_scale_id: int | None
    change_display_value: str | None
    change_value: str | None
    change_scale_id: int | None
    calculation_method: str | None
    method_evidence_id: int | None
    evidence_id: int

    def displayed_text(self) -> str | None:
        if self.effect_kind == "final_rating":
            return self.final_display_value
        return self.change_display_value


def evaluate_build(
    connection: sqlite3.Connection, weapon_id: int, attachment_ids: list[int], request: ScopeRequest,
    modification_categories: Mapping[str, str] | None = None,
    modification_notes: Mapping[tuple[str, str], str] | None = None,
) -> BuildEvaluation | None:
    """Evaluate a build, or return None if the weapon is not confirmed for the request.

    Raises SelectionError when a selected attachment cannot be selected.
    Verified results are worked out first. Stats still unavailable afterwards
    may receive a labelled community estimate from the provider notes.
    """
    weapon = get_weapon_detail(connection, weapon_id, request, modification_categories, modification_notes)
    if weapon is None:
        return None

    selected_attachments = check_selections(weapon.attachments, attachment_ids)
    attachment_set_id, combination = describe_combination(connection, weapon_id, selected_attachments, request)

    ratings = []
    for base_rating in weapon.base_ratings:
        if not selected_attachments:
            ratings.append(rating_from_base(base_rating))
        elif combination.status == "combination_not_possible":
            ratings.append(unavailable_rating(base_rating, NOT_POSSIBLE_IN_GAME))
        elif combination.status == "combination_not_verified":
            ratings.append(unavailable_rating(base_rating, COMBINATION_NOT_VERIFIED))
        elif combination.status == "single_attachment_community":
            ratings.append(unavailable_rating(base_rating, COMMUNITY_ATTACHMENT_NO_EFFECTS))
        else:
            ratings.append(evaluate_effect(connection, weapon_id, attachment_set_id, base_rating, request))

    community_estimate = None
    if selected_attachments and combination.status != "combination_not_possible":
        community_estimate = add_community_estimates(connection, selected_attachments, ratings)

    return BuildEvaluation(
        weapon_id=weapon_id,
        selected_attachments=selected_attachments,
        combination=combination,
        build_valid=combination.status != "combination_not_possible",
        community_estimate=community_estimate,
        ratings=ratings,
    )


# ---------------------------------------------------------------------------
# Selections and combinations
# ---------------------------------------------------------------------------


def check_selections(options: list[AttachmentOption], attachment_ids: list[int]) -> list[AttachmentOption]:
    """Return the selected options, or raise SelectionError if any cannot be selected.

    Problems are reported, never dropped, so the user always sees the build
    they asked for or a clear error.
    """
    options_by_id = {}
    for option in options:
        options_by_id[option.attachment_id] = option

    selected = []
    selected_categories = set()
    for attachment_id in attachment_ids:
        option = options_by_id.get(attachment_id)
        if option is None:
            raise SelectionError(
                f"Attachment {attachment_id} is not a listed individual attachment for this weapon "
                "for the requested version and platform."
            )
        if not option.selectable:
            if option.selection_reason:
                raise SelectionError(f"Attachment {attachment_id} cannot be selected: {option.selection_reason}")
            raise SelectionError(
                f"Attachment {attachment_id} cannot be selected: its compatibility is {option.compatibility}."
            )
        if option.category is not None:
            category = option.category.name
            if category in selected_categories:
                raise SelectionError(f"Only one modification can be selected in the {category} category.")
            selected_categories.add(category)
        selected.append(option)

    return selected


def find_exact_attachment_set(connection: sqlite3.Connection, weapon_id: int, attachment_ids: list[int]) -> int | None:
    """Return the weapon's attachment set with exactly these members, or None."""
    rows = connection.execute(
        """
        SELECT attachment_set_members.attachment_set_id, attachment_set_members.attachment_id
        FROM attachment_set_members
        JOIN attachment_sets ON attachment_sets.id = attachment_set_members.attachment_set_id
        WHERE attachment_sets.weapon_id = ?
        """,
        (weapon_id,),
    ).fetchall()

    members_by_set_id = {}
    for attachment_set_id, attachment_id in rows:
        members_by_set_id.setdefault(attachment_set_id, set()).add(attachment_id)

    wanted_members = set(attachment_ids)
    for attachment_set_id, members in members_by_set_id.items():
        if members == wanted_members:
            return attachment_set_id
    return None


def describe_combination(
    connection: sqlite3.Connection,
    weapon_id: int,
    selected_attachments: list[AttachmentOption],
    request: ScopeRequest,
) -> tuple[int | None, CombinationStatus]:
    """Return the exact set's id, if one exists, and the combination status."""
    if not selected_attachments:
        status = CombinationStatus(status="no_attachments", label="No attachments selected", reason=None, evidence=[])
        return None, status

    attachment_ids = []
    for option in selected_attachments:
        attachment_ids.append(option.attachment_id)
    attachment_set_id = find_exact_attachment_set(connection, weapon_id, attachment_ids)

    if len(selected_attachments) == 1:
        # A selectable attachment always has its own confirmed or community-reported set.
        attachment = selected_attachments[0]
        if attachment.compatibility == "community":
            status = CombinationStatus(
                status="single_attachment_community",
                label="Community-reported compatible",
                reason=attachment.reason,
                evidence=attachment.compatibility_evidence,
            )
        else:
            status = CombinationStatus(
                status="single_attachment",
                label="Confirmed compatible",
                reason=None,
                evidence=attachment.compatibility_evidence,
            )
        return attachment_set_id, status

    if attachment_set_id is None:
        status = CombinationStatus(
            status="combination_not_verified", label=COMBINATION_NOT_VERIFIED, reason=NO_COMBINATION_RECORD, evidence=[]
        )
        return None, status

    compatibility = resolve_set_compatibility(connection, attachment_set_id, request)
    evidence = describe_evidence_list(compatibility.evidence)

    if compatibility.status == "confirmed":
        status = CombinationStatus(
            status="combination_verified", label="Combination verified", reason=None, evidence=evidence
        )
    elif compatibility.status == "incompatible":
        status = CombinationStatus(
            status="combination_not_possible", label=NOT_POSSIBLE_IN_GAME, reason=compatibility.reason, evidence=evidence
        )
    else:
        reason = compatibility.reason
        if reason == NO_EVIDENCE:
            reason = NO_COMBINATION_RECORD
        if compatibility.status == "community":
            reason = COMBINATION_COMMUNITY_ONLY
        status = CombinationStatus(
            status="combination_not_verified", label=COMBINATION_NOT_VERIFIED, reason=reason, evidence=evidence
        )
    return attachment_set_id, status


# ---------------------------------------------------------------------------
# Ratings
# ---------------------------------------------------------------------------


def rating_from_base(base_rating: BaseRatingField) -> EvaluatedRating:
    """With no attachments selected, the build's rating is the base rating, verified or community sourced."""
    value_source = None
    if base_rating.available:
        value_source = "base_rating"

    return EvaluatedRating(
        stat_id=base_rating.stat_id,
        stat_name=base_rating.stat_name,
        base_rating=base_rating,
        available=base_rating.available,
        value=base_rating.value,
        verification=base_rating.verification,
        value_source=value_source,
        reason=base_rating.reason,
        effect_kind=None,
        displayed_change=None,
        evidence=base_rating.evidence,
    )


def unavailable_rating(
    base_rating: BaseRatingField,
    reason: str,
    effect_kind: str | None = None,
    displayed_change: DisplayedChange | None = None,
    evidence: list | None = None,
) -> EvaluatedRating:
    return EvaluatedRating(
        stat_id=base_rating.stat_id,
        stat_name=base_rating.stat_name,
        base_rating=base_rating,
        available=False,
        value=None,
        verification=None,
        value_source=None,
        reason=reason,
        effect_kind=effect_kind,
        displayed_change=displayed_change,
        evidence=evidence or [],
    )


def evaluate_effect(
    connection: sqlite3.Connection,
    weapon_id: int,
    attachment_set_id: int,
    base_rating: BaseRatingField,
    request: ScopeRequest,
) -> EvaluatedRating:
    """Use the verified effect recorded for this exact set on this stat."""
    rows = connection.execute(
        """
        SELECT effect_kind, base_rating_id,
               final_display_value, final_numeric_value, final_scale_id,
               change_display_value, change_value, change_scale_id,
               calculation_method, method_evidence_id, evidence_id
        FROM attachment_effects
        WHERE weapon_id = ? AND attachment_set_id = ? AND stat_id = ?
        ORDER BY id
        """,
        (weapon_id, attachment_set_id, base_rating.stat_id),
    )

    claims = []
    effects_by_evidence_id = {}
    for row in rows.fetchall():
        effect = RecordedEffect(*row)
        # Sources agree when they record the same kind of effect and the same
        # displayed text, matching the rule used for base ratings.
        value = (effect.effect_kind, effect.displayed_text())
        claims.append(Claim(value=value, evidence=load_evidence(connection, effect.evidence_id)))
        effects_by_evidence_id[effect.evidence_id] = effect

    resolution = resolve_claims(claims, request)
    evidence = describe_evidence_list(resolution.evidence)

    if not resolution.value_found:
        reason = resolution.reason
        if reason == NO_EVIDENCE:
            reason = EFFECT_NOT_RESEARCHED
        return unavailable_rating(base_rating, reason, evidence=evidence)

    effect_kind, displayed_text = resolution.value
    supporting_effects = []
    for supporting_evidence in resolution.evidence:
        supporting_effects.append(effects_by_evidence_id[supporting_evidence.id])

    if effect_kind == "unknown":
        return unavailable_rating(base_rating, EFFECT_NOT_ESTABLISHED, effect_kind, evidence=evidence)

    if effect_kind == "unchanged":
        return evaluate_unchanged(connection, base_rating, supporting_effects, evidence)

    if effect_kind == "final_rating":
        numbers_and_scales = []
        for effect in supporting_effects:
            numbers_and_scales.append((effect.final_numeric_value, effect.final_scale_id))
        value = describe_rating_value(connection, ("value", displayed_text), numbers_and_scales, request)
        return EvaluatedRating(
            stat_id=base_rating.stat_id,
            stat_name=base_rating.stat_name,
            base_rating=base_rating,
            available=True,
            value=value,
            verification="verified",
            value_source="recorded_final_rating",
            reason=None,
            effect_kind=effect_kind,
            displayed_change=None,
            evidence=evidence,
        )

    return evaluate_numeric_change(connection, base_rating, displayed_text, supporting_effects, evidence, request)


def evaluate_unchanged(
    connection: sqlite3.Connection,
    base_rating: BaseRatingField,
    supporting_effects: list[RecordedEffect],
    evidence: list,
) -> EvaluatedRating:
    """A verified "unchanged" effect means the rating equals the verified base rating."""
    # A community-sourced base rating is never carried into a build.
    if not base_rating.available or base_rating.verification != "verified":
        return unavailable_rating(base_rating, UNCHANGED_BASE_NOT_VERIFIED, "unchanged", evidence=evidence)

    for effect in supporting_effects:
        if not supports_current_base_rating(connection, effect.base_rating_id, base_rating):
            return unavailable_rating(base_rating, EFFECT_BASE_NOT_CURRENT, "unchanged", evidence=evidence)

    return EvaluatedRating(
        stat_id=base_rating.stat_id,
        stat_name=base_rating.stat_name,
        base_rating=base_rating,
        available=True,
        value=base_rating.value,
        verification="verified",
        value_source="base_rating",
        reason=None,
        effect_kind="unchanged",
        displayed_change=None,
        evidence=evidence,
    )


def supports_current_base_rating(
    connection: sqlite3.Connection, base_rating_id: int | None, base_rating: BaseRatingField
) -> bool:
    """Check that the base rating an effect refers to is one of those supporting the current base rating.

    An effect that does not refer to a base rating places no restriction.
    """
    if base_rating_id is None:
        return True

    referenced_evidence_id = connection.execute(
        "SELECT evidence_id FROM base_ratings WHERE id = ?",
        (base_rating_id,),
    ).fetchone()[0]

    for source in base_rating.evidence:
        if source.evidence_id == referenced_evidence_id:
            return True
    return False


def evaluate_numeric_change(
    connection: sqlite3.Connection,
    base_rating: BaseRatingField,
    displayed_text: str,
    supporting_effects: list[RecordedEffect],
    evidence: list,
    request: ScopeRequest,
) -> EvaluatedRating:
    """Show a verified change, and calculate the final rating only when every rule is met."""
    distinct_details = []
    for effect in supporting_effects:
        details = (effect.change_value, effect.change_scale_id, effect.calculation_method, effect.base_rating_id)
        if details not in distinct_details:
            distinct_details.append(details)

    details_agree = len(distinct_details) == 1
    change_value = None
    scale_id = None
    calculation_method = None
    base_rating_id = None
    if details_agree:
        change_value, scale_id, calculation_method, base_rating_id = distinct_details[0]

    scale_verified = False
    scale_description = None
    if scale_id is not None:
        description, scale_evidence_id = connection.execute(
            "SELECT description, evidence_id FROM rating_scales WHERE id = ?",
            (scale_id,),
        ).fetchone()
        if is_usable(load_evidence(connection, scale_evidence_id), request):
            scale_verified = True
            scale_description = description

    # Each source records its own method evidence, and every one must be
    # verified before the method is treated as established.
    method_evidence = []
    method_verified = details_agree and calculation_method is not None
    for effect in supporting_effects:
        if effect.method_evidence_id is None:
            method_verified = False
            continue
        loaded = load_evidence(connection, effect.method_evidence_id)
        if is_usable(loaded, request):
            method_evidence.append(loaded)
        else:
            method_verified = False

    displayed_change = DisplayedChange(
        display_text=displayed_text,
        details_agree=details_agree,
        change_value=change_value,
        scale_id=scale_id,
        scale_verified=scale_verified,
        scale_description=scale_description,
        calculation_method=calculation_method,
        method_verified=method_verified,
        method_evidence=describe_evidence_list(method_evidence),
    )

    reason = find_reason_change_cannot_be_applied(
        connection, base_rating, details_agree, scale_id, scale_verified, calculation_method, method_verified, base_rating_id
    )
    if reason is None:
        calculated_text = add_exactly(base_rating.value.numeric_value, change_value)
        if calculated_text is None:
            reason = NOT_EXACT

    if reason is not None:
        return unavailable_rating(base_rating, reason, "numeric_change", displayed_change, evidence)

    value = RatingValue(
        presentation="value",
        display_text=calculated_text,
        # Not displayed by the game: this value is calculated.
        display_value=None,
        numeric_value=calculated_text,
        scale_id=scale_id,
        numbers_and_scales_agree=True,
        scale_verified=True,
        scale_description=scale_description,
    )
    return EvaluatedRating(
        stat_id=base_rating.stat_id,
        stat_name=base_rating.stat_name,
        base_rating=base_rating,
        available=True,
        value=value,
        verification="verified",
        value_source="calculated",
        reason=None,
        effect_kind="numeric_change",
        displayed_change=displayed_change,
        evidence=evidence,
    )


def find_reason_change_cannot_be_applied(
    connection: sqlite3.Connection,
    base_rating: BaseRatingField,
    details_agree: bool,
    scale_id: int | None,
    scale_verified: bool,
    calculation_method: str | None,
    method_verified: bool,
    base_rating_id: int | None,
) -> str | None:
    """Return why a change cannot be calculated into a final rating, or None if it can."""
    if not details_agree:
        return SOURCES_DIFFER
    if scale_id is None or not scale_verified:
        return SCALE_NOT_VERIFIED
    # add_to_base is the only method with an implementation. Any other method
    # would need its own evidence, code and tests before it could be used.
    if not method_verified or calculation_method != "add_to_base":
        return METHOD_NOT_ESTABLISHED
    if not base_rating.available or base_rating.verification != "verified":
        return BASE_NOT_VERIFIED

    base_value = base_rating.value
    base_is_number_on_same_scale = (
        base_value.presentation == "value"
        and base_value.numeric_value is not None
        and base_value.numbers_and_scales_agree
        and base_value.scale_verified
        and base_value.scale_id == scale_id
    )
    if not base_is_number_on_same_scale:
        return BASE_NOT_ON_SAME_SCALE

    if not supports_current_base_rating(connection, base_rating_id, base_rating):
        return EFFECT_BASE_NOT_CURRENT
    return None


def add_exactly(base_text: str, change_text: str) -> str | None:
    """Add two decimal numbers written as text, or return None if the result would be rounded.

    The add_to_base method is only recorded when evidence shows the game
    displays exactly base + change, so no rounding is ever applied.
    """
    with localcontext() as context:
        context.prec = CALCULATION_PRECISION
        context.traps[Inexact] = True
        context.traps[Rounded] = True
        try:
            result = Decimal(base_text) + Decimal(change_text)
        except (Inexact, Rounded):
            return None
    # "f" writes the number without an exponent, for example "150" rather than "1.5E+2".
    return format(result, "f")


# ---------------------------------------------------------------------------
# Community estimates
# ---------------------------------------------------------------------------


def community_value(connection: sqlite3.Connection, rating: EvaluatedRating) -> tuple[CommunityScale, str] | None:
    """Return the documented community scale and value text that a rating can be compared on, or None."""
    if rating.value_source == "community_estimate":
        # Calculated in this request from a checked base value. Estimates
        # outside the scale are already unavailable.
        if not rating.available or rating.value is None or rating.community_scale is None:
            return None
        return rating.community_scale, rating.value.display_value
    if rating.value_source != "base_rating" or rating.effect_kind is not None:
        return None
    return community_base_value(connection, rating.stat_id, rating.value, rating.evidence)


def community_base_value(
    connection: sqlite3.Connection, stat_id: int, value: RatingValue | None, evidence: list
) -> tuple[CommunityScale, str] | None:
    """Only accept resolved, unmodified importer claims, never a number inferred from a label or bar."""
    if value is None or value.presentation != "value" or not value.numbers_and_scales_agree:
        return None
    text = value.display_value
    if not text or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", text):
        return None
    scale = None
    for source in evidence:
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
            (stat_id, source.evidence_id),
        ).fetchone()
        if stored is None or stored[0] != text or stored[1] is not None:
            return None
    if scale is None or not within_community_scale(scale, text):
        return None
    return scale, text


def within_community_scale(scale: CommunityScale, text: str) -> bool:
    """MetaForge documents ratings out of 10 (0 and 10 included) and magazines in whole rounds."""
    number = Decimal(text)
    if scale.unit == "rounds":
        return number >= 0 and number == number.to_integral_value()
    return 0 <= number <= 10


def add_community_estimates(
    connection: sqlite3.Connection, selected_attachments: list[AttachmentOption], ratings: list[EvaluatedRating]
) -> CommunityEstimate | None:
    """Estimate stats that have no verified result and a MetaForge base rating.

    Verified results are never replaced. Returns None when no stat qualifies.
    """
    candidates = []
    for index, rating in enumerate(ratings):
        base_rating = rating.base_rating
        if rating.available or not base_rating.available or base_rating.verification != "community":
            continue
        base_value = community_base_value(connection, base_rating.stat_id, base_rating.value, base_rating.evidence)
        if base_value is not None:
            candidates.append((index, base_value))
    if not candidates:
        return None

    changes_by_attachment = []
    unknown_effects = []
    for option in selected_attachments:
        changes = None
        if option.provider_note is not None:
            changes = parse_note_changes(option.provider_note.text)
        if changes is None:
            unknown_effects.append(option.name)
        else:
            changes_by_attachment.append((option, changes))

    if unknown_effects:
        # An unknown effect could change any stat, so no estimate is complete.
        reason = f"No numerical MetaForge effect for {', '.join(unknown_effects)}, so customised ratings cannot be estimated."
        for index, _ in candidates:
            ratings[index] = unavailable_rating(ratings[index].base_rating, reason)
        return CommunityEstimate(complete=False, reason=reason)

    for index, (scale, base_text) in candidates:
        ratings[index] = estimate_rating(ratings[index].base_rating, scale, base_text, changes_by_attachment)
    return CommunityEstimate(complete=True, reason=None)


def estimate_rating(
    base_rating: BaseRatingField,
    scale: CommunityScale,
    base_text: str,
    changes_by_attachment: list[tuple[AttachmentOption, dict[str, str]]],
) -> EvaluatedRating:
    contributions = []
    total = "0"
    for option, changes in changes_by_attachment:
        change = changes.get(scale.field)
        if change is None:
            # The note gives numbers for other stats only. Treating that as no
            # change to this stat is the approved estimation assumption.
            continue
        contributions.append(CommunityChange(
            attachment_id=option.attachment_id, attachment_name=option.name, change=change, note=option.provider_note,
        ))
        total = add_exactly(total, change)
        if total is None:
            return unavailable_rating(base_rating, NOT_EXACT)

    result = add_exactly(base_text, total)
    if result is None:
        return unavailable_rating(base_rating, NOT_EXACT)
    if not within_community_scale(scale, result):
        rating = unavailable_rating(base_rating, ESTIMATE_OUT_OF_RANGE)
        rating.community_scale = scale
        rating.community_changes = contributions
        return rating

    change_from_base = "0" if Decimal(total) == 0 else format(Decimal(total), "+f")
    return EvaluatedRating(
        stat_id=base_rating.stat_id,
        stat_name=base_rating.stat_name,
        base_rating=base_rating,
        available=True,
        value=RatingValue(
            presentation="value",
            display_text=result,
            display_value=result,
            numeric_value=None,
            scale_id=None,
            numbers_and_scales_agree=True,
            scale_verified=False,
            scale_description=None,
        ),
        verification="community",
        value_source="community_estimate",
        reason=None,
        effect_kind=None,
        displayed_change=None,
        evidence=base_rating.evidence,
        community_scale=scale,
        change_from_base=change_from_base,
        community_changes=contributions,
    )
