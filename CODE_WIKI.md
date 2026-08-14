# SmartPage Code Wiki

This is the developer handover entry point for SmartPage. The wiki describes the code that is currently in this repository, including the backend-served production UI, Databricks operational state, per-sheet Unity Catalog publishing, forms, automations, access control, and AI commands.

For environment setup, deployment prerequisites, ownership transfer, and the
release checklist, read [HANDOFF.md](HANDOFF.md) first.

Start here:

1. [Wiki index](docs/wiki/README.md)
2. [Architecture and data flows](docs/wiki/architecture.md)
3. [Local development](docs/wiki/local-development.md)
4. [Backend and data model](docs/wiki/backend.md)
5. [Production UI](docs/wiki/production-ui.md)
6. [Databricks persistence and sync](docs/wiki/databricks.md)
7. [Forms, automations, access, and AI](docs/wiki/features.md)
8. [Deployment and operations](docs/wiki/operations.md)
9. [Testing and troubleshooting](docs/wiki/testing.md)
10. [Handover checklist](docs/wiki/handover-checklist.md)

## Read This First

The deployed Databricks App does **not** use the React app in `frontend/`. FastAPI serves the production UI directly from:

- `backend/app/static/index.html`
- `backend/app/static/app.js`
- `backend/app/static/styles.css`

The React/Vite tree is an older implementation and test surface. A developer changing the live application should begin in `backend/app/static/` unless the team has explicitly decided to migrate production back to React.

## Current Production Shape

- Runtime: FastAPI/Uvicorn from `backend/app.yaml`
- Production UI: no-build JavaScript/CSS served by FastAPI
- Operational database: SQLAlchemy; SQLite by default, Postgres supported
- Durable hosted state: chunked JSON snapshots and change records in Unity Catalog
- Analytics publish: one Delta table per sheet plus metadata/history tables
- Realtime: in-process WebSockets plus Databricks state polling across app instances
- Authentication: Databricks forwarded identity, Clerk JWT, or local mock headers
- AI: OpenAI Python SDK, currently configured for a Databricks serving endpoint
- Email: Databricks outbox plus a scheduled notebook SMTP worker

The public repository intentionally contains no organization-specific hostname,
catalog, schema, group, mailbox, user, cluster ID, or credential. Examples use
placeholders and production values must be supplied through environment or
Databricks App resources.

Updated from the repository state on 2026-08-14. When behavior and documentation disagree, executable code and tests take precedence.
