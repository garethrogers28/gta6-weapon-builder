# GTA 6 Weapon Builder

A React catalogue, customisation builder and side-by-side comparison, backed
by FastAPI and SQLite. A newly initialised catalogue is empty. The repository
does not ship verified GTA 6 data or game artwork.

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
**Customise this weapon**. Only attachments confirmed as compatible can be
selected. Game-displayed values and verified calculations are labelled
separately. Open **Evidence and rating details** to inspect the sources.

For a side-by-side comparison, choose the game version and platform on the
catalogue page, then select **Compare builds** in the header. Both selectors list all weapons
confirmed for that context, regardless of catalogue search or category.
Choose the same weapon twice or two different weapons. Open **Edit attachments**
on either side, use **Reset selections** to clear its attachments, or choose
another weapon to replace that side. Collapsing the editor keeps the selection
and combination status visible. Leaving either the builder or the comparison
view, or reloading the page, clears its selections.

Each stat shows the calculated difference **A minus B** when supported.
A positive difference means A has the larger number, not necessarily the
better rating. Only verified directions allow a better rating to be highlighted.
There is no overall winner.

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
fictional or test data.

To run the complete backend test suite, from the `backend` directory:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The tests use Python's built-in `unittest` module, so nothing extra needs to
be installed. They use temporary and in-memory databases with clearly
fictional test rows, and never touch `backend\catalogue.db`.

Start Uvicorn:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health). The response
should be `{"status":"ok"}`. Interactive API docs are available at
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

No virtual environment activation or environment variables are required. If a
port is already in use, choose a free port in the relevant start command and
use that port in the browser.

The read-only catalogue API is available under `/catalogue`, for example
[http://127.0.0.1:8000/catalogue/weapons](http://127.0.0.1:8000/catalogue/weapons).
It reads `backend\catalogue.db`, so initialise the database first. With an
empty catalogue, every list endpoint returns `[]`. The endpoints, query
parameters and responses are described in
[docs/catalogue-api.md](docs/catalogue-api.md).

`POST /builds/evaluate` and `POST /builds/compare` read the catalogue without
saving either build. See
[docs/builds-api.md](docs/builds-api.md).

## Current limitations

- The app does not fetch or independently verify evidence. Someone must review
  sources and load catalogue records. Without verified evidence, values and
  permissions can be unavailable.
- A combination's effects must be verified for that exact set; individual
  effects are never combined. Numeric differences require a matching verified
  scale; a stat winner also requires verified direction. Bar-only ratings are
  displayed as text, not estimated.
- Builds are not saved or shared. The backend has an automated test suite;
  frontend workflow checks use a browser with an isolated fictional catalogue.
