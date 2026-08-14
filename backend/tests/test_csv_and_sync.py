from datetime import datetime, timedelta, timezone
from io import BytesIO
import sys
from types import SimpleNamespace
from xml.sax.saxutils import escape
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

import app.services.databricks_sync as databricks_sync_service
from app.config import Settings, get_settings
from app.models import CellValue, Sheet, SheetColumn, SheetRow, SyncJob
from app.services.databricks_sync import (
    DatabricksPublisher,
    PublishedRow,
    PublishedScope,
    SyncLockBusy,
    classify_sync_failure,
    run_next_sync_job,
    table_name_for_scope,
)


def _column_label(index: int) -> str:
    label = ""
    index += 1
    while index:
        index, remainder = divmod(index - 1, 26)
        label = chr(65 + remainder) + label
    return label


def _xlsx_bytes(rows: list[list[object]]) -> bytes:
    buffer = BytesIO()
    worksheet_rows = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            if value is None:
                continue
            reference = f"{_column_label(column_index)}{row_index}"
            if isinstance(value, int | float):
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
            else:
                cells.append(
                    f'<c r="{reference}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>'
                )
        worksheet_rows.append(f'<row r="{row_index}">{"".join(cells)}</row>')
    worksheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(worksheet_rows)}</sheetData>'
        "</worksheet>"
    )
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>",
        )
        archive.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        archive.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets>'
            "</workbook>",
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            "</Relationships>",
        )
        archive.writestr("xl/worksheets/sheet1.xml", worksheet_xml)
    return buffer.getvalue()


def test_import_and_export_csv(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Import"}).json()
    response = client.post(
        f"/api/sheets/{sheet['id']}/imports/csv",
        files={"file": ("rows.csv", BytesIO(b"Name,Owner\nAlpha,a@example.com\n"), "text/csv")},
    )
    assert response.status_code == 200
    assert response.json()["rows"] == 1

    export = client.get(f"/api/sheets/{sheet['id']}/exports/csv")
    assert export.status_code == 200
    assert "Alpha" in export.text

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    name_column = next(column for column in grid["columns"] if column["name"] == "Name")
    owner_column = next(column for column in grid["columns"] if column["name"] == "Owner")
    first_row = grid["rows"][0]
    cell_map = {(cell["row_id"], cell["column_id"]): cell["display_value"] for cell in grid["cells"]}
    assert cell_map[(first_row["id"], name_column["id"])] == "Alpha"
    assert cell_map[(first_row["id"], owner_column["id"])] == "a@example.com"


def test_import_excel_populates_new_sheet_from_top(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Excel Import"}).json()
    workbook = _xlsx_bytes(
        [
            ["Name", "Amount"],
            ["Alpha", 42],
            ["", ""],
            ["Beta", 12.5],
        ]
    )

    response = client.post(
        f"/api/sheets/{sheet['id']}/imports/excel",
        files={
            "file": (
                "rows.xlsx",
                BytesIO(workbook),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 200
    assert response.json()["rows"] == 2
    assert response.json()["cells"] == 4

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert "Name" in [column["name"] for column in grid["columns"]]
    assert "Amount" in [column["name"] for column in grid["columns"]]
    name_column = next(column for column in grid["columns"] if column["name"] == "Name")
    amount_column = next(column for column in grid["columns"] if column["name"] == "Amount")
    first_row, second_row = grid["rows"][:2]
    cell_map = {(cell["row_id"], cell["column_id"]): cell["display_value"] for cell in grid["cells"]}
    assert cell_map[(first_row["id"], name_column["id"])] == "Alpha"
    assert cell_map[(first_row["id"], amount_column["id"])] == "42"
    assert cell_map[(second_row["id"], name_column["id"])] == "Beta"
    assert cell_map[(second_row["id"], amount_column["id"])] == "12.5"


def test_export_xlsx_and_pdf(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Formats"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]
    client.patch(
        f"/api/sheets/{sheet['id']}/columns/{column['id']}",
        json={"width": 240},
    )
    client.patch(
        f"/api/sheets/{sheet['id']}/rows/{row['id']}",
        json={"height": 72},
    )
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": row["id"],
                    "column_id": column["id"],
                    "value": "Alpha",
                    "formatting": {
                        "bold": True,
                        "italic": False,
                        "underline": True,
                        "textColor": "#0d766e",
                        "backgroundColor": "#fff7cc",
                        "horizontalAlign": "right",
                        "wrapText": True,
                    },
                }
            ]
        },
    )

    xlsx = client.get(f"/api/sheets/{sheet['id']}/exports/xlsx")
    assert xlsx.status_code == 200
    assert xlsx.content[:2] == b"PK"
    assert "spreadsheetml.sheet" in xlsx.headers["content-type"]
    with zipfile.ZipFile(BytesIO(xlsx.content)) as archive:
        worksheet_xml = archive.read("xl/worksheets/sheet1.xml").decode("utf-8")
        styles_xml = archive.read("xl/styles.xml").decode("utf-8")
        workbook_xml = archive.read("xl/workbook.xml").decode("utf-8")
    assert 'name="Formats"' in workbook_xml
    assert '<col min="1" max="1" width="' in worksheet_xml
    assert 'ht="54"' in worksheet_xml
    assert '<c r="A1" s="1"' in worksheet_xml
    assert '<c r="A2" s="' in worksheet_xml
    assert "<b/>" in styles_xml
    assert "<u/>" in styles_xml
    assert 'rgb="FF0D766E"' in styles_xml
    assert 'rgb="FFFFF7CC"' in styles_xml
    assert 'horizontal="right"' in styles_xml
    assert 'wrapText="1"' in styles_xml

    pdf = client.get(f"/api/sheets/{sheet['id']}/exports/pdf")
    assert pdf.status_code == 200
    assert pdf.content.startswith(b"%PDF-1.4")
    assert pdf.headers["content-type"] == "application/pdf"


def test_databricks_sync_can_be_mocked(client: TestClient, db_session: Session) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Sync Me"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class FakePublisher:
        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            return f"Published {sheet.name}"

    job = run_next_sync_job(db_session, FakePublisher())
    assert job is not None
    assert job.status == "succeeded"
    assert job.message == "Published Sync Me"


def test_edit_during_running_sync_creates_followup_job(client: TestClient, db_session: Session) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Followup Sync"}).json()
    grid = client.get(f"/api/sheets/{sheet_payload['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")
    running_job = db_session.query(SyncJob).filter(SyncJob.sheet_id == sheet_payload["id"]).one()
    running_job.status = "running"
    db_session.commit()

    response = client.post(
        f"/api/sheets/{sheet_payload['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "New data"}]},
    )
    assert response.status_code == 200

    pending_jobs = (
        db_session.query(SyncJob)
        .filter(SyncJob.sheet_id == sheet_payload["id"], SyncJob.status == "pending")
        .all()
    )
    assert len(pending_jobs) == 1


def test_sync_lock_busy_keeps_job_pending_and_sheet_waiting(client: TestClient, db_session: Session) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Lock Wait"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class BusyLockPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise SyncLockBusy("your_catalog.smartpage.dai_dna_smartpage_workspace_lock_wait")

    job = run_next_sync_job(db_session, BusyLockPublisher())
    sheet = db_session.get(Sheet, sheet_payload["id"])

    assert job is not None
    assert sheet is not None
    assert job.status == "pending"
    assert job.finished_at is None
    assert sheet.sync_status == "waiting"
    assert job.message is not None
    assert "Waiting for another SmartPage sync" in job.message


def test_databricks_sync_permission_denied_marks_sheet_as_needing_permission(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Permission Check"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class PermissionDeniedPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_http_path="sql/protocolv1/o/workspace-id/warehouse-id",
            databricks_client_id="smartpage-service-principal",
            databricks_client_secret="secret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise RuntimeError(
                "Error during request to server: PERMISSION_DENIED: You do not have permission "
                "to attach to warehouse-id."
            )

    job = run_next_sync_job(db_session, PermissionDeniedPublisher())
    sheet = db_session.get(Sheet, sheet_payload["id"])

    assert job is not None
    assert sheet is not None
    assert job.status == "blocked"
    assert sheet.sync_status == "needs_permission"
    assert job.message is not None
    assert "warehouse-id" in job.message
    assert "Grant CAN USE" in job.message
    assert "your_catalog.smartpage" in job.message


def test_databricks_warehouse_id_builds_sql_warehouse_http_path() -> None:
    settings = Settings(
        databricks_sync_enabled=True,
        databricks_server_hostname="your-workspace.cloud.databricks.com",
        databricks_warehouse_id="warehouse-id",
        databricks_client_id="smartpage-service-principal",
        databricks_client_secret="secret",
        databricks_catalog="your_catalog",
        databricks_schema="smartpage",
    )

    assert settings.databricks_effective_http_path == "/sql/1.0/warehouses/warehouse-id"
    assert settings.databricks_configured is True


def test_databricks_access_token_can_configure_sync_without_service_principal_secret() -> None:
    publisher = DatabricksPublisher(
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    kwargs = publisher._connection_kwargs(lambda: None)

    assert publisher.is_ready() is True
    assert kwargs["http_path"] == "/sql/1.0/warehouses/warehouse-id"
    assert kwargs["access_token"] == "dapisecret"
    assert "credentials_provider" not in kwargs


def test_databricks_access_token_takes_precedence_over_app_oauth_identity(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Token Identity"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class TokenPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_client_id="auto-app-client-id",
            databricks_client_secret="auto-app-secret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise RuntimeError(
                "[INSUFFICIENT_PERMISSIONS] Insufficient privileges: User does not have USE SCHEMA "
                "on Schema 'your_catalog.smartpage'. SQLSTATE: 42501"
            )

    job = run_next_sync_job(db_session, TokenPublisher())

    assert job is not None
    assert job.message is not None
    assert "the identity behind DATABRICKS_ACCESS_TOKEN" in job.message
    assert "auto-app-client-id" not in job.message


def test_databricks_connection_does_not_set_spark_session_auto_merge() -> None:
    publisher = DatabricksPublisher(
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_client_id="smartpage-service-principal",
            databricks_client_secret="secret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    kwargs = publisher._connection_kwargs(lambda: None)

    assert kwargs["http_path"] == "/sql/1.0/warehouses/warehouse-id"
    assert "session_configuration" not in kwargs


def test_databricks_auto_merge_config_error_is_actionable(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Auto Merge Config"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class AutoMergeConfigPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_client_id="smartpage-service-principal",
            databricks_client_secret="secret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise RuntimeError(
                "[CONFIG_NOT_AVAILABLE] Configuration spark.databricks.delta.schema.autoMerge.enabled "
                "is not available. SQLSTATE: 42K0I"
            )

    job = run_next_sync_job(db_session, AutoMergeConfigPublisher())
    sheet = db_session.get(Sheet, sheet_payload["id"])

    assert job is not None
    assert sheet is not None
    assert job.status == "blocked"
    assert sheet.sync_status == "needs_config"
    assert job.message is not None
    assert "Redeploy the latest backend" in job.message
    assert "does not need that setting" in job.message


def test_databricks_use_schema_permission_error_is_actionable(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Schema Permission"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class UseSchemaPermissionPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise RuntimeError(
                "[INSUFFICIENT_PERMISSIONS] Insufficient privileges: User does not have USE SCHEMA "
                "on Schema 'your_catalog.smartpage'. SQLSTATE: 42501"
            )

    job = run_next_sync_job(db_session, UseSchemaPermissionPublisher())
    sheet = db_session.get(Sheet, sheet_payload["id"])

    assert job is not None
    assert sheet is not None
    assert job.status == "blocked"
    assert sheet.sync_status == "needs_permission"
    assert job.message is not None
    assert "Grant USE CATALOG" in job.message
    assert "permissions from your interactive Databricks user are not inherited" in job.message
    assert "USE SCHEMA on schema your_catalog.smartpage" in job.message
    assert "personal token only helps" in job.message


def test_databricks_table_name_uses_workspace_and_sheet_convention() -> None:
    assert (
        table_name_for_scope("Finance Operations", "Forecasting", "Budget 2026")
        == "dai_dna_smartpage_dbrx_app_finance_operations_forecasting_budget_2026"
    )
    assert (
        table_name_for_scope("123 Workspace!", "Q3 Project", "Sheet: A/B")
        == "dai_dna_smartpage_dbrx_app_c_123_workspace_q3_project_sheet_a_b"
    )


def test_sync_target_endpoint_shows_predicted_table(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SYNC_ENABLED", "true")
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_CLIENT_ID", "smartpage-service-principal")
    monkeypatch.setenv("DATABRICKS_CLIENT_SECRET", "secret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")
    workspace = client.post("/api/workspaces", json={"name": "Finance Operations"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Forecasting"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Budget 2026", "project_id": project["id"]},
    ).json()

    response = client.get(f"/api/sheets/{sheet['id']}/sync/target")

    assert response.status_code == 200
    payload = response.json()
    assert payload["workspace_name"] == "Finance Operations"
    assert payload["project_name"] == "Forecasting"
    assert payload["sheet_name"] == "Budget 2026"
    assert payload["server_hostname"] == "your-workspace.cloud.databricks.com"
    assert payload["warehouse_id"] == "warehouse-id"
    assert payload["http_path"] == "/sql/1.0/warehouses/warehouse-id"
    assert payload["table_name"] == "dai_dna_smartpage_dbrx_app_finance_operations_forecasting_budget_2026"
    assert payload["qualified_table_name"] == (
        "your_catalog.smartpage.dai_dna_smartpage_dbrx_app_finance_operations_forecasting_budget_2026"
    )
    assert payload["persisted_table_name"] is None
    assert payload["auth_mode"] == "app service principal"
    assert payload["ready"] is True

    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")

    token_response = client.get(f"/api/sheets/{sheet['id']}/sync/target")

    assert token_response.status_code == 200
    assert token_response.json()["auth_mode"] == "personal token"
    get_settings.cache_clear()


def test_catalog_table_is_renamed_when_workspace_or_sheet_name_changes(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SYNC_ENABLED", "true")
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append(command)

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

    workspace = client.post("/api/workspaces", json={"name": "Finance Operations"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Forecasting"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Budget 2026", "project_id": project["id"]},
    ).json()
    persisted_table_name = "dai_dna_smartpage_finance_operations_budget_2026"
    stored_sheet = db_session.get(Sheet, sheet["id"])
    assert stored_sheet is not None
    stored_sheet.databricks_table_name = persisted_table_name
    db_session.commit()

    workspace_response = client.patch(f"/api/workspaces/{workspace['id']}", json={"name": "Renamed Finance"})
    sheet_response = client.patch(f"/api/sheets/{sheet['id']}", json={"name": "Budget 2027"})
    response = client.get(f"/api/sheets/{sheet['id']}/sync/target")

    assert workspace_response.status_code == 200
    assert sheet_response.status_code == 200
    assert response.status_code == 200
    renamed_for_sheet = "dai_dna_smartpage_dbrx_app_renamed_finance_forecasting_budget_2027"
    assert connection.cursor_instance.commands == [
        (
            "ALTER TABLE `your_catalog`.`smartpage`.`dai_dna_smartpage_finance_operations_budget_2026` "
            "RENAME TO `your_catalog`.`smartpage`.`dai_dna_smartpage_dbrx_app_renamed_finance_forecasting_budget_2026`"
        ),
        (
            "ALTER TABLE `your_catalog`.`smartpage`.`dai_dna_smartpage_dbrx_app_renamed_finance_forecasting_budget_2026` "
            "RENAME TO `your_catalog`.`smartpage`.`dai_dna_smartpage_dbrx_app_renamed_finance_forecasting_budget_2027`"
        ),
    ]
    assert connection.commits == 2
    payload = response.json()
    assert payload["workspace_name"] == "Renamed Finance"
    assert payload["sheet_name"] == "Budget 2027"
    assert payload["table_name"] == renamed_for_sheet
    assert payload["persisted_table_name"] == renamed_for_sheet
    assert payload["qualified_table_name"] == f"your_catalog.smartpage.{renamed_for_sheet}"
    assert db_session.get(Sheet, sheet["id"]).databricks_table_name == renamed_for_sheet
    get_settings.cache_clear()


def test_catalog_table_rename_missing_old_table_uses_current_convention(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SYNC_ENABLED", "true")
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append(command)
            if command.startswith("ALTER TABLE"):
                raise RuntimeError("[TABLE_OR_VIEW_NOT_FOUND] The table or view does not exist.")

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

    workspace = client.post("/api/workspaces", json={"name": "Test"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Catalog"},
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Product", "project_id": project["id"]},
    ).json()
    old_table_name = "dai_dna_smartpage_test_product"
    stored_sheet = db_session.get(Sheet, sheet["id"])
    assert stored_sheet is not None
    stored_sheet.databricks_table_name = old_table_name
    db_session.commit()

    response = client.patch(f"/api/sheets/{sheet['id']}", json={"name": "Product Renamed"})
    target_response = client.get(f"/api/sheets/{sheet['id']}/sync/target")

    assert response.status_code == 200
    assert target_response.status_code == 200
    expected_table_name = "dai_dna_smartpage_dbrx_app_test_catalog_product_renamed"
    assert target_response.json()["table_name"] == expected_table_name
    assert db_session.get(Sheet, sheet["id"]).databricks_table_name == expected_table_name
    assert connection.cursor_instance.commands == [
        (
            "ALTER TABLE `your_catalog`.`smartpage`.`dai_dna_smartpage_test_product` "
            "RENAME TO `your_catalog`.`smartpage`.`dai_dna_smartpage_dbrx_app_test_catalog_product_renamed`"
        )
    ]
    assert connection.commits == 1
    get_settings.cache_clear()


def test_databricks_sheet_table_includes_row_audit_columns() -> None:
    publisher = DatabricksPublisher()

    create_sql = publisher._create_table_sql("dai_dna_smartpage_finance_budget", [])
    insert_sql = publisher._insert_row_sql("dai_dna_smartpage_finance_budget", [])

    assert "inserted_at TIMESTAMP" in create_sql
    assert "updated_at TIMESTAMP" in create_sql
    assert "published_at TIMESTAMP" in create_sql
    assert "cell_ids STRING" in create_sql
    assert "column_ids STRING" in create_sql
    assert "DEFAULT" not in create_sql
    assert "`cell_ids`" in insert_sql
    assert "`column_ids`" in insert_sql
    assert "`inserted_at`" in insert_sql
    assert "`updated_at`" in insert_sql
    assert "`published_at`" in insert_sql
    assert ":inserted_at" in insert_sql
    assert ":updated_at" in insert_sql
    assert ":published_at" in insert_sql


def test_databricks_column_metadata_includes_dropdown_options() -> None:
    publisher = DatabricksPublisher()
    column = SheetColumn(
        id="column-status",
        sheet_id="sheet-id",
        name="Status",
        type="list",
        position=0,
        width=180,
        options={"choices": ["Open", "Closed"]},
    )

    metadata = publisher._column_metadata([(column, "status")])

    assert metadata == [
        {
            "column_id": "column-status",
            "name": "Status",
            "physical_name": "status",
            "type": "list",
            "position": 0,
            "width": 180,
            "options": {"choices": ["Open", "Closed"]},
        }
    ]


def test_user_columns_cannot_collide_with_published_metadata_columns() -> None:
    publisher = DatabricksPublisher()
    columns = [
        SheetColumn(
            id="column-updated",
            sheet_id="sheet-id",
            name="Updated At",
            type="datetime",
            position=0,
            width=180,
            options={},
        ),
        SheetColumn(
            id="column-tenant",
            sheet_id="sheet-id",
            name="Tenant ID",
            type="text",
            position=1,
            width=180,
            options={},
        ),
    ]

    physical_columns = publisher._physical_columns(columns)

    assert [physical for _column, physical in physical_columns] == ["updated_at_2", "tenant_id_2"]


def test_delta_column_default_error_is_actionable() -> None:
    failure = classify_sync_failure(
        RuntimeError(
            "[WRONG_COLUMN_DEFAULTS_FOR_DELTA_FEATURE_NOT_ENABLED] Failed to execute CREATE TABLE "
            "command because it assigned a column DEFAULT value."
        ),
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        ),
    )

    assert failure.sheet_status == "needs_config"
    assert "does not require Delta column defaults" in failure.message


def test_delta_metadata_changed_error_is_actionable() -> None:
    failure = classify_sync_failure(
        RuntimeError("[DELTA_METADATA_CHANGED] MetadataChangedException: concurrent update"),
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        ),
    )

    assert failure.sheet_status == "queued"
    assert "retries these conflicts automatically" in failure.message


def test_delta_metadata_changed_requeues_followup_sync(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Retry Later"}).json()
    client.post(f"/api/sheets/{sheet_payload['id']}/sync")

    class BusyDeltaPublisher:
        settings = Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )

        def is_ready(self) -> bool:
            return True

        def publish_sheet(self, db: Session, sheet: Sheet) -> str:
            raise RuntimeError("[DELTA_METADATA_CHANGED] MetadataChangedException: concurrent update")

    job = run_next_sync_job(db_session, BusyDeltaPublisher())
    sheet = db_session.get(Sheet, sheet_payload["id"])
    pending_jobs = (
        db_session.query(SyncJob)
        .filter(SyncJob.sheet_id == sheet_payload["id"], SyncJob.status == "pending")
        .all()
    )

    assert job is not None
    assert sheet is not None
    assert job.status == "failed"
    assert sheet.sync_status == "queued"
    assert len(pending_jobs) == 1
    assert pending_jobs[0].message == "Retry queued after concurrent Delta metadata update."


def test_published_rows_use_latest_cell_update_for_updated_at() -> None:
    created_at = datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc)
    row_updated_at = created_at + timedelta(minutes=5)
    cell_updated_at = created_at + timedelta(minutes=20)
    row = SheetRow(
        id="row-1",
        sheet_id="sheet-1",
        position=1,
        created_at=created_at,
        updated_at=row_updated_at,
    )
    column = SheetColumn(id="column-1", sheet_id="sheet-1", name="Column A", position=1)
    cell = CellValue(
        id="cell-1",
        sheet_id="sheet-1",
        row_id="row-1",
        column_id="column-1",
        value="Alpha",
        updated_at=cell_updated_at,
    )

    published = DatabricksPublisher()._published_rows([row], [cell], [(column, "column_a")])[0]

    assert published.inserted_at == "2026-01-01T10:00:00+01:00"
    assert published.updated_at == "2026-01-01T10:20:00+01:00"
    assert published.values["column_a"] == "Alpha"
    assert published.cell_ids["column_a"] == "cell-1"
    assert published.column_ids["column_a"] == "column-1"


def test_published_rows_skip_empty_rows_and_include_identity_maps() -> None:
    row_1 = SheetRow(id="row-1", sheet_id="sheet-1", position=1)
    row_2 = SheetRow(id="row-2", sheet_id="sheet-1", position=2)
    column_a = SheetColumn(id="column-a", sheet_id="sheet-1", name="Column A", position=1)
    column_b = SheetColumn(id="column-b", sheet_id="sheet-1", name="Column B", position=2)
    empty_cell = CellValue(
        id="cell-empty",
        sheet_id="sheet-1",
        row_id="row-1",
        column_id="column-a",
        value="",
    )
    data_cell = CellValue(
        id="cell-data",
        sheet_id="sheet-1",
        row_id="row-2",
        column_id="column-b",
        value="Ready",
    )

    published = DatabricksPublisher()._published_rows(
        [row_1, row_2],
        [empty_cell, data_cell],
        [(column_a, "column_a"), (column_b, "column_b")],
    )

    assert [row.row_id for row in published] == ["row-2"]
    assert published[0].values == {"column_a": None, "column_b": "Ready"}
    assert published[0].cell_ids == {"column_b": "cell-data"}
    assert published[0].column_ids == {"column_a": "column-a", "column_b": "column-b"}


def test_dummy_sheet_publish_plan_incremental_after_success_full_after_structure(
    client: TestClient,
    db_session: Session,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Dummy Incremental"}).json()
    grid = client.get(f"/api/sheets/{sheet_payload['id']}/grid").json()
    sheet = db_session.get(Sheet, sheet_payload["id"])
    assert sheet is not None
    publisher = DatabricksPublisher()

    initial_plan = publisher._publish_plan(db_session, sheet)
    assert initial_plan.full is True
    assert initial_plan.reason == "initial"

    finished_at = datetime.now(timezone.utc)
    sheet.databricks_table_name = "dai_dna_smartpage_test_dummy_incremental"
    sheet.sync_status = "synced"
    db_session.add(
        SyncJob(
            tenant_id=sheet.tenant_id,
            sheet_id=sheet.id,
            status="succeeded",
            message="Dummy initial sync succeeded.",
            started_at=finished_at,
            finished_at=finished_at,
            created_at=finished_at,
        )
    )
    db_session.commit()

    changed_row_id = grid["rows"][0]["id"]
    unchanged_row_id = grid["rows"][1]["id"]
    response = client.post(
        f"/api/sheets/{sheet.id}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": changed_row_id,
                    "column_id": grid["columns"][0]["id"],
                    "value": "Changed after sync",
                }
            ]
        },
    )
    assert response.status_code == 200
    db_session.expire_all()
    sheet = db_session.get(Sheet, sheet_payload["id"])
    assert sheet is not None

    incremental_plan = publisher._publish_plan(db_session, sheet)
    assert incremental_plan.full is False
    assert incremental_plan.reason == "cells"
    assert incremental_plan.changed_row_ids == {changed_row_id}
    assert unchanged_row_id not in incremental_plan.changed_row_ids
    assert incremental_plan.deleted_row_ids == set()

    response = client.post(
        f"/api/sheets/{sheet.id}/columns",
        json={"name": "Structural Change", "type": "text"},
    )
    assert response.status_code == 201
    db_session.expire_all()
    sheet = db_session.get(Sheet, sheet_payload["id"])
    assert sheet is not None

    structural_plan = publisher._publish_plan(db_session, sheet)
    assert structural_plan.full is True
    assert structural_plan.reason == "structure"


def test_databricks_sync_repairs_existing_table_schema() -> None:
    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def execute(self, command: str) -> None:
            self.commands.append(command)

        def fetchall(self) -> list[tuple[str, str]]:
            return [
                ("sheet_id", "string"),
                ("row_id", "string"),
                ("row_position", "bigint"),
            ]

    cursor = FakeCursor()
    publisher = DatabricksPublisher()

    publisher._ensure_columns(
        cursor,
        "`your_catalog`.`smartpage`.`dai_dna_smartpage_finance_budget`",
        [("tenant_id", "STRING"), ("sheet_id", "STRING"), ("new_value", "STRING")],
    )

    alter_commands = [command for command in cursor.commands if command.startswith("ALTER TABLE")]
    assert len(alter_commands) == 1
    assert "`tenant_id` STRING" in alter_commands[0]
    assert "`new_value` STRING" in alter_commands[0]
    assert "`sheet_id` STRING" not in alter_commands[0]


def test_databricks_publish_commits_ddl_and_writes(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Committed Sync"}).json()
    grid = client.get(f"/api/sheets/{sheet_payload['id']}/grid").json()
    client.post(
        f"/api/sheets/{sheet_payload['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": grid["rows"][0]["id"],
                    "column_id": grid["columns"][0]["id"],
                    "value": "Ready",
                }
            ]
        },
    )
    sheet = db_session.get(Sheet, sheet_payload["id"])
    assert sheet is not None

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []
            self.lock_owner = ""

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append(command)
            if command.strip().startswith("MERGE INTO") and "`smartpage_sync_locks`" in command:
                self.lock_owner = str((params or {}).get("owner_id") or "")

        def fetchall(self) -> list[tuple[str, str]]:
            if self.commands and self.commands[-1].startswith("SELECT owner_id FROM"):
                return [(self.lock_owner, "")]
            return [
                ("tenant_id", "string"),
                ("workspace_id", "string"),
                ("workspace_name", "string"),
                ("project_id", "string"),
                ("project_name", "string"),
                ("sheet_id", "string"),
                ("sheet_name", "string"),
                ("row_id", "string"),
                ("cell_ids", "string"),
                ("column_ids", "string"),
                ("row_position", "bigint"),
                ("inserted_at", "timestamp"),
                ("updated_at", "timestamp"),
                ("published_at", "timestamp"),
                ("databricks_table_name", "string"),
                ("qualified_table_name", "string"),
                ("column_metadata", "string"),
                ("column_count", "bigint"),
                ("row_count", "bigint"),
            ]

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
    publisher = DatabricksPublisher(
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    publisher.publish_sheet(db_session, sheet)

    assert connection.commits >= 2
    create_index = next(
        index
        for index, command in enumerate(connection.cursor_instance.commands)
        if command.strip().startswith("CREATE")
    )
    describe_index = next(
        index
        for index, command in enumerate(connection.cursor_instance.commands)
        if command.startswith("DESCRIBE TABLE")
    )
    assert create_index < describe_index
    assert any("__staging_" in command for command in connection.cursor_instance.commands)
    assert any(
        command.strip().startswith("MERGE INTO") and "`smartpage_sync_locks`" in command
        for command in connection.cursor_instance.commands
    )
    assert any(
        command.strip().startswith("CREATE TABLE")
        and "__staging_" in command
        and " LIKE " in command
        for command in connection.cursor_instance.commands
    )
    assert any(
        command.strip().startswith("MERGE INTO")
        and "__staging_" in command
        and "`smartpage_sync_locks`" not in command
        for command in connection.cursor_instance.commands
    )
    assert any(
        command.strip().startswith("DELETE FROM") and "WHERE sheet_id = :sheet_id" in command
        for command in connection.cursor_instance.commands
    )
    assert not any(
        command.strip().startswith("CREATE OR REPLACE TABLE") and "SELECT * FROM" in command
        for command in connection.cursor_instance.commands
    )
    assert any(command.strip().startswith("DROP TABLE IF EXISTS") for command in connection.cursor_instance.commands)


def test_databricks_sync_lock_retries_delta_concurrent_append(monkeypatch: pytest.MonkeyPatch) -> None:
    publisher = DatabricksPublisher(
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
            smartpage_instance_id="instance-a",
        )
    )
    monkeypatch.setattr(publisher, "_sleep_before_metadata_retry", lambda attempt: None)

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []
            self.merge_attempts = 0
            self.lock_owner = ""

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append(command)
            if command.strip().startswith("MERGE INTO") and "`smartpage_sync_locks`" in command:
                self.merge_attempts += 1
                if self.merge_attempts == 1:
                    raise RuntimeError(
                        "[DELTA_CONCURRENT_APPEND.WITHOUT_HINT] Transaction conflict detected. "
                        "A concurrent MERGE added data to table your_catalog.smartpage.smartpage_sync_locks."
                    )
                self.lock_owner = str((params or {}).get("owner_id") or "")

        def fetchall(self) -> list[tuple[str]]:
            return [(self.lock_owner,)]

    class FakeConnection:
        def __init__(self) -> None:
            self.commits = 0

        def commit(self) -> None:
            self.commits += 1

    cursor = FakeCursor()
    connection = FakeConnection()

    acquired = publisher._acquire_sync_lock(cursor, connection, "your_catalog.smartpage.product")

    assert acquired is True
    assert cursor.merge_attempts == 2
    assert connection.commits >= 2


def test_databricks_publish_retries_delta_metadata_conflict(
    client: TestClient,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet_payload = client.post("/api/sheets", json={"name": "Retry Sync"}).json()
    sheet = db_session.get(Sheet, sheet_payload["id"])
    assert sheet is not None

    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []
            self.delete_attempts = 0
            self.lock_owner = ""

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str, params: dict[str, object] | None = None) -> None:
            self.commands.append(command)
            if command.strip().startswith("MERGE INTO") and "`smartpage_sync_locks`" in command:
                self.lock_owner = str((params or {}).get("owner_id") or "")
            if (
                command.strip().startswith("DELETE FROM")
                and "WHERE sheet_id = :sheet_id" in command
                and "`smartpage_sheets`" not in command
            ):
                self.delete_attempts += 1
                if self.delete_attempts == 1:
                    raise RuntimeError("[DELTA_METADATA_CHANGED] MetadataChangedException: concurrent update")

        def fetchall(self) -> list[tuple[str, str]]:
            if self.commands and self.commands[-1].startswith("SELECT owner_id FROM"):
                return [(self.lock_owner, "")]
            return [
                ("tenant_id", "string"),
                ("workspace_id", "string"),
                ("workspace_name", "string"),
                ("project_id", "string"),
                ("project_name", "string"),
                ("sheet_id", "string"),
                ("sheet_name", "string"),
                ("row_id", "string"),
                ("cell_ids", "string"),
                ("column_ids", "string"),
                ("row_position", "bigint"),
                ("inserted_at", "timestamp"),
                ("updated_at", "timestamp"),
                ("published_at", "timestamp"),
                ("databricks_table_name", "string"),
                ("qualified_table_name", "string"),
                ("column_metadata", "string"),
                ("column_count", "bigint"),
                ("row_count", "bigint"),
            ]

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
    monkeypatch.setattr(databricks_sync_service.time, "sleep", lambda _seconds: None)
    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: connection)),
    )
    publisher = DatabricksPublisher(
        Settings(
            databricks_sync_enabled=True,
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_warehouse_id="warehouse-id",
            databricks_access_token="dapisecret",
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )

    message = publisher.publish_sheet(db_session, sheet)

    delete_commands = [
        command
        for command in connection.cursor_instance.commands
        if (
            command.strip().startswith("DELETE FROM")
            and "WHERE sheet_id = :sheet_id" in command
            and "`smartpage_sheets`" not in command
        )
    ]
    assert connection.cursor_instance.delete_attempts == 2
    assert len(delete_commands) == 2
    assert not any(
        command.strip().startswith("CREATE OR REPLACE TABLE") and "SELECT * FROM" in command
        for command in connection.cursor_instance.commands
    )
    assert "after 2 attempts" in message


def test_databricks_bulk_insert_chunks_rows() -> None:
    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def execute(self, command: str) -> None:
            self.commands.append(command)

    column = SheetColumn(id="column-1", sheet_id="sheet-1", name="Column A", position=0)
    published_rows = [
        PublishedRow(
            row_id=f"row-{index}",
            cell_ids={"column_a": f"cell-{index}"},
            column_ids={"column_a": column.id},
            row_position=index,
            inserted_at="2026-06-09T12:00:00+00:00",
            updated_at="2026-06-09T12:00:00+00:00",
            values={"column_a": f"Value {index}"},
        )
        for index in range(1205)
    ]
    publisher = DatabricksPublisher(
        Settings(
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
            databricks_insert_chunk_size=500,
        )
    )
    cursor = FakeCursor()

    publisher._insert_published_rows(
        cursor,
        "dai_dna_smartpage_workspace_sheet",
        [(column, "column_a")],
        PublishedScope(
            tenant_id="tenant-1",
            workspace_id="workspace-1",
            workspace_name="Workspace",
            project_id="project-1",
            project_name="Project",
            sheet_id="sheet-1",
            sheet_name="Sheet",
        ),
        published_rows,
        "2026-06-09T12:05:00+00:00",
    )

    assert len(cursor.commands) == 3
    assert all(command.startswith("INSERT INTO") for command in cursor.commands)
    assert cursor.commands[0].count("),\n(") == 499
    assert cursor.commands[-1].count("),\n(") == 204
    assert "Value 0" in cursor.commands[0]
    assert "Value 1204" in cursor.commands[-1]


def test_databricks_staging_names_are_unique_and_cleanup_drops_table_or_view() -> None:
    class FakeCursor:
        def __init__(self) -> None:
            self.commands: list[str] = []

        def execute(self, command: str) -> None:
            self.commands.append(command)

    class FakeConnection:
        def __init__(self) -> None:
            self.commits = 0

        def commit(self) -> None:
            self.commits += 1

    publisher = DatabricksPublisher(
        Settings(
            databricks_catalog="your_catalog",
            databricks_schema="smartpage",
        )
    )
    table_name = "dai_dna_smartpage_test_new_product"
    sheet_id = "4173031f-aaaa-bbbb-cccc-123456789abc"

    legacy_name = publisher._legacy_staging_table_name(table_name, sheet_id)
    first_name = publisher._staging_table_name(table_name, sheet_id, "20260609153000123456")
    second_name = publisher._staging_table_name(table_name, sheet_id, "20260609153000999999")
    cursor = FakeCursor()
    connection = FakeConnection()

    publisher._drop_staging_table(cursor, connection, legacy_name)

    assert legacy_name == "dai_dna_smartpage_test_new_product__staging_4173031f"
    assert first_name != legacy_name
    assert first_name != second_name
    assert first_name.startswith("dai_dna_smartpage_test_new_product__staging_4173031f_")
    assert cursor.commands == [
        "DROP TABLE IF EXISTS `your_catalog`.`smartpage`.`dai_dna_smartpage_test_new_product__staging_4173031f`",
        "DROP VIEW IF EXISTS `your_catalog`.`smartpage`.`dai_dna_smartpage_test_new_product__staging_4173031f`",
    ]
    assert connection.commits == 2
