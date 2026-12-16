# GTA 6 Weapon Builder

Initial setup: a React homepage and a separate FastAPI health endpoint. The
homepage does not call the API yet. There is no database or weapon data.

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

## Backend

Create the environment and install dependencies once:

```powershell
Set-Location .\backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In the same terminal, start Uvicorn:

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health). The response
should be `{"status":"ok"}`. Interactive API docs are available at
[http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs).

No virtual environment activation, environment variables, or database setup is
required. If a port is already in use, choose a free port in the relevant start
command and use that port in the browser.
