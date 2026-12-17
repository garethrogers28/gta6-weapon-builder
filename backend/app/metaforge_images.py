"""Audit hosted image references without fetching images or changing the catalogue."""

import argparse
import re
import sqlite3
import sys
from collections import defaultdict
from contextlib import closing
from pathlib import Path

from app.metaforge import APPEARANCE_CLAIM, BASE_WEAPON_CLAIM, SOURCE_URL, SnapshotError, claim_notes, read_snapshot

IMAGE_ORIGIN = "https://static.metaforge.app/"
ICON_PATH = re.compile(r"gta-6/progress/weapons/([a-z0-9]+(?:-[a-z0-9]+)*)\.webp")


def audit_images(snapshot_path: Path, connection: sqlite3.Connection) -> tuple[list[tuple[int, str, str]], list[str]]:
    rows_by_slug = defaultdict(list)
    for row in read_snapshot(snapshot_path).weapons:
        if isinstance(row, dict) and isinstance(row.get("slug"), str):
            rows_by_slug[row["slug"]].append(row)

    references = []
    issues = []
    seen = set()
    prefix = "MetaForge weapons/"
    suffix = f": {APPEARANCE_CLAIM}"
    imported = connection.execute(
        """
        SELECT w.id, appearance.notes, base.notes, base.source_url, base.source_type
        FROM weapons AS w
        JOIN evidence AS appearance ON appearance.id = w.appearance_evidence_id
        JOIN evidence AS base ON base.id = w.base_weapon_evidence_id
        WHERE appearance.source_url = ? AND appearance.source_type = 'community_source'
          AND appearance.notes LIKE ?
        ORDER BY w.id
        """,
        (SOURCE_URL, f"{prefix}%{suffix}"),
    ).fetchall()
    for weapon_id, appearance_notes, base_notes, base_url, base_type in imported:
        slug = appearance_notes[len(prefix):-len(suffix)]
        if (base_url != SOURCE_URL or base_type != "community_source"
                or base_notes != claim_notes(f"weapons/{slug}", BASE_WEAPON_CLAIM)):
            issues.append(f"{weapon_id} {slug!r}: inconsistent imported weapon identity")
        elif slug in seen:
            issues.append(f"{weapon_id} {slug!r}: duplicate catalogue slug")
        else:
            seen.add(slug)
            matches = rows_by_slug[slug]
            if not matches:
                issues.append(f"{weapon_id} {slug!r}: missing snapshot record")
            elif len(matches) != 1:
                issues.append(f"{weapon_id} {slug!r}: duplicate snapshot slug")
            else:
                icon = matches[0].get("icon")
                if icon is None or icon == "":
                    issues.append(f"{weapon_id} {slug!r}: missing icon")
                    continue
                match = ICON_PATH.fullmatch(icon) if isinstance(icon, str) else None
                if match is None or match[1] != slug:
                    issues.append(f"{weapon_id} {slug!r}: invalid icon path or mismatched filename")
                    continue
                references.append((weapon_id, slug, f"{IMAGE_ORIGIN}{icon}"))
    if not imported:
        issues.append("No imported MetaForge weapons found.")
    return references, issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--database", type=Path, required=True, help="existing catalogue, opened read-only")
    args = parser.parse_args(argv)
    try:
        uri = f"{args.database.resolve().as_uri()}?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as connection:
            references, issues = audit_images(args.snapshot, connection)
    except (OSError, sqlite3.Error, SnapshotError) as error:
        print(f"Image audit failed: {error}", file=sys.stderr)
        return 1
    for weapon_id, slug, url in references:
        print(f"{weapon_id}\t{slug}\t{url}")
    print(f"{len(references)} valid references, {len(issues)} issues. No images fetched or cleared for display.")
    for issue in issues:
        print(issue, file=sys.stderr)
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
