# SmartPage

SmartPage is a Smartsheet-like SaaS data entry app built with React, FastAPI,
local Postgres, Clerk authentication, realtime WebSockets, and batched
Databricks Unity Catalog publishing.

> Developer handover: start with [HANDOFF.md](HANDOFF.md), then use the
> [SmartPage Code Wiki](CODE_WIKI.md) for implementation detail.

## What is included

- React + TypeScript frontend using Glide Data Grid for the spreadsheet surface.
- FastAPI backend with SQLAlchemy models, Alembic migrations, typed cell
  validation, CSV import/export, and realtime sheet updates.
- Local Postgres through Docker Compose for operational editing data.
- Clerk-ready SaaS auth with a local mock auth fallback for development.
- Databricks sync worker scaffold using service-principal OAuth and the
  Databricks SQL Connector for Python.

The current application includes core grid data entry, formulas, formatting,
forms, automations, access controls, AI commands, imports/exports, realtime
updates, and governed Databricks publishing. Dashboards, attachments, Gantt,
and full enterprise administration remain outside the current scope.

Workspace and project names are editable from the sheet sidebar by
double-clicking the label.

## Repository layout

```text
backend/    FastAPI app, data model, migrations, tests, Databricks sync worker
frontend/   Vite React app, grid UI, realtime client, tests
e2e/        Playwright smoke test
```

## Local setup without Docker

1. Copy the environment template:

```powershell
Copy-Item .env.example .env
```

2. Install backend dependencies:

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
uvicorn app.main:app --reload --port 8000
```

The backend defaults to SQLite at `backend/smartpage.db` and creates tables at
startup for local development. Open `http://localhost:8000` for the no-build UI.

3. Optional full React/Vite frontend in a second terminal, when npm is available:

```powershell
cd frontend
npm install
npm run dev
```

The frontend runs at `http://localhost:5173` and the API runs at
`http://localhost:8000`.

## Optional Docker/Postgres setup

When Docker or managed Postgres is available, set `DATABASE_URL` to a Postgres
connection string, run `alembic upgrade head`, and start the backend normally.

## Authentication modes

Development defaults to mock auth:

```env
SMARTPAGE_AUTH_MODE=mock
```

In mock mode the frontend sends local development headers and the backend creates
a default tenant/user on demand.

For Clerk, set:

```env
SMARTPAGE_AUTH_MODE=clerk
CLERK_ISSUER=https://your-clerk-issuer
CLERK_JWKS_URL=https://your-clerk-issuer/.well-known/jwks.json
CLERK_AUDIENCE=
VITE_CLERK_PUBLISHABLE_KEY=pk_...
```

## Databricks sync

Local development can keep sync disabled:

```env
DATABRICKS_SYNC_ENABLED=false
```

To publish to Unity Catalog, set:

```env
DATABRICKS_SYNC_ENABLED=true
DATABRICKS_SERVER_HOSTNAME=
DATABRICKS_WAREHOUSE_ID=
# Or, for local/manual connector setup:
DATABRICKS_HTTP_PATH=
# Optional for local/single-user testing instead of service-principal OAuth:
DATABRICKS_ACCESS_TOKEN=
DATABRICKS_CLIENT_ID=
DATABRICKS_CLIENT_SECRET=
DATABRICKS_CATALOG=
DATABRICKS_SCHEMA=
```

When SmartPage runs as a Databricks App, add the SQL warehouse as an app
resource with key `sql-warehouse`; `backend/app.yaml` maps that resource into
`DATABRICKS_WAREHOUSE_ID`. SmartPage then uses
`/sql/1.0/warehouses/<warehouse_id>` automatically.

Do not set `spark.databricks.delta.schema.autoMerge.enabled` on the SQL
warehouse/app connection. SmartPage does explicit `ALTER TABLE ... ADD COLUMNS`
during sync, and SQL warehouses can reject that Spark-only setting.

For a shared Databricks App, prefer the app service principal and grant it the
needed Unity Catalog permissions. `DATABRICKS_ACCESS_TOKEN` is useful for local
or shared personal-token testing; when set, it takes precedence over app OAuth
credentials. Every sync then runs as the token owner for all SmartPage users,
and the token owner still needs warehouse access plus `USE CATALOG`,
`USE SCHEMA`, `CREATE TABLE`, `MODIFY`, and `SELECT`. The Databricks App config
expects a Secret resource with key `smartpage-access-token`.

For SmartPage email automations, the Databricks App queues messages to
`your_catalog.smartpage.smartpage_email_outbox`. Schedule
`notebooks/smartpage_email_worker.py` on a Databricks notebook cluster that can
reach Example Organization SMTP (`smtp.example.com:25`) to send them. See
[docs/databricks-app.md](docs/databricks-app.md#outlook-email-automations) for
the exact workflow. Microsoft Graph remains supported as a fallback if the
notebook SMTP worker is not allowed.

Run one sync pass:

```powershell
cd backend
python -m app.worker --once
```

Run continuously:

```powershell
python -m app.worker
```

## Host on Databricks Apps

Deploy `backend/` as the Databricks App source. That folder contains
`app.yaml`, `requirements.txt`, the FastAPI app, and the static UI currently
served at `http://localhost:8000`.

See [docs/databricks-app.md](docs/databricks-app.md) for the full deployment
steps, required environment variables, and production notes.

## Tests

Backend:

```powershell
cd backend
pytest
```

Frontend:

```powershell
cd frontend
npm test
```

E2E:

```powershell
npm run test:e2e
```
