"""Tests for initialise_database() in app/db/initialise.py.

Each test uses its own temporary folder, so backend/catalogue.db is never
touched. Rows added here are clearly fictional test fixtures.
"""

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.db import initialise as initialise_module
from app.db.connection import open_connection
from app.db.initialise import DatabaseInitialisationError, initialise_database


class InitialiseDatabaseTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.directory = Path(temporary_directory.name)
        self.database_path = self.directory / "test.db"

    def create_valid_database(self):
        initialise_database(self.database_path)
        return self.database_path

    def change_database(self, sql):
        """Change a database directly, bypassing open_connection().

        Foreign keys are off on a plain connection, so this can also create
        rows that open_connection() would reject.
        """
        connection = sqlite3.connect(self.database_path)
        try:
            connection.execute(sql)
            connection.commit()
        finally:
            connection.close()

    def assert_rejected_and_unchanged(self, expected_message):
        contents_before = self.database_path.read_bytes()

        with self.assertRaisesRegex(DatabaseInitialisationError, expected_message):
            initialise_database(self.database_path)

        self.assertEqual(self.database_path.read_bytes(), contents_before)

    def test_creates_a_new_database_with_all_17_tables(self):
        created = initialise_database(self.database_path)

        self.assertTrue(created)
        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)
        table_count = connection.execute(
            "SELECT COUNT(*) FROM sqlite_schema "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchone()[0]
        self.assertEqual(table_count, 17)

    def test_new_database_contains_no_rows(self):
        self.create_valid_database()
        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)

        table_names = connection.execute(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        for (table_name,) in table_names:
            with self.subTest(table=table_name):
                row_count = connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
                self.assertEqual(row_count, 0)

    def test_new_database_passes_integrity_and_foreign_key_checks(self):
        self.create_valid_database()
        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)

        self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_running_again_on_a_valid_database_changes_nothing(self):
        self.create_valid_database()
        contents_before = self.database_path.read_bytes()

        created = initialise_database(self.database_path)

        self.assertFalse(created)
        self.assertEqual(self.database_path.read_bytes(), contents_before)

    def test_running_again_keeps_existing_rows(self):
        self.create_valid_database()
        self.change_database(
            "INSERT INTO evidence (source_name, source_url, source_type) "
            "VALUES ('Fictional test source', 'https://example.invalid/test', 'community_source')"
        )

        initialise_database(self.database_path)

        connection = open_connection(self.database_path)
        self.addCleanup(connection.close)
        self.assertEqual(connection.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 1)

    def test_empty_file_is_rejected_and_left_unchanged(self):
        self.database_path.touch()

        self.assert_rejected_and_unchanged("Missing from the database: evidence")

    def test_file_that_is_not_a_database_is_rejected_and_left_unchanged(self):
        self.database_path.write_text("This is not an SQLite database.")

        self.assert_rejected_and_unchanged("could not be read as an SQLite database")

    def test_corrupt_database_is_rejected_and_left_unchanged(self):
        self.create_valid_database()
        contents = bytearray(self.database_path.read_bytes())
        # Overwrite the second page, which holds part of the schema's tables.
        contents[4096:8192] = b"\xff" * 4096
        self.database_path.write_bytes(bytes(contents))

        self.assert_rejected_and_unchanged("malformed")

    def test_database_missing_a_table_is_rejected_and_left_unchanged(self):
        self.create_valid_database()
        self.change_database("DROP TABLE weapon_images")

        self.assert_rejected_and_unchanged("Missing from the database: weapon_images")

    def test_database_with_an_extra_table_is_rejected_and_left_unchanged(self):
        self.create_valid_database()
        self.change_database("CREATE TABLE fictional_extra_table (id INTEGER)")

        self.assert_rejected_and_unchanged("Not in schema.sql: fictional_extra_table")

    def test_database_with_a_changed_table_is_rejected_and_left_unchanged(self):
        self.create_valid_database()
        self.change_database("ALTER TABLE weapons ADD COLUMN fictional_column TEXT")

        self.assert_rejected_and_unchanged("Different from schema.sql: weapons")

    def test_database_with_a_broken_foreign_key_is_rejected_and_left_unchanged(self):
        self.create_valid_database()
        self.change_database(
            "INSERT INTO evidence_reviews (evidence_id, review_status, date_checked) "
            "VALUES (999, 'verified', '2026-12-16')"
        )

        self.assert_rejected_and_unchanged("refer to rows that do not exist")

    def test_every_problem_is_reported_together(self):
        self.create_valid_database()
        self.change_database("DROP TABLE weapon_images")
        self.change_database("CREATE TABLE fictional_extra_table (id INTEGER)")

        with self.assertRaises(DatabaseInitialisationError) as context:
            initialise_database(self.database_path)

        message = str(context.exception)
        self.assertIn("Missing from the database: weapon_images", message)
        self.assertIn("Not in schema.sql: fictional_extra_table", message)

    def test_schema_failure_removes_the_incomplete_database(self):
        invalid_schema_path = self.directory / "invalid_schema.sql"
        invalid_schema_path.write_text("CREATE TABLE fictional (id INTEGER);\nNOT VALID SQL;")

        with mock.patch.object(initialise_module, "SCHEMA_PATH", invalid_schema_path):
            with self.assertRaisesRegex(DatabaseInitialisationError, "Could not apply the schema"):
                initialise_database(self.database_path)

        self.assertFalse(self.database_path.exists())

    def test_cleanup_failure_reports_both_the_schema_error_and_the_cleanup_error(self):
        invalid_schema_path = self.directory / "invalid_schema.sql"
        invalid_schema_path.write_text("NOT VALID SQL;")
        # Removing a file only fails in unusual situations, such as another
        # program holding it open, so the failure is simulated.
        simulated_cleanup_error = PermissionError("Simulated cleanup failure")

        with mock.patch.object(initialise_module, "SCHEMA_PATH", invalid_schema_path):
            with mock.patch.object(Path, "unlink", side_effect=simulated_cleanup_error):
                with self.assertRaises(DatabaseInitialisationError) as context:
                    initialise_database(self.database_path)

        message = str(context.exception)
        self.assertIn("Could not apply the schema", message)
        self.assertIn("syntax error", message)
        self.assertIn("Simulated cleanup failure", message)
        self.assertIn(str(self.database_path), message)
        self.assertIsInstance(context.exception.__cause__, sqlite3.Error)


if __name__ == "__main__":
    unittest.main()
