"""Pydantic models describing the catalogue API's responses.

Anything that may be unavailable uses an "available" flag. When it is false,
the value is null and "reason" explains why, so the frontend can show
"Data unavailable" with that reason. Missing information is never replaced
by a default value.

Information is either verified, or community sourced from MetaForge (see
"Community-sourced information" in docs/database-design.md). Fields that can
hold either say which in "verification". "evidence" lists the evidence
behind the value: verified evidence, or unrejected community evidence.
"""

from typing import Literal

from pydantic import BaseModel

Verification = Literal["verified", "community"]


class EvidenceReview(BaseModel):
    review_status: Literal["verified", "inconclusive"]
    date_checked: str
    notes: str | None


class EvidenceSource(BaseModel):
    evidence_id: int
    source_name: str
    source_url: str
    source_type: str
    version_scope: Literal["specific", "all", "unknown"]
    game_version: str | None
    platform_scope: Literal["specific", "all", "unknown"]
    platform: str | None
    game_context: str | None
    notes: str | None
    # None when the evidence has never been reviewed, as for community claims.
    current_review: EvidenceReview | None


class GameVersionResponse(BaseModel):
    id: int
    label: str
    evidence: list[EvidenceSource]


class PlatformResponse(BaseModel):
    id: int
    name: str
    evidence: list[EvidenceSource]


class CategoryResponse(BaseModel):
    id: int
    name: str
    verification: Verification
    evidence: list[EvidenceSource]


class WeaponNameField(BaseModel):
    available: bool
    value: str | None
    verification: Verification | None
    reason: str | None
    evidence: list[EvidenceSource]


class CategoryValue(BaseModel):
    id: int
    name: str


class WeaponCategoryField(BaseModel):
    available: bool
    value: CategoryValue | None
    # "verified" only when both the membership and the label are verified.
    verification: Verification | None
    reason: str | None
    # Evidence for the weapon's membership of the category. The category
    # label's own evidence is listed by GET /catalogue/categories.
    evidence: list[EvidenceSource]


class RatingValue(BaseModel):
    presentation: Literal["value", "bar", "unavailable"]
    # The exact text shown in game, or a description of what the game shows.
    display_text: str
    display_value: str | None
    numeric_value: str | None
    scale_id: int | None
    # False when the agreeing sources record different numbers or scales. The
    # displayed text is still shown, but numeric_value and scale_id are null,
    # so the rating cannot be compared or used in a calculation.
    numbers_and_scales_agree: bool
    # False when there is no scale or its evidence is not verified for this
    # request. The number can still be displayed, labelled "Scale not verified".
    scale_verified: bool
    scale_description: str | None


class BaseRatingField(BaseModel):
    stat_id: int
    stat_name: str
    # How the stat's label is supported. Community labels are formatted from
    # the provider's field name, not copied from the game.
    stat_verification: Verification
    available: bool
    value: RatingValue | None
    # A community rating cannot support build calculations.
    verification: Verification | None
    reason: str | None
    evidence: list[EvidenceSource]


class WeaponImageResponse(BaseModel):
    id: int
    asset_ref: str
    image_type: Literal["artwork", "screenshot", "other"]
    is_main: bool
    attribution: str | None
    attribution_verified: bool
    permission_terms: str | None
    image_evidence: EvidenceSource
    permission_evidence: EvidenceSource


class MainImageField(BaseModel):
    available: bool
    value: WeaponImageResponse | None
    reason: str | None


class ModificationCategory(BaseModel):
    name: str
    provider_slug: str
    source_url: str
    verification: Literal["community"] = "community"


class ProviderNote(BaseModel):
    """MetaForge's free-text note for one modification on one weapon, exactly as supplied.

    Never stored. Its numerical parts are read only for labelled community
    estimates; the text itself is shown unchanged.
    """

    text: str
    modification_slug: str
    weapon_slug: str
    source_url: str
    verification: Literal["community"] = "community"


class AttachmentOption(BaseModel):
    attachment_id: int
    name: str
    name_verification: Verification
    category: ModificationCategory | None = None
    selection_reason: str | None = None
    provider_note: ProviderNote | None = None
    # "community" means only MetaForge reports that it fits. Such an
    # attachment can be selected, but no effects are applied for it.
    compatibility: Literal["confirmed", "community", "unverified", "unknown", "incompatible", "conflicting_evidence"]
    selectable: bool
    reason: str | None
    name_evidence: list[EvidenceSource]
    compatibility_evidence: list[EvidenceSource]


class WeaponSummary(BaseModel):
    id: int
    # "verified" only when both admission facts (appears in GTA 6, is a base
    # weapon) are verified; "community" when either is community sourced.
    verification: Verification
    name: WeaponNameField
    category: WeaponCategoryField
    main_image: MainImageField


class WeaponDetail(WeaponSummary):
    appearance_evidence: list[EvidenceSource]
    base_weapon_evidence: list[EvidenceSource]
    base_ratings: list[BaseRatingField]
    # Only images that may be displayed. Others are left out, so the
    # frontend shows its placeholder instead.
    images: list[WeaponImageResponse]
    attachments: list[AttachmentOption]
