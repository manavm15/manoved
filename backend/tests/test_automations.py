import json
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AutomationRule, AutomationRun, CellValue, SheetRow
from app.config import Settings
from app.routes import automations as automation_routes
from app.services import automations as automation_service
from app.services.automations import AutomationEmailResult


def test_email_automation_runs_on_cell_change(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    sent: list[tuple[list[str], str, str]] = []

    def fake_send(recipients: list[str], subject: str, body: str, settings=None) -> AutomationEmailResult:
        sent.append((recipients, subject, body))
        return AutomationEmailResult(status="sent", message="ok")

    monkeypatch.setattr(automation_service, "send_automation_email", fake_send)
    sheet = client.post("/api/sheets", json={"name": "Automation Sheet"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    column = grid["columns"][0]
    row = grid["rows"][0]

    rule_response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Notify owner",
            "trigger_event": "cell_changed",
            "trigger_column_id": column["id"],
            "recipients": ["owner@example.com"],
            "subject": "SmartPage notification: {sheet}",
            "message": "{changes}",
        },
    )
    assert rule_response.status_code == 201

    edit_response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Ready"}]},
    )
    assert edit_response.status_code == 200
    assert sent == [(["owner@example.com"], "SmartPage notification: Automation Sheet", "Column A: Ready")]

    run = db_session.scalar(select(AutomationRun).where(AutomationRun.sheet_id == sheet["id"]))
    assert run is not None
    assert run.status == "sent"


def test_copy_row_automation_runs_on_matching_condition(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Copy Flow"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    status_column = grid["columns"][0]
    row = grid["rows"][0]

    response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Copy approved rows",
            "trigger_event": "cell_changed",
            "trigger_column_id": status_column["id"],
            "action_type": "copy_row",
            "action_config": {
                "condition_logic": "and",
                "conditions": [
                    {
                        "column_id": status_column["id"],
                        "operator": "equals",
                        "value": "Approved",
                    }
                ],
            },
        },
    )
    assert response.status_code == 201

    edit_response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": status_column["id"], "value": "Approved"}]},
    )
    assert edit_response.status_code == 200

    rows = db_session.scalars(select(SheetRow).where(SheetRow.sheet_id == sheet["id"])).all()
    assert len(rows) == 26
    copied_row = max(rows, key=lambda item: item.position)
    copied_cell = db_session.scalar(
        select(CellValue).where(
            CellValue.row_id == copied_row.id,
            CellValue.column_id == status_column["id"],
        )
    )
    assert copied_cell is not None
    assert copied_cell.display_value == "Approved"
    run = db_session.scalar(select(AutomationRun).where(AutomationRun.sheet_id == sheet["id"]))
    assert run is not None
    assert run.status == "completed"


def test_copy_value_automation_uses_and_or_conditions(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Copy Value Flow"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    source_column = grid["columns"][0]
    target_column = grid["columns"][1]
    row = grid["rows"][0]

    response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Copy status to target",
            "trigger_event": "cell_changed",
            "trigger_column_id": source_column["id"],
            "action_type": "copy_value",
            "action_config": {
                "condition_logic": "or",
                "conditions": [
                    {
                        "column_id": source_column["id"],
                        "operator": "equals",
                        "value": "Ready",
                    },
                    {
                        "column_id": source_column["id"],
                        "operator": "equals",
                        "value": "Done",
                    },
                ],
                "source_column_id": source_column["id"],
                "target_column_id": target_column["id"],
            },
        },
    )
    assert response.status_code == 201

    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": source_column["id"], "value": "Done"}]},
    ).raise_for_status()

    copied_cell = db_session.scalar(
        select(CellValue).where(
            CellValue.row_id == row["id"],
            CellValue.column_id == target_column["id"],
        )
    )
    assert copied_cell is not None
    assert copied_cell.display_value == "Done"


def test_automation_test_records_not_configured_when_email_missing(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Automation Test"}).json()
    rule = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Test notification",
            "trigger_event": "sync_failed",
            "recipients": ["owner@example.com"],
        },
    ).json()

    response = client.post(f"/api/sheets/{sheet['id']}/automations/{rule['id']}/test")
    assert response.status_code == 200
    runs = response.json()
    assert runs[0]["status"] == "not_configured"
    assert "Email is not configured" in runs[0]["message"]


def test_email_status_lists_missing_settings(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Automation Status"}).json()

    response = client.get(f"/api/sheets/{sheet['id']}/automations/email-status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["configured"] is False
    assert "SMARTPAGE_EMAIL_ENABLED=true" in payload["missing"]
    assert "SMARTPAGE_SMTP_USERNAME" in payload["missing"]
    assert "SMARTPAGE_SMTP_PASSWORD" in payload["missing"]
    assert payload["from_name"] == "SmartPage Automation"
    assert payload["provider"] == "smtp"


def test_scheduled_automation_is_saved(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Scheduled Automation"}).json()

    response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Daily digest",
            "trigger_event": "scheduled",
            "schedule_interval_minutes": 1440,
            "recipients": ["owner@example.com"],
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["trigger_event"] == "scheduled"
    assert payload["schedule_interval_minutes"] == 1440
    assert payload["next_run_at"]
    rule = db_session.get(AutomationRule, payload["id"])
    assert rule is not None
    assert rule.schedule_interval_minutes == 1440
    assert rule.next_run_at is not None


def test_automation_mutations_persist_durable_state(client: TestClient, monkeypatch) -> None:
    persisted: list[tuple[str, str | None]] = []

    monkeypatch.setattr(
        automation_routes,
        "get_settings",
        lambda: SimpleNamespace(smartpage_state_sync_enabled=True),
    )
    monkeypatch.setattr(
        automation_routes,
        "persist_databricks_automation_state_change",
        lambda automation_id, run_id=None: persisted.append((automation_id, run_id)) or True,
    )
    sheet = client.post("/api/sheets", json={"name": "Durable Automation"}).json()
    create_response = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Persistent notification",
            "trigger_event": "sync_failed",
            "recipients": ["owner@example.com"],
        },
    )
    assert create_response.status_code == 201
    rule = create_response.json()

    update_response = client.patch(
        f"/api/sheets/{sheet['id']}/automations/{rule['id']}",
        json={"name": "Persistent notification updated"},
    )
    assert update_response.status_code == 200
    test_response = client.post(f"/api/sheets/{sheet['id']}/automations/{rule['id']}/test")
    assert test_response.status_code == 200
    run_id = test_response.json()[0]["id"]
    delete_response = client.delete(f"/api/sheets/{sheet['id']}/automations/{rule['id']}")
    assert delete_response.status_code == 204

    assert persisted == [
        (rule["id"], None),
        (rule["id"], None),
        (rule["id"], run_id),
        (rule["id"], None),
    ]


def test_due_scheduled_automation_runs_and_reschedules(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    sent: list[tuple[list[str], str, str]] = []

    def fake_send(recipients: list[str], subject: str, body: str, settings=None) -> AutomationEmailResult:
        sent.append((recipients, subject, body))
        return AutomationEmailResult(status="sent", message="ok")

    monkeypatch.setattr(automation_service, "send_automation_email", fake_send)
    sheet = client.post("/api/sheets", json={"name": "Scheduled Runner"}).json()
    rule_payload = client.post(
        f"/api/sheets/{sheet['id']}/automations",
        json={
            "name": "Hourly digest",
            "trigger_event": "scheduled",
            "schedule_interval_minutes": 60,
            "recipients": ["owner@example.com"],
            "subject": "Digest for {sheet}",
        },
    ).json()
    rule = db_session.get(AutomationRule, rule_payload["id"])
    assert rule is not None
    rule.next_run_at = None
    db_session.commit()

    runs = automation_service.run_due_scheduled_automations(db_session)
    db_session.commit()

    assert len(runs) == 1
    assert len(sent) == 1
    assert sent[0][0] == ["owner@example.com"]
    assert sent[0][1] == "Digest for Scheduled Runner"
    assert "Scheduled automation" in sent[0][2]
    db_session.refresh(rule)
    assert rule.last_status == "sent"
    assert rule.next_run_at is not None


def test_graph_email_provider_is_used_when_configured(monkeypatch) -> None:
    calls: list[tuple[list[str], str, str]] = []

    def fake_graph_send(
        recipients: list[str],
        subject: str,
        body: str,
        settings: Settings,
    ) -> AutomationEmailResult:
        calls.append((recipients, subject, body))
        return AutomationEmailResult(status="sent", message="graph ok")

    monkeypatch.setattr(automation_service, "_send_graph_email", fake_graph_send)
    settings = Settings(
        smartpage_email_enabled=True,
        smartpage_email_provider="graph",
        smartpage_graph_tenant_id="tenant-id",
        smartpage_graph_client_id="client-id",
        smartpage_graph_client_secret="secret",
        smartpage_graph_from_user="smartpage@example.com",
    )

    result = automation_service.send_automation_email(
        ["owner@example.com"],
        "Subject",
        "Body",
        settings=settings,
    )

    assert result.status == "sent"
    assert calls == [(["owner@example.com"], "Subject", "Body")]


def test_smtp_relay_sends_without_authentication(monkeypatch) -> None:
    calls: list[str] = []

    class FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            assert host == "smtp.example.com"
            assert port == 25
            assert timeout == 30

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb) -> None:
            return None

        def starttls(self) -> None:
            calls.append("starttls")

        def login(self, username: str | None, password: str | None) -> None:
            calls.append("login")

        def send_message(self, message) -> None:
            calls.append("send_message")
            assert message["From"] == "SmartPage Automation <smartpage@example.com>"
            assert message["To"] == "admin@example.com"

    monkeypatch.setattr(automation_service.smtplib, "SMTP", FakeSMTP)
    settings = Settings(
        smartpage_email_enabled=True,
        smartpage_email_provider="smtp",
        smartpage_smtp_host="smtp.example.com",
        smartpage_smtp_port=25,
        smartpage_smtp_use_tls=False,
        smartpage_smtp_auth_required=False,
        smartpage_smtp_timeout_seconds=30,
        smartpage_smtp_from_email="smartpage@example.com",
    )

    result = automation_service.send_automation_email(
        ["admin@example.com"],
        "Subject",
        "Body",
        settings=settings,
    )

    assert result.status == "sent"
    assert calls == ["send_message"]


def test_databricks_outbox_provider_queues_email(monkeypatch) -> None:
    commands: list[tuple[str, dict[str, object] | None]] = []

    class FakeCursor:
        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            commands.append((command, params))

    class FakeConnection:
        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

        def commit(self) -> None:
            return None

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    settings = Settings(
        smartpage_email_enabled=True,
        smartpage_email_provider="databricks_outbox",
        databricks_server_hostname="your-workspace.cloud.databricks.com",
        databricks_warehouse_id="warehouse-id",
        databricks_access_token="dapisecret",
        databricks_catalog="your_catalog",
        databricks_schema="smartpage",
    )

    result = automation_service.send_automation_email(
        ["admin@example.com"],
        "Subject",
        "Body",
        settings=settings,
    )

    assert result.status == "queued"
    assert any("CREATE TABLE IF NOT EXISTS" in command for command, _ in commands)
    insert = next((params for command, params in commands if command.strip().startswith("INSERT INTO")), None)
    assert insert is not None
    assert json.loads(insert["recipients"]) == ["admin@example.com"]
    assert insert["subject"] == "Subject"
    assert insert["body"] == "Body"
