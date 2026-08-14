# Deploy SmartPage to Databricks Apps

Deploy the `backend/` directory as the Databricks App source. It already
contains the FastAPI app, the static spreadsheet UI, `app.yaml`, and
`requirements.txt`.

Do not deploy the repository root for the current no-build UI. The root has a
`package.json`, so Databricks would run Node build steps that are not needed for
the backend-served app.

## Quick Demo Deploy

1. In Databricks, create a custom app named `smartpage`.
2. Deploy from Git with source code path `backend`, or upload/sync the local
   `backend/` folder to a workspace folder.
3. Leave the default settings for a private demo. The app runs with mock auth,
   auto-creates tables, and uses local SQLite.

SQLite is useful for testing the hosted UI, but it is not durable enough for
real users because app filesystems can be replaced on redeploy or restart.
The checked-in Databricks app configuration also enables a Unity Catalog
state table named `smartpage_app_state`. That table stores SmartPage's
operational UI state so workspaces, projects, sheets, columns, rows, cells, and
views can be restored when the app restarts.

## CLI Deploy From A Workspace Folder

Run these commands from `backend/` after configuring the Databricks CLI:

```bash
databricks apps create smartpage --description "SmartPage spreadsheet app"
databricks sync --watch . /Workspace/Users/<your-email>/smartpage
databricks apps deploy smartpage --source-code-path /Workspace/Users/<your-email>/smartpage
```

The create step is only needed once. For later updates, run `databricks sync`
again and then run `databricks apps deploy`.

If app creation fails with a fallback policy error, your workspace requires a
serverless usage or budget policy. Ask a Databricks workspace admin for the
policy ID, then create the app with the policy:

```bash
databricks apps create smartpage \
  --description "SmartPage spreadsheet app" \
  --usage-policy-id <policy-id>
```

If your CLI version uses the older flag name, use `--budget-policy-id` instead
of `--usage-policy-id`.

## Git Deploy

Push the repo to your Git provider, then create or update the Databricks App
with that repository. During deploy, set the source code path to `backend`.

For GitHub auto-deploy, use a branch reference and source code path `backend`.

## Production Environment

Set these Databricks App environment variables before sharing with real users:

```env
DATABASE_URL=postgresql+psycopg://<user>:<password>@<host>:5432/<database>
SMARTPAGE_AUTO_CREATE_DB=true
SMARTPAGE_AUTH_MODE=clerk
CLERK_ISSUER=https://your-clerk-issuer
CLERK_JWKS_URL=https://your-clerk-issuer/.well-known/jwks.json
CLERK_AUDIENCE=
```

For Databricks sync to Unity Catalog, add:

```env
DATABRICKS_SYNC_ENABLED=true
DATABRICKS_SERVER_HOSTNAME=your-workspace.cloud.databricks.com
DATABRICKS_CATALOG=your_catalog
DATABRICKS_SCHEMA=smartpage
DATABRICKS_CREATE_NAMESPACE=false
SMARTPAGE_STATE_SYNC_ENABLED=true
SMARTPAGE_STATE_TABLE=smartpage_app_state
SMARTPAGE_CATALOG_IMPORT_ENABLED=true
```

## SmartPage AI

The AI ribbon uses the OpenAI SDK through the backend. It can call either the
OpenAI Responses API or an OpenAI-compatible Chat Completions endpoint such as
Databricks Model Serving.

```env
SMARTPAGE_AI_ENABLED=true
OPENAI_API_KEY=<OpenAI API key>
SMARTPAGE_AI_MODEL=gpt-5.5-mini
```

For the Example Organization Databricks serving endpoint model, use the Databricks PAT as the
API key and configure the Databricks base URL:

```env
SMARTPAGE_AI_ENABLED=true
OPENAI_API_KEY=<Databricks PAT>
SMARTPAGE_AI_BASE_URL=https://your-workspace.cloud.databricks.com/serving-endpoints
SMARTPAGE_AI_API_STYLE=chat_completions
SMARTPAGE_AI_MODEL=databricks-claude-opus-4-8
SMARTPAGE_AI_MAX_TOKENS=5000
```

For Databricks Apps, store the API key or Databricks PAT as a Databricks secret
and add it as an App Secret resource instead of putting it in source. The
checked-in `backend/app.yaml` reuses the existing `smartpage-access-token`
resource for Databricks Model Serving:

```yaml
env:
  - name: OPENAI_API_KEY
    valueFrom: smartpage-access-token
```

That resource already maps to scope `smartpage`, key `databricks-access-token`.
If you prefer a separate token for AI, create this secret:

```powershell
databricks secrets put-secret smartpage smartpage-openai-api-key
```

Then add an App Secret resource:

```text
smartpage-openai-api-key -> scope smartpage, key smartpage-openai-api-key, permission READ
```

Then add an App Secret resource named `smartpage-openai-api-key` and change the
`OPENAI_API_KEY` mapping to `valueFrom: smartpage-openai-api-key`.

The Databricks serving configuration in `backend/app.yaml` is:

```yaml
env:
  - name: SMARTPAGE_AI_ENABLED
    value: "true"
  - name: OPENAI_API_KEY
    valueFrom: smartpage-access-token
  - name: SMARTPAGE_AI_BASE_URL
    value: "https://your-workspace.cloud.databricks.com/serving-endpoints"
  - name: SMARTPAGE_AI_API_STYLE
    value: "chat_completions"
  - name: SMARTPAGE_AI_MODEL
    value: "databricks-claude-opus-4-8"
```

If the key is not present, the AI endpoints return `not_configured` and the
rest of SmartPage continues to work normally. The Databricks token owner also
needs permission to query the model serving endpoint.

Databricks Apps automatically provides `DATABRICKS_CLIENT_ID` and
`DATABRICKS_CLIENT_SECRET` for the app service principal. Add the SQL warehouse
as a Databricks App resource with key `sql-warehouse` and permission **Can use**.
`backend/app.yaml` maps that resource to `DATABRICKS_WAREHOUSE_ID`, and
SmartPage automatically connects through `/sql/1.0/warehouses/<warehouse_id>`.

If you are not using a Databricks App resource, set `DATABRICKS_HTTP_PATH`
manually instead. The app service principal still needs warehouse access plus
Unity Catalog permissions on the catalog and schema used for sync.

If you want SmartPage to sync with your personal Databricks token for everyone,
set `DATABRICKS_ACCESS_TOKEN`. When present, SmartPage uses that token before
the app service-principal OAuth credentials that Databricks Apps injects
automatically. This makes all sync work run as the token owner, regardless of
which user is using SmartPage. The token owner still needs SQL warehouse access
plus the Unity Catalog privileges below.

For Databricks Apps, do not paste the token directly into `app.yaml`. Store it
as a Databricks secret, add that secret as an App resource, and reference the
resource key with `valueFrom`:

```yaml
env:
  - name: DATABRICKS_ACCESS_TOKEN
    valueFrom: smartpage-access-token
```

The checked-in `backend/app.yaml` already expects a secret resource named
`smartpage-access-token`. In the Databricks App UI, add a Secret resource with
that exact resource key and grant the app **Can read** on the secret scope. Then
redeploy the app. If the resource key is missing or named differently, deploy or
startup will not have a token to use.

## Outlook Email Automations

SmartPage automations can send Outlook-compatible email from the sender name
**SmartPage Automation**. Databricks Apps cannot reach Example Organization's internal SMTP
relay directly, so the deployed app uses a Databricks email outbox table. A
Databricks notebook worker then sends queued messages from a notebook/cluster
runtime that can reach `smtp.example.com`.

```yaml
SMARTPAGE_EMAIL_ENABLED=true
SMARTPAGE_EMAIL_PROVIDER=databricks_outbox
SMARTPAGE_EMAIL_OUTBOX_TABLE=smartpage_email_outbox
SMARTPAGE_SMTP_FROM_EMAIL=smartpage@example.com
SMARTPAGE_SMTP_FROM_NAME=SmartPage Automation
```

Automation emails are sent only to the recipient addresses stored on the
automation rule. There is no global `MAIL_TO` list in SmartPage.

Upload and schedule `notebooks/smartpage_email_worker.py` as a Databricks
notebook. It reads pending rows from
`your_catalog.smartpage.smartpage_email_outbox` and sends each message with:

```python
with smtplib.SMTP("smtp.example.com", 25, timeout=30) as smtp:
    smtp.send_message(msg)
```

Run it on the same kind of notebook cluster where the SMTP relay test already
works. For near-real-time email, schedule the notebook every 1 minute, or run it
continuously from a workflow that loops externally.

If the internal relay becomes unavailable, the alternatives are an approved
authenticated SMTP service account or Microsoft Graph mail permissions.

### Microsoft Graph Mail Provider

If Outlook returns an error like `5.7.139 Authentication unsuccessful, basic
authentication is disabled`, the SMTP username/password path is blocked by
Exchange Online policy. Use Microsoft Graph instead.

Ask your Microsoft 365/Azure admin for an app registration with:

- Microsoft Graph application permission: `Mail.Send`
- Admin consent granted
- A client secret
- A sender mailbox or shared mailbox UPN for `SMARTPAGE_GRAPH_FROM_USER`

Store the Graph settings as Databricks secrets:

```powershell
databricks secrets put-secret smartpage smartpage-graph-tenant-id --string-value "<tenant-id>"
databricks secrets put-secret smartpage smartpage-graph-client-id --string-value "<application-client-id>"
databricks secrets put-secret smartpage smartpage-graph-client-secret
databricks secrets put-secret smartpage smartpage-graph-from-user --string-value "smartpage-automation@company.com"
```

Then add four Databricks App **Secret** resources:

```text
smartpage-graph-tenant-id      -> scope smartpage, key smartpage-graph-tenant-id, permission READ
smartpage-graph-client-id      -> scope smartpage, key smartpage-graph-client-id, permission READ
smartpage-graph-client-secret  -> scope smartpage, key smartpage-graph-client-secret, permission READ
smartpage-graph-from-user      -> scope smartpage, key smartpage-graph-from-user, permission READ
```

Finally set the app environment to:

```yaml
SMARTPAGE_EMAIL_PROVIDER=graph
SMARTPAGE_GRAPH_TENANT_ID=<secret resource smartpage-graph-tenant-id>
SMARTPAGE_GRAPH_CLIENT_ID=<secret resource smartpage-graph-client-id>
SMARTPAGE_GRAPH_CLIENT_SECRET=<secret resource smartpage-graph-client-secret>
SMARTPAGE_GRAPH_FROM_USER=<secret resource smartpage-graph-from-user>
```

Microsoft Graph sends from the mailbox in `SMARTPAGE_GRAPH_FROM_USER`, so name
that mailbox/shared mailbox **SmartPage Automation** if you want that exact
sender name in Outlook.

The app or token identity needs these Unity Catalog privileges:

```sql
GRANT USE CATALOG ON CATALOG your_catalog TO `<app-service-principal-or-user>`;
GRANT USE SCHEMA ON SCHEMA your_catalog.smartpage TO `<app-service-principal-or-user>`;
GRANT CREATE TABLE, MODIFY, SELECT ON SCHEMA your_catalog.smartpage TO `<app-service-principal-or-user>`;
```

Those same privileges are used by the operational state table
`your_catalog.smartpage.smartpage_app_state`. SmartPage writes a compact JSON
snapshot to this Delta table after successful mutating API requests and reads
the latest snapshot during startup if the local app database is empty. This is
separate from the per-sheet analytics tables; the analytics tables are for
querying sheet data, while `smartpage_app_state` is what keeps the UI tree from
disappearing after an app restart.

If your personal Databricks account can insert or modify tables but SmartPage
sync still fails with `USE SCHEMA`, the app is probably not using your personal
identity. Databricks Apps injects app OAuth credentials and SmartPage sync runs
as that app service principal unless `DATABRICKS_ACCESS_TOKEN` is configured.
Grant the privileges to the service principal shown in the sync error, or add a
token secret for a user that already has those schema privileges.

When the app runs in Databricks Apps, SmartPage reads the logged-in visitor from
the forwarded Databricks proxy headers: `X-Forwarded-Email`,
`X-Forwarded-Preferred-Username`, and `X-Forwarded-User`. Those headers override
the local mock user header, so the live-user pill and `/api/me` show the actual
Databricks account. Local development still falls back to
`local.user@smartpage.dev`.

With the values above, sheet publishes land in
`your_catalog.smartpage.dai_dna_smartpage_<workspace_name>_<sheet_name>` and
publish history lands in `your_catalog.smartpage.smartpage_publish_history`.

## Unity Catalog Table Naming

Each SmartPage sheet gets one Delta table. The physical table name is generated
from the workspace name and sheet name on sync:

```text
dai_dna_smartpage_<sanitized_workspace_name>_<sanitized_sheet_name>
```

For example, a sheet named `Budget 2026` inside workspace
`Finance Operations` publishes to:

```text
your_catalog.smartpage.dai_dna_smartpage_finance_operations_budget_2026
```

The generated table name is saved on the sheet as `databricks_table_name` and
is shown under the sheet title. Before the first sync, the UI shows the next
Unity Catalog table that will be used. If another synced sheet already owns the
exact same workspace/sheet table name, SmartPage appends the first eight
characters of the sheet ID to keep the physical Delta table unique.

The sync target can also be checked through the API:

```http
GET /api/sheets/{sheet_id}/sync/target
```

SmartPage also publishes this mapping table:

```text
your_catalog.smartpage.smartpage_sheets
```

Use it to see which workspace, project, and sheet owns each Delta table:

```sql
SELECT workspace_name, project_name, sheet_name, qualified_table_name, row_count, published_at
FROM your_catalog.smartpage.smartpage_sheets
ORDER BY published_at DESC;
```

Each sheet table includes these metadata columns before the spreadsheet data
columns: `tenant_id`, `workspace_id`, `workspace_name`, `project_id`,
`project_name`, `sheet_id`, `sheet_name`, `row_id`, `row_position`,
`cell_ids`, `column_ids`, `inserted_at`, and `updated_at`. `cell_ids` and
`column_ids` are JSON maps keyed by the physical spreadsheet column name, so a
wide analytics row can still be traced back to the SmartPage cell and column
records. `inserted_at` is the SmartPage row creation time, `updated_at` is the
latest row or cell edit time, and `published_at` is the Databricks sync-run
time.

SmartPage publishes only rows with at least one non-empty visible cell. Blank
placeholder rows that exist in the UI for data entry are not inserted into the
Delta table.

On each sheet sync, SmartPage recreates the per-sheet Delta table from the
current visible columns. This removes columns that were deleted in SmartPage
from the Databricks table schema on the next sync. Hidden columns remain hidden
from the publish output until they are unhidden.

If the SmartPage app database is empty, `SMARTPAGE_CATALOG_IMPORT_ENABLED=true`
allows the app to discover existing
`your_catalog.smartpage.dai_dna_smartpage_*` tables and load them back into the
UI. You can also trigger the same scan later from the Data tab with **Load
catalog sheets**, which calls `POST /api/sheets/imports/databricks` and imports
only tables that are not already linked to a local sheet.

Catalog import prefers the `smartpage_sheets` mapping table when present;
otherwise it uses the naming convention
`dai_dna_smartpage_<workspace>_<sheet_name>` and the table metadata columns to
group imported sheets into workspaces and projects. If a table has `column_ids`
but no `smartpage_sheets.column_metadata`, SmartPage still preserves those
column IDs while rebuilding the local sheet.

During sync, SmartPage still checks the `smartpage_sheets` metadata table and
runs `ALTER TABLE ... ADD COLUMNS` for any missing metadata fields before
upserting the mapping row. Per-sheet data tables are recreated instead of
altered so deleted spreadsheet columns disappear cleanly.

Do not set `spark.databricks.delta.schema.autoMerge.enabled` for the app or SQL
warehouse connection. That is a Spark session setting and Databricks SQL
warehouses can reject it with `[CONFIG_NOT_AVAILABLE]`. SmartPage handles schema
changes with explicit `ALTER TABLE ... ADD COLUMNS` statements instead.

## Runtime Files

- `backend/app.yaml` starts `python -m uvicorn app.main:app`.
- Databricks Apps sets the Uvicorn host and port automatically.
- `backend/requirements.txt` pins the Python packages installed at deploy time.
- `backend/.gitignore` keeps local virtualenvs, SQLite files, caches, and logs
  out of workspace uploads.
