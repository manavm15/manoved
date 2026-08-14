from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from email.message import EmailMessage
from email.utils import formataddr
import json
import socket
import smtplib
from typing import Any
import urllib.error
import urllib.parse
import urllib.request
import uuid

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import AutomationRule, AutomationRun, CellValue, Sheet, SheetColumn, SheetRow, utcnow
from app.services.grid import evaluate_formulas, next_row_position, queue_sync_job, upsert_cell


@dataclass
class AutomationEmailResult:
    status: str
    message: str


def _string_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    return str(value)


def _event_label(event_type: str) -> str:
    return {
        "cell_changed": "cell changed",
        "row_added": "row added",
        "sync_completed": "sync completed",
        "sync_failed": "sync failed",
        "scheduled": "scheduled",
    }.get(event_type, event_type.replace("_", " "))


def _cell_value_for_row(db: Session, row_id: str, column_id: str | None) -> str:
    if not column_id:
        return ""
    cell = db.scalar(
        select(CellValue).where(
            CellValue.row_id == row_id,
            CellValue.column_id == column_id,
        )
    )
    if cell is None:
        return ""
    return _string_value(cell.display_value or cell.value)


def _condition_matches(value: str, operator: str, expected: str | None) -> bool:
    actual = value.strip()
    target = (expected or "").strip()
    if operator == "any":
        return True
    if operator == "equals":
        return actual.casefold() == target.casefold()
    if operator == "not_equals":
        return actual.casefold() != target.casefold()
    if operator == "contains":
        return target.casefold() in actual.casefold()
    if operator == "is_empty":
        return actual == ""
    if operator == "is_not_empty":
        return actual != ""
    return False


def _action_config(rule: AutomationRule) -> dict[str, Any]:
    return rule.action_config if isinstance(rule.action_config, dict) else {}


def _condition_rows(rule: AutomationRule) -> list[dict[str, str | None]]:
    config = _action_config(rule)
    raw_conditions = config.get("conditions")
    conditions: list[dict[str, str | None]] = []
    if isinstance(raw_conditions, list):
        for item in raw_conditions:
            if not isinstance(item, dict):
                continue
            operator = str(item.get("operator") or "any")
            column_id = item.get("column_id")
            value = item.get("value")
            conditions.append(
                {
                    "column_id": str(column_id) if column_id else None,
                    "operator": operator,
                    "value": str(value) if value is not None else None,
                }
            )
    if not conditions and rule.condition_operator:
        conditions.append(
            {
                "column_id": rule.condition_column_id,
                "operator": rule.condition_operator,
                "value": rule.condition_value,
            }
        )
    return conditions or [{"column_id": None, "operator": "any", "value": None}]


def _condition_logic(rule: AutomationRule) -> str:
    logic = str(_action_config(rule).get("condition_logic") or "and").lower()
    return "or" if logic == "or" else "and"


def _else_action_type(rule: AutomationRule) -> str:
    action_type = str(_action_config(rule).get("else_action_type") or "none")
    return action_type if action_type in {"email", "copy_row", "move_row", "copy_value", "paste_value"} else "none"


def _changed_rows_for_rule(rule: AutomationRule, context: dict[str, Any]) -> set[str]:
    rows: set[str] = set()
    for cell in context.get("cells", []):
        if rule.trigger_column_id and cell.get("column_id") != rule.trigger_column_id:
            continue
        row_id = cell.get("row_id")
        if row_id:
            rows.add(row_id)
    for row in context.get("rows", []):
        row_id = row.get("id")
        if row_id:
            rows.add(row_id)
    return rows


def _row_matches_conditions(db: Session, row_id: str, rule: AutomationRule) -> bool:
    checks: list[bool] = []
    for condition in _condition_rows(rule):
        operator = str(condition.get("operator") or "any")
        if operator == "any":
            checks.append(True)
            continue
        column_id = condition.get("column_id")
        if not column_id:
            checks.append(False)
            continue
        checks.append(
            _condition_matches(
                _cell_value_for_row(db, row_id, str(column_id)),
                operator,
                condition.get("value"),
            )
        )
    return any(checks) if _condition_logic(rule) == "or" else all(checks)


def _matching_rows_for_rule(db: Session, rule: AutomationRule, context: dict[str, Any]) -> list[str]:
    changed_rows = _changed_rows_for_rule(rule, context)
    if rule.trigger_event in {"cell_changed", "row_added"} and not changed_rows:
        return []
    if not changed_rows:
        return []
    return [row_id for row_id in changed_rows if _row_matches_conditions(db, row_id, rule)]


def _rule_matches(db: Session, rule: AutomationRule, context: dict[str, Any]) -> bool:
    if rule.trigger_event in {"cell_changed", "row_added"}:
        changed_rows = _changed_rows_for_rule(rule, context)
        return bool(_matching_rows_for_rule(db, rule, context)) or (bool(changed_rows) and _else_action_type(rule) != "none")
    conditions = _condition_rows(rule)
    return all(condition.get("operator") == "any" for condition in conditions) or _else_action_type(rule) != "none"


def _format_template(template: str, values: dict[str, str]) -> str:
    rendered = template
    for key, value in values.items():
        rendered = rendered.replace("{" + key + "}", value)
    return rendered


def _column_name_map(db: Session, sheet_id: str) -> dict[str, str]:
    return {
        column.id: column.name
        for column in db.scalars(select(SheetColumn).where(SheetColumn.sheet_id == sheet_id)).all()
    }


def _changes_summary(db: Session, sheet: Sheet, context: dict[str, Any]) -> str:
    columns = _column_name_map(db, sheet.id)
    lines: list[str] = []
    for row in context.get("rows", [])[:20]:
        position = row.get("position")
        row_label = int(position) + 1 if isinstance(position, int) else row.get("id", "")
        lines.append(f"Row {row_label} was added.")
    for cell in context.get("cells", [])[:40]:
        column = columns.get(cell.get("column_id"), "Column")
        value = _string_value(cell.get("display_value") or cell.get("value"))
        lines.append(f"{column}: {value}")
    if context.get("sync_status"):
        lines.append(f"Sync status: {context['sync_status']}")
    if context.get("message"):
        lines.append(str(context["message"]))
    if not lines:
        lines.append("SmartPage detected a matching automation event.")
    return "\n".join(lines)


def _columns_for_sheet(db: Session, sheet: Sheet) -> list[SheetColumn]:
    return db.scalars(
        select(SheetColumn)
        .where(SheetColumn.sheet_id == sheet.id, SheetColumn.deleted_at.is_(None))
        .order_by(SheetColumn.position)
    ).all()


def _rows_for_ids(db: Session, sheet: Sheet, row_ids: list[str]) -> list[SheetRow]:
    if not row_ids:
        return []
    order = {row_id: index for index, row_id in enumerate(row_ids)}
    rows = db.scalars(
        select(SheetRow).where(
            SheetRow.sheet_id == sheet.id,
            SheetRow.id.in_(row_ids),
            SheetRow.deleted_at.is_(None),
        )
    ).all()
    return sorted(rows, key=lambda row: order.get(row.id, 10_000))


def _cells_for_rows(db: Session, sheet: Sheet, row_ids: list[str]) -> dict[tuple[str, str], CellValue]:
    if not row_ids:
        return {}
    return {
        (cell.row_id, cell.column_id): cell
        for cell in db.scalars(
            select(CellValue).where(
                CellValue.sheet_id == sheet.id,
                CellValue.row_id.in_(row_ids),
            )
        ).all()
    }


def _copy_matching_rows(db: Session, sheet: Sheet, row_ids: list[str], user_id: str | None) -> int:
    rows = _rows_for_ids(db, sheet, row_ids)
    if not rows:
        return 0
    columns = _columns_for_sheet(db, sheet)
    cells = _cells_for_rows(db, sheet, [row.id for row in rows])
    position = next_row_position(db, sheet.id)
    copied = 0
    for source_row in rows:
        target_row = SheetRow(sheet_id=sheet.id, position=position)
        position += 1
        db.add(target_row)
        db.flush()
        for column in columns:
            source_cell = cells.get((source_row.id, column.id))
            if source_cell is None:
                continue
            db.add(
                CellValue(
                    sheet_id=sheet.id,
                    row_id=target_row.id,
                    column_id=column.id,
                    value=source_cell.value,
                    display_value=source_cell.display_value,
                    formatting=source_cell.formatting or {},
                    version=1,
                    updated_by=user_id,
                )
            )
        copied += 1
    queue_sync_job(db, sheet)
    return copied


def _resequence_sheet_rows(db: Session, sheet: Sheet) -> None:
    rows = db.scalars(
        select(SheetRow)
        .where(SheetRow.sheet_id == sheet.id, SheetRow.deleted_at.is_(None))
        .order_by(SheetRow.position, SheetRow.created_at)
    ).all()
    for position, row in enumerate(rows):
        row.position = position


def _move_matching_rows_to_bottom(db: Session, sheet: Sheet, row_ids: list[str]) -> int:
    rows = _rows_for_ids(db, sheet, row_ids)
    if not rows:
        return 0
    position = next_row_position(db, sheet.id)
    for row in rows:
        row.position = position
        position += 1
    _resequence_sheet_rows(db, sheet)
    queue_sync_job(db, sheet)
    return len(rows)


def _target_column(db: Session, sheet: Sheet, column_id: str | None) -> SheetColumn | None:
    if not column_id:
        return None
    return db.scalar(
        select(SheetColumn).where(
            SheetColumn.id == column_id,
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
        )
    )


def _copy_column_values(
    db: Session,
    sheet: Sheet,
    row_ids: list[str],
    source_column_id: str | None,
    target_column_id: str | None,
    user_id: str | None,
) -> int:
    rows = _rows_for_ids(db, sheet, row_ids)
    source_column = _target_column(db, sheet, source_column_id)
    target_column = _target_column(db, sheet, target_column_id)
    if not rows or source_column is None or target_column is None:
        return 0
    cells = _cells_for_rows(db, sheet, [row.id for row in rows])
    updated = 0
    for row in rows:
        source_cell = cells.get((row.id, source_column.id))
        upsert_cell(
            db,
            sheet,
            row,
            target_column,
            source_cell.value if source_cell is not None else None,
            user_id,
            source_cell.formatting if source_cell is not None else None,
        )
        updated += 1
    evaluate_formulas(db, sheet)
    queue_sync_job(db, sheet)
    return updated


def _paste_value_into_column(
    db: Session,
    sheet: Sheet,
    row_ids: list[str],
    target_column_id: str | None,
    value: Any,
    user_id: str | None,
) -> int:
    rows = _rows_for_ids(db, sheet, row_ids)
    target_column = _target_column(db, sheet, target_column_id)
    if not rows or target_column is None:
        return 0
    for row in rows:
        upsert_cell(db, sheet, row, target_column, value, user_id)
    evaluate_formulas(db, sheet)
    queue_sync_job(db, sheet)
    return len(rows)


def _run_sheet_action(
    db: Session,
    sheet: Sheet,
    action_type: str,
    config: dict[str, Any],
    row_ids: list[str],
    actor_user_id: str | None,
) -> AutomationEmailResult:
    if action_type == "copy_row":
        count = _copy_matching_rows(db, sheet, row_ids, actor_user_id)
        return AutomationEmailResult(status="completed", message=f"Copied {count} matching row(s).")
    if action_type == "move_row":
        count = _move_matching_rows_to_bottom(db, sheet, row_ids)
        return AutomationEmailResult(status="completed", message=f"Moved {count} matching row(s) to the bottom.")
    if action_type == "copy_value":
        count = _copy_column_values(
            db,
            sheet,
            row_ids,
            str(config.get("source_column_id") or ""),
            str(config.get("target_column_id") or ""),
            actor_user_id,
        )
        return AutomationEmailResult(status="completed", message=f"Copied values into {count} matching row(s).")
    if action_type == "paste_value":
        count = _paste_value_into_column(
            db,
            sheet,
            row_ids,
            str(config.get("target_column_id") or ""),
            config.get("paste_value"),
            actor_user_id,
        )
        return AutomationEmailResult(status="completed", message=f"Pasted a value into {count} matching row(s).")
    return AutomationEmailResult(status="skipped", message=f"Unsupported automation action: {action_type}.")


def send_automation_email(
    recipients: list[str],
    subject: str,
    body: str,
    settings: Settings | None = None,
) -> AutomationEmailResult:
    settings = settings or get_settings()
    if not settings.email_configured:
        provider = settings.smartpage_email_provider.lower()
        if provider in {"databricks_outbox", "outbox"}:
            missing = [
                name
                for name, value in [
                    ("SMARTPAGE_EMAIL_ENABLED=true", settings.smartpage_email_enabled),
                    ("DATABRICKS_SERVER_HOSTNAME", settings.databricks_server_hostname),
                    ("DATABRICKS_WAREHOUSE_ID or DATABRICKS_HTTP_PATH", settings.databricks_effective_http_path),
                    ("DATABRICKS_ACCESS_TOKEN or app OAuth credentials", settings.databricks_has_credentials),
                    ("DATABRICKS_CATALOG", settings.databricks_catalog),
                    ("DATABRICKS_SCHEMA", settings.databricks_schema),
                ]
                if not value
            ]
            return AutomationEmailResult(
                status="not_configured",
                message=f"Databricks email outbox is not configured. Missing: {', '.join(missing)}.",
            )
        if provider == "graph":
            missing = [
                name
                for name, value in [
                    ("SMARTPAGE_EMAIL_ENABLED=true", settings.smartpage_email_enabled),
                    ("SMARTPAGE_GRAPH_TENANT_ID", settings.smartpage_graph_tenant_id),
                    ("SMARTPAGE_GRAPH_CLIENT_ID", settings.smartpage_graph_client_id),
                    ("SMARTPAGE_GRAPH_CLIENT_SECRET", settings.smartpage_graph_client_secret),
                    ("SMARTPAGE_GRAPH_FROM_USER", settings.smartpage_graph_from_user),
                ]
                if not value
            ]
            return AutomationEmailResult(
                status="not_configured",
                message=f"Graph email is not configured. Missing: {', '.join(missing)}.",
            )
        return AutomationEmailResult(
            status="not_configured",
            message=(
                "Email is not configured. Set SMARTPAGE_EMAIL_ENABLED=true, SMARTPAGE_SMTP_HOST, "
                "and SMARTPAGE_SMTP_FROM_EMAIL. For authenticated SMTP also set "
                "SMARTPAGE_SMTP_USERNAME and SMARTPAGE_SMTP_PASSWORD."
            ),
        )
    provider = settings.smartpage_email_provider.lower()
    if provider in {"databricks_outbox", "outbox"}:
        return _queue_databricks_outbox_email(recipients, subject, body, settings)
    if provider == "graph":
        return _send_graph_email(recipients, subject, body, settings)
    return _send_smtp_email(recipients, subject, body, settings)


def _databricks_credentials_provider(settings: Settings) -> Any | None:
    if settings.databricks_access_token:
        return None

    from databricks.sdk.core import Config, oauth_service_principal

    def credentials_provider() -> Any:
        config = Config(
            host=f"https://{settings.databricks_server_hostname}",
            client_id=settings.databricks_client_id,
            client_secret=settings.databricks_client_secret,
        )
        return oauth_service_principal(config)

    return credentials_provider


def _databricks_connection_kwargs(settings: Settings, credentials_provider: Any | None = None) -> dict[str, Any]:
    kwargs = {
        "server_hostname": settings.databricks_server_hostname,
        "http_path": settings.databricks_effective_http_path,
    }
    if settings.databricks_access_token:
        kwargs["access_token"] = settings.databricks_access_token
    elif credentials_provider is not None:
        kwargs["credentials_provider"] = credentials_provider
    return kwargs


def _qualified_outbox_table(settings: Settings) -> str:
    return (
        f"`{settings.databricks_catalog}`."
        f"`{settings.databricks_schema}`."
        f"`{settings.smartpage_email_outbox_table}`"
    )


def _create_outbox_table_sql(settings: Settings) -> str:
    return f"""
CREATE TABLE IF NOT EXISTS {_qualified_outbox_table(settings)} (
  id STRING NOT NULL,
  recipients STRING NOT NULL,
  subject STRING NOT NULL,
  body STRING NOT NULL,
  status STRING NOT NULL,
  attempts BIGINT NOT NULL,
  last_error STRING,
  created_at TIMESTAMP NOT NULL,
  claimed_at TIMESTAMP,
  claimed_by STRING,
  sent_at TIMESTAMP
) USING DELTA
"""


def _insert_outbox_sql(settings: Settings) -> str:
    return f"""
INSERT INTO {_qualified_outbox_table(settings)}
(id, recipients, subject, body, status, attempts, last_error, created_at, claimed_at, claimed_by, sent_at)
VALUES (:id, :recipients, :subject, :body, 'pending', 0, NULL, current_timestamp(), NULL, NULL, NULL)
"""


def _commit_connection(connection: Any) -> None:
    commit = getattr(connection, "commit", None)
    if callable(commit):
        commit()


def _queue_databricks_outbox_email(
    recipients: list[str],
    subject: str,
    body: str,
    settings: Settings,
) -> AutomationEmailResult:
    clean_recipients = [recipient.strip() for recipient in recipients if recipient.strip()]
    if not clean_recipients:
        return AutomationEmailResult(status="failed", message="No email recipients were provided.")
    try:
        from databricks import sql

        email_id = str(uuid.uuid4())
        credentials_provider = _databricks_credentials_provider(settings)
        with sql.connect(**_databricks_connection_kwargs(settings, credentials_provider)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(_create_outbox_table_sql(settings))
                _commit_connection(connection)
                cursor.execute(
                    _insert_outbox_sql(settings),
                    {
                        "id": email_id,
                        "recipients": json.dumps(clean_recipients, ensure_ascii=True),
                        "subject": subject,
                        "body": body,
                    },
                )
                _commit_connection(connection)
    except Exception as exc:
        return AutomationEmailResult(status="failed", message=f"Failed to queue email in Databricks outbox: {exc}")
    return AutomationEmailResult(
        status="queued",
        message=f"Email queued for notebook worker to send to {len(clean_recipients)} recipient(s).",
    )


def _send_smtp_email(
    recipients: list[str],
    subject: str,
    body: str,
    settings: Settings,
) -> AutomationEmailResult:
    from_email = settings.smartpage_smtp_from_email or settings.smartpage_smtp_username
    if not from_email:
        return AutomationEmailResult(status="failed", message="Missing sender email address.")
    message = EmailMessage()
    message["From"] = formataddr((settings.smartpage_smtp_from_name, from_email))
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    message.set_content(body)
    try:
        with smtplib.SMTP(
            settings.smartpage_smtp_host,
            settings.smartpage_smtp_port,
            timeout=settings.smartpage_smtp_timeout_seconds,
        ) as smtp:
            if settings.smartpage_smtp_use_tls:
                smtp.starttls()
            if settings.smartpage_smtp_auth_required:
                smtp.login(settings.smartpage_smtp_username, settings.smartpage_smtp_password)
            smtp.send_message(message)
    except Exception as exc:
        return AutomationEmailResult(status="failed", message=_friendly_email_error(exc))
    return AutomationEmailResult(status="sent", message=f"Email sent to {len(recipients)} recipient(s).")


def _friendly_email_error(exc: Exception) -> str:
    message = str(exc)
    normalized = message.lower()
    if "5.7.139" in message or "basic authentication is disabled" in normalized:
        return (
            "Outlook SMTP rejected the login because basic authentication is disabled. "
            "Use SMARTPAGE_EMAIL_PROVIDER=graph with Microsoft Graph Mail.Send, or ask an Exchange admin "
            "to enable SMTP AUTH for the sender mailbox if policy allows it. Original: "
            f"{message}"
        )
    if isinstance(exc, socket.gaierror) or "name or service not known" in normalized:
        return (
            "SMTP relay host could not be resolved from the SmartPage runtime. "
            "The same host can work in a Databricks notebook if that cluster has internal DNS, "
            "while the Databricks App runtime may not. Use a relay IP or a DNS name reachable "
            f"from Databricks Apps. Original: {message}"
        )
    if isinstance(exc, TimeoutError) or "timed out" in normalized or "network is unreachable" in normalized:
        return (
            "SMTP relay was resolved but could not be reached from the SmartPage runtime. "
            "Allow Databricks Apps network access to the relay, use a reachable relay endpoint, "
            f"or switch to Microsoft Graph. Original: {message}"
        )
    return message


def _graph_token(settings: Settings) -> str:
    token_url = f"https://login.microsoftonline.com/{settings.smartpage_graph_tenant_id}/oauth2/v2.0/token"
    data = urllib.parse.urlencode(
        {
            "client_id": settings.smartpage_graph_client_id,
            "client_secret": settings.smartpage_graph_client_secret,
            "grant_type": "client_credentials",
            "scope": "https://graph.microsoft.com/.default",
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        token_url,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=settings.smartpage_graph_timeout_seconds) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Microsoft Graph token request failed with HTTP {exc.code}: {detail}") from exc
    token = payload.get("access_token")
    if not token:
        raise RuntimeError("Microsoft Graph token response did not include an access token.")
    return token


def _send_graph_email(
    recipients: list[str],
    subject: str,
    body: str,
    settings: Settings,
) -> AutomationEmailResult:
    from_user = settings.smartpage_graph_from_user
    if not from_user:
        return AutomationEmailResult(status="failed", message="Missing SMARTPAGE_GRAPH_FROM_USER.")
    try:
        token = _graph_token(settings)
        payload = {
            "message": {
                "subject": subject,
                "body": {"contentType": "Text", "content": body},
                "toRecipients": [
                    {"emailAddress": {"address": recipient}}
                    for recipient in recipients
                ],
            },
            "saveToSentItems": True,
        }
        send_url = (
            "https://graph.microsoft.com/v1.0/users/"
            f"{urllib.parse.quote(from_user, safe='')}/sendMail"
        )
        request = urllib.request.Request(
            send_url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=settings.smartpage_graph_timeout_seconds) as response:
            if response.status not in {200, 202}:
                return AutomationEmailResult(
                    status="failed",
                    message=f"Microsoft Graph sendMail returned HTTP {response.status}.",
                )
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        return AutomationEmailResult(
            status="failed",
            message=f"Microsoft Graph sendMail failed with HTTP {exc.code}: {detail}",
        )
    except Exception as exc:
        return AutomationEmailResult(status="failed", message=str(exc))
    return AutomationEmailResult(
        status="sent",
        message=f"Email accepted by Microsoft Graph for {len(recipients)} recipient(s).",
    )


def trigger_sheet_automations(
    db: Session,
    sheet: Sheet,
    event_type: str,
    *,
    actor_user_id: str | None = None,
    actor_email: str = "SmartPage",
    context: dict[str, Any] | None = None,
) -> list[AutomationRun]:
    context = context or {}
    rules = db.scalars(
        select(AutomationRule).where(
            AutomationRule.sheet_id == sheet.id,
            AutomationRule.tenant_id == sheet.tenant_id,
            AutomationRule.enabled.is_(True),
            AutomationRule.trigger_event == event_type,
        )
    ).all()
    runs: list[AutomationRun] = []
    for rule in rules:
        if not _rule_matches(db, rule, context):
            continue
        runs.append(
            run_automation_rule(
                db,
                sheet,
                rule,
                event_type,
                actor_user_id=actor_user_id,
                actor_email=actor_email,
                context=context,
            )
        )
    return runs


def run_due_scheduled_automations(db: Session, *, limit: int = 25) -> list[AutomationRun]:
    now = utcnow()
    rules = db.scalars(
        select(AutomationRule)
        .where(
            AutomationRule.enabled.is_(True),
            AutomationRule.trigger_event == "scheduled",
            or_(AutomationRule.next_run_at.is_(None), AutomationRule.next_run_at <= now),
        )
        .order_by(AutomationRule.next_run_at.asc())
        .limit(max(1, limit))
    ).all()
    runs: list[AutomationRun] = []
    for rule in rules:
        sheet = db.get(Sheet, rule.sheet_id)
        if sheet is None:
            continue
        run = run_automation_rule(
            db,
            sheet,
            rule,
            "scheduled",
            actor_email="SmartPage Scheduler",
            context={"message": "Scheduled automation"},
        )
        interval = max(1, int(rule.schedule_interval_minutes or 60))
        rule.schedule_interval_minutes = interval
        rule.next_run_at = now + timedelta(minutes=interval)
        runs.append(run)
    return runs


def run_automation_rule(
    db: Session,
    sheet: Sheet,
    rule: AutomationRule,
    event_type: str,
    *,
    actor_user_id: str | None = None,
    actor_email: str = "SmartPage",
    context: dict[str, Any] | None = None,
) -> AutomationRun:
    context = context or {}
    config = _action_config(rule)
    changed_row_ids = list(_changed_rows_for_rule(rule, context))
    matching_row_ids = _matching_rows_for_rule(db, rule, context)
    condition_matched = bool(matching_row_ids) or not changed_row_ids
    effective_action_type = rule.action_type if condition_matched else _else_action_type(rule)
    effective_row_ids = matching_row_ids
    if not condition_matched and effective_action_type != "none":
        matched = set(matching_row_ids)
        effective_row_ids = [row_id for row_id in changed_row_ids if row_id not in matched]
    changes = _changes_summary(db, sheet, context)
    template_values = {
        "sheet": sheet.name,
        "event": _event_label(event_type),
        "user": actor_email,
        "changes": changes,
        "app": "SmartPage",
    }
    subject = _format_template(rule.subject, template_values)
    body = _format_template(rule.message or "{changes}", template_values)
    if effective_action_type == "email":
        result = send_automation_email(rule.recipients, subject, body)
    elif effective_action_type == "none":
        result = AutomationEmailResult(status="skipped", message="No ELSE action was configured.")
    else:
        result = _run_sheet_action(db, sheet, effective_action_type, config, effective_row_ids, actor_user_id)
    now = utcnow()
    rule.last_run_at = now
    rule.last_status = result.status
    rule.last_message = result.message
    run = AutomationRun(
        rule_id=rule.id,
        sheet_id=sheet.id,
        tenant_id=sheet.tenant_id,
        event_type=event_type,
        status=result.status,
        message=result.message,
        context={
            **context,
            "subject": subject,
            "recipients": rule.recipients,
            "action_type": rule.action_type,
            "effective_action_type": effective_action_type,
            "condition_matched": condition_matched,
            "action_config": config,
            "matching_row_ids": matching_row_ids,
        },
        triggered_by=actor_user_id,
        finished_at=now,
    )
    db.add(run)
    return run
