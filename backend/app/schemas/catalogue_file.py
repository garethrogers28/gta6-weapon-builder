"""Pydantic models describing a catalogue JSON file.

Each model matches one database table, and its field names are the table's
column names. The format is documented in docs/catalogue-loading.md.

These models check the shape and type of each record. Rules that involve
several rows or tables are checked by app.db.load_catalogue once the records
are inside the database transaction.
"""

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field


def check_decimal_text(value: str) -> str:
    """Accept text that is a finite decimal number, and keep it unchanged."""
    # Numbers are written as JSON strings, so "12.50" is stored exactly as
    # shown instead of being read as a floating-point value.
    if value != value.strip():
        raise ValueError("must not start or end with spaces")
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ValueError("must be a decimal number written as text, such as \"12.5\"")
    if not number.is_finite():
        raise ValueError("must be a finite number, not NaN or Infinity")
    return value


def check_review_date(value: str) -> str:
    """Accept a real YYYY-MM-DD date that is not in the future."""
    try:
        parsed_date = date.fromisoformat(value)
    except ValueError:
        raise ValueError("must be a real date in YYYY-MM-DD format")

    # fromisoformat() also accepts other forms, such as 20260105.
    if parsed_date.isoformat() != value:
        raise ValueError("must be a real date in YYYY-MM-DD format")
    if parsed_date > date.today():
        raise ValueError("must not be in the future, because a review records a check already made")
    return value


DecimalText = Annotated[str, AfterValidator(check_decimal_text)]
ReviewDate = Annotated[str, AfterValidator(check_review_date)]


class CatalogueRecord(BaseModel):
    # extra="forbid" rejects misspelt or unexpected fields instead of silently
    # ignoring them. strict=True stops values being converted, so "5" is not
    # accepted where a whole number is required.
    model_config = ConfigDict(extra="forbid", strict=True)


class Evidence(CatalogueRecord):
    id: int
    source_name: str
    source_url: str
    source_type: Literal["official_rockstar", "gameplay_capture", "community_source"]
    # Required, so every record states its scope rather than relying on the
    # database default.
    version_scope: Literal["specific", "all", "unknown"]
    game_version_id: int | None = None
    platform_scope: Literal["specific", "all", "unknown"]
    platform_id: int | None = None
    game_context: str | None = None
    notes: str | None = None


class EvidenceReview(CatalogueRecord):
    id: int
    evidence_id: int
    review_status: Literal["inconclusive", "verified", "rejected"]
    date_checked: ReviewDate
    notes: str | None = None
    decision_evidence_id: int | None = None


class GameVersion(CatalogueRecord):
    id: int
    label: str
    evidence_id: int


class Platform(CatalogueRecord):
    id: int
    name: str
    evidence_id: int


class Weapon(CatalogueRecord):
    id: int
    appearance_evidence_id: int
    base_weapon_evidence_id: int


class WeaponName(CatalogueRecord):
    id: int
    weapon_id: int
    name: str
    evidence_id: int


class Category(CatalogueRecord):
    id: int
    name: str
    evidence_id: int


class WeaponCategory(CatalogueRecord):
    id: int
    weapon_id: int
    category_id: int
    evidence_id: int


class StatDefinition(CatalogueRecord):
    id: int
    display_name: str
    evidence_id: int


class RatingScale(CatalogueRecord):
    id: int
    description: str
    better_direction: Literal["higher", "lower", "not_established"]
    direction_evidence_id: int | None = None
    evidence_id: int


class BaseRating(CatalogueRecord):
    id: int
    weapon_id: int
    stat_id: int
    presentation: Literal["value", "bar", "unavailable"]
    display_value: str | None = None
    numeric_value: DecimalText | None = None
    scale_id: int | None = None
    evidence_id: int


class Attachment(CatalogueRecord):
    id: int
    name: str
    evidence_id: int


class AttachmentSet(CatalogueRecord):
    id: int
    weapon_id: int
    # Members are listed with their set and stored in attachment_set_members.
    # Listing them only here means an existing set can never gain or lose
    # members, which would change what its findings and effects refer to.
    attachment_ids: list[int] = Field(min_length=1)


class AttachmentCompatibility(CatalogueRecord):
    id: int
    attachment_set_id: int
    finding: Literal["compatible", "incompatible", "undetermined"]
    evidence_id: int


class AttachmentEffect(CatalogueRecord):
    id: int
    weapon_id: int
    attachment_set_id: int
    stat_id: int
    effect_kind: Literal["final_rating", "numeric_change", "unchanged", "unknown"]
    base_rating_id: int | None = None
    final_display_value: str | None = None
    final_numeric_value: DecimalText | None = None
    final_scale_id: int | None = None
    change_display_value: str | None = None
    change_value: DecimalText | None = None
    change_scale_id: int | None = None
    calculation_method: Literal["add_to_base"] | None = None
    method_evidence_id: int | None = None
    evidence_id: int


class WeaponImage(CatalogueRecord):
    id: int
    weapon_id: int
    asset_ref: str
    image_type: Literal["artwork", "screenshot", "other"]
    is_main: bool
    attribution: str | None = None
    usage_permission: Literal["allowed", "not_allowed", "unknown"]
    permission_terms: str | None = None
    image_evidence_id: int
    attribution_evidence_id: int | None = None
    permission_evidence_id: int | None = None


class MainImageChange(CatalogueRecord):
    weapon_image_id: int
    is_main: bool


class CatalogueFile(CatalogueRecord):
    """One file of new catalogue records. Every section is optional."""

    evidence: list[Evidence] = []
    game_versions: list[GameVersion] = []
    platforms: list[Platform] = []
    evidence_reviews: list[EvidenceReview] = []
    weapons: list[Weapon] = []
    weapon_names: list[WeaponName] = []
    categories: list[Category] = []
    weapon_categories: list[WeaponCategory] = []
    stat_definitions: list[StatDefinition] = []
    rating_scales: list[RatingScale] = []
    base_ratings: list[BaseRating] = []
    attachments: list[Attachment] = []
    attachment_sets: list[AttachmentSet] = []
    attachment_compatibility: list[AttachmentCompatibility] = []
    attachment_effects: list[AttachmentEffect] = []
    weapon_images: list[WeaponImage] = []
    # The only change allowed to existing rows. See "Main image designation"
    # in docs/database-design.md.
    main_image_changes: list[MainImageChange] = []
