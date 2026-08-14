# Testing And Troubleshooting

## Test Inventory

### Backend Pytest

`backend/tests/` covers:

| Test file | Primary coverage |
| --- | --- |
| `test_auth.py` | Mock/forwarded/Clerk identity behavior |
| `test_sheets.py` | Sheet/grid CRUD, rows/columns/cells, formulas, realtime-facing behavior |
| `test_csv_and_sync.py` | CSV/XLSX, sync plans, staging/merge SQL, naming, errors, retries |
| `test_database_schema.py` | Startup/compatibility schema behavior |
| `test_databricks_state.py` | Snapshot chunks, merge, restore, deletion tombstones |
| `test_databricks_import.py` | Catalog discovery and reconstruction |
| `test_forms.py` | Form definition, submission, choices, dates, history edits |
| `test_automations.py` | Conditions/actions, email providers/outbox, scheduled runs |
| `test_permissions.py` | Access levels, inheritance, creators, directory behavior |
| `test_ai.py` | Configuration, formula validation, strict action/safety normalization |
| `test_realtime.py` | Presence and WebSocket connection manager |

Run:

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest
```

Focused examples:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_forms.py -q
.\.venv\Scripts\python.exe -m pytest tests\test_csv_and_sync.py -q
.\.venv\Scripts\python.exe -m pytest -k "lock or metadata or incremental"
```

Most Databricks behavior is tested with mocks/fakes. Optional real integration checks require the relevant environment variables and should target disposable objects.

### Frontend Tests

`frontend/src/lib/gridCells.test.ts` tests utility behavior in the React prototype:

```powershell
cd frontend
npm test
```

This does not test `backend/app/static/app.js`, which is the production UI.

### Playwright

The current `e2e/smoke.spec.ts` starts both FastAPI and Vite, then looks for Glide Data Grid. It verifies the React prototype, not the deployed static UI:

```powershell
npm run test:e2e
```

Before treating browser tests as a release gate, add a Playwright project with `baseURL=http://127.0.0.1:8000` and cover the production UI directly.

## Minimum Manual Acceptance

Use a disposable workspace/project/sheet.

1. Create and rename workspace, project, and sheet; refresh and confirm persistence.
2. Type directly into an empty selected cell.
3. Paste a 2D range and verify undo/redo.
4. Test Shift range selection, Ctrl/Cmd multi-select, arrows, and Ctrl/Cmd edge jumps.
5. Copy and cut a range, paste elsewhere, then press Escape to cancel the next clipboard action.
6. Resize/reorder/hide/delete and unhide rows/columns.
7. Create a dropdown column; enter choices by comma and new line; refresh and select a value.
8. Enter local and cross-sheet formulas and verify colored references.
9. Filter a column using multiple selected unique values and save/apply a view.
10. Import CSV and XLSX into a new sheet; export CSV, XLSX, and PDF.
11. Open two browsers on the same sheet and verify presence plus cell updates.
12. Confirm catalog sync progresses queued -> syncing -> synced without moving the scroll position.
13. Build/publish a form, source a dropdown from another sheet, submit, and edit history.
14. Save/manage/test an automation and verify it survives refresh.
15. Add a permission/share link, search a directory user, and validate with a non-owner account.
16. Run one AI formula and one safe AI agent action; verify undo.

## Troubleshooting Matrix

| Symptom | Likely cause | Checks/fix |
| --- | --- | --- |
| UI shows old behavior after deploy | Cached `app.js`/`styles.css` | Increment both query versions in `static/index.html`, redeploy, hard-refresh |
| Workspaces/sheets are empty | State restore/tenant mismatch/token failure | App logs, `/api/me`, state chunk completeness, `SMARTPAGE_STATE_KEY`, force pull |
| One catalog table is not visible | Missing `smartpage_sheets` mapping or import parse failure | Query mapping table, call manual catalog import, inspect importer logs |
| `Offline` for current user | WebSocket failed or sheet not selected/authorized | Browser network WS status, app logs, identity and sheet access |
| `WebSocket is closed before connection is established` | Rapid sheet switch/rerender or startup failure | Confirm current generation logic, backend WS response, avoid reconnecting on cell patches |
| Sync `PERMISSION_DENIED` warehouse | Effective principal lacks Can use | Read sync target auth mode and grant warehouse permission to that principal |
| Sync `USE SCHEMA` failure | Token/service principal lacks UC privileges | Grant catalog/schema/create/modify/select to the effective principal |
| `COLUMN_ALREADY_EXISTS` | Concurrent schema ensure or duplicate physical name | Confirm current code describes columns before ALTER; check app version and retry classification |
| `DELTA_METADATA_CHANGED` or concurrent append | Simultaneous DDL/MERGE/lock update | Confirm lock table and current app version, inspect owners/staging tables, let jitter retry |
| Staging table already exists | Old fixed-name staging from interrupted sync | Current code drops legacy staging and uses timestamped names; deploy it, then remove stale staging only after ownership review |
| Deleted column still appears in Delta schema | Additive schema evolution | Expected: stale column values are null. Use metadata for active columns or schedule governed cleanup |
| Dropdown/form/automation disappears after refresh | Operational state did not persist/restore | Inspect focused change write, full snapshot, permissions, timestamps, and app logs |
| Form submit succeeds but row is not visible | Viewing another sheet/filter or grid not refreshed | Confirm destination sheet, clear filters, inspect row/cells API, WebSocket event |
| Historical form list is empty | Different actor email, edit disabled, outside window, missing submitter metadata | `/api/me`, form policy, `Submitted By` cell, row `created_at`, recovery logic |
| Date rejects `Jun/25` | Control uses numeric `MM/YY` | Configure `MMM/YY`, or enter `06/25` for `MM/YY` |
| Only a few access users appear | SCIM token visibility, group nesting, 10-minute cache | Test typed direct user search, token SCIM API rights, group ID/members, restart to clear cache |
| SMTP authentication rejected | Exchange basic auth disabled | Use Databricks outbox/notebook relay or Graph |
| Email remains `pending` | Notebook job did not process its hash slot or cannot run | Workflow schedule/runs, worker count/slots, cluster, outbox partition query |
| Three of four email tasks fail for one mail | Old worker lacked partition/claim behavior | Deploy current notebook/job; each slot should own a disjoint hash partition |
| `claimed_by` empty | Message not claimed yet or old outbox schema/worker | Verify current worker and `sending` transition; run schema ensure |
| AI says not configured | Missing enabled flag/key/resource | `/api/ai/status`, app secret mapping, endpoint permission |
| AI creates unsupported formula | Validation/function lists out of sync | Align `SUPPORTED_FORMULA_FUNCTIONS` with `grid.py` and add tests |

## Log Reading

App logs should be searched for these terms:

```text
restore
snapshot
state
sync
PERMISSION_DENIED
INSUFFICIENT_PERMISSIONS
DELTA_
staging
SCIM
automation
outbox
OpenAI
WebSocket
```

The browser console error `A listener indicated an asynchronous response...` is often generated by a browser extension when a message port closes. Diagnose it separately from SmartPage errors that name `app.js` functions or failed `/api/*` requests.

## Performance Checks

For sheets around 4,000 rows:

- measure grid render and scroll with browser performance tools,
- ensure high-frequency scroll uses one `requestAnimationFrame`,
- verify WebSocket `cells.updated` patches rather than reloads the grid,
- verify ordinary edits produce an incremental publish plan,
- inspect API latency separately from background catalog latency,
- run two-browser editing while a sync is active.

A real 100-user test should use a load tool against a non-production deployment with unique actors and bounded rows. Measure HTTP p50/p95/p99, database lock time, WebSocket fan-out, state-table write rate, pending sync depth, Delta conflict rate, and browser interaction latency. Do not describe a mocked publisher test as a Databricks production stress result.

## Current Test Gaps

High-priority gaps for the next developer:

1. Production static UI Playwright coverage for keyboard, selection, scroll, forms, and dialogs.
2. Multi-process/cross-instance state convergence tests.
3. Postgres-specific sync-job claim and concurrent edit tests.
4. Real Databricks lease/merge integration tests using disposable tables.
5. Accessibility tests for grid, menus, form builder, and public forms.
6. Contract tests keeping AI supported functions/actions aligned with UI execution.
7. Email worker tests for all four hash slots and stale claim recovery.
8. Deployment smoke test that verifies asset version, identity, snapshot restore, and sync target.
