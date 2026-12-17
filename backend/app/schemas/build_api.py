"""Pydantic models for evaluating a customised build.

A build is never saved. The frontend sends the current selections, and the
backend returns what the evidence establishes about the result.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.catalogue_api import (
    AttachmentOption,
    BaseRatingField,
    EvidenceSource,
    ProviderNote,
    RatingValue,
    Verification,
)

# A limit on the request size, not a claim about the game. It stops an
# unreasonably large request from being processed.
MAXIMUM_SELECTED_ATTACHMENTS = 50


class BuildSelection(BaseModel):
    # extra="forbid" rejects misspelt fields instead of ignoring them.
    # strict=True stops values being converted, so "5" is not accepted as 5.
    model_config = ConfigDict(extra="forbid", strict=True)

    weapon_id: int
    attachment_ids: list[int] = Field(default_factory=list, max_length=MAXIMUM_SELECTED_ATTACHMENTS)

    @field_validator("attachment_ids")
    @classmethod
    def reject_duplicate_attachments(cls, attachment_ids: list[int]) -> list[int]:
        # A duplicate is reported rather than dropped, because it suggests the
        # frontend's selection is not what the user intended.
        seen = set()
        for attachment_id in attachment_ids:
            if attachment_id in seen:
                raise ValueError(f"attachment {attachment_id} was selected more than once")
            seen.add(attachment_id)
        return attachment_ids


class BuildEvaluationRequest(BuildSelection):
    version_id: int | None = None
    platform_id: int | None = None


class ComparisonRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    build_a: BuildSelection
    build_b: BuildSelection
    version_id: int | None = None
    platform_id: int | None = None


class CombinationStatus(BaseModel):
    status: Literal[
        "no_attachments",
        "single_attachment",
        "single_attachment_community",
        "combination_verified",
        "combination_not_verified",
        "combination_not_possible",
    ]
    label: str
    # Why a combination is not verified, for example "Not yet reviewed".
    reason: str | None
    # Compatibility evidence for the exact set that was selected.
    evidence: list[EvidenceSource]


class DisplayedChange(BaseModel):
    """A change the game or an official source displays, shown exactly as recorded."""

    display_text: str
    # False when the agreeing sources record different numbers, scales,
    # methods or base ratings. The text is still shown, but nothing is
    # chosen between them, so the change cannot be used in a calculation.
    details_agree: bool
    change_value: str | None
    scale_id: int | None
    scale_verified: bool
    scale_description: str | None
    calculation_method: Literal["add_to_base"] | None
    method_verified: bool
    method_evidence: list[EvidenceSource]


class CommunityScale(BaseModel):
    field: Literal["damage", "accuracy", "handling", "range", "magazine"]
    unit: Literal["points_out_of_10", "rounds"]
    source_url: str


class CommunityChange(BaseModel):
    """One selected modification's MetaForge change to one stat, used in a community estimate."""

    attachment_id: int
    attachment_name: str
    # Signed, exactly as written in the note, for example "+0.4".
    change: str
    note: ProviderNote


class EvaluatedRating(BaseModel):
    stat_id: int
    stat_name: str
    base_rating: BaseRatingField
    available: bool
    value: RatingValue | None
    # "community" for a community-sourced base rating with no attachments
    # selected, or for a community estimate. Never "verified" for either.
    verification: Verification | None
    # How the value was obtained:
    #   base_rating           - no attachments, or a verified "unchanged" effect
    #   recorded_final_rating - the rating the game displays with the set fitted
    #   calculated            - worked out from a verified change and method;
    #                           never displayed by the game itself
    #   community_estimate    - a MetaForge base rating plus the MetaForge
    #                           changes in the selected modifications' notes
    value_source: Literal["base_rating", "recorded_final_rating", "calculated", "community_estimate"] | None
    reason: str | None
    effect_kind: Literal["final_rating", "numeric_change", "unchanged", "unknown"] | None
    displayed_change: DisplayedChange | None
    # The effect's evidence, or the base rating's evidence when no
    # attachments are selected or for a community estimate.
    evidence: list[EvidenceSource]
    # Community estimates only. change_from_base is the signed total of
    # community_changes, "0" when they cancel out.
    community_scale: CommunityScale | None = None
    change_from_base: str | None = None
    community_changes: list[CommunityChange] = Field(default_factory=list)


class CommunityEstimate(BaseModel):
    """Whether the selected modifications all have numerical MetaForge information."""

    complete: bool
    # Why estimates are unavailable when incomplete.
    reason: str | None


class BuildSummary(BaseModel):
    weapon_id: int
    selected_attachments: list[AttachmentOption]
    combination: CombinationStatus
    # False when the evidence shows the combination is not possible in game.
    build_valid: bool
    # Set when customised ratings were estimated from MetaForge notes.
    community_estimate: CommunityEstimate | None = None


class BuildEvaluation(BuildSummary):
    ratings: list[EvaluatedRating]


class StatComparison(BaseModel):
    stat_id: int
    stat_name: str
    rating_a: EvaluatedRating | None
    rating_b: EvaluatedRating | None
    difference: str | None = None
    # Signed relative differences for display: A − B and B − A, for example
    # "-0.2" and "+0.2". "0" for both when equal; None when not comparable.
    difference_a: str | None = None
    difference_b: str | None = None
    winner: Literal["A", "B", "No difference"] | None = None
    # Community comparisons only: which build has the numerically higher
    # value. This is ordering, not a claim that higher is better.
    higher_build: Literal["A", "B"] | None = None
    reason: str | None = None
    better_direction: Literal["higher", "lower"] | None = None
    scale_evidence: EvidenceSource | None = None
    community_scale: CommunityScale | None = None
    direction_evidence: EvidenceSource | None = None


class BuildComparison(BaseModel):
    build_a: BuildSummary
    build_b: BuildSummary
    comparison_valid: bool
    stats: list[StatComparison]
