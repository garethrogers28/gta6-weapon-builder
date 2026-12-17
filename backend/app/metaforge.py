"""Validate a local MetaForge snapshot, and import it as community-sourced claims.

Run from the backend directory:

    .\\.venv\\Scripts\\python.exe -m app.metaforge --dry-run path\\to\\snapshot.json
    .\\.venv\\Scripts\\python.exe -m app.metaforge --import --database path\\to\\catalogue.db path\\to\\snapshot.json

Every claim gets its own unreviewed community_source evidence record. Nothing
is marked as verified. The import is add-only and runs in one transaction
through app.db.load_catalogue. Each claim is identified by its exact evidence
notes, such as "MetaForge weapons/pistol: provider weapon name", so a claim
imported before is reused rather than added again. If the snapshot reports a
different value for a claim already imported, nothing is imported, because
there is no approved workflow for replacing a stored claim.
"""

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, TypeVar

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from app.db.connection import open_connection
from app.db.initialise import DatabaseInitialisationError, initialise_database
from app.db.load_catalogue import (
    CatalogueLoadError,
    add_catalogue_records,
    check_database_is_valid,
    count_records,
    describe_location,
)
from app.schemas.catalogue_file import (
    Attachment,
    AttachmentCompatibility,
    AttachmentSet,
    BaseRating,
    CatalogueFile,
    Category,
    Evidence,
    StatDefinition,
    Weapon,
    WeaponCategory,
    WeaponName,
)

SOURCE_URL = "https://metaforge.app/api/gta-6/database"
BASE_GUN_CATEGORIES = {
    "Assault Rifles", "Machine Guns", "Pistols", "Revolvers", "Shotguns",
    "Small Game Rifles", "Sniper Rifles", "Submachine Guns", "Tactical Rifles",
}
EXCLUDED_WEAPON_CATEGORIES = {"Melee Weapons", "Explosives", "Launchers"}
COSMETIC_CATEGORIES = {"Colors", "Wraps", "Palettes"}

# Labels for the provider's rating fields, in the provider's order. MetaForge
# supplies field names, not in-game labels, so these are formatted from the
# field names. The evidence notes record this.
STAT_LABELS = {
    "damage": "Damage",
    "accuracy": "Accuracy",
    "handling": "Handling",
    "range": "Range",
    "magazine": "Magazine",
    "fire_rate": "Fire rate",
}

APPEARANCE_CLAIM = "listed in the provider's game catalogue"
BASE_WEAPON_CLAIM = "provider reports is_unique_variant=false"
COMPATIBLE_CLAIM = "provider lists the weapon under compatible_weapons and reports included=false"
MODIFICATION_NAME_CLAIM = "provider modification name"

# How to read back an imported fact from the evidence that supports it. The
# first column is the fact's id; the rest are compared with the snapshot.
FACT_QUERIES = {
    "weapons": "SELECT id FROM weapons WHERE appearance_evidence_id = ?",
    "weapon base status": "SELECT id FROM weapons WHERE base_weapon_evidence_id = ?",
    "weapon_names": "SELECT id, weapon_id, name FROM weapon_names WHERE evidence_id = ?",
    "categories": "SELECT id, name FROM categories WHERE evidence_id = ?",
    "weapon_categories": "SELECT id, weapon_id, category_id FROM weapon_categories WHERE evidence_id = ?",
    "stat_definitions": "SELECT id, display_name FROM stat_definitions WHERE evidence_id = ?",
    "base_ratings": """
        SELECT id, weapon_id, stat_id, presentation, display_value, numeric_value, scale_id
        FROM base_ratings WHERE evidence_id = ?
    """,
    "attachments": "SELECT id, name FROM attachments WHERE evidence_id = ?",
    "attachment_compatibility": """
        SELECT attachment_compatibility.id, attachment_sets.weapon_id,
               (SELECT group_concat(attachment_id) FROM attachment_set_members
                WHERE attachment_set_id = attachment_sets.id),
               attachment_compatibility.finding
        FROM attachment_compatibility
        JOIN attachment_sets ON attachment_sets.id = attachment_compatibility.attachment_set_id
        WHERE attachment_compatibility.evidence_id = ?
    """,
}
ID_TABLES = [
    "evidence", "weapons", "weapon_names", "categories", "weapon_categories",
    "stat_definitions", "base_ratings", "attachments", "attachment_sets", "attachment_compatibility",
]

Text = Annotated[str, StringConstraints(pattern=r"\S")]
Slug = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]


class ProviderModel(BaseModel):
    # Keep unfamiliar fields so the report can name them instead of silently dropping them.
    model_config = ConfigDict(strict=True, extra="allow")


class Snapshot(ProviderModel):
    weapons: list[object]
    modifications: list[object] = Field(alias="weapon-modifications")


class WeaponReference(ProviderModel):
    slug: Slug
    name: Text
    tab: Text


class ProviderRecord(WeaponReference):
    subcategory: Text


class ProviderRatings(ProviderModel):
    damage: int | Decimal | None
    accuracy: int | Decimal | None
    handling: int | Decimal | None
    range: int | Decimal | None
    magazine: int | Decimal | None
    fire_rate: int | Decimal | None


class ProviderWeapon(ProviderRecord):
    is_unique_variant: bool
    stats: ProviderRatings
    icon: Text | None = None


class WeaponPrice(ProviderModel):
    weapon: Text
    included: bool
    price: int | None = None
    effect: Text | None = None


class ProviderModification(ProviderRecord):
    compatible_weapons: list[WeaponReference]
    weapon_prices: list[WeaponPrice] | None = None


class SnapshotError(Exception):
    """The snapshot could not be read or was not a MetaForge database response."""


class ImportRefused(Exception):
    """The import was refused before anything was written."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        problem_list = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"Nothing was imported and the database was not changed:\n{problem_list}")


@dataclass
class MetaForgeImport:
    """The records staged from one snapshot for one target database, and what was found."""

    # Read before anything is written, to find claims imported before. Not
    # part of the report, so two reports can be compared.
    connection: sqlite3.Connection = field(compare=False, repr=False)
    catalogue: CatalogueFile = field(default_factory=CatalogueFile)
    counts: Counter[str] = field(default_factory=Counter)
    missing: Counter[str] = field(default_factory=Counter)
    unsupported: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    rejected: list[str] = field(default_factory=list)
    manual_review: list[str] = field(default_factory=list)
    # Stored claims that the snapshot now contradicts. Any entry refuses the import.
    changed: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    imported_notes: dict[str, int] = field(default_factory=dict)
    notes_not_in_snapshot: set[str] = field(default_factory=set)
    largest_ids: dict[str, int] = field(default_factory=dict)
    other_weapon_names: set[str] = field(default_factory=set)

    def read_target_database(self) -> None:
        for table in ID_TABLES:
            self.largest_ids[table] = self.connection.execute(f"SELECT coalesce(max(id), 0) FROM {table}").fetchone()[0]

        rows = self.connection.execute(
            "SELECT id, notes FROM evidence WHERE source_url = ? AND notes LIKE 'MetaForge %'", (SOURCE_URL,)
        )
        for evidence_id, notes in rows.fetchall():
            if notes in self.imported_notes:
                self.changed.append(f"{notes}: more than one evidence record has these notes")
            self.imported_notes[notes] = evidence_id
        self.notes_not_in_snapshot = set(self.imported_notes)

        rows = self.connection.execute(
            """
            SELECT weapon_names.name FROM weapon_names
            JOIN evidence ON evidence.id = weapon_names.evidence_id
            WHERE evidence.source_url <> ?
            """,
            (SOURCE_URL,),
        )
        self.other_weapon_names = {name for (name,) in rows.fetchall()}

    def new_id(self, table: str) -> int:
        self.largest_ids[table] += 1
        return self.largest_ids[table]

    def report_extra_fields(self, location: str, record: ProviderModel) -> None:
        if record.model_extra:
            self.unsupported[location].update(record.model_extra)

    def evidence(self, notes: str) -> int:
        evidence_id = self.new_id("evidence")
        self.catalogue.evidence.append(Evidence(
            id=evidence_id, source_name="MetaForge", source_url=SOURCE_URL,
            source_type="community_source", version_scope="unknown", platform_scope="unknown",
            notes=notes,
        ))
        return evidence_id

    def find_imported(self, table: str, notes: str, expected: tuple) -> int | None:
        """Return the id of the fact imported before with these notes, or None if there is none.

        The stored values are compared with the snapshot. A difference is
        recorded in changed, so the import is refused.
        """
        evidence_id = self.imported_notes.get(notes)
        if evidence_id is None:
            return None

        self.notes_not_in_snapshot.discard(notes)
        self.counts[f"already imported: {table}"] += 1
        row = self.connection.execute(FACT_QUERIES[table], (evidence_id,)).fetchone()
        if row is None:
            self.changed.append(f"{notes}: evidence {evidence_id} exists but supports no {table} record")
            return 0
        if tuple(row[1:]) != expected:
            self.changed.append(f"{notes}: database has {tuple(row[1:])!r}, snapshot has {expected!r}")
        return row[0]


def claim_notes(reference: str, claim: str) -> str:
    return f"MetaForge {reference}: {claim}"


def weapon_slug(notes: str | None) -> str | None:
    """Return the slug from an imported weapon's appearance claim notes."""
    prefix, suffix = "MetaForge weapons/", f": {APPEARANCE_CLAIM}"
    if notes is None or not notes.startswith(prefix) or not notes.endswith(suffix):
        return None
    slug = notes.removeprefix(prefix).removesuffix(suffix)
    return slug if slug and "/" not in slug and ":" not in slug else None


def modification_slug(notes: str | None) -> str | None:
    if notes is None or not notes.startswith("MetaForge weapon-modifications/"):
        return None
    slug, _, claim = notes.removeprefix("MetaForge weapon-modifications/").partition(": ")
    return slug if slug and claim == MODIFICATION_NAME_CLAIM else None


def describe_errors(error: ValidationError) -> str:
    return "; ".join(
        f"{describe_location(problem['loc'])}: {problem['msg']}"
        for problem in error.errors(include_input=False, include_url=False)
    )


def unique_json_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def reject_nonfinite(value: str) -> None:
    raise ValueError(f"{value} is not a finite JSON number")


def read_snapshot(path: Path) -> Snapshot:
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8-sig"), parse_float=Decimal,
            object_pairs_hook=unique_json_object, parse_constant=reject_nonfinite,
        )
    except (OSError, ValueError, InvalidOperation) as error:
        raise SnapshotError(f"Could not read the snapshot at {path}: {error}") from error

    try:
        return Snapshot.model_validate(payload)
    except ValidationError as error:
        raise SnapshotError(f"Unexpected snapshot structure: {describe_errors(error)}") from error


Record = TypeVar("Record", bound=ProviderRecord)


def validate_rows(
    rows: list[object], model: type[Record], section: str, report: MetaForgeImport,
) -> dict[str, Record]:
    slugs = Counter(row["slug"] for row in rows if isinstance(row, dict) and isinstance(row.get("slug"), str))
    report.counts[f"{section} source records"] = len(rows)
    report.counts[f"{section} duplicate slug groups"] = sum(count > 1 for count in slugs.values())
    valid = {}
    for index, row in enumerate(rows):
        location = f"{section}[{index}]"
        try:
            record = model.model_validate(row)
        except ValidationError as error:
            report.rejected.append(f"{location}: {describe_errors(error)}")
            continue
        if slugs[record.slug] > 1:
            report.rejected.append(f"{location}: duplicate slug {record.slug!r}; no copy was accepted")
            continue
        report.report_extra_fields(section, record)
        valid[record.slug] = record
    return valid


@dataclass(frozen=True)
class ModificationMetadata:
    """Display-only MetaForge claims read from the local snapshot, never stored in the database."""

    # Modification slug -> provider category.
    categories: dict[str, str]
    # (modification slug, weapon slug) -> the provider's effect text for that
    # weapon, exactly as supplied. Never stored; numerical parts are read only
    # for labelled community estimates (see parse_note_changes).
    notes: dict[tuple[str, str], str]


def read_modification_categories(path: Path) -> dict[str, str]:
    return read_modification_metadata(path).categories


def read_modification_metadata(path: Path) -> ModificationMetadata:
    """Read category and per-weapon note claims by slug.

    Duplicate slugs never establish anything. Notes come only from the
    weapon-specific weapon_prices rows, never from the top-level effect or
    generated descriptions, and are never copied to another weapon.
    """
    rows_by_slug = defaultdict(list)
    for row in read_snapshot(path).modifications:
        if isinstance(row, dict) and isinstance(row.get("slug"), str) and row["slug"]:
            rows_by_slug[row["slug"]].append(row)

    categories = {}
    notes = {}
    for slug, rows in rows_by_slug.items():
        if len(rows) > 1:
            continue
        [row] = rows
        for weapon_slug, text in read_weapon_notes(row).items():
            notes[(slug, weapon_slug)] = text
        category = row.get("subcategory")
        if (isinstance(category, str) and category and category == category.strip()
                and category not in COSMETIC_CATEGORIES and category != "Other"):
            categories[slug] = category
    return ModificationMetadata(categories=categories, notes=notes)


def read_weapon_notes(row: dict) -> dict[str, str]:
    """Return weapon slug -> effect text for one modification's optional links.

    weapon_prices names its weapon only by display name, so each name is
    matched to the slug in the same record's compatible_weapons. A name that
    is repeated in either list is ambiguous, and gets no note.
    """
    links = row.get("compatible_weapons")
    prices = row.get("weapon_prices")
    if not isinstance(links, list) or not isinstance(prices, list):
        return {}

    slugs_by_name = defaultdict(set)
    for link in links:
        if isinstance(link, dict) and isinstance(link.get("name"), str) and isinstance(link.get("slug"), str):
            slugs_by_name[link["name"]].add(link["slug"])
    names = Counter(link.get("name") for link in links if isinstance(link, dict))
    price_names = Counter(price.get("weapon") for price in prices if isinstance(price, dict))

    notes = {}
    for price in prices:
        if not isinstance(price, dict):
            continue
        name = price.get("weapon")
        text = price.get("effect")
        if price.get("included") is not False or not isinstance(text, str) or not text.strip():
            continue
        if names[name] != 1 or price_names[name] != 1 or len(slugs_by_name[name]) != 1:
            continue
        [weapon_slug] = slugs_by_name[name]
        notes[weapon_slug] = text
    return notes


# Labels MetaForge uses for numerical changes in effect notes, mapped to its
# rating fields. Any other label makes the whole note unusable for estimates.
NOTE_CHANGE_LABELS = {
    "Damage": "damage",
    "Accuracy": "accuracy",
    "Handling": "handling",
    "Range": "range",
    "Mag Size": "magazine",
}
NOTE_CHANGE = re.compile(r"([+-][0-9]+(?:\.[0-9]+)?) (.+)")


def parse_note_changes(text: str) -> dict[str, str] | None:
    """Return rating field -> signed change, for example {"handling": "+0.4"}.

    The note's original text is never altered. Plain-language parts such as
    "Toggle view while aiming." carry no numbers and are skipped. Returns None
    when the note has no numerical change at all, or when a part looks
    numerical but cannot be read safely: an unknown label, a malformed number
    or the same field twice. None means the effect is unknown, never zero.
    """
    changes = {}
    for part in text.split(", "):
        match = NOTE_CHANGE.fullmatch(part.strip())
        if match is None:
            # A digit anywhere else could be a numerical effect in another form.
            if re.search(r"[0-9]", part):
                return None
            continue
        number, label = match.groups()
        field = NOTE_CHANGE_LABELS.get(label)
        if field is None or field in changes:
            return None
        changes[field] = number
    return changes or None


def format_provider_number(value: int | Decimal) -> str:
    # "f" keeps the provider's digits without an exponent, so 5.8 stays "5.8".
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def stage_stat_definitions(report: MetaForgeImport) -> dict[str, int]:
    """Return the stat id for each provider rating field.

    A stat imported before is reused. Otherwise an existing stat with exactly
    the same label is reused, so a verified rating for that stat takes
    precedence over the community rating.
    """
    stat_ids = {}
    for key, label in STAT_LABELS.items():
        notes = claim_notes(f"stats/{key}", f"provider rating field {key!r}, labelled {label!r} from the field name")
        stat_id = report.find_imported("stat_definitions", notes, (label,))
        if stat_id is None:
            matching_ids = [
                stat_id for (stat_id,) in report.connection.execute(
                    "SELECT id FROM stat_definitions WHERE display_name = ? ORDER BY id", (label,)
                ).fetchall()
            ]
            if len(matching_ids) > 1:
                report.changed.append(f"stat label {label!r} is used by several stats {matching_ids}; cannot choose one")
                continue
            if matching_ids:
                stat_id = matching_ids[0]
                report.counts["existing stats reused by label"] += 1
            else:
                stat_id = report.new_id("stat_definitions")
                report.catalogue.stat_definitions.append(StatDefinition(
                    id=stat_id, display_name=label, evidence_id=report.evidence(notes),
                ))
        stat_ids[key] = stat_id
    return stat_ids


def stage_category(name: str, report: MetaForgeImport, category_ids: dict[str, int]) -> int:
    """Return the category id for a provider classification, reusing one with the same name."""
    if name in category_ids:
        return category_ids[name]

    notes = claim_notes(f"subcategories/{name}", "provider classification label")
    report.notes_not_in_snapshot.discard(notes)
    row = report.connection.execute("SELECT id FROM categories WHERE name = ?", (name,)).fetchone()
    if row is not None:
        category_id = row[0]
        report.counts["already imported or existing: categories"] += 1
    else:
        category_id = report.new_id("categories")
        report.catalogue.categories.append(Category(id=category_id, name=name, evidence_id=report.evidence(notes)))
    category_ids[name] = category_id
    return category_id


def stage_weapon_admission(slug: str, weapon: ProviderWeapon, report: MetaForgeImport) -> int | None:
    reference = f"weapons/{slug}"
    appearance_notes = claim_notes(reference, APPEARANCE_CLAIM)
    base_weapon_notes = claim_notes(reference, BASE_WEAPON_CLAIM)
    appearance_weapon_id = report.find_imported("weapons", appearance_notes, ())
    base_weapon_id = report.find_imported("weapon base status", base_weapon_notes, ())

    if appearance_weapon_id is None and base_weapon_id is None:
        weapon_id = report.new_id("weapons")
        report.catalogue.weapons.append(Weapon(
            id=weapon_id,
            appearance_evidence_id=report.evidence(appearance_notes),
            base_weapon_evidence_id=report.evidence(base_weapon_notes),
        ))
        if weapon.name in report.other_weapon_names:
            report.warnings.append(
                f"{reference}: name {weapon.name!r} matches a weapon from another source; "
                "both are kept, as names alone do not prove they are the same weapon"
            )
        return weapon_id

    if appearance_weapon_id != base_weapon_id:
        report.changed.append(f"{reference}: its two admission claims do not belong to the same imported weapon")
        return None
    return appearance_weapon_id


def stage_weapons(weapons: dict[str, ProviderWeapon], report: MetaForgeImport) -> dict[str, int]:
    catalogue = report.catalogue
    stat_ids = stage_stat_definitions(report)
    weapon_ids = {}
    category_ids = {}
    for slug, weapon in sorted(weapons.items()):
        if weapon.is_unique_variant or weapon.subcategory in EXCLUDED_WEAPON_CATEGORIES:
            report.counts["out-of-scope weapons"] += 1
            continue
        if weapon.subcategory not in BASE_GUN_CATEGORIES:
            report.rejected.append(f"weapons/{slug}: unexpected base gun subcategory {weapon.subcategory!r}")
            continue

        weapon_id = stage_weapon_admission(slug, weapon, report)
        if weapon_id is None:
            continue
        weapon_ids[slug] = weapon_id
        reference = f"weapons/{slug}"

        notes = claim_notes(reference, "provider weapon name")
        if report.find_imported("weapon_names", notes, (weapon_id, weapon.name)) is None:
            catalogue.weapon_names.append(WeaponName(
                id=report.new_id("weapon_names"), weapon_id=weapon_id, name=weapon.name,
                evidence_id=report.evidence(notes),
            ))

        category_id = stage_category(weapon.subcategory, report, category_ids)
        notes = claim_notes(reference, "provider subcategory assignment")
        if report.find_imported("weapon_categories", notes, (weapon_id, category_id)) is None:
            catalogue.weapon_categories.append(WeaponCategory(
                id=report.new_id("weapon_categories"), weapon_id=weapon_id, category_id=category_id,
                evidence_id=report.evidence(notes),
            ))

        report.report_extra_fields("weapons.stats", weapon.stats)
        for key in ProviderRatings.model_fields:
            value = getattr(weapon.stats, key)
            if value is None:
                # Left without a rating, so it shows as "Data unavailable".
                report.missing[f"weapons.stats.{key}"] += 1
                continue
            report.counts["provider rating values"] += 1
            if key not in stat_ids:
                continue
            text = format_provider_number(value)
            notes = claim_notes(reference, f"provider stats.{key}")
            expected = (weapon_id, stat_ids[key], "value", text, text, None)
            if report.find_imported("base_ratings", notes, expected) is None:
                catalogue.base_ratings.append(BaseRating(
                    id=report.new_id("base_ratings"), weapon_id=weapon_id, stat_id=stat_ids[key],
                    presentation="value", display_value=text, numeric_value=text,
                    evidence_id=report.evidence(notes),
                ))

        if weapon.icon is None:
            report.missing["weapons.icon"] += 1
        else:
            report.counts["weapon icon references withheld"] += 1
    return weapon_ids


def check_links(
    modification: ProviderModification, weapons: dict[str, ProviderWeapon], report: MetaForgeImport,
) -> dict[str, WeaponPrice] | None:
    location = f"weapon-modifications/{modification.slug}"
    problems = []
    seen = set()
    for link in modification.compatible_weapons:
        report.report_extra_fields("weapon-modifications.compatible_weapons", link)
        weapon = weapons.get(link.slug)
        if link.slug in seen:
            problems.append(f"duplicate compatible weapon {link.slug!r}")
        if weapon is None or (weapon.name, weapon.tab) != (link.name, link.tab):
            problems.append(f"compatible weapon {link.slug!r} is missing, rejected or does not match name/tab")
        seen.add(link.slug)

    prices = {}
    if modification.weapon_prices is not None:
        for price in modification.weapon_prices:
            report.report_extra_fields("weapon-modifications.weapon_prices", price)
            if price.weapon in prices:
                problems.append(f"duplicate weapon_prices row for {price.weapon!r}")
            prices[price.weapon] = price
    if modification.subcategory not in COSMETIC_CATEGORIES:
        names = Counter(link.name for link in modification.compatible_weapons)
        if modification.weapon_prices is None or names != Counter(prices.keys()):
            problems.append("expected exactly one weapon_prices row per compatible weapon name")

    if problems:
        report.rejected.append(f"{location}: {'; '.join(problems)}")
        return None
    return prices


def find_single_attachment_set(connection: sqlite3.Connection, weapon_id: int, attachment_id: int) -> int | None:
    """Return the weapon's existing set containing only this attachment, so it is never duplicated."""
    row = connection.execute(
        """
        SELECT attachment_sets.id
        FROM attachment_sets
        JOIN attachment_set_members ON attachment_set_members.attachment_set_id = attachment_sets.id
        WHERE attachment_sets.weapon_id = ?
        GROUP BY attachment_sets.id
        HAVING count(*) = 1 AND min(attachment_set_members.attachment_id) = ?
        """,
        (weapon_id, attachment_id),
    ).fetchone()
    return row[0] if row else None


def stage_attachment(slug: str, name: str, report: MetaForgeImport) -> int:
    notes = claim_notes(f"weapon-modifications/{slug}", MODIFICATION_NAME_CLAIM)
    attachment_id = report.find_imported("attachments", notes, (name,))
    if attachment_id is None:
        attachment_id = report.new_id("attachments")
        report.catalogue.attachments.append(Attachment(id=attachment_id, name=name, evidence_id=report.evidence(notes)))
    return attachment_id


def stage_compatibility(
    modification_slug: str, weapon_slug: str, weapon_id: int, attachment_id: int, report: MetaForgeImport,
) -> None:
    notes = claim_notes(f"weapon-modifications/{modification_slug} -> weapons/{weapon_slug}", COMPATIBLE_CLAIM)
    expected = (weapon_id, str(attachment_id), "compatible")
    if report.find_imported("attachment_compatibility", notes, expected) is not None:
        return

    set_id = find_single_attachment_set(report.connection, weapon_id, attachment_id)
    if set_id is None:
        set_id = report.new_id("attachment_sets")
        report.catalogue.attachment_sets.append(AttachmentSet(id=set_id, weapon_id=weapon_id, attachment_ids=[attachment_id]))
    report.catalogue.attachment_compatibility.append(AttachmentCompatibility(
        id=report.new_id("attachment_compatibility"), attachment_set_id=set_id, finding="compatible",
        evidence_id=report.evidence(notes),
    ))


def stage_modifications(
    modifications: dict[str, ProviderModification], weapons: dict[str, ProviderWeapon],
    weapon_ids: dict[str, int], report: MetaForgeImport,
) -> None:
    for slug, modification in sorted(modifications.items()):
        prices = check_links(modification, weapons, report)
        if prices is None:
            continue
        if modification.subcategory in COSMETIC_CATEGORIES:
            report.counts["cosmetic modifications excluded"] += 1
            continue
        links = [link for link in modification.compatible_weapons if link.slug in weapon_ids]
        if not links:
            report.counts["modifications without an eligible gun"] += 1
            continue
        report.counts["modifications linked to base gun candidates"] += 1
        attachment_id = None
        for link in sorted(links, key=lambda link: link.slug):
            price = prices[link.name]
            if price.included:
                report.counts["included part links excluded"] += 1
                continue
            report.counts["provider optional links"] += 1
            if price.effect is None:
                report.missing["optional link effect text"] += 1
            else:
                report.counts["provider per-weapon effect texts withheld"] += 1
            if price.price is None:
                report.missing["optional link price"] += 1
            if modification.subcategory == "Other":
                report.manual_review.append(f"{slug} on {link.slug}")
                continue
            if attachment_id is None:
                attachment_id = stage_attachment(slug, modification.name, report)
            stage_compatibility(slug, link.slug, weapon_ids[link.slug], attachment_id, report)


def plan_import(path: Path, connection: sqlite3.Connection) -> MetaForgeImport:
    """Validate the snapshot and stage the records it would add to this database. Nothing is written."""
    snapshot = read_snapshot(path)
    report = MetaForgeImport(connection=connection)
    report.read_target_database()
    report.report_extra_fields("top level", snapshot)
    weapons = validate_rows(snapshot.weapons, ProviderWeapon, "weapons", report)
    modifications = validate_rows(snapshot.modifications, ProviderModification, "weapon-modifications", report)
    weapon_ids = stage_weapons(weapons, report)
    stage_modifications(modifications, weapons, weapon_ids, report)
    return report


def dry_run(path: Path) -> MetaForgeImport:
    """Stage and load the snapshot into a disposable database that is deleted afterwards."""
    # Use the same schema and transactional rules as a real import, with no path to the live database.
    with TemporaryDirectory(prefix="metaforge-dry-run-") as directory:
        database = Path(directory) / "catalogue.db"
        initialise_database(database)
        connection = open_connection(database)
        try:
            report = plan_import(path, connection)
            add_catalogue_records(connection, report.catalogue)
        finally:
            connection.close()
    return report


def import_snapshot(path: Path, database_path: Path) -> MetaForgeImport:
    """Add the snapshot's new community claims to an existing catalogue database, all or nothing."""
    connection = open_connection(database_path)
    try:
        check_database_is_valid(connection)
        report = plan_import(path, connection)
        problems = []
        if report.rejected:
            problems.append(f"{len(report.rejected)} provider records were rejected; run --dry-run to review them")
        problems += report.changed
        if problems:
            raise ImportRefused(problems)
        # A second writer between reading and writing is caught here: the
        # loader rejects an id already in use and rolls everything back.
        add_catalogue_records(connection, report.catalogue)
    finally:
        connection.close()
    return report


def print_report(report: MetaForgeImport) -> None:
    for label, count in sorted(report.counts.items()):
        print(f"  {label}: {count}")
    print("New rows (all claims unreviewed community evidence):")
    for section, count in count_records(report.catalogue).items():
        if count:
            print(f"  {section}: {count}")
    print(f"Rejected records: {len(report.rejected)}")
    for problem in report.rejected:
        print(f"  {problem}")
    print("Missing provider values (absent or null, never replaced; shown as Data unavailable):")
    for label, count in sorted(report.missing.items()):
        print(f"  {label}: {count}")
    print(f"Optional 'Other' links withheld for manual review: {len(report.manual_review)}")
    for link in report.manual_review:
        print(f"  {link}")
    print(f"Imported MetaForge claims not in this snapshot (left unchanged): {len(report.notes_not_in_snapshot)}")
    for warning in report.warnings:
        print(f"  Warning: {warning}")
    print("Unsupported or unused fields:")
    print("  Not imported: effect texts, icons/images, prices, descriptions, included parts and cosmetics.")
    for location, fields in sorted(report.unsupported.items()):
        print(f"  {location}: {', '.join(sorted(fields))}")
    print("Display: claims show as 'Community sourced - MetaForge' only when no verified claim applies.")
    print("Only matching documented community scales allow base comparisons; no attachment effects are inferred.")
    print("Version and platform remain unknown, so community claims are hidden when a version or platform is chosen.")


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate or import a local MetaForge GTA 6 snapshot.")
    parser.add_argument("snapshot", type=Path, help="path to the downloaded JSON")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="validate in disposable SQLite; nothing is imported")
    mode.add_argument("--import", dest="import_records", action="store_true", help="add new claims to --database")
    parser.add_argument("--database", type=Path, help="catalogue database to import into (required with --import)")
    options = parser.parse_args(arguments)
    if options.import_records and options.database is None:
        parser.error("--import requires --database, so the target is always chosen deliberately")
    if options.dry_run and options.database is not None:
        parser.error("--dry-run never opens a database; use --import with a copy to rehearse an import")

    action = "import" if options.import_records else "dry run"
    try:
        if options.import_records:
            report = import_snapshot(options.snapshot, options.database)
        else:
            report = dry_run(options.snapshot)
    except (SnapshotError, ImportRefused, CatalogueLoadError, DatabaseInitialisationError, OSError, sqlite3.Error) as error:
        print(f"MetaForge {action} failed: {error}", file=sys.stderr)
        return 1

    print(f"MetaForge {action}: {options.snapshot}")
    if options.import_records:
        print(f"Committed to {options.database} in one transaction.")
    else:
        print("Staged rows passed catalogue validation in disposable SQLite. The real database was not opened.")
    print_report(report)
    return 1 if report.rejected else 0


if __name__ == "__main__":
    sys.exit(main())
