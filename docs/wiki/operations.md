# Deployment And Operations

## Deployment Unit

Deploy the contents of `backend/`, not the repository root. That directory contains everything Databricks Apps needs:

- `app.yaml`
- `requirements.txt`
- `app/`
- Alembic files when needed

`app.yaml` starts:

```text
python -m uvicorn app.main:app
```

Databricks Apps supplies the host/port environment.

## Recommended CLI Deployment

Use a configured Databricks CLI profile. The current user has historically used profile `SRC`; make the profile explicit so deployment and secret/resource checks cannot silently use another workspace.

From the repository root:

```powershell
databricks workspace import-dir .\backend /Workspace/Users/<owner-email>/smartpage-runtime/app --overwrite --profile SRC
databricks apps deploy smartpage --source-code-path /Workspace/Users/<owner-email>/smartpage-runtime/app --profile SRC
```

The exact workspace folder may differ; keep a single canonical folder and record it in the handover checklist. The application already exists, so `databricks apps create smartpage` is not part of normal redeployment.

After deployment:

```powershell
databricks apps get smartpage --profile SRC
databricks apps get-deployment smartpage --profile SRC
databricks apps logs smartpage --profile SRC
```

Always wait for the deployment to reach `SUCCEEDED`, then hard-refresh the browser and verify the asset version from `backend/app/static/index.html` is live.

## Databricks App Resources

The app configuration expects resource keys referenced by `valueFrom`:

| Environment value | Expected resource purpose |
| --- | --- |
| `sql-warehouse` | SQL warehouse ID; app must have Can use |
| `secret` in current `app.yaml` | Secret containing the personal token reused for Databricks and AI |

Resource keys must match `valueFrom` exactly. Inspect the Databricks App UI before changing these names. A cleaner future configuration should use descriptive, separate resources such as `smartpage-access-token` and `smartpage-ai-token` even if they point to the same secret today.

## Current Hosted Environment

The checked-in `backend/app.yaml` enables:

- Unity Catalog sheet publishing,
- 10-second sync polling and a 60-second lock TTL,
- operational state snapshots/change pull,
- forced state restore at startup,
- catalog recovery import,
- AI through `databricks-claude-opus-4-8`,
- Databricks email outbox,
- the `SMARTPAGE_USERS` directory group.

It does not set `DATABASE_URL`, so the hosted operational database defaults to SQLite in the ephemeral app filesystem. Databricks operational state tables are therefore essential for restart/redeploy recovery.

## Secret Management

Do not expose secret values through CLI output, screenshots, logs, docs, or commits.

Typical secret operations:

```powershell
databricks secrets list-scopes --profile SRC
databricks secrets list-secrets <scope> --profile SRC
databricks secrets put-secret <scope> <key> --profile SRC
```

Entering a new secret does not automatically update a running app. Confirm the App resource still maps to the correct scope/key, then redeploy/restart. Tokens can expire or be revoked; rotate them before handover and test SQL, SCIM, model serving, and outbox separately because one token may have different permissions on each API.

## Unity Catalog Privileges

The effective principal needs:

- `CAN USE` on the SQL warehouse,
- `USE CATALOG` on `your_catalog`,
- `USE SCHEMA` on `your_catalog.smartpage`,
- `CREATE TABLE`, `MODIFY`, and `SELECT` on the schema,
- visibility/use of the configured model-serving endpoint for AI,
- SCIM API visibility for complete directory search when a personal token is used.

An app service principal and a personal token owner are different principals. Read `/api/sheets/{id}/sync/target` or the sync error before granting permissions.

## Email Job Deployment

Upload the worker notebook:

```powershell
databricks workspace import notebooks\smartpage_email_worker.py /Workspace/Users/<owner-email>/smartpage/notification_mail/smartpage_email_worker --language PYTHON --overwrite --profile SRC
```

The committed job settings are in:

- `jobs/dai_smartpage_email_worker.json`
- `jobs/dai_smartpage_email_worker_reset.json`

The active job name must start with `dai_`; it is currently `dai_smartpage_email_worker`. It is scheduled every minute with four task slots on the configured cluster. The worker notebook itself partitions emails by hash and claims rows, so empty slots should report no matching messages rather than fail.

When changing worker count, update every task's `worker_count` and give each task a unique zero-based `worker_slot`.

## Release Checklist

1. Review `git status` and remove generated deployment snapshots/temp files from the upload source.
2. Run backend tests.
3. Run `node --check backend/app/static/app.js`.
4. Exercise the backend-served UI locally, including a form URL.
5. Increment JS/CSS query versions in `backend/app/static/index.html` for UI changes.
6. Upload exactly `backend/` to the canonical workspace folder.
7. Deploy and wait for success.
8. Check app logs for schema/state restore errors.
9. Open `/api/me` and confirm the real Databricks user.
10. Confirm workspaces/sheets load and the WebSocket shows Live.
11. Edit a dummy cell and verify queued -> syncing -> synced.
12. Verify the expected `smartpage_sheets` mapping and Delta row.
13. Open an existing form, submit, and verify the row appears.
14. Create/test or inspect an automation and confirm outbox/worker state.
15. Search an expected access-group user and test a non-superuser permission path.

## Monitoring

### Application

Use Databricks App logs for startup, restore, SQL connector, SCIM, AI, and background-loop exceptions. The HTTP health endpoint only proves the process is responsive; it does not prove Databricks or email dependencies are healthy.

### Sync

Monitor:

- `sync_jobs` operational statuses,
- sheet `sync_status`,
- `smartpage_publish_history`,
- stale rows in `smartpage_sync_locks`,
- staging tables left after interrupted publishes.

A lock expires automatically, but a repeatedly conflicting lock table can still delay all sheets. Use the app logs and lock query before deleting anything manually.

### State Durability

Monitor successful recent complete snapshots in `smartpage_app_state_chunks`. A snapshot is usable only when all `chunk_count` chunks exist. The reader can fall back through the 25 newest snapshot IDs if the newest is incomplete.

### Email

Monitor outbox counts by status and the Databricks workflow run history. `pending` means the app queued it; it does not mean SMTP ran. `sending` with an old `claimed_at` is reset by the worker after 15 minutes.

## Backup And Recovery

### Before Risky Changes

- Record the latest successful operational snapshot timestamp.
- Export or clone critical Delta tables according to the team's governed backup policy.
- Capture the app resource/permission configuration without secret values.
- Keep the previous successful Databricks App deployment ID.

### Empty UI After Restart

1. Check app logs for state restore errors.
2. Query state chunks for a complete recent snapshot.
3. Confirm `SMARTPAGE_STATE_KEY` is unchanged (`global` by default).
4. Confirm the token/principal can select state tables.
5. Call `/api/state/pull?force=true` as an authenticated user if appropriate.
6. Use catalog import only if operational snapshots cannot be recovered; forms, grants, automation definitions, and formatting may not be reconstructable from sheet tables.

### Rollback

Redeploy the prior workspace snapshot/deployment. Do not delete current operational state tables as part of application rollback. If a code version cannot read a newer schema, restore into a copy/test target first and write a compatibility migration.

## Production Hardening Priorities

1. Move the operational database to managed Postgres shared by all app instances.
2. Separate Databricks SQL, SCIM, AI, and email credentials/resources by least privilege.
3. Add production-static-UI Playwright coverage; current E2E targets the React prototype.
4. Add structured logs/metrics and error tracking.
5. Add optimistic concurrency for cell updates.
6. Define a default-deny tenant access policy instead of the current no-grants-open compatibility behavior.
7. Put the repository under normal Git history; the current workspace has no commits and many untracked deployment artifacts.
