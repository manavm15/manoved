import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from threading import Lock
from typing import Any

from sqlalchemy import delete, inspect, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import (
    AccessGrant,
    AuditEvent,
    AutomationRule,
    AutomationRun,
    CellValue,
    FormField,
    FormSubmission,
    Membership,
    Project,
    Sheet,
    SheetColumn,
    SheetForm,
    SheetRow,
    SyncJob,
    Tenant,
    User,
    View,
    Workspace,
)

logger = logging.getLogger(__name__)

STATE_VERSION = 1
DATETIME_MARKER = "__smartpage_datetime__"
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_state_marker_lock = Lock()
_last_applied_state_saved_at: datetime | None = None
_last_state_pull_checked_at: datetime | None = None
_last_live_change_seen_at: datetime | None = None
_last_state_cleanup_at: datetime | None = None
_state_dirty = False


def _chunk_text(value: str, chunk_size: int) -> list[str]:
    size = max(1000, int(chunk_size or 700000))
    return [value[index : index + size] for index in range(0, len(value), size)] or [""]

STATE_MODELS = [
    Tenant,
    User,
    Membership,
    AccessGrant,
    Workspace,
    Project,
    Sheet,
    SheetColumn,
    SheetForm,
    SheetRow,
    CellValue,
    FormField,
    FormSubmission,
    View,
    AutomationRule,
    AutomationRun,
    AuditEvent,
    SyncJob,
]

STATE_MODEL_BY_TABLE = {model.__tablename__: model for model in STATE_MODELS}
DELETE_EVENT_TYPES = {
    "workspace.deleted",
    "project.deleted",
    "sheet.deleted",
    "column.deleted",
    "columns.deleted",
    "row.deleted",
    "rows.deleted",
    "automation.deleted",
    "form.deleted",
}


def _serialize_value(value: Any) -> Any:
    if isinstance(value, datetime):
        return {DATETIME_MARKER: value.isoformat()}
    if isinstance(value, list):
        return [_serialize_value(item) for item in value]
    if isinstance(value, dict):
        return {key: _serialize_value(item) for key, item in value.items()}
    return value


def _deserialize_value(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {DATETIME_MARKER}:
            raw_value = value[DATETIME_MARKER]
            return datetime.fromisoformat(raw_value) if raw_value else None
        return {key: _deserialize_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_deserialize_value(item) for item in value]
    return value


def _parse_state_datetime(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _payload_saved_at(payload: dict[str, Any] | None) -> datetime | None:
    if not payload:
        return None
    return _parse_state_datetime(payload.get("saved_at"))


def _mark_applied_state(saved_at: datetime | None) -> None:
    if saved_at is None:
        return
    global _last_applied_state_saved_at
    with _state_marker_lock:
        _last_applied_state_saved_at = saved_at


def _mark_seen_live_change(saved_at: datetime | None) -> None:
    if saved_at is None:
        return
    global _last_live_change_seen_at
    with _state_marker_lock:
        if _last_live_change_seen_at is None or saved_at > _last_live_change_seen_at:
            _last_live_change_seen_at = saved_at


def mark_databricks_state_dirty() -> None:
    global _state_dirty
    with _state_marker_lock:
        _state_dirty = True


def _take_state_dirty_flag() -> bool:
    global _state_dirty
    with _state_marker_lock:
        was_dirty = _state_dirty
        _state_dirty = False
        return was_dirty


def _take_state_cleanup_due(settings: Settings, now: datetime) -> bool:
    if settings.smartpage_state_retention_days <= 0:
        return False
    global _last_state_cleanup_at
    with _state_marker_lock:
        if (
            _last_state_cleanup_at is not None
            and (now - _last_state_cleanup_at).total_seconds()
            < max(1, settings.smartpage_state_cleanup_seconds)
        ):
            return False
        _last_state_cleanup_at = now
        return True


def serialize_database_state(db: Session) -> dict[str, Any]:
    tables: dict[str, list[dict[str, Any]]] = {}
    for model in STATE_MODELS:
        mapper = inspect(model)
        statement = select(model)
        for primary_key in mapper.primary_key:
            statement = statement.order_by(getattr(model, primary_key.key))
        rows = db.scalars(statement).all()
        tables[model.__tablename__] = [
            {
                column.key: _serialize_value(getattr(row, column.key))
                for column in mapper.columns
            }
            for row in rows
        ]
    return {
        "version": STATE_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "tables": tables,
    }


def serialize_form_state_change(db: Session, form_id: str) -> dict[str, Any]:
    form = db.get(SheetForm, form_id)
    forms = [form] if form is not None else []
    fields = (
        db.scalars(select(FormField).where(FormField.form_id == form_id).order_by(FormField.position)).all()
        if form is not None
        else []
    )
    columns = (
        db.scalars(
            select(SheetColumn).where(
                SheetColumn.id.in_([field.column_id for field in fields]),
                SheetColumn.deleted_at.is_(None),
            )
        ).all()
        if fields
        else []
    )
    audit_events = [
        event
        for event in db.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type.in_(["form.created", "form.updated", "form.deleted"])
            )
        ).all()
        if str(_payload_dict(event.payload).get("form_id") or "") == form_id
    ]

    def serialize_rows(model: type[Any], rows: list[Any]) -> list[dict[str, Any]]:
        mapper = inspect(model)
        return [
            {column.key: _serialize_value(getattr(row, column.key)) for column in mapper.columns}
            for row in rows
        ]

    return {
        "version": STATE_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "tables": {
            SheetForm.__tablename__: serialize_rows(SheetForm, forms),
            FormField.__tablename__: serialize_rows(FormField, fields),
            SheetColumn.__tablename__: serialize_rows(SheetColumn, columns),
            AuditEvent.__tablename__: serialize_rows(AuditEvent, audit_events),
        },
    }


def serialize_automation_state_change(
    db: Session,
    automation_id: str,
    run_id: str | None = None,
) -> dict[str, Any]:
    rule = db.get(AutomationRule, automation_id)
    rules = [rule] if rule is not None else []
    run = (
        db.scalar(
            select(AutomationRun).where(
                AutomationRun.id == run_id,
                AutomationRun.rule_id == automation_id,
            )
        )
        if run_id
        else None
    )
    runs = [run] if run is not None else []
    audit_events = [
        event
        for event in db.scalars(
            select(AuditEvent).where(
                AuditEvent.event_type.in_(["automation.created", "automation.updated", "automation.deleted"])
            )
        ).all()
        if str(_payload_dict(event.payload).get("automation_id") or "") == automation_id
    ]

    def serialize_rows(model: type[Any], rows: list[Any]) -> list[dict[str, Any]]:
        mapper = inspect(model)
        return [
            {column.key: _serialize_value(getattr(row, column.key)) for column in mapper.columns}
            for row in rows
        ]

    return {
        "version": STATE_VERSION,
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "tables": {
            AutomationRule.__tablename__: serialize_rows(AutomationRule, rules),
            AutomationRun.__tablename__: serialize_rows(AutomationRun, runs),
            AuditEvent.__tablename__: serialize_rows(AuditEvent, audit_events),
        },
    }


def restore_database_state(db: Session, payload: dict[str, Any]) -> None:
    tables = payload.get("tables") or {}
    for model in reversed(STATE_MODELS):
        db.execute(delete(model))
    db.flush()

    for model in STATE_MODELS:
        mapper = inspect(model)
        table_rows = tables.get(model.__tablename__) or []
        for row_data in table_rows:
            values = {
                column.key: _deserialize_value(row_data.get(column.key))
                for column in mapper.columns
                if column.key in row_data
            }
            db.add(model(**values))
    db.commit()


def _row_timestamp(row_data: dict[str, Any]) -> datetime | None:
    for key in ("updated_at", "finished_at", "started_at", "created_at"):
        value = _deserialize_value(row_data.get(key))
        parsed = _parse_state_datetime(value)
        if parsed is not None:
            return parsed
    return None


def _model_timestamp(row: Any) -> datetime | None:
    for key in ("updated_at", "finished_at", "started_at", "created_at"):
        parsed = _parse_state_datetime(getattr(row, key, None))
        if parsed is not None:
            return parsed
    return None


def _incoming_wins(existing: Any, row_data: dict[str, Any]) -> bool:
    incoming = _row_timestamp(row_data)
    current = _model_timestamp(existing)
    if incoming is None or current is None:
        return True
    if incoming > current:
        return True
    if incoming < current:
        return False
    incoming_version = row_data.get("version")
    current_version = getattr(existing, "version", None)
    if isinstance(incoming_version, int) and isinstance(current_version, int):
        return incoming_version >= current_version
    return True


def _row_values_for_model(model: type[Any], row_data: dict[str, Any]) -> dict[str, Any]:
    mapper = inspect(model)
    return {
        column.key: _deserialize_value(row_data.get(column.key))
        for column in mapper.columns
        if column.key in row_data
    }


def _find_existing_row(db: Session, model: type[Any], values: dict[str, Any]) -> Any | None:
    primary_key = values.get("id")
    if primary_key is not None:
        existing = db.get(model, primary_key)
        if existing is not None:
            return existing

    if model is CellValue and values.get("row_id") and values.get("column_id"):
        return db.scalar(
            select(CellValue).where(
                CellValue.row_id == values["row_id"],
                CellValue.column_id == values["column_id"],
            )
        )
    if model is Tenant and values.get("slug"):
        return db.scalar(select(Tenant).where(Tenant.slug == values["slug"]))
    if model is User and values.get("email"):
        return db.scalar(select(User).where(User.email == values["email"]))
    if model is Membership and values.get("tenant_id") and values.get("user_id"):
        return db.scalar(
            select(Membership).where(
                Membership.tenant_id == values["tenant_id"],
                Membership.user_id == values["user_id"],
            )
        )
    if (
        model is AccessGrant
        and values.get("tenant_id")
        and values.get("scope_type")
        and values.get("scope_id")
        and values.get("user_email")
    ):
        return db.scalar(
            select(AccessGrant).where(
                AccessGrant.tenant_id == values["tenant_id"],
                AccessGrant.scope_type == values["scope_type"],
                AccessGrant.scope_id == values["scope_id"],
                AccessGrant.user_email == values["user_email"],
            )
        )
    if model is Workspace and values.get("tenant_id") and values.get("name"):
        return db.scalar(
            select(Workspace).where(
                Workspace.tenant_id == values["tenant_id"],
                Workspace.name == values["name"],
            )
        )
    if model is Project and values.get("workspace_id") and values.get("name"):
        return db.scalar(
            select(Project).where(
                Project.workspace_id == values["workspace_id"],
                Project.name == values["name"],
            )
        )
    if model is SheetColumn and values.get("sheet_id") and values.get("name"):
        return db.scalar(
            select(SheetColumn).where(
                SheetColumn.sheet_id == values["sheet_id"],
                SheetColumn.name == values["name"],
            )
        )
    if model is View and values.get("sheet_id") and values.get("name"):
        return db.scalar(select(View).where(View.sheet_id == values["sheet_id"], View.name == values["name"]))
    return None


def _update_existing_row(existing: Any, values: dict[str, Any]) -> None:
    for key, value in values.items():
        if key == "id" and getattr(existing, "id", value) != value:
            continue
        setattr(existing, key, value)


def _payload_dict(value: Any) -> dict[str, Any]:
    payload = _deserialize_value(value)
    return payload if isinstance(payload, dict) else {}


def _delete_sheet(db: Session, sheet_id: str) -> None:
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "sheet", AccessGrant.scope_id == sheet_id))
    automation_rule_ids = db.scalars(select(AutomationRule.id).where(AutomationRule.sheet_id == sheet_id)).all()
    if automation_rule_ids:
        db.execute(delete(AutomationRun).where(AutomationRun.rule_id.in_(automation_rule_ids)))
    db.execute(delete(AutomationRule).where(AutomationRule.sheet_id == sheet_id))
    db.execute(delete(CellValue).where(CellValue.sheet_id == sheet_id))
    db.execute(delete(View).where(View.sheet_id == sheet_id))
    db.execute(delete(SyncJob).where(SyncJob.sheet_id == sheet_id))
    db.execute(delete(SheetColumn).where(SheetColumn.sheet_id == sheet_id))
    db.execute(delete(SheetRow).where(SheetRow.sheet_id == sheet_id))
    db.execute(delete(Sheet).where(Sheet.id == sheet_id))


def _delete_project(db: Session, project_id: str, sheet_ids: list[str] | None = None) -> None:
    ids = sheet_ids or db.scalars(select(Sheet.id).where(Sheet.project_id == project_id)).all()
    for sheet_id in ids:
        _delete_sheet(db, sheet_id)
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "project", AccessGrant.scope_id == project_id))
    db.execute(delete(Project).where(Project.id == project_id))


def _delete_workspace(
    db: Session,
    workspace_id: str,
    project_ids: list[str] | None = None,
    sheet_ids: list[str] | None = None,
) -> None:
    ids = project_ids or db.scalars(select(Project.id).where(Project.workspace_id == workspace_id)).all()
    ids_set = set(ids)
    sheet_ids_to_delete = list(sheet_ids or [])
    if ids_set:
        sheet_ids_to_delete.extend(
            db.scalars(select(Sheet.id).where(Sheet.project_id.in_(ids_set))).all()
        )
    for sheet_id in dict.fromkeys(sheet_ids_to_delete):
        _delete_sheet(db, sheet_id)
    if ids_set:
        db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "project", AccessGrant.scope_id.in_(ids_set)))
        db.execute(delete(Project).where(Project.id.in_(ids_set)))
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "workspace", AccessGrant.scope_id == workspace_id))
    db.execute(delete(Workspace).where(Workspace.id == workspace_id))


def _apply_tombstones(db: Session, audit_rows: list[dict[str, Any]]) -> None:
    for row_data in sorted(audit_rows, key=lambda row: str(row.get("created_at") or "")):
        event_type = str(row_data.get("event_type") or "")
        payload = _payload_dict(row_data.get("payload"))
        if event_type == "workspace.deleted" and payload.get("workspace_id"):
            _delete_workspace(
                db,
                str(payload["workspace_id"]),
                _payload_list(payload.get("project_ids")),
                _payload_list(payload.get("sheet_ids")),
            )
        elif event_type == "project.deleted" and payload.get("project_id"):
            _delete_project(db, str(payload["project_id"]), _payload_list(payload.get("sheet_ids")))
        elif event_type == "sheet.deleted" and payload.get("sheet_id"):
            _delete_sheet(db, str(payload["sheet_id"]))
        elif event_type == "column.deleted" and payload.get("column_id"):
            column_id = str(payload["column_id"])
            db.execute(delete(CellValue).where(CellValue.column_id == column_id))
            db.execute(delete(SheetColumn).where(SheetColumn.id == column_id))
        elif event_type == "columns.deleted" and isinstance(payload.get("column_ids"), list):
            column_ids = [str(column_id) for column_id in payload["column_ids"]]
            db.execute(delete(CellValue).where(CellValue.column_id.in_(column_ids)))
            db.execute(delete(SheetColumn).where(SheetColumn.id.in_(column_ids)))
        elif event_type == "row.deleted" and payload.get("row_id"):
            row_id = str(payload["row_id"])
            db.execute(delete(CellValue).where(CellValue.row_id == row_id))
            db.execute(delete(SheetRow).where(SheetRow.id == row_id))
        elif event_type == "rows.deleted" and isinstance(payload.get("row_ids"), list):
            row_ids = [str(row_id) for row_id in payload["row_ids"]]
            db.execute(delete(CellValue).where(CellValue.row_id.in_(row_ids)))
            db.execute(delete(SheetRow).where(SheetRow.id.in_(row_ids)))
        elif event_type == "automation.deleted" and payload.get("automation_id"):
            automation_id = str(payload["automation_id"])
            db.execute(delete(AutomationRun).where(AutomationRun.rule_id == automation_id))
            db.execute(delete(AutomationRule).where(AutomationRule.id == automation_id))
        elif event_type == "form.deleted" and payload.get("form_id"):
            form_id = str(payload["form_id"])
            db.execute(delete(FormSubmission).where(FormSubmission.form_id == form_id))
            db.execute(delete(FormField).where(FormField.form_id == form_id))
            db.execute(delete(SheetForm).where(SheetForm.id == form_id))


def _payload_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    return []


def _tombstone_applies_to_values(event_type: str, payload: dict[str, Any], model: type[Any], values: dict[str, Any]) -> bool:
    sheet_id = str(values.get("sheet_id") or values.get("id") or "")
    row_id = str(values.get("row_id") or values.get("id") or "")
    column_id = str(values.get("column_id") or values.get("id") or "")
    project_id = str(values.get("project_id") or values.get("id") or "")
    workspace_id = str(values.get("workspace_id") or values.get("id") or "")
    if model is AccessGrant:
        scope_type = str(values.get("scope_type") or "")
        scope_id = str(values.get("scope_id") or "")
        if scope_type == "sheet":
            sheet_id = scope_id
        elif scope_type == "project":
            project_id = scope_id
        elif scope_type == "workspace":
            workspace_id = scope_id

    if event_type == "workspace.deleted":
        deleted_workspace_id = str(payload.get("workspace_id") or "")
        deleted_project_ids = set(_payload_list(payload.get("project_ids")))
        deleted_sheet_ids = set(_payload_list(payload.get("sheet_ids")))
        if model is Workspace:
            return str(values.get("id") or "") == deleted_workspace_id
        if model is AccessGrant:
            return workspace_id == deleted_workspace_id or project_id in deleted_project_ids or sheet_id in deleted_sheet_ids
        if model is Project:
            return workspace_id == deleted_workspace_id or str(values.get("id") or "") in deleted_project_ids
        if model is Sheet:
            return project_id in deleted_project_ids or str(values.get("id") or "") in deleted_sheet_ids
        if model in {SheetColumn, SheetRow, CellValue, View, AutomationRule, AutomationRun, SyncJob}:
            return sheet_id in deleted_sheet_ids
    if event_type == "project.deleted":
        deleted_project_id = str(payload.get("project_id") or "")
        deleted_sheet_ids = set(_payload_list(payload.get("sheet_ids")))
        if model is Project:
            return str(values.get("id") or "") == deleted_project_id
        if model is AccessGrant:
            return project_id == deleted_project_id or sheet_id in deleted_sheet_ids
        if model is Sheet:
            return project_id == deleted_project_id or str(values.get("id") or "") in deleted_sheet_ids
        if model in {SheetColumn, SheetRow, CellValue, View, AutomationRule, AutomationRun, SyncJob}:
            return sheet_id in deleted_sheet_ids

    if event_type == "sheet.deleted":
        deleted_sheet_id = str(payload.get("sheet_id") or "")
        deleted_form_ids = set(_payload_list(payload.get("form_ids")))
        if model is Sheet:
            return str(values.get("id") or "") == deleted_sheet_id
        if model is AccessGrant:
            return sheet_id == deleted_sheet_id
        if model in {SheetColumn, SheetRow, CellValue, View, SheetForm, FormSubmission, AutomationRule, AutomationRun, SyncJob}:
            return sheet_id == deleted_sheet_id
        if model is FormField:
            return str(values.get("form_id") or "") in deleted_form_ids
    if event_type == "column.deleted":
        deleted_column_id = str(payload.get("column_id") or "")
        if model is SheetColumn:
            return str(values.get("id") or "") == deleted_column_id
        if model is CellValue:
            return column_id == deleted_column_id
        if model is FormField:
            return column_id == deleted_column_id
    if event_type == "columns.deleted":
        deleted_column_ids = set(_payload_list(payload.get("column_ids")))
        if model is SheetColumn:
            return str(values.get("id") or "") in deleted_column_ids
        if model is CellValue:
            return column_id in deleted_column_ids
        if model is FormField:
            return column_id in deleted_column_ids
    if event_type == "row.deleted":
        deleted_row_id = str(payload.get("row_id") or "")
        if model is SheetRow:
            return str(values.get("id") or "") == deleted_row_id
        if model is CellValue:
            return row_id == deleted_row_id
    if event_type == "rows.deleted":
        deleted_row_ids = set(_payload_list(payload.get("row_ids")))
        if model is SheetRow:
            return str(values.get("id") or "") in deleted_row_ids
        if model is CellValue:
            return row_id in deleted_row_ids
    if event_type == "automation.deleted":
        deleted_automation_id = str(payload.get("automation_id") or "")
        if model is AutomationRule:
            return str(values.get("id") or "") == deleted_automation_id
        if model is AutomationRun:
            return str(values.get("rule_id") or "") == deleted_automation_id
    if event_type == "form.deleted":
        deleted_form_id = str(payload.get("form_id") or "")
        if model is SheetForm:
            return str(values.get("id") or "") == deleted_form_id
        if model in {FormField, FormSubmission}:
            return str(values.get("form_id") or "") == deleted_form_id
    return False


def _local_tombstone_timestamp(db: Session, model: type[Any], values: dict[str, Any]) -> datetime | None:
    latest: datetime | None = None
    audit_events = db.scalars(select(AuditEvent).where(AuditEvent.event_type.in_(DELETE_EVENT_TYPES))).all()
    for audit_event in audit_events:
        payload = _payload_dict(audit_event.payload)
        if not _tombstone_applies_to_values(audit_event.event_type, payload, model, values):
            continue
        timestamp = _parse_state_datetime(audit_event.created_at)
        if timestamp is not None and (latest is None or timestamp > latest):
            latest = timestamp
    return latest


def _is_blocked_by_local_tombstone(db: Session, model: type[Any], values: dict[str, Any], row_data: dict[str, Any]) -> bool:
    tombstone_at = _local_tombstone_timestamp(db, model, values)
    if tombstone_at is None:
        return False
    incoming_at = _row_timestamp(row_data)
    return incoming_at is None or tombstone_at >= incoming_at


def merge_database_state(db: Session, payload: dict[str, Any]) -> None:
    tables = payload.get("tables") or {}
    _apply_tombstones(db, tables.get(AuditEvent.__tablename__) or [])
    db.flush()

    for model in STATE_MODELS:
        table_rows = tables.get(model.__tablename__) or []
        for row_data in table_rows:
            values = _row_values_for_model(model, row_data)
            if not values:
                continue
            existing = _find_existing_row(db, model, values)
            if existing is None:
                if _is_blocked_by_local_tombstone(db, model, values, row_data):
                    continue
                db.add(model(**values))
            elif _incoming_wins(existing, row_data):
                _update_existing_row(existing, values)
    db.commit()


def local_state_is_empty(db: Session) -> bool:
    for model in (Workspace, Sheet, CellValue):
        if db.scalar(select(model.id).limit(1)):
            return False
    return True


class DatabricksStateStore:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def is_ready(self) -> bool:
        return self.settings.databricks_state_configured

    def _connection_kwargs(self, credentials_provider: Any | None = None) -> dict[str, Any]:
        kwargs = {
            "server_hostname": self.settings.databricks_server_hostname,
            "http_path": self.settings.databricks_effective_http_path,
        }
        if self.settings.databricks_access_token:
            kwargs["access_token"] = self.settings.databricks_access_token
        elif credentials_provider is not None:
            kwargs["credentials_provider"] = credentials_provider
        return kwargs

    def _credentials_provider(self) -> Any | None:
        if self.settings.databricks_access_token:
            return None

        from databricks.sdk.core import Config, oauth_service_principal

        def credentials_provider() -> Any:
            config = Config(
                host=f"https://{self.settings.databricks_server_hostname}",
                client_id=self.settings.databricks_client_id,
                client_secret=self.settings.databricks_client_secret,
            )
            return oauth_service_principal(config)

        return credentials_provider

    def qualified_state_table(self) -> str:
        return (
            f"`{self.settings.databricks_catalog}`."
            f"`{self.settings.databricks_schema}`."
            f"`{self.settings.smartpage_state_table}`"
        )

    def qualified_live_changes_table(self) -> str:
        return (
            f"`{self.settings.databricks_catalog}`."
            f"`{self.settings.databricks_schema}`."
            f"`{self.settings.smartpage_live_changes_table}`"
        )

    def qualified_state_chunks_table(self) -> str:
        return (
            f"`{self.settings.databricks_catalog}`."
            f"`{self.settings.databricks_schema}`."
            f"`{self.settings.smartpage_state_table}_chunks`"
        )

    def qualified_live_change_chunks_table(self) -> str:
        return (
            f"`{self.settings.databricks_catalog}`."
            f"`{self.settings.databricks_schema}`."
            f"`{self.settings.smartpage_live_changes_table}_chunks`"
        )

    def save(self, db: Session) -> bool:
        if not self.is_ready():
            return False

        from databricks import sql

        payload = serialize_database_state(db)
        saved_at_value = _payload_saved_at(payload) or datetime.now(timezone.utc)
        saved_at = saved_at_value.isoformat()
        payload_json = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        chunks = _chunk_text(payload_json, self.settings.smartpage_state_chunk_size)
        snapshot_id = str(uuid.uuid4())
        change_id = str(uuid.uuid4())
        credentials_provider = self._credentials_provider()
        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._create_state_table_sql())
                cursor.execute(self._create_live_changes_table_sql())
                cursor.execute(self._create_state_chunks_table_sql())
                cursor.execute(self._create_live_change_chunks_table_sql())
                self._commit_connection(connection)
                for chunk_index, chunk in enumerate(chunks):
                    chunk_params = {
                        "state_key": self.settings.smartpage_state_key,
                        "snapshot_id": snapshot_id,
                        "chunk_index": chunk_index,
                        "chunk_count": len(chunks),
                        "payload_chunk": chunk,
                        "saved_at": saved_at,
                    }
                    cursor.execute(self._insert_state_chunk_sql(), chunk_params)
                    cursor.execute(
                        self._insert_live_change_chunk_sql(),
                        {
                            **chunk_params,
                            "source_id": self.settings.smartpage_instance_id,
                            "change_id": change_id,
                        },
                    )
                self._commit_connection(connection)
                self._cleanup_state_tables_if_due(cursor, connection, saved_at_value)
        _mark_applied_state(saved_at_value)
        return True

    def save_change(self, payload: dict[str, Any]) -> bool:
        """Append a small operational-state delta without replacing the latest full snapshot."""
        if not self.is_ready():
            return False

        from databricks import sql

        saved_at_value = _payload_saved_at(payload) or datetime.now(timezone.utc)
        saved_at = saved_at_value.isoformat()
        payload_json = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
        chunks = _chunk_text(payload_json, self.settings.smartpage_state_chunk_size)
        snapshot_id = str(uuid.uuid4())
        change_id = str(uuid.uuid4())
        credentials_provider = self._credentials_provider()
        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._create_live_changes_table_sql())
                cursor.execute(self._create_live_change_chunks_table_sql())
                self._commit_connection(connection)
                for chunk_index, chunk in enumerate(chunks):
                    cursor.execute(
                        self._insert_live_change_chunk_sql(),
                        {
                            "state_key": self.settings.smartpage_state_key,
                            "source_id": self.settings.smartpage_instance_id,
                            "change_id": change_id,
                            "snapshot_id": snapshot_id,
                            "chunk_index": chunk_index,
                            "chunk_count": len(chunks),
                            "payload_chunk": chunk,
                            "saved_at": saved_at,
                        },
                    )
                self._commit_connection(connection)
        return True

    def fetch_latest(self) -> dict[str, Any] | None:
        if not self.is_ready():
            return None

        from databricks import sql

        credentials_provider = self._credentials_provider()
        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._create_state_table_sql())
                cursor.execute(self._create_state_chunks_table_sql())
                self._commit_connection(connection)
                cursor.execute(
                    self._select_recent_state_chunk_snapshots_sql(),
                    {"state_key": self.settings.smartpage_state_key},
                )
                snapshot_rows = cursor.fetchall()
                for snapshot_index, snapshot_row in enumerate(snapshot_rows):
                    snapshot_id = self._row_value(snapshot_row, "snapshot_id", 0)
                    if not snapshot_id:
                        continue
                    cursor.execute(
                        self._select_state_chunks_sql(),
                        {
                            "state_key": self.settings.smartpage_state_key,
                            "snapshot_id": snapshot_id,
                        },
                    )
                    payload = self._payload_from_chunk_rows(cursor.fetchall())
                    if payload is not None:
                        if snapshot_index > 0:
                            logger.warning(
                                "Recovered SmartPage state from an older complete snapshot after skipping %s incomplete snapshot(s).",
                                snapshot_index,
                            )
                        return payload
                cursor.execute(
                    self._select_state_sql(),
                    {"state_key": self.settings.smartpage_state_key},
                )
                rows = cursor.fetchall()
        if not rows:
            return None
        payload_json = self._row_value(rows[0], "payload_json", 0)
        if not payload_json:
            return None
        payload = json.loads(str(payload_json))
        if "saved_at" not in payload:
            saved_at = self._row_value(rows[0], "saved_at", 1)
            parsed_saved_at = _parse_state_datetime(saved_at)
            if parsed_saved_at is not None:
                payload["saved_at"] = parsed_saved_at.isoformat()
        return payload

    def fetch_changes_since(self, saved_after: datetime | None) -> list[dict[str, Any]]:
        if not self.is_ready():
            return []

        from databricks import sql

        credentials_provider = self._credentials_provider()
        params: dict[str, Any] = {
            "state_key": self.settings.smartpage_state_key,
            "source_id": self.settings.smartpage_instance_id,
        }
        if saved_after is not None:
            params["saved_after"] = saved_after.isoformat()
        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                cursor.execute(self._create_live_changes_table_sql())
                cursor.execute(self._create_live_change_chunks_table_sql())
                self._commit_connection(connection)
                cursor.execute(self._select_live_change_chunk_snapshots_sql(saved_after is not None), params)
                chunk_snapshots = cursor.fetchall()
                if chunk_snapshots:
                    payloads: list[dict[str, Any]] = []
                    for snapshot_row in chunk_snapshots:
                        change_id = self._row_value(snapshot_row, "change_id", 0)
                        snapshot_id = self._row_value(snapshot_row, "snapshot_id", 1)
                        if not change_id or not snapshot_id:
                            continue
                        cursor.execute(
                            self._select_live_change_chunks_sql(),
                            {
                                "state_key": self.settings.smartpage_state_key,
                                "source_id": self.settings.smartpage_instance_id,
                                "change_id": change_id,
                                "snapshot_id": snapshot_id,
                            },
                        )
                        payload = self._payload_from_chunk_rows(cursor.fetchall())
                        if payload is not None:
                            payloads.append(payload)
                    return payloads
                cursor.execute(self._select_live_changes_sql(saved_after is not None), params)
                rows = cursor.fetchall()

        payloads: list[dict[str, Any]] = []
        for row in rows:
            payload_json = self._row_value(row, "payload_json", 0)
            if not payload_json:
                continue
            payload = json.loads(str(payload_json))
            if "saved_at" not in payload:
                saved_at = self._row_value(row, "saved_at", 1)
                parsed_saved_at = _parse_state_datetime(saved_at)
                if parsed_saved_at is not None:
                    payload["saved_at"] = parsed_saved_at.isoformat()
            payloads.append(payload)
        return payloads

    def restore_if_empty(self, db: Session) -> bool:
        if not local_state_is_empty(db):
            return False
        payload = self.fetch_latest()
        if payload is None:
            return False
        restore_database_state(db, payload)
        saved_at = _payload_saved_at(payload)
        _mark_applied_state(saved_at)
        _mark_seen_live_change(saved_at)
        return True

    def restore_if_newer(self, db: Session, force: bool = False) -> dict[str, Any]:
        if not self.is_ready():
            return {"refreshed": False, "reason": "not_configured"}

        global _last_state_pull_checked_at
        now = datetime.now(timezone.utc)
        with _state_marker_lock:
            if (
                not force
                and _last_state_pull_checked_at is not None
                and (now - _last_state_pull_checked_at).total_seconds()
                < max(1, self.settings.smartpage_state_pull_seconds)
            ):
                return {"refreshed": False, "reason": "throttled"}
            _last_state_pull_checked_at = now
            last_applied = _last_applied_state_saved_at
            last_seen_change = _last_live_change_seen_at

        changes = self.fetch_changes_since(last_seen_change)
        refreshed = False
        newest_seen = last_seen_change
        for change_payload in changes:
            saved_at = _payload_saved_at(change_payload)
            merge_database_state(db, change_payload)
            if saved_at is not None:
                newest_seen = saved_at if newest_seen is None else max(newest_seen, saved_at)
            refreshed = True
        if refreshed:
            _mark_seen_live_change(newest_seen)
            if newest_seen is not None:
                _mark_applied_state(newest_seen)
            return {
                "refreshed": True,
                "source": "changes",
                "saved_at": newest_seen.isoformat() if newest_seen else None,
                "change_count": len(changes),
            }

        payload = self.fetch_latest()
        saved_at = _payload_saved_at(payload)
        if payload is None or saved_at is None:
            return {"refreshed": False, "reason": "empty"}
        if last_applied is not None and saved_at <= last_applied:
            return {
                "refreshed": False,
                "reason": "current",
                "saved_at": saved_at.isoformat(),
            }

        merge_database_state(db, payload)
        _mark_applied_state(saved_at)
        _mark_seen_live_change(saved_at)
        return {"refreshed": True, "saved_at": saved_at.isoformat()}

    def _create_state_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS {self.qualified_state_table()} (
  state_key STRING NOT NULL,
  payload_json STRING NOT NULL,
  saved_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _create_live_changes_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS {self.qualified_live_changes_table()} (
  state_key STRING NOT NULL,
  source_id STRING NOT NULL,
  change_id STRING NOT NULL,
  payload_json STRING NOT NULL,
  saved_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _create_state_chunks_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS {self.qualified_state_chunks_table()} (
  state_key STRING NOT NULL,
  snapshot_id STRING NOT NULL,
  chunk_index BIGINT NOT NULL,
  chunk_count BIGINT NOT NULL,
  payload_chunk STRING NOT NULL,
  saved_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _create_live_change_chunks_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS {self.qualified_live_change_chunks_table()} (
  state_key STRING NOT NULL,
  source_id STRING NOT NULL,
  change_id STRING NOT NULL,
  snapshot_id STRING NOT NULL,
  chunk_index BIGINT NOT NULL,
  chunk_count BIGINT NOT NULL,
  payload_chunk STRING NOT NULL,
  saved_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _insert_state_sql(self) -> str:
        return f"""
INSERT INTO {self.qualified_state_table()} (state_key, payload_json, saved_at)
VALUES (:state_key, :payload_json, :saved_at)
"""

    def _insert_live_change_sql(self) -> str:
        return f"""
INSERT INTO {self.qualified_live_changes_table()}
(state_key, source_id, change_id, payload_json, saved_at)
VALUES (:state_key, :source_id, :change_id, :payload_json, :saved_at)
"""

    def _insert_state_chunk_sql(self) -> str:
        return f"""
INSERT INTO {self.qualified_state_chunks_table()}
(state_key, snapshot_id, chunk_index, chunk_count, payload_chunk, saved_at)
VALUES (:state_key, :snapshot_id, :chunk_index, :chunk_count, :payload_chunk, CAST(:saved_at AS TIMESTAMP))
"""

    def _insert_live_change_chunk_sql(self) -> str:
        return f"""
INSERT INTO {self.qualified_live_change_chunks_table()}
(state_key, source_id, change_id, snapshot_id, chunk_index, chunk_count, payload_chunk, saved_at)
VALUES (:state_key, :source_id, :change_id, :snapshot_id, :chunk_index, :chunk_count, :payload_chunk, CAST(:saved_at AS TIMESTAMP))
"""

    def _select_state_sql(self) -> str:
        return (
            f"SELECT payload_json, saved_at FROM {self.qualified_state_table()} "
            "WHERE state_key = :state_key ORDER BY saved_at DESC LIMIT 1"
        )

    def _select_recent_state_chunk_snapshots_sql(self) -> str:
        return (
            f"SELECT DISTINCT snapshot_id, saved_at FROM {self.qualified_state_chunks_table()} "
            "WHERE state_key = :state_key ORDER BY saved_at DESC, snapshot_id DESC LIMIT 25"
        )

    def _select_state_chunks_sql(self) -> str:
        return (
            f"SELECT payload_chunk, saved_at, chunk_index, chunk_count FROM {self.qualified_state_chunks_table()} "
            "WHERE state_key = :state_key AND snapshot_id = :snapshot_id ORDER BY chunk_index ASC"
        )

    def _select_live_changes_sql(self, has_saved_after: bool) -> str:
        saved_after_filter = "AND saved_at > CAST(:saved_after AS TIMESTAMP)" if has_saved_after else ""
        return (
            f"SELECT payload_json, saved_at FROM {self.qualified_live_changes_table()} "
            "WHERE state_key = :state_key AND source_id <> :source_id "
            f"{saved_after_filter} ORDER BY saved_at ASC LIMIT 100"
        )

    def _select_live_change_chunk_snapshots_sql(self, has_saved_after: bool) -> str:
        saved_after_filter = "AND saved_at > CAST(:saved_after AS TIMESTAMP)" if has_saved_after else ""
        return (
            f"SELECT DISTINCT change_id, snapshot_id, saved_at FROM {self.qualified_live_change_chunks_table()} "
            "WHERE state_key = :state_key AND source_id <> :source_id "
            f"{saved_after_filter} ORDER BY saved_at ASC LIMIT 100"
        )

    def _select_live_change_chunks_sql(self) -> str:
        return (
            f"SELECT payload_chunk, saved_at, chunk_index, chunk_count FROM {self.qualified_live_change_chunks_table()} "
            "WHERE state_key = :state_key AND source_id <> :source_id "
            "AND change_id = :change_id AND snapshot_id = :snapshot_id ORDER BY chunk_index ASC"
        )

    def _cleanup_state_tables_if_due(self, cursor: Any, connection: Any, saved_at: datetime) -> None:
        if not _take_state_cleanup_due(self.settings, saved_at):
            return
        cutoff = saved_at - timedelta(days=max(1, self.settings.smartpage_state_retention_days))
        params = {
            "state_key": self.settings.smartpage_state_key,
            "cutoff": cutoff.isoformat(),
        }
        try:
            cursor.execute(self._delete_old_state_snapshots_sql(), params)
            cursor.execute(self._delete_old_live_changes_sql(), params)
            cursor.execute(self._delete_old_state_chunks_sql(), params)
            cursor.execute(self._delete_old_live_change_chunks_sql(), params)
            self._commit_connection(connection)
        except Exception:
            logger.warning("Failed to clean up old SmartPage Databricks state rows.", exc_info=True)

    def _delete_old_state_snapshots_sql(self) -> str:
        table = self.qualified_state_table()
        return (
            f"DELETE FROM {table} "
            "WHERE state_key = :state_key "
            "AND saved_at < CAST(:cutoff AS TIMESTAMP) "
            f"AND saved_at < (SELECT max(saved_at) FROM {table} WHERE state_key = :state_key)"
        )

    def _delete_old_live_changes_sql(self) -> str:
        table = self.qualified_live_changes_table()
        return (
            f"DELETE FROM {table} "
            "WHERE state_key = :state_key "
            "AND saved_at < CAST(:cutoff AS TIMESTAMP) "
            f"AND saved_at < (SELECT max(saved_at) FROM {table} WHERE state_key = :state_key)"
        )

    def _delete_old_state_chunks_sql(self) -> str:
        table = self.qualified_state_chunks_table()
        return (
            f"DELETE FROM {table} "
            "WHERE state_key = :state_key "
            "AND saved_at < CAST(:cutoff AS TIMESTAMP) "
            f"AND saved_at < (SELECT max(saved_at) FROM {table} WHERE state_key = :state_key)"
        )

    def _delete_old_live_change_chunks_sql(self) -> str:
        table = self.qualified_live_change_chunks_table()
        return (
            f"DELETE FROM {table} "
            "WHERE state_key = :state_key "
            "AND saved_at < CAST(:cutoff AS TIMESTAMP) "
            f"AND saved_at < (SELECT max(saved_at) FROM {table} WHERE state_key = :state_key)"
        )

    def _commit_connection(self, connection: Any) -> None:
        commit = getattr(connection, "commit", None)
        if callable(commit):
            commit()

    def _payload_from_chunk_rows(self, rows: list[Any]) -> dict[str, Any] | None:
        if not rows:
            return None
        expected_count = self._row_value(rows[0], "chunk_count", 3)
        ordered = sorted(rows, key=lambda row: int(self._row_value(row, "chunk_index", 2) or 0))
        if expected_count is not None and len(ordered) != int(expected_count):
            logger.warning("Incomplete SmartPage state chunk set: expected %s, got %s.", expected_count, len(ordered))
            return None
        payload_json = "".join(str(self._row_value(row, "payload_chunk", 0) or "") for row in ordered)
        if not payload_json:
            return None
        payload = json.loads(payload_json)
        if "saved_at" not in payload:
            saved_at = self._row_value(rows[0], "saved_at", 1)
            parsed_saved_at = _parse_state_datetime(saved_at)
            if parsed_saved_at is not None:
                payload["saved_at"] = parsed_saved_at.isoformat()
        return payload

    def _row_value(self, row: Any, attribute: str, index: int) -> Any:
        value = getattr(row, attribute, None)
        if value is not None:
            return value
        try:
            return row[index]
        except (KeyError, IndexError, TypeError):
            return None


def persist_databricks_state_snapshot(only_if_dirty: bool = False) -> bool:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return False
    dirty_taken = False
    if only_if_dirty:
        dirty_taken = _take_state_dirty_flag()
        if not dirty_taken:
            return False
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            return DatabricksStateStore(settings).save(db)
    except Exception:
        if dirty_taken:
            mark_databricks_state_dirty()
        logger.exception("Failed to persist SmartPage operational state to Databricks.")
        return False


def persist_databricks_form_state_change(form_id: str) -> bool:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return False
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            payload = serialize_form_state_change(db, form_id)
            return DatabricksStateStore(settings).save_change(payload)
    except Exception:
        logger.exception("Failed to persist SmartPage form state change to Databricks.")
        return False


def persist_databricks_automation_state_change(
    automation_id: str,
    run_id: str | None = None,
) -> bool:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return False
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            payload = serialize_automation_state_change(db, automation_id, run_id)
            return DatabricksStateStore(settings).save_change(payload)
    except Exception:
        logger.exception("Failed to persist SmartPage automation state change to Databricks.")
        return False


def flush_databricks_state_if_dirty() -> bool:
    return persist_databricks_state_snapshot(only_if_dirty=True)


def restore_databricks_state_if_empty() -> bool:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return False
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            return DatabricksStateStore(settings).restore_if_empty(db)
    except Exception:
        logger.exception("Failed to restore SmartPage operational state from Databricks.")
        return False


def restore_latest_databricks_state() -> bool:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return False
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            store = DatabricksStateStore(settings)
            payload = store.fetch_latest()
            if payload is None:
                return False
            restore_database_state(db, payload)
            saved_at = _payload_saved_at(payload)
            _mark_applied_state(saved_at)
            _mark_seen_live_change(saved_at)
            logger.info("Restored the latest validated SmartPage state snapshot at startup.")
            return True
    except Exception:
        logger.exception("Failed to restore the latest SmartPage operational state from Databricks.")
        return False


def pull_latest_databricks_state_snapshot(force: bool = False) -> dict[str, Any]:
    settings = get_settings()
    if not settings.smartpage_state_sync_enabled:
        return {"refreshed": False, "reason": "disabled"}
    from app.database import SessionLocal

    try:
        with SessionLocal() as db:
            return DatabricksStateStore(settings).restore_if_newer(db, force=force)
    except Exception:
        logger.exception("Failed to pull SmartPage operational state from Databricks.")
        return {"refreshed": False, "reason": "error"}


def should_snapshot_request(method: str, path: str, status_code: int) -> bool:
    if method.upper() not in MUTATING_METHODS:
        return False
    if status_code >= 400:
        return False
    return path.startswith("/api/")
