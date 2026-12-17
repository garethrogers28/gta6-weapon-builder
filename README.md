# GTA 6 Weapon Builder

A React catalogue, customisation builder and side-by-side comparison, backed
by FastAPI and SQLite. A newly initialised catalogue is empty. The repository
does not ship GTA 6 data, provider snapshots or game artwork.

## Prerequisites

- Node.js 20.19+ on the 20.x line, or Node.js 22.12+ (a supported LTS release is recommended), with npm.
- Python 3.13 with the Windows Python launcher (`py`).

Run the following PowerShell commands from this project directory, opening a
separate terminal for each application.

## Frontend

Install dependencies once (and again when the lockfile changes):

```powershell
Set-Location .\frontend
npm.cmd ci
```

In the same terminal, start Vite:

```powershell
npm.cmd run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). To check the production
build, run `npm.cmd run build` from the frontend directory.

The catalogue page needs the backend (below) to be running. If it is not,
the page shows "Backend unavailable" with a **Try again** button.

Use **Catalogue** in the header to browse, search by name or filter by
category, game version and platform. Open a card for its details, then choose
**Customise this weapon**. Open a modification category to pick one option.
Picking another replaces it without changing other categories. **Default**
clears just that category, and **Reset selections** clears the whole build.
Verified effects change a rating. Where none exist, numerical MetaForge
notes give a community estimate shown beside the base value with its change,
for example 20 (+5); see below. Open **Sources** or
**Rating details** to inspect provenance and verification. Missing values show
**Data unavailable**. Version and platform filters appear only when options
exist. Calculated ratings remain distinct from recorded values.

For a side-by-side comparison, choose the game version, platform and category
on the catalogue page, then select **Compare builds** in the header. Both weapon
selectors use the comparison's shared **Category** filter and ignore catalogue
search text. Changing this filter leaves the catalogue filter alone and clears
only builds whose weapons no longer match, including their attachments.
**All categories** lists every weapon available for the selected version and platform.
Choose the same weapon twice or two different weapons. Open **Edit attachments**
on either side to use the same category controls independently, use **Reset
selections** to clear its attachments, or choose
another weapon to replace that side. Collapsing the editor keeps the selection
and combination status visible. Leaving either the builder or the comparison
view, or reloading the page, clears its selections.

The comparison table lists Build A, the statistic, then Build B. When a
difference can be calculated, each build's value shows its difference from
the other build in brackets, for example 5.0 (-0.2) and 5.2 (+0.2). A positive
difference means that build has the larger number, not necessarily the better
rating. Green highlights the better rating when a verified better direction
exists (including lower-is-better statistics). MetaForge community ratings have
no verified direction, so green highlights the higher number instead; a
verified direction always takes precedence. The other cell stays neutral, and
the signed differences remain visible so colour is never the only cue. Screen
readers also announce Better, Worse, Higher or Lower.
Equal values show **No difference**.
There is no overall winner. Customised community estimates are compared in
the same way, and the key above the table notes that they may differ from
in-game results.

By default the frontend calls the backend at `http://127.0.0.1:8000`. To use a
different address, copy `frontend\.env.example` to `frontend\.env.local` and
change `VITE_API_BASE_URL`, then restart Vite. `.env.local` is not committed.

The backend only accepts browser requests from `http://127.0.0.1:5173` and
`http://localhost:5173` (`LOCAL_FRONTEND_ORIGINS` in
[main.py](backend/app/main.py)). If you run Vite on another port, add that
address to the list.

Weapon images are shown only when the API says they are permitted. An image's
`asset_ref` can be an `http` or `https` address, or a path such as
`images/weapons/example.png`, which is served from `frontend\public`.

## Backend

Create the environment and install dependencies once:

```powershell
Set-Location .\backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In the same terminal, create the local database:

```powershell
.\.venv\Scripts\python.exe -m app.db.initialise
```

This creates an empty `backend\catalogue.db` from
[schema.sql](backend/app/db/schema.sql). The file is local only and is not
committed to Git. The database design is described in
[docs/database-design.md](docs/database-design.md).

Running the command again is safe:

- If a valid database already exists, nothing is changed.
- If the existing file is empty, damaged, incomplete or does not match
  `schema.sql`, the command reports the problems and leaves the file untouched.
- The command never deletes or overwrites a database. To start again, move or
  delete `backend\catalogue.db` yourself, then run the command.

To load genuine catalogue information, prepare a JSON file using the
[catalogue loading format](docs/catalogue-loading.md). Record the source,
review decision, and version/platform scope for each fact. Copy game-displayed
values exactly; do not infer numbers from bars, reuse GTA 5 values, or treat a
publicly accessible image as permission. Leave unsupported values unavailable.
From the `backend` directory, run:

```powershell
.\.venv\Scripts\python.exe -m app.db.load_catalogue path\to\file.json
```

Each load is all or nothing: if any problem is found, every problem is
reported and nothing is added. Add `--database path\to\other.db` to load into
a different, already initialised database. Use a separate database for any
fictional or test data. MetaForge community information is imported with a
separate command; see [MetaForge snapshots](#metaforge-snapshots).

To run the complete backend test suite, from the `backend` directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use Python's built-in `unittest` module, so nothing extra needs to
be installed. They use temporary and in-memory databases with clearly
fictional test rows, and never touch `backend\catalogue.db`. From the
`frontend` directory, run `node --test` for the selection tests.

Start Uvicorn from the `backend` directory. No virtual environment activation
or environment variable is required:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health). The response
should be `{"status":"ok"}`. Interactive API docs are available at
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

The backend reads `backend\provider-cache\metaforge-gta6.json` for MetaForge
modification categories and effect notes. The default is relative to the backend directory, not
the terminal's working directory. To use a different local snapshot, set
`METAFORGE_SNAPSHOT_PATH` before starting Uvicorn, for example:

```powershell
$env:METAFORGE_SNAPSHOT_PATH = "$env:TEMP\metaforge-gta6.json"
```

If the snapshot is missing, the backend logs a warning with the path. The
catalogue still works, but imported attachments whose categories are unknown
cannot be selected and no MetaForge notes are shown. An unreadable or malformed snapshot reports a service
error on requests that need it. Restart the backend after adding or replacing
the snapshot.
If a port is already in use, choose a free port in the relevant start command.

The read-only catalogue API is available under `/catalogue`, for example
[http://127.0.0.1:8000/catalogue/weapons](http://127.0.0.1:8000/catalogue/weapons).
It reads `backend\catalogue.db`, so initialise the database first. With an
empty catalogue, every list endpoint returns `[]`. The endpoints, query
parameters and responses are described in
[docs/catalogue-api.md](docs/catalogue-api.md).

`POST /builds/evaluate` and `POST /builds/compare` read the catalogue without
saving either build. See
[docs/builds-api.md](docs/builds-api.md).

## MetaForge snapshots

MetaForge is our community data provider. Its [API usage rules](https://metaforge.app/api-access)
require a visible link to its site. The shared footer provides the credit
“Weapon data is provided by [MetaForge](https://metaforge.app) and may differ
from the latest in-game values. This is an unofficial GTA VI companion application.”

The integration reads a local copy of the
[GTA 6 database response](https://metaforge.app/api/gta-6/database). Keep the
snapshot outside the repository or in the ignored `backend\provider-cache\`
directory; use `metaforge-gta6.json` there for the backend default. Never
commit snapshots or copy them into the frontend's public
assets. No network request or API credentials are needed to process an existing
snapshot.

The command-line tools take an explicit snapshot path. From the `backend`
directory, validate the cached snapshot:

```powershell
.\.venv\Scripts\python.exe -m app.metaforge --dry-run .\provider-cache\metaforge-gta6.json
```

Replace the path if you saved it elsewhere. The command checks the weapon and
modification arrays, rejects every copy of a duplicate slug, and checks
modification links against weapon identifiers and per-weapon inclusion flags.
It reports rejected records, unsupported fields and missing values, and
returns a nonzero exit code for invalid input or rejected records. Unknown
fields are listed and not mapped. Staged claims pass through the existing
catalogue loader rules in a temporary SQLite database that is removed when
the command finishes. A dry run never opens `catalogue.db`.

To import, test against a copy of the database first, then run the same
command against the real catalogue:

```powershell
Copy-Item .\catalogue.db "$env:TEMP\catalogue-import-test.db"
.\.venv\Scripts\python.exe -m app.metaforge --import --database "$env:TEMP\catalogue-import-test.db" .\provider-cache\metaforge-gta6.json
```

`--import` needs an existing, initialised database and never creates one.
Everything is added in a single transaction through the catalogue loader's
rules, so any problem rolls back the whole import. The import is refused if
any record is rejected, or if a value already imported from MetaForge has
since changed in the snapshot; there is no refresh workflow yet. Claims that
were already imported are recognised and skipped, so repeating an import adds
nothing. Existing evidence, reviews and verified records are never changed.

The import adds the eligible base guns (unique variants, melee weapons,
explosives and launchers are excluded) with their names, provider categories,
the reported Damage, Accuracy, Handling, Range and Magazine values, and
optional single-attachment compatibility. Cosmetic and included parts are
not imported. Optional `Other` links are withheld for manual review.
Each fact keeps its own `community_source` evidence record with the endpoint
and relevant provider slugs. Version and platform stay `unknown`, and no
review decisions are created.

Imported information appears as **Community sourced — MetaForge**, never as
verified. Provider categories and stat labels are MetaForge's
classifications. Verified evidence for the same fact always takes
precedence, a `rejected` review hides a MetaForge claim, and disagreeing
unverified sources show **Data unavailable**. Community ratings are
eligible for separate base comparisons only on matching scales documented in
the [MetaForge guide](https://metaforge.app/gta-6/best-weapons-gta-6).
Damage, Accuracy, Handling and Range are ratings out of 10. Magazine counts
rounds. Damage here is the rating, not the guide's damage-per-shot column.
Open **Rating details** for the scale source and each underlying claim.
No re-import or migration is needed. A community-reported attachment can
be selected. Provider prices and descriptions are not
imported. Weapon-specific MetaForge effect notes are shown, exactly as
written, under the matching option in the builder and comparison pickers.
They are read from the local snapshot and never stored. An option without a
note has no MetaForge effect information.

**Community estimates:** the project owner observed in gameplay that
modification effects add together, so numerical changes in the selected
options' notes (for example `+0.4 Handling, -0.4 Range`) are added to the
MetaForge base value with exact decimals. A stat a numerical note does not
mention is treated as unchanged by that option, an estimation assumption.
If any selected option has no numerical note, every estimate is unavailable
and the builder names the option responsible. An estimate outside 0?10, or
a negative or fractional magazine, is unavailable rather than clamped.
Estimates are labelled as community estimates, never verified, and verified
results always take precedence. See [database-design.md](docs/database-design.md#community-sourced-information). In the current
snapshot only some Girardi ES9 and Hawk & Little Mediator options have notes.
Image references are neither downloaded nor
loaded; the app keeps its placeholders unless separate depiction and
usage-permission evidence allows display.

### Audit MetaForge image references

From `backend`, run the read-only audit against a copy of the populated catalogue:

```powershell
Copy-Item .\catalogue.db "$env:TEMP\catalogue-image-audit.db"
.\.venv\Scripts\python.exe -m app.metaforge_images --database "$env:TEMP\catalogue-image-audit.db" .\provider-cache\metaforge-gta6.json
```

The audit matches existing weapons by their imported slug, not their display
name. It reports the weapon ID, slug and canonical HTTPS URL for each valid
`gta-6/progress/weapons/<slug>.webp` reference. Missing or invalid references
produce a nonzero exit code. This checks references offline: it does not fetch
images, confirm HTTP availability or grant permission.

The [API usage rules](https://metaforge.app/api-access) permit attributed use
of game data. They don't expressly grant direct embedding of GTA VI images;
the [Terms of Service, section 7](https://metaforge.app/terms) state that game
images belong to their respective owners. Keep placeholders until there is
explicit, documented permission covering these assets and third-party embedding.
Once cleared, follow the [image loading workflow](docs/catalogue-loading.md#loading-cleared-hosted-images).

For future refreshes, fetch from a backend or offline tool and cache the
response locally. Send an identifying `User-Agent` such as
`GTA6WeaponBuilder/1.0`, follow MetaForge's rate limits, and respect
`Retry-After` on HTTP 429. If a key is used, keep it in backend-only
configuration and send it as `X-API-Key`; never put it in React or a
`VITE_` variable. The browser should keep using our catalogue API, not
call MetaForge on page loads.

## Current limitations

- The app does not fetch or independently verify evidence. MetaForge
  information is community sourced, not verified in game. Someone must review
  sources and load verified records. Without evidence, values and permissions
  are unavailable.
- The imported snapshot lacks Fire rate, game version, platform and verified
  attachment effects; only some options have numerical notes for estimates. Updating changed MetaForge
  values needs an approved refresh workflow.
- A combination's verified effects must be recorded for that exact set;
  individual verified effects are never combined. Community estimates add
  MetaForge notes together, but leave the combination unverified. Verified comparisons require the same verified
  scale. Community comparisons never mix with verified ratings and have no
  supported winner direction. Equal values show **No difference**. Bar-only ratings are
  displayed as text, not estimated.
- Builds are not saved or shared. The backend has an automated test suite;
  frontend workflow checks use a browser with an isolated fictional catalogue.
