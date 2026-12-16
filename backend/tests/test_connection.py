"""Tests for open_connection() in app/db/connection.py.

Each test uses its own temporary folder, so backend/catalogue.db is never
touched.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.db import connection as connection_module
from app.db.connection import DEFAULT_DATABASE_PATH, open_connection


class OpenConnectionTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)

        # An empty file is a valid, empty SQLite database.
        self.database_path = self.directory / "test.db"
        self.database_path.touch()

    def test_default_database_is_catalogue_db_in_the_backend_directory(self):
        backend_directory = Path(__file__).resolve().parents[1]

        self.assertEqual(DEFAULT_DATABASE_PATH, backend_directory / "catalogue.db")

    def test_connection_has_foreign_key_enforcement_enabled(self):
        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)

        setting = connection.execute("PRAGMA foreign_keys").fetchone()[0]

        self.assertEqual(setting, 1)

    def test_connection_rejects_a_row_referring_to_a_missing_row(self):
        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)
        connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
        connection.execute("CREATE TABLE child (parent_id INTEGER REFERENCES parent (id))")

        with self.assertRaisesRegex(sqlite3.IntegrityError, "FOREIGN KEY"):
            connection.execute("INSERT INTO child (parent_id) VALUES (999)")

    def test_path_can_be_given_as_text(self):
        connection = open_connection(str(self.database_path))
        connection.close()

    def test_missing_file_is_refused_and_not_created(self):
        missing_path = self.directory / "missing.db"

        with self.assertRaisesRegex(FileNotFoundError, "No database file found"):
            open_connection(missing_path)

        self.assertFalse(missing_path.exists())

    def test_directory_is_refused(self):
        with self.assertRaises(FileNotFoundError):
            open_connection(self.directory)

    # SQLite offers no reliable way to make these PRAGMA statements fail, so
    # the next two tests replace sqlite3.connect() with a mock connection.

    def test_connection_is_closed_if_enabling_foreign_keys_raises_an_error(self):
        fake_connection = mock.Mock()
        fake_connection.execute.side_effect = sqlite3.OperationalError("Simulated failure")

        with mock.patch.object(connection_module.sqlite3, "connect", return_value=fake_connection):
            with self.assertRaisesRegex(sqlite3.OperationalError, "Simulated failure"):
                open_connection(self.database_path)

        fake_connection.close.assert_called_once()

    def test_connection_is_closed_if_foreign_keys_remain_disabled(self):
        fake_connection = mock.Mock()
        fake_connection.execute.return_value.fetchone.return_value = (0,)

        with mock.patch.object(connection_module.sqlite3, "connect", return_value=fake_connection):
            with self.assertRaisesRegex(sqlite3.DatabaseError, "could not be enabled"):
                open_connection(self.database_path)

        fake_connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
