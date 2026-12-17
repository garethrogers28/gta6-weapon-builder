"""Read the catalogue and work out what can be shown for a request.

Every value is resolved separately, using the evidence rules in
app.services.evidence. A listed weapon is always returned, even when its
name, category, ratings or images are unavailable. Those fields then say
why they are unavailable. Values may be verified or community sourced, and
say which; images and attachment effects are only ever verified.
"""

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass

from app.metaforge import SOURCE_URL, modification_slug, weapon_slug
from app.schemas.catalogue_api import (
    AttachmentOption,
    BaseRatingField,
    CategoryResponse,
    CategoryValue,
    EvidenceReview,
    EvidenceSource,
    GameVersionResponse,
    MainImageField,
    ModificationCategory,
    PlatformResponse,
    ProviderNote,
    RatingValue,
    WeaponCategoryField,
    WeaponDetail,
    WeaponImageResponse,
    WeaponNameField,
    WeaponSummary,
)
from app.services.evidence import (
    CONFLICT_REASONS,
    Claim,
    Evidence,
    ScopeRequest,
    Verification,
    applies_to_request,
    combine_verification,
    find_verification,
    is_usable,
    load_evidence,
    resolve_claims,
)

CATEGORY_NAME_NOT_VERIFIED = "Category name not verified or community sourced for the requested version or platform"
NO_MAIN_IMAGE = "No main image recorded"
IMAGE_NOT_CLEARED = "Image not cleared for display"

BAR_DISPLAY_TEXT = "Shown as a bar in game; no number displayed"
UNAVAILABLE_DISPLAY_TEXT = "Shown as unavailable in game"

COMPATIBILITY_BY_FINDING = {
    "compatible": "confirmed",
    "incompatible": "incompatible",
    "undetermined": "unknown",
}
REASON_BY_FINDING = {
    "compatible": None,
    "incompatible": "Verified as not compatible",
    "undetermined": "Compatibility reviewed; not established",
}
COMMUNITY_COMPATIBLE_REASON = "Reported compatible by MetaForge; not verified in game"
COMMUNITY_FINDING_NOT_USED = "Community source reports a finding other than compatible; not verified"


def describe_evidence(evidence: Evidence) -> EvidenceSource:
    """Convert evidence into its API form."""
    current_review = None
    if evidence.review_status is not None:
        current_review = EvidenceReview(
            review_status=evidence.review_status,
            date_checked=evidence.date_checked,
            notes=evidence.review_notes,
        )
    return EvidenceSource(
        evidence_id=evidence.id,
        source_name=evidence.source_name,
        source_url=evidence.source_url,
        source_type=evidence.source_type,
        version_scope=evidence.version_scope,
        game_version=evidence.game_version_label,
        platform_scope=evidence.platform_scope,
        platform=evidence.platform_name,
        game_context=evidence.game_context,
        notes=evidence.notes,
        current_review=current_review,
    )


def describe_evidence_list(evidence_list: list[Evidence] | None) -> list[EvidenceSource]:
    if evidence_list is None:
        return []
    return [describe_evidence(evidence) for evidence in evidence_list]


# ---------------------------------------------------------------------------
# Game versions, platforms and categories
# ---------------------------------------------------------------------------


def list_game_versions(connection: sqlite3.Connection) -> list[GameVersionResponse]:
    """Return every game version whose label is currently verified."""
    versions = []
    rows = connection.execute("SELECT id, label, evidence_id FROM game_versions ORDER BY label, id")
    for version_id, label, evidence_id in rows.fetchall():
        evidence = load_evidence(connection, evidence_id)
        if evidence.is_verified():
            versions.append(GameVersionResponse(id=version_id, label=label, evidence=[describe_evidence(evidence)]))
    return versions


def list_platforms(connection: sqlite3.Connection) -> list[PlatformResponse]:
    """Return every platform whose name is currently verified."""
    platforms = []
    rows = connection.execute("SELECT id, name, evidence_id FROM platforms ORDER BY name, id")
    for platform_id, name, evidence_id in rows.fetchall():
        evidence = load_evidence(connection, evidence_id)
        if evidence.is_verified():
            platforms.append(PlatformResponse(id=platform_id, name=name, evidence=[describe_evidence(evidence)]))
    return platforms


def list_categories(connection: sqlite3.Connection, request: ScopeRequest) -> list[CategoryResponse]:
    """Return every category whose label is verified or community sourced for the request."""
    categories = []
    rows = connection.execute("SELECT id, name, evidence_id FROM categories ORDER BY name, id")
    for category_id, name, evidence_id in rows.fetchall():
        evidence = load_evidence(connection, evidence_id)
        verification = find_verification(evidence, request)
        if verification is not None:
            categories.append(
                CategoryResponse(
                    id=category_id, name=name, verification=verification, evidence=[describe_evidence(evidence)]
                )
            )
    return categories


# ---------------------------------------------------------------------------
# Weapons
# ---------------------------------------------------------------------------


def find_weapon_verification(
    connection: sqlite3.Connection, appearance_evidence_id: int, base_weapon_evidence_id: int, request: ScopeRequest
) -> Verification | None:
    """Decide how a weapon's admission is supported, or None if it is not listed for the request.

    A weapon is listed only when both of its admission facts are verified or
    community sourced. It is "verified" only when both are verified.
    """
    appearance = find_verification(load_evidence(connection, appearance_evidence_id), request)
    base_weapon = find_verification(load_evidence(connection, base_weapon_evidence_id), request)
    return combine_verification(appearance, base_weapon)


def list_weapons(
    connection: sqlite3.Connection,
    request: ScopeRequest,
    search: str | None = None,
    category_id: int | None = None,
) -> list[WeaponSummary]:
    """Return every listed weapon for the request, optionally filtered.

    Searching and category filtering use only available names and
    categories, so a weapon whose name or category is unavailable is left
    out of those results but still appears in an unfiltered list.
    """
    weapons = []
    rows = connection.execute(
        "SELECT id, appearance_evidence_id, base_weapon_evidence_id FROM weapons ORDER BY id"
    ).fetchall()

    for weapon_id, appearance_evidence_id, base_weapon_evidence_id in rows:
        verification = find_weapon_verification(connection, appearance_evidence_id, base_weapon_evidence_id, request)
        if verification is None:
            continue

        summary = build_weapon_summary(connection, weapon_id, verification, request)
        if search is not None and not name_matches_search(summary.name, search):
            continue
        if category_id is not None and not is_in_category(summary.category, category_id):
            continue
        weapons.append(summary)

    return weapons


def name_matches_search(name: WeaponNameField, search: str) -> bool:
    if not name.available:
        return False
    return search.casefold() in name.value.casefold()


def is_in_category(category: WeaponCategoryField, category_id: int) -> bool:
    if not category.available:
        return False
    return category.value.id == category_id


def get_weapon_detail(
    connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest,
    modification_categories: Mapping[str, str] | None = None,
    modification_notes: Mapping[tuple[str, str], str] | None = None,
) -> WeaponDetail | None:
    """Return one listed weapon, or None if it is unknown or not listed for the request."""
    row = connection.execute(
        "SELECT appearance_evidence_id, base_weapon_evidence_id FROM weapons WHERE id = ?",
        (weapon_id,),
    ).fetchone()
    if row is None:
        return None

    appearance_evidence_id, base_weapon_evidence_id = row
    verification = find_weapon_verification(connection, appearance_evidence_id, base_weapon_evidence_id, request)
    if verification is None:
        return None

    appearance_evidence = load_evidence(connection, appearance_evidence_id)
    provider_weapon_slug = None
    if appearance_evidence.source_type == "community_source" and appearance_evidence.source_url == SOURCE_URL:
        provider_weapon_slug = weapon_slug(appearance_evidence.notes)

    summary = build_weapon_summary(connection, weapon_id, verification, request)
    return WeaponDetail(
        **summary.model_dump(),
        appearance_evidence=[describe_evidence(appearance_evidence)],
        base_weapon_evidence=[describe_evidence(load_evidence(connection, base_weapon_evidence_id))],
        base_ratings=resolve_base_ratings(connection, weapon_id, request),
        images=list_displayable_images(connection, weapon_id, request),
        attachments=list_attachment_options(
            connection, weapon_id, request, modification_categories, modification_notes, provider_weapon_slug,
        ),
    )


def build_weapon_summary(
    connection: sqlite3.Connection, weapon_id: int, verification: Verification, request: ScopeRequest
) -> WeaponSummary:
    return WeaponSummary(
        id=weapon_id,
        verification=verification,
        name=resolve_weapon_name(connection, weapon_id, request),
        category=resolve_weapon_category(connection, weapon_id, request),
        main_image=resolve_main_image(connection, weapon_id, request),
    )


def resolve_weapon_name(connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest) -> WeaponNameField:
    claims = []
    rows = connection.execute(
        "SELECT name, evidence_id FROM weapon_names WHERE weapon_id = ? ORDER BY id",
        (weapon_id,),
    )
    for name, evidence_id in rows.fetchall():
        claims.append(Claim(value=name, evidence=load_evidence(connection, evidence_id)))

    resolution = resolve_claims(claims, request, allow_community=True)
    return WeaponNameField(
        available=resolution.value_found,
        value=resolution.value,
        verification=resolution.verification,
        reason=resolution.reason,
        evidence=describe_evidence_list(resolution.evidence),
    )


def resolve_weapon_category(
    connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest
) -> WeaponCategoryField:
    claims = []
    rows = connection.execute(
        "SELECT category_id, evidence_id FROM weapon_categories WHERE weapon_id = ? ORDER BY id",
        (weapon_id,),
    )
    for category_id, evidence_id in rows.fetchall():
        claims.append(Claim(value=category_id, evidence=load_evidence(connection, evidence_id)))

    resolution = resolve_claims(claims, request, allow_community=True)
    membership_evidence = describe_evidence_list(resolution.evidence)
    if not resolution.value_found:
        return WeaponCategoryField(
            available=False, value=None, verification=None, reason=resolution.reason, evidence=membership_evidence
        )

    # Membership of a category is a separate fact from the category's label,
    # so the label must also be available before it can be shown.
    name, label_evidence_id = connection.execute(
        "SELECT name, evidence_id FROM categories WHERE id = ?",
        (resolution.value,),
    ).fetchone()
    label_verification = find_verification(load_evidence(connection, label_evidence_id), request)
    if label_verification is None:
        return WeaponCategoryField(
            available=False,
            value=None,
            verification=None,
            reason=CATEGORY_NAME_NOT_VERIFIED,
            evidence=membership_evidence,
        )

    return WeaponCategoryField(
        available=True,
        value=CategoryValue(id=resolution.value, name=name),
        verification=combine_verification(resolution.verification, label_verification),
        reason=None,
        evidence=membership_evidence,
    )


# ---------------------------------------------------------------------------
# Base ratings
# ---------------------------------------------------------------------------


def resolve_base_ratings(
    connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest
) -> list[BaseRatingField]:
    """Return a rating for every stat whose label is verified or community sourced for the request.

    A stat with no available rating for this weapon is still listed, marked
    as unavailable, so a missing rating is never mistaken for zero. Stats
    with no available label are left out, because there is no name to show.
    """
    ratings = []
    stat_rows = connection.execute("SELECT id, display_name, evidence_id FROM stat_definitions ORDER BY id")
    for stat_id, stat_name, stat_evidence_id in stat_rows.fetchall():
        stat_verification = find_verification(load_evidence(connection, stat_evidence_id), request)
        if stat_verification is None:
            continue
        ratings.append(resolve_base_rating(connection, weapon_id, stat_id, stat_name, stat_verification, request))
    return ratings


def resolve_base_rating(
    connection: sqlite3.Connection,
    weapon_id: int,
    stat_id: int,
    stat_name: str,
    stat_verification: Verification,
    request: ScopeRequest,
) -> BaseRatingField:
    claims = []
    rows = connection.execute(
        """
        SELECT presentation, display_value, numeric_value, scale_id, evidence_id
        FROM base_ratings
        WHERE weapon_id = ? AND stat_id = ?
        ORDER BY id
        """,
        (weapon_id, stat_id),
    )
    number_and_scale_by_evidence_id = {}
    for presentation, display_value, numeric_value, scale_id, evidence_id in rows.fetchall():
        # Sources agree when they record the same presentation and displayed
        # text. The number and scale only decide whether the rating can be
        # compared, so a difference in scale must not hide an agreed rating.
        value = (presentation, display_value)
        claims.append(Claim(value=value, evidence=load_evidence(connection, evidence_id)))
        number_and_scale_by_evidence_id[evidence_id] = (numeric_value, scale_id)

    resolution = resolve_claims(claims, request, allow_community=True)
    rating_value = None
    if resolution.value_found and resolution.verification == "community":
        rating_value = describe_community_rating_value(resolution.value)
    elif resolution.value_found:
        supporting_numbers_and_scales = []
        for evidence in resolution.evidence:
            supporting_numbers_and_scales.append(number_and_scale_by_evidence_id[evidence.id])
        rating_value = describe_rating_value(connection, resolution.value, supporting_numbers_and_scales, request)

    return BaseRatingField(
        stat_id=stat_id,
        stat_name=stat_name,
        stat_verification=stat_verification,
        available=resolution.value_found,
        value=rating_value,
        verification=resolution.verification,
        reason=resolution.reason,
        evidence=describe_evidence_list(resolution.evidence),
    )


def describe_community_rating_value(value: tuple) -> RatingValue:
    """Describe a community-sourced rating for display only.

    Withhold verified numeric fields from build evaluation. Only the comparison
    service can check the original claim against documented community scales.
    """
    presentation, display_value = value
    return RatingValue(
        presentation=presentation,
        display_text=describe_display_text(presentation, display_value),
        display_value=display_value,
        numeric_value=None,
        scale_id=None,
        numbers_and_scales_agree=True,
        scale_verified=False,
        scale_description=None,
    )


def describe_display_text(presentation: str, display_value: str | None) -> str:
    if presentation == "value":
        return display_value
    if presentation == "bar":
        return BAR_DISPLAY_TEXT
    return UNAVAILABLE_DISPLAY_TEXT


def describe_rating_value(
    connection: sqlite3.Connection,
    value: tuple,
    supporting_numbers_and_scales: list[tuple],
    request: ScopeRequest,
) -> RatingValue:
    """Describe an agreed rating.

    When the supporting sources record different numbers or scales, the
    displayed text is still returned, but no number or scale is chosen
    between them, so the rating cannot be used numerically.
    """
    presentation, display_value = value

    distinct_numbers_and_scales = []
    for number_and_scale in supporting_numbers_and_scales:
        if number_and_scale not in distinct_numbers_and_scales:
            distinct_numbers_and_scales.append(number_and_scale)

    numbers_and_scales_agree = len(distinct_numbers_and_scales) == 1
    numeric_value = None
    scale_id = None
    if numbers_and_scales_agree:
        numeric_value, scale_id = distinct_numbers_and_scales[0]

    display_text = describe_display_text(presentation, display_value)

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

    return RatingValue(
        presentation=presentation,
        display_text=display_text,
        display_value=display_value,
        numeric_value=numeric_value,
        scale_id=scale_id,
        numbers_and_scales_agree=numbers_and_scales_agree,
        scale_verified=scale_verified,
        scale_description=scale_description,
    )


# ---------------------------------------------------------------------------
# Images
# ---------------------------------------------------------------------------

IMAGE_COLUMNS = """
    id, asset_ref, image_type, is_main, attribution, usage_permission, permission_terms,
    image_evidence_id, attribution_evidence_id, permission_evidence_id
"""


def describe_image_if_displayable(
    connection: sqlite3.Connection, image_row: tuple, request: ScopeRequest
) -> WeaponImageResponse | None:
    """Return the image if it may be displayed, otherwise None.

    An image may be displayed only when its use is allowed, its permission
    evidence is verified, and the evidence for what it shows is verified for
    the request. Permission and attribution concern our right to use the
    image rather than the game, so they are not filtered by version or
    platform. Whether the intended use meets permission_terms is checked by
    a reviewer, so the terms are returned with the image.
    """
    (
        image_id,
        asset_ref,
        image_type,
        is_main,
        attribution,
        usage_permission,
        permission_terms,
        image_evidence_id,
        attribution_evidence_id,
        permission_evidence_id,
    ) = image_row

    if usage_permission != "allowed":
        return None

    permission_evidence = load_evidence(connection, permission_evidence_id)
    if not permission_evidence.is_verified():
        return None

    image_evidence = load_evidence(connection, image_evidence_id)
    if not is_usable(image_evidence, request):
        return None

    attribution_verified = False
    if attribution_evidence_id is not None:
        attribution_verified = load_evidence(connection, attribution_evidence_id).is_verified()

    return WeaponImageResponse(
        id=image_id,
        asset_ref=asset_ref,
        image_type=image_type,
        is_main=bool(is_main),
        attribution=attribution,
        attribution_verified=attribution_verified,
        permission_terms=permission_terms,
        image_evidence=describe_evidence(image_evidence),
        permission_evidence=describe_evidence(permission_evidence),
    )


def list_displayable_images(
    connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest
) -> list[WeaponImageResponse]:
    images = []
    rows = connection.execute(
        f"SELECT {IMAGE_COLUMNS} FROM weapon_images WHERE weapon_id = ? ORDER BY id",
        (weapon_id,),
    )
    for image_row in rows.fetchall():
        image = describe_image_if_displayable(connection, image_row, request)
        if image is not None:
            images.append(image)
    return images


def resolve_main_image(connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest) -> MainImageField:
    """Return the main image, if one is chosen and may be displayed.

    Another image is never substituted, because is_main records which image
    should be shown first.
    """
    image_row = connection.execute(
        f"SELECT {IMAGE_COLUMNS} FROM weapon_images WHERE weapon_id = ? AND is_main = 1",
        (weapon_id,),
    ).fetchone()
    if image_row is None:
        return MainImageField(available=False, value=None, reason=NO_MAIN_IMAGE)

    image = describe_image_if_displayable(connection, image_row, request)
    if image is None:
        return MainImageField(available=False, value=None, reason=IMAGE_NOT_CLEARED)

    return MainImageField(available=True, value=image, reason=None)


# ---------------------------------------------------------------------------
# Attachments
# ---------------------------------------------------------------------------


def list_attachment_options(
    connection: sqlite3.Connection, weapon_id: int, request: ScopeRequest,
    modification_categories: Mapping[str, str] | None,
    modification_notes: Mapping[tuple[str, str], str] | None = None,
    provider_weapon_slug: str | None = None,
) -> list[AttachmentOption]:
    """Return the individual attachments recorded for a weapon, and whether each can be selected.

    Only one-attachment sets are considered here. Combinations are worked
    out from their exact sets when a build is evaluated. Attachments whose
    own identity is neither verified nor community sourced for the request
    are left out, because there is no name to show.
    """
    single_attachment_sets = connection.execute(
        """
        SELECT attachment_sets.id, min(attachment_set_members.attachment_id)
        FROM attachment_sets
        JOIN attachment_set_members ON attachment_set_members.attachment_set_id = attachment_sets.id
        WHERE attachment_sets.weapon_id = ?
        GROUP BY attachment_sets.id
        HAVING count(*) = 1
        """,
        (weapon_id,),
    ).fetchall()

    options = []
    categories = modification_categories if modification_categories is not None else {}
    notes = modification_notes if modification_notes is not None else {}
    for attachment_set_id, attachment_id in single_attachment_sets:
        name, name_evidence_id = connection.execute(
            "SELECT name, evidence_id FROM attachments WHERE id = ?",
            (attachment_id,),
        ).fetchone()
        name_evidence = load_evidence(connection, name_evidence_id)
        name_verification = find_verification(name_evidence, request)
        if name_verification is None:
            continue

        options.append(
            describe_attachment_option(
                connection, attachment_id, name, name_evidence, name_verification, attachment_set_id, request,
                categories, notes, provider_weapon_slug,
            )
        )

    # Alphabetical order is a display choice, not a claim about the game.
    options.sort(key=lambda option: (option.name.casefold(), option.attachment_id))
    return options


def describe_attachment_option(
    connection: sqlite3.Connection,
    attachment_id: int,
    name: str,
    name_evidence: Evidence,
    name_verification: Verification,
    attachment_set_id: int,
    request: ScopeRequest,
    categories: Mapping[str, str],
    notes: Mapping[tuple[str, str], str] | None = None,
    provider_weapon_slug: str | None = None,
) -> AttachmentOption:
    compatibility = resolve_set_compatibility(connection, attachment_set_id, request)
    category = None
    selection_reason = None
    provider_note = None
    if name_evidence.source_type == "community_source" and name_evidence.source_url == SOURCE_URL:
        slug = modification_slug(name_evidence.notes)
        # The snapshot has no version or platform, so its claims are only
        # shown when the request is not narrowed to one.
        if slug is not None and request.version_id is None and request.platform_id is None:
            label = categories.get(slug)
            if label is not None:
                category = ModificationCategory(name=label, provider_slug=slug, source_url=SOURCE_URL)
            text = (notes or {}).get((slug, provider_weapon_slug)) if provider_weapon_slug else None
            if text is not None:
                provider_note = ProviderNote(
                    text=text, modification_slug=slug, weapon_slug=provider_weapon_slug, source_url=SOURCE_URL,
                )
        if category is None:
            selection_reason = "Modification category unavailable from MetaForge."

    return AttachmentOption(
        attachment_id=attachment_id,
        name=name,
        name_verification=name_verification,
        category=category,
        selection_reason=selection_reason,
        provider_note=provider_note,
        compatibility=compatibility.status,
        # A community-reported attachment can be selected, so users can
        # explore it, but builds.py never applies effects for it.
        selectable=compatibility.status in ("confirmed", "community") and selection_reason is None,
        reason=compatibility.reason,
        name_evidence=[describe_evidence(name_evidence)],
        compatibility_evidence=describe_evidence_list(compatibility.evidence),
    )


@dataclass
class SetCompatibility:
    status: str
    reason: str | None
    evidence: list[Evidence]


def resolve_set_compatibility(
    connection: sqlite3.Connection, attachment_set_id: int, request: ScopeRequest
) -> SetCompatibility:
    """Work out what the evidence establishes about whether an exact attachment set fits.

    Used for single attachments and for combinations, so both follow the
    same rules. The status is one of "confirmed", "community", "unverified",
    "unknown", "incompatible" or "conflicting_evidence". "community" means
    only MetaForge reports the set as compatible.
    """
    claims = []
    rows = connection.execute(
        "SELECT finding, evidence_id FROM attachment_compatibility WHERE attachment_set_id = ? ORDER BY id",
        (attachment_set_id,),
    )
    for finding, evidence_id in rows.fetchall():
        claims.append(Claim(value=finding, evidence=load_evidence(connection, evidence_id)))

    resolution = resolve_claims(claims, request, allow_community=True)

    if resolution.value_found and resolution.verification == "community":
        # Only a community report of compatibility is used. Other community
        # findings are not imported, and are never presented as verified.
        if resolution.value == "compatible":
            status = "community"
            reason = COMMUNITY_COMPATIBLE_REASON
        else:
            status = "unknown"
            reason = COMMUNITY_FINDING_NOT_USED
    elif resolution.value_found:
        status = COMPATIBILITY_BY_FINDING[resolution.value]
        reason = REASON_BY_FINDING[resolution.value]
    elif resolution.reason in CONFLICT_REASONS:
        status = "conflicting_evidence"
        reason = resolution.reason
    elif has_unverified_compatible_claim(claims, request):
        status = "unverified"
        reason = resolution.reason
    else:
        status = "unknown"
        reason = resolution.reason

    return SetCompatibility(status=status, reason=reason, evidence=resolution.evidence)


def has_unverified_compatible_claim(claims: list[Claim], request: ScopeRequest) -> bool:
    """A positive claim that is unreviewed or inconclusive makes an attachment "unverified"."""
    for claim in claims:
        if claim.value != "compatible":
            continue
        if not applies_to_request(claim.evidence, request):
            continue
        if claim.evidence.review_status in (None, "inconclusive"):
            return True
    return False
