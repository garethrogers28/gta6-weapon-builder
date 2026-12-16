"""Load catalogue records from a JSON file into the SQLite database.

Run from the backend directory:

    .\\.venv\\Scripts\\python.exe -m app.db.load_catalogue path\\to\\file.json

Add --database path\\to\\other.db to load into a different database file.

The file format is documented in docs/catalogue-loading.md.

A load is all or nothing. Every record is added inside one transaction and
then checked against the rules in docs/database-design.md. If any problem is
found, every problem is reported and the transaction is rolled back, so the
database is left exactly as it was.

Records are only ever added. Existing records cannot be overwritten or
deleted, because the loader only runs INSERT statements and an id that is
already in use is rejected. The one exception is weapon_images.is_main,
which can be changed through the main_image_changes section.
"""

import argparse
import sqlite3
import sys
from pathlib import Path

from pydantic import ValidationError

from app.db.connection import DEFAULT_DATABASE_PATH, open_connection
from app.db.initialise import SCHEMA_PATH, find_database_problems
from app.schemas.catalogue_file import CatalogueFile, MainImageChange

# Each file section and the table it is added to, in dependency order, so a
# record is normally added after the records it refers to. attachment_sets
# is handled separately because each set also adds its member rows.
SIMPLE_SECTIONS = [
    "evidence",
    "game_versions",
    "platforms",
    "evidence_reviews",
    "weapons",
    "weapon_names",
    "categories",
    "weapon_categories",
    "stat_definitions",
    "rating_scales",
    "base_ratings",
    "attachments",
]
SECTIONS_AFTER_ATTACHMENT_SETS = [
    "attachment_compatibility",
    "attachment_effects",
    "weapon_images",
]

# Every column that links a fact to the evidence supporting it. Each evidence
# record must appear in exactly one of these places. evidence_reviews is not
# listed: a review, and the decision evidence it cites, refer to evidence but
# are not facts themselves.
FACT_EVIDENCE_COLUMNS = [
    ("game_versions", "evidence_id"),
    ("platforms", "evidence_id"),
    ("weapons", "appearance_evidence_id"),
    ("weapons", "base_weapon_evidence_id"),
    ("weapon_names", "evidence_id"),
    ("categories", "evidence_id"),
    ("weapon_categories", "evidence_id"),
    ("stat_definitions", "evidence_id"),
    ("rating_scales", "evidence_id"),
    ("rating_scales", "direction_evidence_id"),
    ("base_ratings", "evidence_id"),
    ("attachments", "evidence_id"),
    ("attachment_compatibility", "evidence_id"),
    ("attachment_effects", "evidence_id"),
    ("attachment_effects", "method_evidence_id"),
    ("weapon_images", "image_evidence_id"),
    ("weapon_images", "attribution_evidence_id"),
    ("weapon_images", "permission_evidence_id"),
]


class CatalogueLoadError(Exception):
    """The file could not be loaded. Nothing was added to the database."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        problem_list = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(
            f"The catalogue file was not loaded and the database was not changed:\n"
            f"{problem_list}"
        )


def load_catalogue(
    catalogue_file_path: Path, database_path: Path = DEFAULT_DATABASE_PATH
) -> dict[str, int]:
    """Load one catalogue file and return how many records each section added.

    Raises CatalogueLoadError, listing every problem, if the file is invalid
    or breaks a catalogue rule. The database is then left unchanged.
    """
    catalogue = read_catalogue_file(Path(catalogue_file_path))

    connection = open_connection(database_path)
    try:
        check_database_is_valid(connection)
        add_catalogue_records(connection, catalogue)
    finally:
        connection.close()

    return count_records(catalogue)


def read_catalogue_file(catalogue_file_path: Path) -> CatalogueFile:
    """Read and validate a catalogue file, without touching the database."""
    try:
        file_text = catalogue_file_path.read_text(encoding="utf-8")
    except OSError as error:
        raise CatalogueLoadError([f"Could not read {catalogue_file_path}: {error}"]) from error

    try:
        return CatalogueFile.model_validate_json(file_text)
    except ValidationError as error:
        problems = []
        for validation_problem in error.errors():
            location = describe_location(validation_problem["loc"])
            problems.append(f"{location}: {validation_problem['msg']}")
        raise CatalogueLoadError(problems) from error


def describe_location(location: tuple) -> str:
    """Turn a Pydantic error location into text such as evidence[0].source_url."""
    if not location:
        return "file"

    description = ""
    for part in location:
        if isinstance(part, int):
            description += f"[{part}]"
        elif description:
            description += f".{part}"
        else:
            description = part
    return description


def check_database_is_valid(connection: sqlite3.Connection) -> None:
    """Refuse to load into a database that does not match schema.sql."""
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    problems = find_database_problems(connection, schema_sql)
    if problems:
        raise CatalogueLoadError(
            ["The database is not a valid catalogue database:"] + problems
        )


def add_catalogue_records(connection: sqlite3.Connection, catalogue: CatalogueFile) -> None:
    """Add every record in one transaction, committing only if all rules pass."""
    # IMMEDIATE takes the write lock straight away, so nothing else can
    # change the database between adding the records and checking them.
    connection.execute("BEGIN IMMEDIATE")
    try:
        # Foreign keys are checked when the transaction ends instead of after
        # each row. This lets a file contain records that refer to each other
        # in either direction, such as evidence scoped to a game version that
        # is added by the same file. Missing references are still found by
        # find_missing_references() below. SQLite switches this setting off
        # again automatically when the transaction ends.
        connection.execute("PRAGMA defer_foreign_keys = ON")

        problems = insert_new_records(connection, catalogue)
        problems += apply_main_image_changes(connection, catalogue.main_image_changes)
        problems += find_rule_violations(connection, catalogue)

        if problems:
            raise CatalogueLoadError(problems)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise


def insert_new_records(connection: sqlite3.Connection, catalogue: CatalogueFile) -> list[str]:
    """Insert every record, returning the problems SQLite reported."""
    problems = []

    for section in SIMPLE_SECTIONS:
        for record in getattr(catalogue, section):
            problems += insert_row(connection, section, record.model_dump(), f"{section} id {record.id}")

    for attachment_set in catalogue.attachment_sets:
        set_label = f"attachment_sets id {attachment_set.id}"
        set_values = attachment_set.model_dump(exclude={"attachment_ids"})
        problems += insert_row(connection, "attachment_sets", set_values, set_label)

        for attachment_id in attachment_set.attachment_ids:
            member_values = {
                "attachment_set_id": attachment_set.id,
                "attachment_id": attachment_id,
            }
            member_label = f"{set_label}, attachment {attachment_id}"
            problems += insert_row(connection, "attachment_set_members", member_values, member_label)

    for section in SECTIONS_AFTER_ATTACHMENT_SETS:
        for record in getattr(catalogue, section):
            problems += insert_row(connection, section, record.model_dump(), f"{section} id {record.id}")

    return problems


def insert_row(
    connection: sqlite3.Connection, table: str, values: dict, record_label: str
) -> list[str]:
    """Insert one row and return a problem description if SQLite rejects it."""
    # Table and column names come from this module and the Pydantic models,
    # never from the file. The values themselves are passed as ? parameters.
    column_list = ", ".join(values)
    placeholder_list = ", ".join("?" for _ in values)
    sql = f"INSERT INTO {table} ({column_list}) VALUES ({placeholder_list})"

    try:
        connection.execute(sql, list(values.values()))
    except sqlite3.IntegrityError as error:
        if str(error) == f"UNIQUE constraint failed: {table}.id":
            return [f"{record_label}: this id is already in use. Existing records cannot be overwritten."]
        return [f"{record_label}: {error}"]
    return []


def apply_main_image_changes(
    connection: sqlite3.Connection, changes: list[MainImageChange]
) -> list[str]:
    """Change which images are main images, the only update the loader allows."""
    problems = []

    image_ids_seen = set()
    for change in changes:
        if change.weapon_image_id in image_ids_seen:
            problems.append(
                f"main_image_changes: weapon image {change.weapon_image_id} is listed more than once"
            )
        image_ids_seen.add(change.weapon_image_id)

    # Images being unset are processed first, so a file can move the main
    # image from one image to another without briefly having two main
    # images, whatever order the changes are listed in.
    unset_changes = [change for change in changes if not change.is_main]
    set_changes = [change for change in changes if change.is_main]

    for change in unset_changes + set_changes:
        label = f"main_image_changes: weapon image {change.weapon_image_id}"
        try:
            cursor = connection.execute(
                "UPDATE weapon_images SET is_main = ? WHERE id = ?",
                (change.is_main, change.weapon_image_id),
            )
        except sqlite3.IntegrityError as error:
            problems.append(f"{label}: {error}")
            continue

        if cursor.rowcount == 0:
            problems.append(f"{label}: no weapon image has this id")

    return problems


def find_rule_violations(connection: sqlite3.Connection, catalogue: CatalogueFile) -> list[str]:
    """Check the rules that SQLite constraints cannot enforce on their own."""
    problems = []
    problems += find_evidence_use_problems(connection)
    problems += find_specific_label_evidence(connection)
    problems += find_duplicate_attachment_sets(connection)
    problems += find_unsupported_rejections(connection, catalogue)
    problems += find_missing_references(connection)
    return problems


def find_evidence_use_problems(connection: sqlite3.Connection) -> list[str]:
    """Check that every evidence record supports exactly one fact."""
    # The whole database is checked, not just the new records, because a new
    # fact can reuse evidence that an existing fact already relies on.
    uses_by_evidence_id = {}
    for (evidence_id,) in connection.execute("SELECT id FROM evidence"):
        uses_by_evidence_id[evidence_id] = []

    for table, column in FACT_EVIDENCE_COLUMNS:
        rows = connection.execute(
            f"SELECT id, {column} FROM {table} WHERE {column} IS NOT NULL"
        )
        for row_id, evidence_id in rows:
            # A use of evidence that does not exist is reported by
            # find_missing_references().
            if evidence_id in uses_by_evidence_id:
                uses_by_evidence_id[evidence_id].append(f"{table} id {row_id} ({column})")

    problems = []
    for evidence_id, uses in uses_by_evidence_id.items():
        if not uses:
            problems.append(
                f"evidence id {evidence_id} does not support any fact. "
                "Add the fact it supports in the same file."
            )
        elif len(uses) > 1:
            problems.append(
                f"evidence id {evidence_id} supports more than one fact: {', '.join(uses)}. "
                "Each fact needs its own evidence record."
            )
    return problems


def find_specific_label_evidence(connection: sqlite3.Connection) -> list[str]:
    """Check that version and platform labels are not supported by evidence
    that only applies to one specific version or platform.

    A label's evidence must establish that the label exists in general, so it
    cannot depend on a version or platform that the labels themselves define.
    """
    problems = []

    rows = connection.execute(
        """
        SELECT game_versions.id, evidence.id
        FROM game_versions
        JOIN evidence ON evidence.id = game_versions.evidence_id
        WHERE evidence.version_scope = 'specific'
        """
    )
    for game_version_id, evidence_id in rows:
        problems.append(
            f"game_versions id {game_version_id}: its evidence (id {evidence_id}) "
            "must not have a version_scope of 'specific'"
        )

    rows = connection.execute(
        """
        SELECT platforms.id, evidence.id
        FROM platforms
        JOIN evidence ON evidence.id = platforms.evidence_id
        WHERE evidence.platform_scope = 'specific'
        """
    )
    for platform_id, evidence_id in rows:
        problems.append(
            f"platforms id {platform_id}: its evidence (id {evidence_id}) "
            "must not have a platform_scope of 'specific'"
        )

    return problems


def find_duplicate_attachment_sets(connection: sqlite3.Connection) -> list[str]:
    """Check that no two sets on the same weapon contain exactly the same attachments."""
    rows = connection.execute(
        """
        SELECT attachment_sets.id, attachment_sets.weapon_id, attachment_set_members.attachment_id
        FROM attachment_sets
        JOIN attachment_set_members
            ON attachment_set_members.attachment_set_id = attachment_sets.id
        ORDER BY attachment_sets.id
        """
    )

    members_by_set_id = {}
    weapon_by_set_id = {}
    for set_id, weapon_id, attachment_id in rows:
        members_by_set_id.setdefault(set_id, set()).add(attachment_id)
        weapon_by_set_id[set_id] = weapon_id

    problems = []
    first_set_with_members = {}
    for set_id, members in members_by_set_id.items():
        key = (weapon_by_set_id[set_id], frozenset(members))
        if key in first_set_with_members:
            problems.append(
                f"attachment_sets id {set_id} has exactly the same attachments as "
                f"set id {first_set_with_members[key]} on weapon id {key[0]}"
            )
        else:
            first_set_with_members[key] = set_id
    return problems


def find_unsupported_rejections(
    connection: sqlite3.Connection, catalogue: CatalogueFile
) -> list[str]:
    """Check that a new rejected review only cites decision evidence that is
    currently verified. Inconclusive reviews may cite any evidence."""
    problems = []
    for review in catalogue.evidence_reviews:
        if review.review_status != "rejected" or review.decision_evidence_id is None:
            continue

        decision_status = find_current_review_status(connection, review.decision_evidence_id)
        if decision_status != "verified":
            problems.append(
                f"evidence_reviews id {review.id}: its decision evidence "
                f"(id {review.decision_evidence_id}) must currently be verified, "
                f"but it is {decision_status or 'not yet reviewed'}"
            )
    return problems


def find_current_review_status(connection: sqlite3.Connection, evidence_id: int) -> str | None:
    """Return the current review status of an evidence record, or None if it
    has never been reviewed.

    The current review is the one with the latest date_checked. Reviews on
    the same date are decided by the highest id, the one added last.
    """
    row = connection.execute(
        """
        SELECT review_status
        FROM evidence_reviews
        WHERE evidence_id = ?
        ORDER BY date_checked DESC, id DESC
        LIMIT 1
        """,
        (evidence_id,),
    ).fetchone()

    if row is None:
        return None
    return row[0]


def find_missing_references(connection: sqlite3.Connection) -> list[str]:
    """Report every row that refers to a record that does not exist."""
    problems = []
    for table, row_id, parent_table, _ in connection.execute("PRAGMA foreign_key_check"):
        if table == "attachment_set_members":
            # This table has no id column, so it is described by its contents.
            set_id, attachment_id = connection.execute(
                "SELECT attachment_set_id, attachment_id FROM attachment_set_members WHERE rowid = ?",
                (row_id,),
            ).fetchone()
            row_label = f"attachment_sets id {set_id}, attachment {attachment_id}"
        else:
            row_label = f"{table} id {row_id}"

        problems.append(f"{row_label}: refers to a {parent_table} record that does not exist")
    return problems


def count_records(catalogue: CatalogueFile) -> dict[str, int]:
    """Return how many records each section of the file contained."""
    counts = {}
    for section in CatalogueFile.model_fields:
        counts[section] = len(getattr(catalogue, section))
    return counts


def main(arguments: list[str] | None = None) -> int:
    """Run the loader from the command line and return an exit code."""
    parser = argparse.ArgumentParser(description="Load a catalogue JSON file into the database.")
    parser.add_argument("catalogue_file", type=Path, help="the JSON file to load")
    parser.add_argument(
        "--database",
        type=Path,
        default=DEFAULT_DATABASE_PATH,
        help=f"the database to load into (default: {DEFAULT_DATABASE_PATH})",
    )
    options = parser.parse_args(arguments)

    try:
        counts = load_catalogue(options.catalogue_file, options.database)
    except (CatalogueLoadError, OSError, sqlite3.Error) as error:
        print(f"Catalogue loading failed: {error}", file=sys.stderr)
        return 1

    print(f"Loaded {options.catalogue_file} into {options.database}:")
    for section, count in counts.items():
        if count:
            print(f"  {section}: {count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
