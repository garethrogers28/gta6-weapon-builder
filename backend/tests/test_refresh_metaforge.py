"""MetaForge refresh tests. Every HTTP response is mocked and every database is temporary."""

import asyncio
import contextlib
import io
import json
import os
import socket
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from app.api.catalogue import catalogue_and_metadata, get_database_path, get_modification_metadata
from app.db.connection import open_connection
from app.db.initialise import initialise_database
from app.db.load_catalogue import add_catalogue_records
from app.main import app, lifespan
from app.metaforge import ID_TABLES, SOURCE_URL, import_snapshot
from app.refresh_metaforge import (
    LOCK_FILE_NAME, REPORT_FILE_NAME, STATE_FILE_NAME, USER_AGENT, main, refresh_snapshot, run_automatic_refresh,
    start_automatic_refresh,
)
from app.refresh_metaforge import replace_snapshot as real_replace_snapshot
from app.schemas.catalogue_file import CatalogueFile, Evidence, EvidenceReview, GameVersion
from app.services.evidence import find_current_review_status
from test_metaforge import fictional_modification, fictional_weapon

NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


class FakeResponse:
    def __init__(self, body: bytes, url: str = SOURCE_URL):
        self.stream = io.BytesIO(body)
        self.url = url

    def read(self, size=-1):
        return self.stream.read(size)

    def geturl(self):
        return self.url

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        return False


def http_error(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError(SOURCE_URL, code, "Fictional error", headers, None)


class RefreshMetaForgeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.snapshot = self.folder / "metaforge-gta6.json"
        self.database = self.folder / "catalogue.db"
        self.state_path = self.folder / STATE_FILE_NAME
        self.weapon = fictional_weapon()
        self.second = fictional_weapon("fictional-second")
        self.modification = fictional_modification(self.weapon)
        self.snapshot.write_bytes(self.snapshot_bytes([self.weapon, self.second], [self.modification]))
        initialise_database(self.database)
        import_snapshot(self.snapshot, self.database)

    def snapshot_bytes(self, weapons, modifications=()):
        return json.dumps({"weapons": weapons, "weapon-modifications": list(modifications)}).encode("utf-8")

    def write_state(self, **times):
        self.state_path.write_text(json.dumps({key: value.isoformat() for key, value in times.items()}),
                                   encoding="utf-8")

    def read_state(self):
        return json.loads(self.state_path.read_text(encoding="utf-8"))

    def row_counts(self):
        with contextlib.closing(open_connection(self.database)) as connection:
            return {table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                    for table in ID_TABLES + ["evidence_reviews"]}

    def refresh(self, response, now=NOW, **options):
        """Run one refresh where urlopen returns or raises response. Returns the result and the mock."""
        with patch("app.refresh_metaforge.urlopen") as urlopen:
            if isinstance(response, BaseException):
                urlopen.side_effect = response
            else:
                urlopen.return_value = FakeResponse(response)
            result = refresh_snapshot(database_path=self.database, snapshot_path=self.snapshot, now=now, **options)
        return result, urlopen

    def updated_snapshot(self):
        """The active snapshot plus a new modification and a weapon rating that was unavailable before."""
        weapon = {**self.weapon, "stats": {**self.weapon["stats"], "fire_rate": 5}}
        return self.snapshot_bytes([weapon, self.second], [
            self.modification, fictional_modification(self.weapon, "fictional-sight", subcategory="Sight"),
        ])

    def assert_nothing_changed(self, snapshot_before, counts_before):
        self.assertEqual(self.snapshot.read_bytes(), snapshot_before)
        self.assertEqual(self.row_counts(), counts_before)

    def test_check_is_due_only_after_24_hours(self):
        cases = {
            "younger than 24 hours": (NOW - timedelta(hours=23, minutes=59), False),
            "exactly 24 hours old": (NOW - timedelta(hours=24), True),
            "expired": (NOW - timedelta(days=3), True),
        }
        for name, (last_check, requested) in cases.items():
            with self.subTest(name):
                self.write_state(last_successful_check=last_check)
                result, urlopen = self.refresh(self.snapshot.read_bytes())
                self.assertEqual(urlopen.called, requested)
                self.assertTrue(result.succeeded)
                if not requested:
                    self.assertIn("Skipped", result.outcome)
                    self.assertEqual(result.next_automatic_check, last_check + timedelta(hours=24))
                    self.assertEqual(self.read_state()["last_successful_check"], last_check.isoformat())

    def test_missing_or_unreadable_state_performs_initial_check(self):
        for contents in (None, "not json"):
            with self.subTest(contents=contents):
                self.state_path.unlink(missing_ok=True)
                if contents is not None:
                    self.state_path.write_text(contents, encoding="utf-8")
                    with self.assertLogs("app.refresh_metaforge", level="WARNING"):
                        result, urlopen = self.refresh(self.snapshot.read_bytes())
                else:
                    result, urlopen = self.refresh(self.snapshot.read_bytes())
                urlopen.assert_called_once()
                self.assertEqual(self.read_state()["last_successful_check"], NOW.isoformat())

    def test_request_identifies_the_project_and_verifies_https(self):
        with patch.dict(os.environ, {"METAFORGE_API_KEY": ""}):
            _, urlopen = self.refresh(self.snapshot.read_bytes())
        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, SOURCE_URL)
        self.assertEqual(request.get_header("User-agent"), USER_AGENT)
        self.assertIsNone(request.get_header("X-api-key"))
        self.assertGreater(urlopen.call_args.kwargs["timeout"], 0)
        self.assertTrue(urlopen.call_args.kwargs["context"].check_hostname)

    def test_forced_refresh_ignores_the_interval(self):
        self.write_state(last_successful_check=NOW - timedelta(minutes=5))
        result, urlopen = self.refresh(self.snapshot.read_bytes(), force=True)
        urlopen.assert_called_once()
        self.assertEqual(self.read_state()["last_successful_check"], NOW.isoformat())

    def test_unchanged_response_records_the_check_without_database_writes(self):
        database_before = self.database.read_bytes()
        snapshot_before = self.snapshot.read_bytes()
        result, _ = self.refresh(snapshot_before)
        self.assertIn("unchanged", result.outcome)
        self.assertFalse(result.content_changed)
        self.assertFalse(result.catalogue_updated)
        self.assertEqual(self.database.read_bytes(), database_before)
        self.assertEqual(self.snapshot.read_bytes(), snapshot_before)
        self.assertEqual(self.read_state()["last_successful_check"], NOW.isoformat())

    def test_successful_refresh_imports_new_claims_and_replaces_the_snapshot(self):
        previous = self.snapshot.read_bytes()
        counts = self.row_counts()
        download = self.updated_snapshot()
        result, _ = self.refresh(download)

        self.assertTrue(result.succeeded, result.outcome)
        self.assertTrue(result.catalogue_updated)
        self.assertTrue(result.snapshot_replaced)
        self.assertEqual(self.snapshot.read_bytes(), download)
        self.assertEqual(self.folder.joinpath("metaforge-gta6.previous.json").read_bytes(), previous)
        self.assertGreater(self.row_counts()["attachments"], counts["attachments"])
        self.assertGreater(self.row_counts()["base_ratings"], counts["base_ratings"])
        self.assertEqual(result.changes.new, ["weapon-modifications/fictional-sight"])
        self.assertEqual(result.changes.changed, {"weapons/fictional-gadget": ["stats"]})
        self.assertIn("weapons/fictional-gadget: stats.fire_rate", result.changes.newly_supplied)
        self.assertEqual(self.read_state()["last_successful_check"], NOW.isoformat())
        report = self.folder.joinpath(REPORT_FILE_NAME).read_text(encoding="utf-8")
        self.assertIn("Catalogue updated: yes", report)
        self.assertIn("Last successful check: 2026-01-10 12:00:00 UTC", report)
        # Imported claims stay community evidence; nothing is reviewed automatically.
        with contextlib.closing(open_connection(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM evidence_reviews").fetchone()[0], 0)

        result, _ = self.refresh(download, force=True)
        self.assertIn("unchanged", result.outcome)

    def test_category_and_note_changes_are_reported_and_applied_without_database_writes(self):
        database_before = self.database.read_bytes()
        changed = {**self.modification, "subcategory": "Sight", "weapon_prices": [
            {**self.modification["weapon_prices"][0], "effect": "+2 Fiction"},
        ]}
        result, _ = self.refresh(self.snapshot_bytes([self.weapon, self.second], [changed]))
        self.assertTrue(result.snapshot_replaced, result.outcome)
        self.assertEqual(result.changes.category_changes,
                         ["weapon-modifications/fictional-part: 'Grip' -> 'Sight'"])
        [note_change] = result.changes.note_changes
        self.assertIn("'+1 Fiction' to '+2 Fiction'", note_change)
        self.assertEqual(self.database.read_bytes(), database_before)

    def test_changed_or_missing_stored_claims_are_held_for_review(self):
        cases = {
            "changed claim": [{**self.weapon, "stats": {**self.weapon["stats"], "damage": 9}}, self.second],
            "missing record": [self.weapon],
            "rejected record": [self.weapon, self.second, {"slug": "fictional-incomplete"}],
        }
        snapshot_before = self.snapshot.read_bytes()
        counts = self.row_counts()
        for name, weapons in cases.items():
            with self.subTest(name):
                download = self.snapshot_bytes(weapons, [self.modification])
                result, _ = self.refresh(download, force=True)
                self.assertTrue(result.review)
                self.assertIn("Held for manual review", result.outcome)
                self.assert_nothing_changed(snapshot_before, counts)
                self.assertEqual(self.folder.joinpath("metaforge-gta6.pending.json").read_bytes(), download)
                report = self.folder.joinpath(REPORT_FILE_NAME).read_text(encoding="utf-8")
                self.assertIn("Changes requiring manual review", report)
                # Recorded as a completed check, so every restart does not request MetaForge again.
                self.assertEqual(self.read_state()["last_successful_check"], NOW.isoformat())
        self.assertEqual(result.changes.new, ["weapons/fictional-incomplete"])

    def test_dry_run_reports_without_changing_anything(self):
        database_before = self.database.read_bytes()
        snapshot_before = self.snapshot.read_bytes()
        self.write_state(last_successful_check=NOW - timedelta(minutes=5))
        state_before = self.state_path.read_bytes()

        output = io.StringIO()
        with patch("app.refresh_metaforge.urlopen", return_value=FakeResponse(self.updated_snapshot())), \
                contextlib.redirect_stdout(output):
            exit_code = main(["--dry-run", "--database", str(self.database), "--snapshot", str(self.snapshot)])

        self.assertEqual(exit_code, 0)
        self.assertIn("Dry run: the refresh could be applied.", output.getvalue())
        self.assertIn("New records (1):", output.getvalue())
        self.assertIn("weapon-modifications/fictional-sight", output.getvalue())
        self.assertIn("Catalogue rows that would be added:", output.getvalue())
        self.assertEqual(self.database.read_bytes(), database_before)
        self.assertEqual(self.snapshot.read_bytes(), snapshot_before)
        self.assertEqual(self.state_path.read_bytes(), state_before)
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()),
                         ["catalogue.db", "metaforge-gta6.json", STATE_FILE_NAME])

    def test_download_failures_keep_existing_data_and_delay_automatic_retries(self):
        failures = {
            "timeout": socket.timeout("timed out"),
            "network": URLError("fictional network failure"),
            "HTTP 404": http_error(404),
            "HTTP 500": http_error(500),
            "malformed JSON": b"{not json",
            "unexpected structure": json.dumps({"data": []}).encode("utf-8"),
        }
        snapshot_before = self.snapshot.read_bytes()
        counts = self.row_counts()
        last_success = NOW - timedelta(days=2)
        for name, response in failures.items():
            with self.subTest(name):
                self.write_state(last_successful_check=last_success)
                result, urlopen = self.refresh(response)
                urlopen.assert_called_once()
                self.assertFalse(result.succeeded)
                self.assertIn("Failed", result.outcome)
                self.assert_nothing_changed(snapshot_before, counts)
                state = self.read_state()
                self.assertEqual(state["last_successful_check"], last_success.isoformat())
                self.assertEqual(state["last_failed_check"], NOW.isoformat())
                # Automatic checks wait 24 hours even after a failure; a forced refresh may try again.
                self.assertEqual(result.next_automatic_check, NOW + timedelta(hours=24))
                _, urlopen = self.refresh(response, now=NOW + timedelta(hours=23, minutes=59))
                urlopen.assert_not_called()
                _, urlopen = self.refresh(response, now=NOW + timedelta(minutes=30), force=True)
                urlopen.assert_called_once()
        self.assertEqual([path.name for path in self.folder.glob("metaforge-refresh-*")], [])

    def test_rate_limit_respects_retry_after_even_when_forced(self):
        result, _ = self.refresh(http_error(429, retry_after="120"))
        self.assertFalse(result.succeeded)
        self.assertIn("HTTP 429", result.outcome)
        self.assertEqual(self.read_state()["retry_not_before"], (NOW + timedelta(seconds=120)).isoformat())

        _, urlopen = self.refresh(self.snapshot.read_bytes(), now=NOW + timedelta(seconds=60), force=True)
        urlopen.assert_not_called()
        result, urlopen = self.refresh(self.snapshot.read_bytes(), now=NOW + timedelta(seconds=120), force=True)
        urlopen.assert_called_once()
        self.assertNotIn("retry_not_before", self.read_state())

    def test_refresh_already_running_is_not_duplicated(self):
        lock = self.folder / LOCK_FILE_NAME
        lock.touch()
        result, urlopen = self.refresh(self.snapshot.read_bytes(), force=True)
        urlopen.assert_not_called()
        self.assertIn("already running", result.outcome)
        self.assertTrue(lock.exists())

        # A lock left behind by a stopped process is removed after 15 minutes.
        old = lock.stat().st_mtime - 16 * 60
        os.utime(lock, (old, old))
        with self.assertLogs("app.refresh_metaforge", level="WARNING"):
            _, urlopen = self.refresh(self.snapshot.read_bytes(), force=True)
        urlopen.assert_called_once()
        self.assertFalse(lock.exists())

    def test_failed_catalogue_update_rolls_back_everything(self):
        snapshot_before = self.snapshot.read_bytes()
        counts = self.row_counts()
        with patch("app.db.load_catalogue.find_rule_violations", return_value=["Fictional rule failure"]):
            result, _ = self.refresh(self.updated_snapshot())
        self.assertFalse(result.succeeded)
        self.assertIn("Fictional rule failure", result.outcome)
        self.assert_nothing_changed(snapshot_before, counts)
        self.assertNotIn("last_successful_check", self.read_state())

        result, _ = self.refresh(self.updated_snapshot(), force=True)
        self.assertTrue(result.catalogue_updated, result.outcome)

    def test_requests_cannot_see_the_catalogue_while_the_snapshot_is_replaced(self):
        seen_during_replacement = []

        def replace_while_checking_readers(download_path, snapshot_path):
            # A request opening the catalogue now must not get in until the change is committed.
            try:
                with contextlib.closing(sqlite3.connect(self.database, timeout=0)) as reader:
                    reader.execute("SELECT count(*) FROM attachments").fetchone()
                seen_during_replacement.append("read allowed")
            except sqlite3.OperationalError as error:
                seen_during_replacement.append(str(error))
            real_replace_snapshot(download_path, snapshot_path)

        with patch("app.refresh_metaforge.replace_snapshot", side_effect=replace_while_checking_readers):
            result, _ = self.refresh(self.updated_snapshot())
        self.assertTrue(result.catalogue_updated, result.outcome)
        self.assertEqual(seen_during_replacement, ["database is locked"])

    def test_a_request_in_progress_holds_back_a_refresh(self):
        with patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": str(self.snapshot)}), \
                catalogue_and_metadata(self.database) as (_, metadata):
            self.assertEqual(metadata.notes, {("fictional-part", "fictional-gadget"): "+1 Fiction"})
            with contextlib.closing(sqlite3.connect(self.database, timeout=0)) as writer:
                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    writer.execute("BEGIN EXCLUSIVE")

    def test_failed_commit_restores_the_snapshot_and_rolls_back_new_claims(self):
        snapshot_before = self.snapshot.read_bytes()
        counts = self.row_counts()

        class FailingCommit(sqlite3.Connection):
            def commit(self):
                raise sqlite3.OperationalError("fictional disk failure")

        with patch("app.refresh_metaforge.open_connection",
                   side_effect=lambda path: sqlite3.connect(path, factory=FailingCommit)):
            result, _ = self.refresh(self.updated_snapshot())
        self.assertFalse(result.succeeded)
        self.assertIn("fictional disk failure", result.outcome)
        self.assertFalse(result.snapshot_replaced)
        self.assert_nothing_changed(snapshot_before, counts)
        self.assertNotIn("last_successful_check", self.read_state())

    def test_failed_snapshot_replacement_rolls_back_new_claims(self):
        snapshot_before = self.snapshot.read_bytes()
        counts = self.row_counts()
        real_os_replace = os.replace

        def fail_for_snapshot(source, target):
            if Path(target) == self.snapshot:
                raise PermissionError("fictional file in use")
            real_os_replace(source, target)

        with patch("app.refresh_metaforge.os.replace", side_effect=fail_for_snapshot):
            result, _ = self.refresh(self.updated_snapshot())
        self.assertFalse(result.succeeded)
        self.assertIn("fictional file in use", result.outcome)
        self.assert_nothing_changed(snapshot_before, counts)

        result, _ = self.refresh(self.updated_snapshot(), force=True)
        self.assertTrue(result.catalogue_updated and result.snapshot_replaced, result.outcome)

    def test_automatic_refresh_can_be_switched_off(self):
        with patch.dict(os.environ, {"METAFORGE_AUTO_REFRESH": "off"}), \
                patch("app.refresh_metaforge.urlopen") as urlopen, \
                self.assertLogs("uvicorn.error", level="INFO") as logs:
            self.assertIsNone(start_automatic_refresh(self.database, self.snapshot))
        urlopen.assert_not_called()
        self.assertIn("switched off", logs.output[0])
        self.assertFalse(self.state_path.exists())

    def test_existing_verified_evidence_is_preserved(self):
        with contextlib.closing(open_connection(self.database)) as connection:
            evidence_id = connection.execute("SELECT max(id) FROM evidence").fetchone()[0] + 1
            add_catalogue_records(connection, CatalogueFile(
                evidence=[Evidence(
                    id=evidence_id, source_name="Fictional capture", source_url="https://example.invalid/capture",
                    source_type="gameplay_capture", version_scope="all", platform_scope="all",
                )],
                evidence_reviews=[EvidenceReview(id=1, evidence_id=evidence_id, review_status="verified",
                                                 date_checked="2026-01-05")],
                game_versions=[GameVersion(id=1, label="Fictional version", evidence_id=evidence_id)],
            ))
        result, _ = self.refresh(self.updated_snapshot())
        self.assertTrue(result.catalogue_updated, result.outcome)
        with contextlib.closing(open_connection(self.database)) as connection:
            self.assertEqual(find_current_review_status(connection, evidence_id), "verified")
            self.assertEqual(connection.execute("SELECT count(*) FROM evidence_reviews").fetchone()[0], 1)

    def test_replaced_snapshot_is_read_again_without_restarting(self):
        with patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": str(self.snapshot)}):
            self.assertEqual(get_modification_metadata().notes, {("fictional-part", "fictional-gadget"): "+1 Fiction"})
            changed = {**self.modification, "weapon_prices": [
                {**self.modification["weapon_prices"][0], "effect": "+2 Fiction"},
            ]}
            result, _ = self.refresh(self.snapshot_bytes([self.weapon, self.second], [changed]))
            self.assertTrue(result.snapshot_replaced, result.outcome)
            self.assertEqual(get_modification_metadata().notes, {("fictional-part", "fictional-gadget"): "+2 Fiction"})

    def test_automatic_refresh_logs_instead_of_raising(self):
        with patch("app.refresh_metaforge.refresh_snapshot", side_effect=RuntimeError("fictional bug")), \
                self.assertLogs("uvicorn.error", level="ERROR") as logs:
            run_automatic_refresh(self.database, self.snapshot)
        self.assertIn("existing data is still in use", logs.output[0])

        with patch("app.refresh_metaforge.urlopen", side_effect=http_error(500)), \
                self.assertLogs("uvicorn.error", level="WARNING") as logs:
            run_automatic_refresh(self.database, self.snapshot)
        self.assertIn("HTTP 500", logs.output[0])

    def test_server_start_uses_the_api_database_and_does_not_wait_for_the_refresh(self):
        async def start_and_stop():
            async with lifespan(app):
                pass

        with patch("app.main.start_automatic_refresh") as start, patch.dict(
            app.dependency_overrides, {get_database_path: lambda: self.database},
        ), patch.dict(os.environ, {"METAFORGE_SNAPSHOT_PATH": str(self.snapshot)}):
            asyncio.run(start_and_stop())
        start.assert_called_once_with(self.database, self.snapshot)


if __name__ == "__main__":
    unittest.main()
