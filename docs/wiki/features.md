# Forms, Automations, Access, And AI

## Forms

### Definition Model

A `SheetForm` belongs to one sheet and has a stable `public_token`. It stores name, description, confirmation text, submit-button label, publish state, and historical-edit policy.

Each `FormField` maps to a `SheetColumn` and stores:

- user-facing label/help/placeholder,
- position, required, and hidden state,
- control type,
- strict date format,
- local choices,
- optional source sheet and source column.

Supported form control types are `auto`, `text`, `dropdown`, `checkboxes`, `typeahead`, `date`, and `date-text`.

### Column Coupling

Form fields are intentionally coupled to sheet columns:

- Renaming a field renames the mapped sheet column.
- A new field without `column_id` creates a new sheet column.
- A manually added sheet column is attached to existing forms by default and can be included/hidden in the builder.
- A choice list can update the target column's dropdown choices.
- Removing a field from a form does not delete the underlying sheet column.

Field labels must be unique because they also become sheet column names.

### Choice Sources

Dropdown, checkbox, and typeahead controls can source values from another SmartPage sheet column. The browser presents workspace, project, sheet, and column pickers so nontechnical users do not need physical Databricks table names.

The backend returns up to 5,000 unique non-empty source values. Source IDs are validated in the same tenant. The relationship is dynamic: rendering the form queries current source cells rather than copying the full list into the definition.

### Date Controls

`date` renders a browser calendar. `date-text` enforces the configured format exactly. Allowed tokens include month (`MM`, `MMM`, `MMMM`), day (`DD`), and year (`YY`, `YYYY`) with ordinary separators/spaces. A format must contain month and year.

For example, `MM/YY` accepts `06/25` and rejects `Jun/25`; `MMM/YY` accepts `Jun/25` and rejects `06/25`.

The stored cell value is ISO date text. The form formats it back into the configured display format during historical editing.

### Submission Flow

Submitting a published form:

1. Resolves the signed-in actor.
2. Validates required fields, choices, and strict date text.
3. Reuses the first empty form row when available or creates a row.
4. Upserts non-empty field cells.
5. Ensures `Submitted By` and `Changes` system columns exist.
6. Writes the current actor email and a creation log line.
7. Creates a `form_submissions` record that maps the form to the sheet row.
8. Recalculates formulas, queues catalog sync, writes audit, and broadcasts row/cell events.
9. Triggers `row_added` automations.

The form code does **not** create duplicate `Inserted At` or `Updated At` spreadsheet columns. Row/submission timestamps already exist in the operational model, and per-sheet Delta publishing exposes `inserted_at` and `updated_at` metadata.

### Historical Editing

Historical edit is configured per form with:

- `history_edit_enabled`
- `history_edit_window_days` (1 to 3,650, default 30)

Only the email that originally submitted a response can list/edit it. The cutoff uses the sheet row creation time and backend timezone. The endpoint can reconstruct missing `form_submissions` links from older rows when the `Submitted By` system cell matches the current user.

Updates append human-readable field changes to the `Changes` cell and update row/submission timestamps. They also recalculate formulas, queue sync, broadcast cell changes, and trigger `cell_changed` automations.

### Form Persistence

Definitions live in the operational SQL tables and are included in full Databricks state snapshots. Form create/update/delete also writes a small Databricks state change immediately. If Save reports that local state succeeded but durable state failed, check the SQL warehouse/token/catalog privileges and state-change tables before redeploying.

## Automations

### Rule Model

Supported trigger events:

- `cell_changed`
- `row_added`
- `sync_completed`
- `sync_failed`
- `scheduled`

Supported conditions:

- any,
- equals / not equals,
- contains,
- is empty / is not empty.

The flow builder stores richer condition arrays and `AND`/`OR` logic in `action_config`, while retaining the first/simple condition in dedicated model fields for compatibility. It can also store an else action.

Supported actions:

- send email,
- copy matching row,
- move matching row to the bottom,
- copy one column's value to another,
- paste a configured value into a target column.

The browser renders this as a trigger -> conditions -> action/else flow and provides a Manage Automations dialog for saved rules.

### Execution

Event-driven routes call `trigger_sheet_automations()` after committing the originating edit. Scheduled rules are polled by the in-process automation loop. Every attempt creates an `automation_runs` record and updates the rule's last-run status/message.

Automation definitions/runs are in full Databricks state snapshots. Rule create/update/delete/test also persists a focused change payload so rules survive app refresh/restart without waiting for the next full snapshot.

### Email Providers

The service supports:

1. `databricks_outbox`: deployed default; inserts a row into the Unity Catalog outbox.
2. `smtp`: direct SMTP, authenticated or relay mode.
3. `graph`: Microsoft Graph application credentials and `Mail.Send`.

The deployed app uses `databricks_outbox` because the Databricks App runtime could not reach the internal SMTP relay. The notebook worker runs from a cluster network where `smtp.example.com:25` is reachable.

### Email Worker

`notebooks/smartpage_email_worker.py`:

- creates/repairs the outbox schema,
- resets claims stuck in `sending` for more than 15 minutes,
- partitions pending messages using `pmod(xxhash64(id), worker_count)`,
- claims a message by changing status to `sending` and setting `claimed_by`,
- sends only the recipients stored in that message,
- marks sent or retries/fails based on attempt count.

The checked-in Databricks job is `dai_smartpage_email_worker`, scheduled every minute with four task slots. Hash partitioning prevents one queued email from being processed by all four workers.

## Access Control And Sharing

### Levels

Access levels form an increasing rank:

| Level | Intended capability |
| --- | --- |
| `view` | Read/open the scope |
| `edit` | Modify sheet data/content |
| `share` | Edit plus manage grants/share links |
| `all` | Structural ownership operations such as rename/delete/move |

Scopes are `workspace`, `project`, and `sheet`. Grants inherit down the path: workspace -> project -> sheet. Effective access is the maximum direct/inherited grant.

### Owner And Superuser Rules

- The creator of a workspace, project, or sheet receives `all` and retains creator-based owner rights down its descendants.
- Tenant `owner`/`admin` memberships bypass grant checks.
- Emails in `SMARTPAGE_SUPERUSER_EMAILS` bypass restrictions. The checked-in default contains `admin@example.com`.
- For backward compatibility, a scope path with no grants is open at `all`. Once grants exist, users without a matching grant can be excluded.

Treat the no-grants fallback as a migration behavior, not a strong default-deny security model. A production hardening pass should introduce explicit tenant policy and tests before changing it.

### Directory Search

User lookup combines:

- Databricks SCIM members of `SMARTPAGE_ACCESS_GROUP_NAME` (currently `SMARTPAGE_USERS`), including nested groups,
- direct Databricks user search for typed queries,
- users already known in the local tenant.

Group results are cached in-process for 10 minutes and capped to 200 API results. SCIM calls use the configured Databricks personal token; app OAuth is not used by this `urllib` implementation. Missing group members normally indicate token SCIM visibility, group nesting/resource behavior, or the cache, not the share dialog itself.

### Sharing

The access API can upsert grants, return direct/inherited grants, copy a scope link, and optionally send invitation email. The share route grants each normalized email first and then sends through the configured SmartPage email provider. Email failure does not remove the grant.

Links encode workspace/project/sheet selection in the browser URL. Server-side authorization still decides whether the recipient can open the scope.

## AI Formula And Agent Commands

### Provider

The backend uses the OpenAI Python SDK. It supports the OpenAI Responses API or OpenAI-compatible chat completions. Current `app.yaml` uses:

```text
Base URL: https://your-workspace.cloud.databricks.com/serving-endpoints
API style: chat_completions
Model: databricks-claude-opus-4-8
```

The API key is supplied from a Databricks secret resource. AI is considered configured only when `SMARTPAGE_AI_ENABLED=true` and `OPENAI_API_KEY` is present.

### Formula Endpoint

`POST /api/ai/formula` receives the current sheet, selected cell/range, visible column metadata, bounded selected values, instruction, and supported capabilities. The model returns a strict formula/value object.

The backend validates that formulas:

- begin with `=`,
- use a supported function,
- reference rows/columns within the current grid shape.

For calculations not representable in the formula engine, the model may return a calculated value with an explanation rather than inventing an unsupported function.

### Agent Endpoint

`POST /api/ai/agent` returns a strict list of action objects. Safe action types include selection, copy/paste, fill, formatting, filters, sort, insert formula, and bounded row/column addition.

Destructive/broad requests such as delete, clear range, type change, import/export, sync, or bulk overwrite are normalized to `confirmation_required`. The browser executes supported safe actions through existing UI/API paths so undo, WebSocket updates, audit, and sync continue to work.

AI context is intentionally bounded and current-sheet focused. It does not send the full workbook by default.

### Adding An AI Action

1. Add the action to the appropriate allowlist/schema in `services/ai.py`.
2. Validate and normalize every field server-side.
3. Implement it in `executeAiAction()` using existing grid methods.
4. Decide whether it is auto-applied or confirmation-only.
5. Add backend malformed-output and safety tests.
6. Add production UI tests for selection, undo, and failure feedback.

Never let model output name arbitrary endpoints, SQL, files, or JavaScript to execute.
