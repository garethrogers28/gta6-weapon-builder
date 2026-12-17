"""Exercise the production application with temporary storage and no network."""

import asyncio
import contextlib
import io
import json
import os
import socket
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.db.initialise import DatabaseInitialisationError
from app.main import create_app
from app.refresh_metaforge import REPORT_FILE_NAME, STATE_FILE_NAME, main, run_automatic_refresh
from test_catalogue_api import send_request
from test_metaforge import fictional_modification, fictional_weapon
from test_refresh_metaforge import FakeResponse


class ProductionTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.database = root / "volume" / "catalogue.db"
        self.snapshot = root / "volume" / "provider-cache" / "metaforge-gta6.json"
        self.enterContext(patch.dict(os.environ, {
            "CATALOGUE_DATABASE_PATH": str(self.database),
            "METAFORGE_SNAPSHOT_PATH": str(self.snapshot),
        }))
        self.frontend = root / "frontend-dist"
        (self.frontend / "assets").mkdir(parents=True)
        (self.frontend / "images").mkdir()
        (self.frontend / "index.html").write_text("<html>Fictional page</html>", encoding="utf-8")
        (self.frontend / "assets" / "test.css").write_text("body {}", encoding="utf-8")
        (self.frontend / "images" / "test.svg").write_text("<svg/>", encoding="utf-8")
        weapon = fictional_weapon()
        self.download = json.dumps({
            "weapons": [weapon], "weapon-modifications": [fictional_modification(weapon)],
        }).encode("utf-8")

    def start(self):
        application = create_app(self.frontend)

        async def start_and_stop():
            async with application.router.lifespan_context(application):
                pass

        # Run the same refresh work synchronously so assertions cannot race the thread.
        with patch("app.main.start_automatic_refresh", side_effect=run_automatic_refresh):
            asyncio.run(start_and_stop())
        return application

    def test_empty_volume_is_populated_and_restart_preserves_data(self):
        with patch("app.refresh_metaforge.urlopen", return_value=FakeResponse(self.download)) as request:
            application = self.start()
        request.assert_called_once()
        self.assertEqual(self.snapshot.read_bytes(), self.download)
        state = self.snapshot.with_name(STATE_FILE_NAME)
        report = self.snapshot.with_name(REPORT_FILE_NAME)
        before = {path: path.read_bytes() for path in (self.database, self.snapshot, state, report)}
        status, weapons, _ = send_request("/catalogue/weapons", application=application)
        self.assertEqual(status, 200)
        self.assertEqual(len(weapons), 1)
        status, detail, _ = send_request(f"/catalogue/weapons/{weapons[0]['id']}", application=application)
        self.assertEqual(status, 200)
        self.assertEqual(detail["name"]["verification"], "community")
        self.assertEqual(detail["attachments"][0]["provider_note"]["text"], "+1 Fiction")

        with patch("app.refresh_metaforge.urlopen") as request:
            restarted = self.start()
        request.assert_not_called()
        self.assertEqual({path: path.read_bytes() for path in before}, before)
        self.assertEqual(send_request("/catalogue/weapons", application=restarted)[1], weapons)

    def test_provider_outage_leaves_a_usable_empty_catalogue_and_manual_refresh_can_recover(self):
        with patch("app.refresh_metaforge.urlopen", side_effect=socket.timeout("connection timed out")), \
                self.assertLogs("uvicorn.error", level="WARNING") as logs:
            application = self.start()
        self.assertTrue(any("timed out" in message for message in logs.output))
        self.assertFalse(self.snapshot.exists())
        self.assertEqual(send_request("/health", application=application)[:2], (200, {"status": "ok"}))
        self.assertEqual(send_request("/catalogue/weapons", application=application)[:2], (200, []))

        with patch("app.refresh_metaforge.urlopen", return_value=FakeResponse(self.download)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--force"]), 0)
        self.assertEqual(self.snapshot.read_bytes(), self.download)
        self.assertEqual(len(send_request("/catalogue/weapons", application=application)[1]), 1)

    def test_invalid_existing_database_is_left_untouched(self):
        self.database.parent.mkdir()
        original = b"not a database"
        self.database.write_bytes(original)
        with patch("app.refresh_metaforge.urlopen") as request, self.assertRaises(DatabaseInitialisationError):
            self.start()
        request.assert_not_called()
        self.assertEqual(self.database.read_bytes(), original)

    def test_production_frontend_does_not_shadow_api_routes(self):
        application = create_app(self.frontend)
        for path, content_type in (("/", "text/html"), ("/assets/test.css", "text/css"),
                                   ("/images/test.svg", "image/svg+xml")):
            with self.subTest(path=path):
                status, _, headers = send_request(path, application=application)
                self.assertEqual(status, 200)
                self.assertTrue(headers["content-type"].startswith(content_type))

        for path, method, status_code in (("/catalogue/unknown", "GET", 404),
                                          ("/builds/evaluate", "GET", 405),
                                          ("/builds/evaluate", "POST", 422)):
            with self.subTest(path=path, method=method):
                status, _, headers = send_request(path, application=application, method=method)
                self.assertEqual(status, status_code)
                self.assertEqual(headers["content-type"], "application/json")
