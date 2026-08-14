from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import select

from app.config import get_settings
from app.deps import ActorDep, DbSession, get_tenant_sheet
from app.models import AutomationRule, AutomationRun, SheetColumn, utcnow
from app.schemas import (
    AutomationCreate,
    AutomationEmailStatusOut,
    AutomationOut,
    AutomationRunOut,
    AutomationUpdate,
)
from app.services.automations import run_automation_rule
from app.services.databricks_state import persist_databricks_automation_state_change
from app.services.grid import audit

router = APIRouter(prefix="/api/sheets/{sheet_id}/automations", tags=["automations"])


def _persist_automation_state(automation_id: str, run_id: str | None = None) -> None:
    """Make automation metadata durable before another app instance can restore stale state."""
    if not get_settings().smartpage_state_sync_enabled:
        return
    if not persist_databricks_automation_state_change(automation_id, run_id):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "The automation was saved locally, but durable Databricks state could not be updated. "
                "Retry Save automation."
            ),
        )


def _automation_rule(db: DbSession, sheet_id: str, automation_id: str) -> AutomationRule:
    rule = db.scalar(
        select(AutomationRule).where(
            AutomationRule.id == automation_id,
            AutomationRule.sheet_id == sheet_id,
        )
    )
    if rule is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Automation not found.")
    return rule


def _validate_column(db: DbSession, sheet_id: str, column_id: str | None) -> str | None:
    if not column_id:
        return None
    exists = db.scalar(
        select(SheetColumn.id).where(
            SheetColumn.id == column_id,
            SheetColumn.sheet_id == sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Selected column was not found.")
    return column_id


def _schedule_for_rule(trigger_event: str | None, interval_minutes: int | None) -> tuple[int | None, datetime | None]:
    if trigger_event != "scheduled":
        return None, None
    interval = max(1, int(interval_minutes or 60))
    return interval, utcnow() + timedelta(minutes=interval)


def _clean_recipients(recipients: list[str] | None) -> list[str]:
    return [recipient.strip() for recipient in recipients or [] if recipient.strip()]


def _validate_action(
    db: DbSession,
    sheet_id: str,
    action_type: str,
    action_config: dict | None,
    recipients: list[str] | None,
) -> tuple[dict, list[str]]:
    config = action_config if isinstance(action_config, dict) else {}
    clean_recipients = _clean_recipients(recipients)
    if action_type == "email":
        if not clean_recipients:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Add at least one recipient.")
        return config, clean_recipients
    if action_type in {"copy_value", "paste_value"}:
        if not config.get("target_column_id"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select a target column.")
        _validate_column(db, sheet_id, str(config.get("target_column_id") or ""))
    if action_type == "copy_value":
        if not config.get("source_column_id"):
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Select a source column.")
        _validate_column(db, sheet_id, str(config.get("source_column_id") or ""))
    return config, clean_recipients


@router.get("", response_model=list[AutomationOut])
def list_automations(sheet_id: str, db: DbSession, actor: ActorDep) -> list[AutomationRule]:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    return db.scalars(
        select(AutomationRule).where(AutomationRule.sheet_id == sheet.id).order_by(AutomationRule.created_at.desc())
    ).all()


@router.post("", response_model=AutomationOut, status_code=status.HTTP_201_CREATED)
def create_automation(sheet_id: str, payload: AutomationCreate, db: DbSession, actor: ActorDep) -> AutomationRule:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    trigger_column_id = _validate_column(db, sheet.id, payload.trigger_column_id)
    condition_column_id = _validate_column(db, sheet.id, payload.condition_column_id)
    schedule_interval_minutes, next_run_at = _schedule_for_rule(
        payload.trigger_event,
        payload.schedule_interval_minutes,
    )
    action_config, recipients = _validate_action(
        db,
        sheet.id,
        payload.action_type,
        payload.action_config,
        payload.recipients,
    )
    rule = AutomationRule(
        tenant_id=actor.tenant_id,
        sheet_id=sheet.id,
        name=payload.name,
        enabled=payload.enabled,
        trigger_event=payload.trigger_event,
        trigger_column_id=trigger_column_id,
        schedule_interval_minutes=schedule_interval_minutes,
        next_run_at=next_run_at,
        condition_column_id=condition_column_id,
        condition_operator=payload.condition_operator,
        condition_value=payload.condition_value,
        action_type=payload.action_type,
        action_config=action_config,
        recipients=recipients,
        subject=payload.subject,
        message=payload.message,
        created_by=actor.user_id,
    )
    db.add(rule)
    db.flush()
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "automation.created",
        {"automation_id": rule.id, "name": rule.name},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(rule)
    _persist_automation_state(rule.id)
    return rule


@router.get("/email-status", response_model=AutomationEmailStatusOut)
def get_email_status(sheet_id: str, db: DbSession, actor: ActorDep) -> AutomationEmailStatusOut:
    get_tenant_sheet(db, actor, sheet_id)
    settings = get_settings()
    missing: list[str] = []
    if not settings.smartpage_email_enabled:
        missing.append("SMARTPAGE_EMAIL_ENABLED=true")
    provider = settings.smartpage_email_provider.lower()
    if provider in {"databricks_outbox", "outbox"}:
        if not settings.databricks_server_hostname:
            missing.append("DATABRICKS_SERVER_HOSTNAME")
        if not settings.databricks_effective_http_path:
            missing.append("DATABRICKS_WAREHOUSE_ID or DATABRICKS_HTTP_PATH")
        if not settings.databricks_has_credentials:
            missing.append("DATABRICKS_ACCESS_TOKEN or app OAuth credentials")
        if not settings.databricks_catalog:
            missing.append("DATABRICKS_CATALOG")
        if not settings.databricks_schema:
            missing.append("DATABRICKS_SCHEMA")
    elif provider == "graph":
        if not settings.smartpage_graph_tenant_id:
            missing.append("SMARTPAGE_GRAPH_TENANT_ID")
        if not settings.smartpage_graph_client_id:
            missing.append("SMARTPAGE_GRAPH_CLIENT_ID")
        if not settings.smartpage_graph_client_secret:
            missing.append("SMARTPAGE_GRAPH_CLIENT_SECRET")
        if not settings.smartpage_graph_from_user:
            missing.append("SMARTPAGE_GRAPH_FROM_USER")
    else:
        if not settings.smartpage_smtp_host:
            missing.append("SMARTPAGE_SMTP_HOST")
        if not (settings.smartpage_smtp_from_email or settings.smartpage_smtp_username):
            missing.append("SMARTPAGE_SMTP_FROM_EMAIL")
        if settings.smartpage_smtp_auth_required:
            if not settings.smartpage_smtp_username:
                missing.append("SMARTPAGE_SMTP_USERNAME")
            if not settings.smartpage_smtp_password:
                missing.append("SMARTPAGE_SMTP_PASSWORD")
    configured = settings.email_configured
    if provider in {"databricks_outbox", "outbox"}:
        provider_label = "Databricks email outbox"
    elif provider == "smtp" and not settings.smartpage_smtp_auth_required:
        provider_label = "SMTP relay"
    else:
        provider_label = provider.upper()
    message = (
        f"Email automations are ready using {provider_label}. Sender name: {settings.smartpage_smtp_from_name}."
        if configured
        else f"Email automations need {provider.upper()} configuration before Outlook notifications can be sent."
    )
    return AutomationEmailStatusOut(
        enabled=settings.smartpage_email_enabled,
        configured=configured,
        provider=provider,
        host=settings.smartpage_smtp_host,
        port=settings.smartpage_smtp_port,
        from_name=settings.smartpage_smtp_from_name,
        smtp_auth_required=settings.smartpage_smtp_auth_required,
        from_email_configured=bool(settings.smartpage_smtp_from_email),
        username_configured=bool(settings.smartpage_smtp_username),
        password_configured=bool(settings.smartpage_smtp_password),
        graph_tenant_configured=bool(settings.smartpage_graph_tenant_id),
        graph_client_configured=bool(settings.smartpage_graph_client_id),
        graph_secret_configured=bool(settings.smartpage_graph_client_secret),
        graph_from_user_configured=bool(settings.smartpage_graph_from_user),
        missing=missing,
        message=message,
    )


@router.patch("/{automation_id}", response_model=AutomationOut)
def update_automation(
    sheet_id: str,
    automation_id: str,
    payload: AutomationUpdate,
    db: DbSession,
    actor: ActorDep,
) -> AutomationRule:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    rule = _automation_rule(db, sheet.id, automation_id)
    updates = payload.model_dump(exclude_unset=True)
    if "trigger_column_id" in updates:
        rule.trigger_column_id = _validate_column(db, sheet.id, payload.trigger_column_id)
    if "condition_column_id" in updates:
        rule.condition_column_id = _validate_column(db, sheet.id, payload.condition_column_id)
    next_action_type = updates.get("action_type", rule.action_type)
    next_action_config = updates.get("action_config", rule.action_config)
    next_recipients = updates.get("recipients", rule.recipients)
    if "action_type" in updates or "action_config" in updates or "recipients" in updates:
        action_config, recipients = _validate_action(
            db,
            sheet.id,
            next_action_type,
            next_action_config,
            next_recipients,
        )
        rule.action_type = next_action_type
        rule.action_config = action_config
        rule.recipients = recipients
    for field in [
        "name",
        "enabled",
        "condition_operator",
        "condition_value",
        "action_type",
        "action_config",
        "subject",
        "message",
    ]:
        if field in updates:
            if field in {"action_type", "action_config"}:
                continue
            setattr(rule, field, updates[field])
    if "trigger_event" in updates:
        rule.trigger_event = updates["trigger_event"]
    if "trigger_event" in updates or "schedule_interval_minutes" in updates:
        interval, next_run_at = _schedule_for_rule(
            rule.trigger_event,
            updates.get("schedule_interval_minutes", rule.schedule_interval_minutes),
        )
        rule.schedule_interval_minutes = interval
        rule.next_run_at = next_run_at
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "automation.updated",
        {"automation_id": rule.id, **updates},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(rule)
    _persist_automation_state(rule.id)
    return rule


@router.delete("/{automation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_automation(sheet_id: str, automation_id: str, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    rule = _automation_rule(db, sheet.id, automation_id)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "automation.deleted",
        {"automation_id": rule.id},
        sheet_id=sheet.id,
    )
    db.delete(rule)
    db.commit()
    _persist_automation_state(automation_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{automation_id}/test", response_model=list[AutomationRunOut])
def test_automation(sheet_id: str, automation_id: str, db: DbSession, actor: ActorDep) -> list[AutomationRun]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    rule = _automation_rule(db, sheet.id, automation_id)
    run = run_automation_rule(
        db,
        sheet,
        rule,
        rule.trigger_event,
        actor_user_id=actor.user_id,
        actor_email=actor.email,
        context={"message": "Manual test from SmartPage Automations."},
    )
    db.commit()
    db.refresh(run)
    _persist_automation_state(rule.id, run.id)
    return [run]
