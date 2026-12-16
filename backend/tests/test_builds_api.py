"""Tests for POST /builds/evaluate.

Each test loads a small, clearly fictional catalogue into a temporary
database. Nothing here describes GTA 6.
"""

import unittest

from test_catalogue_api import CatalogueApiTestCase, send_request

from app.services.builds import (
    BASE_NOT_ON_SAME_SCALE,
    BASE_NOT_VERIFIED,
    COMBINATION_NOT_VERIFIED,
    EFFECT_BASE_NOT_CURRENT,
    EFFECT_NOT_ESTABLISHED,
    EFFECT_NOT_RESEARCHED,
    METHOD_NOT_ESTABLISHED,
    NO_COMBINATION_RECORD,
    NOT_EXACT,
    NOT_POSSIBLE_IN_GAME,
    SCALE_NOT_VERIFIED,
    SOURCES_DIFFER,
    UNCHANGED_BASE_NOT_VERIFIED,
)
from app.services.evidence import (
    NO_EVIDENCE_FOR_REQUEST,
    NOT_YET_REVIEWED,
    VALUES_VARY,
)


class BuildTestCase(CatalogueApiTestCase):
    """A fictional weapon with one stat, whose base rating is 12.50 on a verified scale.

    Facts the tests do not vary apply to all versions and platforms, so they
    stay visible when a test requests a specific version.
    """

    def setUp(self):
        super().setUp()
        self.weapon_id = self.catalogue.weapon(
            appearance=self.all_scope_evidence(), base_weapon=self.all_scope_evidence()
        )
        self.stat_id = self.catalogue.stat("Fictional Stat", evidence=self.all_scope_evidence())
        self.scale_id = self.catalogue.scale("Fictional scale")

    def all_scope_evidence(self):
        return self.catalogue.evidence(version="all", platform="all")

    def add_base_rating(self, **values):
        if not values:
            values = {
                "presentation": "value",
                "display_value": "12.50",
                "numeric_value": "12.50",
                "scale_id": self.scale_id,
            }
        return self.catalogue.rating(self.weapon_id, self.stat_id, **values)

    def add_attachment(self, name, finding="compatible", review="verified"):
        """Add an attachment in its own set. Returns (attachment id, set id)."""
        attachment_id = self.catalogue.attachment(name, evidence=self.all_scope_evidence())
        attachment_set_id = self.catalogue.attachment_set(self.weapon_id, [attachment_id])
        compatibility_evidence = self.catalogue.evidence(review=review, version="all", platform="all")
        self.catalogue.compatibility(attachment_set_id, finding, evidence=compatibility_evidence)
        return attachment_id, attachment_set_id

    def add_effect(self, attachment_set_id, effect_kind, evidence=None, **values):
        return self.catalogue.effect(self.weapon_id, attachment_set_id, self.stat_id, effect_kind, evidence, **values)

    def add_change(self, attachment_set_id, base_rating_id, change="1.25", scale_id="default", method=True, **values):
        """Add a numeric_change effect. By default it has a verified scale and add_to_base method."""
        if scale_id == "default":
            scale_id = self.scale_id
        record = {"change_display_value": f"+{change}", "change_value": change}
        if scale_id is not None:
            record["change_scale_id"] = scale_id
        if method:
            record.update(
                base_rating_id=base_rating_id,
                calculation_method="add_to_base",
                method_evidence_id=self.catalogue.evidence(review=method if isinstance(method, str) else "verified"),
            )
        record.update(values)
        return self.add_effect(attachment_set_id, "numeric_change", **record)

    def evaluate(self, attachment_ids=(), expected_status=200, **extra_fields):
        body = {"weapon_id": self.weapon_id, "attachment_ids": list(attachment_ids)}
        body.update(extra_fields)
        status_code, response, _ = send_request("/builds/evaluate", method="POST", json_body=body)
        self.assertEqual(status_code, expected_status, response)
        return response

    def evaluate_stat(self, attachment_ids=(), **extra_fields):
        """Evaluate the build and return the rating for the one fictional stat."""
        [rating] = self.evaluate(attachment_ids, **extra_fields)["ratings"]
        return rating


class InvalidBuildRequestTests(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.confirmed_id, _ = self.add_attachment("Fictional Confirmed")
        self.unverified_id, _ = self.add_attachment("Fictional Unverified", review=None)
        self.incompatible_id, _ = self.add_attachment("Fictional Incompatible", finding="incompatible")
        self.unconfirmed_weapon_id = self.catalogue.weapon(appearance=self.catalogue.evidence(review="inconclusive"))
        self.load()

    def post(self, body, expected_status):
        status_code, response, _ = send_request("/builds/evaluate", method="POST", json_body=body)
        self.assertEqual(status_code, expected_status, response)
        return response

    def test_rejects_badly_formed_requests(self):
        cases = {
            "missing weapon": {"attachment_ids": []},
            "weapon id as text": {"weapon_id": str(self.weapon_id)},
            "attachment ids not a list": {"weapon_id": self.weapon_id, "attachment_ids": self.confirmed_id},
            "attachment id as text": {"weapon_id": self.weapon_id, "attachment_ids": [str(self.confirmed_id)]},
            "unexpected field": {"weapon_id": self.weapon_id, "saved": True},
        }
        for description, body in cases.items():
            with self.subTest(case=description):
                self.post(body, expected_status=422)

    def test_rejects_duplicate_selections_instead_of_dropping_them(self):
        body = {"weapon_id": self.weapon_id, "attachment_ids": [self.confirmed_id, self.confirmed_id]}
        response = self.post(body, expected_status=422)
        self.assertIn("selected more than once", response["detail"][0]["msg"])

    def test_unknown_and_unconfirmed_weapons_are_not_found(self):
        for weapon_id in [999, self.unconfirmed_weapon_id]:
            with self.subTest(weapon_id=weapon_id):
                self.post({"weapon_id": weapon_id}, expected_status=404)

    def test_rejects_an_unverified_version(self):
        response = self.evaluate(expected_status=422, version_id=999)
        self.assertEqual(response["detail"], "No verified game version has id 999.")

    def test_rejects_attachments_that_cannot_be_selected(self):
        cases = {
            "unknown attachment": (999, "is not a verified individual attachment"),
            "unverified compatibility": (self.unverified_id, "its compatibility is unverified"),
            "incompatible": (self.incompatible_id, "its compatibility is incompatible"),
        }
        for description, (attachment_id, expected_message) in cases.items():
            with self.subTest(case=description):
                response = self.evaluate([self.confirmed_id, attachment_id], expected_status=422)
                self.assertIn(expected_message, response["detail"])


class AttachmentForAnotherWeaponTests(BuildTestCase):
    def test_an_attachment_confirmed_only_for_another_weapon_cannot_be_selected(self):
        other_weapon_id = self.catalogue.weapon()
        attachment_id = self.catalogue.attachment("Fictional Other Weapon Attachment")
        other_set_id = self.catalogue.attachment_set(other_weapon_id, [attachment_id])
        self.catalogue.compatibility(other_set_id, "compatible")
        self.load()

        self.evaluate([attachment_id], expected_status=422)

    def test_an_attachment_confirmed_only_for_another_version_cannot_be_selected(self):
        version_v = self.catalogue.version("Fictional version V")
        version_w = self.catalogue.version("Fictional version W")
        attachment_id = self.catalogue.attachment("Fictional V Attachment", evidence=self.all_scope_evidence())
        set_id = self.catalogue.attachment_set(self.weapon_id, [attachment_id])
        self.catalogue.compatibility(set_id, "compatible", evidence=self.catalogue.evidence(version=version_v))
        self.load()

        self.evaluate([attachment_id], version_id=version_v)
        self.evaluate([attachment_id], expected_status=422, version_id=version_w)


class NoAttachmentTests(BuildTestCase):
    def test_without_attachments_the_build_uses_the_verified_base_rating(self):
        self.add_base_rating()
        self.load()

        build = self.evaluate()
        [rating] = build["ratings"]

        self.assertEqual(build["combination"]["status"], "no_attachments")
        self.assertTrue(build["build_valid"])
        self.assertEqual(build["selected_attachments"], [])
        self.assertEqual(rating["value"]["display_text"], "12.50")
        self.assertEqual(rating["value_source"], "base_rating")
        self.assertEqual(rating["evidence"], rating["base_rating"]["evidence"])

    def test_without_attachments_an_unavailable_base_rating_stays_unavailable(self):
        self.add_base_rating(
            presentation="value", display_value="12.50", evidence=self.catalogue.evidence(review=None)
        )
        self.load()

        rating = self.evaluate_stat()
        self.assertFalse(rating["available"])
        self.assertIsNone(rating["value"])
        self.assertEqual(rating["reason"], NOT_YET_REVIEWED)


class SingleAttachmentEffectTests(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.attachment_id, self.set_id = self.add_attachment("Fictional Attachment")

    def test_a_verified_final_rating_is_shown_exactly(self):
        self.add_base_rating()
        self.add_effect(self.set_id, "final_rating", final_display_value="14.00", final_numeric_value="14.00", final_scale_id=self.scale_id)
        self.load()

        build = self.evaluate([self.attachment_id])
        [rating] = build["ratings"]

        self.assertEqual(build["combination"]["status"], "single_attachment")
        self.assertEqual([option["attachment_id"] for option in build["selected_attachments"]], [self.attachment_id])
        self.assertEqual(rating["value"]["display_text"], "14.00")
        self.assertEqual(rating["value_source"], "recorded_final_rating")
        self.assertTrue(rating["value"]["scale_verified"])
        self.assertEqual(rating["base_rating"]["value"]["display_text"], "12.50")
        self.assertEqual(len(rating["evidence"]), 1)

    def test_a_verified_unchanged_effect_uses_the_base_rating(self):
        base_rating_id = self.add_base_rating()
        self.add_effect(self.set_id, "unchanged", base_rating_id=base_rating_id)
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertEqual(rating["value"]["display_text"], "12.50")
        self.assertEqual(rating["value_source"], "base_rating")
        self.assertEqual(rating["effect_kind"], "unchanged")

    def test_unchanged_is_unavailable_when_the_base_rating_is_not_verified(self):
        self.add_effect(self.set_id, "unchanged")
        self.load()

        self.assertEqual(self.evaluate_stat([self.attachment_id])["reason"], UNCHANGED_BASE_NOT_VERIFIED)

    def test_unchanged_is_unavailable_when_it_refers_to_a_base_rating_that_was_rejected(self):
        rejected_base_id = self.add_base_rating(
            presentation="value", display_value="12.50", evidence=self.catalogue.evidence(review="rejected")
        )
        self.add_base_rating(presentation="value", display_value="12.50")
        self.add_effect(self.set_id, "unchanged", base_rating_id=rejected_base_id)
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertTrue(rating["base_rating"]["available"])
        self.assertEqual(rating["reason"], EFFECT_BASE_NOT_CURRENT)

    def test_a_missing_effect_never_means_unchanged(self):
        self.add_base_rating()
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertFalse(rating["available"])
        self.assertIsNone(rating["value"])
        self.assertEqual(rating["reason"], EFFECT_NOT_RESEARCHED)

    def test_an_unknown_effect_is_reported_as_reviewed_but_not_established(self):
        self.add_base_rating()
        self.add_effect(self.set_id, "unknown")
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertEqual(rating["reason"], EFFECT_NOT_ESTABLISHED)
        self.assertEqual(rating["effect_kind"], "unknown")

    def test_an_unreviewed_effect_is_not_used(self):
        self.add_base_rating()
        self.add_effect(self.set_id, "final_rating", evidence=self.catalogue.evidence(review=None), final_display_value="14.00")
        self.load()

        self.assertEqual(self.evaluate_stat([self.attachment_id])["reason"], NOT_YET_REVIEWED)

    def test_conflicting_verified_effects_are_not_used(self):
        self.add_base_rating()
        self.add_effect(
            self.set_id, "final_rating", evidence=self.catalogue.evidence(version="all", platform="all"), final_display_value="14.00"
        )
        self.add_effect(self.set_id, "unchanged", evidence=self.catalogue.evidence(version="all", platform="all"))
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertFalse(rating["available"])
        self.assertEqual(rating["reason"], VALUES_VARY)
        self.assertEqual(len(rating["evidence"]), 2)

    def test_an_effect_verified_for_another_version_is_not_used(self):
        version_v = self.catalogue.version("Fictional version V")
        version_w = self.catalogue.version("Fictional version W")
        self.add_base_rating(presentation="value", display_value="12.50", evidence=self.catalogue.evidence(version="all", platform="all"))
        self.add_effect(self.set_id, "final_rating", evidence=self.catalogue.evidence(version=version_v), final_display_value="14.00")
        self.load()

        self.assertEqual(self.evaluate_stat([self.attachment_id], version_id=version_v)["value"]["display_text"], "14.00")
        self.assertEqual(self.evaluate_stat([self.attachment_id], version_id=version_w)["reason"], NO_EVIDENCE_FOR_REQUEST)


class NumericChangeTests(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.attachment_id, self.set_id = self.add_attachment("Fictional Attachment")

    def test_a_fully_verified_change_is_calculated_and_labelled(self):
        base_rating_id = self.add_base_rating()
        self.add_change(self.set_id, base_rating_id)
        self.load()

        rating = self.evaluate_stat([self.attachment_id])

        self.assertTrue(rating["available"])
        self.assertEqual(rating["value"]["display_text"], "13.75")
        self.assertEqual(rating["value_source"], "calculated")
        # A calculated value is never presented as something the game displayed.
        self.assertIsNone(rating["value"]["display_value"])
        self.assertEqual(rating["displayed_change"]["display_text"], "+1.25")
        self.assertTrue(rating["displayed_change"]["method_verified"])
        self.assertEqual(len(rating["displayed_change"]["method_evidence"]), 1)

    def test_calculations_use_exact_decimal_arithmetic(self):
        base_rating_id = self.add_base_rating(
            presentation="value", display_value="0.1", numeric_value="0.1", scale_id=self.scale_id
        )
        self.add_change(self.set_id, base_rating_id, change="0.2")
        self.load()

        # Floating-point arithmetic would give 0.30000000000000004.
        self.assertEqual(self.evaluate_stat([self.attachment_id])["value"]["display_text"], "0.3")

    def test_a_result_that_would_need_rounding_is_not_calculated(self):
        long_number = "1" + "0" * 100
        base_rating_id = self.add_base_rating(
            presentation="value", display_value=long_number, numeric_value=long_number, scale_id=self.scale_id
        )
        self.add_change(self.set_id, base_rating_id, change="0.1")
        self.load()

        rating = self.evaluate_stat([self.attachment_id])
        self.assertFalse(rating["available"])
        self.assertEqual(rating["reason"], NOT_EXACT)

    def test_a_change_is_shown_but_not_applied_when_a_rule_is_not_met(self):
        cases = {
            "no scale recorded": ({"scale_id": None}, SCALE_NOT_VERIFIED),
            "scale not verified": ({"scale_id": "unverified"}, SCALE_NOT_VERIFIED),
            "no method recorded": ({"method": False}, METHOD_NOT_ESTABLISHED),
            "method evidence inconclusive": ({"method": "inconclusive"}, METHOD_NOT_ESTABLISHED),
            "base on a different scale": ({"scale_id": "other"}, BASE_NOT_ON_SAME_SCALE),
        }
        for description, (options, expected_reason) in cases.items():
            with self.subTest(case=description):
                self.setUp()
                base_rating_id = self.add_base_rating()
                if options.get("scale_id") == "unverified":
                    options["scale_id"] = self.catalogue.scale("Fictional unverified scale", evidence=self.catalogue.evidence(review=None))
                if options.get("scale_id") == "other":
                    options["scale_id"] = self.catalogue.scale("Fictional other scale")
                self.add_change(self.set_id, base_rating_id, **options)
                self.load()

                rating = self.evaluate_stat([self.attachment_id])

                self.assertFalse(rating["available"])
                self.assertIsNone(rating["value"])
                self.assertEqual(rating["reason"], expected_reason)
                self.assertEqual(rating["displayed_change"]["display_text"], "+1.25")

    def test_a_change_is_not_applied_to_an_unverified_or_bar_base_rating(self):
        cases = {
            "base not reviewed": ({"presentation": "value", "display_value": "12.50", "numeric_value": "12.50", "evidence": "unreviewed"}, BASE_NOT_VERIFIED),
            "base shown as a bar": ({"presentation": "bar"}, BASE_NOT_ON_SAME_SCALE),
            "base without a scale": ({"presentation": "value", "display_value": "12.50", "numeric_value": "12.50"}, BASE_NOT_ON_SAME_SCALE),
        }
        for description, (base_values, expected_reason) in cases.items():
            with self.subTest(case=description):
                self.setUp()
                if base_values.get("evidence") == "unreviewed":
                    base_values["evidence"] = self.catalogue.evidence(review=None)
                base_rating_id = self.add_base_rating(**base_values)
                self.add_change(self.set_id, base_rating_id)
                self.load()

                self.assertEqual(self.evaluate_stat([self.attachment_id])["reason"], expected_reason)

    def test_a_change_recorded_against_a_rejected_base_rating_is_not_applied(self):
        rejected_base_id = self.add_base_rating(
            presentation="value", display_value="12.50", numeric_value="12.50", scale_id=self.scale_id,
            evidence=self.catalogue.evidence(review="rejected"),
        )
        self.add_base_rating()
        self.add_change(self.set_id, rejected_base_id)
        self.load()

        self.assertEqual(self.evaluate_stat([self.attachment_id])["reason"], EFFECT_BASE_NOT_CURRENT)

    def test_agreeing_sources_with_different_numbers_are_shown_but_not_applied(self):
        base_rating_id = self.add_base_rating()
        self.add_change(self.set_id, base_rating_id, change="1.25")
        # Same displayed text, but a different recorded number.
        self.add_change(self.set_id, base_rating_id, change="1.5", change_display_value="+1.25")
        self.load()

        rating = self.evaluate_stat([self.attachment_id])

        self.assertEqual(rating["reason"], SOURCES_DIFFER)
        self.assertEqual(rating["displayed_change"]["display_text"], "+1.25")
        self.assertFalse(rating["displayed_change"]["details_agree"])
        self.assertIsNone(rating["displayed_change"]["change_value"])


class CombinationTests(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.first_id, self.first_set_id = self.add_attachment("Fictional First")
        self.second_id, self.second_set_id = self.add_attachment("Fictional Second")
        self.base_rating_id = self.add_base_rating()
        # Individual effects that must never be combined.
        self.add_effect(self.first_set_id, "final_rating", final_display_value="14.00")
        self.add_change(self.second_set_id, self.base_rating_id)

    def add_combination(self, finding=None, review="verified"):
        combination_set_id = self.catalogue.attachment_set(self.weapon_id, [self.first_id, self.second_id])
        if finding is not None:
            self.catalogue.compatibility(combination_set_id, finding, evidence=self.catalogue.evidence(review=review))
        return combination_set_id

    def test_a_combination_with_no_record_is_not_verified_and_effects_are_never_combined(self):
        self.load()

        build = self.evaluate([self.first_id, self.second_id])

        self.assertEqual(build["combination"]["status"], "combination_not_verified")
        self.assertEqual(build["combination"]["label"], "Combination not verified")
        self.assertEqual(build["combination"]["reason"], NO_COMBINATION_RECORD)
        self.assertTrue(build["build_valid"])
        [rating] = build["ratings"]
        self.assertFalse(rating["available"])
        self.assertEqual(rating["reason"], COMBINATION_NOT_VERIFIED)
        self.assertEqual(rating["base_rating"]["value"]["display_text"], "12.50")

    def test_effects_recorded_for_an_unverified_combination_are_not_used(self):
        cases = {
            "no compatibility finding": (None, "verified", NO_COMBINATION_RECORD),
            "compatibility not reviewed": ("compatible", None, NOT_YET_REVIEWED),
            "compatibility undetermined": ("undetermined", "verified", "Compatibility reviewed; not established"),
        }
        for description, (finding, review, expected_reason) in cases.items():
            with self.subTest(case=description):
                self.setUp()
                combination_set_id = self.add_combination(finding, review)
                self.add_effect(combination_set_id, "final_rating", final_display_value="20.00")
                self.load()

                build = self.evaluate([self.first_id, self.second_id])

                self.assertEqual(build["combination"]["status"], "combination_not_verified")
                self.assertEqual(build["combination"]["reason"], expected_reason)
                self.assertEqual(build["ratings"][0]["reason"], COMBINATION_NOT_VERIFIED)

    def test_conflicting_combination_evidence_is_not_verified(self):
        combination_set_id = self.add_combination()
        for finding in ["compatible", "incompatible"]:
            self.catalogue.compatibility(
                combination_set_id, finding, evidence=self.catalogue.evidence(version="all", platform="all")
            )
        self.load()

        version_id_free_build = self.evaluate([self.first_id, self.second_id])
        self.assertEqual(version_id_free_build["combination"]["status"], "combination_not_verified")
        self.assertEqual(version_id_free_build["combination"]["reason"], VALUES_VARY)
        self.assertEqual(len(version_id_free_build["combination"]["evidence"]), 2)

    def test_a_verified_combination_uses_only_its_own_recorded_effects(self):
        combination_set_id = self.add_combination("compatible")
        self.add_effect(combination_set_id, "final_rating", final_display_value="20.00")
        self.load()

        build = self.evaluate([self.first_id, self.second_id])

        self.assertEqual(build["combination"]["status"], "combination_verified")
        self.assertEqual(build["combination"]["label"], "Combination verified")
        self.assertEqual(build["ratings"][0]["value"]["display_text"], "20.00")

    def test_a_verified_combination_without_its_own_effect_is_not_researched(self):
        self.add_combination("compatible")
        self.load()

        rating = self.evaluate_stat([self.first_id, self.second_id])
        self.assertEqual(rating["reason"], EFFECT_NOT_RESEARCHED)

    def test_the_selection_order_does_not_matter(self):
        combination_set_id = self.add_combination("compatible")
        self.add_effect(combination_set_id, "final_rating", final_display_value="20.00")
        self.load()

        rating = self.evaluate_stat([self.second_id, self.first_id])
        self.assertEqual(rating["value"]["display_text"], "20.00")

    def test_an_incompatible_combination_is_not_a_valid_build(self):
        combination_set_id = self.add_combination("incompatible")
        self.add_effect(combination_set_id, "final_rating", final_display_value="20.00")
        self.load()

        build = self.evaluate([self.first_id, self.second_id])

        self.assertEqual(build["combination"]["status"], "combination_not_possible")
        self.assertEqual(build["combination"]["label"], NOT_POSSIBLE_IN_GAME)
        self.assertFalse(build["build_valid"])
        self.assertEqual(build["ratings"][0]["reason"], NOT_POSSIBLE_IN_GAME)
        self.assertIsNone(build["ratings"][0]["value"])


if __name__ == "__main__":
    unittest.main()
