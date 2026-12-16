"""Rules for deciding which evidence, and which claims, can be relied on.

These functions follow "Evidence and review history", "Game version and
platform scope" and "Conflicts and resolution" in docs/database-design.md.
They never choose between conflicting claims, and never treat missing
information as verified.
"""

import sqlite3
from dataclasses import dataclass

# Reasons shown alongside "Data unavailable".
NO_EVIDENCE = "No evidence recorded"
NO_EVIDENCE_FOR_REQUEST = "No evidence for the requested version or platform"
NOT_YET_REVIEWED = "Not yet reviewed"
REVIEWED_NOT_CONFIRMED = "Reviewed, not confirmed"
EVIDENCE_REJECTED = "Recorded evidence was rejected"
CONFLICTING_EVIDENCE = "Conflicting verified evidence"
BROADER_CLAIM_DISPUTED = "Broader claim disputed; awaiting review"
VALUES_VARY = "Values vary or conflict"

# Reasons meaning verified claims disagree, rather than evidence being missing.
CONFLICT_REASONS = {CONFLICTING_EVIDENCE, BROADER_CLAIM_DISPUTED, VALUES_VARY}


@dataclass(frozen=True)
class ScopeRequest:
    """The game version and platform a request asks about. None means any."""

    version_id: int | None = None
    platform_id: int | None = None

    def is_fully_specified(self) -> bool:
        return self.version_id is not None and self.platform_id is not None


@dataclass
class Evidence:
    """One evidence record, together with its current review."""

    id: int
    source_name: str
    source_url: str
    source_type: str
    version_scope: str
    game_version_id: int | None
    game_version_label: str | None
    platform_scope: str
    platform_id: int | None
    platform_name: str | None
    game_context: str | None
    notes: str | None
    # None when the evidence has never been reviewed.
    review_status: str | None
    date_checked: str | None
    review_notes: str | None

    def is_verified(self) -> bool:
        return self.review_status == "verified"


@dataclass
class Claim:
    """A value that one evidence record says is true.

    value must be something that can be compared with ==, such as a name or
    a tuple of the displayed rating columns.
    """

    value: object
    evidence: Evidence


@dataclass
class Resolution:
    """The result of resolving the claims about one thing.

    When value_found is False, reason explains why, for "Data unavailable".
    evidence lists the verified evidence that was used or that disagrees.
    """

    value_found: bool
    value: object = None
    reason: str | None = None
    evidence: list[Evidence] | None = None


def find_current_review(connection: sqlite3.Connection, evidence_id: int) -> sqlite3.Row | None:
    """Return the current review of an evidence record, or None if it has never been reviewed.

    The current review is the one with the latest date_checked. Reviews on
    the same date are decided by the highest id, the one added last.
    """
    return connection.execute(
        """
        SELECT review_status, date_checked, notes
        FROM evidence_reviews
        WHERE evidence_id = ?
        ORDER BY date_checked DESC, id DESC
        LIMIT 1
        """,
        (evidence_id,),
    ).fetchone()


def find_current_review_status(connection: sqlite3.Connection, evidence_id: int) -> str | None:
    """Return the current review status, or None if the evidence has never been reviewed."""
    review = find_current_review(connection, evidence_id)
    if review is None:
        return None
    return review[0]


def load_evidence(connection: sqlite3.Connection, evidence_id: int) -> Evidence:
    """Read an evidence record, its version and platform labels, and its current review."""
    row = connection.execute(
        """
        SELECT evidence.id, evidence.source_name, evidence.source_url, evidence.source_type,
               evidence.version_scope, evidence.game_version_id, game_versions.label,
               evidence.platform_scope, evidence.platform_id, platforms.name,
               evidence.game_context, evidence.notes
        FROM evidence
        LEFT JOIN game_versions ON game_versions.id = evidence.game_version_id
        LEFT JOIN platforms ON platforms.id = evidence.platform_id
        WHERE evidence.id = ?
        """,
        (evidence_id,),
    ).fetchone()

    review = find_current_review(connection, evidence_id)
    review_status, date_checked, review_notes = review if review is not None else (None, None, None)

    return Evidence(*row, review_status, date_checked, review_notes)


def scope_applies(scope: str, scoped_id: int | None, requested_id: int | None) -> bool:
    """Decide whether evidence with one scope applies to a requested version or platform."""
    if requested_id is None:
        return True
    if scope == "all":
        return True
    if scope == "specific":
        return scoped_id == requested_id
    # An unknown scope never matches a particular version or platform.
    return False


def applies_to_request(evidence: Evidence, request: ScopeRequest) -> bool:
    """Decide whether evidence applies to both the requested version and platform."""
    version_applies = scope_applies(evidence.version_scope, evidence.game_version_id, request.version_id)
    platform_applies = scope_applies(evidence.platform_scope, evidence.platform_id, request.platform_id)
    return version_applies and platform_applies


def is_usable(evidence: Evidence, request: ScopeRequest) -> bool:
    """Evidence can support a fact when it is currently verified and applies to the request."""
    return evidence.is_verified() and applies_to_request(evidence, request)


def scopes_overlap(scope_a: str, id_a: int | None, scope_b: str, id_b: int | None) -> bool:
    """Decide whether two scopes could describe the same version, or the same platform."""
    # Nobody knows where unknown-scope evidence applies, so it cannot be
    # shown to overlap with anything.
    if scope_a == "unknown" or scope_b == "unknown":
        return False
    if scope_a == "all" or scope_b == "all":
        return True
    return id_a == id_b


def claims_overlap(first: Evidence, second: Evidence) -> bool:
    """Two claims overlap when their scopes overlap for both version and platform."""
    versions_overlap = scopes_overlap(
        first.version_scope, first.game_version_id, second.version_scope, second.game_version_id
    )
    platforms_overlap = scopes_overlap(
        first.platform_scope, first.platform_id, second.platform_scope, second.platform_id
    )
    return versions_overlap and platforms_overlap


def find_disputed_claims(claims: list[Claim]) -> list[Claim]:
    """Return every verified claim that conflicts with another verified claim.

    Two claims conflict when both are verified, their scopes overlap and
    their values differ. A disputed claim is not used for any version or
    platform until a reviewer resolves the conflict.
    """
    verified_claims = [claim for claim in claims if claim.evidence.is_verified()]

    disputed_claims = []
    for claim in verified_claims:
        for other_claim in verified_claims:
            if other_claim is claim or other_claim.value == claim.value:
                continue
            if claims_overlap(claim.evidence, other_claim.evidence):
                disputed_claims.append(claim)
                break
    return disputed_claims


def resolve_claims(claims: list[Claim], request: ScopeRequest) -> Resolution:
    """Work out the value of one thing, such as a weapon's name, for a request.

    A value is returned only when verified evidence for the request agrees
    and none of it is disputed. Otherwise the reason it is unavailable is
    returned. Neither the newest nor the most specific claim wins.
    """
    if not claims:
        return Resolution(value_found=False, reason=NO_EVIDENCE)

    claims_in_scope = [claim for claim in claims if applies_to_request(claim.evidence, request)]
    verified_in_scope = [claim for claim in claims_in_scope if claim.evidence.is_verified()]

    if not verified_in_scope:
        return Resolution(value_found=False, reason=explain_missing_verification(claims_in_scope))

    evidence_in_scope = [claim.evidence for claim in verified_in_scope]

    distinct_values = []
    for claim in verified_in_scope:
        if claim.value not in distinct_values:
            distinct_values.append(claim.value)

    if len(distinct_values) > 1:
        # With both a version and a platform requested, every claim in scope
        # overlaps every other, so different values are a conflict. Without
        # both, the values may belong to different versions or platforms.
        if request.is_fully_specified():
            reason = CONFLICTING_EVIDENCE
        else:
            reason = VALUES_VARY
        return Resolution(value_found=False, reason=reason, evidence=evidence_in_scope)

    disputed_evidence_ids = {claim.evidence.id for claim in find_disputed_claims(claims)}
    undisputed_claims = []
    for claim in verified_in_scope:
        if claim.evidence.id not in disputed_evidence_ids:
            undisputed_claims.append(claim)

    if not undisputed_claims:
        # These claims agree with each other here, but each conflicts with a
        # verified claim for another version or platform.
        return Resolution(value_found=False, reason=BROADER_CLAIM_DISPUTED, evidence=evidence_in_scope)

    undisputed_evidence = [claim.evidence for claim in undisputed_claims]
    return Resolution(value_found=True, value=distinct_values[0], evidence=undisputed_evidence)


def explain_missing_verification(claims_in_scope: list[Claim]) -> str:
    """Explain why none of the claims for a request is verified."""
    if not claims_in_scope:
        return NO_EVIDENCE_FOR_REQUEST

    statuses = [claim.evidence.review_status for claim in claims_in_scope]
    if None in statuses:
        return NOT_YET_REVIEWED
    if "inconclusive" in statuses:
        return REVIEWED_NOT_CONFIRMED
    return EVIDENCE_REJECTED
