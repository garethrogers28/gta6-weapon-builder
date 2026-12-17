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

In Vite development mode the frontend calls the backend at
`http://127.0.0.1:8000` by default. To use a
different address, copy `frontend\.env.example` to `frontend\.env.local` and
change `VITE_API_BASE_URL`, then restart Vite. `.env.local` is not committed.
The production build instead defaults to the origin that serves the page.

For cross-origin requests during development, the backend allows `http://127.0.0.1:5173` and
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
error on requests that need it. A replaced snapshot is read again on the next
request, so no restart is needed. When the backend starts, it may check MetaForge for an
updated snapshot in the background; see
[Refreshing MetaForge data](#refreshing-metaforge-data).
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
since changed in the snapshot (a [refresh](#refreshing-metaforge-data) holds such
changes for review instead). Claims that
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

### Refreshing MetaForge data

The backend checks MetaForge for an updated snapshot **at most once every 24
hours**. Each time Uvicorn starts (including development reloads), a
background thread reads when the last successful check happened:

- fewer than 24 hours ago: the existing snapshot is used and nothing is requested;
- 24 hours or more ago, or never: one request is made to
  [the database endpoint](https://metaforge.app/api/gta-6/database).

The API answers requests straight away; the check never delays startup. Its
summary appears in the Uvicorn terminal. React never contacts MetaForge.

To start the backend without the automatic check (for example a development
server that should not touch `provider-cache`), set this before starting
Uvicorn:

```powershell
$env:METAFORGE_AUTO_REFRESH = "off"
```

The manual commands below still work with the switch off.

To check now, or to preview what a check would change, run from `backend`:

```powershell
.\.venv\Scripts\python.exe -m app.refresh_metaforge --force
.\.venv\Scripts\python.exe -m app.refresh_metaforge --dry-run
```

`--force` skips the 24-hour interval. `--dry-run` downloads and reports every
difference, testing the import against a temporary copy of the database, but
never changes the snapshot, database or refresh record. Both still honour a
MetaForge `Retry-After` instruction. To rehearse against copies, add
`--database <copy.db> --snapshot <copy.json>`. Exit codes: `0` success or
skipped, `1` failed, `2` held for review.

**What a check does.** The response is downloaded into a temporary file in
`provider-cache`, then validated with the same rules as `app.metaforge`.
Records are matched with the active snapshot by provider slug, and the
summary reports new, changed, missing, duplicate and rejected records,
category changes, effect-note changes and information that was previously
unavailable. Then:

- **Unchanged response:** nothing is written except the check time.
- **New community claims only** (or changes to information that is never
  stored, such as effect notes and categories): the new claims are imported
  through the add-only loader, the old snapshot is kept as
  `metaforge-gta6.previous.json`, and the download replaces the active
  snapshot in a single file rename. Both happen while the database is
  exclusively locked, and API requests read the snapshot inside a database
  read transaction, so a request sees either the old data or the new data,
  never a mix. Requests arriving during this brief step wait for it. If the
  rename or the commit fails, the snapshot is restored and the import rolled
  back.
- **Needs review:** if a record is rejected, a stored MetaForge value has
  changed, or an imported claim is no longer supplied, nothing is applied.
  The existing snapshot and catalogue stay in use. The download is saved as
  `metaforge-gta6.pending.json`, with details in
  `metaforge-refresh-report.txt`. The schema keeps each claim as a permanent
  evidence record, so a changed provider value cannot be updated in place
  without weakening the evidence rules. A reviewer decides what to do, for
  example by recording a `rejected` review of the outdated claim. The check
  still counts as completed, so MetaForge isn't requested on every restart.

Imported claims remain unreviewed community evidence. Existing evidence,
reviews and verified records are never changed or promoted.

**Cache files** (all in the Git-ignored `backend\provider-cache\`):

| File | Purpose |
| --- | --- |
| `metaforge-gta6.json` | Active snapshot |
| `metaforge-refresh.json` | Last successful and failed check times (UTC) and any retry instruction |
| `metaforge-refresh.lock` | Present while a check runs; stops a second simultaneous check |
| `metaforge-gta6.previous.json` | Snapshot replaced by the last applied refresh |
| `metaforge-gta6.pending.json` | Download held for review |
| `metaforge-refresh-report.txt` | Full report of the last applied or held refresh |

**Requests and failures.** Requests send the `User-Agent`
`GTA6WeaponBuilder/1.0`, verify HTTPS certificates, and time out after 30
seconds without data or 120 seconds overall. There are no automatic retries. If
MetaForge is unreachable, times out, returns an HTTP error or invalid JSON,
or changes its response structure, the existing data stays in use, a warning
is logged, and the failure time is recorded. Automatic checks then wait the
full 24 hours before trying again; use `--force` to retry sooner. On HTTP 429 the `Retry-After` time is
honoured, even by `--force`. If you have a MetaForge key, set
`METAFORGE_API_KEY` in the backend's environment; it is sent as `X-API-Key`
and never logged. Never put it in React or a `VITE_` variable.

**Troubleshooting.**

- *"Skipped: another MetaForge refresh is already running":* wait for it to
  finish. A lock older than 15 minutes is treated as abandoned and removed.
- *"Failed: …":* read the reason, then retry later with `--force`. Nothing was changed.
- *"Held for manual review":* read `metaforge-refresh-report.txt` and review
  the listed claims; delete `metaforge-gta6.pending.json` when done.
- *Restore the previous snapshot:* copy `metaforge-gta6.previous.json` over
  `metaforge-gta6.json`. Imported claims remain in the database, so a later
  refresh recognises them.
- *Check again now:* delete `metaforge-refresh.json`, or use `--force`.

## Deploying to Railway

Use one Railway service for both FastAPI and the React build. Configure it
as follows when deployment is approved:

| Railway setting | Value |
| --- | --- |
| Source root | `/` (repository root, not `frontend` or `backend`) |
| Builder | Dockerfile, auto-detected at the root |
| Custom build, pre-deploy and start commands | Leave unset. The Dockerfile builds the frontend and starts Uvicorn with one worker and no reload. |
| Replicas | `1` |
| Persistent volume mount path | `/data` |
| Health check path | `/health` |

Set these service variables (the first two also have these defaults in the
image):

| Variable | Value or purpose |
| --- | --- |
| `CATALOGUE_DATABASE_PATH` | `/data/catalogue.db` |
| `METAFORGE_SNAPSHOT_PATH` | `/data/provider-cache/metaforge-gta6.json` |
| `PORT` | Leave to Railway. Uvicorn listens on `0.0.0.0` and uses the injected port (fallback `8000` outside Railway). |
| `METAFORGE_API_KEY` | Optional. If needed, set it only as a Railway service secret. |
| `METAFORGE_AUTO_REFRESH` | Leave unset for normal deployment. Use `off` only when intentionally disabling startup checks. |

Do not set `VITE_API_BASE_URL` for this deployment. The compiled site and API
share one origin and need no production CORS exceptions.

1. Connect the repository to the service, attach the volume **before the
   first deployment**, and apply the settings above. No database or snapshot
   upload is required for a fresh catalogue.
2. Deploy, then generate a public domain in the service's networking
   settings. Check `/health` and open `/` to verify the site loads. Watch the
   deployment logs for the MetaForge refresh summary.
3. On startup, the service creates the storage directories and initialises
   SQLite if the database is missing. It validates an existing database
   without overwriting it; an invalid database stops startup. The existing
   background refresh validates the provider download and adds eligible
   community claims through the same importer as local refreshes.
4. `/health` confirms that the API is serving; it does not wait for MetaForge
   or guarantee the catalogue is populated. If the provider is down on the
   first start, the site serves an empty catalogue. Existing data stays
   available on later deployments. Automatic checks run on startup and
   respect the 24-hour interval, including after failed attempts. To retry
   sooner when the provider is available, open a shell **inside the running
   service** and run one of these commands. Both use the configured volume
   paths and respect `Retry-After`.

   ```sh
   python -m app.refresh_metaforge --force
   python -m app.refresh_metaforge --dry-run
   ```

The database, snapshot, refresh state, reports and previous snapshot stay on
the volume across redeployments. Keep the same volume attached. To bring over
an existing catalogue with its evidence, back up and restore the database and
matching snapshot together; never replace the live database while the service
is running. A deployment with an attached volume can briefly interrupt
service while Railway transfers the mount.

For local development, the default data paths and the separate Vite and
Uvicorn commands above still work. For a container smoke test from the
repository root, use a **new disposable volume**, not a mount of local data:

```powershell
docker build -t gta6-weapon-builder:local .
$testVolume = "gta6-verify-$([guid]::NewGuid().ToString('N'))"
docker volume create $testVolume
docker run --rm --name gta6-verify -e PORT=8000 -p 127.0.0.1:8000:8000 --mount "type=volume,source=$testVolume,target=/data" gta6-weapon-builder:local
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) and check `/health`.
Stop the container and repeat `docker run` with the same test volume to
check persistence. Then remove the disposable volume with
`docker volume rm $testVolume`.

## Current limitations

- The app does not fetch or independently verify evidence. MetaForge
  information is community sourced, not verified in game. Someone must review
  sources and load verified records. Without evidence, values and permissions
  are unavailable.
- The imported snapshot lacks Fire rate, game version, platform and verified
  attachment effects; only some options have numerical notes for estimates. A refresh
  holds changed MetaForge values for manual review; they are not updated in place.
- A combination's verified effects must be recorded for that exact set;
  individual verified effects are never combined. Community estimates add
  MetaForge notes together, but leave the combination unverified. Verified comparisons require the same verified
  scale. Community comparisons never mix with verified ratings and have no
  supported winner direction. Equal values show **No difference**. Bar-only ratings are
  displayed as text, not estimated.
- Builds are not saved or shared. The backend has an automated test suite;
  frontend workflow checks use a browser with an isolated fictional catalogue.
