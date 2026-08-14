# Architecture And Data Flows

## Runtime Components

| Component | Responsibility |
| --- | --- |
| FastAPI application | REST API, auth resolution, static UI, WebSockets, background loops |
| SQLAlchemy operational database | Canonical low-latency editing state within an app instance/deployment |
| Production static UI | Spreadsheet interface, forms, access dialogs, automations, AI commands |
| WebSocket connection manager | Same-process presence and edit/status broadcasts |
| Databricks state store | Durable full snapshots and small feature deltas; cross-instance state pull |
| Databricks publisher | Wide Delta table per sheet for governed analytics |
| Sync worker loop | Claims coalesced pending jobs and publishes asynchronously |
| Automation loop | Runs interval-based rules and records runs |
| Email outbox worker | Sends queued automation messages from a Databricks notebook runtime |

## Startup Sequence

The lifespan handler in `backend/app/main.py` performs this sequence:

1. Create/upgrade compatible database tables when `SMARTPAGE_AUTO_CREATE_DB=true`.
2. Restore the latest Databricks operational snapshot when configured. The deployed configuration currently forces this check on startup.
3. Start the Databricks state pull/push loop.
4. Start the 10-second sheet sync loop when catalog publishing is enabled.
5. Start the scheduled automation loop when email/automation execution is enabled.
6. Serve `/` and `/assets/*` with no-cache headers.

All loops are in the FastAPI process. A standalone sync runner is also available through `python -m app.worker`.

## Cell Edit Lifecycle

```mermaid
sequenceDiagram
    participant B as Browser
    participant API as FastAPI
    participant DB as Operational DB
    participant WS as WebSocket peers
    participant State as Databricks state
    participant Delta as Sheet Delta table

    B->>API: POST /api/sheets/{id}/cells/batch
    API->>DB: Validate and upsert cells
    API->>DB: Recalculate formulas
    API->>DB: Coalesce pending sync job
    API->>DB: Write audit event and commit
    API-->>WS: cells.updated
    API-->>B: Updated cells and queued status
    API->>State: Mark dirty; delayed snapshot flush
    Note over API,Delta: Background sync loop, normally within about 10 seconds
    API->>Delta: Acquire lease, stage rows, MERGE, delete stale rows
    API-->>WS: sync.status
```

The batch endpoint accepts up to 5,000 edits. A cell's `version` increments on every update, but the request does not carry an expected version. Concurrent writes therefore use commit order/last-write-wins rather than compare-and-swap conflict detection.

## Operational Durability Flow

`backend/app/services/databricks_state.py` serializes all operational models into JSON. Large payloads are split into chunks before insertion.

The main tables are configured from these base names:

- `smartpage_app_state`
- `smartpage_app_state_chunks`
- `smartpage_app_state_changes`
- `smartpage_app_state_changes_chunks`

Full snapshots include tenants, users, memberships, grants, workspaces, projects, sheets, columns, rows, cells, views, forms, submissions, automations, runs, audit events, and sync jobs. Smaller form and automation deltas can be appended without replacing the full snapshot.

Incoming state is merged by primary key and timestamps. Audit tombstones prevent a newer snapshot from accidentally resurrecting deleted workspaces, projects, sheets, rows, columns, forms, or automations.

## Catalog Publishing Flow

The publisher is intentionally separate from operational persistence:

1. Determine the desired physical table name from workspace, project, and sheet.
2. Choose a full reconciliation for initial/structural syncs or changed rows for ordinary cell edits.
3. Acquire a per-table Delta lease in `smartpage_sync_locks`.
4. Ensure the target, metadata, and history tables exist.
5. Add missing columns explicitly.
6. Create a uniquely named staging table.
7. Insert only rows containing data.
8. `MERGE` by `sheet_id + row_id`.
9. Delete removed/empty rows and clear values in stale dynamic columns.
10. Update `smartpage_sheets` and append `smartpage_publish_history`.
11. Drop staging and release the lease.

Delta metadata/concurrent-append errors are retried with jitter. If another app instance owns the lease, the job returns to `pending` and the sheet status becomes `waiting`.

## Multi-User Model

### Same App Process

Updates and presence are broadcast immediately through the in-memory `ConnectionManager`. Presence is scoped by sheet and includes the active cell.

### Different App Processes

WebSocket registries are not shared. Cross-process visibility relies on the Databricks live-change/state pull loop. The deployed values are a 5-second pull, a 20-second full-state push interval, and a 1-second dirty flush delay.

### Practical Limitation

SQLite plus Databricks snapshots provides recovery and eventual cross-instance convergence, but it is not equivalent to a single transactional shared database. For sustained multi-instance use, configure managed Postgres as the operational database. Keep Databricks as durable state backup/governed publish target rather than relying on Delta snapshots as the only coordination mechanism.

## Authentication Flow

Identity resolution has this priority:

1. Clerk bearer JWT when `SMARTPAGE_AUTH_MODE=clerk`.
2. Databricks proxy headers: `X-Forwarded-Email`, `X-Forwarded-Preferred-Username`, and `X-Forwarded-User`.
3. Local SmartPage mock headers.
4. Local fallback user `local.user@smartpage.dev`.

`ensure_actor()` creates or refreshes the tenant, user, and membership records. Tenant-aware dependency helpers then load sheets and enforce access levels.

## Failure Isolation

- AI being unconfigured should only disable AI endpoints.
- Email provider failure records a failed automation run; it should not roll back the edit that triggered it.
- Catalog publish failure leaves operational edits intact and marks sync state failed/blocked/waiting.
- Databricks state failure leaves the local operational database usable but removes restart durability and cross-instance propagation.
