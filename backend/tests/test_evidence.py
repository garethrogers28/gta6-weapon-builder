"""Tests for the evidence rules: scopes, overlaps and conflict resolution.

These tests build evidence in memory, without a database. Every record is
fictional.
"""

import unittest

from app.services.evidence import (
    BROADER_CLAIM_DISPUTED,
    CONFLICTING_EVIDENCE,
    EVIDENCE_REJECTED,
    NO_EVIDENCE,
    NO_EVIDENCE_FOR_REQUEST,
    NOT_YET_REVIEWED,
    REVIEWED_NOT_CONFIRMED,
    VALUES_VARY,
    Claim,
    Evidence,
    ScopeRequest,
    resolve_claims,
    scope_applies,
    scopes_overlap,
)

VERSION_V = 1
VERSION_W = 2
PLATFORM_P = 10

next_evidence_id = 0


def fictional_evidence(
    review_status="verified",
    version_scope="all",
    game_version_id=None,
    platform_scope="all",
    platform_id=None,
):
    global next_evidence_id
    next_evidence_id += 1
    return Evidence(
        id=next_evidence_id,
        source_name="Fictional test source",
        source_url=f"https://example.invalid/source/{next_evidence_id}",
        source_type="community_source",
        version_scope=version_scope,
        game_version_id=game_version_id,
        game_version_label=None,
        platform_scope=platform_scope,
        platform_id=platform_id,
        platform_name=None,
        game_context=None,
        notes=None,
        review_status=review_status,
        date_checked=None if review_status is None else "2025-01-15",
        review_notes=None,
    )


class ScopeTests(unittest.TestCase):
    def test_which_scopes_apply_to_a_requested_version(self):
        cases = [
            ("specific", VERSION_V, VERSION_V, True),
            ("specific", VERSION_V, VERSION_W, False),
            ("all", None, VERSION_V, True),
            # Unknown never means "all".
            ("unknown", None, VERSION_V, False),
            # With nothing requested, any scope can be used.
            ("unknown", None, None, True),
            ("specific", VERSION_V, None, True),
        ]
        for scope, scoped_id, requested_id, expected in cases:
            with self.subTest(scope=scope, scoped_id=scoped_id, requested_id=requested_id):
                self.assertEqual(scope_applies(scope, scoped_id, requested_id), expected)

    def test_which_scopes_overlap(self):
        cases = [
            ("specific", VERSION_V, "specific", VERSION_V, True),
            ("specific", VERSION_V, "specific", VERSION_W, False),
            ("all", None, "specific", VERSION_W, True),
            ("all", None, "all", None, True),
            # Unknown scopes cannot be shown to overlap with anything.
            ("unknown", None, "all", None, False),
            ("unknown", None, "unknown", None, False),
        ]
        for scope_a, id_a, scope_b, id_b, expected in cases:
            with self.subTest(first=(scope_a, id_a), second=(scope_b, id_b)):
                self.assertEqual(scopes_overlap(scope_a, id_a, scope_b, id_b), expected)


class ResolveClaimsTests(unittest.TestCase):
    def test_a_single_verified_claim_is_used(self):
        evidence = fictional_evidence()
        resolution = resolve_claims([Claim("Fictional value", evidence)], ScopeRequest())

        self.assertTrue(resolution.value_found)
        self.assertEqual(resolution.value, "Fictional value")
        self.assertEqual(resolution.evidence, [evidence])

    def test_agreeing_claims_are_used_and_every_source_is_listed(self):
        first = fictional_evidence()
        second = fictional_evidence(version_scope="specific", game_version_id=VERSION_V)
        claims = [Claim("Same value", first), Claim("Same value", second)]

        resolution = resolve_claims(claims, ScopeRequest(version_id=VERSION_V, platform_id=PLATFORM_P))

        self.assertEqual(resolution.value, "Same value")
        self.assertEqual(resolution.evidence, [first, second])

    def test_reasons_when_no_claim_is_verified(self):
        cases = [
            ([], NO_EVIDENCE),
            ([None], NOT_YET_REVIEWED),
            (["inconclusive"], REVIEWED_NOT_CONFIRMED),
            (["rejected"], EVIDENCE_REJECTED),
            (["rejected", "inconclusive", None], NOT_YET_REVIEWED),
        ]
        for statuses, expected_reason in cases:
            with self.subTest(statuses=statuses):
                claims = [Claim("Fictional value", fictional_evidence(status)) for status in statuses]
                resolution = resolve_claims(claims, ScopeRequest())

                self.assertFalse(resolution.value_found)
                self.assertIsNone(resolution.value)
                self.assertEqual(resolution.reason, expected_reason)

    def test_verified_claim_for_another_version_is_not_used(self):
        evidence = fictional_evidence(version_scope="specific", game_version_id=VERSION_W)

        resolution = resolve_claims([Claim("Fictional value", evidence)], ScopeRequest(version_id=VERSION_V))

        self.assertFalse(resolution.value_found)
        self.assertEqual(resolution.reason, NO_EVIDENCE_FOR_REQUEST)

    def test_unknown_scope_claims_that_differ_vary_but_do_not_conflict(self):
        claims = [
            Claim("Fictional A", fictional_evidence(version_scope="unknown")),
            Claim("Fictional B", fictional_evidence(version_scope="unknown")),
        ]

        resolution = resolve_claims(claims, ScopeRequest())

        self.assertFalse(resolution.value_found)
        self.assertEqual(resolution.reason, VALUES_VARY)


class WorkedConflictExampleTests(unittest.TestCase):
    """The worked example in docs/database-design.md.

    Claim A applies to all versions and shows X. Claim B applies only to
    version V and shows Y. Both are verified.
    """

    def setUp(self):
        self.claim_a = Claim("X", fictional_evidence(version_scope="all"))
        self.claim_b = Claim("Y", fictional_evidence(version_scope="specific", game_version_id=VERSION_V))

    def test_version_v_shows_conflicting_evidence_and_lists_both_sources(self):
        resolution = resolve_claims(
            [self.claim_a, self.claim_b], ScopeRequest(version_id=VERSION_V, platform_id=PLATFORM_P)
        )

        self.assertFalse(resolution.value_found)
        self.assertEqual(resolution.reason, CONFLICTING_EVIDENCE)
        self.assertEqual(resolution.evidence, [self.claim_a.evidence, self.claim_b.evidence])

    def test_another_version_does_not_use_the_disputed_broader_claim(self):
        resolution = resolve_claims(
            [self.claim_a, self.claim_b], ScopeRequest(version_id=VERSION_W, platform_id=PLATFORM_P)
        )

        self.assertFalse(resolution.value_found)
        self.assertEqual(resolution.reason, BROADER_CLAIM_DISPUTED)

    def test_no_version_shows_values_vary(self):
        resolution = resolve_claims([self.claim_a, self.claim_b], ScopeRequest())

        self.assertFalse(resolution.value_found)
        self.assertEqual(resolution.reason, VALUES_VARY)

    def test_neither_the_newest_nor_the_most_specific_claim_wins(self):
        self.claim_b.evidence.date_checked = "2099-01-01"

        resolution = resolve_claims(
            [self.claim_a, self.claim_b], ScopeRequest(version_id=VERSION_V, platform_id=PLATFORM_P)
        )

        self.assertFalse(resolution.value_found)

    def test_rejecting_claim_b_lets_claim_a_apply_everywhere(self):
        self.claim_b.evidence.review_status = "rejected"

        for version_id in [VERSION_V, VERSION_W]:
            with self.subTest(version_id=version_id):
                resolution = resolve_claims(
                    [self.claim_a, self.claim_b], ScopeRequest(version_id=version_id, platform_id=PLATFORM_P)
                )
                self.assertEqual(resolution.value, "X")
                self.assertEqual(resolution.evidence, [self.claim_a.evidence])

    def test_rejecting_claim_a_lets_claim_b_apply_to_version_v_only(self):
        self.claim_a.evidence.review_status = "rejected"

        resolution_v = resolve_claims([self.claim_a, self.claim_b], ScopeRequest(version_id=VERSION_V))
        resolution_w = resolve_claims([self.claim_a, self.claim_b], ScopeRequest(version_id=VERSION_W))

        self.assertEqual(resolution_v.value, "Y")
        self.assertFalse(resolution_w.value_found)

    def test_an_undisputed_agreeing_claim_is_still_used(self):
        # Claim C agrees with A for version W and conflicts with nothing.
        claim_c = Claim("X", fictional_evidence(version_scope="specific", game_version_id=VERSION_W))

        resolution = resolve_claims(
            [self.claim_a, self.claim_b, claim_c], ScopeRequest(version_id=VERSION_W, platform_id=PLATFORM_P)
        )

        self.assertEqual(resolution.value, "X")
        self.assertEqual(resolution.evidence, [claim_c.evidence])

    def test_claims_for_different_platforms_do_not_conflict(self):
        claim_on_p = Claim("X", fictional_evidence(platform_scope="specific", platform_id=PLATFORM_P))
        claim_elsewhere = Claim("Y", fictional_evidence(platform_scope="specific", platform_id=PLATFORM_P + 1))

        resolution = resolve_claims(
            [claim_on_p, claim_elsewhere], ScopeRequest(version_id=VERSION_V, platform_id=PLATFORM_P)
        )

        self.assertEqual(resolution.value, "X")


if __name__ == "__main__":
    unittest.main()
