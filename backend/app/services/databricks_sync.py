from contextlib import suppress
import json
import random
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import AuditEvent, CellValue, Project, Sheet, SheetColumn, SheetRow, SyncJob, Workspace

LEGACY_TABLE_NAME_PREFIX = "dai_dna_smartpage"
TABLE_NAME_PREFIX = "dai_dna_smartpage_dbrx_app"
TABLE_NAME_MAX_LENGTH = 255
DELTA_METADATA_RETRY_ATTEMPTS = 4
DELTA_METADATA_CONFLICT_MARKERS = (
    "DELTA_METADATA_CHANGED",
    "METADATACHANGEDEXCEPTION",
    "DELTA_CONCURRENT_APPEND",
    "CONCURRENTAPPENDEXCEPTION",
    "TRANSACTION CONFLICT DETECTED",
)
PUBLISHED_ROW_COLUMNS = [
    ("tenant_id", "STRING"),
    ("workspace_id", "STRING"),
    ("workspace_name", "STRING"),
    ("project_id", "STRING"),
    ("project_name", "STRING"),
    ("sheet_id", "STRING"),
    ("sheet_name", "STRING"),
    ("row_id", "STRING"),
    ("cell_ids", "STRING"),
    ("column_ids", "STRING"),
    ("row_position", "BIGINT"),
    ("inserted_at", "TIMESTAMP"),
    ("updated_at", "TIMESTAMP"),
    ("published_at", "TIMESTAMP"),
]
SHEET_METADATA_COLUMNS = [
    ("tenant_id", "STRING"),
    ("workspace_id", "STRING"),
    ("workspace_name", "STRING"),
    ("project_id", "STRING"),
    ("project_name", "STRING"),
    ("sheet_id", "STRING"),
    ("sheet_name", "STRING"),
    ("databricks_table_name", "STRING"),
    ("qualified_table_name", "STRING"),
    ("column_metadata", "STRING"),
    ("column_count", "BIGINT"),
    ("row_count", "BIGINT"),
    ("published_at", "TIMESTAMP"),
]
SYNC_LOCK_COLUMNS = [
    ("lock_key", "STRING"),
    ("owner_id", "STRING"),
    ("expires_at", "TIMESTAMP"),
    ("updated_at", "TIMESTAMP"),
]
STRUCTURAL_SYNC_EVENTS = {
    "column.created",
    "columns.created",
    "column.updated",
    "column.deleted",
    "columns.deleted",
    "columns.unhidden",
    "row.created",
    "rows.created",
    "row.updated",
    "row.deleted",
    "rows.deleted",
    "rows.unhidden",
    "csv.imported",
    "excel.imported",
    "sheet.updated",
    "workspace.updated",
    "project.updated",
}
ROW_DELETE_EVENTS = {"row.deleted", "rows.deleted"}


def sql_identifier(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", value.strip().lower())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    if not cleaned:
        cleaned = "sheet"
    if cleaned[0].isdigit():
        cleaned = f"c_{cleaned}"
    return cleaned[:120]


def table_name_for_scope(
    workspace_name: str | None,
    project_name: str | None,
    sheet_name: str | None = None,
) -> str:
    if sheet_name is None:
        sheet_name = str(project_name or "sheet")
        project_name = "general"
    workspace_part = sql_identifier(workspace_name or "unassigned_workspace")
    project_part = sql_identifier(project_name or "general")
    sheet_part = sql_identifier(sheet_name)
    table_name = f"{TABLE_NAME_PREFIX}_{workspace_part}_{project_part}_{sheet_part}"
    return table_name[:TABLE_NAME_MAX_LENGTH]


def is_current_table_name(table_name: str | None) -> bool:
    return str(table_name or "").startswith(f"{TABLE_NAME_PREFIX}_")


def is_legacy_table_name(table_name: str | None) -> bool:
    value = str(table_name or "")
    return value.startswith(f"{LEGACY_TABLE_NAME_PREFIX}_") and not is_current_table_name(value)


def _with_suffix(value: str, suffix: str) -> str:
    max_base_length = TABLE_NAME_MAX_LENGTH - len(suffix)
    return f"{value[:max_base_length]}{suffix}"


@dataclass
class PublishedRow:
    row_id: str
    cell_ids: dict[str, str]
    column_ids: dict[str, str]
    row_position: int
    inserted_at: str
    updated_at: str
    values: dict[str, Any]


@dataclass
class PublishedScope:
    tenant_id: str
    workspace_id: str | None
    workspace_name: str | None
    project_id: str | None
    project_name: str | None
    sheet_id: str
    sheet_name: str


@dataclass
class SheetSyncTarget:
    catalog: str | None
    schema_name: str | None
    server_hostname: str | None
    http_path: str | None
    warehouse_id: str | None
    table_name: str
    qualified_table_name: str | None
    persisted_table_name: str | None
    auth_mode: str
    sheet_id: str
    workspace_name: str | None
    project_name: str | None
    sheet_name: str
    ready: bool


@dataclass
class SyncFailure:
    job_status: str
    sheet_status: str
    message: str


@dataclass
class PublishPlan:
    full: bool
    changed_row_ids: set[str]
    deleted_row_ids: set[str]
    reason: str


class SyncLockBusy(RuntimeError):
    def __init__(self, table_name: str) -> None:
        super().__init__(f"Waiting for another SmartPage sync to finish for {table_name}.")
        self.table_name = table_name


def warehouse_id_from_http_path(http_path: str | None) -> str | None:
    if not http_path:
        return None
    value = http_path.rstrip("/").split("/")[-1].strip()
    return value or None


def _short_error_message(exc: Exception) -> str:
    message = " ".join(str(exc).split())
    return message[:900]


def _sync_identity(settings: Settings) -> str:
    if settings.databricks_access_token:
        return "the identity behind DATABRICKS_ACCESS_TOKEN"
    return settings.databricks_client_id or "the SmartPage Databricks app/service principal"


def _is_delta_metadata_conflict(exc: Exception) -> bool:
    message = str(exc).upper()
    return any(marker in message for marker in DELTA_METADATA_CONFLICT_MARKERS)


def _is_table_missing_error(exc: Exception) -> bool:
    message = str(exc).upper()
    return any(
        marker in message
        for marker in (
            "TABLE_OR_VIEW_NOT_FOUND",
            "TABLE_OR_VIEW_NOT_EXIST",
            "TABLE DOES NOT EXIST",
            "TABLE NOT FOUND",
            "RESOURCE_DOES_NOT_EXIST",
        )
    )


def _is_table_already_exists_error(exc: Exception) -> bool:
    message = str(exc).upper()
    return "TABLE_OR_VIEW_ALREADY_EXISTS" in message or "ALREADY EXISTS" in message


def classify_sync_failure(exc: Exception, settings: Settings) -> SyncFailure:
    message = _short_error_message(exc)
    upper_message = message.upper()
    warehouse_id = settings.databricks_warehouse_id or warehouse_id_from_http_path(
        settings.databricks_effective_http_path
    )
    identity = _sync_identity(settings)

    if _is_delta_metadata_conflict(exc):
        return SyncFailure(
            job_status="failed",
            sheet_status="queued",
            message=(
                "Databricks reported a concurrent Delta metadata update while publishing this sheet. "
                "SmartPage retries these conflicts automatically, but the table was still busy after all retry "
                f"attempts. Try Sync again after the current publish finishes. Original: {message}"
            ),
        )

    if "CONFIG_NOT_AVAILABLE" in upper_message and "SCHEMA.AUTOMERGE" in upper_message:
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_config",
            message=(
                "Databricks SQL warehouse rejected the Spark-only setting "
                "spark.databricks.delta.schema.autoMerge.enabled. SmartPage does not need that setting; it "
                "adds missing Delta columns explicitly during sync. Redeploy the latest backend and remove that "
                "setting from any app, warehouse, or connector configuration. Original: "
                f"{message}"
            ),
        )

    if "WRONG_COLUMN_DEFAULTS_FOR_DELTA_FEATURE_NOT_ENABLED" in upper_message:
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_config",
            message=(
                "Databricks rejected a Delta column DEFAULT clause because the table feature is not enabled. "
                "Redeploy the latest SmartPage backend; it now writes audit timestamps explicitly and does not "
                f"require Delta column defaults. Original: {message}"
            ),
        )

    if "PERMISSION_DENIED" in upper_message and "ATTACH" in upper_message:
        target = warehouse_id or settings.databricks_http_path or "the configured SQL warehouse"
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_permission",
            message=(
                f"Databricks SQL warehouse permission is missing for {target}. Grant CAN USE on the SQL "
                f"warehouse to {identity}, or update DATABRICKS_HTTP_PATH to a warehouse this app can use. "
                f"Target table remains {settings.databricks_catalog}.{settings.databricks_schema}. Original: {message}"
            ),
        )

    if "INSUFFICIENT_PERMISSIONS" in upper_message and "USE SCHEMA" in upper_message:
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_permission",
            message=(
                f"Databricks schema permission is missing for {settings.databricks_catalog}."
                f"{settings.databricks_schema}. SmartPage sync is connecting as {identity}; permissions from "
                "your interactive Databricks user are not inherited by the app runtime. "
                f"Grant USE CATALOG on catalog {settings.databricks_catalog}, "
                f"USE SCHEMA on schema {settings.databricks_catalog}.{settings.databricks_schema}, and "
                f"CREATE TABLE, MODIFY, and SELECT on schema {settings.databricks_catalog}."
                f"{settings.databricks_schema} to {identity}. A personal token only helps if that token's "
                f"user already has those privileges. Original: {message}"
            ),
        )

    if "PERMISSION_DENIED" in upper_message:
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_permission",
            message=(
                "Databricks permission is missing for the configured sync target. The app identity needs "
                f"warehouse access plus USE CATALOG, USE SCHEMA, CREATE TABLE, MODIFY, and SELECT on "
                f"{settings.databricks_catalog}.{settings.databricks_schema}. Original: {message}"
            ),
        )

    if "RESOURCE_DOES_NOT_EXIST" in upper_message or "NOT FOUND" in upper_message:
        return SyncFailure(
            job_status="blocked",
            sheet_status="needs_config",
            message=(
                "Databricks sync target or table is not reachable. Redeploy the latest SmartPage backend so "
                "Databricks DDL/DML is explicitly committed, then check DATABRICKS_SERVER_HOSTNAME, "
                f"DATABRICKS_WAREHOUSE_ID or DATABRICKS_HTTP_PATH, catalog {settings.databricks_catalog}, and schema "
                f"{settings.databricks_schema}. Original: {message}"
            ),
        )

    return SyncFailure(job_status="failed", sheet_status="failed", message=message)


class DatabricksPublisher:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def is_ready(self) -> bool:
        return self.settings.databricks_configured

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

    def publish_sheet(self, db: Session, sheet: Sheet) -> str:
        if not self.is_ready():
            return "Databricks sync skipped because credentials or catalog settings are not configured."

        from databricks import sql

        credentials_provider = None
        if not self.settings.databricks_access_token:
            from databricks.sdk.core import Config, oauth_service_principal

            def credentials_provider() -> Any:
                config = Config(
                    host=f"https://{self.settings.databricks_server_hostname}",
                    client_id=self.settings.databricks_client_id,
                    client_secret=self.settings.databricks_client_secret,
                )
                return oauth_service_principal(config)

        columns = db.scalars(
            select(SheetColumn)
            .where(
                SheetColumn.sheet_id == sheet.id,
                SheetColumn.hidden.is_(False),
                SheetColumn.deleted_at.is_(None),
            )
            .order_by(SheetColumn.position)
        ).all()
        rows = db.scalars(
            select(SheetRow)
            .where(
                SheetRow.sheet_id == sheet.id,
                SheetRow.hidden.is_(False),
                SheetRow.deleted_at.is_(None),
            )
            .order_by(SheetRow.position)
        ).all()
        cells = db.scalars(select(CellValue).where(CellValue.sheet_id == sheet.id)).all()
        scope = self._sheet_scope(db, sheet)
        table_name = self._ensure_current_table_name_for_sheet(db, sheet, scope)
        physical_columns = self._physical_columns(columns)
        publish_plan = self._publish_plan(db, sheet)
        if publish_plan.full:
            rows_to_publish = rows
        else:
            changed_row_ids = publish_plan.changed_row_ids
            rows_to_publish = [row for row in rows if row.id in changed_row_ids]
        published_rows = self._published_rows(rows_to_publish, cells, physical_columns)
        if not publish_plan.full:
            published_row_ids = {row.row_id for row in published_rows}
            publish_plan.deleted_row_ids.update(
                row.id for row in rows_to_publish if row.id not in published_row_ids
            )
        legacy_staging_table_name = self._legacy_staging_table_name(table_name, sheet.id)

        for attempt in range(1, DELTA_METADATA_RETRY_ATTEMPTS + 1):
            published_at_dt = datetime.now(timezone.utc)
            published_at = self._timestamp_param(published_at_dt)
            sync_token = published_at_dt.strftime("%Y%m%d%H%M%S%f")
            staging_table_name = self._staging_table_name(table_name, sheet.id, sync_token)
            try:
                self._publish_sheet_once(
                    sql,
                    credentials_provider,
                    table_name,
                    legacy_staging_table_name,
                    staging_table_name,
                    physical_columns,
                    scope,
                    published_rows,
                    publish_plan,
                    published_at,
                )
                sheet.databricks_table_name = table_name
                retry_note = "" if attempt == 1 else f" after {attempt} attempts"
                mode_note = "full" if publish_plan.full else "changed"
                return (
                    f"Published {len(published_rows)} {mode_note} rows to "
                    f"{self.qualified_table(table_name)}{retry_note}."
                )
            except SyncLockBusy:
                raise
            except Exception as exc:
                if attempt == DELTA_METADATA_RETRY_ATTEMPTS or not _is_delta_metadata_conflict(exc):
                    raise
                self._sleep_before_metadata_retry(attempt)

        raise RuntimeError("Databricks sync exhausted metadata retry attempts.")

    def _sleep_before_metadata_retry(self, attempt: int) -> None:
        time.sleep(min(20.0, attempt * 2.0 + random.uniform(0.25, 1.75)))

    def _publish_sheet_once(
        self,
        sql_module: Any,
        credentials_provider: Any | None,
        table_name: str,
        legacy_staging_table_name: str,
        staging_table_name: str,
        physical_columns: list[tuple[SheetColumn, str]],
        scope: PublishedScope,
        published_rows: list[PublishedRow],
        publish_plan: PublishPlan,
        published_at: str,
    ) -> None:
        with sql_module.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                if self.settings.databricks_create_namespace:
                    cursor.execute(f"CREATE CATALOG IF NOT EXISTS `{self.settings.databricks_catalog}`")
                    cursor.execute(
                        f"CREATE SCHEMA IF NOT EXISTS `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`"
                    )
                cursor.execute(self._create_sync_lock_table_sql())
                self._commit_connection(connection)
                lock_key = self._lock_key_for_table(table_name)
                lock_acquired = self._acquire_sync_lock(cursor, connection, lock_key)
                if not lock_acquired:
                    raise SyncLockBusy(self.qualified_table(table_name).replace("`", ""))
                try:
                    self._drop_staging_table(cursor, connection, legacy_staging_table_name)
                    self._drop_staging_table(cursor, connection, staging_table_name)
                    cursor.execute(self._create_table_sql(table_name, physical_columns))
                    cursor.execute(self._create_history_table_sql())
                    cursor.execute(self._create_sheet_metadata_table_sql())
                    self._commit_connection(connection)
                    published_columns = self._published_row_columns(physical_columns)
                    self._ensure_table_columns(cursor, table_name, published_columns)
                    self._ensure_named_table_columns(cursor, "smartpage_sheets", SHEET_METADATA_COLUMNS)
                    stale_columns = self._stale_dynamic_columns(cursor, table_name, physical_columns)
                    cursor.execute(self._create_staging_table_sql(table_name, staging_table_name))
                    self._insert_published_rows(
                        cursor,
                        staging_table_name,
                        physical_columns,
                        scope,
                        published_rows,
                        published_at,
                    )
                    if published_rows:
                        cursor.execute(self._merge_staging_rows_sql(table_name, staging_table_name, physical_columns))
                    if publish_plan.full:
                        cursor.execute(
                            self._delete_rows_missing_from_staging_sql(table_name, staging_table_name),
                            {"sheet_id": scope.sheet_id},
                        )
                    elif publish_plan.deleted_row_ids:
                        cursor.execute(
                            self._delete_rows_by_id_sql(table_name, publish_plan.deleted_row_ids),
                            {"sheet_id": scope.sheet_id},
                        )
                    if stale_columns:
                        cursor.execute(
                            self._clear_stale_columns_sql(table_name, stale_columns),
                            {"sheet_id": scope.sheet_id},
                        )
                    cursor.execute(self._delete_sheet_metadata_sql(), {"sheet_id": scope.sheet_id})
                    cursor.execute(
                        self._insert_sheet_metadata_sql(),
                        {
                            **self._scope_params(scope),
                            "databricks_table_name": table_name,
                            "qualified_table_name": self.qualified_table(table_name).replace("`", ""),
                            "column_metadata": json.dumps(
                                self._column_metadata(physical_columns),
                                ensure_ascii=True,
                            ),
                            "column_count": len(physical_columns),
                            "row_count": len(published_rows),
                            "published_at": published_at,
                        },
                    )
                    cursor.execute(
                        self._insert_history_sql(),
                        {
                            "sheet_id": scope.sheet_id,
                            "sheet_name": scope.sheet_name,
                            "row_count": len(published_rows),
                            "published_at": published_at,
                        },
                    )
                    self._commit_connection(connection)
                finally:
                    with suppress(Exception):
                        self._drop_staging_table(cursor, connection, staging_table_name)
                    with suppress(Exception):
                        self._release_sync_lock(cursor, connection, lock_key)

    def _commit_connection(self, connection: Any) -> None:
        commit = getattr(connection, "commit", None)
        if callable(commit):
            commit()

    def qualified_table(self, table_name: str) -> str:
        return f"`{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`{table_name}`"

    def qualified_named_table(self, table_name: str) -> str:
        return f"`{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`{table_name}`"

    def _lock_table_name(self) -> str:
        return sql_identifier(self.settings.smartpage_sync_lock_table)

    def _qualified_lock_table(self) -> str:
        return self.qualified_named_table(self._lock_table_name())

    def _lock_key_for_table(self, table_name: str) -> str:
        return self.qualified_table(table_name).replace("`", "")

    def _create_sync_lock_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS {self._qualified_lock_table()} (
  lock_key STRING NOT NULL,
  owner_id STRING NOT NULL,
  expires_at TIMESTAMP NOT NULL,
  updated_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _acquire_sync_lock(self, cursor: Any, connection: Any, lock_key: str) -> bool:
        owner_id = self.settings.smartpage_instance_id
        for attempt in range(1, DELTA_METADATA_RETRY_ATTEMPTS + 1):
            now = datetime.now(timezone.utc)
            expires_at = now + timedelta(seconds=max(10, self.settings.smartpage_sync_lock_ttl_seconds))
            params = {
                "lock_key": lock_key,
                "owner_id": owner_id,
                "expires_at": expires_at.isoformat(),
                "updated_at": now.isoformat(),
            }
            try:
                cursor.execute(
                    f"DELETE FROM {self._qualified_lock_table()} "
                    "WHERE lock_key = :lock_key AND expires_at <= current_timestamp()",
                    {"lock_key": lock_key},
                )
                cursor.execute(self._merge_sync_lock_sql(), params)
                self._commit_connection(connection)
                cursor.execute(
                    f"SELECT owner_id FROM {self._qualified_lock_table()} "
                    "WHERE lock_key = :lock_key AND expires_at > current_timestamp() "
                    "ORDER BY updated_at DESC LIMIT 20",
                    {"lock_key": lock_key},
                )
                owners = {str(self._row_value(row, "owner_id", 0) or "") for row in cursor.fetchall()}
                owners.discard("")
                return bool(owners) and owners == {owner_id}
            except Exception as exc:
                if attempt == DELTA_METADATA_RETRY_ATTEMPTS or not _is_delta_metadata_conflict(exc):
                    raise
                self._commit_connection(connection)
                self._sleep_before_metadata_retry(attempt)
        return False

    def _merge_sync_lock_sql(self) -> str:
        return f"""
MERGE INTO {self._qualified_lock_table()} AS target
USING (
  SELECT
    :lock_key AS lock_key,
    :owner_id AS owner_id,
    CAST(:expires_at AS TIMESTAMP) AS expires_at,
    CAST(:updated_at AS TIMESTAMP) AS updated_at
) AS source
ON target.lock_key = source.lock_key
WHEN MATCHED AND (target.owner_id = source.owner_id OR target.expires_at <= current_timestamp()) THEN
  UPDATE SET owner_id = source.owner_id, expires_at = source.expires_at, updated_at = source.updated_at
WHEN NOT MATCHED THEN
  INSERT (lock_key, owner_id, expires_at, updated_at)
  VALUES (source.lock_key, source.owner_id, source.expires_at, source.updated_at)
"""

    def _release_sync_lock(self, cursor: Any, connection: Any, lock_key: str) -> None:
        cursor.execute(
            f"DELETE FROM {self._qualified_lock_table()} WHERE lock_key = :lock_key AND owner_id = :owner_id",
            {"lock_key": lock_key, "owner_id": self.settings.smartpage_instance_id},
        )
        self._commit_connection(connection)

    def _legacy_staging_table_name(self, table_name: str, sheet_id: str) -> str:
        suffix = f"__staging_{sheet_id.replace('-', '')[:8]}"
        return _with_suffix(table_name, suffix)

    def _staging_table_name(self, table_name: str, sheet_id: str, sync_token: str) -> str:
        suffix = f"__staging_{sheet_id.replace('-', '')[:8]}_{sync_token[-14:]}"
        return _with_suffix(table_name, suffix)

    def target_for_sheet(self, db: Session, sheet: Sheet) -> SheetSyncTarget:
        scope = self._sheet_scope(db, sheet)
        table_name = self._desired_table_name_for_sheet(db, sheet, scope)
        qualified_table_name = None
        if self.settings.databricks_catalog and self.settings.databricks_schema:
            qualified_table_name = self.qualified_table(table_name).replace("`", "")
        return SheetSyncTarget(
            catalog=self.settings.databricks_catalog,
            schema_name=self.settings.databricks_schema,
            server_hostname=self.settings.databricks_server_hostname,
            http_path=self.settings.databricks_effective_http_path,
            warehouse_id=self.settings.databricks_warehouse_id
            or warehouse_id_from_http_path(self.settings.databricks_effective_http_path),
            table_name=table_name,
            qualified_table_name=qualified_table_name,
            persisted_table_name=sheet.databricks_table_name,
            auth_mode="personal token" if self.settings.databricks_access_token else "app service principal",
            sheet_id=sheet.id,
            workspace_name=scope.workspace_name,
            project_name=scope.project_name,
            sheet_name=sheet.name,
            ready=self.is_ready(),
        )

    def _sheet_scope(self, db: Session, sheet: Sheet) -> PublishedScope:
        project = db.get(Project, sheet.project_id) if sheet.project_id else None
        workspace = db.get(Workspace, project.workspace_id) if project else None
        return PublishedScope(
            tenant_id=sheet.tenant_id,
            workspace_id=workspace.id if workspace else None,
            workspace_name=workspace.name if workspace else None,
            project_id=project.id if project else None,
            project_name=project.name if project else None,
            sheet_id=sheet.id,
            sheet_name=sheet.name,
        )

    def _scope_params(self, scope: PublishedScope) -> dict[str, str | None]:
        return {
            "tenant_id": scope.tenant_id,
            "workspace_id": scope.workspace_id,
            "workspace_name": scope.workspace_name,
            "project_id": scope.project_id,
            "project_name": scope.project_name,
            "sheet_id": scope.sheet_id,
            "sheet_name": scope.sheet_name,
        }

    def _publish_plan(self, db: Session, sheet: Sheet) -> PublishPlan:
        last_success = db.scalar(
            select(SyncJob.finished_at)
            .where(
                SyncJob.sheet_id == sheet.id,
                SyncJob.status == "succeeded",
                SyncJob.finished_at.is_not(None),
            )
            .order_by(SyncJob.finished_at.desc())
            .limit(1)
        )
        if last_success is None or not sheet.databricks_table_name:
            return PublishPlan(full=True, changed_row_ids=set(), deleted_row_ids=set(), reason="initial")

        structural_event = db.scalar(
            select(AuditEvent.id)
            .where(
                AuditEvent.sheet_id == sheet.id,
                AuditEvent.created_at > last_success,
                AuditEvent.event_type.in_(STRUCTURAL_SYNC_EVENTS),
            )
            .limit(1)
        )
        if structural_event is not None:
            return PublishPlan(full=True, changed_row_ids=set(), deleted_row_ids=set(), reason="structure")

        changed_row_ids = set(
            db.scalars(
                select(SheetRow.id).where(
                    SheetRow.sheet_id == sheet.id,
                    SheetRow.updated_at > last_success,
                )
            ).all()
        )
        changed_row_ids.update(
            db.scalars(
                select(CellValue.row_id).where(
                    CellValue.sheet_id == sheet.id,
                    CellValue.updated_at > last_success,
                )
            ).all()
        )
        deleted_row_ids = self._deleted_row_ids_since(db, sheet, last_success)
        return PublishPlan(
            full=False,
            changed_row_ids=changed_row_ids,
            deleted_row_ids=deleted_row_ids,
            reason="cells",
        )

    def _deleted_row_ids_since(self, db: Session, sheet: Sheet, since: datetime) -> set[str]:
        events = db.scalars(
            select(AuditEvent).where(
                AuditEvent.sheet_id == sheet.id,
                AuditEvent.created_at > since,
                AuditEvent.event_type.in_(ROW_DELETE_EVENTS),
            )
        ).all()
        row_ids: set[str] = set()
        for event in events:
            payload = event.payload or {}
            if event.event_type == "row.deleted" and payload.get("row_id"):
                row_ids.add(str(payload["row_id"]))
            if event.event_type == "rows.deleted":
                row_ids.update(str(row_id) for row_id in payload.get("row_ids", []) if row_id)
        return row_ids

    def _table_name_for_sheet(self, db: Session, sheet: Sheet, scope: PublishedScope) -> str:
        if sheet.databricks_table_name:
            return sheet.databricks_table_name
        return self._desired_table_name_for_sheet(db, sheet, scope)

    def _desired_table_name_for_sheet(self, db: Session, sheet: Sheet, scope: PublishedScope) -> str:
        base_name = table_name_for_scope(scope.workspace_name, scope.project_name, sheet.name)
        return self._available_table_name(db, sheet, base_name)

    def _ensure_current_table_name_for_sheet(self, db: Session, sheet: Sheet, scope: PublishedScope) -> str:
        desired_table_name = self._desired_table_name_for_sheet(db, sheet, scope)
        old_table_name = str(sheet.databricks_table_name or "").strip()
        if not old_table_name:
            return desired_table_name
        if old_table_name == desired_table_name and is_current_table_name(old_table_name):
            return old_table_name
        if not self.is_ready():
            return old_table_name
        renamed_table_name = self.rename_sheet_table(
            db,
            sheet,
            workspace_name=scope.workspace_name,
            project_name=scope.project_name,
            sheet_name=sheet.name,
        )
        return renamed_table_name or sheet.databricks_table_name or desired_table_name

    def _available_table_name(self, db: Session, sheet: Sheet, base_name: str) -> str:
        owner = db.scalar(
            select(Sheet.id)
            .where(
                Sheet.tenant_id == sheet.tenant_id,
                Sheet.id != sheet.id,
                Sheet.databricks_table_name == base_name,
            )
            .limit(1)
        )
        if owner is None:
            return base_name
        return _with_suffix(base_name, f"_{sheet.id.replace('-', '')[:8]}")

    def _renamed_table_name_for_sheet(
        self,
        db: Session,
        sheet: Sheet,
        workspace_name: str | None = None,
        project_name: str | None = None,
        sheet_name: str | None = None,
    ) -> str:
        scope = self._sheet_scope(db, sheet)
        base_name = table_name_for_scope(
            workspace_name if workspace_name is not None else scope.workspace_name,
            project_name if project_name is not None else scope.project_name,
            sheet_name if sheet_name is not None else sheet.name,
        )
        return self._available_table_name(db, sheet, base_name)

    def _rename_table_sql(self, old_table_name: str, new_table_name: str) -> str:
        return f"ALTER TABLE {self.qualified_table(old_table_name)} RENAME TO {self.qualified_table(new_table_name)}"

    def rename_sheet_table(
        self,
        db: Session,
        sheet: Sheet,
        workspace_name: str | None = None,
        project_name: str | None = None,
        sheet_name: str | None = None,
    ) -> str | None:
        old_table_name = str(sheet.databricks_table_name or "").strip()
        if not old_table_name:
            return None
        new_table_name = self._renamed_table_name_for_sheet(
            db,
            sheet,
            workspace_name=workspace_name,
            project_name=project_name,
            sheet_name=sheet_name,
        )
        if old_table_name == new_table_name:
            return None
        if not self.is_ready():
            return None

        from databricks import sql

        credentials_provider = None
        if not self.settings.databricks_access_token:
            from databricks.sdk.core import Config, oauth_service_principal

            def credentials_provider() -> Any:
                config = Config(
                    host=f"https://{self.settings.databricks_server_hostname}",
                    client_id=self.settings.databricks_client_id,
                    client_secret=self.settings.databricks_client_secret,
                )
                return oauth_service_principal(config)

        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                try:
                    cursor.execute(self._rename_table_sql(old_table_name, new_table_name))
                    self._commit_connection(connection)
                except Exception as exc:
                    if not (_is_table_missing_error(exc) or _is_table_already_exists_error(exc)):
                        raise
                    self._commit_connection(connection)
        sheet.databricks_table_name = new_table_name
        return new_table_name

    def _physical_columns(self, columns: list[SheetColumn]) -> list[tuple[SheetColumn, str]]:
        # Spreadsheet labels may match metadata fields such as "Updated At".
        # Keep the backend field canonical and suffix only the user column.
        used: set[str] = {name.lower() for name, _column_type in PUBLISHED_ROW_COLUMNS}
        result: list[tuple[SheetColumn, str]] = []
        for column in columns:
            base = sql_identifier(column.name)
            physical = base
            suffix = 2
            while physical in used:
                physical = f"{base}_{suffix}"
                suffix += 1
            used.add(physical)
            result.append((column, physical))
        return result

    def _column_metadata(self, physical_columns: list[tuple[SheetColumn, str]]) -> list[dict[str, Any]]:
        return [
            {
                "column_id": column.id,
                "name": column.name,
                "physical_name": physical,
                "type": column.type,
                "position": column.position,
                "width": column.width,
                "options": column.options or {},
            }
            for column, physical in physical_columns
        ]

    def _published_rows(
        self,
        rows: list[SheetRow],
        cells: list[CellValue],
        physical_columns: list[tuple[SheetColumn, str]],
    ) -> list[PublishedRow]:
        cell_map: dict[tuple[str, str], CellValue] = {}
        cells_by_row: dict[str, list[CellValue]] = {}
        for cell in cells:
            cell_map[(cell.row_id, cell.column_id)] = cell
            cells_by_row.setdefault(cell.row_id, []).append(cell)

        result: list[PublishedRow] = []
        for row in rows:
            values: dict[str, str | None] = {}
            cell_ids: dict[str, str] = {}
            column_ids = {physical: column.id for column, physical in physical_columns}
            has_data = False
            for column, physical in physical_columns:
                cell = cell_map.get((row.id, column.id))
                value = cell.value if cell else None
                values[physical] = self._string_value(value)
                if cell is not None:
                    cell_ids[physical] = cell.id
                if not self._is_empty_cell_value(value):
                    has_data = True
            if not has_data:
                continue
            row_cells = cells_by_row.get(row.id, [])
            updated_at = self._latest_timestamp(
                [row.created_at, row.updated_at, *[cell.updated_at for cell in row_cells]]
            )
            result.append(
                PublishedRow(
                    row_id=row.id,
                    cell_ids=cell_ids,
                    column_ids=column_ids,
                    row_position=row.position,
                    inserted_at=self._timestamp_param(row.created_at),
                    updated_at=self._timestamp_param(updated_at),
                    values=values,
                )
            )
        return result

    def _is_empty_cell_value(self, value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip() == ""
        if isinstance(value, (list, dict)):
            return len(value) == 0
        return False

    def _latest_timestamp(self, values: list[datetime | None]) -> datetime:
        normalized = [self._normalize_timestamp(value) for value in values if value is not None]
        if not normalized:
            return datetime.now(timezone.utc)
        return max(normalized, key=lambda value: value.timestamp())

    def _timestamp_param(self, value: datetime | None) -> str:
        backend_timezone = ZoneInfo(self.settings.smartpage_backend_timezone)
        return self._normalize_timestamp(value).astimezone(backend_timezone).isoformat()

    def _normalize_timestamp(self, value: datetime | None) -> datetime:
        if value is None:
            return datetime.now(timezone.utc)
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _string_value(self, value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=True)
        return str(value)

    def _create_table_sql(self, table_name: str, physical_columns: list[tuple[SheetColumn, str]]) -> str:
        dynamic_columns = ",\n  ".join(f"`{physical}` STRING" for _, physical in physical_columns)
        if dynamic_columns:
            dynamic_columns = ",\n  " + dynamic_columns
        return f"""
CREATE TABLE IF NOT EXISTS {self.qualified_table(table_name)} (
  tenant_id STRING NOT NULL,
  workspace_id STRING,
  workspace_name STRING,
  project_id STRING,
  project_name STRING,
  sheet_id STRING NOT NULL,
  sheet_name STRING NOT NULL,
  row_id STRING NOT NULL,
  cell_ids STRING,
  column_ids STRING,
  row_position BIGINT NOT NULL,
  inserted_at TIMESTAMP,
  updated_at TIMESTAMP,
  published_at TIMESTAMP{dynamic_columns}
) USING DELTA
"""

    def _published_row_columns(
        self,
        physical_columns: list[tuple[SheetColumn, str]],
    ) -> list[tuple[str, str]]:
        return [*PUBLISHED_ROW_COLUMNS, *[(physical, "STRING") for _, physical in physical_columns]]

    def _describe_table_columns(self, cursor: Any, qualified_table: str) -> set[str]:
        cursor.execute(f"DESCRIBE TABLE {qualified_table}")
        existing: set[str] = set()
        for row in cursor.fetchall():
            column_name = getattr(row, "col_name", None)
            if column_name is None:
                try:
                    column_name = row[0]
                except (KeyError, IndexError, TypeError):
                    column_name = None
            column_name = str(column_name or "").strip()
            if not column_name or column_name.startswith("#"):
                continue
            existing.add(column_name.lower())
        return existing

    def _ensure_table_columns(
        self,
        cursor: Any,
        table_name: str,
        columns: list[tuple[str, str]],
    ) -> None:
        self._ensure_columns(cursor, self.qualified_table(table_name), columns)

    def _ensure_named_table_columns(
        self,
        cursor: Any,
        table_name: str,
        columns: list[tuple[str, str]],
    ) -> None:
        qualified = f"`{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`{table_name}`"
        self._ensure_columns(cursor, qualified, columns)

    def _ensure_columns(
        self,
        cursor: Any,
        qualified_table: str,
        columns: list[tuple[str, str]],
    ) -> None:
        existing_columns = self._describe_table_columns(cursor, qualified_table)
        missing_columns = [
            (name, column_type) for name, column_type in columns if name.lower() not in existing_columns
        ]
        if not missing_columns:
            return
        add_columns = ", ".join(f"`{name}` {column_type}" for name, column_type in missing_columns)
        cursor.execute(f"ALTER TABLE {qualified_table} ADD COLUMNS ({add_columns})")

    def _row_value(self, row: Any, name: str, index: int) -> Any:
        value = getattr(row, name, None)
        if value is not None:
            return value
        try:
            return row[name]
        except (KeyError, TypeError):
            pass
        try:
            return row[index]
        except (IndexError, TypeError):
            return None

    def _stale_dynamic_columns(
        self,
        cursor: Any,
        table_name: str,
        physical_columns: list[tuple[SheetColumn, str]],
    ) -> list[str]:
        existing_columns = self._describe_table_columns(cursor, self.qualified_table(table_name))
        current_dynamic_columns = {physical.lower() for _, physical in physical_columns}
        system_columns = {name.lower() for name, _ in PUBLISHED_ROW_COLUMNS}
        return sorted(existing_columns - current_dynamic_columns - system_columns)

    def _create_staging_table_sql(self, table_name: str, staging_table_name: str) -> str:
        return f"CREATE TABLE {self.qualified_table(staging_table_name)} LIKE {self.qualified_table(table_name)}"

    def _merge_staging_rows_sql(
        self,
        table_name: str,
        staging_table_name: str,
        physical_columns: list[tuple[SheetColumn, str]],
    ) -> str:
        columns = self._published_row_columns(physical_columns)
        update_assignments = ", ".join(f"target.`{name}` = source.`{name}`" for name, _ in columns)
        insert_columns = ", ".join(f"`{name}`" for name, _ in columns)
        insert_values = ", ".join(f"source.`{name}`" for name, _ in columns)
        return f"""
MERGE INTO {self.qualified_table(table_name)} AS target
USING {self.qualified_table(staging_table_name)} AS source
ON target.sheet_id = source.sheet_id AND target.row_id = source.row_id
WHEN MATCHED THEN UPDATE SET {update_assignments}
WHEN NOT MATCHED THEN INSERT ({insert_columns}) VALUES ({insert_values})
"""

    def _delete_rows_missing_from_staging_sql(self, table_name: str, staging_table_name: str) -> str:
        return (
            f"DELETE FROM {self.qualified_table(table_name)} "
            "WHERE sheet_id = :sheet_id "
            f"AND row_id NOT IN (SELECT row_id FROM {self.qualified_table(staging_table_name)} WHERE sheet_id = :sheet_id)"
        )

    def _delete_rows_by_id_sql(self, table_name: str, row_ids: set[str]) -> str:
        row_id_literals = ", ".join(self._sql_literal(row_id, "STRING") for row_id in sorted(row_ids))
        return (
            f"DELETE FROM {self.qualified_table(table_name)} "
            f"WHERE sheet_id = :sheet_id AND row_id IN ({row_id_literals})"
        )

    def _clear_stale_columns_sql(self, table_name: str, stale_columns: list[str]) -> str:
        assignments = ", ".join(f"`{column}` = NULL" for column in stale_columns)
        return f"UPDATE {self.qualified_table(table_name)} SET {assignments} WHERE sheet_id = :sheet_id"

    def _create_history_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_publish_history` (
  sheet_id STRING NOT NULL,
  sheet_name STRING NOT NULL,
  row_count BIGINT NOT NULL,
  published_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _create_sheet_metadata_table_sql(self) -> str:
        return f"""
CREATE TABLE IF NOT EXISTS `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_sheets` (
  tenant_id STRING NOT NULL,
  workspace_id STRING,
  workspace_name STRING,
  project_id STRING,
  project_name STRING,
  sheet_id STRING NOT NULL,
  sheet_name STRING NOT NULL,
  databricks_table_name STRING NOT NULL,
  qualified_table_name STRING NOT NULL,
  column_metadata STRING,
  column_count BIGINT NOT NULL,
  row_count BIGINT NOT NULL,
  published_at TIMESTAMP NOT NULL
) USING DELTA
"""

    def _delete_sheet_rows_sql(self, table_name: str) -> str:
        return f"DELETE FROM {self.qualified_table(table_name)} WHERE sheet_id = :sheet_id"

    def _insert_row_sql(self, table_name: str, physical_columns: list[tuple[SheetColumn, str]]) -> str:
        column_names = [
            *[name for name, _ in PUBLISHED_ROW_COLUMNS],
            *[physical for _, physical in physical_columns],
        ]
        columns_sql = ", ".join(f"`{name}`" for name in column_names)
        values_sql = ", ".join(f":{name}" for name in column_names)
        return f"INSERT INTO {self.qualified_table(table_name)} ({columns_sql}) VALUES ({values_sql})"

    def _insert_rows_values_sql(
        self,
        table_name: str,
        physical_columns: list[tuple[SheetColumn, str]],
        rows: list[dict[str, Any]],
    ) -> str:
        columns = self._published_row_columns(physical_columns)
        columns_sql = ", ".join(f"`{name}`" for name, _ in columns)
        values_sql = ",\n".join(
            "(" + ", ".join(self._sql_literal(row.get(name), column_type) for name, column_type in columns) + ")"
            for row in rows
        )
        return f"INSERT INTO {self.qualified_table(table_name)} ({columns_sql}) VALUES\n{values_sql}"

    def _published_row_params(
        self,
        scope: PublishedScope,
        published_row: PublishedRow,
        published_at: str,
    ) -> dict[str, Any]:
        return {
            **self._scope_params(scope),
            "row_id": published_row.row_id,
            "cell_ids": json.dumps(published_row.cell_ids, ensure_ascii=True),
            "column_ids": json.dumps(published_row.column_ids, ensure_ascii=True),
            "row_position": published_row.row_position,
            "inserted_at": published_row.inserted_at,
            "updated_at": published_row.updated_at,
            "published_at": published_at,
            **published_row.values,
        }

    def _sql_literal(self, value: Any, column_type: str) -> str:
        if value is None:
            return "NULL"
        normalized_type = column_type.upper()
        if normalized_type == "BIGINT":
            return str(int(value))
        escaped = str(value).replace("'", "''")
        if normalized_type == "TIMESTAMP":
            return f"CAST('{escaped}' AS TIMESTAMP)"
        return f"'{escaped}'"

    def _insert_published_rows(
        self,
        cursor: Any,
        table_name: str,
        physical_columns: list[tuple[SheetColumn, str]],
        scope: PublishedScope,
        published_rows: list[PublishedRow],
        published_at: str,
    ) -> None:
        if not published_rows:
            return
        parameters = [
            self._published_row_params(scope, published_row, published_at)
            for published_row in published_rows
        ]
        chunk_size = max(1, self.settings.databricks_insert_chunk_size)
        for index in range(0, len(parameters), chunk_size):
            cursor.execute(self._insert_rows_values_sql(table_name, physical_columns, parameters[index : index + chunk_size]))

    def _replace_table_from_staging_sql(self, table_name: str, staging_table_name: str) -> str:
        return f"CREATE OR REPLACE TABLE {self.qualified_table(table_name)} AS SELECT * FROM {self.qualified_table(staging_table_name)}"

    def _drop_table_sql(self, table_name: str) -> str:
        return f"DROP TABLE IF EXISTS {self.qualified_table(table_name)}"

    def _drop_view_sql(self, table_name: str) -> str:
        return f"DROP VIEW IF EXISTS {self.qualified_table(table_name)}"

    def _drop_staging_table(self, cursor: Any, connection: Any, staging_table_name: str) -> None:
        for statement in (self._drop_table_sql(staging_table_name), self._drop_view_sql(staging_table_name)):
            try:
                cursor.execute(statement)
                self._commit_connection(connection)
            except Exception:
                continue

    def _delete_sheet_metadata_sql(self) -> str:
        return (
            f"DELETE FROM `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_sheets` "
            "WHERE sheet_id = :sheet_id"
        )

    def _insert_sheet_metadata_sql(self) -> str:
        return f"""
INSERT INTO `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_sheets`
(tenant_id, workspace_id, workspace_name, project_id, project_name, sheet_id, sheet_name,
 databricks_table_name, qualified_table_name, column_metadata, column_count, row_count, published_at)
VALUES (:tenant_id, :workspace_id, :workspace_name, :project_id, :project_name, :sheet_id, :sheet_name,
        :databricks_table_name, :qualified_table_name, :column_metadata, :column_count, :row_count, :published_at)
"""

    def _insert_history_sql(self) -> str:
        return f"""
INSERT INTO `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_publish_history`
(sheet_id, sheet_name, row_count, published_at)
VALUES (:sheet_id, :sheet_name, :row_count, :published_at)
"""


def run_sync_job(
    db: Session,
    job: SyncJob,
    publisher: DatabricksPublisher | None = None,
) -> SyncJob:
    sheet = db.get(Sheet, job.sheet_id)
    if sheet is None:
        job.status = "failed"
        job.message = "Sheet no longer exists."
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        return job

    job.status = "running"
    job.started_at = datetime.now(timezone.utc)
    sheet.sync_status = "syncing"
    db.commit()

    return complete_sync_job(db, job, publisher)


def complete_sync_job(
    db: Session,
    job: SyncJob,
    publisher: DatabricksPublisher | None = None,
) -> SyncJob:
    publisher = publisher or DatabricksPublisher()
    sheet = db.get(Sheet, job.sheet_id)
    if sheet is None:
        job.status = "failed"
        job.message = "Sheet no longer exists."
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        return job

    try:
        message = publisher.publish_sheet(db, sheet)
        job.status = "succeeded"
        job.message = message
        sheet.sync_status = "synced" if publisher.is_ready() else "skipped"
    except SyncLockBusy as exc:
        job.status = "pending"
        job.message = str(exc)
        job.started_at = None
        job.finished_at = None
        job.created_at = datetime.now(timezone.utc)
        sheet.sync_status = "waiting"
        db.commit()
        return job
    except Exception as exc:
        failure = classify_sync_failure(exc, publisher.settings)
        job.status = failure.job_status
        job.message = failure.message
        sheet.sync_status = failure.sheet_status
        if _is_delta_metadata_conflict(exc):
            _queue_metadata_retry_job(db, sheet)
    finally:
        if job.status != "pending":
            job.finished_at = datetime.now(timezone.utc)
        db.commit()

    return job


def claim_next_sync_job(db: Session) -> SyncJob | None:
    job = db.scalar(
        select(SyncJob)
        .where(SyncJob.status == "pending")
        .order_by(SyncJob.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if job is None:
        return None
    sheet = db.get(Sheet, job.sheet_id)
    if sheet is None:
        job.status = "failed"
        job.message = "Sheet no longer exists."
        job.finished_at = datetime.now(timezone.utc)
        db.commit()
        return job
    job.status = "running"
    job.started_at = datetime.now(timezone.utc)
    sheet.sync_status = "syncing"
    db.commit()
    return job


def _queue_metadata_retry_job(db: Session, sheet: Sheet) -> None:
    existing = db.scalar(
        select(SyncJob).where(SyncJob.sheet_id == sheet.id, SyncJob.status == "pending")
    )
    if existing is not None:
        return
    db.add(
        SyncJob(
            tenant_id=sheet.tenant_id,
            sheet_id=sheet.id,
            status="pending",
            message="Retry queued after concurrent Delta metadata update.",
        )
    )


def run_sync_job_by_id(
    db: Session,
    job_id: str,
    publisher: DatabricksPublisher | None = None,
) -> SyncJob | None:
    job = db.get(SyncJob, job_id)
    if job is None or job.status != "pending":
        return job
    return run_sync_job(db, job, publisher)


def run_next_sync_job(db: Session, publisher: DatabricksPublisher | None = None) -> SyncJob | None:
    job = claim_next_sync_job(db)
    if job is None:
        return None
    if job.status != "running":
        return job
    return complete_sync_job(db, job, publisher)


def sync_target_for_sheet(
    db: Session,
    sheet: Sheet,
    publisher: DatabricksPublisher | None = None,
) -> SheetSyncTarget:
    publisher = publisher or DatabricksPublisher()
    return publisher.target_for_sheet(db, sheet)


def rename_databricks_table_for_sheet(
    db: Session,
    sheet: Sheet,
    workspace_name: str | None = None,
    project_name: str | None = None,
    sheet_name: str | None = None,
    publisher: DatabricksPublisher | None = None,
) -> str | None:
    publisher = publisher or DatabricksPublisher()
    return publisher.rename_sheet_table(
        db,
        sheet,
        workspace_name=workspace_name,
        project_name=project_name,
        sheet_name=sheet_name,
    )
