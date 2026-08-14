from types import SimpleNamespace

from sqlalchemy import create_engine

import app.database as database


def _column_names(engine, table_name: str) -> set[str]:
    with engine.connect() as connection:
        return {
            row[1]
            for row in connection.exec_driver_sql(f"PRAGMA table_info({table_name})").fetchall()
        }


def test_ensure_database_schema_adds_columns_missing_from_older_sqlite_db(
    tmp_path,
    monkeypatch,
) -> None:
    db_path = tmp_path / "old-smartpage.db"
    engine = create_engine(f"sqlite+pysqlite:///{db_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            "CREATE TABLE sheets ("
            "id VARCHAR(36) PRIMARY KEY, "
            "tenant_id VARCHAR(36), "
            "name VARCHAR(200) NOT NULL)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE sheet_rows ("
            "id VARCHAR(36) PRIMARY KEY, "
            "sheet_id VARCHAR(36), "
            "position INTEGER NOT NULL)"
        )
        connection.exec_driver_sql(
            "CREATE TABLE cell_values ("
            "id VARCHAR(36) PRIMARY KEY, "
            "sheet_id VARCHAR(36), "
            "row_id VARCHAR(36), "
            "column_id VARCHAR(36), "
            "value JSON, "
            "display_value TEXT NOT NULL)"
        )

    monkeypatch.setattr(database, "engine", engine)
    monkeypatch.setattr(
        database,
        "settings",
        SimpleNamespace(database_url=f"sqlite+pysqlite:///{db_path}"),
    )

    database.ensure_database_schema()

    assert {"project_id", "databricks_table_name", "sync_status"}.issubset(
        _column_names(engine, "sheets")
    )
    assert {"height", "hidden", "deleted_at"}.issubset(_column_names(engine, "sheet_rows"))
    assert {"formatting", "version", "updated_by"}.issubset(
        _column_names(engine, "cell_values")
    )
    assert "date_format" in _column_names(engine, "form_fields")
    assert "updated_at" in _column_names(engine, "form_submissions")
