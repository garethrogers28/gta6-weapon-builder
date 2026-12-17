# Loading catalogue data

Catalogue information is added to the database by loading JSON files. The rules behind each table are explained in [database-design.md](database-design.md).

## Loading command

Run from the `backend` directory:

```powershell
.\.venv\Scripts\python.exe -m app.db.load_catalogue path\to\file.json
```

- **Database:** loads into `backend\catalogue.db` by default. Add `--database path\to\other.db` to use another file. The database must already exist; create it with `python -m app.db.initialise`.
- **All or nothing:** every record in the file is added inside a single transaction. If any problem is found, every problem is listed, the transaction is rolled back and the database is left exactly as it was. Fix the file and run the command again.
- **Add only:** a file can only add new records. It cannot change or delete existing ones. The single exception is choosing a weapon's main image (see [Main image changes](#main-image-changes)).
- **Exit code:** `0` when the file was loaded, `1` when it was not.

## File format

A file is one JSON object. Each section is a list of new records for one table, and every section is optional. A section's fields are the table's column names, which are described in [database-design.md](database-design.md#table-reference).

```json
{
  "evidence": [],
  "game_versions": [],
  "platforms": [],
  "evidence_reviews": [],
  "weapons": [],
  "weapon_names": [],
  "categories": [],
  "weapon_categories": [],
  "stat_definitions": [],
  "rating_scales": [],
  "base_ratings": [],
  "attachments": [],
  "attachment_sets": [],
  "attachment_compatibility": [],
  "attachment_effects": [],
  "weapon_images": [],
  "main_image_changes": []
}
```

### General rules

- **Ids:** every record has an `id`, a whole number you choose. It must not already be used in that table. Choose the next unused numbers. An id already in the database is rejected, which is how existing records are protected from being overwritten.
- **References:** fields ending in `_id` refer to a record by its id. The record can be in the same file or already in the database. References are checked at the end of the load, so the order of records within a file does not matter.
- **Unknown fields:** a misspelt or unexpected field or section is rejected, not ignored.
- **Types are not converted:** a whole number must be written as a number (`1`, not `"1"`), and `true` or `false` must be written without quotes.
- **Optional fields:** a field that is left out is stored as empty (`NULL`). Leaving a field out never means zero, unchanged or verified.
- **Decimal numbers:** `numeric_value`, `final_numeric_value` and `change_value` are written as JSON text, such as `"12.50"`, so they are stored exactly as shown. Each must be a finite number, so `"NaN"` and `"Infinity"` are rejected.
- **Dates:** `date_checked` is written as `"YYYY-MM-DD"`, and it cannot be in the future.
- **Scopes:** every evidence record must state its `version_scope` and `platform_scope` (`specific`, `all` or `unknown`). Use `unknown` unless the source says otherwise.

### Example of the format

Every value below is a placeholder showing where information goes. None of it is GTA 6 information.

```json
{
  "evidence": [
    {
      "id": 1,
      "source_name": "<name of the source>",
      "source_url": "<link to the source>",
      "source_type": "community_source",
      "version_scope": "unknown",
      "platform_scope": "unknown",
      "notes": "<where in the source the fact appears>"
    },
    {
      "id": 2,
      "source_name": "<name of the source>",
      "source_url": "<link to the source>",
      "source_type": "community_source",
      "version_scope": "unknown",
      "platform_scope": "unknown"
    }
  ],
  "weapons": [
    { "id": 1, "appearance_evidence_id": 1, "base_weapon_evidence_id": 2 }
  ],
  "evidence_reviews": [
    {
      "id": 1,
      "evidence_id": 1,
      "review_status": "inconclusive",
      "date_checked": "<YYYY-MM-DD>",
      "notes": "<why the source did not confirm the fact>"
    }
  ]
}
```

### Attachment sets

An attachment set lists its attachments directly, and they are stored in `attachment_set_members`:

```json
{ "id": 1, "weapon_id": 1, "attachment_ids": [1, 2] }
```

- A set needs at least one attachment, and an attachment cannot appear twice in it.
- Two sets on the same weapon cannot contain exactly the same attachments.
- Attachments cannot be added to or removed from an existing set. A different combination is a new set.

### Main image changes

`main_image_changes` is the only section that changes existing rows. Each entry sets `is_main` on one existing or new weapon image, and nothing else:

```json
{
  "main_image_changes": [
    { "weapon_image_id": 2, "is_main": true },
    { "weapon_image_id": 1, "is_main": false }
  ]
}
```

- Entries that set `is_main` to `false` are processed first, so the main image can be moved in one file whatever order the entries are listed in.
- An image can appear only once in this section, and a weapon can still have only one main image.
- Marking an image as main does not make it displayable. See [Images](database-design.md#images).

## Checks made during a load

Before adding anything, the loader checks that the file has the right shape and types, and that the database matches `schema.sql`.

After adding the records, but before committing, it checks:

- **Schema constraints:** every `CHECK`, `UNIQUE` and foreign key constraint in `schema.sql`.
- **Evidence:** each evidence record supports exactly one fact across all tables, and every new evidence record supports a fact.
- **Labels:** a game version's evidence must not be scoped to a specific version, and a platform's evidence must not be scoped to a specific platform.
- **Attachment sets:** no two sets on one weapon have identical members.
- **Rejected reviews:** a new `rejected` review's `decision_evidence_id`, if given, must point to evidence that is currently verified once the file's own reviews are included. An `inconclusive` review can point to any evidence.

The whole database is checked, not just the new records, so a new record cannot break a rule together with an existing one.

## How genuine catalogue information will be loaded

There are two routes into the catalogue. Both add records through this loader's rules.

- **MetaForge community information** is added with `python -m app.metaforge --import`, or by the 24-hour refresh (`python -m app.refresh_metaforge`), which imports only new claims through the same loader and holds changed or withdrawn claims for review (see the README). Its records have unreviewed `community_source` evidence and are shown labelled "Community sourced — MetaForge", never as verified.
- **Independently verified information** is added with a JSON file, as below.

For a JSON file, the process is:

1. **Find a source** for one fact, such as a weapon's name, and record it as an evidence record. Record its source type, URL, scope and where in the source the fact appears.
2. **Add the fact** in the same file, linked to that evidence record. Every fact gets its own evidence record, even when several facts come from the same source.
3. **Review the evidence** and add an `evidence_reviews` entry with the date it was checked: `verified`, `inconclusive` (with the reason) or `rejected` (with the reason). Facts without a verified review are never shown as verified; only MetaForge claims can be shown, as community information.
4. **Load the file**, fix any reported problems and load it again. Nothing is added until the whole file passes.
5. **Later corrections** are new files. A wrong fact stays in the database alongside a new `rejected` review, and the corrected fact is added as a new record with its own evidence. A verified claim for the same weapon and stat takes precedence over the MetaForge claim. A `rejected` review of a MetaForge claim hides it.

Information is only recorded when a source shows it. Nothing is estimated, converted from rating bars or copied from GTA 5.

## Loading cleared hosted images

The [MetaForge audit](../README.md#audit-metaforge-image-references) produces
candidate references only. It never writes records or downloads assets. Use
the existing loader and `weapon_images` only after a reviewer can verify
permission for direct third-party embedding and that the asset depicts the
identified weapon.

- Use the audited `weapon_id` and HTTPS URL as `asset_ref`. Don't add a new
  weapon or use its display name to resolve the link.
- Record separate evidence for the depiction and the permission, with their
  review decisions. Use `usage_permission: allowed` only after verifying the
  grant, and record its applicable terms. Record any required asset credit and
  its own evidence separately. The existing permission evidence rules apply.
- Use the original hosted asset without cropping, covering or modifying its
  watermark. Check for an existing image reference before adding a row. If
  promoting a new main image, follow the [main-image change rules](#main-image-changes).
- Rehearse the load with a separate database. A valid URL or a footer
  attribution is not permission to embed the image.

## Limitations

- **Direct edits:** the add-only rule is enforced by the loader. Someone editing the database file with another tool could still change rows.
- **Earlier rejections:** a rejected review's decision evidence is checked only when that review is loaded. If the decision evidence later loses its verified status, the earlier review is not reported by the loader. Request-time checks will need to handle this.
- **Choosing ids:** ids are chosen by hand. The loader rejects ids that are already used, but does not suggest the next free one.
