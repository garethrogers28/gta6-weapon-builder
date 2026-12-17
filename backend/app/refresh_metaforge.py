"""Check MetaForge for an updated GTA 6 snapshot, at most once every 24 hours.

Run from the backend directory:

    .\\.venv\\Scripts\\python.exe -m app.refresh_metaforge             # only if a check is due
    .\\.venv\\Scripts\\python.exe -m app.refresh_metaforge --force     # check now
    .\\.venv\\Scripts\\python.exe -m app.refresh_metaforge --dry-run   # report only; change nothing

The backend runs the same due-only check in a background thread when it
starts, unless METAFORGE_AUTO_REFRESH=off. Automatic checks wait 24 hours
after the last attempt, including a failed one. A download is validated in a
temporary file first. New community claims are imported through the add-only
catalogue loader, and the snapshot is replaced, as one change that API
requests cannot see half-done. If any record is rejected, a stored claim's
value has changed, or an imported claim is no longer supplied, nothing is
changed: the active snapshot and catalogue are kept, and a change report is
written for review.
"""

import argparse
import filecmp
import json
import logging
import os
import shutil
import sqlite3
import ssl
import sys
import threading
import time
from collections import defaultdict
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.api.catalogue import get_snapshot_path
from app.db.connection import get_database_path, open_connection
from app.db.load_catalogue import (
    CatalogueLoadError,
    add_catalogue_records,
    check_database_is_valid,
    count_records,
)
from app.metaforge import (
    SOURCE_URL,
    MetaForgeImport,
    SnapshotError,
    plan_import,
    read_modification_metadata,
    read_snapshot,
)

REFRESH_INTERVAL = timedelta(hours=24)
# A lock older than this was left by a process that stopped mid-refresh.
STALE_LOCK_AGE = timedelta(minutes=15)
USER_AGENT = "GTA6WeaponBuilder/1.0"
# Applies to connecting and to each read from the connection.
REQUEST_TIMEOUT_SECONDS = 30
DOWNLOAD_TIME_LIMIT_SECONDS = 120
MAXIMUM_SNAPSHOT_BYTES = 50_000_000

STATE_FILE_NAME = "metaforge-refresh.json"
LOCK_FILE_NAME = "metaforge-refresh.lock"
REPORT_FILE_NAME = "metaforge-refresh-report.txt"
PROVIDER_SECTIONS = ("weapons", "weapon-modifications")
TERMINAL_LIST_LIMIT = 20

logger = logging.getLogger(__name__)


class RefreshFailed(Exception):
    """The snapshot could not be downloaded or applied. Nothing active was changed."""


class RateLimited(RefreshFailed):
    def __init__(self, retry_not_before: datetime | None):
        self.retry_not_before = retry_not_before
        wait = f" Retry after {format_time(retry_not_before)}." if retry_not_before else ""
        super().__init__(f"MetaForge returned HTTP 429 (rate limited).{wait}")


@dataclass
class SnapshotChanges:
    """Differences between the active snapshot and a download, matched by provider slug."""

    new: list[str] = field(default_factory=list)
    changed: dict[str, list[str]] = field(default_factory=dict)
    missing: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    category_changes: list[str] = field(default_factory=list)
    newly_supplied: list[str] = field(default_factory=list)
    note_changes: list[str] = field(default_factory=list)


@dataclass
class RefreshResult:
    outcome: str
    dry_run: bool = False
    succeeded: bool = True
    downloaded: bool = False
    content_changed: bool = False
    catalogue_updated: bool = False
    snapshot_replaced: bool = False
    rows_added: dict[str, int] = field(default_factory=dict)
    changes: SnapshotChanges | None = None
    rejected: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    last_successful_check: datetime | None = None
    next_automatic_check: datetime | None = None
    report_path: Path | None = None


def format_time(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC") if moment else "never"


def read_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        # Treated as "never checked", which only makes the next check due.
        logger.warning("Ignoring unreadable MetaForge refresh state at %s: %s", path, error)
        return {}
    return state if isinstance(state, dict) else {}


def read_time(state: dict, key: str) -> datetime | None:
    value = state.get(key)
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def write_state(path: Path, state: dict) -> None:
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    os.replace(temporary_path, path)


def next_check_time(state: dict, force: bool) -> datetime | None:
    """Return when a request may next be made, or None if one may be made now.

    Automatic checks wait 24 hours after the last attempt, successful or not,
    so a failure never causes more frequent requests. A forced check skips
    that interval, but never MetaForge's own Retry-After instruction.
    """
    times = []
    retry_not_before = read_time(state, "retry_not_before")
    if retry_not_before:
        times.append(retry_not_before)
    if not force:
        attempts = [read_time(state, "last_successful_check"), read_time(state, "last_failed_check")]
        attempts = [attempt for attempt in attempts if attempt is not None]
        if attempts:
            times.append(max(attempts) + REFRESH_INTERVAL)
    return max(times) if times else None


@contextmanager
def refresh_lock(path: Path):
    """Yield True if this process holds the refresh lock, or False if another process does."""
    path.parent.mkdir(parents=True, exist_ok=True)
    acquired = False
    for _ in range(2):
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            acquired = True
            break
        except FileExistsError:
            try:
                age = time.time() - path.stat().st_mtime
            except FileNotFoundError:
                continue
            if age < STALE_LOCK_AGE.total_seconds():
                break
            logger.warning("Removing a stale MetaForge refresh lock at %s.", path)
            path.unlink(missing_ok=True)
    try:
        yield acquired
    finally:
        if acquired:
            path.unlink(missing_ok=True)


def read_retry_after(value: str | None, now: datetime) -> datetime | None:
    """Read Retry-After, given either as seconds or as an HTTP date."""
    if value is None:
        return None
    value = value.strip()
    if value.isdigit():
        return now + timedelta(seconds=int(value))
    try:
        moment = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def download_snapshot(destination: Path, now: datetime) -> None:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    # Optional, backend-only. Never logged or sent anywhere except MetaForge.
    api_key = os.environ.get("METAFORGE_API_KEY")
    if api_key:
        headers["X-API-Key"] = api_key

    started = time.monotonic()
    try:
        with urlopen(Request(SOURCE_URL, headers=headers), timeout=REQUEST_TIMEOUT_SECONDS,
                     context=ssl.create_default_context()) as response:
            if not response.geturl().startswith("https://"):
                raise RefreshFailed(f"MetaForge redirected to a non-HTTPS address: {response.geturl()}")
            size = 0
            with destination.open("wb") as file:
                while chunk := response.read(64 * 1024):
                    size += len(chunk)
                    if size > MAXIMUM_SNAPSHOT_BYTES:
                        raise RefreshFailed(f"The response was larger than {MAXIMUM_SNAPSHOT_BYTES} bytes.")
                    if time.monotonic() - started > DOWNLOAD_TIME_LIMIT_SECONDS:
                        raise RefreshFailed(f"The download took longer than {DOWNLOAD_TIME_LIMIT_SECONDS} seconds.")
                    file.write(chunk)
    except HTTPError as error:
        if error.code == 429:
            raise RateLimited(read_retry_after(error.headers.get("Retry-After"), now)) from error
        raise RefreshFailed(f"MetaForge returned HTTP {error.code}.") from error
    except URLError as error:
        raise RefreshFailed(f"Could not reach MetaForge: {error.reason}") from error
    except OSError as error:
        # Includes timeouts and certificate verification failures.
        raise RefreshFailed(f"Could not download from MetaForge: {error}") from error


def rows_by_slug(rows: list[object]) -> tuple[dict[str, dict], list[str]]:
    grouped = defaultdict(list)
    for row in rows:
        if isinstance(row, dict) and isinstance(row.get("slug"), str):
            grouped[row["slug"]].append(row)
    unique = {slug: group[0] for slug, group in grouped.items() if len(group) == 1}
    duplicates = sorted(slug for slug, group in grouped.items() if len(group) > 1)
    return unique, duplicates


def is_empty(value: object) -> bool:
    return value is None or value == "" or value == [] or value == {}


def compare_record(reference: str, old: dict, new: dict, changes: SnapshotChanges) -> None:
    changed_fields = sorted(key for key in old.keys() | new.keys() if old.get(key) != new.get(key))
    if not changed_fields:
        return
    changes.changed[reference] = changed_fields
    if "subcategory" in changed_fields:
        changes.category_changes.append(f"{reference}: {old.get('subcategory')!r} -> {new.get('subcategory')!r}")
    for key in changed_fields:
        old_value, new_value = old.get(key), new.get(key)
        if isinstance(old_value, dict) and isinstance(new_value, dict):
            for inner_key in sorted(old_value.keys() | new_value.keys()):
                if is_empty(old_value.get(inner_key)) and not is_empty(new_value.get(inner_key)):
                    changes.newly_supplied.append(f"{reference}: {key}.{inner_key}")
        elif is_empty(old_value) and not is_empty(new_value):
            changes.newly_supplied.append(f"{reference}: {key}")


def compare_snapshots(active_path: Path, download_path: Path) -> SnapshotChanges:
    """Compare provider records by slug. A missing or unreadable active snapshot counts as empty."""
    download = read_snapshot(download_path)
    try:
        active = read_snapshot(active_path)
        active_notes = read_modification_metadata(active_path).notes
    except SnapshotError:
        active = None
        active_notes = {}

    changes = SnapshotChanges()
    for section in PROVIDER_SECTIONS:
        new_rows, duplicates = rows_by_slug(download.weapons if section == "weapons" else download.modifications)
        old_rows = {}
        if active is not None:
            old_rows, _ = rows_by_slug(active.weapons if section == "weapons" else active.modifications)
        changes.duplicates += [f"{section}/{slug}" for slug in duplicates]
        for slug in sorted(new_rows.keys() - old_rows.keys()):
            changes.new.append(f"{section}/{slug}")
        for slug in sorted(old_rows.keys() - new_rows.keys()):
            changes.missing.append(f"{section}/{slug}")
        for slug in sorted(new_rows.keys() & old_rows.keys()):
            compare_record(f"{section}/{slug}", old_rows[slug], new_rows[slug], changes)

    download_notes = read_modification_metadata(download_path).notes
    for modification, weapon in sorted(download_notes.keys() | active_notes.keys()):
        old_text, new_text = active_notes.get((modification, weapon)), download_notes.get((modification, weapon))
        reference = f"weapon-modifications/{modification} on weapons/{weapon}: effect note"
        if old_text is None:
            changes.newly_supplied.append(reference)
        elif new_text is None:
            changes.note_changes.append(f"{reference} no longer supplied")
        elif old_text != new_text:
            changes.note_changes.append(f"{reference} changed from {old_text!r} to {new_text!r}")
    return changes


def review_items(report: MetaForgeImport) -> list[str]:
    """Problems that stop a refresh, because applying it would hide or overwrite information."""
    items = [f"Changed stored claim: {problem}" for problem in report.changed]
    items += [f"Imported claim no longer supplied: {notes}" for notes in sorted(report.notes_not_in_snapshot)]
    if report.rejected:
        items.append(f"{len(report.rejected)} provider records were rejected")
    return items


def copy_database(source_path: Path, copy_path: Path) -> None:
    # SQLite's backup copies a consistent state even while the backend is reading the file.
    with closing(open_connection(source_path)) as source, closing(sqlite3.connect(copy_path)) as copy:
        source.backup(copy)


def apply_download(
    download_path: Path, database_path: Path, result: RefreshResult, snapshot_path: Path | None = None,
) -> None:
    """Import new claims and, if snapshot_path is given, make the download the active snapshot.

    Nothing is changed if the refresh needs review. Otherwise the new claims
    and the snapshot replacement are applied together: the database stays
    exclusively locked from the first insert until both are done, and API
    requests read the snapshot inside a read transaction, so no request can
    see one without the other. If either step fails, both are undone.
    """
    with closing(open_connection(database_path)) as connection:
        check_database_is_valid(connection)
        report = plan_import(download_path, connection)
        result.rejected = report.rejected
        result.review = review_items(report)
        if result.review:
            return
        rows = {section: count for section, count in count_records(report.catalogue).items() if count}
        if rows:
            # Leaves the checked rows in an open EXCLUSIVE transaction.
            add_catalogue_records(connection, report.catalogue, commit=False)
        elif snapshot_path is not None:
            connection.execute("BEGIN EXCLUSIVE")
        try:
            if snapshot_path is not None:
                replace_snapshot(download_path, snapshot_path)
                result.snapshot_replaced = True
            connection.commit()
        except BaseException:
            try:
                if result.snapshot_replaced:
                    restore_previous_snapshot(snapshot_path)
                    result.snapshot_replaced = False
            finally:
                connection.rollback()
            raise
        if rows:
            result.rows_added = rows
            result.catalogue_updated = True


def previous_snapshot_path(snapshot_path: Path) -> Path:
    return snapshot_path.with_name(snapshot_path.stem + ".previous.json")


def replace_snapshot(download_path: Path, snapshot_path: Path) -> None:
    # The last working snapshot is kept beside the new one for recovery.
    previous_path = previous_snapshot_path(snapshot_path)
    if snapshot_path.is_file():
        shutil.copyfile(snapshot_path, previous_path)
    else:
        previous_path.unlink(missing_ok=True)
    # A rename on the same disk, so the snapshot is never seen half-written.
    os.replace(download_path, snapshot_path)


def restore_previous_snapshot(snapshot_path: Path) -> None:
    previous_path = previous_snapshot_path(snapshot_path)
    if previous_path.is_file():
        restored = snapshot_path.with_name(snapshot_path.name + ".restore")
        shutil.copyfile(previous_path, restored)
        os.replace(restored, snapshot_path)
    else:
        snapshot_path.unlink(missing_ok=True)


def write_report(path: Path, result: RefreshResult, when: datetime) -> None:
    lines = [f"MetaForge refresh report, {format_time(when)}", *summary_lines(result), ""]
    lines += detail_lines(result, limit=None)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def refresh_snapshot(
    *, database_path: Path, snapshot_path: Path, force: bool = False, dry_run: bool = False,
    now: datetime | None = None,
) -> RefreshResult:
    """Check MetaForge once if allowed, and apply or report what changed."""
    now = now or datetime.now(timezone.utc)
    state_path = snapshot_path.with_name(STATE_FILE_NAME)
    with refresh_lock(snapshot_path.with_name(LOCK_FILE_NAME)) as acquired:
        # Read inside the lock, so a refresh that has just finished elsewhere is seen.
        state = read_state(state_path)
        result = RefreshResult(outcome="", dry_run=dry_run)
        result.last_successful_check = read_time(state, "last_successful_check")
        result.next_automatic_check = next_check_time(state, force=False)
        if not acquired:
            result.outcome = "Skipped: another MetaForge refresh is already running."
            return result

        allowed_from = next_check_time(state, force=force or dry_run)
        if allowed_from is not None and now < allowed_from:
            result.outcome = f"Skipped: no request is due until {format_time(allowed_from)}."
            return result

        try:
            run_check(database_path, snapshot_path, dry_run, now, result)
        except RefreshFailed as error:
            result.succeeded = False
            result.outcome = f"Failed: {error} The existing snapshot and catalogue are still in use."
            if isinstance(error, RateLimited) and error.retry_not_before:
                state["retry_not_before"] = error.retry_not_before.isoformat()
            if not dry_run:
                state["last_failed_check"] = now.isoformat()
                state["last_error"] = str(error)
            if dry_run and not isinstance(error, RateLimited):
                return result
        else:
            if dry_run:
                return result
            state["last_successful_check"] = now.isoformat()
            state["last_outcome"] = result.outcome
            state.pop("last_error", None)
            state.pop("retry_not_before", None)
        write_state(state_path, state)
        result.last_successful_check = read_time(state, "last_successful_check")
        result.next_automatic_check = next_check_time(state, force=False)
        if result.report_path:
            write_report(result.report_path, result, now)
        return result


def run_check(database_path: Path, snapshot_path: Path, dry_run: bool, now: datetime, result: RefreshResult) -> None:
    # Created beside the snapshot, so the final replacement is a same-disk rename.
    with TemporaryDirectory(prefix="metaforge-refresh-", dir=snapshot_path.parent) as directory:
        download_path = Path(directory) / "download.json"
        download_snapshot(download_path, now)
        result.downloaded = True
        try:
            read_snapshot(download_path)
        except SnapshotError as error:
            raise RefreshFailed(f"The download is not a usable MetaForge snapshot. {error}") from error

        if snapshot_path.is_file() and filecmp.cmp(download_path, snapshot_path, shallow=False):
            result.outcome = "MetaForge data is unchanged; the existing snapshot and catalogue were kept."
            return

        result.content_changed = True
        result.changes = compare_snapshots(snapshot_path, download_path)
        try:
            if dry_run:
                database_copy = Path(directory) / "catalogue-copy.db"
                copy_database(database_path, database_copy)
                apply_download(download_path, database_copy, result)
            else:
                apply_download(download_path, database_path, result, snapshot_path)
        except (CatalogueLoadError, SnapshotError, OSError, sqlite3.Error) as error:
            raise RefreshFailed(f"The catalogue could not be updated, so nothing was changed. {error}") from error

        if dry_run:
            result.outcome = ("Dry run: the refresh would be held for manual review." if result.review
                              else "Dry run: the refresh could be applied.")
            # Nothing done in the copy counts as a real change.
            result.catalogue_updated = False
            return

        report_path = snapshot_path.with_name(REPORT_FILE_NAME)
        if result.review:
            pending_path = snapshot_path.with_name(snapshot_path.stem + ".pending.json")
            shutil.copyfile(download_path, pending_path)
            result.outcome = (f"Held for manual review; the existing snapshot and catalogue were kept. "
                              f"The download was saved to {pending_path}.")
        else:
            result.outcome = "Applied the updated MetaForge snapshot."
        # Written once the check is recorded, so the report shows the new check times.
        result.report_path = report_path


def summary_lines(result: RefreshResult) -> list[str]:
    lines = [
        f"MetaForge refresh: {result.outcome}",
        f"  Last successful check: {format_time(result.last_successful_check)}",
        f"  Next eligible automatic check: {format_time(result.next_automatic_check) if result.next_automatic_check else 'now'}",
        f"  New snapshot retrieved: {'yes' if result.content_changed else 'no'}",
    ]
    if result.changes is not None:
        changes = result.changes
        lines.append(f"  Records: {len(changes.new)} new, {len(changes.changed)} changed, "
                     f"{len(changes.missing)} missing, {len(result.rejected)} rejected")
    if result.dry_run:
        proposed = sum(result.rows_added.values())
        lines.append(f"  Catalogue rows that would be added: {proposed}")
    else:
        added = sum(result.rows_added.values())
        lines.append(f"  Catalogue updated: {'yes, ' + str(added) + ' rows added' if result.catalogue_updated else 'no'}")
    lines.append(f"  Changes requiring manual review: {len(result.review) or 'none'}")
    if result.report_path:
        lines.append(f"  Full report: {result.report_path}")
    return lines


def detail_lines(result: RefreshResult, limit: int | None) -> list[str]:
    def section(title: str, items: list[str]) -> list[str]:
        if not items:
            return []
        shown = items if limit is None else items[:limit]
        lines = [f"{title} ({len(items)}):", *(f"  {item}" for item in shown)]
        if len(shown) < len(items):
            lines.append(f"  ... and {len(items) - len(shown)} more")
        return lines

    lines = section("Changes requiring manual review", result.review)
    lines += section("Rejected records", result.rejected)
    lines += section("Catalogue rows added", [f"{name}: {count}" for name, count in result.rows_added.items()])
    if result.changes is not None:
        changes = result.changes
        lines += section("New records", changes.new)
        lines += section("Changed records", [f"{ref}: {', '.join(fields)}" for ref, fields in changes.changed.items()])
        lines += section("Missing records", changes.missing)
        lines += section("Duplicate identifiers", changes.duplicates)
        lines += section("Category changes", changes.category_changes)
        lines += section("Previously unavailable information now supplied", changes.newly_supplied)
        lines += section("Effect note changes", changes.note_changes)
    return lines


def run_automatic_refresh(database_path: Path, snapshot_path: Path) -> None:
    """Run the due-only check, logging the summary. Never raises, so the backend keeps serving."""
    # Uvicorn configures this logger, so the summary appears in its terminal.
    server_logger = logging.getLogger("uvicorn.error")
    try:
        result = refresh_snapshot(database_path=database_path, snapshot_path=snapshot_path)
    except Exception:
        server_logger.exception("MetaForge refresh failed unexpectedly; existing data is still in use.")
        return
    log = server_logger.info if result.succeeded else server_logger.warning
    for line in summary_lines(result):
        log(line)


def start_automatic_refresh(database_path: Path, snapshot_path: Path) -> threading.Thread | None:
    # Lets a development or preview server start without touching MetaForge or the provider cache.
    if os.environ.get("METAFORGE_AUTO_REFRESH", "").strip().lower() == "off":
        logging.getLogger("uvicorn.error").info("MetaForge refresh: automatic check switched off "
                                                "(METAFORGE_AUTO_REFRESH=off).")
        return None
    # A background thread, so the API answers requests while MetaForge is contacted.
    thread = threading.Thread(
        target=run_automatic_refresh, args=(database_path, snapshot_path), name="metaforge-refresh", daemon=True,
    )
    thread.start()
    return thread


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check MetaForge for an updated GTA 6 snapshot.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="check now instead of waiting for the 24-hour interval")
    mode.add_argument("--dry-run", action="store_true",
                      help="download and report changes without replacing the snapshot or changing the catalogue")
    parser.add_argument("--database", type=Path, default=get_database_path(),
                        help="catalogue database (default: CATALOGUE_DATABASE_PATH or backend/catalogue.db)")
    parser.add_argument("--snapshot", type=Path, default=None,
                        help="active snapshot (default: METAFORGE_SNAPSHOT_PATH or provider-cache\\metaforge-gta6.json)")
    options = parser.parse_args(arguments)

    result = refresh_snapshot(
        database_path=options.database, snapshot_path=options.snapshot or get_snapshot_path(),
        force=options.force, dry_run=options.dry_run,
    )
    for line in summary_lines(result):
        print(line)
    if options.dry_run:
        for line in detail_lines(result, limit=TERMINAL_LIST_LIMIT):
            print(line)
    if not result.succeeded:
        return 1
    return 2 if result.review else 0


if __name__ == "__main__":
    sys.exit(main())
