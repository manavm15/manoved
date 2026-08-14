# Databricks Persistence And Sync

## Two Databricks Responsibilities

SmartPage uses the configured catalog/schema for two independent purposes:

1. **Operational durability and cross-instance exchange**: JSON snapshots/change payloads that reconstruct the app's relational state.
2. **Governed sheet publishing**: one wide Delta table per sheet for downstream SQL/analytics use.

Do not diagnose a missing workspace by looking only at a per-sheet table. The workspace hierarchy is restored from operational state or reconstructed through catalog import.

## Current Production Target

The checked-in `backend/app.yaml` targets:

```text
Host:    your-workspace.cloud.databricks.com
Catalog: your_catalog
Schema:  smartpage
```

The SQL warehouse is injected through a Databricks App resource named `sql-warehouse`. Credentials come from a secret resource or the app service principal, depending on configuration.

Never put a token value in this wiki, `app.yaml`, or source control.

## Credential Precedence

Connection setup follows this order:

1. `DATABRICKS_ACCESS_TOKEN` when present.
2. OAuth service-principal credentials from `DATABRICKS_CLIENT_ID` and `DATABRICKS_CLIENT_SECRET`.

When a personal token is configured, all users' catalog, state, AI, and outbox operations that reuse it run as the token owner. Interactive Databricks permissions are not automatically inherited by a Databricks App service principal.

The sync target endpoint exposes the effective label as `personal token` or `app service principal`:

```http
GET /api/sheets/{sheet_id}/sync/target
```

## Unity Catalog Objects

| Object | Purpose |
| --- | --- |
| `dai_dna_smartpage_dbrx_app_<workspace>_<project>_<sheet>` | Current per-sheet wide Delta table |
| `smartpage_sheets` | Sheet ID/name/scope to physical table mapping and column metadata |
| `smartpage_publish_history` | Append-only publish summaries |
| `smartpage_sync_locks` | Per-target lease rows for conflict-safe publishing |
| `smartpage_app_state` | Legacy/small full-snapshot representation |
| `smartpage_app_state_chunks` | Chunked full operational snapshots |
| `smartpage_app_state_changes` | Legacy/small operational changes |
| `smartpage_app_state_changes_chunks` | Chunked operational change stream |
| `smartpage_email_outbox` | Pending/sending/sent/failed automation email messages |
| `*__staging_<sheet>_<token>` | Ephemeral per-publish staging tables |

Names are configurable for the state, lock, and outbox tables.

## Per-Sheet Naming Convention

Current code uses this prefix:

```text
dai_dna_smartpage_dbrx_app
```

The generated name is:

```text
dai_dna_smartpage_dbrx_app_<sanitized_workspace>_<sanitized_project>_<sanitized_sheet>
```

Example:

```text
your_catalog.smartpage.dai_dna_smartpage_dbrx_app_supply_planning_general_product
```

Sanitization lowercases names, replaces non-alphanumeric characters with underscores, collapses repeated underscores, and prevents leading digits. If another local sheet already owns the same generated name, the first eight sheet-ID characters are appended. The final identifier is capped to the Databricks table-name limit used by the service.

The legacy prefix `dai_dna_smartpage_` is still recognized by catalog import. `smartpage_sheets` is preferred over parsing names because underscores make arbitrary names ambiguous.

## Wide Table Shape

Every per-sheet table begins with these system columns:

```text
tenant_id
workspace_id
workspace_name
project_id
project_name
sheet_id
sheet_name
row_id
cell_ids
column_ids
row_position
inserted_at
updated_at
published_at
```

Spreadsheet columns follow as `STRING` physical columns. Physical names are independently sanitized; duplicates receive `_2`, `_3`, and so on. `smartpage_sheets.column_metadata` preserves each SmartPage column ID, display name, physical name, type, position, width, and options.

`cell_ids` and `column_ids` are JSON maps keyed by physical column name. They allow a downstream row/field to be traced to SmartPage IDs.

Only rows with at least one non-empty visible cell are published. Empty placeholder rows remain operational UI rows and are not inserted into the analytics table.

## Incremental Versus Full Publish

`_publish_plan()` chooses:

- **Full reconciliation** for first publish or after structural audit events such as row/column changes, import, or scope/sheet rename.
- **Changed rows** for ordinary cell edits after a successful publish.

Changed rows are selected using row/cell `updated_at` later than the last successful sync. Deleted row IDs are recovered from audit events.

Both modes use a staging table plus `MERGE INTO` keyed by `sheet_id` and `row_id`. A full reconciliation also deletes target rows absent from staging. Incremental sync deletes explicitly removed/emptied rows.

## Schema Evolution Behavior

The publisher runs `CREATE TABLE IF NOT EXISTS`, describes existing columns, and uses explicit `ALTER TABLE ... ADD COLUMNS` for missing fields. It does not require the unavailable Spark setting `spark.databricks.delta.schema.autoMerge.enabled`.

Current evolution is additive. When a SmartPage column is deleted, its old physical Delta column is considered stale and its values are set to `NULL`; the physical column is not dropped. This avoids metadata-replacement conflicts but means a table can retain old empty columns. Consumers should use `smartpage_sheets.column_metadata` to determine the active columns.

Changing a SmartPage column's display name can create a new sanitized physical column and leave the prior one null. A future physical cleanup migration must be serialized and should not run during ordinary edit sync.

## Sync Lease And Retry

Before publishing, SmartPage creates/uses `smartpage_sync_locks` and acquires a lease for the qualified target table. A lock row contains:

- `lock_key`
- `owner_id` (`SMARTPAGE_INSTANCE_ID`)
- `expires_at`
- `updated_at`

The default TTL is 60 seconds. Expired locks are deleted, acquisition uses a conditional Delta `MERGE`, and ownership is verified after commit. If another owner remains, the sync job returns to pending and reports `waiting`.

Delta metadata and concurrent-append conflict markers are retried up to four times with jitter. This includes conflicts raised by the lock table itself. Repeated conflicts or privilege errors are classified into user-facing sync messages.

## Job Coalescing

Normal edits call `queue_sync_job()`:

- one existing `pending` job is reused per sheet,
- edits during a `running` job can create a follow-up pending job,
- the main loop wakes every 10 seconds,
- at most `SMARTPAGE_SYNC_MAX_JOBS_PER_TICK` jobs are claimed in one tick (currently 3),
- a database row lock with `skip_locked` protects job claims where supported.

The UI shows queued, syncing, synced, waiting, or failed without blocking editing.

## Operational State Tables

Full state serialization includes all core operational models. The JSON is split according to `SMARTPAGE_STATE_CHUNK_SIZE` (currently 700,000 characters) and appended with a snapshot ID, chunk order/count, state key, source/instance ID, and save time.

The state loop:

- pulls newer change records regularly,
- ignores its own already-seen state,
- merges records by primary key and timestamps,
- applies deletion tombstones first,
- writes full snapshots when local state is marked dirty,
- cleans old snapshots according to retention settings.

The deployed configuration currently uses:

```text
SMARTPAGE_STATE_PULL_SECONDS=5
SMARTPAGE_STATE_PUSH_SECONDS=20
SMARTPAGE_STATE_FLUSH_DELAY_SECONDS=1
SMARTPAGE_STATE_RETENTION_DAYS=14
SMARTPAGE_FORCE_STATE_RESTORE_ON_START=true
```

Because forced restore is enabled, validate state tables before redeploying a schema change that cannot read old snapshot payloads.

## Catalog Import And Recovery

`DatabricksCatalogImporter` discovers both current and legacy SmartPage table prefixes. It prefers rows in `smartpage_sheets`; otherwise it examines table metadata and names. Imports are idempotent for already-linked physical tables.

Automatic catalog import can run when an actor's local state is empty. The Data ribbon also exposes a manual catalog-load action.

Catalog import is a recovery mechanism, not a perfect replacement for operational snapshots. Wide tables do not contain every form, automation, permission, view, formatting, audit, or hidden empty-row detail.

## Required Privileges

The effective connection identity needs:

```sql
GRANT USE CATALOG ON CATALOG your_catalog TO `<principal>`;
GRANT USE SCHEMA ON SCHEMA your_catalog.smartpage TO `<principal>`;
GRANT CREATE TABLE, MODIFY, SELECT
ON SCHEMA your_catalog.smartpage TO `<principal>`;
```

It also needs `CAN USE` on the configured SQL warehouse. Databricks Apps network/resource policy must allow that warehouse and any referenced secret.

## Timestamp Behavior

Operational model timestamps are generated from application UTC time. Published timestamp parameters are normalized and converted through `SMARTPAGE_BACKEND_TIMEZONE`, currently `Europe/Amsterdam`, before SQL insertion. The browser displays recent form/sync times using the user's browser locale/time zone.

Avoid assuming that a naive SQLite timestamp and a Databricks `TIMESTAMP` carry the same zone metadata. New time-sensitive features should normalize to aware UTC in Python and convert only at display/publish boundaries.

## Useful Catalog Queries

```sql
SELECT workspace_name, project_name, sheet_name,
       qualified_table_name, row_count, published_at
FROM your_catalog.smartpage.smartpage_sheets
ORDER BY published_at DESC;
```

```sql
SELECT sheet_id, sheet_name, row_count, published_at
FROM your_catalog.smartpage.smartpage_publish_history
ORDER BY published_at DESC
LIMIT 100;
```

```sql
SELECT lock_key, owner_id, expires_at, updated_at
FROM your_catalog.smartpage.smartpage_sync_locks
ORDER BY updated_at DESC;
```

```sql
SELECT status, count(*) AS messages
FROM your_catalog.smartpage.smartpage_email_outbox
GROUP BY status;
```
