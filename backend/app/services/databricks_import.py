import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import CellValue, Project, Sheet, SheetColumn, SheetRow, SyncJob, View, Workspace
from app.schemas import Actor
from app.services.databricks_sync import LEGACY_TABLE_NAME_PREFIX, PUBLISHED_ROW_COLUMNS, TABLE_NAME_PREFIX
from app.services.grid import create_default_grid
from app.services.scopes import next_project_position, next_workspace_position

logger = logging.getLogger(__name__)

METADATA_TABLES = {"smartpage_sheets", "smartpage_publish_history", "smartpage_app_state"}
SYSTEM_COLUMNS = {name.lower() for name, _ in PUBLISHED_ROW_COLUMNS}


@dataclass
class CatalogSheetMetadata:
    table_name: str
    workspace_name: str
    project_name: str
    sheet_name: str
    column_metadata: list[dict[str, Any]]


def _display_name_from_identifier(value: str, fallback: str) -> str:
    cleaned = " ".join(part for part in str(value or "").split("_") if part).strip()
    return cleaned.title() if cleaned else fallback


def metadata_from_table_name(table_name: str) -> CatalogSheetMetadata:
    suffix = table_name
    prefix = f"{TABLE_NAME_PREFIX}_"
    if suffix.startswith(prefix):
        suffix = suffix[len(prefix):]
        parts = [part for part in suffix.split("_") if part]
        if len(parts) >= 3:
            workspace_name = _display_name_from_identifier(parts[0], "Imported Workspace")
            project_name = _display_name_from_identifier(parts[1], "General")
            sheet_name = _display_name_from_identifier("_".join(parts[2:]), "Imported Sheet")
        elif len(parts) >= 2:
            workspace_name = _display_name_from_identifier(parts[0], "Imported Workspace")
            project_name = "General"
            sheet_name = _display_name_from_identifier("_".join(parts[1:]), "Imported Sheet")
        else:
            workspace_name = "Imported Workspace"
            project_name = "General"
            sheet_name = _display_name_from_identifier(suffix, "Imported Sheet")
        return CatalogSheetMetadata(
            table_name=table_name,
            workspace_name=workspace_name,
            project_name=project_name,
            sheet_name=sheet_name,
            column_metadata=[],
        )
    legacy_prefix = f"{LEGACY_TABLE_NAME_PREFIX}_"
    if suffix.startswith(legacy_prefix):
        suffix = suffix[len(legacy_prefix):]
    parts = [part for part in suffix.split("_") if part]
    if len(parts) >= 2:
        workspace_name = _display_name_from_identifier(parts[0], "Imported Workspace")
        sheet_name = _display_name_from_identifier("_".join(parts[1:]), "Imported Sheet")
    else:
        workspace_name = "Imported Workspace"
        sheet_name = _display_name_from_identifier(suffix, "Imported Sheet")
    return CatalogSheetMetadata(
        table_name=table_name,
        workspace_name=workspace_name,
        project_name="General",
        sheet_name=sheet_name,
        column_metadata=[],
    )


class DatabricksCatalogImporter:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def is_ready(self) -> bool:
        return bool(
            self.settings.smartpage_catalog_import_enabled
            and self.settings.databricks_connection_configured
        )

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

    def qualified_table(self, table_name: str) -> str:
        return f"`{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`{table_name}`"

    def import_if_actor_empty(self, db: Session, actor: Actor) -> int:
        # Catalog imports are idempotent and skip already-linked tables.  Running
        # this on each sheet/workspace load keeps existing Unity Catalog tables
        # visible even when a previous session restored only part of the app state.
        return self.import_all(db, actor)

    def import_all(self, db: Session, actor: Actor) -> int:
        """Import catalog SmartPage tables that are not linked to local sheets."""
        if not self.is_ready():
            return 0

        from databricks import sql

        imported_count = 0
        credentials_provider = self._credentials_provider()
        with sql.connect(**self._connection_kwargs(credentials_provider)) as connection:
            with connection.cursor() as cursor:
                metadata = self._load_sheet_metadata(cursor)
                table_names = set(self._list_sheet_tables(cursor))
                table_names.update(metadata)
                for table_name in sorted(table_names):
                    if self._sheet_exists(db, actor, table_name):
                        continue
                    table_metadata = metadata.get(table_name) or metadata_from_table_name(table_name)
                    try:
                        did_import = False
                        with db.begin_nested():
                            did_import = self._import_table(cursor, db, actor, table_metadata)
                        if did_import:
                            imported_count += 1
                    except Exception:
                        logger.exception(
                            "Failed to import SmartPage Databricks table %s.%s.%s.",
                            self.settings.databricks_catalog,
                            self.settings.databricks_schema,
                            table_name,
                        )
        if imported_count:
            self._cleanup_empty_fallback_sheets(db, actor)
        if imported_count:
            db.commit()
        return imported_count

    def _cleanup_empty_fallback_sheets(self, db: Session, actor: Actor) -> None:
        fallback_names = {"Untitled sheet", "Untitled Sheet", "New Sheet"}
        fallback_sheets = db.scalars(
            select(Sheet)
            .where(
                Sheet.tenant_id == actor.tenant_id,
                Sheet.databricks_table_name.is_(None),
                Sheet.name.in_(fallback_names),
            )
        ).all()
        cleanup_project_ids: set[str] = set()
        cleanup_workspace_ids: set[str] = set()
        for sheet in fallback_sheets:
            has_data = db.scalar(
                select(CellValue.id)
                .where(
                    CellValue.sheet_id == sheet.id,
                    CellValue.display_value.is_not(None),
                    CellValue.display_value != "",
                )
                .limit(1)
            )
            if has_data:
                continue
            if sheet.project_id:
                cleanup_project_ids.add(sheet.project_id)
            db.execute(delete(CellValue).where(CellValue.sheet_id == sheet.id))
            db.execute(delete(View).where(View.sheet_id == sheet.id))
            db.execute(delete(SyncJob).where(SyncJob.sheet_id == sheet.id))
            db.execute(delete(SheetColumn).where(SheetColumn.sheet_id == sheet.id))
            db.execute(delete(SheetRow).where(SheetRow.sheet_id == sheet.id))
            db.execute(delete(Sheet).where(Sheet.id == sheet.id))
        for project_id in cleanup_project_ids:
            project = db.get(Project, project_id)
            if project is None or project.name != "General":
                continue
            if db.scalar(select(Sheet.id).where(Sheet.project_id == project.id).limit(1)):
                continue
            cleanup_workspace_ids.add(project.workspace_id)
            db.execute(delete(Project).where(Project.id == project.id))
        for workspace_id in cleanup_workspace_ids:
            workspace = db.get(Workspace, workspace_id)
            if workspace is None or workspace.name != "Workspace":
                continue
            if db.scalar(select(Project.id).where(Project.workspace_id == workspace.id).limit(1)):
                continue
            db.execute(delete(Workspace).where(Workspace.id == workspace.id))

    def _sheet_exists(self, db: Session, actor: Actor, table_name: str) -> bool:
        return bool(
            db.scalar(
                select(Sheet.id)
                .where(
                    Sheet.tenant_id == actor.tenant_id,
                    Sheet.databricks_table_name == table_name,
                )
                .limit(1)
            )
        )

    def _list_sheet_tables(self, cursor: Any) -> list[str]:
        table_names: list[str] = []
        for prefix in (TABLE_NAME_PREFIX, LEGACY_TABLE_NAME_PREFIX):
            try:
                cursor.execute(
                    f"SHOW TABLES IN `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}` "
                    f"LIKE '{prefix}_*'"
                )
                table_names.extend(self._sheet_table_names_from_rows(cursor.fetchall()))
            except Exception:
                logger.exception(
                    "Failed to list SmartPage tables with SQL SHOW TABLES in %s.%s.",
                    self.settings.databricks_catalog,
                    self.settings.databricks_schema,
                )
        if not table_names:
            table_names.extend(self._list_sheet_tables_from_catalog_api())
        return sorted(set(table_names))

    def _sheet_table_names_from_rows(self, rows: list[Any]) -> list[str]:
        table_names: list[str] = []
        for row in rows:
            table_name = (
                self._row_value(row, "tableName", 1)
                or self._row_value(row, "table_name", 1)
                or self._row_value(row, "name", 1)
            )
            table_name = str(table_name or "").strip()
            if self._is_sheet_table_name(table_name):
                table_names.append(table_name)
        return table_names

    def _list_sheet_tables_from_catalog_api(self) -> list[str]:
        try:
            from databricks.sdk import WorkspaceClient
        except Exception:
            logger.exception("Databricks SDK is not available for catalog table discovery.")
            return []

        hostname = str(self.settings.databricks_server_hostname or "").strip()
        if not hostname:
            return []
        kwargs: dict[str, Any] = {
            "host": f"https://{hostname}",
            "product": self.settings.databricks_product_name,
        }
        if self.settings.databricks_access_token:
            kwargs["token"] = self.settings.databricks_access_token
        elif self.settings.databricks_client_id and self.settings.databricks_client_secret:
            kwargs["client_id"] = self.settings.databricks_client_id
            kwargs["client_secret"] = self.settings.databricks_client_secret
        try:
            client = WorkspaceClient(**kwargs)
            tables = client.tables.list(
                catalog_name=str(self.settings.databricks_catalog),
                schema_name=str(self.settings.databricks_schema),
                max_results=1000,
                omit_columns=True,
                omit_properties=True,
            )
            table_names: list[str] = []
            for table in tables:
                table_name = str(getattr(table, "name", "") or "").strip()
                if not table_name:
                    full_name = str(getattr(table, "full_name", "") or "").strip()
                    table_name = full_name.rsplit(".", 1)[-1] if full_name else ""
                if self._is_sheet_table_name(table_name):
                    table_names.append(table_name)
            return sorted(set(table_names))
        except Exception:
            logger.exception(
                "Failed to list SmartPage tables with Unity Catalog API in %s.%s.",
                self.settings.databricks_catalog,
                self.settings.databricks_schema,
            )
            return []

    def _is_sheet_table_name(self, table_name: str) -> bool:
        return bool(
            table_name
            and table_name not in METADATA_TABLES
            and (
                table_name.startswith(f"{TABLE_NAME_PREFIX}_")
                or table_name.startswith(f"{LEGACY_TABLE_NAME_PREFIX}_")
            )
        )

    def _load_sheet_metadata(self, cursor: Any) -> dict[str, CatalogSheetMetadata]:
        try:
            cursor.execute(
                "SELECT databricks_table_name, workspace_name, project_name, sheet_name, column_metadata "
                f"FROM `{self.settings.databricks_catalog}`.`{self.settings.databricks_schema}`.`smartpage_sheets`"
            )
        except Exception:
            return {}

        metadata: dict[str, CatalogSheetMetadata] = {}
        for row in cursor.fetchall():
            table_name = str(self._row_value(row, "databricks_table_name", 0) or "").strip()
            if not table_name:
                continue
            fallback = metadata_from_table_name(table_name)
            metadata[table_name] = CatalogSheetMetadata(
                table_name=table_name,
                workspace_name=str(self._row_value(row, "workspace_name", 1) or fallback.workspace_name),
                project_name=str(self._row_value(row, "project_name", 2) or "General"),
                sheet_name=str(self._row_value(row, "sheet_name", 3) or fallback.sheet_name),
                column_metadata=self._parse_json_list(self._row_value(row, "column_metadata", 4)),
            )
        return metadata

    def _import_table(
        self,
        cursor: Any,
        db: Session,
        actor: Actor,
        metadata: CatalogSheetMetadata,
    ) -> bool:
        columns = self._describe_table(cursor, metadata.table_name)
        rows = self._dedupe_latest_rows(self._select_rows(cursor, metadata.table_name, columns))
        data_columns = self._data_columns(columns, metadata.column_metadata, rows)
        if not data_columns:
            return False
        first_row = rows[0] if rows else {}
        workspace_name = str(first_row.get("workspace_name") or metadata.workspace_name)
        project_name = str(first_row.get("project_name") or metadata.project_name)
        sheet_name = str(first_row.get("sheet_name") or metadata.sheet_name)
        workspace = self._workspace(db, actor, workspace_name)
        project = self._project(db, actor, workspace, project_name)
        sheet = Sheet(
            tenant_id=actor.tenant_id,
            project_id=project.id,
            name=sheet_name,
            databricks_table_name=metadata.table_name,
            sync_status="synced",
            created_by=actor.user_id,
        )
        db.add(sheet)
        db.flush()

        column_by_physical: dict[str, SheetColumn] = {}
        for index, column_data in enumerate(data_columns):
            column_kwargs = dict(
                sheet_id=sheet.id,
                name=column_data["name"],
                type=column_data.get("type") or "text",
                position=index,
                width=int(column_data.get("width") or 160),
                options=column_data.get("options") if isinstance(column_data.get("options"), dict) else {},
            )
            if column_data.get("column_id"):
                column_kwargs["id"] = column_data["column_id"]
            column = SheetColumn(**column_kwargs)
            db.add(column)
            db.flush()
            column_by_physical[column_data["physical_name"]] = column

        imported_rows = 0
        for row_index, row_data in enumerate(rows):
            values = {
                physical: row_data.get(physical)
                for physical in column_by_physical
            }
            if not any(not self._is_empty_value(value) for value in values.values()):
                continue
            row_id = str(row_data.get("row_id") or "").strip() or None
            row_kwargs = dict(
                sheet_id=sheet.id,
                position=int(row_data.get("row_position") or row_index),
                created_at=self._datetime_value(row_data.get("inserted_at")),
                updated_at=self._datetime_value(row_data.get("updated_at")),
            )
            if row_id:
                row_kwargs["id"] = row_id
            sheet_row = SheetRow(**row_kwargs)
            db.add(sheet_row)
            db.flush()
            cell_ids = self._parse_json_dict(row_data.get("cell_ids"))
            for physical, value in values.items():
                if self._is_empty_value(value):
                    continue
                column = column_by_physical[physical]
                cell_id = str(cell_ids.get(physical) or "").strip() or None
                cell_kwargs = dict(
                    sheet_id=sheet.id,
                    row_id=sheet_row.id,
                    column_id=column.id,
                    value=value,
                    display_value=str(value),
                    updated_by=actor.user_id,
                )
                if cell_id:
                    cell_kwargs["id"] = cell_id
                db.add(CellValue(**cell_kwargs))
            imported_rows += 1

        if imported_rows == 0:
            create_default_grid(db, sheet)
        return True

    def _dedupe_latest_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        latest_by_row_id: dict[str, tuple[tuple[datetime, datetime, int], dict[str, Any]]] = {}
        rows_without_id: list[tuple[int, dict[str, Any]]] = []
        for index, row in enumerate(rows):
            row_id = str(row.get("row_id") or "").strip()
            if not row_id:
                rows_without_id.append((index, row))
                continue
            rank = (
                self._datetime_value(row.get("updated_at")),
                self._datetime_value(row.get("published_at")),
                index,
            )
            current = latest_by_row_id.get(row_id)
            if current is None or rank > current[0]:
                latest_by_row_id[row_id] = (rank, row)

        deduped = [row for _, row in rows_without_id]
        deduped.extend(row for _, row in latest_by_row_id.values())
        deduped.sort(key=self._row_sort_key)
        return deduped

    def _row_sort_key(self, row: dict[str, Any]) -> tuple[int, datetime, str]:
        try:
            position = int(row.get("row_position") or 0)
        except (TypeError, ValueError):
            position = 0
        return (
            position,
            self._datetime_value(row.get("updated_at")),
            str(row.get("row_id") or ""),
        )

    def _workspace(self, db: Session, actor: Actor, name: str) -> Workspace:
        clean_name = name.strip() or "Imported Workspace"
        workspace = db.scalar(
            select(Workspace).where(
                Workspace.tenant_id == actor.tenant_id,
                Workspace.name == clean_name,
            )
        )
        if workspace is None:
            workspace = Workspace(
                tenant_id=actor.tenant_id,
                name=clean_name,
                position=next_workspace_position(db, actor.tenant_id),
                created_by=actor.user_id,
            )
            db.add(workspace)
            db.flush()
        return workspace

    def _project(self, db: Session, actor: Actor, workspace: Workspace, name: str) -> Project:
        clean_name = name.strip() or "General"
        project = db.scalar(
            select(Project).where(
                Project.workspace_id == workspace.id,
                Project.name == clean_name,
            )
        )
        if project is None:
            project = Project(
                workspace_id=workspace.id,
                name=clean_name,
                position=next_project_position(db, workspace.id),
                created_by=actor.user_id,
            )
            db.add(project)
            db.flush()
        return project

    def _describe_table(self, cursor: Any, table_name: str) -> list[str]:
        cursor.execute(f"DESCRIBE TABLE {self.qualified_table(table_name)}")
        columns: list[str] = []
        for row in cursor.fetchall():
            column_name = str(self._row_value(row, "col_name", 0) or "").strip()
            if not column_name or column_name.startswith("#"):
                continue
            columns.append(column_name)
        return columns

    def _data_columns(
        self,
        columns: list[str],
        metadata: list[dict[str, Any]],
        rows: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        metadata_by_physical = {
            str(item.get("physical_name") or "").lower(): item
            for item in metadata
            if item.get("physical_name")
        }
        row_column_ids = self._column_ids_from_rows(rows or [])
        authoritative_physical_columns = set(metadata_by_physical) | set(row_column_ids)
        data_columns: list[dict[str, Any]] = []
        for column in columns:
            if column.lower() in SYSTEM_COLUMNS:
                continue
            if authoritative_physical_columns and column.lower() not in authoritative_physical_columns:
                continue
            metadata_item = metadata_by_physical.get(column.lower()) or {}
            data_columns.append(
                {
                    "column_id": metadata_item.get("column_id") or row_column_ids.get(column.lower()),
                    "physical_name": column,
                    "name": metadata_item.get("name")
                    or _display_name_from_identifier(column, column),
                    "type": metadata_item.get("type") or "text",
                    "width": metadata_item.get("width") or 160,
                    "options": metadata_item.get("options") if isinstance(metadata_item.get("options"), dict) else {},
                }
            )
        data_columns.sort(key=lambda item: metadata_by_physical.get(item["physical_name"].lower(), {}).get("position", 10_000))
        return data_columns

    def _column_ids_from_rows(self, rows: list[dict[str, Any]]) -> dict[str, str]:
        column_ids: dict[str, str] = {}
        for row in rows:
            parsed = self._parse_json_dict(row.get("column_ids"))
            for physical, column_id in parsed.items():
                physical_key = str(physical or "").lower()
                clean_column_id = str(column_id or "").strip()
                if physical_key and clean_column_id and physical_key not in column_ids:
                    column_ids[physical_key] = clean_column_id
        return column_ids

    def _select_rows(self, cursor: Any, table_name: str, columns: list[str]) -> list[dict[str, Any]]:
        if not columns:
            return []
        column_sql = ", ".join(f"`{column}`" for column in columns)
        cursor.execute(f"SELECT {column_sql} FROM {self.qualified_table(table_name)}")
        rows = cursor.fetchall()
        return [self._row_dict(row, columns) for row in rows]

    def _row_dict(self, row: Any, columns: list[str]) -> dict[str, Any]:
        as_dict = getattr(row, "asDict", None)
        if callable(as_dict):
            return dict(as_dict())
        return {
            column: self._row_value(row, column, index)
            for index, column in enumerate(columns)
        }

    def _row_value(self, row: Any, attribute: str, index: int) -> Any:
        value = getattr(row, attribute, None)
        if value is not None:
            return value
        try:
            return row[index]
        except (KeyError, IndexError, TypeError):
            return None

    def _parse_json_dict(self, value: Any) -> dict[str, Any]:
        if isinstance(value, dict):
            return value
        if not value:
            return {}
        try:
            parsed = json.loads(str(value))
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}

    def _parse_json_list(self, value: Any) -> list[dict[str, Any]]:
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
        if not value:
            return []
        try:
            parsed = json.loads(str(value))
        except json.JSONDecodeError:
            return []
        return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []

    def _datetime_value(self, value: Any) -> datetime:
        if isinstance(value, datetime):
            return value
        if value:
            try:
                return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            except ValueError:
                pass
        return datetime.now(timezone.utc)

    def _is_empty_value(self, value: Any) -> bool:
        if value is None:
            return True
        if isinstance(value, str):
            return value.strip() == ""
        if isinstance(value, (list, dict)):
            return len(value) == 0
        return False


def import_databricks_catalog_if_actor_empty(db: Session, actor: Actor) -> int:
    try:
        return DatabricksCatalogImporter().import_if_actor_empty(db, actor)
    except Exception:
        db.rollback()
        logger.exception("Failed to import SmartPage sheets from Databricks catalog.")
        return 0


def import_databricks_catalog(db: Session, actor: Actor) -> int:
    try:
        return DatabricksCatalogImporter().import_all(db, actor)
    except Exception:
        db.rollback()
        logger.exception("Failed to import SmartPage sheets from Databricks catalog.")
        return 0
