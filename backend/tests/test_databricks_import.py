import json
import sys
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

import app.services.databricks_import as databricks_import
import app.routes.scopes as scope_routes
import app.routes.sheets as sheet_routes
from app.config import get_settings
from app.models import Sheet, Tenant, User, Workspace
from app.schemas import Actor


def test_fast_startup_lists_local_sheets_without_catalog_discovery(
    client: TestClient,
    monkeypatch,
) -> None:
    created = client.post("/api/sheets", json={"name": "Immediate sheet"})
    created.raise_for_status()

    def fail_catalog_discovery(*args, **kwargs):
        raise AssertionError("Fast startup must not wait for catalog discovery")

    monkeypatch.setattr(sheet_routes, "import_databricks_catalog_if_actor_empty", fail_catalog_discovery)
    monkeypatch.setattr(scope_routes, "import_databricks_catalog_if_actor_empty", fail_catalog_discovery)

    sheets_response = client.get("/api/sheets?refresh_catalog=false")
    workspaces_response = client.get("/api/workspaces?refresh_catalog=false")

    sheets_response.raise_for_status()
    workspaces_response.raise_for_status()
    assert [sheet["name"] for sheet in sheets_response.json()] == ["Immediate sheet"]
    assert workspaces_response.json()[0]["projects"]


def test_list_sheets_imports_databricks_tables_grouped_by_workspace(
    client: TestClient,
    monkeypatch,
) -> None:
    table_name = "dai_dna_smartpage_finance_budget"
    column_metadata = [
        {
            "column_id": "column-amount",
            "name": "Amount",
            "physical_name": "amount",
            "type": "currency",
            "position": 0,
            "width": 180,
        },
        {
            "column_id": "column-owner",
            "name": "Owner",
            "physical_name": "owner",
            "type": "list",
            "position": 1,
            "width": 220,
            "options": {"choices": ["Alice", "Bob"]},
        },
    ]
    described_columns = [
        "tenant_id",
        "workspace_name",
        "project_name",
        "sheet_name",
        "sheet_id",
        "row_id",
        "cell_ids",
        "column_ids",
        "row_position",
        "inserted_at",
        "updated_at",
        "published_at",
        "amount",
        "owner",
    ]
    data_rows = [
        (
            "tenant",
            "Finance Operations",
            "General",
            "Budget 2026",
            "sheet-from-catalog",
            "row-1",
            json.dumps({"amount": "cell-amount", "owner": "cell-owner"}),
            json.dumps({"amount": "column-amount", "owner": "column-owner"}),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "123.45",
            "owner@example.com",
        ),
        (
            "tenant",
            "Finance Operations",
            "General",
            "Budget 2026",
            "sheet-from-catalog",
            "row-2",
            "{}",
            json.dumps({"amount": "column-amount", "owner": "column-owner"}),
            1,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "",
            None,
        ),
    ]

    class FakeCursor:
        def __init__(self) -> None:
            self.rows = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str) -> None:
            if command.startswith("SHOW TABLES"):
                self.rows = [("smartpage", table_name, False)]
            elif command.startswith("SELECT databricks_table_name"):
                self.rows = [
                    (
                        table_name,
                        "Finance Operations",
                        "General",
                        "Budget 2026",
                        json.dumps(column_metadata),
                    )
                ]
            elif command.startswith("DESCRIBE TABLE"):
                self.rows = [(column,) for column in described_columns]
            elif command.startswith("SELECT `"):
                self.rows = data_rows
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class FakeConnection:
        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    client.post("/api/sheets", json={"name": "Untitled sheet"}).raise_for_status()
    sheets = client.get("/api/sheets").json()
    workspaces = client.get("/api/workspaces").json()
    grid = client.get(f"/api/sheets/{sheets[0]['id']}/grid").json()

    assert len(sheets) == 1
    assert sheets[0]["name"] == "Budget 2026"
    assert sheets[0]["databricks_table_name"] == table_name
    assert [workspace["name"] for workspace in workspaces] == ["Finance Operations"]
    assert workspaces[0]["projects"][0]["name"] == "General"
    assert [column["name"] for column in grid["columns"]] == ["Amount", "Owner"]
    assert [column["id"] for column in grid["columns"]] == ["column-amount", "column-owner"]
    assert grid["columns"][1]["type"] == "list"
    assert grid["columns"][1]["options"]["choices"] == ["Alice", "Bob"]
    assert len(grid["rows"]) == 1
    assert {cell["display_value"] for cell in grid["cells"]} == {"123.45", "owner@example.com"}
    get_settings.cache_clear()


def test_manual_databricks_import_adds_missing_tables_when_local_sheets_exist(
    client: TestClient,
    monkeypatch,
) -> None:
    client.post("/api/sheets", json={"name": "Local planning"}).raise_for_status()

    table_name = "dai_dna_smartpage_enterprise_planning_revenue_forecast"
    described_columns = [
        "tenant_id",
        "workspace_id",
        "workspace_name",
        "project_id",
        "project_name",
        "sheet_id",
        "sheet_name",
        "row_id",
        "cell_ids",
        "column_ids",
        "row_position",
        "inserted_at",
        "updated_at",
        "published_at",
        "cost_center",
        "amount",
    ]
    column_ids = {"cost_center": "column-cost-center", "amount": "column-amount"}
    data_rows = [
        (
            "tenant",
            "workspace-1",
            "Enterprise Planning",
            "project-1",
            "General",
            "sheet-1",
            "Revenue Forecast",
            "row-1",
            json.dumps({"cost_center": "cell-cost-center", "amount": "cell-amount"}),
            json.dumps(column_ids),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "DNA",
            "4500",
        ),
        (
            "tenant",
            "workspace-1",
            "Enterprise Planning",
            "project-1",
            "General",
            "sheet-1",
            "Revenue Forecast",
            "row-2",
            "{}",
            json.dumps(column_ids),
            1,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "",
            None,
        ),
    ]

    class FakeCursor:
        def __init__(self) -> None:
            self.rows = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str) -> None:
            if command.startswith("SHOW TABLES"):
                self.rows = [("smartpage", table_name, False)]
            elif command.startswith("SELECT databricks_table_name"):
                self.rows = []
            elif command.startswith("DESCRIBE TABLE"):
                self.rows = [(column,) for column in described_columns]
            elif command.startswith("SELECT `"):
                self.rows = data_rows
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class FakeConnection:
        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    import_response = client.post("/api/sheets/imports/databricks")
    import_response.raise_for_status()
    duplicate_response = client.post("/api/sheets/imports/databricks")
    duplicate_response.raise_for_status()

    sheets = client.get("/api/sheets").json()
    imported_sheet = next(sheet for sheet in sheets if sheet["databricks_table_name"] == table_name)
    workspaces = client.get("/api/workspaces").json()
    grid = client.get(f"/api/sheets/{imported_sheet['id']}/grid").json()

    assert import_response.json() == {"imported": 1}
    assert duplicate_response.json() == {"imported": 0}
    assert len(sheets) == 2
    assert imported_sheet["name"] == "Revenue Forecast"
    assert any(workspace["name"] == "Enterprise Planning" for workspace in workspaces)
    assert [column["id"] for column in grid["columns"]] == ["column-cost-center", "column-amount"]
    assert [column["name"] for column in grid["columns"]] == ["Cost Center", "Amount"]
    assert len(grid["rows"]) == 1
    assert {cell["display_value"] for cell in grid["cells"]} == {"DNA", "4500"}
    get_settings.cache_clear()


def test_catalog_import_adds_missing_tables_even_when_databricks_sheet_exists(
    client: TestClient,
    db_session: Session,
    monkeypatch,
) -> None:
    existing_table = "dai_dna_smartpage_test_untitled_sheet"
    missing_table = "dai_dna_smartpage_test_new_product"
    described_columns = [
        "tenant_id",
        "workspace_name",
        "project_name",
        "sheet_name",
        "row_id",
        "cell_ids",
        "column_ids",
        "row_position",
        "inserted_at",
        "updated_at",
        "published_at",
        "sku_code",
    ]
    data_rows = [
        (
            "tenant",
            "Test",
            "General",
            "New Product",
            "row-product",
            json.dumps({"sku_code": "cell-sku"}),
            json.dumps({"sku_code": "column-sku"}),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "SKU-100",
        )
    ]

    class FakeCursor:
        def __init__(self) -> None:
            self.rows = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str) -> None:
            if command.startswith("SHOW TABLES"):
                self.rows = [
                    ("smartpage", existing_table, False),
                    ("smartpage", missing_table, False),
                ]
            elif command.startswith("SELECT databricks_table_name"):
                self.rows = []
            elif f"`{missing_table}`" in command and command.startswith("DESCRIBE TABLE"):
                self.rows = [(column,) for column in described_columns]
            elif f"`{missing_table}`" in command and command.startswith("SELECT `"):
                self.rows = data_rows
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class FakeConnection:
        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    created = client.post("/api/sheets", json={"name": "Untitled sheet"}).json()
    sheet = db_session.get(Sheet, created["id"])
    assert sheet is not None
    sheet.databricks_table_name = existing_table
    db_session.commit()

    sheets = client.get("/api/sheets").json()
    table_names = {sheet["databricks_table_name"] for sheet in sheets}

    assert existing_table in table_names
    assert missing_table in table_names
    assert any(sheet["name"] == "New Product" for sheet in sheets)
    get_settings.cache_clear()


def test_catalog_import_uses_catalog_api_when_show_tables_is_empty(
    client: TestClient,
    monkeypatch,
) -> None:
    table_name = "dai_dna_smartpage_test_country"
    described_columns = [
        "tenant_id",
        "workspace_name",
        "project_name",
        "sheet_name",
        "row_id",
        "cell_ids",
        "column_ids",
        "row_position",
        "inserted_at",
        "updated_at",
        "published_at",
        "country",
    ]
    data_rows = [
        (
            "tenant",
            "Test",
            "General",
            "Country",
            "row-country",
            json.dumps({"country": "cell-country"}),
            json.dumps({"country": "column-country"}),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "US",
        )
    ]

    class FakeCursor:
        def __init__(self) -> None:
            self.rows = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str) -> None:
            if command.startswith("SHOW TABLES"):
                self.rows = []
            elif command.startswith("SELECT databricks_table_name"):
                self.rows = []
            elif command.startswith("DESCRIBE TABLE"):
                self.rows = [(column,) for column in described_columns]
            elif command.startswith("SELECT `"):
                self.rows = data_rows
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class FakeConnection:
        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    monkeypatch.setattr(
        databricks_import.DatabricksCatalogImporter,
        "_list_sheet_tables_from_catalog_api",
        lambda self: [table_name],
    )
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    sheets = client.get("/api/sheets").json()

    assert len(sheets) == 1
    assert sheets[0]["name"] == "Country"
    assert sheets[0]["databricks_table_name"] == table_name
    get_settings.cache_clear()


def test_catalog_import_keeps_latest_duplicate_databricks_rows(
    client: TestClient,
    monkeypatch,
) -> None:
    table_name = "dai_dna_smartpage_test_product"
    described_columns = [
        "tenant_id",
        "workspace_name",
        "project_name",
        "sheet_name",
        "row_id",
        "cell_ids",
        "column_ids",
        "row_position",
        "inserted_at",
        "updated_at",
        "published_at",
        "sku_code",
    ]
    column_ids = {"sku_code": "column-sku"}
    data_rows = [
        (
            "tenant",
            "Test",
            "General",
            "Product",
            "row-product",
            json.dumps({"sku_code": "cell-sku-old"}),
            json.dumps(column_ids),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:05:00+00:00",
            "2026-06-09T07:10:00+00:00",
            "OLD-SKU",
        ),
        (
            "tenant",
            "Test",
            "General",
            "Product",
            "row-product",
            json.dumps({"sku_code": "cell-sku-new"}),
            json.dumps(column_ids),
            0,
            "2026-06-09T07:00:00+00:00",
            "2026-06-09T07:06:00+00:00",
            "2026-06-09T07:11:00+00:00",
            "NEW-SKU",
        ),
    ]

    class FakeCursor:
        def __init__(self) -> None:
            self.rows = []

        def __enter__(self) -> "FakeCursor":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, command: str) -> None:
            if command.startswith("SHOW TABLES"):
                self.rows = [("smartpage", table_name, False)]
            elif command.startswith("SELECT databricks_table_name"):
                self.rows = []
            elif command.startswith("DESCRIBE TABLE"):
                self.rows = [(column,) for column in described_columns]
            elif command.startswith("SELECT `"):
                self.rows = data_rows
            else:
                self.rows = []

        def fetchall(self):
            return self.rows

    class FakeConnection:
        def __enter__(self) -> "FakeConnection":
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setitem(
        sys.modules,
        "databricks",
        SimpleNamespace(sql=SimpleNamespace(connect=lambda **kwargs: FakeConnection())),
    )
    get_settings.cache_clear()
    monkeypatch.setenv("DATABRICKS_SERVER_HOSTNAME", "your-workspace.cloud.databricks.com")
    monkeypatch.setenv("DATABRICKS_WAREHOUSE_ID", "warehouse-id")
    monkeypatch.setenv("DATABRICKS_ACCESS_TOKEN", "dapisecret")
    monkeypatch.setenv("DATABRICKS_CATALOG", "your_catalog")
    monkeypatch.setenv("DATABRICKS_SCHEMA", "smartpage")

    sheets = client.get("/api/sheets").json()
    grid = client.get(f"/api/sheets/{sheets[0]['id']}/grid").json()

    assert sheets[0]["name"] == "Product"
    assert len(grid["rows"]) == 1
    assert [cell["display_value"] for cell in grid["cells"]] == ["NEW-SKU"]
    get_settings.cache_clear()


def test_catalog_import_failure_rolls_back_partial_local_state(
    db_session: Session,
    monkeypatch,
) -> None:
    tenant = Tenant(name="Import Race", slug="import-race")
    user = User(email="import.race@example.com", name="Import Race")
    db_session.add_all([tenant, user])
    db_session.commit()
    actor = Actor(user_id=user.id, tenant_id=tenant.id, email=user.email, role="member")

    def failing_import_if_actor_empty(self, db: Session, next_actor: Actor) -> int:
        db.add(Workspace(tenant_id=next_actor.tenant_id, name="Partial Import", position=0))
        db.flush()
        raise RuntimeError("catalog read failed after local flush")

    monkeypatch.setattr(
        databricks_import.DatabricksCatalogImporter,
        "import_if_actor_empty",
        failing_import_if_actor_empty,
    )

    imported = databricks_import.import_databricks_catalog_if_actor_empty(db_session, actor)

    assert imported == 0
    assert db_session.scalar(select(Workspace).where(Workspace.name == "Partial Import")) is None


def test_catalog_import_ignores_obsolete_physical_columns_when_column_ids_exist() -> None:
    importer = databricks_import.DatabricksCatalogImporter()

    columns = importer._data_columns(
        ["row_id", "column_ids", "month", "product", "column_b", "legacy_date"],
        [],
        [
            {
                "column_ids": json.dumps(
                    {
                        "month": "column-month",
                        "product": "column-product",
                    }
                )
            }
        ],
    )

    assert [column["physical_name"] for column in columns] == ["month", "product"]
