# SmartPage Developer Wiki

This wiki is written for the engineer taking ownership of SmartPage. It focuses on where behavior lives, how state moves, how the hosted app is deployed, and which design constraints are easy to miss.

## Ten-Minute Orientation

1. Run `backend/app/main.py`. It creates the FastAPI application, mounts the static UI, and starts the sync, state, and automation loops.
2. Open `backend/app/static/app.js`. This is the production frontend. It is a single no-build application with centralized state, rendering, event delegation, grid virtualization, and API/WebSocket clients.
3. Read `backend/app/routes/sheets.py` and `backend/app/services/grid.py` for the main edit path.
4. Read `backend/app/services/databricks_state.py` for durable UI state and cross-instance merging.
5. Read `backend/app/services/databricks_sync.py` for per-sheet Delta publishing.
6. Read `backend/app/routes/forms.py`, `backend/app/services/automations.py`, and `backend/app/services/permissions.py` for the major feature modules.

## Source Of Truth

| Concern | Primary source |
| --- | --- |
| App startup and background loops | `backend/app/main.py` |
| Environment variables and defaults | `backend/app/config.py` and `backend/app.yaml` |
| Database tables | `backend/app/models.py` |
| API request/response shapes | `backend/app/schemas.py` |
| HTTP behavior | `backend/app/routes/` |
| Cell validation and formulas | `backend/app/services/grid.py` |
| Production browser behavior | `backend/app/static/app.js` |
| Production styling | `backend/app/static/styles.css` |
| Databricks state durability | `backend/app/services/databricks_state.py` |
| Per-sheet Delta publishing | `backend/app/services/databricks_sync.py` |
| Email dispatcher | `notebooks/smartpage_email_worker.py` |
| Deployed environment | `backend/app.yaml` |
| Regression coverage | `backend/tests/` |

## System Map

```mermaid
flowchart LR
    U["Browser user"] -->|"REST and WebSocket"| A["FastAPI app"]
    A --> O["Operational SQL database"]
    A --> W["In-memory sheet WebSockets"]
    A --> S["Databricks operational state tables"]
    A --> Q["Sync jobs"]
    Q --> D["Per-sheet Delta tables"]
    A --> E["Email outbox Delta table"]
    E --> N["Databricks notebook worker"]
    N --> M["Internal SMTP relay"]
    A --> L["Databricks model serving or OpenAI"]
```

## Important Boundaries

### Production UI Versus React Prototype

`backend/app/static/` is deployed. `frontend/` is not bundled into the Databricks App by the current configuration. The root Playwright test still targets the React/Vite implementation, so it is not a complete acceptance test for the production UI.

### Operational State Versus Analytics Tables

SmartPage writes two different kinds of data to Unity Catalog:

- Operational state tables preserve the UI hierarchy and application records across app restarts and help app instances exchange changes.
- Per-sheet analytics tables expose non-empty sheet rows in a query-friendly wide Delta format.

Publishing a sheet does not create the operational workspace tree. Restoring the workspace tree does not mean the sheet analytics table is current.

### Realtime Versus Catalog Sync

WebSockets are the immediate update path for users connected to the same FastAPI process. Databricks state polling is the cross-instance path. Per-sheet Delta publishing is asynchronous and is not the live edit engine.

## Wiki Pages

- [Architecture](architecture.md): components, request lifecycle, data flows, and concurrency model
- [Local development](local-development.md): environment setup and run commands without Docker
- [Backend](backend.md): models, routes, validation, formulas, audit, and realtime contracts
- [Production UI](production-ui.md): state, rendering, grid internals, interactions, and maintenance guidance
- [Databricks](databricks.md): table naming, snapshots, merge publishing, locks, imports, and privileges
- [Features](features.md): forms, automations/email, permissions/directory lookup, and AI
- [Operations](operations.md): Databricks App deployment, resources, secrets, monitoring, and recovery
- [Testing](testing.md): test commands, coverage map, troubleshooting, and known gaps
- [Handover checklist](handover-checklist.md): access, deployment, validation, and ownership transfer

## Documentation Caveat

The older root `README.md` and `docs/databricks-app.md` contain useful setup history, but some statements predate the current implementation. In particular, the active table prefix includes workspace, project, and sheet, and current publishing uses staging plus `MERGE`, not routine `CREATE OR REPLACE TABLE`.
