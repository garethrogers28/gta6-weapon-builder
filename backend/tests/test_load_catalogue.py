"""Tests for loading catalogue JSON files into the database.

Every test loads into its own temporary database. All records are clearly
fictional and exist only to exercise the loading rules; none describe GTA 6.
"""

import contextlib
import io
import json
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from app.db.initialise import initialise_database
from app.db.load_catalogue import CatalogueLoadError, load_catalogue, main

ALL_TABLES = [
    "evidence",
    "evidence_reviews",
    "game_versions",
    "platforms",
    "weapons",
    "weapon_names",
    "categories",
    "weapon_categories",
    "stat_definitions",
    "rating_scales",
    "base_ratings",
    "attachments",
    "attachment_sets",
    "attachment_set_members",
    "attachment_compatibility",
    "attachment_effects",
    "weapon_images",
]

PAST_DATE = "2025-01-15"


def fictional_evidence(evidence_id, **changes):
    evidence = {
        "id": evidence_id,
        "source_name": "Fictional test source",
        "source_url": f"https://example.invalid/source/{evidence_id}",
        "source_type": "community_source",
        "version_scope": "unknown",
        "platform_scope": "unknown",
    }
    evidence.update(changes)
    return evidence


def fictional_catalogue():
    """Return a small valid file with at least one record for every table.

    Evidence ids 1 to 17 each support exactly one fact. Evidence 11 is scoped
    to the version and platform that the same file adds, which only works
    because foreign keys are checked at the end of the load.
    """
    evidence = [fictional_evidence(evidence_id) for evidence_id in range(1, 18)]
    evidence[10] = fictional_evidence(
        11,
        version_scope="specific",
        game_version_id=1,
        platform_scope="specific",
        platform_id=1,
    )

    return {
        "evidence": evidence,
        "game_versions": [{"id": 1, "label": "Fictional version 1.0", "evidence_id": 1}],
        "platforms": [{"id": 1, "name": "Fictional platform", "evidence_id": 2}],
        "evidence_reviews": [
            {"id": 1, "evidence_id": 1, "review_status": "verified", "date_checked": PAST_DATE},
            {"id": 2, "evidence_id": 17, "review_status": "verified", "date_checked": PAST_DATE},
        ],
        "weapons": [{"id": 1, "appearance_evidence_id": 3, "base_weapon_evidence_id": 4}],
        "weapon_names": [
            {"id": 1, "weapon_id": 1, "name": "Fictional Test Pistol", "evidence_id": 5}
        ],
        "categories": [{"id": 1, "name": "Fictional Category", "evidence_id": 6}],
        "weapon_categories": [{"id": 1, "weapon_id": 1, "category_id": 1, "evidence_id": 7}],
        "stat_definitions": [{"id": 1, "display_name": "Fictional Stat", "evidence_id": 8}],
        "rating_scales": [
            {
                "id": 1,
                "description": "Fictional test scale",
                "better_direction": "higher",
                "direction_evidence_id": 10,
                "evidence_id": 9,
            }
        ],
        "base_ratings": [
            {
                "id": 1,
                "weapon_id": 1,
                "stat_id": 1,
                "presentation": "value",
                "display_value": "12.50",
                "numeric_value": "12.50",
                "scale_id": 1,
                "evidence_id": 11,
            }
        ],
        "attachments": [{"id": 1, "name": "Fictional Test Scope", "evidence_id": 12}],
        "attachment_sets": [{"id": 1, "weapon_id": 1, "attachment_ids": [1]}],
        "attachment_compatibility": [
            {"id": 1, "attachment_set_id": 1, "finding": "compatible", "evidence_id": 13}
        ],
        "attachment_effects": [
            {
                "id": 1,
                "weapon_id": 1,
                "attachment_set_id": 1,
                "stat_id": 1,
                "effect_kind": "numeric_change",
                "base_rating_id": 1,
                "change_display_value": "+5",
                "change_value": "5",
                "change_scale_id": 1,
                "calculation_method": "add_to_base",
                "method_evidence_id": 15,
                "evidence_id": 14,
            }
        ],
        "weapon_images": [
            {
                "id": 1,
                "weapon_id": 1,
                "asset_ref": "images/fictional-test-pistol.png",
                "image_type": "artwork",
                "is_main": True,
                "usage_permission": "allowed",
                "permission_terms": "Fictional test terms",
                "image_evidence_id": 16,
                "permission_evidence_id": 17,
            }
        ],
    }


def fictional_weapon_name(name_id, evidence_id):
    return {"id": name_id, "weapon_id": 1, "name": "Fictional Other Name", "evidence_id": evidence_id}


class CatalogueLoadingTestCase(unittest.TestCase):
    """Gives each test an empty catalogue database in a temporary folder."""

    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.temporary_folder = Path(temporary_directory.name)
        self.database_path = self.temporary_folder / "test_catalogue.db"
        initialise_database(self.database_path)
        self.files_written = 0

    def write_file(self, catalogue):
        self.files_written += 1
        file_path = self.temporary_folder / f"catalogue_{self.files_written}.json"
        file_path.write_text(json.dumps(catalogue), encoding="utf-8")
        return file_path

    def load(self, catalogue):
        return load_catalogue(self.write_file(catalogue), self.database_path)

    def assert_load_fails(self, catalogue, expected_problem):
        """Check the load fails and that one reported problem contains the given text."""
        with self.assertRaises(CatalogueLoadError) as context:
            self.load(catalogue)

        problems = context.exception.problems
        matching_problems = [problem for problem in problems if expected_problem in problem]
        self.assertTrue(matching_problems, f"{expected_problem!r} not found in {problems}")
        return problems

    def query(self, sql, parameters=()):
        connection = sqlite3.connect(self.database_path)
        try:
            return connection.execute(sql, parameters).fetchall()
        finally:
            connection.close()

    def count_rows(self, table):
        return self.query(f"SELECT count(*) FROM {table}")[0][0]

    def count_all_rows(self):
        counts = {}
        for table in ALL_TABLES:
            counts[table] = self.count_rows(table)
        return counts


class SuccessfulLoadTests(CatalogueLoadingTestCase):
    def test_loads_records_into_every_table(self):
        counts = self.load(fictional_catalogue())

        for table in ALL_TABLES:
            with self.subTest(table=table):
                self.assertGreater(self.count_rows(table), 0)
        self.assertEqual(counts["evidence"], 17)
        self.assertEqual(counts["evidence_reviews"], 2)

    def test_decimal_text_is_stored_exactly_as_written(self):
        self.load(fictional_catalogue())

        stored_values = self.query("SELECT display_value, numeric_value FROM base_ratings")
        self.assertEqual(stored_values, [("12.50", "12.50")])

    def test_main_image_flag_is_stored_as_zero_or_one(self):
        catalogue = fictional_catalogue()
        catalogue["evidence"].append(fictional_evidence(18))
        catalogue["weapon_images"].append(
            {
                "id": 2,
                "weapon_id": 1,
                "asset_ref": "images/fictional-second.png",
                "image_type": "screenshot",
                "is_main": False,
                "usage_permission": "unknown",
                "image_evidence_id": 18,
            }
        )
        self.load(catalogue)

        self.assertEqual(self.query("SELECT id, is_main FROM weapon_images ORDER BY id"), [(1, 1), (2, 0)])


class AddingToExistingCatalogueTests(CatalogueLoadingTestCase):
    def setUp(self):
        super().setUp()
        self.load(fictional_catalogue())

    def test_adds_new_facts_and_reviews_that_refer_to_existing_records(self):
        self.load(
            {
                "evidence": [fictional_evidence(100)],
                "weapon_names": [fictional_weapon_name(2, 100)],
                "evidence_reviews": [
                    {
                        "id": 3,
                        "evidence_id": 5,
                        "review_status": "inconclusive",
                        "date_checked": PAST_DATE,
                        "notes": "Fictional note: the source was unclear.",
                    }
                ],
            }
        )

        self.assertEqual(self.count_rows("weapon_names"), 2)
        self.assertEqual(self.count_rows("evidence_reviews"), 3)

    def test_a_later_review_is_added_alongside_the_earlier_one(self):
        later_review = {
            "id": 3,
            "evidence_id": 1,
            "review_status": "rejected",
            "date_checked": "2025-02-01",
            "notes": "Fictional note: a later check found the claim was wrong.",
        }
        self.load({"evidence_reviews": [later_review]})

        reviews = self.query(
            "SELECT id, review_status FROM evidence_reviews WHERE evidence_id = 1 ORDER BY id"
        )
        self.assertEqual(reviews, [(1, "verified"), (3, "rejected")])

    def test_rejects_reusing_an_existing_id_and_keeps_the_original_record(self):
        replacement = fictional_evidence(1, source_name="Fictional replacement source")

        self.assert_load_fails(
            {"evidence": [replacement]},
            "evidence id 1: this id is already in use. Existing records cannot be overwritten.",
        )
        self.assertEqual(
            self.query("SELECT source_name FROM evidence WHERE id = 1"),
            [("Fictional test source",)],
        )

    def test_rejects_new_fact_that_reuses_evidence_of_an_existing_fact(self):
        self.assert_load_fails(
            {"weapon_names": [fictional_weapon_name(2, 3)]},
            "evidence id 3 supports more than one fact",
        )

    def test_rejects_new_attachment_set_identical_to_an_existing_set(self):
        self.assert_load_fails(
            {"attachment_sets": [{"id": 2, "weapon_id": 1, "attachment_ids": [1]}]},
            "attachment_sets id 2 has exactly the same attachments as set id 1 on weapon id 1",
        )

    def test_failed_load_leaves_the_existing_catalogue_unchanged(self):
        counts_before = self.count_all_rows()
        catalogue = {
            "evidence": [fictional_evidence(100), fictional_evidence(101)],
            "weapon_names": [fictional_weapon_name(2, 100)],
            "categories": [{"id": 2, "name": "Fictional Second Category", "evidence_id": 101}],
            "weapon_categories": [{"id": 2, "weapon_id": 99, "category_id": 2, "evidence_id": 3}],
        }

        self.assert_load_fails(catalogue, "refers to a weapons record that does not exist")
        self.assertEqual(self.count_all_rows(), counts_before)


class FileValidationTests(CatalogueLoadingTestCase):
    def test_rejects_unknown_sections_and_fields(self):
        unknown_section = {"deleted_records": [{"table": "evidence", "id": 1}]}
        unknown_field = {"evidence": [fictional_evidence(1, verified=True)]}

        for catalogue, location in [
            (unknown_section, "deleted_records"),
            (unknown_field, "evidence[0].verified"),
        ]:
            with self.subTest(location=location):
                self.assert_load_fails(catalogue, f"{location}: Extra inputs are not permitted")

    def test_rejects_invalid_status_values(self):
        catalogue = fictional_catalogue()
        catalogue["evidence_reviews"][0]["review_status"] = "confirmed"

        self.assert_load_fails(catalogue, "evidence_reviews[0].review_status")

    def test_rejects_values_of_the_wrong_type_instead_of_converting_them(self):
        catalogue = fictional_catalogue()
        catalogue["weapons"][0]["id"] = "1"

        self.assert_load_fails(catalogue, "weapons[0].id: Input should be a valid integer")

    def test_rejects_decimal_values_that_are_not_finite_numbers(self):
        for invalid_value in ["NaN", "Infinity", "-Infinity", "sNaN", "twelve", "", " 12", 12.5]:
            with self.subTest(value=invalid_value):
                catalogue = fictional_catalogue()
                catalogue["base_ratings"][0]["numeric_value"] = invalid_value

                self.assert_load_fails(catalogue, "base_ratings[0].numeric_value")

    def test_rejects_review_dates_in_the_future(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        catalogue = fictional_catalogue()
        catalogue["evidence_reviews"][0]["date_checked"] = tomorrow

        self.assert_load_fails(catalogue, "must not be in the future")

    def test_accepts_a_review_dated_today(self):
        catalogue = fictional_catalogue()
        catalogue["evidence_reviews"][0]["date_checked"] = date.today().isoformat()

        self.load(catalogue)
        self.assertEqual(self.count_rows("evidence_reviews"), 2)

    def test_rejects_review_dates_that_are_not_real_yyyy_mm_dd_dates(self):
        for invalid_date in ["2025-1-5", "20250105", "2025-02-30", "15/01/2025"]:
            with self.subTest(date=invalid_date):
                catalogue = fictional_catalogue()
                catalogue["evidence_reviews"][0]["date_checked"] = invalid_date

                self.assert_load_fails(catalogue, "must be a real date in YYYY-MM-DD format")

    def test_rejects_attachment_sets_without_members(self):
        catalogue = fictional_catalogue()
        catalogue["attachment_sets"][0]["attachment_ids"] = []

        self.assert_load_fails(catalogue, "attachment_sets[0].attachment_ids")

    def test_rejects_text_that_is_not_valid_json(self):
        file_path = self.temporary_folder / "broken.json"
        file_path.write_text('{"evidence": [', encoding="utf-8")

        with self.assertRaisesRegex(CatalogueLoadError, "Invalid JSON"):
            load_catalogue(file_path, self.database_path)

    def test_rejects_a_missing_catalogue_file(self):
        with self.assertRaisesRegex(CatalogueLoadError, "Could not read"):
            load_catalogue(self.temporary_folder / "missing.json", self.database_path)


class CatalogueRuleTests(CatalogueLoadingTestCase):
    def test_rejects_one_evidence_record_supporting_facts_in_two_tables(self):
        catalogue = fictional_catalogue()
        # The weapon name reuses the evidence for the weapon's appearance.
        catalogue["weapon_names"][0]["evidence_id"] = 3
        del catalogue["evidence"][4]

        self.assert_load_fails(
            catalogue,
            "evidence id 3 supports more than one fact: weapons id 1 (appearance_evidence_id), "
            "weapon_names id 1 (evidence_id)",
        )

    def test_rejects_evidence_that_supports_no_fact(self):
        catalogue = fictional_catalogue()
        catalogue["evidence"].append(fictional_evidence(50))

        self.assert_load_fails(catalogue, "evidence id 50 does not support any fact")

    def test_rejects_identical_attachment_sets_on_one_weapon_within_one_file(self):
        catalogue = fictional_catalogue()
        catalogue["attachment_sets"].append({"id": 2, "weapon_id": 1, "attachment_ids": [1]})

        self.assert_load_fails(catalogue, "attachment_sets id 2 has exactly the same attachments as set id 1")

    def test_allows_identical_attachment_sets_on_different_weapons(self):
        catalogue = fictional_catalogue()
        catalogue["evidence"] += [fictional_evidence(100), fictional_evidence(101)]
        catalogue["weapons"].append({"id": 2, "appearance_evidence_id": 100, "base_weapon_evidence_id": 101})
        catalogue["attachment_sets"].append({"id": 2, "weapon_id": 2, "attachment_ids": [1]})

        self.load(catalogue)
        self.assertEqual(self.count_rows("attachment_sets"), 2)

    def test_rejects_an_attachment_listed_twice_in_one_set(self):
        catalogue = fictional_catalogue()
        catalogue["attachment_sets"][0]["attachment_ids"] = [1, 1]

        self.assert_load_fails(catalogue, "attachment_sets id 1, attachment 1: UNIQUE constraint failed")

    def test_rejects_version_label_supported_by_version_specific_evidence(self):
        catalogue = fictional_catalogue()
        catalogue["evidence"][0] = fictional_evidence(1, version_scope="specific", game_version_id=1)

        self.assert_load_fails(
            catalogue, "game_versions id 1: its evidence (id 1) must not have a version_scope of 'specific'"
        )

    def test_rejects_platform_label_supported_by_platform_specific_evidence(self):
        catalogue = fictional_catalogue()
        catalogue["evidence"][1] = fictional_evidence(2, platform_scope="specific", platform_id=1)

        self.assert_load_fails(
            catalogue, "platforms id 1: its evidence (id 2) must not have a platform_scope of 'specific'"
        )

    def test_reports_references_to_records_that_do_not_exist(self):
        catalogue = fictional_catalogue()
        catalogue["weapon_names"][0]["weapon_id"] = 99

        self.assert_load_fails(catalogue, "weapon_names id 1: refers to a weapons record that does not exist")

    def test_reports_constraint_failures_from_the_schema(self):
        catalogue = fictional_catalogue()
        catalogue["weapon_images"][0]["permission_evidence_id"] = None
        catalogue["evidence_reviews"].pop()
        catalogue["evidence"].pop()

        self.assert_load_fails(catalogue, "weapon_images id 1: CHECK constraint failed: allowed_requires_permission_evidence")


class RejectedReviewDecisionTests(CatalogueLoadingTestCase):
    """A rejected review may only rely on decision evidence that is currently verified."""

    def catalogue_with_rejection(self, decision_evidence_reviews):
        """Return a file where evidence 7 is rejected, citing evidence 5 as the reason."""
        catalogue = fictional_catalogue()
        catalogue["evidence_reviews"] += decision_evidence_reviews
        catalogue["evidence_reviews"].append(
            {
                "id": 10,
                "evidence_id": 7,
                "review_status": "rejected",
                "date_checked": "2025-03-01",
                "notes": "Fictional note: contradicted by evidence 5.",
                "decision_evidence_id": 5,
            }
        )
        return catalogue

    def review_of_evidence_5(self, review_id, status, date_checked):
        review = {"id": review_id, "evidence_id": 5, "review_status": status, "date_checked": date_checked}
        if status != "verified":
            review["notes"] = "Fictional note."
        return review

    def test_accepts_decision_evidence_that_is_currently_verified(self):
        self.load(self.catalogue_with_rejection([self.review_of_evidence_5(3, "verified", PAST_DATE)]))

        self.assertEqual(self.count_rows("evidence_reviews"), 4)

    def test_rejects_decision_evidence_that_has_never_been_reviewed(self):
        self.assert_load_fails(
            self.catalogue_with_rejection([]),
            "evidence_reviews id 10: its decision evidence (id 5) must currently be verified, "
            "but it is not yet reviewed",
        )

    def test_rejects_decision_evidence_whose_latest_review_is_not_verified(self):
        reviews = [
            self.review_of_evidence_5(3, "verified", "2025-01-01"),
            self.review_of_evidence_5(4, "inconclusive", "2025-02-01"),
        ]

        self.assert_load_fails(self.catalogue_with_rejection(reviews), "but it is inconclusive")

    def test_reviews_on_the_same_date_are_decided_by_the_highest_id(self):
        reviews = [
            self.review_of_evidence_5(3, "verified", PAST_DATE),
            self.review_of_evidence_5(4, "rejected", PAST_DATE),
        ]

        self.assert_load_fails(self.catalogue_with_rejection(reviews), "but it is rejected")

    def test_an_inconclusive_review_may_cite_unreviewed_evidence(self):
        catalogue = fictional_catalogue()
        catalogue["evidence_reviews"].append(
            {
                "id": 10,
                "evidence_id": 7,
                "review_status": "inconclusive",
                "date_checked": PAST_DATE,
                "notes": "Fictional note: possibly contradicted by evidence 5.",
                "decision_evidence_id": 5,
            }
        )

        self.load(catalogue)
        self.assertEqual(self.count_rows("evidence_reviews"), 3)


class TransactionTests(CatalogueLoadingTestCase):
    def test_a_failed_load_adds_nothing_to_any_table(self):
        catalogue = fictional_catalogue()
        # Every record is valid except the last one.
        catalogue["evidence"].append(fictional_evidence(100))
        catalogue["weapon_images"].append(
            {
                "id": 2,
                "weapon_id": 99,
                "asset_ref": "images/fictional-missing-weapon.png",
                "image_type": "other",
                "is_main": False,
                "usage_permission": "unknown",
                "image_evidence_id": 100,
            }
        )

        self.assert_load_fails(catalogue, "weapon_images id 2: refers to a weapons record that does not exist")
        for table in ALL_TABLES:
            with self.subTest(table=table):
                self.assertEqual(self.count_rows(table), 0)

    def test_reports_every_problem_found_in_one_load(self):
        catalogue = fictional_catalogue()
        catalogue["weapon_names"][0]["weapon_id"] = 99
        catalogue["evidence"].append(fictional_evidence(50))

        problems = self.assert_load_fails(catalogue, "evidence id 50 does not support any fact")
        self.assertIn("weapon_names id 1: refers to a weapons record that does not exist", problems)

    def test_the_same_file_loads_after_a_failed_attempt_is_corrected(self):
        catalogue = fictional_catalogue()
        catalogue["weapon_names"][0]["weapon_id"] = 99
        self.assert_load_fails(catalogue, "refers to a weapons record that does not exist")

        catalogue["weapon_names"][0]["weapon_id"] = 1
        self.load(catalogue)
        self.assertEqual(self.count_rows("evidence"), 17)

    def test_refuses_to_load_into_a_database_that_does_not_match_the_schema(self):
        other_database_path = self.temporary_folder / "other.db"
        connection = sqlite3.connect(other_database_path)
        connection.execute("CREATE TABLE unrelated (id INTEGER PRIMARY KEY)")
        connection.close()

        with self.assertRaisesRegex(CatalogueLoadError, "not a valid catalogue database"):
            load_catalogue(self.write_file(fictional_catalogue()), other_database_path)

    def test_refuses_to_load_into_a_missing_database(self):
        with self.assertRaises(FileNotFoundError):
            load_catalogue(self.write_file(fictional_catalogue()), self.temporary_folder / "missing.db")
        self.assertFalse((self.temporary_folder / "missing.db").exists())


class MainImageChangeTests(CatalogueLoadingTestCase):
    def setUp(self):
        super().setUp()
        catalogue = fictional_catalogue()
        catalogue["evidence"].append(fictional_evidence(18))
        catalogue["weapon_images"].append(
            {
                "id": 2,
                "weapon_id": 1,
                "asset_ref": "images/fictional-second.png",
                "image_type": "screenshot",
                "is_main": False,
                "usage_permission": "unknown",
                "image_evidence_id": 18,
            }
        )
        self.load(catalogue)

    def read_images(self):
        return self.query("SELECT * FROM weapon_images ORDER BY id")

    def test_switches_the_main_image_whatever_order_the_changes_are_listed_in(self):
        images_before = self.read_images()

        # The new main image is listed first on purpose. Setting it before
        # unsetting the old one would briefly give the weapon two main images.
        self.load(
            {
                "main_image_changes": [
                    {"weapon_image_id": 2, "is_main": True},
                    {"weapon_image_id": 1, "is_main": False},
                ]
            }
        )

        self.assertEqual(self.query("SELECT id, is_main FROM weapon_images ORDER BY id"), [(1, 0), (2, 1)])
        # Only is_main changed. Every other column, and the evidence, is untouched.
        is_main_column = 4
        for before, after in zip(images_before, self.read_images()):
            before_without_flag = before[:is_main_column] + before[is_main_column + 1:]
            after_without_flag = after[:is_main_column] + after[is_main_column + 1:]
            self.assertEqual(before_without_flag, after_without_flag)
        self.assertEqual(self.count_rows("evidence"), 18)

    def test_rejects_a_second_main_image_and_keeps_the_original(self):
        self.assert_load_fails(
            {"main_image_changes": [{"weapon_image_id": 2, "is_main": True}]},
            "main_image_changes: weapon image 2: UNIQUE constraint failed",
        )
        self.assertEqual(self.query("SELECT id, is_main FROM weapon_images ORDER BY id"), [(1, 1), (2, 0)])

    def test_rejects_a_change_to_an_image_that_does_not_exist(self):
        self.assert_load_fails(
            {"main_image_changes": [{"weapon_image_id": 99, "is_main": False}]},
            "main_image_changes: weapon image 99: no weapon image has this id",
        )

    def test_rejects_the_same_image_listed_twice(self):
        self.assert_load_fails(
            {
                "main_image_changes": [
                    {"weapon_image_id": 1, "is_main": False},
                    {"weapon_image_id": 1, "is_main": True},
                ]
            },
            "weapon image 1 is listed more than once",
        )

    def test_other_image_columns_cannot_be_changed(self):
        self.assert_load_fails(
            {"main_image_changes": [{"weapon_image_id": 1, "is_main": True, "usage_permission": "unknown"}]},
            "main_image_changes[0].usage_permission: Extra inputs are not permitted",
        )


class CommandLineTests(CatalogueLoadingTestCase):
    def test_reports_success_and_returns_zero(self):
        file_path = self.write_file(fictional_catalogue())
        output = io.StringIO()

        with contextlib.redirect_stdout(output):
            exit_code = main([str(file_path), "--database", str(self.database_path)])

        self.assertEqual(exit_code, 0)
        self.assertIn("evidence: 17", output.getvalue())

    def test_reports_failure_and_returns_one(self):
        file_path = self.write_file({"evidence": [fictional_evidence(50)]})
        errors = io.StringIO()

        with contextlib.redirect_stderr(errors):
            exit_code = main([str(file_path), "--database", str(self.database_path)])

        self.assertEqual(exit_code, 1)
        self.assertIn("evidence id 50 does not support any fact", errors.getvalue())
        self.assertEqual(self.count_rows("evidence"), 0)


if __name__ == "__main__":
    unittest.main()
