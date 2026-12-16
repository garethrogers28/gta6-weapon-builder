"""Tests for the constraints defined in schema.sql.

Each test builds a fresh in-memory database from schema.sql, so tests never
touch backend/catalogue.db and never affect each other.

All rows are clearly fictional test fixtures, not GTA 6 information. Tests
that expect a row to be rejected check the name of the constraint that
failed, so a test cannot pass because an unrelated rule rejected the row.
"""

import sqlite3
import unittest

from app.db.initialise import SCHEMA_PATH

APPROVED_TABLES = {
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
}


class SchemaTestCase(unittest.TestCase):
    """Creates an empty in-memory database and helpers for adding test rows."""

    def setUp(self):
        self.connection = sqlite3.connect(":memory:")
        self.addCleanup(self.connection.close)
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    def insert(self, table, **columns):
        """Insert one row and return its id."""
        column_names = ", ".join(columns)
        placeholders = ", ".join("?" for _ in columns)
        cursor = self.connection.execute(
            f"INSERT INTO {table} ({column_names}) VALUES ({placeholders})",
            tuple(columns.values()),
        )
        return cursor.lastrowid

    def add_evidence(self, **columns):
        values = {
            "source_name": "Fictional test source",
            "source_url": "https://example.invalid/test-source",
            "source_type": "community_source",
        }
        values.update(columns)
        return self.insert("evidence", **values)

    def add_weapon(self):
        return self.insert(
            "weapons",
            appearance_evidence_id=self.add_evidence(),
            base_weapon_evidence_id=self.add_evidence(),
        )

    def add_stat(self):
        return self.insert(
            "stat_definitions",
            display_name="Fictional test stat",
            evidence_id=self.add_evidence(),
        )

    def add_scale(self):
        return self.insert(
            "rating_scales",
            description="Fictional test scale",
            better_direction="not_established",
            evidence_id=self.add_evidence(),
        )

    def add_attachment(self):
        return self.insert(
            "attachments",
            name="Fictional test attachment",
            evidence_id=self.add_evidence(),
        )

    def add_attachment_set(self, weapon_id, *attachment_ids):
        attachment_set_id = self.insert("attachment_sets", weapon_id=weapon_id)
        for attachment_id in attachment_ids:
            self.insert(
                "attachment_set_members",
                attachment_set_id=attachment_set_id,
                attachment_id=attachment_id,
            )
        return attachment_set_id


class TablesTests(SchemaTestCase):
    def test_schema_creates_exactly_the_17_approved_tables(self):
        rows = self.connection.execute(
            "SELECT name FROM sqlite_schema "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = {row[0] for row in rows}

        self.assertEqual(table_names, APPROVED_TABLES)

    def test_every_table_is_strict(self):
        rows = self.connection.execute(
            "SELECT name, strict FROM pragma_table_list "
            "WHERE schema = 'main' AND type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()

        for table_name, is_strict in rows:
            with self.subTest(table=table_name):
                self.assertEqual(is_strict, 1)

    def test_strict_table_rejects_text_in_an_integer_column(self):
        with self.assertRaisesRegex(sqlite3.DatabaseError, "cannot store TEXT value"):
            self.insert(
                "weapon_names",
                weapon_id="not a number",
                name="Fictional test name",
                evidence_id=self.add_evidence(),
            )

    def test_row_referring_to_a_missing_row_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.insert(
                "weapon_names",
                weapon_id=999,
                name="Fictional test name",
                evidence_id=self.add_evidence(),
            )

    def test_required_column_cannot_be_null(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "NOT NULL.*weapon_names.name"):
            self.insert(
                "weapon_names",
                weapon_id=self.add_weapon(),
                name=None,
                evidence_id=self.add_evidence(),
            )

    def test_required_text_cannot_be_blank(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, r"trim\(source_name\)"):
            self.add_evidence(source_name="   ")

    def test_evidence_record_can_support_only_one_fact_in_a_table(self):
        weapon_id = self.add_weapon()
        evidence_id = self.add_evidence()
        self.insert(
            "weapon_names",
            weapon_id=weapon_id,
            name="Fictional test name",
            evidence_id=evidence_id,
        )

        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE.*weapon_names.evidence_id"):
            self.insert(
                "weapon_names",
                weapon_id=weapon_id,
                name="Another fictional test name",
                evidence_id=evidence_id,
            )


class EvidenceScopeTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.game_version_id = self.insert(
            "game_versions",
            label="Fictional test version",
            evidence_id=self.add_evidence(),
        )
        self.platform_id = self.insert(
            "platforms",
            name="Fictional test platform",
            evidence_id=self.add_evidence(),
        )
        # Each scope column, its id column, a valid id and its constraint name.
        self.scopes = [
            ("version_scope", "game_version_id", self.game_version_id, "game_version_matches_scope"),
            ("platform_scope", "platform_id", self.platform_id, "platform_matches_scope"),
        ]

    def test_scopes_default_to_unknown(self):
        evidence_id = self.add_evidence()

        scopes = self.connection.execute(
            "SELECT version_scope, platform_scope FROM evidence WHERE id = ?",
            (evidence_id,),
        ).fetchone()

        self.assertEqual(scopes, ("unknown", "unknown"))

    def test_specific_scope_with_its_id_is_accepted(self):
        self.add_evidence(
            version_scope="specific",
            game_version_id=self.game_version_id,
            platform_scope="specific",
            platform_id=self.platform_id,
        )

    def test_specific_scope_requires_an_id(self):
        for scope_column, _, _, constraint in self.scopes:
            with self.subTest(scope=scope_column):
                with self.assertRaisesRegex(sqlite3.IntegrityError, constraint):
                    self.add_evidence(**{scope_column: "specific"})

    def test_all_and_unknown_scopes_cannot_have_an_id(self):
        for scope_column, id_column, valid_id, constraint in self.scopes:
            for scope in ("all", "unknown"):
                with self.subTest(scope=scope_column, value=scope):
                    with self.assertRaisesRegex(sqlite3.IntegrityError, constraint):
                        self.add_evidence(**{scope_column: scope, id_column: valid_id})

    def test_invalid_scope_value_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "version_scope IN"):
            self.add_evidence(version_scope="every")

    def test_invalid_source_type_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "source_type IN"):
            self.add_evidence(source_type="fictional_type")


class EvidenceReviewTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.evidence_id = self.add_evidence()

    def add_review(self, **columns):
        values = {
            "evidence_id": self.evidence_id,
            "review_status": "verified",
            "date_checked": "2026-12-16",
        }
        values.update(columns)
        return self.insert("evidence_reviews", **values)

    def test_verified_review_does_not_need_notes(self):
        self.add_review()

    def test_every_review_of_the_same_evidence_is_kept(self):
        self.add_review(review_status="inconclusive", notes="Fictional reason")
        self.add_review(review_status="verified")

        review_count = self.connection.execute(
            "SELECT COUNT(*) FROM evidence_reviews WHERE evidence_id = ?",
            (self.evidence_id,),
        ).fetchone()[0]
        self.assertEqual(review_count, 2)

    def test_review_date_must_be_a_real_date_in_yyyy_mm_dd_format(self):
        invalid_dates = ["2026-02-30", "16/12/2026", "2026-1-5", "2026-12-16 10:00", "not a date"]
        for invalid_date in invalid_dates:
            with self.subTest(date=invalid_date):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "date_checked_is_valid_date"):
                    self.add_review(date_checked=invalid_date)

    def test_inconclusive_and_rejected_reviews_require_a_reason(self):
        for status in ("inconclusive", "rejected"):
            for notes in (None, "   "):
                with self.subTest(status=status, notes=notes):
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "reason_required_unless_verified"):
                        self.add_review(review_status=status, notes=notes)

    def test_rejected_review_with_a_reason_is_accepted(self):
        self.add_review(review_status="rejected", notes="Fictional reason")

    def test_review_cannot_rely_on_the_evidence_it_reviews(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "decision_evidence_is_another_record"):
            self.add_review(decision_evidence_id=self.evidence_id)

    def test_review_can_rely_on_other_evidence(self):
        self.add_review(decision_evidence_id=self.add_evidence())

    def test_review_of_missing_evidence_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.add_review(evidence_id=999)

    def test_unreviewed_is_not_a_stored_review_status(self):
        # An unreviewed record is one with no reviews, never a review row.
        with self.assertRaisesRegex(sqlite3.IntegrityError, "review_status IN"):
            self.add_review(review_status="unreviewed")


class RatingTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.weapon_id = self.add_weapon()
        self.stat_id = self.add_stat()

    def add_base_rating(self, **columns):
        values = {
            "weapon_id": self.weapon_id,
            "stat_id": self.stat_id,
            "evidence_id": self.add_evidence(),
        }
        values.update(columns)
        return self.insert("base_ratings", **values)

    def test_value_rating_can_store_a_number_without_a_scale(self):
        self.add_base_rating(presentation="value", display_value="1", numeric_value="1")

    def test_value_rating_can_store_a_number_with_a_scale(self):
        self.add_base_rating(
            presentation="value",
            display_value="1",
            numeric_value="1",
            scale_id=self.add_scale(),
        )

    def test_value_rating_requires_display_text(self):
        for display_value in (None, "  "):
            with self.subTest(display_value=display_value):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "stored_values_match_presentation"):
                    self.add_base_rating(presentation="value", display_value=display_value)

    def test_bar_and_unavailable_ratings_store_no_values(self):
        for presentation in ("bar", "unavailable"):
            with self.subTest(presentation=presentation):
                self.add_base_rating(presentation=presentation)

    def test_bar_and_unavailable_ratings_cannot_store_values(self):
        # Prevents a rating bar being converted into a number.
        for presentation in ("bar", "unavailable"):
            for column in ("display_value", "numeric_value"):
                with self.subTest(presentation=presentation, column=column):
                    with self.assertRaisesRegex(sqlite3.IntegrityError, "stored_values_match_presentation"):
                        self.add_base_rating(presentation=presentation, **{column: "1"})

    def test_scale_requires_a_numeric_value(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "scale_requires_number"):
            self.add_base_rating(
                presentation="value",
                display_value="Fictional text",
                scale_id=self.add_scale(),
            )

    def test_invalid_presentation_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "presentation IN"):
            self.add_base_rating(presentation="estimated")

    def test_better_direction_requires_evidence(self):
        for direction in ("higher", "lower"):
            with self.subTest(direction=direction):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "direction_evidence_matches_direction"):
                    self.insert(
                        "rating_scales",
                        description="Fictional test scale",
                        better_direction=direction,
                        evidence_id=self.add_evidence(),
                    )

    def test_better_direction_with_evidence_is_accepted(self):
        self.insert(
            "rating_scales",
            description="Fictional test scale",
            better_direction="higher",
            direction_evidence_id=self.add_evidence(),
            evidence_id=self.add_evidence(),
        )

    def test_not_established_direction_cannot_have_direction_evidence(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "direction_evidence_matches_direction"):
            self.insert(
                "rating_scales",
                description="Fictional test scale",
                better_direction="not_established",
                direction_evidence_id=self.add_evidence(),
                evidence_id=self.add_evidence(),
            )


class AttachmentSetTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.weapon_id = self.add_weapon()
        self.attachment_id = self.add_attachment()

    def test_set_can_contain_several_different_attachments(self):
        self.add_attachment_set(self.weapon_id, self.attachment_id, self.add_attachment())

    def test_attachment_cannot_appear_twice_in_the_same_set(self):
        attachment_set_id = self.add_attachment_set(self.weapon_id, self.attachment_id)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE.*attachment_set_members"):
            self.insert(
                "attachment_set_members",
                attachment_set_id=attachment_set_id,
                attachment_id=self.attachment_id,
            )

    def test_set_member_requires_an_attachment(self):
        attachment_set_id = self.add_attachment_set(self.weapon_id)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "NOT NULL.*attachment_id"):
            self.insert(
                "attachment_set_members",
                attachment_set_id=attachment_set_id,
                attachment_id=None,
            )

    def test_invalid_compatibility_finding_is_rejected(self):
        attachment_set_id = self.add_attachment_set(self.weapon_id, self.attachment_id)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "finding IN"):
            self.insert(
                "attachment_compatibility",
                attachment_set_id=attachment_set_id,
                finding="probably",
                evidence_id=self.add_evidence(),
            )


class AttachmentEffectTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.weapon_id = self.add_weapon()
        self.stat_id = self.add_stat()
        self.scale_id = self.add_scale()
        self.attachment_set_id = self.add_attachment_set(self.weapon_id, self.add_attachment())
        self.base_rating_id = self.insert(
            "base_ratings",
            weapon_id=self.weapon_id,
            stat_id=self.stat_id,
            presentation="value",
            display_value="1",
            numeric_value="1",
            scale_id=self.scale_id,
            evidence_id=self.add_evidence(),
        )

    def add_effect(self, **columns):
        values = {
            "weapon_id": self.weapon_id,
            "attachment_set_id": self.attachment_set_id,
            "stat_id": self.stat_id,
            "evidence_id": self.add_evidence(),
        }
        values.update(columns)
        return self.insert("attachment_effects", **values)

    def add_numeric_change(self, **columns):
        values = {
            "effect_kind": "numeric_change",
            "change_display_value": "+1",
            "change_value": "1",
        }
        values.update(columns)
        return self.add_effect(**values)

    def test_unknown_effect_with_no_values_is_accepted(self):
        self.add_effect(effect_kind="unknown")

    def test_unknown_effect_cannot_have_a_base_rating_or_values(self):
        forbidden_columns = {
            "base_rating_id": self.base_rating_id,
            "final_display_value": "1",
            "change_value": "1",
        }
        for column, value in forbidden_columns.items():
            with self.subTest(column=column):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
                    self.add_effect(effect_kind="unknown", **{column: value})

    def test_unchanged_effect_can_link_a_base_rating(self):
        self.add_effect(effect_kind="unchanged", base_rating_id=self.base_rating_id)

    def test_unchanged_effect_cannot_have_values(self):
        for column in ("final_display_value", "change_display_value", "change_value"):
            with self.subTest(column=column):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
                    self.add_effect(effect_kind="unchanged", **{column: "1"})

    def test_final_rating_requires_display_text(self):
        for display_value in (None, "  "):
            with self.subTest(display_value=display_value):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
                    self.add_effect(effect_kind="final_rating", final_display_value=display_value)

    def test_final_rating_number_can_be_stored_without_a_scale(self):
        self.add_effect(effect_kind="final_rating", final_display_value="2", final_numeric_value="2")

    def test_final_rating_scale_requires_a_number(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "final_scale_requires_number"):
            self.add_effect(
                effect_kind="final_rating",
                final_display_value="Fictional text",
                final_scale_id=self.scale_id,
            )

    def test_final_rating_cannot_have_a_change_value(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
            self.add_effect(effect_kind="final_rating", final_display_value="2", change_value="1")

    def test_numeric_change_can_be_stored_without_a_scale_or_method(self):
        self.add_numeric_change()

    def test_numeric_change_requires_display_text_and_value(self):
        for column in ("change_display_value", "change_value"):
            with self.subTest(missing=column):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
                    self.add_numeric_change(**{column: None})

    def test_numeric_change_cannot_have_a_final_rating(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "columns_match_effect_kind"):
            self.add_numeric_change(final_display_value="2")

    def test_complete_numeric_change_with_a_method_is_accepted(self):
        self.add_numeric_change(
            change_scale_id=self.scale_id,
            base_rating_id=self.base_rating_id,
            calculation_method="add_to_base",
            method_evidence_id=self.add_evidence(),
        )

    def test_calculation_method_and_its_evidence_must_be_given_together(self):
        cases = {
            "method without evidence": {"calculation_method": "add_to_base"},
            "evidence without method": {"method_evidence_id": self.add_evidence()},
        }
        for case_name, columns in cases.items():
            with self.subTest(case=case_name):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "method_and_evidence_given_together"):
                    self.add_numeric_change(base_rating_id=self.base_rating_id, **columns)

    def test_calculation_method_requires_a_base_rating(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "method_requires_base_rating"):
            self.add_numeric_change(
                calculation_method="add_to_base",
                method_evidence_id=self.add_evidence(),
            )

    def test_only_the_approved_calculation_method_is_accepted(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "calculation_method IN"):
            self.add_numeric_change(
                base_rating_id=self.base_rating_id,
                calculation_method="multiply",
                method_evidence_id=self.add_evidence(),
            )

    def test_invalid_effect_kind_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "effect_kind IN"):
            self.add_effect(effect_kind="doubled")

    def test_base_rating_must_belong_to_the_same_weapon_and_stat(self):
        other_weapon_id = self.add_weapon()
        cases = {
            "different stat": {"stat_id": self.add_stat()},
            "different weapon": {
                "weapon_id": other_weapon_id,
                "attachment_set_id": self.add_attachment_set(other_weapon_id, self.add_attachment()),
            },
        }
        for case_name, columns in cases.items():
            with self.subTest(case=case_name):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
                    self.add_effect(effect_kind="unchanged", base_rating_id=self.base_rating_id, **columns)

    def test_attachment_set_must_belong_to_the_same_weapon(self):
        other_weapon_set_id = self.add_attachment_set(self.add_weapon(), self.add_attachment())

        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            self.add_effect(effect_kind="unknown", attachment_set_id=other_weapon_set_id)


class WeaponImageTests(SchemaTestCase):
    def setUp(self):
        super().setUp()
        self.weapon_id = self.add_weapon()

    def add_image(self, **columns):
        values = {
            "weapon_id": self.weapon_id,
            "asset_ref": "fictional-test-image.png",
            "image_type": "artwork",
            "is_main": 0,
            "usage_permission": "unknown",
            "image_evidence_id": self.add_evidence(),
        }
        values.update(columns)
        return self.insert("weapon_images", **values)

    def main_image_ids(self):
        rows = self.connection.execute(
            "SELECT id FROM weapon_images WHERE weapon_id = ? AND is_main = 1",
            (self.weapon_id,),
        ).fetchall()
        return [row[0] for row in rows]

    def test_allowed_permission_requires_permission_evidence(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "allowed_requires_permission_evidence"):
            self.add_image(usage_permission="allowed")

    def test_allowed_permission_with_permission_evidence_is_accepted(self):
        self.add_image(usage_permission="allowed", permission_evidence_id=self.add_evidence())

    def test_not_allowed_and_unknown_permissions_do_not_need_permission_evidence(self):
        for permission in ("not_allowed", "unknown"):
            with self.subTest(permission=permission):
                self.add_image(usage_permission=permission)

    def test_invalid_usage_permission_is_rejected(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, "usage_permission IN"):
            self.add_image(usage_permission="publicly_available")

    def test_is_main_must_be_0_or_1(self):
        with self.assertRaisesRegex(sqlite3.IntegrityError, r"is_main IN \(0, 1\)"):
            self.add_image(is_main=2)

    def test_weapon_can_have_many_images_but_only_one_main_image(self):
        self.add_image(is_main=1)
        self.add_image(is_main=0)
        self.add_image(is_main=0)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE.*weapon_images.weapon_id"):
            self.add_image(is_main=1)

    def test_different_weapons_can_each_have_a_main_image(self):
        self.add_image(is_main=1)
        self.add_image(is_main=1, weapon_id=self.add_weapon())

    def test_main_image_cannot_be_switched_by_setting_the_new_image_first(self):
        self.add_image(is_main=1)
        new_image_id = self.add_image(is_main=0)

        with self.assertRaisesRegex(sqlite3.IntegrityError, "UNIQUE.*weapon_images.weapon_id"):
            self.connection.execute(
                "UPDATE weapon_images SET is_main = 1 WHERE id = ?", (new_image_id,)
            )

    def test_main_image_can_be_switched_by_clearing_the_old_image_first(self):
        old_image_id = self.add_image(is_main=1)
        new_image_id = self.add_image(is_main=0)
        self.connection.commit()

        # The documented approach: clear the old image, then set the new one,
        # in a single transaction.
        with self.connection:
            self.connection.execute(
                "UPDATE weapon_images SET is_main = 0 WHERE id = ?", (old_image_id,)
            )
            self.connection.execute(
                "UPDATE weapon_images SET is_main = 1 WHERE id = ?", (new_image_id,)
            )

        self.assertEqual(self.main_image_ids(), [new_image_id])


if __name__ == "__main__":
    unittest.main()
