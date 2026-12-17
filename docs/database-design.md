# Database design

This document describes the approved SQLite design for the GTA 6 Weapon Builder catalogue. The schema is implemented in [schema.sql](../backend/app/db/schema.sql).

## Purpose and scope

SQLite stores the **game catalogue and its evidence**:

- weapons
- names
- categories
- ratings
- attachments
- attachment compatibility
- attachment effects
- images

User builds are not stored. The two builds exist only in React memory while the application is in use. There are no user accounts or saved builds.

## Core principles

- **Every fact has its own evidence record.** Verifying a weapon does not verify its name, category, ratings, images, compatibility or attachment effects. Each is a separate fact with separate evidence.
- **Nothing is invented.** Statistics, attachments, effects and categories come only from GTA 6 evidence. GTA 5 information is never assumed to apply.
- **Missing information is never zero or unchanged.** It is shown as **Data unavailable**, with the reason.
- **Unverified information is never presented as confirmed GTA 6 information.** A value is shown as a verified GTA 6 fact only when its evidence is currently verified for the requested game version and platform. Approved community information from MetaForge may be shown, but always labelled as community sourced (see [Community-sourced information](#community-sourced-information)).
- **Rows are only ever added.** Corrections and later reviews are new rows, so the original claim and its full review history are kept. The one exception is `weapon_images.is_main`, a display preference that can be updated (see [Main image designation](#main-image-designation)).

## Tables

The schema has 17 tables.

| Group | Table | Purpose |
|---|---|---|
| Evidence | `evidence` | One source's support for one fact |
| | `evidence_reviews` | Each review of an evidence record, kept as history |
| Game context | `game_versions` | Game version labels that evidence can point to |
| | `platforms` | Platform names that evidence can point to |
| Weapons | `weapons` | Admitted base weapons |
| | `weapon_names` | Name claims for a weapon |
| | `categories` | Official GTA 6 category labels |
| | `weapon_categories` | Claims that a weapon belongs to a category |
| Ratings | `stat_definitions` | Stat labels as the game shows them |
| | `rating_scales` | Verified scales that make numbers comparable |
| | `base_ratings` | What the game displays for a weapon's stat |
| Attachments | `attachments` | Attachments, independent of any weapon |
| | `attachment_sets` | An exact list of attachments on one weapon |
| | `attachment_set_members` | The attachments in each set |
| | `attachment_compatibility` | Whether an exact set fits its weapon |
| | `attachment_effects` | What an exact set does to one stat |
| Images | `weapon_images` | Image references and permissions |

### Relationships

- A weapon can have many names, category assignments, base ratings, images and attachment sets.
- An attachment set belongs to one weapon and contains one or more attachments.
- Compatibility findings and effects each belong to one attachment set. An effect also belongs to one stat and may link to one base rating of the same weapon and stat.
- Every fact row links to its own evidence record. Each evidence record can have many reviews.

## Table reference

Columns are required unless marked *optional*. Decimal numbers are stored as exact text rather than floating-point values, so they are kept exactly as shown.

### `evidence`

| Column | Type | Rule |
|---|---|---|
| `id` | INTEGER | Primary key |
| `source_name` | TEXT | Not blank |
| `source_url` | TEXT | Not blank |
| `source_type` | TEXT | `official_rockstar`, `gameplay_capture` or `community_source` |
| `version_scope` | TEXT | `specific`, `all` or `unknown`. Defaults to `unknown`. |
| `game_version_id` | INTEGER, optional | Links to `game_versions`. Filled in only when the scope is `specific`. |
| `platform_scope` | TEXT | `specific`, `all` or `unknown`. Defaults to `unknown`. |
| `platform_id` | INTEGER, optional | Links to `platforms`. Filled in only when the scope is `specific`. |
| `game_context` | TEXT, optional | Descriptive only. Not used for filtering. |
| `notes` | TEXT, optional | Describes the source, such as the relevant passage or timestamp |

### `evidence_reviews`

| Column | Type | Rule |
|---|---|---|
| `id` | INTEGER | Primary key |
| `evidence_id` | INTEGER | Links to the `evidence` record being reviewed |
| `review_status` | TEXT | `inconclusive`, `verified` or `rejected` |
| `date_checked` | TEXT | A real date in `YYYY-MM-DD` format |
| `notes` | TEXT, optional | Required for `inconclusive` and `rejected` reviews |
| `decision_evidence_id` | INTEGER, optional | Links to other evidence the decision relies on. Cannot be the record being reviewed. |

### Game context

| Table | Columns |
|---|---|
| `game_versions` | `id`; `label` (unique); `evidence_id` |
| `platforms` | `id`; `name` (unique); `evidence_id` |

### Weapons

| Table | Columns |
|---|---|
| `weapons` | `id`; `appearance_evidence_id` (evidence that the weapon appears in GTA 6); `base_weapon_evidence_id` (evidence that it is a base weapon, not a variant) |
| `weapon_names` | `id`; `weapon_id`; `name`; `evidence_id` |
| `categories` | `id`; `name` (unique); `evidence_id` |
| `weapon_categories` | `id`; `weapon_id`; `category_id`; `evidence_id` |

An official category label does not prove which weapons belong to it. That is a separate claim in `weapon_categories`.

### Ratings

| Table | Columns |
|---|---|
| `stat_definitions` | `id`; `display_name` (the stat label exactly as the game shows it); `evidence_id` |
| `rating_scales` | `id`; `description`; `better_direction` (`higher`, `lower` or `not_established`); `direction_evidence_id` *optional*; `evidence_id` |
| `base_ratings` | `id`; `weapon_id`; `stat_id`; `presentation` (`value`, `bar` or `unavailable`); `display_value` *optional*; `numeric_value` *optional*; `scale_id` *optional*; `evidence_id` |

In `rating_scales`, `direction_evidence_id` is required when the direction is `higher` or `lower`. It must be empty when the direction is `not_established`.

### Attachments

| Table | Columns |
|---|---|
| `attachments` | `id`; `name`; `evidence_id` |
| `attachment_sets` | `id`; `weapon_id` |
| `attachment_set_members` | `attachment_set_id`; `attachment_id`. The pair is the primary key. |
| `attachment_compatibility` | `id`; `attachment_set_id`; `finding` (`compatible`, `incompatible` or `undetermined`); `evidence_id` |

A set with one attachment records ordinary compatibility. A set with two or more records a combination. Compatibility findings and effects both refer to an exact set, so an effect recorded for one set is never applied to another.

### `attachment_effects`

- `id`; `weapon_id`; `attachment_set_id`; `stat_id`; `evidence_id`.
- `effect_kind`: `final_rating`, `numeric_change`, `unchanged` or `unknown`.
- *Optional:* `base_rating_id`.
- *Optional final-rating columns:* `final_display_value`, `final_numeric_value`, `final_scale_id`.
- *Optional change columns:* `change_display_value`, `change_value`, `change_scale_id`.
- *Optional method columns:* `calculation_method` (only `add_to_base`) and `method_evidence_id`.

| `effect_kind` | Required | Optional | Must be empty |
|---|---|---|---|
| `final_rating` | `final_display_value` | `base_rating_id`, `final_numeric_value`, `final_scale_id` | Change and method columns |
| `numeric_change` | `change_display_value`, `change_value` | `base_rating_id`, `change_scale_id`, method columns | Final-rating columns |
| `unchanged` | Nothing | `base_rating_id` | All value and method columns |
| `unknown` | Nothing | Nothing | All value, method and base-rating columns |

Rules that apply across these columns:

- A scale can be recorded only when the matching number is recorded. A number can be recorded without a scale.
- `calculation_method` and `method_evidence_id` are given together, and a method requires `base_rating_id`.
- The base rating must belong to the same weapon and stat as the effect.
- The attachment set must belong to the same weapon as the effect.

### `weapon_images`

| Column | Type | Rule |
|---|---|---|
| `id` | INTEGER | Primary key |
| `weapon_id` | INTEGER | Links to `weapons` |
| `asset_ref` | TEXT | Path or URL of the image file, which is stored outside SQLite |
| `image_type` | TEXT | `artwork`, `screenshot` or `other`. Describes our image, not the game. |
| `is_main` | INTEGER | 0 or 1. At most one main image per weapon. A display preference, not a claim about the game, so it has no evidence and can be updated. |
| `attribution` | TEXT, optional | |
| `usage_permission` | TEXT | `allowed`, `not_allowed` or `unknown` |
| `permission_terms` | TEXT, optional | |
| `image_evidence_id` | INTEGER | Evidence that the image shows this weapon |
| `attribution_evidence_id` | INTEGER, optional | |
| `permission_evidence_id` | INTEGER, optional | Required when `usage_permission` is `allowed` |

## Evidence and review history

### Review status

- **Unreviewed:** an evidence record with no reviews.
- **Reviewed:** every review is a new row in `evidence_reviews`, even when the result is the same as before. Reviews are never edited or deleted.
- **Current status:** the review with the latest `date_checked`. If two reviews share a date, the one added later (highest `id`) wins. This is our latest decision about the same claim. It is never used to choose between two competing sources.
- **What counts:** only evidence whose current status is `verified` supports a fact.

| Current status | Shown as | Reason shown |
|---|---|---|
| No reviews | Unverified | "Not yet reviewed" |
| `inconclusive` | Unverified | "Reviewed, not confirmed" |
| `verified` | The fact | |
| `rejected` | Not used | |

Unreviewed and inconclusive MetaForge evidence is the one exception to "Unverified": it can be shown labelled as community sourced, as described in [Community-sourced information](#community-sourced-information).

### Audit trail

For every claim, the database keeps three things:

- **The original evidence:** the claim and its source, never edited.
- **The review history:** every review, with its date and notes.
- **The decision:** the current review, with its reason and, where relevant, a link to the evidence it relied on.

A corrected claim is a new fact row with its own evidence record. The backend has no endpoints that edit the catalogue. Data loading only adds rows, and stops with an error if asked to change or remove existing rows. The only exception is updating `weapon_images.is_main`.

### Main image designation

`weapon_images.is_main` records which image the application shows first. It is our display preference, not a claim about the game, so it has no evidence record and no review history. It is the only column that may be updated after a row is added.

- **Changing the main image:** set the old main image to 0 before setting the new one to 1, in a single transaction. The partial unique index rejects a second main image, and the transaction means the weapon is never left without its main image.
- **What stays protected:** every other column of `weapon_images`, all evidence records, every other fact row and all reviews. Updating `is_main` never changes an image's evidence, attribution or permission.
- **What it does not do:** marking an image as main does not make it displayable. It is shown only if it also meets the [image rules](#images).
- **History:** previous main-image choices are not recorded, because they are not evidence.

## Game version and platform scope

### Scope values

- **`specific`:** the evidence applies to one known version or platform.
- **`unknown`:** nobody knows which version or platform it applies to. This is the default.
- **`all`:** the source itself states that the fact applies to every version or platform.

A missing version or platform is `unknown`. It never means `all`.

Each evidence record covers one version and one platform. A source that covers two platforms needs two records. A source saying a fact applies "from this patch onwards" gets specific records for the versions it actually covers. It cannot cover future versions that have not been checked.

### Filtering

The backend checks version and platform separately:

- **A version or platform is requested:** evidence scoped to that exact value, or to `all`, is used. Evidence with an `unknown` scope is not used.
- **None is requested:** any verified evidence can be used. Each value shows where it applies, for example "Version not recorded". If the values disagree, the field shows **Data unavailable** with the reason "Values vary or conflict".

The filter applies to every claim, including whether a weapon appears at all.

Image permission and attribution evidence concern our right to use an image, not the game, so they are not filtered by version or platform.

## Conflicts and resolution

### What counts as a conflict

Two claims conflict when all of these are true:

- They are about the same thing.
- Both are verified and current.
- Their scopes overlap.
- Their values differ.

**The same thing:**

- Ratings for the same weapon and stat.
- Names for the same weapon.
- Categories for the same weapon. The UI shows one category, so differing claims count as a conflict.
- Compatibility findings for the same set.
- Effects for the same set and stat.

**Overlapping scopes:** two scopes overlap when both name the same version, or when either one is `all`. The same test applies to platforms, and scopes must overlap on both. An `unknown` scope never counts as overlapping.

**Different values:** the presentation or the exact displayed text differs. Two claims with the same value do not conflict; both sources are listed.

### How conflicts are handled

- A claim in an unresolved conflict is not used for **any** version or platform until a reviewer resolves it.
- Neither the newest claim nor the most specific claim wins automatically. Dates never decide the outcome.

### Worked example

- **Claim A** is verified, applies to **all** versions, and shows value X.
- **Claim B** is verified, applies to **version V** only, and shows value Y.

| Request | Result |
|---|---|
| Version V | Data unavailable, with the reason "Conflicting verified evidence". Both sources are listed. |
| Another version, W | Data unavailable, with the reason "Broader claim disputed; awaiting review" |
| No version | Data unavailable, with the reason "Values vary or conflict" |

A reviewer then re-checks the sources:

| Review outcome | What is added | What remains | Result |
|---|---|---|---|
| B is wrong | A `rejected` review of B's evidence. The notes give the reason. `decision_evidence_id` points to the evidence used, if any. | B's claim, source and earlier review | A applies again everywhere. |
| A was too broad | A `rejected` review of A's evidence, with `decision_evidence_id` pointing to B's evidence. If A's source covers particular versions, new claims scoped to those versions are added and reviewed separately. | A's claim and earlier review | B applies to version V. Versions with no remaining evidence show Data unavailable. |
| Can't be settled | An `inconclusive` review of each claim, with notes. Each review's `decision_evidence_id` points to the other claim's evidence. | Both claims and their earlier reviews | Neither claim is currently verified, so the field stays Data unavailable. |

## Community-sourced information

Information has three evidence states. The shared footer credits MetaForge; individual sources and verification details are expandable rather than repeated beside each value.

| State | Shown as | When |
|---|---|---|
| Verified in-game | The value with verified sources in details | Its evidence is currently verified for the request, following the rules above. |
| Community sourced — MetaForge | The reported value with MetaForge attribution and expandable sources | No verified claim applies, and an approved MetaForge claim does. |
| Data unavailable | **Data unavailable**, with the reason | Neither of the above. |

**Which claims count as community sourced:** `community_source` evidence whose `source_url` starts with `https://metaforge.app/`, and whose current review is either missing or `inconclusive`. Other community sources still need a `verified` review. Community claims are never marked as verified; a `verified` review must come from a person checking the game or an official source.

**Precedence:**

- Verified evidence for the request always takes precedence. This includes verified evidence that makes the value unavailable, for example through a conflict. Community information never fills that gap.
- Evidence with a current `rejected` review is never shown.
- If any other unrejected, unverified claim for the same thing records a different value, the field shows **Data unavailable** with the reason "Unverified sources disagree", and every disagreeing source is listed. Neither source silently wins.
- Version and platform filtering is unchanged. MetaForge does not state versions or platforms, so imported claims have `unknown` scope and are hidden when a version or platform is requested.
- A fact that depends on several others, such as a weapon's listing, which needs both appearance and base-weapon evidence, is only as strong as the weakest of them.

**What community information can do:** list a weapon, and show its name, category, base ratings, stat labels and attachments. A community-reported compatible option can be selected if its modification category is available. Its compatibility source is expandable.

**Community base comparisons (Milestone 13):** The [MetaForge scale guide](https://metaforge.app/gta-6/best-weapons-gta-6)
describes four base ratings out of 10 (`damage`, `accuracy`, `handling`, `range`).
`magazine` counts rounds, not points. The guide's separate per-shot damage figures
are not the API rating. The comparison service records the guide URL with each
supported field, not as an independently verified review or database scale.

Match by `stat_id`, then require matching provider fields in the original
`MetaForge weapons/<slug>: provider stats.<field>` evidence from the database
endpoint. Every supporting MetaForge claim must agree. Use only plain decimal
values matching the stored number, without an explicit competing scale.
Accept 0 through 10 inclusive for ratings and nonnegative whole rounds for
capacity. Unknown fields, bars and missing or conflicting values cannot be
compared. No migration, new reviews or re-import is required. Future imports
must preserve these identifiers or explicitly update the mapping. A refresh
never rewrites an imported claim: a changed provider value is held for review,
because each claim is a permanent evidence record.

**What it cannot do:**

- Community ratings cannot support verified attachment calculations, unchanged effects or mixed-tier comparisons. The guide does not establish a general better direction; only equality is labelled.
- Selecting community-reported attachments produces a labelled community estimate only as described under "Community estimates" below; otherwise every rating is **Data unavailable**.
- A combination of two or more attachments that only MetaForge reports remains "Combination not verified".
- Only a community finding of `compatible` is used. Any other community finding leaves the set's status unknown.
- Images, image permissions, scales used for build calculations, better directions and calculation methods still need verified evidence.

## Ratings and displayed values

### Base ratings

| `presentation` | Stored | Shown |
|---|---|---|
| `value` | `display_value` holds the exact characters shown, including signs, units and separators. `numeric_value` is stored only when that text is a number. It holds the same number, with no unit conversion or rounding. | The displayed text |
| `bar` | Nothing. The screenshot or capture is linked through the evidence record. | "Shown as a bar in game; no number displayed" |
| `unavailable` | Nothing. Used only when the game explicitly shows the stat as unavailable. | "Shown as unavailable in game" |

**Rules:**

- Rating bars, bar lengths and other graphics are never converted into numbers.
- No rating observation means the base value is unknown. A verified `unavailable` observation means the game actually shows the stat as unavailable. Neither means zero.

### Attachment effects

- **`final_rating`:** `final_display_value` is the exact text the game shows with the set fitted.
- **`numeric_change`:** recorded only when the game or an official source shows the change itself. If only before and after values are shown, a `final_rating` is recorded instead. The two values are never subtracted.
- **`unchanged`:** means the customised rating equals the verified base rating. If the base rating is not verified, the result shows Data unavailable with the reason "Unchanged; base rating not verified".
- **`unknown`, or no effect record:** the result shows Data unavailable. The reason is "Effect reviewed; not established" or "Effect not yet researched".
- **Bar-only stats:** a `final_rating` or `numeric_change` cannot be recorded. `unchanged` needs an explicit statement from a source, because comparing bar lengths by eye is not evidence. Otherwise the effect is `unknown`.

### Calculations

A final rating is calculated from a `numeric_change` only when all of these are true:

- The change's scale is currently verified for the requested version and platform.
- The method evidence is currently verified for the requested version and platform.
- The base rating is a verified number on the same scale.

**Calculation rules:**

- `add_to_base` is used only when the method evidence shows the displayed result is exactly base + change.
- No stacking, rounding, caps or percentages are assumed for verified calculations. Community estimates follow their own rules below.
- A new calculation method is added only when there is evidence for it, and each one gets its own tests.
- A calculated rating is labelled as calculated, uses the change's scale, and is never stored.

| Situation | Shown | Used in calculations or comparisons |
|---|---|---|
| Change shown, scale not verified | The displayed change, with its source and scale status in details | No |
| Scale verified, method not established | The same, labelled "Calculation method not established" | No |
| Scale and method verified, and the base rating is a verified number on the same scale | The final rating, labelled as calculated | Yes |

When the final rating cannot be calculated, it shows **Data unavailable** with the reason. The displayed change is still shown.

## Attachment selection and combinations

1. **Attachment availability:** an attachment can be selected when its identity is verified and its one-attachment set is confirmed compatible for the requested version and platform.
2. **Compatibility status:**

| What the evidence establishes | Status | Selectable |
|---|---|---|
| Verified compatible, with no unresolved conflict | Confirmed | Yes |
| A positive claim that is unreviewed or inconclusive | Unverified | No |
| No applicable evidence, or an `undetermined` finding | Unknown | No |
| Verified incompatible | Incompatible | No |
| Applicable verified evidence disagrees | Conflicting evidence | No |

3. **Combinations:** only one selection per established category is allowed. For two or more valid selections, the backend still looks for the set with **exactly** those members:

| Compatibility finding for the exact set | Label | Stats |
|---|---|---|
| Verified compatible, with no unresolved conflict | "Combination verified" | Uses the effects recorded for that exact set |
| Verified incompatible | "Not possible in game" | The combination is blocked |
| No record, unreviewed, inconclusive, undetermined or conflicting | "Combination not verified" | Data unavailable, with the reason "Combination not verified" |

**Combination rules:**

- Effects recorded for individual attachments are never combined.
- An effect recorded for a set does not prove that the combination fits. Only a compatibility finding for the exact set can do that, so a set's effects are shown only once the combination is verified.
- If one source shows both the fit and the effect, it gets two evidence records, one for each fact.

**Modification categories:** The project owner's gameplay observation
establishes the one-per-category selection rule. Category assignments remain
community classifications from the local MetaForge snapshot. The backend
matches `weapon-modifications[].slug` to the immutable provider slug in each
imported attachment's original name evidence, then reads `subcategory`.
It does not match by display name, read prices, create rows or
edit review history. Duplicate slugs, missing/invalid labels, cosmetic
categories and `Other` do not establish categories. Imported options with
no category cannot be selected. Independently sourced options with no
category are not grouped into a guessed slot. The mapping is read-only and
cached per backend process; restart it when the configured snapshot changes.

**MetaForge modification notes:** Weapon-specific `weapon_prices[].effect`
text is read from the same snapshot for display only, keyed by
`(modification slug, weapon slug)`. The weapon slug comes from the weapon's
imported appearance evidence; each `weapon_prices` row is matched to it
through the same record's `compatible_weapons` name. Repeated names,
duplicate slugs, included parts, empty text, the top-level `effect` and
generated descriptions establish no note, and a note is never copied to
another weapon. Notes are never stored in the database. A missing note means MetaForge
reported nothing, not that the option has no effect.
The existing SQLite schema does not need a migration.

**Community estimates (Milestone 15D):** The project owner observed in
gameplay that modification effects add together, and approved using
MetaForge's notes to estimate customised ratings. The estimates are
calculated per request, are never stored and are never verified:

- Only stats whose result is still unavailable after the verified rules
  above, and whose base rating is a MetaForge value on a documented
  community scale, are estimated. Verified results always take precedence.
- Each note is split on `", "`. A part such as `+0.4 Handling` is a signed
  change to `damage`, `accuracy`, `handling`, `range` or `magazine`
  (`Mag Size`). Plain-language parts without digits are skipped. A note
  with no numerical change, an unknown label, a repeated stat or a digit in
  any other form gives the modification an unknown effect.
- If any selected modification has a missing or unknown effect, every
  estimate is unavailable and the build explains which modifications are
  responsible. A missing effect never means zero.
- Otherwise each stat is base + the sum of the changes that mention it,
  using exact `Decimal` arithmetic with no rounding. A stat that a
  numerical note does not mention gains nothing from that modification;
  this is an approved estimation assumption.
- An estimate outside 0?10 for a rating, or a negative or fractional
  magazine, is unavailable with the reason "Calculated estimate exceeds the
  supported rating range." It is never clamped, and other stats are kept.
- Estimates are calculated for unverified combinations too, but the
  combination status stays "Combination not verified". A combination that
  is verified as not possible is never estimated.
- Estimates can be compared with each other or with MetaForge base values
  on the same community scale, using numerical ordering only.

## Displaying versus comparing values

| Action | Allowed when |
|---|---|
| **Display** | Show verified values as recorded, including "Shown as a bar in game" where appropriate. Approved community values have MetaForge attribution and expandable sources. Keep scale status in rating details and disagreements visible. Otherwise show **Data unavailable** with the reason. |
| **Numerical difference** | Two verified numbers require the same currently verified scale for the request. Alternatively, two community base ratings must meet the separate rules above. Differences are never stored. |
| **Comparison winner** | A numerical difference is allowed, and the scale's better direction is verified. Equal values are shown as "No difference". |

These rules apply equally to base ratings, final ratings, displayed changes and calculated ratings. Bars and unavailable values can be displayed but never compared. Within one build, the backend can show the difference between the base rating and the customised rating under the same rules.

## Images

An image is shown only when all of these are true:

- `usage_permission` is `allowed`.
- The permission evidence is currently verified.
- The image evidence, which confirms what the image shows, is currently verified.
- The intended use meets `permission_terms`.

Otherwise the app shows a placeholder.

**Image rules:**

- Official Rockstar imagery is preferred. Reputable community imagery is used when no suitable official image is available.
- Permission evidence must be written permission or published usage terms with a public URL, such as a licence or terms page. Private permission, such as an email, is not supported in the first version.
- Finding an image online proves only where it can be found. Permission evidence that shows nothing more than that is reviewed as `rejected`. A reviewer applies this rule, because the database cannot check it.

## How the backend evaluates a build

1. **Load the weapon.** A weapon is included when its appearance and base-weapon evidence are verified for the requested version and platform. Its name, category, image and each base rating are worked out separately. Each comes with its sources, or a reason for **Data unavailable**.
2. **Validate the selections.** Pydantic checks the request shape. Unknown IDs, repeated IDs, multiple choices from the same category, and attachments that cannot be selected return clear errors rather than being dropped. For two or more accepted attachments, the backend works out the combination label from the exact set.
3. **Evaluate each stat.**
   - **No attachments selected:** the verified base rating is returned.
   - **One attachment, or a verified combination:** the verified effect for the exact set is used:

     | Effect | Result |
     |---|---|
     | `final_rating` | The recorded final rating |
     | `numeric_change` with an established method | The calculated rating |
     | `numeric_change` without an established method | Data unavailable, with the verified change shown separately |
     | `unchanged` | The base rating |
     | `unknown` or no record | Data unavailable, with the specific reason |

   - **An unverified combination:** Data unavailable, with the reason "Combination not verified".
4. **Return both builds without saving them.** React holds the selections and shows the two builds side by side.

## Where each rule is enforced

### Enforced by SQLite

- **Foreign keys.** SQLite only enforces them when each connection turns on `PRAGMA foreign_keys`. The backend connection code must always do this, and a test will confirm it.
- **Required fields.** `NOT NULL` on required columns. Required text columns must also not be blank.
- **Valid values.** `CHECK` constraints on every status and type column, and on `is_main`.
- **Rules where one column depends on another:**
  - Each scope and its ID.
  - Review notes required for `inconclusive` and `rejected` reviews.
  - A review's decision evidence must be a different record.
  - Real `YYYY-MM-DD` dates.
  - Base-rating presentation rules.
  - Effect-kind rules, and the number, scale and method pairings.
  - Scale direction and its evidence.
  - Permission evidence required when an image's permission is `allowed`.
- **No duplicate attachments in a set.** The primary key of `attachment_set_members`.
- **At most one main image per weapon.** A partial unique index on `weapon_images (weapon_id)` that applies only where `is_main = 1`.
- **Effects refer to their own weapon.** Composite foreign keys from `attachment_effects` to `attachment_sets (id, weapon_id)` and `base_ratings (id, weapon_id, stat_id)`.
- **One fact per evidence record within a table.** Every evidence column is unique within its table.
- **Column types.** `STRICT` tables, which need SQLite 3.37 or later.

### Checked by the backend when data is loaded

These rules span several rows or tables, or depend on today's date, which SQLite constraints cannot do. Every problem is reported, and the load stops rather than accepting bad data partway through. They are implemented in `backend/app/db/load_catalogue.py`, and the file format is described in [catalogue-loading.md](catalogue-loading.md).

- **Evidence:** each evidence record supports exactly one fact across all tables. Evidence that supports no fact is rejected. A review, and the decision evidence it cites, refer to evidence but do not count as facts.
- **Reviews:**
  - `date_checked` is not in the future.
  - A `rejected` review's `decision_evidence_id`, if given, points to evidence that is currently verified. An `inconclusive` review can point to any evidence record.
- **Attachment sets:**
  - Every set has at least one attachment.
  - No two sets on the same weapon have identical members.
- **Numbers:** decimal text values can be read as numbers.
- **History:** existing rows are never changed or removed. The only permitted update is `weapon_images.is_main`.

### Checked by the backend for each request

The [catalogue API](catalogue-api.md) and [builds API](builds-api.md) share evidence and catalogue resolution. `backend/app/services/comparison.py` compares two results from `backend/app/services/builds.py` in one SQLite read transaction. Both use the same version and platform. Stats are matched by verified `stat_id`, never by label. A signed difference is A minus B; better direction is checked separately for each stat. There is no overall winner.

- Version and platform filtering.
- Conflict detection.
- Whether an attachment can be selected, and the combination status.
- Whether an image can be shown.
- Whether scales and methods are verified.
- Rating calculations, numerical differences and comparison winners.

## Confirmed decisions

- **Source types:** `official_rockstar`, `gameplay_capture` and `community_source`.
- **Image types:** `artwork`, `screenshot` and `other`.
- **Disputed claims:** a claim in an unresolved conflict is not used for any version until it is reviewed.
- **Bar-only stats:** `unchanged` needs an explicit statement from a source.
- **Incompatible combinations:** combinations the evidence shows do not work are blocked, not just labelled.
- **Permission evidence:** must link to a public URL. Private permission is not supported in the first version.
- **Comparison direction:** a scale's better direction needs its own evidence.
- **Community information:** labelled MetaForge claims can be displayed and eligible base ratings compared without verification, never used as verified facts.

## Implementation notes

These decisions were made while writing the schema:

- **Final numbers without a scale.** An earlier draft required `final_numeric_value` and `final_scale_id` to be given together. The schema allows a final number without a scale, matching the rules for base ratings and numerical changes. The number can be displayed, but not compared or used in calculations, until its scale is verified.
- **Direction evidence when not established.** `direction_evidence_id` must be empty when `better_direction` is `not_established`.
- **Blank text.** Required text columns reject blank values. The check does not change the stored text.
- **One evidence record per label.** `categories.name`, `game_versions.label` and `platforms.name` are unique, so each label has exactly one evidence record. A second source for the same label cannot be added as a separate row.
- **Circular references.** `evidence` can refer to `game_versions` and `platforms`, which also refer to `evidence`. The evidence for a version or platform label must therefore have a non-specific scope. The loader checks this: a game version's evidence cannot have a `version_scope` of `specific`, and a platform's evidence cannot have a `platform_scope` of `specific`. The loader checks foreign keys at the end of each load rather than row by row, so a label, and other evidence scoped to it, can be added in the same file.
- **No triggers.** The add-only rule, and its `is_main` exception, are enforced by the backend's data loading, not by SQLite. Someone editing the database file directly with another tool could still change rows.
- **No extra indexes.** Only the partial index for main images is created. The catalogue is small, so other indexes would be premature.

These decisions were made while writing the catalogue API:

- **Rating values that agree.** Two base-rating claims agree when their presentation and displayed text match, as the design specifies. Differing or unknown scales prevent numerical comparison but do not hide an otherwise agreed displayed rating. When agreeing claims record different numbers or scales, the API returns the displayed text with `numbers_and_scales_agree` set to false and no number or scale.
- **Labels for stats and attachments.** A stat whose display name is not verified for the request is left out of a weapon's ratings, because it cannot be named. The same applies to attachments.
- **Image evidence scope.** The image's own evidence is filtered by version and platform. Permission and attribution evidence is not, because permission to use an image does not depend on the game version.

These decisions were made while writing build evaluation:

- **Effects that agree.** Two effect claims for the same set and stat agree when their effect kind and displayed text match, the same rule used for base ratings. An agreed numeric change is shown even when its sources record different numbers, scales, methods or base ratings, but it is then not used in a calculation.
- **Effects tied to a base rating.** An `unchanged` effect, and a calculated `numeric_change`, are used only when the base rating they were recorded against is one of the sources for the base rating currently shown. An effect recorded against a base rating that has since been rejected is not applied to its replacement. The `base_rating_id` of a `final_rating` is not needed to display it.
- **Method evidence.** When several sources support a change, every one of their method evidence records must be verified for the method to count as established.
- **Calculated values.** A calculated rating has no `display_value`, because the game does not display it. It is calculated with Python's `Decimal`, and is reported as unavailable if the result would need rounding.
- **Invalid builds.** An incompatible combination is a valid request, so it returns `200` with `build_valid` set to false and every stat unavailable, rather than an error. The frontend shows it as "Not a valid build".
- **Selection limit.** A request may select at most 50 attachments. This is a request-size safeguard, not a claim about the game.
