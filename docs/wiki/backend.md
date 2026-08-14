# Backend And Data Model

## Module Map

| Path | Purpose |
| --- | --- |
| `app/main.py` | App creation, middleware, static mounting, background loops |
| `app/config.py` | Pydantic settings, defaults, derived configuration checks |
| `app/database.py` | Engine/session creation, auto-create, SQLite compatibility upgrades |
| `app/models.py` | SQLAlchemy models and enums |
| `app/schemas.py` | Pydantic API contracts and literals |
| `app/auth.py` | Clerk/Databricks/mock identity resolution and actor creation |
| `app/deps.py` | Typed FastAPI dependencies and tenant-aware sheet lookup |
| `app/realtime.py` | In-memory WebSocket/presence registry |
| `app/routes/` | HTTP and WebSocket endpoints grouped by feature |
| `app/services/grid.py` | Cell validation, formulas, default grid, audit, sync queueing |
| `app/services/databricks_state.py` | Operational snapshot/change persistence |
| `app/services/databricks_sync.py` | Governed per-sheet Delta publishing |
| `app/services/databricks_import.py` | Discovery/reconstruction from existing catalog tables |
| `app/services/automations.py` | Rule evaluation, sheet actions, and email providers |
| `app/services/permissions.py` | Access inheritance, SCIM directory lookup, superuser behavior |
| `app/services/forms.py` | Form-field attachment helpers |
| `app/services/csv_io.py` | CSV/XLSX import helpers |
| `app/services/exports.py` | CSV/XLSX/PDF export generation |

## Operational Data Model

All primary IDs are application-generated strings. Tenant ownership is explicit on top-level objects and is enforced in route dependencies/services.

| Table | Key relationships and role |
| --- | --- |
| `tenants` | Tenant name/slug and optional Clerk organization ID |
| `users` | Email, display name, optional Clerk user ID |
| `memberships` | User role within a tenant |
| `access_grants` | User access at workspace, project, or sheet scope |
| `workspaces` | Ordered tenant container; records creator |
| `projects` | Ordered workspace container; records creator |
| `sheets` | Project-owned sheet, saved Delta table name, sync status |
| `sheet_columns` | Name, type, order, width, options, required/hidden/deleted state |
| `sheet_rows` | Order, height, hidden/deleted state |
| `cell_values` | JSON value, display string, formatting, version, updater, timestamp |
| `views` | Saved filter/sort/hidden-column definitions |
| `sheet_forms` | Published form definition and historical-edit policy |
| `form_fields` | Form control mapping to a sheet column, choices, source links |
| `form_submissions` | Form-to-row mapping and submitting email |
| `automation_rules` | Trigger, conditions, action, recipients, schedule, last status |
| `automation_runs` | Immutable execution result/context records |
| `audit_events` | Behavioral history and deletion tombstones |
| `sync_jobs` | Pending/running/succeeded/failed/blocked publish queue |

Columns and rows use soft-delete fields during mutations, but the SQLite compatibility startup cleanup physically removes previously soft-deleted row/column records and their cells. Workspace/project/sheet deletion removes related operational records and writes audit tombstones for state reconciliation.

## API Groups

The generated OpenAPI document at `/openapi.json` is the precise contract. This is the maintenance map.

### Identity And Health

- `GET /health`
- `GET /api/me`

### Workspaces And Projects

- `GET /api/workspaces`
- `POST /api/workspaces`
- `PATCH/DELETE /api/workspaces/{workspace_id}`
- `POST /api/workspaces/{workspace_id}/projects`
- `PATCH/DELETE /api/workspaces/{workspace_id}/projects/{project_id}`

Listing can import catalog sheets when the local actor has no state. Creating a workspace also creates its `General` project. Renaming a workspace/project attempts to rename linked Delta tables and queues reconciliation.

### Sheets And Grid

- `GET/POST /api/sheets`
- `GET/PATCH/DELETE /api/sheets/{sheet_id}`
- `POST /api/sheets/{sheet_id}/duplicate`
- `GET /api/sheets/{sheet_id}/grid`
- Column create/batch/update/delete/unhide routes
- Row create/update/delete/batch-delete/unhide routes
- `POST /api/sheets/{sheet_id}/cells/batch`
- Saved view list/create/update routes
- CSV/XLSX import routes
- CSV/XLSX/PDF export routes
- `GET/POST /api/sheets/{sheet_id}/sync`
- `GET /api/sheets/{sheet_id}/sync/target`
- `POST /api/sheets/imports/databricks`

### Forms

- `GET/POST /api/sheets/{sheet_id}/forms`
- `GET /api/sheets/{sheet_id}/form-source-columns`
- `GET/PATCH/DELETE /api/forms/{form_id}`
- `GET /api/forms/public/{token}`
- `POST /api/forms/public/{token}/submissions`
- `GET /api/forms/public/{token}/submissions/mine`
- `PATCH /api/forms/public/{token}/submissions/{submission_id}`

### Automations

- `GET/POST /api/sheets/{sheet_id}/automations`
- `GET /api/sheets/{sheet_id}/automations/email-status`
- `PATCH/DELETE /api/sheets/{sheet_id}/automations/{automation_id}`
- `POST /api/sheets/{sheet_id}/automations/{automation_id}/test`

### Access

- `GET /api/access/users?query=...`
- `GET/POST /api/access/{scope_type}/{scope_id}`
- `POST /api/access/{scope_type}/{scope_id}/share`
- `DELETE /api/access/{scope_type}/{scope_id}/{grant_id}`

### AI And State

- `GET /api/ai/status`
- `POST /api/ai/formula`
- `POST /api/ai/agent`
- `GET /api/state/pull`
- `WS /ws/sheets/{sheet_id}`

## Column Types And Validation

Supported types are:

`text`, `number`, `float`, `list`, `date`, `datetime`, `email`, `currency`, `checkbox`, `single-select`, `multi-select`, `contact`, and `url`.

Important normalization rules in `services/grid.py`:

- `number` requires a whole numeric value.
- `float` and `currency` store numbers; currency display is formatted in dollars.
- `date` stores ISO `YYYY-MM-DD` and may render through `column.options.date_format`.
- Month/year text including `Jun/25`, `Sept/25`, `06/25`, and long month names is accepted and normalized to the first day of that month.
- `datetime` accepts ISO and a defined set of US-style date/time formats.
- `single-select` must match a configured choice when choices exist.
- `list` and `multi-select` accept arrays or comma-separated values and validate each choice.
- `email`/`contact` use a basic email pattern.
- `url` requires `http` or `https` and a host.
- Any value beginning with `=` is stored as a formula before ordinary type validation.

Dropdown choices are stored on the column in `sheet_columns.options.choices`; this makes the choices apply to the full column and lets them survive reload/state restore.

## Formula Engine

Formulas are stored as cell values. After a cell batch is applied, `evaluate_formulas()` recalculates formula cells and returns any changed results with the response/broadcast.

Supported functions include:

`ABS`, `AND`, `AVERAGE`, `AVG`, `CONCAT`, `CONCATENATE`, `COUNT`, `CURRENTDATE`, `CURRENTDATETIME`, `CURRENTTIME`, `DATE`, `DATEFORMAT`, `FALSE`, `FORMATDATE`, `HOUR`, `IF`, `LEN`, `LOWER`, `MAX`, `MIN`, `MINUTE`, `MONTH`, `NOT`, `NOW`, `OR`, `ROUND`, `SECOND`, `SUM`, `TIME`, `TODAY`, `TRIM`, `TRUE`, `UPPER`, and `YEAR`.

The evaluator also supports arithmetic, comparison operators, cell references, and rectangular ranges. Examples:

```text
=A1+B1
=SUM(A1:A10)
=IF(C2>0,"Open","Closed")
=DATEFORMAT(TODAY(),"MM/YY")
=YEAR(D4)
```

Cross-sheet references use Excel-style `sheet!cell` syntax. A quoted name is safest when it contains spaces:

```text
='Product Master'!A2
=SUM('Demand Inputs'!B2:B20)
```

Resolution can use sheet name and the workspace/project/sheet context assembled by `evaluate_formulas()`. Circular and invalid references render formula errors rather than executing arbitrary code. The expression is translated to a constrained Python AST evaluator; do not replace it with `eval()`.

## Cell Concurrency

`CellEdit` includes an optional `client_id`, but no expected cell version. `upsert_cell()` increments `version` on update. This gives clients a change indicator, not optimistic locking. A future true conflict workflow should add an expected version or operation ID and return `409 Conflict` on mismatch.

## Audit And Sync Queue

Mutating routes write `audit_events` for structural and behavioral changes. These records are used for:

- user/activity history,
- determining full versus changed-row catalog publishes,
- recovering deletions through state tombstones,
- identifying deleted row IDs for Delta cleanup.

`queue_sync_job()` sets the sheet status to `queued` and reuses an existing pending job for that sheet. If the current job is already running, a new pending job can be created, ensuring edits made during a publish are handled by a follow-up run.

## WebSocket Contract

Connect to `/ws/sheets/{sheet_id}`. Clerk tokens can be passed through the `token` query parameter. The server accepts:

- `ping` and replies with `pong`
- `presence.update` with `active_cell`

Server-originated events used by the UI include:

- `presence.updated`
- `cells.updated`
- `row.created`
- `row.updated`
- `column.updated`
- `sync.status`
- `automation.runs`

The exact shape is assembled in route handlers. Adding a new event requires both a backend broadcast and a handler in `connectRealtime()` in the production `app.js`.

## Database Evolution

There are two schema mechanisms:

- Alembic migrations under `backend/alembic/` for controlled Postgres evolution.
- `ensure_database_schema()` plus SQLite `ALTER TABLE ADD COLUMN` compatibility logic for old local/app SQLite files.

For a new field:

1. Update the SQLAlchemy model.
2. Update its Pydantic schemas.
3. Add an Alembic migration.
4. Add SQLite compatibility logic if old SQLite deployments must be upgraded in place.
5. Add the model/field to Databricks state serialization if it is a new model; existing model columns are discovered automatically.
6. Add tests for create, reload, state restore, and deletion behavior.
