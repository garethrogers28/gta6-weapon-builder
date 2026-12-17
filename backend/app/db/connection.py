"""Open connections to the SQLite catalogue database."""

import os
import sqlite3
from pathlib import Path

# Built from this file's location rather than the current working directory,
# so the same database is used wherever the backend is started from.
BACKEND_DIRECTORY = Path(__file__).resolve().parents[2]
DEFAULT_DATABASE_PATH = BACKEND_DIRECTORY / "catalogue.db"


def get_database_path() -> Path:
    """Resolve the configured catalogue path, falling back to the local file."""
    override = os.environ.get("CATALOGUE_DATABASE_PATH")
    return Path(override) if override else DEFAULT_DATABASE_PATH


def open_connection(database_path: Path = DEFAULT_DATABASE_PATH) -> sqlite3.Connection:
    """Open an existing database file with foreign key enforcement turned on.

    Pass a different database_path to use another file, such as a temporary
    database in automated tests. The caller must close the connection.
    """
    database_path = Path(database_path)

    # sqlite3.connect() silently creates an empty database when the file is
    # missing, which would hide a mistyped path or an uninitialised database.
    if not database_path.is_file():
        raise FileNotFoundError(
            f"No database file found at {database_path}. "
            "Run 'python -m app.db.initialise' from the backend directory first."
        )

    connection = sqlite3.connect(database_path)

    # If anything below fails, the connection is closed before the error is
    # passed on, so a failed call never leaves an open connection behind.
    try:
        # SQLite ignores foreign keys unless each connection turns them on.
        connection.execute("PRAGMA foreign_keys = ON")

        # The PRAGMA above has no effect in some situations, such as inside a
        # transaction, without raising an error. Checking the setting means a
        # connection is never returned with foreign keys switched off.
        foreign_keys_setting = connection.execute("PRAGMA foreign_keys").fetchone()[0]
        if foreign_keys_setting != 1:
            raise sqlite3.DatabaseError("Foreign key enforcement could not be enabled.")
    except Exception:
        connection.close()
        raise

    return connection
