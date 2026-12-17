"""MetaForge dry-run and import tests using fictional provider rows and disposable databases."""

import contextlib
import io
import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.api.catalogue import get_database_path, get_modification_metadata
from app.db.connection import open_connection
from app.db.initialise import initialise_database
from app.db.load_catalogue import CatalogueLoadError, add_catalogue_records, count_records
from app.main import app
from app.metaforge import (
    ID_TABLES, ImportRefused, SnapshotError, dry_run, import_snapshot, main, parse_note_changes,
    read_modification_categories, read_modification_metadata, read_snapshot,
)
from app.metaforge_images import audit_images
from app.schemas.catalogue_file import (
    AttachmentCompatibility, AttachmentSet, BaseRating, CatalogueFile, Evidence, EvidenceReview, GameVersion, WeaponName,
)
from app.services.builds import evaluate_build
from app.services.catalogue import get_weapon_detail, list_weapons
from app.services.comparison import compare_builds
from app.services.evidence import UNVERIFIED_SOURCES_DISAGREE, ScopeRequest, find_current_review_status
from test_catalogue_api import send_request


def fictional_weapon(slug="fictional-gadget", **changes):
    return {
        "slug": slug, "name": f"Fictional {slug}", "tab": "Fictional weapon tab",
        "is_unique_variant": False, "subcategory": "Pistols",
        "stats": {"accuracy": 0, "damage": 1.25, "handling": 2, "range": 3, "magazine": 4, "fire_rate": None},
        "icon": "fictional/art.webp",
        **changes,
    }


def reference(weapon):
    return {key: weapon[key] for key in ("slug", "name", "tab")}


def fictional_modification(weapon, slug="fictional-part", **changes):
    return {
        "slug": slug, "name": "Fictional part", "tab": "Fictional part tab",
        "subcategory": "Grip", "compatible_weapons": [reference(weapon)],
        "weapon_prices": [{"weapon": weapon["name"], "included": False, "price": None, "effect": "+1 Fiction"}],
        **changes,
    }


class MetaForgeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "snapshot.json"

    def write_snapshot(self, weapons, modifications=(), **extras):
        self.path.write_text(json.dumps({
            "weapons": weapons, "weapon-modifications": list(modifications), **extras,
        }), encoding="utf-8-sig")

    def test_reads_numerical_changes_from_notes_without_guessing(self):
        cases = {
            "+0.4 Handling, -0.4 Range": {"handling": "+0.4", "range": "-0.4"},
            "+5 Mag Size": {"magazine": "+5"},
            "+0.3 Accuracy, Slight zoom when aiming.": {"accuracy": "+0.3"},
            "Toggle view while aiming.": None,
            "+1 Fiction": None,
            "+1 Damage, +2 Damage": None,
            "+1 Damage, Adds 2 rounds.": None,
            "+.5 Damage": None,
            "": None,
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_note_changes(text), expected)

    def test_reads_weapon_specific_notes_exactly_and_ignores_other_text(self):
        first, second, third = fictional_weapon("first"), fictional_weapon("second"), fictional_weapon("third")
        prices = [
            {"weapon": first["name"], "included": False, "price": None, "effect": "+10% Accuracy"},
            {"weapon": second["name"], "included": False, "price": None,
             "effect": "Forced zoom while aiming, adjustable."},
            {"weapon": third["name"], "included": False, "price": None, "effect": None},
        ]
        shared = fictional_modification(
            first, "shared", compatible_weapons=[reference(first), reference(second), reference(third)],
            weapon_prices=prices, effect="Top-level text", description="Generated description",
        )
        mixed = fictional_modification(first, "mixed", weapon_prices=[
            {"weapon": first["name"], "included": False, "price": None, "effect": "+5 Range,  slower handling "},
        ])
        included = fictional_modification(first, "included", weapon_prices=[
            {"weapon": first["name"], "included": True, "price": None, "effect": "Included text"},
        ])
        self.write_snapshot([first, second, third], [shared, mixed, included])

        self.assertEqual(read_modification_metadata(self.path).notes, {
            ("shared", "first"): "+10% Accuracy",
            ("shared", "second"): "Forced zoom while aiming, adjustable.",
            ("mixed", "first"): "+5 Range,  slower handling ",
        })

    def test_ambiguous_note_links_establish_no_note(self):
        weapon = fictional_weapon()
        twin = fictional_weapon("twin", name=weapon["name"])
        modification = fictional_modification(weapon)
        for rows in (
            [modification, modification],
            [{**modification, "compatible_weapons": [reference(weapon), reference(twin)]}],
            [{**modification, "weapon_prices": modification["weapon_prices"] * 2}],
            [{**modification, "weapon_prices": [{**modification["weapon_prices"][0], "effect": "   "}]}],
        ):
            with self.subTest(rows=rows):
                self.write_snapshot([weapon, twin], rows)
                self.assertEqual(read_modification_metadata(self.path).notes, {})

    def test_stages_unreviewed_claims_and_preserves_provider_provenance(self):
        weapon = fictional_weapon()
        self.write_snapshot([weapon], [fictional_modification(weapon)])
        report = dry_run(self.path)
        catalogue = report.catalogue
        self.assertEqual(report.rejected, [])
        self.assertEqual([name.name for name in catalogue.weapon_names], [weapon["name"]])
        self.assertEqual(len(catalogue.attachment_compatibility), 1)
        self.assertEqual(catalogue.evidence_reviews, [])
        self.assertEqual(catalogue.attachment_effects, [])
        self.assertEqual(catalogue.weapon_images, [])
        for evidence in catalogue.evidence:
            self.assertEqual(evidence.source_type, "community_source")
            self.assertEqual(evidence.source_url, "https://metaforge.app/api/gta-6/database")
            self.assertEqual((evidence.version_scope, evidence.platform_scope), ("unknown", "unknown"))
        compatibility = catalogue.attachment_compatibility[0]
        notes = catalogue.evidence[compatibility.evidence_id - 1].notes or ""
        self.assertIn("weapon-modifications/fictional-part -> weapons/fictional-gadget", notes)

        self.assertEqual(
            [(rating.display_value, rating.numeric_value, rating.scale_id) for rating in catalogue.base_ratings],
            [("1.25", "1.25", None), ("0", "0", None), ("2", "2", None), ("3", "3", None), ("4", "4", None)],
        )

        database = self.path.with_name("isolated.db")
        initialise_database(database)
        with contextlib.closing(open_connection(database)) as connection:
            add_catalogue_records(connection, catalogue)
            [summary] = list_weapons(connection, ScopeRequest())
            self.assertEqual(summary.verification, "community")
            self.assertEqual((summary.name.value, summary.name.verification), (weapon["name"], "community"))
            self.assertEqual(summary.name.evidence[0].source_name, "MetaForge")
            self.assertIsNone(summary.name.evidence[0].current_review)
            self.assertEqual(summary.category.verification, "community")

    def test_excludes_stock_per_weapon_and_withholds_other_categories(self):
        weapon = fictional_weapon()
        second = fictional_weapon("fictional-second")
        excluded = fictional_weapon("fictional-launcher", subcategory="Launchers")
        variant = fictional_weapon("fictional-variant", is_unique_variant=True)
        shared = fictional_modification(weapon)
        shared["compatible_weapons"].append(reference(second))
        shared["weapon_prices"].append({"weapon": second["name"], "included": True})
        self.write_snapshot([weapon, second, excluded, variant], [
            shared,
            fictional_modification(weapon, "fictional-paint", subcategory="Colors", weapon_prices=None),
            fictional_modification(weapon, "fictional-unknown", subcategory="Other"),
            fictional_modification(excluded, "fictional-launcher-part"),
        ])
        report = dry_run(self.path)
        self.assertEqual(report.rejected, [])
        self.assertEqual(report.counts["included part links excluded"], 1)
        self.assertEqual(report.counts["cosmetic modifications excluded"], 1)
        self.assertEqual(report.counts["modifications without an eligible gun"], 1)
        self.assertEqual(report.manual_review, ["fictional-unknown on fictional-gadget"])
        self.assertEqual(len(report.catalogue.attachments), 1)
        [attachment_set] = report.catalogue.attachment_sets
        self.assertEqual(attachment_set.weapon_id, report.catalogue.weapon_names[0].weapon_id)

    def test_reports_missing_and_unsupported_values_and_repeats_without_duplicates(self):
        weapon = fictional_weapon(icon=None, ballistics={"fictional_value": 15})
        part = fictional_modification(weapon, weapon_prices=[{"weapon": weapon["name"], "included": False}])
        self.write_snapshot([weapon], [part], game={"patches": ["fictional version"]})
        first = dry_run(self.path)
        self.assertEqual(first, dry_run(self.path))
        self.assertEqual(first.counts["provider rating values"], 5)
        self.assertEqual(first.missing, {
            "weapons.stats.fire_rate": 1, "weapons.icon": 1,
            "optional link effect text": 1, "optional link price": 1,
        })
        self.assertEqual(first.unsupported, {"top level": {"game"}, "weapons": {"ballistics"}})

    def test_rejects_missing_wrong_type_and_unknown_weapon_fields_without_rejecting_good_rows(self):
        bad_weapon = fictional_weapon("fictional-bad")
        del bad_weapon["is_unique_variant"]
        bad_weapon["stats"]["accuracy"] = "1.25"
        del bad_weapon["stats"]["fire_rate"]
        unexpected = fictional_weapon("fictional-unexpected", subcategory="Fictional unseen category")
        self.write_snapshot([bad_weapon, unexpected, fictional_weapon()])
        report = dry_run(self.path)
        self.assertEqual(len(report.rejected), 2)
        for field in ("is_unique_variant", "stats.accuracy", "stats.fire_rate"):
            self.assertIn(field, report.rejected[0])
        self.assertIn("unexpected base gun subcategory", report.rejected[1])
        self.assertEqual(len(report.catalogue.weapons), 1)

    def test_rejects_all_copies_of_duplicate_ids_and_links_to_duplicate_weapons(self):
        weapon = fictional_weapon()
        other = fictional_weapon("fictional-other")
        part = fictional_modification(other)
        self.write_snapshot([weapon, weapon, other], [
            part, {**part, "name": "Conflicting fictional part"}, fictional_modification(weapon, "fictional-orphan"),
        ])
        report = dry_run(self.path)
        self.assertEqual(report.counts["weapons duplicate slug groups"], 1)
        self.assertEqual(report.counts["weapon-modifications duplicate slug groups"], 1)
        self.assertEqual(len(report.rejected), 5)
        self.assertIn("missing, rejected or does not match", report.rejected[-1])
        self.assertEqual(len(report.catalogue.weapons), 1)
        self.assertEqual(report.catalogue.attachments, [])

    def test_rejects_malformed_links_and_does_not_assume_inclusion(self):
        weapon = fictional_weapon()
        self.write_snapshot([weapon], [
            fictional_modification(weapon, "fictional-missing-prices", weapon_prices=None),
            fictional_modification(weapon, "fictional-duplicate", compatible_weapons=[reference(weapon)] * 2),
            fictional_modification(weapon, "fictional-missing-included", weapon_prices=[{"weapon": weapon["name"]}]),
            fictional_modification(weapon, "fictional-name-mismatch",
                                   compatible_weapons=[{**reference(weapon), "name": "Fictional mismatch"}]),
        ])
        report = dry_run(self.path)
        problems = "\n".join(report.rejected)
        self.assertEqual(len(report.rejected), 4)
        self.assertIn("exactly one weapon_prices row", problems)
        self.assertIn("duplicate compatible weapon", problems)
        self.assertIn("weapon_prices[0].included", problems)
        self.assertIn("does not match name/tab", problems)
        self.assertEqual(report.catalogue.attachment_compatibility, [])

    def test_reports_bad_json_wrong_shape_and_read_errors(self):
        for text, expected_problem in [
            ('{"weapons": [', "Could not read the snapshot"),
            ('{"weapons": {}, "other": []}', "weapon-modifications"),
            ('{"weapons": [], "weapons": []}', "duplicate JSON key"),
            ('{"weapons": [NaN]}', "not a finite JSON number"),
        ]:
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(SnapshotError, expected_problem):
                    read_snapshot(self.path)
        with self.assertRaisesRegex(SnapshotError, "missing.json"):
            read_snapshot(self.path.with_name("missing.json"))

    def test_cli_reports_rejections_and_returns_failure(self):
        self.write_snapshot([{"slug": "fictional-incomplete"}])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--dry-run", str(self.path)]), 1)
        self.assertIn("Rejected records: 1", output.getvalue())
        self.assertIn("weapons[0]:", output.getvalue())
        self.assertIn("The real database was not opened.", output.getvalue())


class MetaForgeImportTests(unittest.TestCase):
    """Imports into disposable databases, then checks how the claims are shown."""

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "snapshot.json"
        self.database = Path(directory.name) / "catalogue.db"
        initialise_database(self.database)
        self.weapon = fictional_weapon()
        self.second = fictional_weapon("fictional-second")
        self.write_snapshot([self.weapon, self.second], [fictional_modification(self.weapon)])

    def write_snapshot(self, weapons, modifications=()):
        self.path.write_text(json.dumps({"weapons": weapons, "weapon-modifications": list(modifications)}),
                             encoding="utf-8")

    def connect(self):
        connection = open_connection(self.database)
        self.addCleanup(connection.close)
        return connection

    def row_counts(self):
        with contextlib.closing(open_connection(self.database)) as connection:
            return {table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in ID_TABLES + ["evidence_reviews", "attachment_set_members"]}

    def add_records(self, **sections):
        with contextlib.closing(open_connection(self.database)) as connection:
            add_catalogue_records(connection, CatalogueFile(**sections))

    def find_evidence_id(self, notes_ending):
        with contextlib.closing(open_connection(self.database)) as connection:
            [(evidence_id,)] = connection.execute(
                "SELECT id FROM evidence WHERE notes LIKE ?", (f"%{notes_ending}",)
            ).fetchall()
        return evidence_id

    def gameplay_evidence(self, evidence_id, **changes):
        return Evidence(**{
            "id": evidence_id, "source_name": "Fictional capture", "source_url": "https://example.invalid/capture",
            "source_type": "gameplay_capture", "version_scope": "unknown", "platform_scope": "unknown",
            **changes,
        })

    def review(self, review_id, evidence_id, status):
        return EvidenceReview(id=review_id, evidence_id=evidence_id, review_status=status, date_checked="2026-01-05",
                              notes=None if status == "verified" else "Fictional review reason")

    def test_image_audit_matches_imported_slug_without_staging_records(self):
        import_snapshot(self.path, self.database)
        counts = self.row_counts()
        self.weapon.update(name="Changed fictional name", icon="gta-6/progress/weapons/fictional-gadget.webp")
        self.second.update(icon=None)
        self.write_snapshot([self.second, self.weapon, fictional_weapon("not-imported")])

        references, issues = audit_images(self.path, self.connect())
        self.assertEqual(references, [
            (1, "fictional-gadget", "https://static.metaforge.app/gta-6/progress/weapons/fictional-gadget.webp"),
        ])
        self.assertEqual(issues, ["2 'fictional-second': missing icon"])
        self.assertEqual(self.row_counts(), counts)

    def test_image_audit_rejects_noncanonical_or_mismatched_paths(self):
        import_snapshot(self.path, self.database)
        connection = self.connect()
        for icon in (
            "https://static.metaforge.app/gta-6/progress/weapons/fictional-gadget.webp",
            "//example.invalid/gta-6/progress/weapons/fictional-gadget.webp",
            "gta-6/progress/weapons/../fictional-gadget.webp",
            "gta-6/progress/weapons/%66ictional-gadget.webp",
            "gta-6/progress/weapons/fictional-gadget.webp?x",
            "gta-6/progress/weapons/fictional-second.webp",
        ):
            with self.subTest(icon=icon):
                self.weapon["icon"] = icon
                self.write_snapshot([self.weapon, self.second])
                references, issues = audit_images(self.path, connection)
                self.assertEqual(references, [])
                self.assertIn("invalid icon path", issues[0])

    def test_image_audit_reports_ambiguous_and_missing_snapshot_matches(self):
        import_snapshot(self.path, self.database)
        self.write_snapshot([self.weapon, self.weapon])

        references, issues = audit_images(self.path, self.connect())
        self.assertEqual(references, [])
        self.assertEqual(issues, [
            "1 'fictional-gadget': duplicate snapshot slug",
            "2 'fictional-second': missing snapshot record",
        ])

    def test_imports_once_and_repeating_adds_nothing(self):
        first = import_snapshot(self.path, self.database)
        counts = self.row_counts()
        self.assertEqual(counts["weapons"], 2)
        self.assertEqual(counts["base_ratings"], 10)
        self.assertEqual(counts["stat_definitions"], 6)
        self.assertEqual(counts["attachment_compatibility"], 1)
        self.assertEqual(counts["evidence_reviews"], 0)
        self.assertEqual(counts["evidence"], len(first.catalogue.evidence))

        second = import_snapshot(self.path, self.database)
        self.assertEqual(set(count_records(second.catalogue).values()), {0})
        self.assertEqual(second.counts["already imported: base_ratings"], 10)
        self.assertEqual(self.row_counts(), counts)

    def test_new_provider_records_are_added_alongside_existing_ones(self):
        import_snapshot(self.path, self.database)
        third = fictional_weapon("fictional-third", subcategory="Shotguns")
        self.write_snapshot([self.weapon, self.second, third], [fictional_modification(self.weapon)])
        report = import_snapshot(self.path, self.database)
        self.assertEqual(len(report.catalogue.weapons), 1)
        self.assertEqual([category.name for category in report.catalogue.categories], ["Shotguns"])
        self.assertEqual(report.catalogue.stat_definitions, [])
        self.assertEqual(self.row_counts()["weapons"], 3)

    def test_changed_provider_value_refuses_import_and_changes_nothing(self):
        import_snapshot(self.path, self.database)
        counts = self.row_counts()
        changed = {**self.weapon, "name": "Fictional renamed", "stats": {**self.weapon["stats"], "range": 9}}
        self.write_snapshot([changed, self.second], [fictional_modification(changed)])
        with self.assertRaises(ImportRefused) as raised:
            import_snapshot(self.path, self.database)
        problems = "\n".join(raised.exception.problems)
        self.assertIn("provider weapon name", problems)
        self.assertIn("provider stats.range", problems)
        self.assertEqual(self.row_counts(), counts)

    def test_rejected_provider_records_refuse_import(self):
        self.write_snapshot([self.weapon, {"slug": "fictional-incomplete"}])
        with self.assertRaisesRegex(ImportRefused, "1 provider records were rejected"):
            import_snapshot(self.path, self.database)
        self.assertEqual(self.row_counts()["evidence"], 0)

    def test_failed_import_rolls_back_every_record(self):
        with patch("app.db.load_catalogue.find_rule_violations", return_value=["fictional rule failure"]):
            with self.assertRaisesRegex(CatalogueLoadError, "fictional rule failure"):
                import_snapshot(self.path, self.database)
        self.assertEqual(set(self.row_counts().values()), {0})

    def test_missing_database_is_never_created(self):
        missing = self.database.with_name("missing.db")
        with self.assertRaises(FileNotFoundError):
            import_snapshot(self.path, missing)
        self.assertFalse(missing.exists())

    def test_missing_provider_values_stay_unavailable(self):
        import_snapshot(self.path, self.database)
        detail = get_weapon_detail(self.connect(), 1, ScopeRequest())
        fire_rate = next(rating for rating in detail.base_ratings if rating.stat_name == "Fire rate")
        self.assertFalse(fire_rate.available)
        self.assertIsNone(fire_rate.value)
        self.assertEqual(fire_rate.stat_verification, "community")

    def test_verified_evidence_takes_precedence_and_rejected_and_disputed_claims_are_unavailable(self):
        import_snapshot(self.path, self.database)
        with contextlib.closing(open_connection(self.database)) as connection:
            weapon_id, damage_id, accuracy_id = connection.execute(
                """
                SELECT weapon_names.weapon_id,
                       (SELECT id FROM stat_definitions WHERE display_name = 'Damage'),
                       (SELECT id FROM stat_definitions WHERE display_name = 'Accuracy')
                FROM weapon_names WHERE name = ?
                """,
                (self.weapon["name"],),
            ).fetchone()
            next_id = connection.execute("SELECT max(id) FROM evidence").fetchone()[0] + 1
        handling_evidence_id = self.find_evidence_id("weapons/fictional-gadget: provider stats.handling")
        self.add_records(
            evidence=[
                self.gameplay_evidence(next_id),
                self.gameplay_evidence(next_id + 1),
                self.gameplay_evidence(next_id + 2),
            ],
            evidence_reviews=[
                self.review(1, next_id, "verified"),
                self.review(2, next_id + 1, "verified"),
                self.review(3, next_id + 2, "inconclusive"),
                self.review(4, handling_evidence_id, "rejected"),
            ],
            weapon_names=[WeaponName(id=100, weapon_id=weapon_id, name="Fictional verified name", evidence_id=next_id)],
            base_ratings=[
                BaseRating(id=100, weapon_id=weapon_id, stat_id=damage_id, presentation="value",
                           display_value="7", numeric_value="7", evidence_id=next_id + 1),
                BaseRating(id=101, weapon_id=weapon_id, stat_id=accuracy_id, presentation="value",
                           display_value="8", numeric_value="8", evidence_id=next_id + 2),
            ],
        )

        detail = get_weapon_detail(self.connect(), weapon_id, ScopeRequest())
        self.assertEqual((detail.name.value, detail.name.verification), ("Fictional verified name", "verified"))
        self.assertEqual(detail.verification, "community")
        ratings = {rating.stat_name: rating for rating in detail.base_ratings}
        self.assertEqual((ratings["Damage"].value.display_value, ratings["Damage"].verification), ("7", "verified"))
        self.assertEqual(ratings["Damage"].value.numeric_value, "7")
        self.assertFalse(ratings["Accuracy"].available)
        self.assertEqual(ratings["Accuracy"].reason, UNVERIFIED_SOURCES_DISAGREE)
        self.assertFalse(ratings["Handling"].available)
        self.assertNotIn(handling_evidence_id, [source.evidence_id for source in ratings["Handling"].evidence])
        self.assertEqual((ratings["Range"].value.display_value, ratings["Range"].verification), ("3", "community"))
        self.assertIsNone(ratings["Range"].value.numeric_value)
        self.assertFalse(ratings["Range"].value.scale_verified)

        comparison = self.compare_imported()
        self.assertIsNone(comparison["Damage"].difference)
        self.assertIn("Verified and community", comparison["Damage"].reason)
        self.assertIn(UNVERIFIED_SOURCES_DISAGREE, comparison["Accuracy"].reason)
        self.assertIsNone(comparison["Accuracy"].difference)
        self.assertIsNone(comparison["Handling"].difference)

        counts = self.row_counts()
        report = import_snapshot(self.path, self.database)
        self.assertEqual(set(count_records(report.catalogue).values()), {0})
        self.assertEqual(self.row_counts(), counts)
        with contextlib.closing(open_connection(self.database)) as connection:
            self.assertEqual(find_current_review_status(connection, handling_evidence_id), "rejected")
            self.assertEqual(find_current_review_status(connection, next_id), "verified")

    def test_community_claims_are_hidden_when_a_version_is_requested(self):
        import_snapshot(self.path, self.database)
        with contextlib.closing(open_connection(self.database)) as connection:
            next_id = connection.execute("SELECT max(id) FROM evidence").fetchone()[0] + 1
        self.add_records(
            evidence=[self.gameplay_evidence(next_id, version_scope="all", platform_scope="all")],
            evidence_reviews=[self.review(1, next_id, "verified")],
            game_versions=[GameVersion(id=1, label="Fictional version", evidence_id=next_id)],
        )
        connection = self.connect()
        self.assertEqual(len(list_weapons(connection, ScopeRequest())), 2)
        self.assertEqual(list_weapons(connection, ScopeRequest(version_id=1)), [])

    def test_community_attachment_is_selectable_but_never_applies_effects(self):
        import_snapshot(self.path, self.database)
        connection = self.connect()
        request = ScopeRequest()
        categories = read_modification_categories(self.path)
        detail = get_weapon_detail(connection, 1, request, categories)
        [option] = detail.attachments
        self.assertEqual((option.compatibility, option.selectable, option.name_verification),
                         ("community", True, "community"))

        build = evaluate_build(connection, 1, [option.attachment_id], request, categories)
        self.assertEqual(build.combination.status, "single_attachment_community")
        self.assertTrue(build.build_valid)
        self.assertTrue(all(not rating.available for rating in build.ratings))
        self.assertTrue(all(rating.value_source is None for rating in build.ratings))

    def test_notes_follow_each_weapon_and_unrecognised_notes_never_change_ratings_or_evidence(self):
        shared = fictional_modification(
            self.weapon, compatible_weapons=[reference(self.weapon), reference(self.second)],
            weapon_prices=[
                {"weapon": self.weapon["name"], "included": False, "price": None, "effect": "+1 Fiction, steadier"},
                {"weapon": self.second["name"], "included": False, "price": None, "effect": None},
            ],
        )
        self.write_snapshot([self.weapon, self.second], [shared])
        import_snapshot(self.path, self.database)
        original_database = self.database.read_bytes()
        connection = self.connect()
        request = ScopeRequest()
        metadata = read_modification_metadata(self.path)

        [with_note] = get_weapon_detail(connection, 1, request, metadata.categories, metadata.notes).attachments
        [without_note] = get_weapon_detail(connection, 2, request, metadata.categories, metadata.notes).attachments
        self.assertEqual(with_note.provider_note.model_dump(), {
            "text": "+1 Fiction, steadier", "modification_slug": "fictional-part",
            "weapon_slug": "fictional-gadget", "source_url": "https://metaforge.app/api/gta-6/database",
            "verification": "community",
        })
        self.assertIsNone(without_note.provider_note)

        plain = evaluate_build(connection, 1, [with_note.attachment_id], request, metadata.categories)
        noted = evaluate_build(connection, 1, [with_note.attachment_id], request, metadata.categories, metadata.notes)
        self.assertEqual(noted.selected_attachments[0].provider_note, with_note.provider_note)
        self.assertEqual(noted.ratings, plain.ratings)
        self.assertEqual(noted.combination, plain.combination)
        self.assertTrue(all(not rating.available for rating in noted.ratings))
        self.assertEqual(self.database.read_bytes(), original_database)

    def test_api_uses_provider_categories_and_checks_each_build_independently(self):
        options = [
            fictional_modification(self.weapon, "fictional-grip-a", name="Fictional shared name"),
            fictional_modification(self.weapon, "fictional-grip-b"),
            fictional_modification(self.weapon, "fictional-sight", subcategory="Sight", name="Fictional shared name"),
        ]
        self.write_snapshot([self.weapon, self.second], options)
        import_snapshot(self.path, self.database)
        original_database = self.database.read_bytes()

        with patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": ""}), patch(
            "app.api.catalogue.DEFAULT_METAFORGE_SNAPSHOT_PATH", self.path,
        ), patch.dict(
            app.dependency_overrides, {get_database_path: lambda: self.database},
        ):
            status, detail, _ = send_request("/catalogue/weapons/1")
            self.assertEqual(status, 200, detail)
            attachments = {item["category"]["provider_slug"]: item for item in detail["attachments"]}
            first = attachments["fictional-grip-a"]
            second = attachments["fictional-grip-b"]
            sight = attachments["fictional-sight"]
            self.assertEqual(first["name"], sight["name"])
            self.assertEqual(first["category"]["name"], "Grip")
            self.assertEqual(sight["category"]["name"], "Sight")
            self.assertEqual(sight["category"]["verification"], "community")
            self.assertEqual(sight["category"]["source_url"], "https://metaforge.app/api/gta-6/database")
            self.assertEqual(first["provider_note"]["text"], "+1 Fiction")

            def build(*items):
                return {"weapon_id": 1, "attachment_ids": [item["attachment_id"] for item in items]}

            status, rejected, _ = send_request("/builds/evaluate", method="POST", json_body=build(first, second))
            self.assertEqual(status, 422, rejected)
            self.assertIn("Grip category", rejected["detail"])
            status, comparison, _ = send_request("/builds/compare", method="POST", json_body={
                "build_a": build(first, sight), "build_b": build(second),
            })
            self.assertEqual(status, 200, comparison)
            self.assertEqual(comparison["build_a"]["combination"]["status"], "combination_not_verified")
            self.assertEqual(comparison["build_b"]["combination"]["status"], "single_attachment_community")
            for side, expected in (("build_a", build(first, sight)), ("build_b", build(second))):
                self.assertEqual(
                    [item["attachment_id"] for item in comparison[side]["selected_attachments"]],
                    expected["attachment_ids"],
                )
            status, rejected, _ = send_request("/builds/compare", method="POST", json_body={
                "build_a": build(first), "build_b": build(first, second),
            })
            self.assertEqual(status, 422, rejected)
            self.assertTrue(rejected["detail"].startswith("Build B: "))

        self.assertEqual(self.database.read_bytes(), original_database)

    def test_unavailable_or_ambiguous_metaforge_categories_do_not_allow_selection(self):
        import_snapshot(self.path, self.database)
        connection = self.connect()
        request = ScopeRequest()
        modification = fictional_modification(self.weapon)
        for rows in ([], [modification, modification], [
            {**modification, "subcategory": None},
        ], [{**modification, "subcategory": "Other"}], [{**modification, "subcategory": "Colors"}]):
            with self.subTest(rows=rows):
                self.write_snapshot([self.weapon, self.second], rows)
                categories = read_modification_categories(self.path)
                detail = get_weapon_detail(connection, 1, request, categories)
                [option] = detail.attachments
                self.assertIsNone(option.category)
                self.assertFalse(option.selectable)
                self.assertEqual(option.compatibility, "community")
                self.assertIn("category unavailable", option.selection_reason)

        missing_path = self.path.with_name("missing.json")
        with patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": ""}), patch(
            "app.api.catalogue.DEFAULT_METAFORGE_SNAPSHOT_PATH", missing_path,
        ), patch.dict(
            app.dependency_overrides, {get_database_path: lambda: self.database},
        ), self.assertLogs("app.api.catalogue", level="WARNING") as logs:
            status, detail, _ = send_request("/catalogue/weapons/1")
            self.assertEqual(status, 200, detail)
            self.assertFalse(detail["attachments"][0]["selectable"])
            self.assertIsNone(detail["attachments"][0]["provider_note"])
            status, body, _ = send_request("/builds/evaluate", method="POST", json_body={
                "weapon_id": 1, "attachment_ids": [option.attachment_id],
            })
        self.assertEqual(status, 422, body)
        self.assertIn("category unavailable", body["detail"])
        self.assertIn(str(missing_path), logs.output[0])
        self.assertIn("METAFORGE_SNAPSHOT_PATH", logs.output[0])

    def test_snapshot_override_takes_precedence_over_the_default(self):
        modification = fictional_modification(self.weapon)
        self.write_snapshot([self.weapon], [modification])
        default_path = self.path.with_name("default.json")
        default_path.write_text("invalid json", encoding="utf-8")

        with patch("app.api.catalogue.DEFAULT_METAFORGE_SNAPSHOT_PATH", default_path), patch.dict(
            os.environ, {"METAFORGE_SNAPSHOT_PATH": str(self.path)},
        ):
            self.assertEqual(get_modification_metadata().categories, {modification["slug"]: "Grip"})

    def test_malformed_snapshot_still_returns_service_unavailable(self):
        self.path.write_text("invalid json", encoding="utf-8")
        with patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": str(self.path)}), self.assertLogs(
            "app.api.catalogue", level="ERROR",
        ):
            status, body, _ = send_request("/catalogue/weapons/1")
        self.assertEqual(status, 503, body)
        self.assertIn("snapshot could not be loaded", body["detail"])

    def compare_imported(self, attachments=()):
        connection = self.connect()
        request = ScopeRequest()
        first = evaluate_build(connection, 1, list(attachments), request, read_modification_categories(self.path))
        second = evaluate_build(connection, 2, [], request)
        comparison = compare_builds(connection, first, second, request)
        return {row.stat_name: row for row in comparison.stats}

    def test_community_comparison_preserves_provenance_and_exact_differences(self):
        self.second["stats"].update(damage=1.15, accuracy=10, magazine=32)
        self.write_snapshot([self.weapon, self.second])
        import_snapshot(self.path, self.database)
        rows = self.compare_imported()
        for label in ("Damage", "Accuracy", "Handling", "Range"):
            row = rows[label]
            self.assertEqual(row.community_scale.unit, "points_out_of_10")
            self.assertEqual(row.community_scale.field, label.lower())
            self.assertEqual(row.community_scale.source_url, "https://metaforge.app/gta-6/best-weapons-gta-6")
            self.assertIsNone(row.scale_evidence)
            self.assertEqual(row.rating_a.verification, "community")
            self.assertFalse(row.rating_a.value.scale_verified)
            self.assertIsNone(row.rating_a.value.numeric_value)
        self.assertEqual(rows["Damage"].difference, "0.10")
        self.assertEqual((rows["Damage"].difference_a, rows["Damage"].difference_b), ("+0.10", "-0.10"))
        # Numerical ordering only: A is higher for Damage, B is higher for Accuracy and Magazine.
        self.assertEqual(
            [rows[label].higher_build for label in ("Damage", "Accuracy", "Magazine", "Handling", "Fire rate")],
            ["A", "B", "B", None, None],
        )
        self.assertEqual(rows["Accuracy"].difference, "-10")
        self.assertEqual(rows["Magazine"].difference, "-28")
        self.assertEqual(rows["Magazine"].community_scale.unit, "rounds")
        for label in ("Damage", "Accuracy", "Magazine"):
            self.assertIsNone(rows[label].winner)
            self.assertIsNone(rows[label].better_direction)
            self.assertIsNone(rows[label].direction_evidence)
            self.assertIn("better", rows[label].reason)
        self.assertEqual((rows["Handling"].difference, rows["Handling"].winner), ("0", "No difference"))
        self.assertIsNone(rows["Fire rate"].difference)

    def test_invalid_missing_and_undocumented_values_cannot_be_compared(self):
        self.weapon["stats"].update(damage=10.1, accuracy=-1, magazine=2.5, handling=None, fire_rate=1)
        self.second["stats"]["fire_rate"] = 1
        self.write_snapshot([self.weapon, self.second])
        import_snapshot(self.path, self.database)
        rows = self.compare_imported()
        for label in ("Damage", "Accuracy", "Magazine", "Handling", "Fire rate"):
            self.assertIsNone(rows[label].difference)
            self.assertIsNone(rows[label].community_scale)
            self.assertIsNotNone(rows[label].reason)

    def test_incompatible_provider_fields_and_invalid_numbers_do_not_fall_back_to_label(self):
        self.second["stats"]["damage"] = 4
        self.write_snapshot([self.weapon, self.second])
        import_snapshot(self.path, self.database)
        connection = self.connect()
        request = ScopeRequest()
        first = evaluate_build(connection, 1, [], request)
        second = evaluate_build(connection, 2, [], request)
        damage = next(rating for rating in second.ratings if rating.stat_name == "Damage")
        damage.evidence[0].notes = "MetaForge weapons/fictional-second: provider stats.magazine"
        result = compare_builds(connection, first, second, request)
        row = next(item for item in result.stats if item.stat_id == damage.stat_id)
        self.assertIn("different community scales", row.reason)
        self.assertIsNone(row.difference)
        damage.evidence[0].notes = "MetaForge weapons/fictional-second: provider stats.damage"
        for invalid in ("NaN", "Infinity", "not a number", "1.5"):
            with self.subTest(invalid=invalid):
                damage.value.display_value = invalid
                result = compare_builds(connection, first, second, request)
                row = next(item for item in result.stats if item.stat_id == damage.stat_id)
                self.assertIsNone(row.difference)
                self.assertIsNone(row.winner)

    def test_no_community_difference_when_attachment_effects_are_missing(self):
        import_snapshot(self.path, self.database)
        rows = self.compare_imported([1])
        self.assertTrue(all(row.difference is None and row.community_scale is None for row in rows.values()))

    def import_noted(self, *modifications):
        self.write_snapshot([self.weapon, self.second], modifications)
        import_snapshot(self.path, self.database)
        return read_modification_metadata(self.path)

    def noted(self, slug, subcategory, effect, weapon=None):
        weapon = weapon or self.weapon
        return fictional_modification(weapon, slug, name=f"Fictional {slug}", subcategory=subcategory, weapon_prices=[
            {"weapon": weapon["name"], "included": False, "price": None, "effect": effect},
        ])

    def evaluate_noted(self, metadata, weapon_id, *slugs):
        connection = self.connect()
        request = ScopeRequest()
        detail = get_weapon_detail(connection, weapon_id, request, metadata.categories, metadata.notes)
        ids = {option.category.provider_slug: option.attachment_id for option in detail.attachments}
        return evaluate_build(connection, weapon_id, [ids[slug] for slug in slugs], request,
                              metadata.categories, metadata.notes)

    def test_community_estimates_add_exactly_and_leave_unmentioned_stats_at_base(self):
        metadata = self.import_noted(
            self.noted("fictional-trigger", "Trigger", "+0.15 Damage, +0.1 Handling"),
            self.noted("fictional-scope", "Sight", "+0.2 Accuracy, Slight fictional zoom."),
            self.noted("fictional-magazine", "Magazine", "+5 Mag Size"),
        )
        original_database = self.database.read_bytes()

        plain = self.evaluate_noted(metadata, 1)
        self.assertIsNone(plain.community_estimate)
        self.assertTrue(all(rating.value_source in ("base_rating", None) for rating in plain.ratings))

        build = self.evaluate_noted(metadata, 1, "fictional-trigger", "fictional-scope", "fictional-magazine")
        self.assertEqual(build.combination.status, "combination_not_verified")
        self.assertEqual((build.community_estimate.complete, build.community_estimate.reason), (True, None))
        ratings = {rating.stat_name: rating for rating in build.ratings}
        expected = {"Damage": ("1.40", "+0.15"), "Accuracy": ("0.2", "+0.2"), "Handling": ("2.1", "+0.1"),
                    "Range": ("3", "0"), "Magazine": ("9", "+5")}
        for label, (value, change) in expected.items():
            rating = ratings[label]
            self.assertEqual((rating.value.display_value, rating.change_from_base), (value, change), label)
            self.assertEqual((rating.value_source, rating.verification), ("community_estimate", "community"))
            self.assertFalse(rating.value.scale_verified)
            self.assertIsNone(rating.value.numeric_value)
            self.assertEqual(rating.evidence, rating.base_rating.evidence)
        self.assertEqual(ratings["Range"].community_changes, [])
        [scope_change] = ratings["Accuracy"].community_changes
        self.assertEqual((scope_change.change, scope_change.note.text), ("+0.2", "+0.2 Accuracy, Slight fictional zoom."))
        self.assertEqual(ratings["Magazine"].community_scale.unit, "rounds")
        self.assertFalse(ratings["Fire rate"].available)
        self.assertIsNone(ratings["Fire rate"].value_source)

        # Removing every selection restores the unmodified base ratings.
        self.assertEqual(self.evaluate_noted(metadata, 1).ratings, plain.ratings)
        self.assertEqual(self.database.read_bytes(), original_database)

    def test_missing_or_qualitative_notes_make_every_estimate_unavailable(self):
        metadata = self.import_noted(
            self.noted("fictional-trigger", "Trigger", "+0.1 Handling"),
            self.noted("fictional-scope", "Sight", "Fictional view toggle."),
            self.noted("fictional-grip", "Grip", None),
            self.noted("fictional-stock", "Stock", "+1 Fiction"),
        )
        for slug in ("fictional-scope", "fictional-grip", "fictional-stock"):
            with self.subTest(slug=slug):
                build = self.evaluate_noted(metadata, 1, "fictional-trigger", slug)
                self.assertFalse(build.community_estimate.complete)
                self.assertIn(f"Fictional {slug}", build.community_estimate.reason)
                self.assertNotIn("Fictional fictional-trigger", build.community_estimate.reason)
                self.assertTrue(all(not rating.available for rating in build.ratings))
                self.assertTrue(all(rating.value_source is None for rating in build.ratings))

    def test_notes_are_never_transferred_between_weapons(self):
        shared = self.noted("fictional-trigger", "Trigger", "+0.1 Handling")
        shared["compatible_weapons"].append(reference(self.second))
        shared["weapon_prices"].append({"weapon": self.second["name"], "included": False, "price": None})
        metadata = self.import_noted(shared)
        self.assertEqual(self.evaluate_noted(metadata, 1, "fictional-trigger").community_estimate.complete, True)
        other = self.evaluate_noted(metadata, 2, "fictional-trigger")
        self.assertFalse(other.community_estimate.complete)
        self.assertTrue(all(not rating.available for rating in other.ratings))

    def test_estimates_outside_the_scale_are_unavailable_without_clamping(self):
        # Fictional base values: Damage 1.25, Accuracy 0, Handling 2, Range 3, Magazine 4.
        cases = {
            "-0.1 Accuracy, +8 Handling, -3 Range": {"Accuracy": None, "Handling": "10", "Range": "0"},
            "+8.76 Damage, -4 Mag Size": {"Damage": None, "Magazine": "0"},
            "-5 Mag Size": {"Magazine": None},
            "+0.5 Mag Size": {"Magazine": None},
        }
        for number, (effect, expected) in enumerate(cases.items()):
            with self.subTest(effect=effect):
                self.database = self.database.with_name(f"case-{number}.db")
                initialise_database(self.database)
                metadata = self.import_noted(self.noted("fictional-trigger", "Trigger", effect))
                build = self.evaluate_noted(metadata, 1, "fictional-trigger")
                ratings = {rating.stat_name: rating for rating in build.ratings}
                for label, value in expected.items():
                    if value is None:
                        self.assertFalse(ratings[label].available, label)
                        self.assertEqual(ratings[label].reason, "Calculated estimate exceeds the supported rating range.")
                    else:
                        self.assertEqual(ratings[label].value.display_value, value, label)
                comparison = compare_builds(self.connect(), build, self.evaluate_noted(metadata, 2), ScopeRequest())
                for row in comparison.stats:
                    if expected.get(row.stat_name, "valid") is None:
                        self.assertIsNone(row.difference)
                        self.assertIsNone(row.higher_build)

    def test_verified_and_conflicting_base_ratings_are_never_estimated(self):
        metadata = self.import_noted(self.noted("fictional-trigger", "Trigger", "+1 Damage, +1 Accuracy, +1 Range"))
        with contextlib.closing(open_connection(self.database)) as connection:
            damage_id, accuracy_id = connection.execute(
                "SELECT (SELECT id FROM stat_definitions WHERE display_name = 'Damage'),"
                " (SELECT id FROM stat_definitions WHERE display_name = 'Accuracy')"
            ).fetchone()
            next_id = connection.execute("SELECT max(id) FROM evidence").fetchone()[0] + 1
        self.add_records(
            evidence=[self.gameplay_evidence(next_id), self.gameplay_evidence(next_id + 1)],
            evidence_reviews=[self.review(1, next_id, "verified"), self.review(2, next_id + 1, "inconclusive")],
            base_ratings=[
                BaseRating(id=100, weapon_id=1, stat_id=damage_id, presentation="value",
                           display_value="7", numeric_value="7", evidence_id=next_id),
                BaseRating(id=101, weapon_id=1, stat_id=accuracy_id, presentation="value",
                           display_value="8", numeric_value="8", evidence_id=next_id + 1),
            ],
        )
        ratings = {rating.stat_name: rating for rating in self.evaluate_noted(metadata, 1, "fictional-trigger").ratings}
        self.assertEqual(ratings["Damage"].base_rating.verification, "verified")
        self.assertFalse(ratings["Damage"].available)
        self.assertNotEqual(ratings["Damage"].value_source, "community_estimate")
        self.assertFalse(ratings["Accuracy"].available)
        self.assertEqual(ratings["Accuracy"].base_rating.reason, UNVERIFIED_SOURCES_DISAGREE)
        self.assertEqual((ratings["Range"].value.display_value, ratings["Range"].value_source), ("4", "community_estimate"))

    def test_estimates_compare_independently_with_exact_differences(self):
        metadata = self.import_noted(
            self.noted("fictional-trigger", "Trigger", "+0.3 Damage"),
            self.noted("fictional-barrel", "Barrel", "-0.3 Damage"),
        )
        connection = self.connect()
        same_weapon = compare_builds(
            connection,
            self.evaluate_noted(metadata, 1, "fictional-trigger"),
            self.evaluate_noted(metadata, 1, "fictional-barrel"),
            ScopeRequest(),
        )
        damage = next(row for row in same_weapon.stats if row.stat_name == "Damage")
        self.assertEqual((damage.rating_a.value.display_value, damage.rating_b.value.display_value), ("1.55", "0.95"))
        self.assertEqual((damage.difference_a, damage.difference_b, damage.higher_build), ("+0.60", "-0.60", "A"))
        self.assertIsNone(damage.winner)
        handling = next(row for row in same_weapon.stats if row.stat_name == "Handling")
        self.assertEqual((handling.difference, handling.higher_build), ("0", None))

        against_base = compare_builds(
            connection, self.evaluate_noted(metadata, 1, "fictional-barrel"), self.evaluate_noted(metadata, 1),
            ScopeRequest(),
        )
        damage = next(row for row in against_base.stats if row.stat_name == "Damage")
        self.assertEqual((damage.difference_a, damage.higher_build), ("-0.30", "B"))
        self.assertEqual(damage.rating_b.value_source, "base_rating")

    def test_an_incompatible_combination_produces_no_estimate_or_comparison(self):
        metadata = self.import_noted(
            self.noted("fictional-trigger", "Trigger", "+0.3 Damage"),
            self.noted("fictional-barrel", "Barrel", "-0.1 Handling"),
        )
        connection = self.connect()
        detail = get_weapon_detail(connection, 1, ScopeRequest(), metadata.categories, metadata.notes)
        ids = sorted(option.attachment_id for option in detail.attachments)
        next_evidence = connection.execute("SELECT max(id) FROM evidence").fetchone()[0] + 1
        next_set = (connection.execute("SELECT max(id) FROM attachment_sets").fetchone()[0] or 0) + 1
        next_review = (connection.execute("SELECT max(id) FROM evidence_reviews").fetchone()[0] or 0) + 1
        next_finding = (connection.execute("SELECT max(id) FROM attachment_compatibility").fetchone()[0] or 0) + 1
        self.add_records(
            evidence=[self.gameplay_evidence(next_evidence)],
            evidence_reviews=[self.review(next_review, next_evidence, "verified")],
            attachment_sets=[AttachmentSet(id=next_set, weapon_id=1, attachment_ids=ids)],
            attachment_compatibility=[AttachmentCompatibility(
                id=next_finding, attachment_set_id=next_set, finding="incompatible", evidence_id=next_evidence)],
        )

        build = self.evaluate_noted(metadata, 1, "fictional-trigger", "fictional-barrel")
        self.assertEqual(build.combination.status, "combination_not_possible")
        self.assertFalse(build.build_valid)
        self.assertIsNone(build.community_estimate)
        self.assertTrue(all(not rating.available and rating.value_source is None for rating in build.ratings))
        self.assertTrue(all(rating.change_from_base is None for rating in build.ratings))

        # Each modification alone still has its own estimate; only the combination is blocked.
        self.assertTrue(self.evaluate_noted(metadata, 1, "fictional-trigger").community_estimate.complete)

        comparison = compare_builds(connection, build, self.evaluate_noted(metadata, 2), ScopeRequest())
        self.assertFalse(comparison.comparison_valid)
        for row in comparison.stats:
            self.assertEqual(row.reason, "An incompatible build cannot be compared.")
            self.assertEqual((row.difference, row.difference_a, row.higher_build, row.winner), (None, None, None, None))

    def test_cli_requires_an_explicit_import_target(self):
        for arguments in (["--import", str(self.path)], ["--dry-run", "--database", str(self.database), str(self.path)],
                          [str(self.path)]):
            with self.subTest(arguments=arguments):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    main(arguments)
        self.assertEqual(self.row_counts()["evidence"], 0)

    def test_cli_import_reports_counts(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["--import", "--database", str(self.database), str(self.path)]), 0)
        self.assertIn("Committed to", output.getvalue())
        self.assertIn("weapons: 2", output.getvalue())
        errors = io.StringIO()
        self.write_snapshot([{**self.weapon, "name": "Fictional renamed"}, self.second])
        with contextlib.redirect_stderr(errors):
            self.assertEqual(main(["--import", "--database", str(self.database), str(self.path)]), 1)
        self.assertIn("Nothing was imported", errors.getvalue())
