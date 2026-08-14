# Developer Handover Checklist

Use this as the acceptance checklist between the current owner and the incoming developer. Store credentials in approved secret systems, never in this document.

## Repository And Source

- [ ] Repository URL and default branch are documented.
- [ ] A clean Git history exists; the current local workspace has no commits and many untracked deploy/temp artifacts.
- [ ] Branch/PR/release conventions are agreed.
- [ ] The incoming developer knows that `backend/app/static/` is production and `frontend/` is an older prototype.
- [ ] Generated `.deploy_*`, `.tmp_*`, local databases, logs, caches, and outputs are excluded from source/deploy uploads.
- [ ] The canonical Databricks workspace source path is recorded.

## Local Development

- [ ] Python 3.11+ environment can install `backend` with dev dependencies.
- [ ] Backend starts from `backend/` and opens at port 8000.
- [ ] The developer knows which SQLite file is active locally.
- [ ] Backend tests pass.
- [ ] Production `app.js` passes Node syntax validation.
- [ ] Optional Postgres connection/migration procedure is tested or intentionally deferred.

## Databricks Access

- [ ] CLI profile name and host are confirmed (historically `SRC`).
- [ ] Incoming owner can view/update/deploy/start/stop `smartpage`.
- [ ] App usage policy/budget policy ownership is known.
- [ ] Canonical SQL warehouse and resource key `sql-warehouse` are documented.
- [ ] Effective SQL identity (personal token owner or service principal) is known.
- [ ] The identity has warehouse and Unity Catalog privileges.
- [ ] Secret scope/key names and App resource mappings are documented without values.
- [ ] Token rotation procedure and owner are assigned.
- [ ] Model-serving endpoint access is verified.
- [ ] SCIM/group search access for `SMARTPAGE_USERS` is verified.

## Data Ownership

- [ ] Catalog/schema ownership is confirmed: currently `your_catalog.smartpage`.
- [ ] The current naming convention and `smartpage_sheets` mapping are understood.
- [ ] Operational state tables and analytics tables are clearly distinguished.
- [ ] Snapshot retention and recovery procedure are tested.
- [ ] The team accepts SQLite plus Databricks state for current hosting or has a managed Postgres migration owner/date.
- [ ] Data retention, audit, personal data, and deletion policies are approved.
- [ ] A safe stale staging/lock cleanup procedure is documented.

## Feature Ownership

- [ ] Spreadsheet keyboard/selection/clipboard behavior has a named maintainer.
- [ ] Formula functions and cross-sheet reference syntax are documented for users.
- [ ] Forms owner understands source dropdowns, strict date formats, system columns, and history edit rules.
- [ ] Automation owner understands triggers, conditions, actions, schedules, and state persistence.
- [ ] Permission owner understands inheritance, creator rights, superuser configuration, and no-grants fallback.
- [ ] AI owner understands endpoint/model/token, strict schemas, safe actions, and confirmation policy.
- [ ] Email owner understands the outbox, notebook worker, workflow job, SMTP relay, and Graph fallback.

## Email Operations

- [ ] Notebook exists at the configured workspace path.
- [ ] Job `dai_smartpage_email_worker` exists and is unpaused.
- [ ] All four worker tasks use unique slots with the same worker count.
- [ ] Cluster can reach the internal SMTP relay.
- [ ] Sender mailbox/address is approved.
- [ ] Failure notification recipient is transferred from the outgoing owner if necessary.
- [ ] A test email reaches the intended user and the outbox row becomes `sent`.

## Release And Recovery

- [ ] Incoming developer can deploy a harmless asset-version change.
- [ ] They can find current and previous deployment IDs.
- [ ] They can read application and workflow logs.
- [ ] They can verify `/health`, `/api/me`, workspaces, WebSocket Live, and sync target.
- [ ] They can identify a complete operational state snapshot.
- [ ] They have rehearsed recovery from an empty local app database.
- [ ] They understand catalog import loses non-analytics application detail and is a last-resort reconstruction path.
- [ ] Rollback procedure is tested without deleting state tables.

## Acceptance Demo

The incoming developer should perform this demo themselves:

1. Sign in to the Databricks App and verify their real identity.
2. Create a disposable workspace/project/sheet.
3. Edit/paste/formula/undo and verify another browser receives the update.
4. Create a dropdown list and refresh to prove it is persistent.
5. Sync and query the expected Delta table plus `smartpage_sheets` row.
6. Create and submit a form, then edit the submission through history.
7. Create, save, manage, and test an automation.
8. Verify the queued email is processed by the notebook job.
9. Grant a non-owner view/edit level and confirm enforcement.
10. Run an AI formula command and a safe agent action.
11. Redeploy and confirm the disposable workspace/form/automation remains after restart.
12. Delete the disposable objects and verify they do not reappear after state pull/restart.

## First Engineering Priorities

Recommended order after handover:

1. Establish clean Git history and a reproducible release pipeline.
2. Add Playwright tests against the actual production static UI.
3. Move the operational database to managed Postgres for robust multi-instance editing.
4. Separate personal-token responsibilities into least-privilege service resources.
5. Modularize `backend/app/static/app.js` behind parity tests.
6. Add explicit optimistic cell conflict handling and observability.
7. Reconcile or retire stale older documentation and the unused React implementation.

## Sign-Off Record

```text
Outgoing owner:
Incoming owner:
Technical approver:
Operations/contact group:
Handover date:
Production app URL:
Canonical workspace source path:
Current successful deployment ID:
Known open incidents/risks:
```
