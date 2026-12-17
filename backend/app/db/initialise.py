"""Create the local SQLite catalogue database from schema.sql.

Run from the backend directory:

    .\\.venv\\Scripts\\python.exe -m app.db.initialise

Running this more than once is safe:
* No database file: a new database is created from schema.sql.
* A database that matches schema.sql: nothing is changed.
* Any other existing file: an error is reported and the file is left
  untouched. This includes empty, corrupt, incomplete or modified databases.

This script never deletes or overwrites an existing database.
"""

import sqlite3
import sys
from pathlib import Path

from app.db.connection import DEFAULT_DATABASE_PATH, get_database_path, open_connection

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


class DatabaseInitialisationError(Exception):
    """The database could not be created, or an existing one is not valid."""


def initialise_database(database_path: Path = DEFAULT_DATABASE_PATH) -> bool:
    """Create the database if it does not exist, or check the existing one.

    Returns True if a new database was created, or False if a valid database
    already existed. Raises DatabaseInitialisationError otherwise.
    """
    database_path = Path(database_path)
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")

    if database_path.exists():
        check_existing_database(database_path, schema_sql)
        return False

    create_database(database_path, schema_sql)
    return True


def create_database(database_path: Path, schema_sql: str) -> None:
    """Create a new database file and apply the schema to it."""
    try:
        # exist_ok=False makes this fail if a file has appeared since the
        # existence check, so an existing database can never be overwritten.
        database_path.touch(exist_ok=False)
    except OSError as error:
        raise DatabaseInitialisationError(
            f"Could not create {database_path}: {error}"
        ) from error

    try:
        connection = open_connection(database_path)
        try:
            connection.executescript(schema_sql)
        finally:
            connection.close()
    except sqlite3.Error as schema_error:
        # This run created the file moments ago, so removing it cannot lose
        # any data. Leaving it would leave a half-built database behind.
        try:
            database_path.unlink()
        except OSError as cleanup_error:
            # Report both problems, so the cleanup failure does not hide the
            # schema error that caused it.
            raise DatabaseInitialisationError(
                f"Could not apply the schema: {schema_error}\n"
                f"Could not remove the incomplete database {database_path}: "
                f"{cleanup_error}\n"
                "Delete that file yourself before running initialisation again."
            ) from schema_error

        raise DatabaseInitialisationError(
            f"Could not apply the schema, so {database_path} was removed: {schema_error}"
        ) from schema_error


def check_existing_database(database_path: Path, schema_sql: str) -> None:
    """Raise an error if an existing database does not match schema.sql."""
    try:
        connection = open_connection(database_path)
        try:
            problems = find_database_problems(connection, schema_sql)
        finally:
            connection.close()
    except (sqlite3.Error, OSError) as error:
        raise DatabaseInitialisationError(
            f"{database_path} exists but could not be read as an SQLite "
            f"database: {error}. The file was left unchanged."
        ) from error

    if problems:
        problem_list = "\n".join(f"  - {problem}" for problem in problems)
        raise DatabaseInitialisationError(
            f"{database_path} exists but is not a valid catalogue database:\n"
            f"{problem_list}\n"
            "The file was left unchanged. If it holds nothing you need, move "
            "or delete it yourself and run initialisation again."
        )


def find_database_problems(connection: sqlite3.Connection, schema_sql: str) -> list[str]:
    """Return a description of every problem found in the database."""
    problems = []

    integrity_result = connection.execute("PRAGMA quick_check").fetchone()[0]
    if integrity_result != "ok":
        problems.append(f"SQLite integrity check failed: {integrity_result}")

    problems.extend(find_schema_differences(connection, schema_sql))

    foreign_key_violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if foreign_key_violations:
        problems.append(
            f"{len(foreign_key_violations)} row(s) refer to rows that do not exist "
            "(PRAGMA foreign_key_check)"
        )

    return problems


def find_schema_differences(connection: sqlite3.Connection, schema_sql: str) -> list[str]:
    """Compare the database's tables and indexes with those in schema.sql."""
    # Applying schema.sql to a temporary in-memory database gives the exact
    # definitions SQLite stores, which can then be compared text for text.
    # An in-memory database has no file, so open_connection() is not used.
    expected_database = sqlite3.connect(":memory:")
    try:
        expected_database.executescript(schema_sql)
        expected_objects = read_schema_objects(expected_database)
    finally:
        expected_database.close()

    actual_objects = read_schema_objects(connection)
    differences = []

    for name in sorted(expected_objects):
        if name not in actual_objects:
            differences.append(f"Missing from the database: {name}")
        elif actual_objects[name] != expected_objects[name]:
            differences.append(f"Different from schema.sql: {name}")

    for name in sorted(actual_objects):
        if name not in expected_objects:
            differences.append(f"Not in schema.sql: {name}")

    return differences


def read_schema_objects(connection: sqlite3.Connection) -> dict[str, str]:
    """Return each table and index name with the SQL that created it."""
    # SQLite's own internal objects are named sqlite_... and are excluded.
    rows = connection.execute(
        "SELECT name, sql FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
    ).fetchall()

    schema_objects = {}
    for name, sql in rows:
        schema_objects[name] = sql
    return schema_objects


def main() -> int:
    """Run initialisation from the command line and return an exit code."""
    database_path = get_database_path()
    try:
        created = initialise_database(database_path)
    except (DatabaseInitialisationError, OSError) as error:
        print(f"Database initialisation failed: {error}", file=sys.stderr)
        return 1

    if created:
        print(f"Created a new catalogue database at {database_path}")
    else:
        print(
            f"A valid catalogue database already exists at {database_path}. "
            "Nothing was changed."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
