from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
connect_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _sqlite_columns(connection: Connection, table_name: str) -> set[str]:
    return {
        row[1]
        for row in connection.exec_driver_sql(f"PRAGMA table_info({table_name})").fetchall()
    }


def _ensure_sqlite_columns(
    connection: Connection,
    table_name: str,
    definitions: list[tuple[str, str]],
) -> None:
    existing = _sqlite_columns(connection, table_name)
    for column_name, definition in definitions:
        if column_name in existing:
            continue
        connection.exec_driver_sql(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {definition}")
        existing.add(column_name)


def _ensure_sqlite_compatibility_columns(connection: Connection) -> None:
    timestamp_default = "DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00'"
    json_object_default = "JSON NOT NULL DEFAULT '{}'"
    json_array_default = "JSON NOT NULL DEFAULT '[]'"

    _ensure_sqlite_columns(
        connection,
        "tenants",
        [
            ("name", "VARCHAR(160) NOT NULL DEFAULT 'Workspace'"),
            ("slug", "VARCHAR(120) NOT NULL DEFAULT 'default'"),
            ("clerk_org_id", "VARCHAR(160)"),
            ("created_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "users",
        [
            ("email", "VARCHAR(320) NOT NULL DEFAULT 'local.user@smartpage.dev'"),
            ("name", "VARCHAR(240)"),
            ("clerk_user_id", "VARCHAR(160)"),
            ("created_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "memberships",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("user_id", "VARCHAR(36)"),
            ("role", "VARCHAR(32) NOT NULL DEFAULT 'member'"),
            ("created_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "access_grants",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("scope_type", "VARCHAR(24) NOT NULL DEFAULT 'sheet'"),
            ("scope_id", "VARCHAR(36) NOT NULL DEFAULT ''"),
            ("user_id", "VARCHAR(36)"),
            ("user_email", "VARCHAR(320) NOT NULL DEFAULT ''"),
            ("user_name", "VARCHAR(240)"),
            ("level", "VARCHAR(24) NOT NULL DEFAULT 'view'"),
            ("created_by", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "workspaces",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("name", "VARCHAR(160) NOT NULL DEFAULT 'Workspace'"),
            ("position", "INTEGER NOT NULL DEFAULT 0"),
            ("created_by", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "projects",
        [
            ("workspace_id", "VARCHAR(36)"),
            ("name", "VARCHAR(160) NOT NULL DEFAULT 'General'"),
            ("position", "INTEGER NOT NULL DEFAULT 0"),
            ("created_by", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "sheets",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("project_id", "VARCHAR(36)"),
            ("name", "VARCHAR(200) NOT NULL DEFAULT 'Untitled Sheet'"),
            ("description", "TEXT"),
            ("databricks_table_name", "VARCHAR(255)"),
            ("sync_status", "VARCHAR(32) NOT NULL DEFAULT 'idle'"),
            ("created_by", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "sheet_columns",
        [
            ("sheet_id", "VARCHAR(36)"),
            ("name", "VARCHAR(160) NOT NULL DEFAULT 'Column'"),
            ("type", "VARCHAR(32) NOT NULL DEFAULT 'text'"),
            ("position", "INTEGER NOT NULL DEFAULT 0"),
            ("width", "INTEGER NOT NULL DEFAULT 160"),
            ("options", json_object_default),
            ("required", "BOOLEAN NOT NULL DEFAULT 0"),
            ("hidden", "BOOLEAN NOT NULL DEFAULT 0"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
            ("deleted_at", "DATETIME"),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "sheet_rows",
        [
            ("sheet_id", "VARCHAR(36)"),
            ("position", "INTEGER NOT NULL DEFAULT 0"),
            ("height", "INTEGER NOT NULL DEFAULT 38"),
            ("hidden", "BOOLEAN NOT NULL DEFAULT 0"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
            ("deleted_at", "DATETIME"),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "cell_values",
        [
            ("sheet_id", "VARCHAR(36)"),
            ("row_id", "VARCHAR(36)"),
            ("column_id", "VARCHAR(36)"),
            ("value", "JSON"),
            ("display_value", "TEXT NOT NULL DEFAULT ''"),
            ("formatting", json_object_default),
            ("version", "INTEGER NOT NULL DEFAULT 1"),
            ("updated_by", "VARCHAR(36)"),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "views",
        [
            ("sheet_id", "VARCHAR(36)"),
            ("name", "VARCHAR(160) NOT NULL DEFAULT 'Default view'"),
            ("filters", json_array_default),
            ("sorts", json_array_default),
            ("hidden_columns", json_array_default),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "audit_events",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("sheet_id", "VARCHAR(36)"),
            ("user_id", "VARCHAR(36)"),
            ("event_type", "VARCHAR(80) NOT NULL DEFAULT 'system.migrated'"),
            ("payload", json_object_default),
            ("created_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "automation_rules",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("sheet_id", "VARCHAR(36)"),
            ("name", "VARCHAR(200) NOT NULL DEFAULT 'Automation'"),
            ("enabled", "BOOLEAN NOT NULL DEFAULT 1"),
            ("trigger_event", "VARCHAR(40) NOT NULL DEFAULT 'cell_changed'"),
            ("trigger_column_id", "VARCHAR(36)"),
            ("schedule_interval_minutes", "INTEGER"),
            ("next_run_at", "DATETIME"),
            ("condition_column_id", "VARCHAR(36)"),
            ("condition_operator", "VARCHAR(40) NOT NULL DEFAULT 'any'"),
            ("condition_value", "TEXT"),
            ("action_type", "VARCHAR(40) NOT NULL DEFAULT 'email'"),
            ("action_config", json_object_default),
            ("recipients", json_array_default),
            ("subject", "VARCHAR(300) NOT NULL DEFAULT 'SmartPage notification'"),
            ("message", "TEXT NOT NULL DEFAULT ''"),
            ("created_by", "VARCHAR(36)"),
            ("last_run_at", "DATETIME"),
            ("last_status", "VARCHAR(40)"),
            ("last_message", "TEXT"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "sheet_forms",
        [
            ("history_edit_enabled", "BOOLEAN NOT NULL DEFAULT 1"),
            ("history_edit_window_days", "INTEGER NOT NULL DEFAULT 30"),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "form_fields",
        [
            ("control_type", "VARCHAR(32) NOT NULL DEFAULT 'auto'"),
            ("date_format", "VARCHAR(40) NOT NULL DEFAULT 'MM/DD/YYYY'"),
            ("choices", json_array_default),
            ("choice_source_sheet_id", "VARCHAR(36)"),
            ("choice_source_column_id", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "form_submissions",
        [
            ("submitted_by_email", "VARCHAR(320)"),
            ("created_at", timestamp_default),
            ("updated_at", timestamp_default),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "automation_runs",
        [
            ("rule_id", "VARCHAR(36)"),
            ("sheet_id", "VARCHAR(36)"),
            ("tenant_id", "VARCHAR(36)"),
            ("event_type", "VARCHAR(40) NOT NULL DEFAULT 'cell_changed'"),
            ("status", "VARCHAR(40) NOT NULL DEFAULT 'pending'"),
            ("message", "TEXT"),
            ("context", json_object_default),
            ("triggered_by", "VARCHAR(36)"),
            ("created_at", timestamp_default),
            ("finished_at", "DATETIME"),
        ],
    )
    _ensure_sqlite_columns(
        connection,
        "sync_jobs",
        [
            ("tenant_id", "VARCHAR(36)"),
            ("sheet_id", "VARCHAR(36)"),
            ("status", "VARCHAR(32) NOT NULL DEFAULT 'pending'"),
            ("message", "TEXT"),
            ("started_at", "DATETIME"),
            ("finished_at", "DATETIME"),
            ("created_at", timestamp_default),
        ],
    )


def ensure_database_schema() -> None:
    Base.metadata.create_all(bind=engine)
    if not settings.database_url.startswith("sqlite"):
        return
    with engine.begin() as connection:
        _ensure_sqlite_compatibility_columns(connection)
        connection.exec_driver_sql(
            "DELETE FROM cell_values WHERE column_id IN "
            "(SELECT id FROM sheet_columns WHERE deleted_at IS NOT NULL)"
        )
        connection.exec_driver_sql(
            "DELETE FROM cell_values WHERE row_id IN "
            "(SELECT id FROM sheet_rows WHERE deleted_at IS NOT NULL)"
        )
        connection.exec_driver_sql("DELETE FROM sheet_columns WHERE deleted_at IS NOT NULL")
        connection.exec_driver_sql("DELETE FROM sheet_rows WHERE deleted_at IS NOT NULL")
