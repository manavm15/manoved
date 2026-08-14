# Local Development

## Supported Quick Start Without Docker

The default database is SQLite, so Docker is not required.

From the repository root:

```powershell
Copy-Item .env.example .env
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000/`. This is the production-style, backend-served UI.

The SQLite file location is relative to the process working directory. Running from `backend/` with `DATABASE_URL=sqlite:///./smartpage.db` creates/uses `backend/smartpage.db`. Running the same command from the repository root can point at a different file. Always start Uvicorn from `backend/` unless intentionally overriding `DATABASE_URL`.

## Environment Loading

`Settings` reads `.env` and `../.env`. When the server starts inside `backend/`, it can use either `backend/.env` or the repository-level `.env`. Do not commit tokens, passwords, client secrets, or personal access tokens.

Minimal local values:

```env
SMARTPAGE_ENV=development
SMARTPAGE_AUTH_MODE=mock
SMARTPAGE_AUTO_CREATE_DB=true
DATABASE_URL=sqlite:///./smartpage.db
DATABRICKS_SYNC_ENABLED=false
SMARTPAGE_STATE_SYNC_ENABLED=false
SMARTPAGE_AI_ENABLED=false
SMARTPAGE_EMAIL_ENABLED=false
```

The static UI always sends local mock headers, but Databricks forwarded headers override them in the hosted app.

## Optional React Prototype

The older React/Vite implementation can still be run for its own tests:

```powershell
cd frontend
npm install
npm run dev
```

It normally opens on `http://127.0.0.1:5173` and calls the API on port 8000. Work completed there will not appear in the deployed app unless it is separately built and wired into the backend deployment.

## Optional Postgres

The repository contains `docker-compose.yml`, but a Docker installation is optional. With any reachable Postgres instance:

```env
DATABASE_URL=postgresql+psycopg://smartpage:smartpage@localhost:5432/smartpage
```

Then run from `backend/`:

```powershell
alembic upgrade head
python -m uvicorn app.main:app --reload --port 8000
```

The app also calls `Base.metadata.create_all()` when auto-create is enabled. Use Alembic as the deliberate production schema history; the SQLite compatibility code is primarily for old local/app files.

## Useful Development URLs

| URL | Purpose |
| --- | --- |
| `http://127.0.0.1:8000/` | Production static UI |
| `http://127.0.0.1:8000/health` | Health check |
| `http://127.0.0.1:8000/docs` | Swagger UI |
| `http://127.0.0.1:8000/openapi.json` | Generated API contract |
| `http://127.0.0.1:8000/api/me` | Resolved user/tenant identity |

## Common Local Commands

```powershell
# Backend tests
cd backend
.\.venv\Scripts\python.exe -m pytest

# Backend lint
.\.venv\Scripts\python.exe -m ruff check app tests

# Validate production JavaScript syntax
node --check app\static\app.js

# Run one catalog sync job
python -m app.worker --once

# Run the separate sync worker continuously
python -m app.worker
```

## Resetting Local Data

Stop the server before moving or deleting a SQLite database. Confirm which `smartpage.db` is active first; the repository has historically contained more than one file because of different working directories. A reset removes local operational records, but a configured forced Databricks restore may repopulate them at the next startup.

For isolated tests, use the pytest fixtures rather than a developer database.
