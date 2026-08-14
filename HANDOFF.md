# SmartPage Developer Handoff

This document is the shortest path from a fresh clone to a safe local run and a
Databricks Apps deployment. For implementation details, continue with
[CODE_WIKI.md](CODE_WIKI.md).

## 1. What Runs in Production

SmartPage is a FastAPI application with a backend-served JavaScript spreadsheet
UI. The deployed user interface is in `backend/app/static/`; it is not the React
prototype in `frontend/`.

The hosted architecture has three distinct data paths:

1. SQLAlchemy stores operational app state. SQLite is the local default and
   Postgres is supported through `DATABASE_URL`.
2. WebSockets and the Databricks live-state tables distribute changes across
   users and app instances.
3. The sync worker publishes governed per-sheet Delta tables to Unity Catalog.

Forms, form submissions, automations, permissions, workspaces, projects, sheets,
columns, rows, and formatting are part of the durable application state.

## 2. First Local Run

Requirements: Python 3.11 or newer. Node is only required for the legacy React
prototype and Playwright tests.

```powershell
Copy-Item .env.example .env
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000`. The template uses mock authentication, SQLite,
and disabled external integrations, so it starts without company credentials.

## 3. Configuration Contract

Never commit `.env`, personal access tokens, client secrets, SMTP passwords,
private keys, real workspace URLs, or exported databases. `.gitignore` blocks
the common local artifacts, but the final secret scan is still required.

Key settings:

| Area | Required settings |
| --- | --- |
| Database | `DATABASE_URL` |
| Databricks | `DATABRICKS_SERVER_HOSTNAME`, warehouse ID or HTTP path, catalog, schema, and OAuth or token credentials |
| Shared state | `SMARTPAGE_STATE_SYNC_ENABLED=true` plus Databricks settings |
| AI | `SMARTPAGE_AI_ENABLED=true`, `OPENAI_API_KEY`, model, base URL, and API style |
| Email | `SMARTPAGE_EMAIL_ENABLED=true` and the selected SMTP, Graph, or Databricks outbox settings |
| Access | `SMARTPAGE_ACCESS_GROUP_NAME`; optional `SMARTPAGE_SUPERUSER_EMAILS` |

The repository contains only empty or example values. Production values belong
in Databricks App resources, a secret scope, or the deployment environment.

## 4. Databricks Apps Deployment

`backend/app.yaml` is intentionally generic. Before deployment, configure these
resource keys for the target app or adapt the manifest to your environment:

- `sql-warehouse`
- `secret`
- `databricks-hostname`
- `databricks-catalog`
- `databricks-schema`
- `ai-base-url`
- `ai-model`
- `email-from-address`
- `access-group-name`

The app service principal needs SQL warehouse use plus the documented Unity
Catalog privileges. Prefer service-principal OAuth. If a shared token is used,
store it as a secret resource and rotate it outside Git.

Deploy the backend source after uploading it to the workspace:

```powershell
databricks workspace import-dir backend /Workspace/Users/<user>/smartpage --overwrite
databricks apps deploy <app-name> --source-code-path /Workspace/Users/<user>/smartpage
```

See [docs/databricks-app.md](docs/databricks-app.md) and
[docs/wiki/operations.md](docs/wiki/operations.md) for grants, health checks,
state restoration, sync monitoring, and rollback.

## 5. Email Worker

`notebooks/smartpage_email_worker.py` drains the Delta outbox. The job template
at `jobs/dai_smartpage_email_worker.json` contains explicit `REPLACE_WITH_*`
markers. Replace them in a deployment-only copy; do not commit real cluster IDs,
workspace paths, or recipients.

## 6. Verification Gate

Run these checks before every deployment or handoff:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check app tests
cd ..
node --check backend/app/static/app.js
npm --prefix frontend test
```

The React tests validate the prototype, while backend tests and the JavaScript
syntax check protect the currently deployed application. Run Playwright against
a local server for changes to end-to-end workflows.

At handoff, the React prototype's unit tests pass, but `tsc -b` still reports
legacy type/configuration errors. Treat migration or repair of `frontend/` as a
separate task; it is not used by the current Databricks Apps deployment.

## 7. Operational Checks

After deployment:

1. Confirm `/api/health` succeeds and `/api/me` reports the forwarded user.
2. Confirm workspaces and sheets restore after an app restart.
3. Edit one cell in two browser sessions and verify realtime propagation.
4. Confirm the sync toast reaches `Synced` and the Delta publish history updates.
5. Create, refresh, and submit a form; verify the row appears in its sheet.
6. Create an automation, refresh, and verify it remains in Manage automations.
7. Test access with a non-owner account before sharing the app broadly.

## 8. Known Design Boundary

Unity Catalog is the governed publish and durable shared-state layer, not the
low-latency grid editor. In-process WebSockets provide immediate updates within
one app instance; Databricks state polling reconciles separate instances. The
first sync and structural changes can require a full reconciliation, while
normal cell edits publish incrementally.

## 9. Ownership Transfer Checklist

- Confirm the target catalog, schema, warehouse, app resources, and owner group.
- Rotate any credentials that existed outside this repository.
- Assign a production superuser list explicitly; the code has no built-in user.
- Review the table naming convention and retention settings.
- Confirm the email worker's cluster networking and schedule.
- Record the deployed Git commit and app deployment ID in the release ticket.
- Keep generated deployment captures and local databases out of Git.
