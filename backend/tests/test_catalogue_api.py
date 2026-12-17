"""Tests for the read-only catalogue API.

Each test builds a small fictional catalogue, loads it into a temporary
database with the catalogue loader, then sends real requests to the FastAPI
application. Nothing here describes GTA 6.

FastAPI's TestClient needs the httpx package, which is not installed. The
send_request() helper calls the application directly instead, using the
ASGI interface that web servers such as Uvicorn use. This still exercises
routing, query validation, error responses and response models.
"""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from app.api.catalogue import get_database_path
from app.db.initialise import initialise_database
from app.db.load_catalogue import load_catalogue
from app.main import app
from app.services.catalogue import CATEGORY_NAME_NOT_VERIFIED
from app.services.evidence import (
    BROADER_CLAIM_DISPUTED,
    CONFLICTING_EVIDENCE,
    EVIDENCE_REJECTED,
    NO_EVIDENCE,
    NO_EVIDENCE_FOR_REQUEST,
    NOT_YET_REVIEWED,
    REVIEWED_NOT_CONFIRMED,
    VALUES_VARY,
)


def send_request(path, parameters=None, headers=None, method="GET", json_body=None, *, application=app):
    """Send a request to the application.

    Returns (status code, decoded JSON body, response headers). Header names
    are lower case. json_body, if given, is sent as a JSON request body.
    """
    query_string = urlencode(parameters or {})
    request_headers = [(b"host", b"testserver")]
    body_bytes = b""
    if json_body is not None:
        body_bytes = json.dumps(json_body).encode()
        request_headers.append((b"content-type", b"application/json"))
    for name, value in (headers or {}).items():
        request_headers.append((name.lower().encode(), value.encode()))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": query_string.encode(),
        "headers": request_headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    sent_messages = []

    async def receive():
        return {"type": "http.request", "body": body_bytes, "more_body": False}

    async def send(message):
        sent_messages.append(message)

    async def run_request():
        await application(scope, receive, send)

    asyncio.run(run_request())

    status_code = sent_messages[0]["status"]
    response_headers = {}
    for name, value in sent_messages[0]["headers"]:
        response_headers[name.decode().lower()] = value.decode()
    body = b""
    for message in sent_messages:
        if message["type"] == "http.response.body":
            body += message.get("body", b"")
    # A CORS preflight response is plain text, not JSON.
    is_json = response_headers.get("content-type", "").startswith("application/json")
    decoded_body = json.loads(body) if is_json else None
    return status_code, decoded_body, response_headers


class FictionalCatalogue:
    """Builds a catalogue file of clearly fictional records.

    Each method adds one fact and returns its id. A fact uses new verified
    evidence with an unknown scope unless an evidence id is passed in.
    """

    def __init__(self):
        self.sections = {}
        self.last_ids = {}

    def add(self, section, record):
        self.last_ids[section] = self.last_ids.get(section, 0) + 1
        record = {"id": self.last_ids[section], **record}
        self.sections.setdefault(section, []).append(record)
        return record["id"]

    def evidence(self, review="verified", version="unknown", platform="unknown"):
        """Add evidence. version and platform are 'unknown', 'all' or a specific id."""
        record = {
            "source_name": "Fictional test source",
            "source_url": "https://example.invalid/source",
            "source_type": "community_source",
        }
        if isinstance(version, int):
            record.update(version_scope="specific", game_version_id=version)
        else:
            record["version_scope"] = version
        if isinstance(platform, int):
            record.update(platform_scope="specific", platform_id=platform)
        else:
            record["platform_scope"] = platform

        evidence_id = self.add("evidence", record)
        if review is not None:
            self.review(evidence_id, review)
        return evidence_id

    def review(self, evidence_id, status, date_checked="2025-01-15"):
        record = {"evidence_id": evidence_id, "review_status": status, "date_checked": date_checked}
        if status != "verified":
            record["notes"] = "Fictional review note."
        return self.add("evidence_reviews", record)

    def evidence_or_new(self, evidence_id):
        if evidence_id is None:
            return self.evidence()
        return evidence_id

    def version(self, label):
        return self.add("game_versions", {"label": label, "evidence_id": self.evidence()})

    def platform(self, name):
        return self.add("platforms", {"name": name, "evidence_id": self.evidence()})

    def weapon(self, appearance=None, base_weapon=None):
        return self.add(
            "weapons",
            {
                "appearance_evidence_id": self.evidence_or_new(appearance),
                "base_weapon_evidence_id": self.evidence_or_new(base_weapon),
            },
        )

    def weapon_name(self, weapon_id, name, evidence=None):
        record = {"weapon_id": weapon_id, "name": name, "evidence_id": self.evidence_or_new(evidence)}
        return self.add("weapon_names", record)

    def category(self, name, evidence=None):
        return self.add("categories", {"name": name, "evidence_id": self.evidence_or_new(evidence)})

    def weapon_category(self, weapon_id, category_id, evidence=None):
        record = {"weapon_id": weapon_id, "category_id": category_id, "evidence_id": self.evidence_or_new(evidence)}
        return self.add("weapon_categories", record)

    def stat(self, display_name, evidence=None):
        return self.add("stat_definitions", {"display_name": display_name, "evidence_id": self.evidence_or_new(evidence)})

    def scale(self, description, evidence=None):
        record = {
            "description": description,
            "better_direction": "not_established",
            "evidence_id": self.evidence_or_new(evidence),
        }
        return self.add("rating_scales", record)

    def rating(self, weapon_id, stat_id, evidence=None, **values):
        record = {"weapon_id": weapon_id, "stat_id": stat_id, "evidence_id": self.evidence_or_new(evidence)}
        record.update(values)
        return self.add("base_ratings", record)

    def image(self, weapon_id, is_main=True, usage_permission="allowed", image_evidence=None, permission_evidence=None):
        record = {
            "weapon_id": weapon_id,
            "asset_ref": "images/fictional-test-image.png",
            "image_type": "artwork",
            "is_main": is_main,
            "usage_permission": usage_permission,
            "image_evidence_id": self.evidence_or_new(image_evidence),
        }
        if usage_permission == "allowed":
            record["permission_evidence_id"] = self.evidence_or_new(permission_evidence)
        return self.add("weapon_images", record)

    def attachment(self, name, evidence=None):
        return self.add("attachments", {"name": name, "evidence_id": self.evidence_or_new(evidence)})

    def attachment_set(self, weapon_id, attachment_ids):
        return self.add("attachment_sets", {"weapon_id": weapon_id, "attachment_ids": attachment_ids})

    def compatibility(self, attachment_set_id, finding, evidence=None):
        record = {"attachment_set_id": attachment_set_id, "finding": finding, "evidence_id": self.evidence_or_new(evidence)}
        return self.add("attachment_compatibility", record)

    def effect(self, weapon_id, attachment_set_id, stat_id, effect_kind, evidence=None, **values):
        """Add an attachment effect. values are its optional columns, such as change_value."""
        record = {
            "weapon_id": weapon_id,
            "attachment_set_id": attachment_set_id,
            "stat_id": stat_id,
            "effect_kind": effect_kind,
            "evidence_id": self.evidence_or_new(evidence),
        }
        record.update(values)
        return self.add("attachment_effects", record)


class CatalogueApiTestCase(unittest.TestCase):
    """Points the API at an empty temporary database for each test."""

    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.temporary_folder = Path(temporary_directory.name)
        self.database_path = self.temporary_folder / "test_catalogue.db"
        initialise_database(self.database_path)

        app.dependency_overrides[get_database_path] = lambda: self.database_path
        self.addCleanup(app.dependency_overrides.clear)

        self.catalogue = FictionalCatalogue()

    def load(self):
        file_path = self.temporary_folder / "catalogue.json"
        file_path.write_text(json.dumps(self.catalogue.sections), encoding="utf-8")
        load_catalogue(file_path, self.database_path)

    def get(self, path, expected_status=200, **parameters):
        status_code, body, _ = send_request(path, parameters)
        self.assertEqual(status_code, expected_status, body)
        return body

    def get_weapon(self, weapon_id, **parameters):
        return self.get(f"/catalogue/weapons/{weapon_id}", **parameters)


class EmptyCatalogueTests(CatalogueApiTestCase):
    def test_every_list_endpoint_returns_an_empty_list(self):
        for path in ["/catalogue/weapons", "/catalogue/categories", "/catalogue/versions", "/catalogue/platforms"]:
            with self.subTest(path=path):
                self.assertEqual(self.get(path), [])

    def test_a_weapon_that_does_not_exist_is_not_found(self):
        body = self.get("/catalogue/weapons/1", expected_status=404)
        self.assertEqual(body["detail"], "No weapon with id 1 is confirmed for this request.")

    def test_reports_a_missing_database(self):
        app.dependency_overrides[get_database_path] = lambda: self.temporary_folder / "missing.db"

        body = self.get("/catalogue/weapons", expected_status=503)
        self.assertIn("has not been created", body["detail"])


class CrossOriginTests(CatalogueApiTestCase):
    def test_the_local_frontend_is_allowed_to_read_the_catalogue(self):
        _, _, headers = send_request("/catalogue/weapons", headers={"Origin": "http://127.0.0.1:5173"})
        self.assertEqual(headers.get("access-control-allow-origin"), "http://127.0.0.1:5173")

    def test_other_websites_are_not_allowed(self):
        _, _, headers = send_request("/catalogue/weapons", headers={"Origin": "https://example.invalid"})
        self.assertNotIn("access-control-allow-origin", headers)

    def test_the_local_frontend_is_allowed_to_send_a_build_for_evaluation(self):
        # Browsers send this "preflight" request before a JSON POST from another origin.
        preflight_headers = {
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }
        status_code, _, headers = send_request("/builds/evaluate", headers=preflight_headers, method="OPTIONS")

        self.assertEqual(status_code, 200)
        self.assertEqual(headers.get("access-control-allow-origin"), "http://127.0.0.1:5173")
        self.assertIn("POST", headers.get("access-control-allow-methods"))
        self.assertIn("content-type", headers.get("access-control-allow-headers").lower())


class InvalidRequestTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.catalogue.weapon()
        self.unverified_version = self.catalogue.add(
            "game_versions", {"label": "Fictional unverified version", "evidence_id": self.catalogue.evidence(review=None)}
        )
        self.load()

    def test_rejects_values_of_the_wrong_type(self):
        cases = [
            ("/catalogue/weapons/not-a-number", {}),
            ("/catalogue/weapons", {"version_id": "latest"}),
            ("/catalogue/weapons", {"category_id": "1.5"}),
        ]
        for path, parameters in cases:
            with self.subTest(path=path, parameters=parameters):
                self.get(path, expected_status=422, **parameters)

    def test_rejects_an_empty_search(self):
        self.get("/catalogue/weapons", expected_status=422, search="")

    def test_rejects_unknown_or_unverified_versions_and_platforms(self):
        cases = [
            ({"version_id": 99}, "No verified game version has id 99."),
            ({"version_id": self.unverified_version}, f"No verified game version has id {self.unverified_version}."),
            ({"platform_id": 99}, "No verified platform has id 99."),
        ]
        for parameters, expected_detail in cases:
            for path in ["/catalogue/weapons", "/catalogue/weapons/1", "/catalogue/categories"]:
                with self.subTest(path=path, parameters=parameters):
                    body = self.get(path, expected_status=422, **parameters)
                    self.assertEqual(body["detail"], expected_detail)

    def test_rejects_an_unknown_category_filter(self):
        body = self.get("/catalogue/weapons", expected_status=422, category_id=99)
        self.assertEqual(body["detail"], "No category with id 99 is verified for this request.")


class LabelListTests(CatalogueApiTestCase):
    def test_lists_only_verified_versions_platforms_and_categories_with_their_sources(self):
        self.catalogue.version("Fictional version 1.0")
        self.catalogue.add("game_versions", {"label": "Fictional version 2.0", "evidence_id": self.catalogue.evidence(review="inconclusive")})
        self.catalogue.platform("Fictional platform")
        self.catalogue.add("platforms", {"name": "Fictional rejected platform", "evidence_id": self.catalogue.evidence(review="rejected")})
        self.catalogue.category("Fictional Category")
        self.catalogue.category("Fictional Unreviewed Category", evidence=self.catalogue.evidence(review=None))
        self.load()

        versions = self.get("/catalogue/versions")
        platforms = self.get("/catalogue/platforms")
        categories = self.get("/catalogue/categories")

        self.assertEqual([version["label"] for version in versions], ["Fictional version 1.0"])
        self.assertEqual([platform["name"] for platform in platforms], ["Fictional platform"])
        self.assertEqual([category["name"] for category in categories], ["Fictional Category"])
        self.assertEqual(versions[0]["evidence"][0]["source_name"], "Fictional test source")
        self.assertEqual(versions[0]["evidence"][0]["current_review"]["date_checked"], "2025-01-15")

    def test_categories_are_filtered_by_version(self):
        version_v = self.catalogue.version("Fictional version V")
        version_w = self.catalogue.version("Fictional version W")
        self.catalogue.category("Fictional V Category", evidence=self.catalogue.evidence(version=version_v))
        self.load()

        names_for_v = [category["name"] for category in self.get("/catalogue/categories", version_id=version_v)]
        names_for_w = [category["name"] for category in self.get("/catalogue/categories", version_id=version_w)]

        self.assertEqual(names_for_v, ["Fictional V Category"])
        self.assertEqual(names_for_w, [])


class WeaponAdmissionTests(CatalogueApiTestCase):
    def test_a_confirmed_weapon_is_listed_with_its_verified_information(self):
        weapon_id = self.catalogue.weapon()
        self.catalogue.weapon_name(weapon_id, "Fictional Test Pistol")
        category_id = self.catalogue.category("Fictional Category")
        self.catalogue.weapon_category(weapon_id, category_id)
        self.catalogue.image(weapon_id)
        self.load()

        [weapon] = self.get("/catalogue/weapons")

        self.assertEqual(weapon["id"], weapon_id)
        self.assertEqual(weapon["name"]["value"], "Fictional Test Pistol")
        self.assertTrue(weapon["name"]["available"])
        self.assertEqual(weapon["name"]["evidence"][0]["current_review"]["review_status"], "verified")
        self.assertEqual(weapon["category"]["value"], {"id": category_id, "name": "Fictional Category"})
        self.assertTrue(weapon["main_image"]["available"])

    def test_weapons_without_verified_admission_facts_are_hidden(self):
        cases = {
            "appearance not reviewed": {"appearance": self.catalogue.evidence(review=None)},
            "base weapon inconclusive": {"base_weapon": self.catalogue.evidence(review="inconclusive")},
            "appearance rejected": {"appearance": self.catalogue.evidence(review="rejected")},
        }
        hidden_weapon_ids = []
        for evidence in cases.values():
            hidden_weapon_ids.append(self.catalogue.weapon(**evidence))
        confirmed_weapon_id = self.catalogue.weapon()
        self.load()

        listed_ids = [weapon["id"] for weapon in self.get("/catalogue/weapons")]
        self.assertEqual(listed_ids, [confirmed_weapon_id])
        for weapon_id in hidden_weapon_ids:
            with self.subTest(weapon_id=weapon_id):
                self.get(f"/catalogue/weapons/{weapon_id}", expected_status=404)

    def test_a_confirmed_weapon_stays_discoverable_when_everything_else_is_unavailable(self):
        weapon_id = self.catalogue.weapon()
        self.catalogue.stat("Fictional Stat")
        self.load()

        [summary] = self.get("/catalogue/weapons")
        detail = self.get_weapon(weapon_id)

        self.assertEqual(summary["id"], weapon_id)
        self.assertEqual(
            summary["name"],
            {"available": False, "value": None, "verification": None, "reason": NO_EVIDENCE, "evidence": []},
        )
        self.assertEqual(summary["category"]["reason"], NO_EVIDENCE)
        self.assertEqual(summary["main_image"], {"available": False, "value": None, "reason": "No main image recorded"})
        self.assertEqual(detail["base_ratings"][0]["reason"], NO_EVIDENCE)
        self.assertIsNone(detail["base_ratings"][0]["value"])
        self.assertEqual(detail["images"], [])
        self.assertEqual(detail["attachments"], [])
        self.assertEqual(len(detail["appearance_evidence"]), 1)
        self.assertEqual(len(detail["base_weapon_evidence"]), 1)


class ReviewHistoryTests(CatalogueApiTestCase):
    def name_field_after_reviews(self, reviews):
        """Return the weapon's name field after its evidence receives the given (status, date) reviews."""
        weapon_id = self.catalogue.weapon()
        name_evidence = self.catalogue.evidence(review=None)
        for status, date_checked in reviews:
            self.catalogue.review(name_evidence, status, date_checked)
        self.catalogue.weapon_name(weapon_id, "Fictional Reviewed Name", evidence=name_evidence)
        self.load()
        return self.get_weapon(weapon_id)["name"]

    def test_unreviewed_evidence_is_not_presented_as_confirmed(self):
        name = self.name_field_after_reviews([])
        self.assertEqual((name["available"], name["value"], name["reason"]), (False, None, NOT_YET_REVIEWED))

    def test_inconclusive_review_is_reported_differently_from_unreviewed(self):
        name = self.name_field_after_reviews([("inconclusive", "2025-01-15")])
        self.assertEqual(name["reason"], REVIEWED_NOT_CONFIRMED)

    def test_a_later_rejection_replaces_an_earlier_verification(self):
        name = self.name_field_after_reviews([("verified", "2025-01-15"), ("rejected", "2025-02-01")])
        self.assertEqual((name["available"], name["reason"]), (False, EVIDENCE_REJECTED))

    def test_the_latest_date_decides_whatever_order_reviews_were_added_in(self):
        name = self.name_field_after_reviews([("verified", "2025-02-01"), ("inconclusive", "2025-01-15")])
        self.assertEqual(name["value"], "Fictional Reviewed Name")
        self.assertEqual(name["evidence"][0]["current_review"]["date_checked"], "2025-02-01")

    def test_reviews_on_the_same_date_are_decided_by_the_one_added_last(self):
        name = self.name_field_after_reviews([("inconclusive", "2025-01-15"), ("verified", "2025-01-15")])
        self.assertTrue(name["available"])


class ConflictingEvidenceTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.version_v = self.catalogue.version("Fictional version V")
        self.version_w = self.catalogue.version("Fictional version W")
        self.platform_p = self.catalogue.platform("Fictional platform P")
        self.weapon_id = self.catalogue.weapon(
            appearance=self.catalogue.evidence(version="all", platform="all"),
            base_weapon=self.catalogue.evidence(version="all", platform="all"),
        )
        self.catalogue.weapon_name(
            self.weapon_id, "Fictional Name A", evidence=self.catalogue.evidence(version="all", platform="all")
        )
        self.catalogue.weapon_name(
            self.weapon_id, "Fictional Name B", evidence=self.catalogue.evidence(version=self.version_v, platform="all")
        )

    def weapon_name_for(self, **parameters):
        return self.get_weapon(self.weapon_id, **parameters)["name"]

    def test_conflicting_names_are_unavailable_and_both_sources_are_listed(self):
        self.load()

        name = self.weapon_name_for(version_id=self.version_v, platform_id=self.platform_p)

        self.assertFalse(name["available"])
        self.assertIsNone(name["value"])
        self.assertEqual(name["reason"], CONFLICTING_EVIDENCE)
        self.assertEqual(len(name["evidence"]), 2)

    def test_the_disputed_broader_claim_is_not_used_for_other_versions(self):
        self.load()

        name = self.weapon_name_for(version_id=self.version_w, platform_id=self.platform_p)
        self.assertEqual(name["reason"], BROADER_CLAIM_DISPUTED)

    def test_without_a_requested_version_the_values_vary(self):
        self.load()

        self.assertEqual(self.weapon_name_for()["reason"], VALUES_VARY)

    def test_a_weapon_with_a_conflicting_name_is_still_listed_but_not_found_by_search(self):
        self.load()

        self.assertEqual(len(self.get("/catalogue/weapons")), 1)
        self.assertEqual(self.get("/catalogue/weapons", search="Fictional Name"), [])

    def test_rejecting_one_claim_resolves_the_conflict(self):
        claim_b_evidence = self.catalogue.sections["weapon_names"][1]["evidence_id"]
        self.catalogue.review(claim_b_evidence, "rejected", "2025-02-01")
        self.load()

        name = self.weapon_name_for(version_id=self.version_v, platform_id=self.platform_p)
        self.assertEqual(name["value"], "Fictional Name A")


class ScopeFilteringTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.version_v = self.catalogue.version("Fictional version V")
        self.version_w = self.catalogue.version("Fictional version W")
        self.platform_p = self.catalogue.platform("Fictional platform P")
        self.platform_q = self.catalogue.platform("Fictional platform Q")

    def add_weapon_with_scope(self, version, platform):
        evidence = self.catalogue.evidence(version=version, platform=platform)
        base_weapon_evidence = self.catalogue.evidence(version="all", platform="all")
        return self.catalogue.weapon(appearance=evidence, base_weapon=base_weapon_evidence)

    def listed_ids(self, **parameters):
        return [weapon["id"] for weapon in self.get("/catalogue/weapons", **parameters)]

    def test_weapons_are_filtered_by_version_and_platform_scope(self):
        all_scope = self.add_weapon_with_scope("all", "all")
        unknown_scope = self.add_weapon_with_scope("unknown", "unknown")
        version_v_only = self.add_weapon_with_scope(self.version_v, "all")
        platform_q_only = self.add_weapon_with_scope("all", self.platform_q)
        self.load()

        cases = [
            ({}, [all_scope, unknown_scope, version_v_only, platform_q_only]),
            ({"version_id": self.version_v}, [all_scope, version_v_only, platform_q_only]),
            ({"version_id": self.version_w}, [all_scope, platform_q_only]),
            ({"platform_id": self.platform_p}, [all_scope, version_v_only]),
            ({"version_id": self.version_w, "platform_id": self.platform_q}, [all_scope, platform_q_only]),
        ]
        for parameters, expected_ids in cases:
            with self.subTest(parameters=parameters):
                self.assertEqual(self.listed_ids(**parameters), expected_ids)

    def test_a_name_verified_for_another_version_is_unavailable(self):
        weapon_id = self.add_weapon_with_scope("all", "all")
        self.catalogue.weapon_name(weapon_id, "Fictional V Name", evidence=self.catalogue.evidence(version=self.version_v))
        self.load()

        name = self.get_weapon(weapon_id, version_id=self.version_w)["name"]
        self.assertEqual(name["reason"], NO_EVIDENCE_FOR_REQUEST)

    def test_evidence_sources_show_their_scope(self):
        weapon_id = self.add_weapon_with_scope(self.version_v, self.platform_p)
        self.load()

        [source] = self.get_weapon(weapon_id)["appearance_evidence"]
        self.assertEqual(source["version_scope"], "specific")
        self.assertEqual(source["game_version"], "Fictional version V")
        self.assertEqual(source["platform"], "Fictional platform P")


class SearchAndCategoryFilterTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.pistol = self.catalogue.weapon()
        self.catalogue.weapon_name(self.pistol, "Fictional Test Pistol")
        self.rifle = self.catalogue.weapon()
        self.catalogue.weapon_name(self.rifle, "Fictional Test Rifle")
        self.unverified = self.catalogue.weapon()
        self.catalogue.weapon_name(self.unverified, "Fictional Unverified Pistol", evidence=self.catalogue.evidence(review=None))
        self.category = self.catalogue.category("Fictional Category")
        self.catalogue.weapon_category(self.pistol, self.category)
        self.catalogue.weapon_category(self.rifle, self.category, evidence=self.catalogue.evidence(review="inconclusive"))
        self.load()

    def listed_ids(self, **parameters):
        return [weapon["id"] for weapon in self.get("/catalogue/weapons", **parameters)]

    def test_search_matches_part_of_a_verified_name_ignoring_case(self):
        self.assertEqual(self.listed_ids(search="pISTol"), [self.pistol])
        self.assertEqual(self.listed_ids(search="fictional test"), [self.pistol, self.rifle])
        self.assertEqual(self.listed_ids(search="Fictional Unverified"), [])

    def test_category_filter_uses_only_verified_category_membership(self):
        self.assertEqual(self.listed_ids(category_id=self.category), [self.pistol])

    def test_search_and_category_filter_combine(self):
        self.assertEqual(self.listed_ids(search="Rifle", category_id=self.category), [])


class CategoryAndRatingTests(CatalogueApiTestCase):
    def test_a_category_with_an_unverified_label_is_not_shown(self):
        weapon_id = self.catalogue.weapon()
        category_id = self.catalogue.category("Fictional Unreviewed Label", evidence=self.catalogue.evidence(review=None))
        self.catalogue.weapon_category(weapon_id, category_id)
        self.load()

        category = self.get_weapon(weapon_id)["category"]
        self.assertFalse(category["available"])
        self.assertEqual(category["reason"], CATEGORY_NAME_NOT_VERIFIED)

    def test_ratings_are_displayed_exactly_and_scales_are_labelled(self):
        weapon_id = self.catalogue.weapon()
        verified_scale = self.catalogue.scale("Fictional verified scale")
        unverified_scale = self.catalogue.scale("Fictional unverified scale", evidence=self.catalogue.evidence(review=None))
        on_verified_scale = self.catalogue.stat("Fictional Stat 1")
        on_unverified_scale = self.catalogue.stat("Fictional Stat 2")
        shown_as_bar = self.catalogue.stat("Fictional Stat 3")
        shown_as_unavailable = self.catalogue.stat("Fictional Stat 4")
        self.catalogue.rating(weapon_id, on_verified_scale, presentation="value", display_value="12.50", numeric_value="12.50", scale_id=verified_scale)
        self.catalogue.rating(weapon_id, on_unverified_scale, presentation="value", display_value="7", numeric_value="7", scale_id=unverified_scale)
        self.catalogue.rating(weapon_id, shown_as_bar, presentation="bar")
        self.catalogue.rating(weapon_id, shown_as_unavailable, presentation="unavailable")
        self.load()

        ratings = {rating["stat_name"]: rating["value"] for rating in self.get_weapon(weapon_id)["base_ratings"]}

        self.assertEqual(ratings["Fictional Stat 1"]["display_text"], "12.50")
        self.assertTrue(ratings["Fictional Stat 1"]["scale_verified"])
        self.assertEqual(ratings["Fictional Stat 1"]["scale_description"], "Fictional verified scale")
        self.assertEqual(ratings["Fictional Stat 2"]["numeric_value"], "7")
        self.assertFalse(ratings["Fictional Stat 2"]["scale_verified"])
        self.assertIsNone(ratings["Fictional Stat 2"]["scale_description"])
        self.assertEqual(ratings["Fictional Stat 3"]["display_text"], "Shown as a bar in game; no number displayed")
        self.assertIsNone(ratings["Fictional Stat 3"]["numeric_value"])
        self.assertEqual(ratings["Fictional Stat 4"]["display_text"], "Shown as unavailable in game")

    def test_stats_with_unverified_labels_are_left_out(self):
        weapon_id = self.catalogue.weapon()
        self.catalogue.stat("Fictional Verified Stat")
        self.catalogue.stat("Fictional Unverified Stat", evidence=self.catalogue.evidence(review="inconclusive"))
        self.load()

        stat_names = [rating["stat_name"] for rating in self.get_weapon(weapon_id)["base_ratings"]]
        self.assertEqual(stat_names, ["Fictional Verified Stat"])

    def test_an_agreed_rating_is_shown_when_sources_record_different_scales(self):
        weapon_id = self.catalogue.weapon()
        stat_id = self.catalogue.stat("Fictional Stat")
        first_scale = self.catalogue.scale("Fictional first scale")
        second_scale = self.catalogue.scale("Fictional second scale")
        for scale_id in [first_scale, second_scale]:
            self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="5", numeric_value="5", scale_id=scale_id)
        self.load()

        [rating] = self.get_weapon(weapon_id)["base_ratings"]

        self.assertTrue(rating["available"])
        self.assertEqual(rating["value"]["display_text"], "5")
        self.assertEqual(len(rating["evidence"]), 2)
        # No scale is chosen between the sources, so the number cannot be compared.
        self.assertFalse(rating["value"]["numbers_and_scales_agree"])
        self.assertIsNone(rating["value"]["numeric_value"])
        self.assertIsNone(rating["value"]["scale_id"])
        self.assertFalse(rating["value"]["scale_verified"])

    def test_an_agreed_rating_is_shown_when_one_source_records_no_scale(self):
        weapon_id = self.catalogue.weapon()
        stat_id = self.catalogue.stat("Fictional Stat")
        scale_id = self.catalogue.scale("Fictional scale")
        self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="5", numeric_value="5", scale_id=scale_id)
        self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="5", numeric_value="5")
        self.load()

        [rating] = self.get_weapon(weapon_id)["base_ratings"]

        self.assertTrue(rating["available"])
        self.assertEqual(rating["value"]["display_text"], "5")
        self.assertFalse(rating["value"]["numbers_and_scales_agree"])
        self.assertIsNone(rating["value"]["scale_id"])

    def test_sources_recording_the_same_scale_keep_their_number_and_scale(self):
        weapon_id = self.catalogue.weapon()
        stat_id = self.catalogue.stat("Fictional Stat")
        scale_id = self.catalogue.scale("Fictional scale")
        for _ in range(2):
            self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="5", numeric_value="5", scale_id=scale_id)
        self.load()

        [rating] = self.get_weapon(weapon_id)["base_ratings"]

        self.assertTrue(rating["value"]["numbers_and_scales_agree"])
        self.assertEqual(rating["value"]["numeric_value"], "5")
        self.assertEqual(rating["value"]["scale_id"], scale_id)
        self.assertTrue(rating["value"]["scale_verified"])

    def test_ratings_with_different_displayed_text_still_vary(self):
        weapon_id = self.catalogue.weapon()
        stat_id = self.catalogue.stat("Fictional Stat")
        self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="5", numeric_value="5")
        self.catalogue.rating(weapon_id, stat_id, presentation="value", display_value="6", numeric_value="6")
        self.load()

        [rating] = self.get_weapon(weapon_id)["base_ratings"]
        self.assertFalse(rating["available"])
        self.assertEqual(rating["reason"], VALUES_VARY)


class ImageEligibilityTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.version_v = self.catalogue.version("Fictional version V")
        self.version_w = self.catalogue.version("Fictional version W")
        self.weapon_id = self.catalogue.weapon(
            appearance=self.catalogue.evidence(version="all", platform="all"),
            base_weapon=self.catalogue.evidence(version="all", platform="all"),
        )

    def main_image(self, **parameters):
        return self.get_weapon(self.weapon_id, **parameters)["main_image"]

    def test_an_image_with_verified_permission_and_content_is_displayed(self):
        self.catalogue.image(self.weapon_id)
        self.load()

        main_image = self.main_image()
        self.assertTrue(main_image["available"])
        self.assertEqual(main_image["value"]["asset_ref"], "images/fictional-test-image.png")
        self.assertEqual(main_image["value"]["permission_evidence"]["current_review"]["review_status"], "verified")

    def test_images_that_are_not_cleared_for_display_are_withheld(self):
        cases = {
            "permission not allowed": {"usage_permission": "not_allowed"},
            "permission unknown": {"usage_permission": "unknown"},
            "permission evidence unreviewed": {"permission_evidence": self.catalogue.evidence(review=None)},
            "permission evidence rejected": {"permission_evidence": self.catalogue.evidence(review="rejected")},
            "image content inconclusive": {"image_evidence": self.catalogue.evidence(review="inconclusive")},
        }
        weapon_ids = []
        for image_details in cases.values():
            weapon_id = self.catalogue.weapon()
            self.catalogue.image(weapon_id, **image_details)
            weapon_ids.append(weapon_id)
        self.load()

        for description, weapon_id in zip(cases, weapon_ids):
            with self.subTest(case=description):
                weapon = self.get_weapon(weapon_id)
                self.assertEqual(weapon["main_image"], {"available": False, "value": None, "reason": "Image not cleared for display"})
                self.assertEqual(weapon["images"], [])

    def test_image_content_evidence_is_filtered_by_version_but_permission_is_not(self):
        self.catalogue.image(
            self.weapon_id,
            image_evidence=self.catalogue.evidence(version=self.version_v),
            permission_evidence=self.catalogue.evidence(version=self.version_w),
        )
        self.load()

        self.assertTrue(self.main_image(version_id=self.version_v)["available"])
        self.assertFalse(self.main_image(version_id=self.version_w)["available"])

    def test_another_image_is_never_substituted_for_a_withheld_main_image(self):
        self.catalogue.image(self.weapon_id, is_main=True, usage_permission="unknown")
        displayable_image = self.catalogue.image(self.weapon_id, is_main=False)
        self.load()

        weapon = self.get_weapon(self.weapon_id)
        self.assertFalse(weapon["main_image"]["available"])
        self.assertEqual([image["id"] for image in weapon["images"]], [displayable_image])

    def test_attribution_is_returned_with_its_verification(self):
        self.catalogue.image(self.weapon_id)
        image_record = self.catalogue.sections["weapon_images"][0]
        image_record["attribution"] = "Fictional photographer"
        image_record["attribution_evidence_id"] = self.catalogue.evidence(review=None)
        self.load()

        image = self.main_image()["value"]
        self.assertEqual(image["attribution"], "Fictional photographer")
        self.assertFalse(image["attribution_verified"])


class AttachmentEligibilityTests(CatalogueApiTestCase):
    def setUp(self):
        super().setUp()
        self.weapon_id = self.catalogue.weapon()

    def add_single_attachment(self, name, findings=(), name_evidence=None):
        """Add an attachment in its own set, with (finding, review status) compatibility claims."""
        attachment_id = self.catalogue.attachment(name, evidence=name_evidence)
        set_id = self.catalogue.attachment_set(self.weapon_id, [attachment_id])
        for finding, review in findings:
            self.catalogue.compatibility(set_id, finding, evidence=self.catalogue.evidence(review=review, version="all", platform="all"))
        return attachment_id

    def attachment_options(self):
        options = {}
        for option in self.get_weapon(self.weapon_id)["attachments"]:
            options[option["name"]] = option
        return options

    def test_compatibility_statuses_and_selectability(self):
        self.add_single_attachment("Fictional Confirmed", [("compatible", "verified")])
        self.add_single_attachment("Fictional Unreviewed", [("compatible", None)])
        self.add_single_attachment("Fictional Inconclusive", [("compatible", "inconclusive")])
        self.add_single_attachment("Fictional No Record")
        self.add_single_attachment("Fictional Undetermined", [("undetermined", "verified")])
        self.add_single_attachment("Fictional Incompatible", [("incompatible", "verified")])
        self.add_single_attachment("Fictional Conflicting", [("compatible", "verified"), ("incompatible", "verified")])
        self.add_single_attachment("Fictional Rejected", [("compatible", "rejected")])
        self.load()

        expected = {
            "Fictional Confirmed": ("confirmed", True),
            "Fictional Unreviewed": ("unverified", False),
            "Fictional Inconclusive": ("unverified", False),
            "Fictional No Record": ("unknown", False),
            "Fictional Undetermined": ("unknown", False),
            "Fictional Incompatible": ("incompatible", False),
            "Fictional Conflicting": ("conflicting_evidence", False),
            "Fictional Rejected": ("unknown", False),
        }
        options = self.attachment_options()
        self.assertEqual(sorted(options), sorted(expected))
        for name, (compatibility, selectable) in expected.items():
            with self.subTest(attachment=name):
                self.assertEqual(options[name]["compatibility"], compatibility)
                self.assertEqual(options[name]["selectable"], selectable)

        # No version or platform was requested, so the design's reason is "Values vary or conflict".
        self.assertEqual(options["Fictional Conflicting"]["reason"], VALUES_VARY)
        self.assertEqual(len(options["Fictional Conflicting"]["compatibility_evidence"]), 2)

    def test_attachments_with_unverified_names_are_left_out(self):
        self.add_single_attachment(
            "Fictional Unnamed", [("compatible", "verified")], name_evidence=self.catalogue.evidence(review=None)
        )
        self.load()

        self.assertEqual(self.attachment_options(), {})

    def test_only_single_attachment_sets_are_listed_and_in_alphabetical_order(self):
        self.add_single_attachment("Fictional B Attachment", [("compatible", "verified")])
        first = self.add_single_attachment("fictional a attachment", [("compatible", "verified")])
        combination_only = self.catalogue.attachment("Fictional Combination Only")
        combination_set = self.catalogue.attachment_set(self.weapon_id, [first, combination_only])
        self.catalogue.compatibility(combination_set, "compatible")
        self.load()

        names = [option["name"] for option in self.get_weapon(self.weapon_id)["attachments"]]
        self.assertEqual(names, ["fictional a attachment", "Fictional B Attachment"])


if __name__ == "__main__":
    unittest.main()
