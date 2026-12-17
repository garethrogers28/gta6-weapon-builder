"""Compare fictional builds in an isolated catalogue."""

from test_builds_api import BuildTestCase
from test_catalogue_api import send_request


class ComparisonTests(BuildTestCase):
    def setUp(self):
        super().setUp()
        self.other = self.catalogue.weapon(self.all_scope_evidence(), self.all_scope_evidence())
        self.a = {"weapon_id": self.weapon_id}
        self.b = {"weapon_id": self.other}

    def compare(self, expected=200, **scope):
        body = {"build_a": self.a, "build_b": self.b, **scope}
        status, result, _ = send_request("/builds/compare", method="POST", json_body=body)
        self.assertEqual(status, expected, result)
        return result

    def directed_scale(self, direction, evidence=None):
        return self.catalogue.add("rating_scales", {
            "description": f"Fictional {direction} scale",
            "better_direction": direction,
            "direction_evidence_id": evidence or self.all_scope_evidence(),
            "evidence_id": self.all_scope_evidence(),
        })

    def number(self, weapon, stat, text, scale):
        self.catalogue.rating(
            weapon, stat, evidence=self.all_scope_evidence(), presentation="value",
            display_value=text, numeric_value=text, scale_id=scale,
        )

    def test_different_weapons_match_by_identity_and_each_stat_has_its_own_direction(self):
        second = self.catalogue.stat("Fictional second stat")
        high = self.directed_scale("higher")
        low = self.directed_scale("lower")
        self.number(self.weapon_id, self.stat_id, "0.3", high)
        self.number(self.weapon_id, second, "2", low)
        self.number(self.other, second, "1", low)
        self.number(self.other, self.stat_id, "0.1", high)
        self.load()
        result = self.compare()
        self.assertTrue(result["comparison_valid"])
        self.assertNotIn("winner", result)
        rows = {row["stat_id"]: row for row in result["stats"]}
        self.assertEqual(rows[self.stat_id]["difference"], "0.2")
        self.assertEqual((rows[self.stat_id]["difference_a"], rows[self.stat_id]["difference_b"]), ("+0.2", "-0.2"))
        self.assertEqual(rows[self.stat_id]["winner"], "A")
        # Lower is better: A is one higher, so B has the better rating.
        self.assertEqual((rows[second]["difference_a"], rows[second]["difference_b"]), ("+1", "-1"))
        self.assertEqual(rows[second]["winner"], "B")
        # Community numerical ordering never applies to verified comparisons.
        self.assertIsNone(rows[self.stat_id]["higher_build"])
        self.assertIsNone(rows[second]["higher_build"])
        self.assertEqual(rows[second]["better_direction"], "lower")
        self.assertTrue(rows[second]["direction_evidence"])
        self.assertTrue(rows[second]["scale_evidence"])
        self.assertTrue(rows[second]["rating_b"]["evidence"])

    def test_same_weapon_calculated_and_recorded_ratings_remain_distinct(self):
        base = self.add_base_rating()
        first, first_set = self.add_attachment("Fictional Blue")
        second, second_set = self.add_attachment("Fictional Gold")
        self.add_change(first_set, base)
        self.add_effect(second_set, "final_rating", final_display_value="14", final_numeric_value="14",
                        final_scale_id=self.scale_id)
        self.a["attachment_ids"] = [first]
        self.b = {"weapon_id": self.weapon_id, "attachment_ids": [second]}
        self.load()
        [row] = self.compare()["stats"]
        self.assertEqual(row["rating_a"]["value_source"], "calculated")
        self.assertIsNone(row["rating_a"]["value"]["display_value"])
        self.assertEqual(row["rating_b"]["value_source"], "recorded_final_rating")
        self.assertEqual(row["difference"], "-0.25")
        self.assertIsNone(row["winner"])
        self.assertIn("direction", row["reason"])

    def test_equality_needs_no_direction(self):
        self.number(self.weapon_id, self.stat_id, "0.00", self.scale_id)
        self.number(self.other, self.stat_id, "0", self.scale_id)
        self.load()
        [row] = self.compare()["stats"]
        self.assertEqual((row["difference"], row["winner"]), ("0", "No difference"))
        self.assertEqual((row["difference_a"], row["difference_b"]), ("0", "0"))

    def test_missing_different_and_unverified_scales_keep_displayed_values(self):
        other_scale = self.catalogue.scale("Other fictional scale")
        pending = self.catalogue.scale("Pending fictional scale", self.catalogue.evidence(review=None))
        for index, scale in enumerate([None, other_scale, pending]):
            stat = self.stat_id if not index else self.catalogue.stat(f"Fictional stat {index}")
            self.number(self.weapon_id, stat, "1", self.scale_id)
            self.number(self.other, stat, "2", scale)
        self.load()
        for row in self.compare()["stats"]:
            self.assertEqual(row["rating_b"]["value"]["display_text"], "2")
            self.assertIsNone(row["difference"])
            self.assertIsNone(row["difference_a"])
            self.assertIsNone(row["difference_b"])
            self.assertIsNone(row["winner"])
            self.assertIn("scale", row["reason"])

    def test_missing_conflicting_and_bar_only_ratings_do_not_compare(self):
        bar = self.catalogue.stat("Fictional bar")
        conflict = self.catalogue.stat("Fictional conflict")
        for stat in [self.stat_id, bar, conflict]:
            self.number(self.weapon_id, stat, "3", self.scale_id)
        self.catalogue.rating(self.other, bar, presentation="bar")
        for text in ["4", "5"]:
            self.number(self.other, conflict, text, self.scale_id)
        self.load()
        rows = self.compare()["stats"]
        self.assertEqual(len(rows), 3)
        for row in rows:
            self.assertIsNone(row["winner"])
            self.assertIsNone(row["difference"])
            self.assertIn("Build B", row["reason"])

    def test_direction_requires_current_evidence_for_both_scope_dimensions(self):
        v, w = self.catalogue.version("Fictional V"), self.catalogue.version("Fictional W")
        p, q = self.catalogue.platform("Fictional P"), self.catalogue.platform("Fictional Q")
        scale = self.directed_scale("lower", self.catalogue.evidence(version=v, platform=p))
        self.number(self.weapon_id, self.stat_id, "1", scale)
        self.number(self.other, self.stat_id, "2", scale)
        self.load()
        self.assertEqual(self.compare(version_id=v, platform_id=p)["stats"][0]["winner"], "A")
        for version, platform in [(w, p), (v, q)]:
            [row] = self.compare(version_id=version, platform_id=platform)["stats"]
            self.assertEqual(row["difference"], "-1")
            self.assertEqual((row["difference_a"], row["difference_b"]), ("-1", "+1"))
            self.assertIsNone(row["winner"])
            self.assertIsNone(row["higher_build"])
            self.assertIsNone(row["direction_evidence"])

    def test_incompatible_build_blocks_comparison(self):
        one, _ = self.add_attachment("Fictional One")
        two, _ = self.add_attachment("Fictional Two")
        pair = self.catalogue.attachment_set(self.weapon_id, [one, two])
        self.catalogue.compatibility(pair, "incompatible")
        self.a["attachment_ids"] = [one, two]
        self.load()
        result = self.compare()
        self.assertFalse(result["comparison_valid"])
        self.assertFalse(result["build_a"]["build_valid"])
        self.assertIsNone(result["stats"][0]["difference"])
        self.assertIsNone(result["stats"][0]["winner"])

    def test_agreed_display_with_disputed_numbers_is_not_compared(self):
        self.number(self.weapon_id, self.stat_id, "3", self.scale_id)
        self.catalogue.rating(self.weapon_id, self.stat_id, evidence=self.all_scope_evidence(),
                              presentation="value", display_value="3", numeric_value="4", scale_id=self.scale_id)
        self.number(self.other, self.stat_id, "3", self.scale_id)
        self.load()
        [row] = self.compare()["stats"]
        self.assertEqual(row["rating_a"]["value"]["display_text"], "3")
        self.assertIsNone(row["difference"])
        self.assertIsNone(row["winner"])

    def test_rejected_direction_does_not_hide_an_exact_high_precision_difference(self):
        evidence = self.all_scope_evidence()
        self.catalogue.review(evidence, "rejected", "2025-02-01")
        scale = self.directed_scale("higher", evidence)
        self.number(self.weapon_id, self.stat_id, "1", scale)
        self.number(self.other, self.stat_id, "1." + "0" * 30 + "1", scale)
        self.load()
        [row] = self.compare()["stats"]
        self.assertEqual(row["difference"], "-0." + "0" * 30 + "1")
        self.assertEqual(row["difference_b"], "+0." + "0" * 30 + "1")
        self.assertIsNone(row["winner"])
        self.assertIsNone(row["direction_evidence"])

    def test_invalid_selections_and_separate_scopes_are_rejected(self):
        self.load()
        self.compare(expected=422, platform_id=999)
        for changes in [{"attachment_ids": [1, 1]}, {"attachment_ids": [999]}, {"version_id": None}]:
            self.b = {"weapon_id": self.other, **changes}
            self.compare(expected=422)
        self.b = {"weapon_id": 999}
        self.compare(expected=404)
