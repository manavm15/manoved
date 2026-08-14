import asyncio
import json
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

import app.services.databricks_state as databricks_state_service
from app.config import Settings
from app.models import (
    AuditEvent,
    AutomationRule,
    AutomationRun,
    CellValue,
    FormField,
    Project,
    Sheet,
    SheetColumn,
    SheetForm,
    SheetRow,
    Workspace,
)
from app.services.databricks_state import (
    DatabricksStateStore,
    local_state_is_empty,
    merge_database_state,
    restore_database_state,
    serialize_automation_state_change,
    serialize_database_state,
)


def test_operational_state_snapshot_round_trips_workspace_sheet_and_cells(
    client: TestClient,
    db_session: Session,
) -> None:
    workspace = client.post("/api/workspaces", json={"name": "Finance Operations"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Forecasting"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Budget 2026", "project_id": project["id"]},
    ).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": grid["rows"][0]["id"],
                    "column_id": grid["columns"][0]["id"],
                    "value": "Alpha",
                }
            ]
        },
    )
    client.patch(
        f"/api/sheets/{sheet['id']}/columns/{grid['columns'][0]['id']}",
        json={"type": "list", "options": {"choices": ["Open", "Closed"]}},
    )
    automation_response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Notify finance",
            "trigger_event": "cell_changed",
            "trigger_column_id": grid["columns"][0]["id"],
            "recipients": ["admin@example.com"],
            "subject": "Budget changed",
            "message": "{changes}",
        },
    )
    assert automation_response.status_code == 201
    form_response = client.post(
        f"/api/sheets/{sheet['id']}/forms",
        json={"name": "Persistent intake"},
    )
    assert form_response.status_code == 201
    form = form_response.json()
    form_update = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "fields": [
                {
                    **field,
                    "control_type": "dropdown" if index == 0 else "auto",
                    "choices": ["Open", "Closed"] if index == 0 else [],
                }
                for index, field in enumerate(form["fields"])
            ],
        },
    )
    assert form_update.status_code == 200

    payload = serialize_database_state(db_session)
    restore_database_state(db_session, {"tables": {}})
    assert local_state_is_empty(db_session)

    restore_database_state(db_session, payload)

    restored_workspace = db_session.scalar(select(Workspace).where(Workspace.name == "Finance Operations"))
    restored_sheet = db_session.scalar(select(Sheet).where(Sheet.name == "Budget 2026"))
    restored_cell = db_session.scalar(select(CellValue).where(CellValue.display_value == "Alpha"))
    restored_column = db_session.scalar(select(SheetColumn).where(SheetColumn.name == "Column A"))
    restored_automation = db_session.scalar(select(AutomationRule).where(AutomationRule.name == "Notify finance"))
    restored_form = db_session.scalar(select(SheetForm).where(SheetForm.name == "Persistent intake"))

    assert restored_workspace is not None
    assert restored_sheet is not None
    assert restored_cell is not None
    assert restored_column is not None
    assert restored_column.type == "list"
    assert restored_column.options["choices"] == ["Open", "Closed"]
    assert restored_automation is not None
    assert restored_automation.recipients == ["admin@example.com"]
    assert restored_form is not None
    restored_form_field = db_session.scalar(
        select(FormField).where(FormField.form_id == restored_form.id, FormField.control_type == "dropdown")
    )
    assert restored_form_field is not None
    assert restored_form_field.choices == ["Open", "Closed"]
    assert restored_sheet.project is not None
    assert restored_sheet.project.workspace_id == restored_workspace.id


def test_automation_state_change_replays_rule_run_and_delete_tombstone(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "Automation Delta"}).json()
    rule = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Durable delta",
            "trigger_event": "sync_failed",
            "recipients": ["owner@example.com"],
        },
    ).json()
    run = client.post(f"/api/sheets/{sheet['id']}/automations/{rule['id']}/test").json()[0]
    created_payload = serialize_automation_state_change(db_session, rule["id"], run["id"])

    assert created_payload["tables"]["automation_rules"][0]["id"] == rule["id"]
    assert created_payload["tables"]["automation_runs"][0]["id"] == run["id"]

    client.delete(f"/api/sheets/{sheet['id']}/automations/{rule['id']}").raise_for_status()
    deleted_payload = serialize_automation_state_change(db_session, rule["id"])
    assert deleted_payload["tables"]["automation_rules"] == []
    assert any(
        event["event_type"] == "automation.deleted"
        for event in deleted_payload["tables"]["audit_events"]
    )

    db_session.execute(delete(AutomationRun).where(AutomationRun.rule_id == rule["id"]))
    db_session.execute(delete(AuditEvent))
    db_session.commit()
    merge_database_state(db_session, created_payload)
    assert db_session.get(AutomationRule, rule["id"]) is not None
    assert db_session.get(AutomationRun, run["id"]) is not None

    merge_database_state(db_session, deleted_payload)
    assert db_session.get(AutomationRule, rule["id"]) is None
    assert db_session.get(AutomationRun, run["id"]) is None


def test_databricks_state_store_restores_newer_shared_snapshot(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    client.post("/api/sheets", json={"name": "Local stale sheet"})
    remote_payload = serialize_database_state(db_session)
    remote_payload["saved_at"] = "2026-06-09T10:00:00+00:00"
    remote_payload["tables"]["sheets"][0]["name"] = "Shared live sheet"
    monkeypatch.setattr(
        databricks_state_service,
        "_last_applied_state_saved_at",
        datetime(2026, 6, 9, 9, tzinfo=timezone.utc),
    )
    monkeypatch.setattr(databricks_state_service, "_last_state_pull_checked_at", None)

    store = DatabricksStateStore(
        Settings(
            smartpage_state_sync_enabled=True,
            smartpage_state_retention_days=0,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )
    monkeypatch.setattr(store, "fetch_latest", lambda: remote_payload)
    monkeypatch.setattr(store, "fetch_changes_since", lambda saved_after: [])

    result = store.restore_if_newer(db_session, force=True)

    assert result["refreshed"] is True
    assert db_session.scalar(select(Sheet).where(Sheet.name == "Shared live sheet")) is not None
    assert db_session.scalar(select(Sheet).where(Sheet.name == "Local stale sheet")) is None


def test_merge_database_state_combines_different_cell_changes(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "Merged Sheet"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row = grid["rows"][0]
    column_a, column_b = grid["columns"][:2]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": first_row["id"],
                    "column_id": column_a["id"],
                    "value": "Laptop A",
                }
            ]
        },
    )
    laptop_a_payload = serialize_database_state(db_session)

    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": first_row["id"],
                    "column_id": column_b["id"],
                    "value": "Laptop B",
                }
            ]
        },
    )

    merge_database_state(db_session, laptop_a_payload)

    cell_values = {
        (cell.row_id, cell.column_id): cell.display_value
        for cell in db_session.scalars(select(CellValue).where(CellValue.sheet_id == sheet["id"]))
    }
    assert cell_values[(first_row["id"], column_a["id"])] == "Laptop A"
    assert cell_values[(first_row["id"], column_b["id"])] == "Laptop B"


def test_merge_database_state_does_not_resurrect_deleted_rows(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "Deleted Row Merge"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row = grid["rows"][0]
    column = grid["columns"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": first_row["id"],
                    "column_id": column["id"],
                    "value": "Stale value",
                }
            ]
        },
    )
    stale_payload = serialize_database_state(db_session)

    delete_response = client.delete(f"/api/sheets/{sheet['id']}/rows/{first_row['id']}")
    assert delete_response.status_code == 204
    assert db_session.get(SheetRow, first_row["id"]) is None

    merge_database_state(db_session, stale_payload)

    assert db_session.get(SheetRow, first_row["id"]) is None
    restored_cell = db_session.scalar(select(CellValue).where(CellValue.row_id == first_row["id"]))
    assert restored_cell is None


def test_merge_database_state_does_not_resurrect_deleted_sheets(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "Deleted Sheet Merge"}).json()
    stale_payload = serialize_database_state(db_session)

    delete_response = client.delete(f"/api/sheets/{sheet['id']}")
    assert delete_response.status_code == 204
    db_session.expire_all()
    assert db_session.get(Sheet, sheet["id"]) is None

    merge_database_state(db_session, stale_payload)
    db_session.expire_all()

    assert db_session.get(Sheet, sheet["id"]) is None


def test_merge_database_state_does_not_resurrect_deleted_projects(
    client: TestClient,
    db_session: Session,
) -> None:
    workspace = client.post("/api/workspaces", json={"name": "Deleted Project Workspace"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Deleted Project"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Deleted Project Sheet", "project_id": project["id"]},
    ).json()
    stale_payload = serialize_database_state(db_session)

    delete_response = client.delete(f"/api/workspaces/{workspace['id']}/projects/{project['id']}")
    assert delete_response.status_code == 204
    db_session.expire_all()
    assert db_session.get(Project, project["id"]) is None
    assert db_session.get(Sheet, sheet["id"]) is None

    merge_database_state(db_session, stale_payload)
    db_session.expire_all()

    assert db_session.get(Project, project["id"]) is None
    assert db_session.get(Sheet, sheet["id"]) is None


def test_merge_database_state_does_not_resurrect_deleted_workspaces(
    client: TestClient,
    db_session: Session,
) -> None:
    workspace = client.post("/api/workspaces", json={"name": "Deleted Workspace"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Deleted Workspace Project"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Deleted Workspace Sheet", "project_id": project["id"]},
    ).json()
    stale_payload = serialize_database_state(db_session)

    delete_response = client.delete(f"/api/workspaces/{workspace['id']}")
    assert delete_response.status_code == 204
    db_session.expire_all()
    assert db_session.get(Workspace, workspace["id"]) is None
    assert db_session.get(Project, project["id"]) is None
    assert db_session.get(Sheet, sheet["id"]) is None

    merge_database_state(db_session, stale_payload)
    db_session.expire_all()

    assert db_session.get(Workspace, workspace["id"]) is None
    assert db_session.get(Project, project["id"]) is None
    assert db_session.get(Sheet, sheet["id"]) is None


def test_databricks_state_store_saves_snapshot_and_commits(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    client.post("/api/sheets", json={"name": "Persistent Sheet"})

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[tuple[str, dict[str, object] | None]] = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append((command, params))

    class FakeConnection:
        def __init__(self) -> None:
            self.cursor_instance = FakeCursor()
            self.commits = 0

        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return self.cursor_instance

        def commit(self) -> None:
            self.commits += 1

    connection = FakeConnection()
    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: connection)),
    )
    store = DatabricksStateStore(
        Settings(
            smartpage_state_sync_enabled=True,
            smartpage_state_retention_days=0,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    assert store.save(db_session) is True

    commands = connection.cursor_instance.commands
    assert connection.commits == 2
    assert commands[0][0].strip().startswith("CREATE TABLE IF NOT EXISTS")
    assert "`smartpage_app_state`" in commands[0][0]
    assert "`smartpage_app_state_changes`" in commands[1][0]
    assert "`smartpage_app_state_chunks`" in commands[2][0]
    assert "`smartpage_app_state_changes_chunks`" in commands[3][0]
    assert not any(command[0].startswith("DELETE FROM") for command in commands)
    state_insert = next(
        command
        for command in commands
        if command[0].strip().startswith("INSERT INTO") and "`smartpage_app_state_chunks`" in command[0]
    )
    change_insert = next(
        command
        for command in commands
        if command[0].strip().startswith("INSERT INTO") and "`smartpage_app_state_changes_chunks`" in command[0]
    )
    assert state_insert[1] is not None
    assert change_insert[1] is not None
    assert change_insert[1]["source_id"].startswith("smartpage-")
    assert change_insert[1]["change_id"]
    payload = json.loads(str(state_insert[1]["payload_chunk"]))
    assert payload["tables"]["sheets"][0]["name"] == "Persistent Sheet"


def test_databricks_state_store_cleans_old_snapshots_without_deleting_latest(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    client.post("/api/sheets", json={"name": "Cleanup Sheet"})

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[tuple[str, dict[str, object] | None]] = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append((command, params))

    class FakeConnection:
        def __init__(self) -> None:
            self.cursor_instance = FakeCursor()
            self.commits = 0

        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return self.cursor_instance

        def commit(self) -> None:
            self.commits += 1

    connection = FakeConnection()
    monkeypatch.setattr(databricks_state_service, "_last_state_cleanup_at", None)
    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: connection)),
    )
    store = DatabricksStateStore(
        Settings(
            smartpage_state_sync_enabled=True,
            smartpage_state_retention_days=14,
            smartpage_state_cleanup_seconds=1,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    assert store.save(db_session) is True

    cleanup_commands = [
        command
        for command, _params in connection.cursor_instance.commands
        if command.startswith("DELETE FROM")
    ]
    assert len(cleanup_commands) == 4
    assert any("`smartpage_app_state`" in command for command in cleanup_commands)
    assert any("`smartpage_app_state_changes`" in command for command in cleanup_commands)
    assert any("`smartpage_app_state_chunks`" in command for command in cleanup_commands)
    assert any("`smartpage_app_state_changes_chunks`" in command for command in cleanup_commands)
    assert all("saved_at < (SELECT max(saved_at)" in command for command in cleanup_commands)
    assert connection.commits == 3


def test_databricks_state_store_skips_incomplete_latest_snapshot(monkeypatch) -> None:
    complete_payload = {
        "version": 1,
        "saved_at": "2026-08-03T09:00:00+00:00",
        "tables": {"sheets": [{"id": "sheet-1", "name": "Recovered Sheet"}]},
    }
    serialized = json.dumps(complete_payload)

    class FakeCursor:
        def __init__(self) -> None:
            self.result: list[tuple[object, ...]] = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            if "SELECT DISTINCT snapshot_id" in command:
                self.result = [
                    ("incomplete", datetime(2026, 8, 3, 10, tzinfo=timezone.utc)),
                    ("complete", datetime(2026, 8, 3, 9, tzinfo=timezone.utc)),
                ]
            elif "snapshot_id = :snapshot_id" in command and params:
                if params["snapshot_id"] == "incomplete":
                    self.result = [
                        ("partial", datetime(2026, 8, 3, 10, tzinfo=timezone.utc), 0, 2),
                    ]
                else:
                    self.result = [
                        (serialized, datetime(2026, 8, 3, 9, tzinfo=timezone.utc), 0, 1),
                    ]
            else:
                self.result = []

        def fetchall(self) -> list[tuple[object, ...]]:
            return self.result

    class FakeConnection:
        def __init__(self) -> None:
            self.cursor_instance = FakeCursor()

        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return self.cursor_instance

        def commit(self) -> None:
            return None

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    store = DatabricksStateStore(
        Settings(
            smartpage_state_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    assert store.fetch_latest() == complete_payload


def test_fast_state_flush_scheduler_coalesces_requests(monkeypatch) -> None:
    import app.main as main

    calls: list[str] = []

    async def scenario() -> None:
        monkeypatch.setattr(
            main,
            "settings",
            SimpleNamespace(
                smartpage_state_sync_enabled=True,
                smartpage_state_flush_delay_seconds=0.01,
            ),
        )
        monkeypatch.setattr(main, "flush_databricks_state_if_dirty", lambda: calls.append("flush") or True)
        main.state_flush_task = None
        try:
            main._schedule_state_flush_soon()
            first_task = main.state_flush_task
            main._schedule_state_flush_soon()
            assert first_task is not None
            assert main.state_flush_task is first_task
            await asyncio.wait_for(first_task, timeout=1)
        finally:
            main.state_flush_task = None

    asyncio.run(scenario())

    assert calls == ["flush"]
