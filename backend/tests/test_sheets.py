from datetime import date

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import CellValue, SheetColumn, SheetRow


def test_create_sheet_returns_default_grid(client: TestClient) -> None:
    response = client.post("/api/sheets", json={"name": "Launch Plan"})
    assert response.status_code == 201
    sheet = response.json()

    grid_response = client.get(f"/api/sheets/{sheet['id']}/grid")
    assert grid_response.status_code == 200
    grid = grid_response.json()
    assert grid["sheet"]["name"] == "Launch Plan"
    assert [column["name"] for column in grid["columns"]] == ["Column A", "Column B", "Column C", "Column D"]
    assert len(grid["rows"]) == 25


def test_duplicate_and_delete_sheet(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Original"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Copied value"}]},
    )

    duplicate = client.post(
        f"/api/sheets/{sheet['id']}/duplicate",
        json={"name": "Copied Sheet"},
    )
    assert duplicate.status_code == 201
    duplicate_sheet = duplicate.json()
    assert duplicate_sheet["name"] == "Copied Sheet"
    assert duplicate_sheet["project_id"] == sheet["project_id"]
    assert duplicate_sheet["databricks_table_name"] is None

    duplicate_grid = client.get(f"/api/sheets/{duplicate_sheet['id']}/grid").json()
    assert [column["name"] for column in duplicate_grid["columns"]] == [
        column["name"] for column in grid["columns"]
    ]
    assert duplicate_grid["cells"][0]["display_value"] == "Copied value"

    deleted = client.delete(f"/api/sheets/{duplicate_sheet['id']}")
    assert deleted.status_code == 204
    assert client.get(f"/api/sheets/{duplicate_sheet['id']}").status_code == 404
    assert all(sheet["id"] != duplicate_sheet["id"] for sheet in client.get("/api/sheets").json())


def test_row_height_update_is_saved_in_grid(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Resizable Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]

    response = client.patch(f"/api/sheets/{sheet['id']}/rows/{row['id']}", json={"height": 72})
    assert response.status_code == 200
    assert response.json()["height"] == 72

    updated_grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert updated_grid["rows"][0]["height"] == 72


def test_column_width_update_allows_autofit_width(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Resizable Columns"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    column = grid["columns"][0]

    response = client.patch(f"/api/sheets/{sheet['id']}/columns/{column['id']}", json={"width": 720})
    assert response.status_code == 200
    assert response.json()["width"] == 720

    updated_grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert updated_grid["columns"][0]["width"] == 720


def test_insert_rows_above_and_below_target(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Insert Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row = grid["rows"][0]
    second_row = grid["rows"][1]

    below = client.post(
        f"/api/sheets/{sheet['id']}/rows",
        json={"count": 1, "after_row_id": first_row["id"]},
    )
    assert below.status_code == 201
    inserted_below = below.json()[0]

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [row["id"] for row in grid["rows"][:3]] == [
        first_row["id"],
        inserted_below["id"],
        second_row["id"],
    ]
    assert [row["position"] for row in grid["rows"][:3]] == [0, 1, 2]

    above = client.post(
        f"/api/sheets/{sheet['id']}/rows",
        json={"count": 1, "before_row_id": first_row["id"]},
    )
    assert above.status_code == 201
    inserted_above = above.json()[0]

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [row["id"] for row in grid["rows"][:3]] == [
        inserted_above["id"],
        first_row["id"],
        inserted_below["id"],
    ]
    assert [row["position"] for row in grid["rows"][:3]] == [0, 1, 2]


def test_hide_and_delete_columns(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Columns"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_column, second_column = grid["columns"][:2]
    row = grid["rows"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": second_column["id"], "value": "Delete me"}]},
    )

    hidden = client.patch(
        f"/api/sheets/{sheet['id']}/columns/{first_column['id']}",
        json={"hidden": True},
    )
    assert hidden.status_code == 200
    assert hidden.json()["hidden"] is True

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert first_column["id"] not in {column["id"] for column in grid["columns"]}

    unhidden = client.post(f"/api/sheets/{sheet['id']}/columns/unhide-all")
    assert unhidden.status_code == 200
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert first_column["id"] in {column["id"] for column in grid["columns"]}

    deleted = client.delete(f"/api/sheets/{sheet['id']}/columns/{second_column['id']}")
    assert deleted.status_code == 204
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert second_column["id"] not in {column["id"] for column in grid["columns"]}
    assert db_session.get(SheetColumn, second_column["id"]) is None
    assert not db_session.query(CellValue).filter(CellValue.column_id == second_column["id"]).all()


def test_delete_columns_batch_removes_columns_and_reorders(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Batch Delete Columns"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_column, second_column, third_column, fourth_column = grid["columns"][:4]
    row = grid["rows"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row["id"], "column_id": first_column["id"], "value": "Delete A"},
                {"row_id": row["id"], "column_id": second_column["id"], "value": "Delete B"},
            ]
        },
    )

    response = client.post(
        f"/api/sheets/{sheet['id']}/columns/delete",
        json={"ids": [first_column["id"], second_column["id"]]},
    )
    assert response.status_code == 204

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [column["id"] for column in grid["columns"][:2]] == [third_column["id"], fourth_column["id"]]
    assert [column["position"] for column in grid["columns"][:2]] == [0, 1]
    assert db_session.get(SheetColumn, first_column["id"]) is None
    assert db_session.get(SheetColumn, second_column["id"]) is None
    assert not db_session.query(CellValue).filter(CellValue.column_id.in_([first_column["id"], second_column["id"]])).all()


def test_insert_column_at_position_reorders_columns(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Insert Columns"}).json()

    response = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Inserted", "type": "text", "position": 1},
    )
    assert response.status_code == 201

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [column["name"] for column in grid["columns"][:5]] == [
        "Column A",
        "Inserted",
        "Column B",
        "Column C",
        "Column D",
    ]
    assert [column["position"] for column in grid["columns"][:5]] == [0, 1, 2, 3, 4]


def test_move_column_reorders_positions(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Move Columns"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first, second, third, fourth = grid["columns"][:4]

    response = client.patch(
        f"/api/sheets/{sheet['id']}/columns/{first['id']}",
        json={"position": 2},
    )
    assert response.status_code == 200
    assert response.json()["position"] == 2

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [column["id"] for column in grid["columns"][:4]] == [
        second["id"],
        third["id"],
        first["id"],
        fourth["id"],
    ]
    assert [column["position"] for column in grid["columns"][:4]] == [0, 1, 2, 3]


def test_create_columns_batch(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Batch Columns"}).json()

    response = client.post(
        f"/api/sheets/{sheet['id']}/columns/batch",
        json={"count": 3},
    )
    assert response.status_code == 201
    assert [column["name"] for column in response.json()] == ["Column E", "Column F", "Column G"]

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [column["name"] for column in grid["columns"][-3:]] == ["Column E", "Column F", "Column G"]
    assert [column["position"] for column in grid["columns"][-3:]] == [4, 5, 6]


def test_hide_and_unhide_rows(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row = grid["rows"][0]

    hidden = client.patch(
        f"/api/sheets/{sheet['id']}/rows/{first_row['id']}",
        json={"hidden": True},
    )
    assert hidden.status_code == 200
    assert hidden.json()["hidden"] is True

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert first_row["id"] not in {row["id"] for row in grid["rows"]}

    unhidden = client.post(f"/api/sheets/{sheet['id']}/rows/unhide-all")
    assert unhidden.status_code == 200
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert first_row["id"] in {row["id"] for row in grid["rows"]}


def test_delete_row_removes_it_and_reorders_positions(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Delete Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row = grid["rows"][0]
    column = grid["columns"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": first_row["id"], "column_id": column["id"], "value": "Delete me"}]},
    )

    response = client.delete(f"/api/sheets/{sheet['id']}/rows/{first_row['id']}")
    assert response.status_code == 204

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert len(grid["rows"]) == 24
    assert first_row["id"] not in {row["id"] for row in grid["rows"]}
    assert [row["position"] for row in grid["rows"][:3]] == [0, 1, 2]
    assert db_session.get(SheetRow, first_row["id"]) is None
    assert not db_session.query(CellValue).filter(CellValue.row_id == first_row["id"]).all()


def test_delete_rows_batch_removes_rows_and_reorders(client: TestClient, db_session: Session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Batch Delete Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_row, second_row, third_row = grid["rows"][:3]
    column = grid["columns"][0]
    client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": first_row["id"], "column_id": column["id"], "value": "Delete 1"},
                {"row_id": second_row["id"], "column_id": column["id"], "value": "Delete 2"},
            ]
        },
    )

    response = client.post(
        f"/api/sheets/{sheet['id']}/rows/delete",
        json={"ids": [first_row["id"], second_row["id"]]},
    )
    assert response.status_code == 204

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert grid["rows"][0]["id"] == third_row["id"]
    assert [row["position"] for row in grid["rows"][:3]] == [0, 1, 2]
    assert db_session.get(SheetRow, first_row["id"]) is None
    assert db_session.get(SheetRow, second_row["id"]) is None
    assert not db_session.query(CellValue).filter(CellValue.row_id.in_([first_row["id"], second_row["id"]])).all()


def test_move_row_reorders_positions(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Move Rows"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first, second, third, fourth, fifth = grid["rows"][:5]

    response = client.patch(
        f"/api/sheets/{sheet['id']}/rows/{first['id']}",
        json={"position": 3},
    )
    assert response.status_code == 200
    assert response.json()["position"] == 3

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [row["id"] for row in grid["rows"][:5]] == [
        second["id"],
        third["id"],
        fourth["id"],
        first["id"],
        fifth["id"],
    ]
    assert [row["position"] for row in grid["rows"][:5]] == [0, 1, 2, 3, 4]


def test_updates_cells_and_versions_last_write_wins(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Data Entry"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]

    first = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Alpha"}]},
    )
    assert first.status_code == 200
    assert first.json()["cells"][0]["version"] == 1

    second = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Beta"}]},
    )
    assert second.status_code == 200
    cell = second.json()["cells"][0]
    assert cell["display_value"] == "Beta"
    assert cell["version"] == 2
    assert second.json()["sync_status"] == "queued"


def test_cell_formatting_is_saved(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Formats"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": row["id"],
                    "column_id": column["id"],
                    "value": "Bold text",
                    "formatting": {
                        "bold": True,
                        "italic": False,
                        "underline": True,
                        "textColor": "#0d766e",
                        "backgroundColor": "#fff7cc",
                        "horizontalAlign": "center",
                        "wrapText": True,
                    },
                }
            ]
        },
    )
    assert response.status_code == 200
    cell = response.json()["cells"][0]
    assert cell["formatting"] == {
        "bold": True,
        "italic": False,
        "underline": True,
        "textColor": "#0d766e",
        "backgroundColor": "#fff7cc",
        "horizontalAlign": "center",
        "wrapText": True,
    }


def test_basic_math_formula_with_cell_references(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Formula"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column_a, column_b, column_c = grid["columns"][:3]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row["id"], "column_id": column_a["id"], "value": "2"},
                {"row_id": row["id"], "column_id": column_b["id"], "value": "3"},
                {"row_id": row["id"], "column_id": column_c["id"], "value": "=A1+B1*4"},
            ]
        },
    )
    assert response.status_code == 200

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    formula_cell = next(cell for cell in grid["cells"] if cell["column_id"] == column_c["id"])
    assert formula_cell["value"] == "=A1+B1*4"
    assert formula_cell["display_value"] == "14"

    recalculated = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column_a["id"], "value": "10"}]},
    )
    assert recalculated.status_code == 200
    response_cells = {
        (cell["row_id"], cell["column_id"]): cell for cell in recalculated.json()["cells"]
    }
    assert response_cells[(row["id"], column_a["id"])]["display_value"] == "10"
    assert response_cells[(row["id"], column_c["id"])]["display_value"] == "22"


def test_formula_functions_with_cell_ranges(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Range Formula"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row_1, row_2, row_3 = grid["rows"][:3]
    column_a, column_b, column_c, column_d = grid["columns"][:4]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row_1["id"], "column_id": column_a["id"], "value": "1"},
                {"row_id": row_2["id"], "column_id": column_a["id"], "value": "2"},
                {"row_id": row_3["id"], "column_id": column_a["id"], "value": "3"},
                {"row_id": row_1["id"], "column_id": column_b["id"], "value": "10"},
                {"row_id": row_2["id"], "column_id": column_b["id"], "value": "20"},
                {"row_id": row_1["id"], "column_id": column_c["id"], "value": "=SUM(A1:A3)"},
                {"row_id": row_2["id"], "column_id": column_c["id"], "value": "=SUM(A1:B2)"},
                {
                    "row_id": row_1["id"],
                    "column_id": column_d["id"],
                    "value": "=SUM(A1:A3)+AVERAGE(B1:B2)+MIN(A1:B1)+MAX(A1:A3)+COUNT(A1:B2)",
                },
            ]
        },
    )
    assert response.status_code == 200

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    cell_map = {(cell["row_id"], cell["column_id"]): cell for cell in grid["cells"]}
    assert cell_map[(row_1["id"], column_c["id"])]["display_value"] == "6"
    assert cell_map[(row_2["id"], column_c["id"])]["display_value"] == "33"
    assert cell_map[(row_1["id"], column_d["id"])]["display_value"] == "29"


def test_formula_references_sheet_in_another_workspace(client: TestClient) -> None:
    source_workspace = client.post("/api/workspaces", json={"name": "Source Workspace"}).json()
    source_project = client.post(
        f"/api/workspaces/{source_workspace['id']}/projects",
        json={"name": "Product Data"},
    ).json()
    target_workspace = client.post("/api/workspaces", json={"name": "Target Workspace"}).json()
    target_project = client.post(
        f"/api/workspaces/{target_workspace['id']}/projects",
        json={"name": "Rollup"},
    ).json()
    source_sheet = client.post(
        "/api/sheets",
        json={"name": "Product", "project_id": source_project["id"]},
    ).json()
    target_sheet = client.post(
        "/api/sheets",
        json={"name": "Summary", "project_id": target_project["id"]},
    ).json()

    source_grid = client.get(f"/api/sheets/{source_sheet['id']}/grid").json()
    source_row_1, source_row_2 = source_grid["rows"][:2]
    source_column_a = source_grid["columns"][0]
    response = client.post(
        f"/api/sheets/{source_sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": source_row_1["id"], "column_id": source_column_a["id"], "value": "12"},
                {"row_id": source_row_2["id"], "column_id": source_column_a["id"], "value": "8"},
            ]
        },
    )
    assert response.status_code == 200

    target_grid = client.get(f"/api/sheets/{target_sheet['id']}/grid").json()
    target_row = target_grid["rows"][0]
    target_column = target_grid["columns"][0]
    response = client.post(
        f"/api/sheets/{target_sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": target_row["id"],
                    "column_id": target_column["id"],
                    "value": "=SUM('Source Workspace/Product Data/Product'!A1:A2)",
                }
            ]
        },
    )
    assert response.status_code == 200
    assert response.json()["cells"][0]["display_value"] == "20"

    update_response = client.post(
        f"/api/sheets/{source_sheet['id']}/cells/batch",
        json={"edits": [{"row_id": source_row_2["id"], "column_id": source_column_a["id"], "value": "10"}]},
    )
    assert update_response.status_code == 200

    target_grid = client.get(f"/api/sheets/{target_sheet['id']}/grid").json()
    cell_map = {(cell["row_id"], cell["column_id"]): cell for cell in target_grid["cells"]}
    assert cell_map[(target_row["id"], target_column["id"])]["display_value"] == "22"


def test_formula_supports_absolute_and_mixed_references(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Absolute Formula"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row_1, row_2 = grid["rows"][:2]
    column_a, column_b, column_c, column_d = grid["columns"][:4]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row_1["id"], "column_id": column_a["id"], "value": "4"},
                {"row_id": row_1["id"], "column_id": column_b["id"], "value": "6"},
                {"row_id": row_2["id"], "column_id": column_a["id"], "value": "8"},
                {"row_id": row_2["id"], "column_id": column_b["id"], "value": "10"},
                {"row_id": row_1["id"], "column_id": column_c["id"], "value": "=$A$1+B$1+$A2"},
                {"row_id": row_1["id"], "column_id": column_d["id"], "value": "=SUM($A$1:B$2)"},
            ]
        },
    )
    assert response.status_code == 200

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    cell_map = {(cell["row_id"], cell["column_id"]): cell for cell in grid["cells"]}
    assert cell_map[(row_1["id"], column_c["id"])]["display_value"] == "18"
    assert cell_map[(row_1["id"], column_d["id"])]["display_value"] == "28"


def test_formula_supports_text_and_date_time_functions(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Text Date Formula"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row_1, row_2, row_3 = grid["rows"][:3]
    column_a, column_b, column_c, column_d = grid["columns"][:4]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row_1["id"], "column_id": column_a["id"], "value": "North"},
                {"row_id": row_1["id"], "column_id": column_b["id"], "value": "Star"},
                {"row_id": row_1["id"], "column_id": column_c["id"], "value": '=CONCAT(A1,"-",B1)'},
                {"row_id": row_1["id"], "column_id": column_d["id"], "value": '=DATEFORMAT(TODAY(),"MM/DD/YYYY")'},
                {"row_id": row_2["id"], "column_id": column_a["id"], "value": "=CURRENTTIME()"},
                {"row_id": row_2["id"], "column_id": column_b["id"], "value": "=NOW()"},
                {
                    "row_id": row_2["id"],
                    "column_id": column_c["id"],
                    "value": "=YEAR(DATE(2026,6,17))+MONTH(DATE(2026,6,17))+DAY(DATE(2026,6,17))",
                },
                {
                    "row_id": row_2["id"],
                    "column_id": column_d["id"],
                    "value": "=HOUR(TIME(13,14,15))+MINUTE(TIME(13,14,15))+SECOND(TIME(13,14,15))",
                },
                {
                    "row_id": row_3["id"],
                    "column_id": column_a["id"],
                    "value": '=DATEFORMAT(DATE(2025,6,1),"MMM/YY")',
                },
            ]
        },
    )
    assert response.status_code == 200

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    cell_map = {(cell["row_id"], cell["column_id"]): cell for cell in grid["cells"]}
    assert cell_map[(row_1["id"], column_c["id"])]["display_value"] == "North-Star"
    assert cell_map[(row_1["id"], column_d["id"])]["display_value"] == date.today().strftime("%m/%d/%Y")
    assert len(cell_map[(row_2["id"], column_a["id"])]["display_value"].split(":")) == 3
    assert date.today().isoformat() in cell_map[(row_2["id"], column_b["id"])]["display_value"]
    assert cell_map[(row_2["id"], column_c["id"])]["display_value"] == "2049"
    assert cell_map[(row_2["id"], column_d["id"])]["display_value"] == "42"
    assert cell_map[(row_3["id"], column_a["id"])]["display_value"] == "Jun/25"


def test_formula_supports_if_comparisons_rounding_and_text_helpers(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Formula Helpers"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row_1, row_2 = grid["rows"][:2]
    column_a, column_b, column_c, column_d = grid["columns"][:4]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row_1["id"], "column_id": column_a["id"], "value": "10"},
                {"row_id": row_1["id"], "column_id": column_b["id"], "value": "2.346"},
                {"row_id": row_1["id"], "column_id": column_c["id"], "value": '=IF(A1=10,"Exact","Other")'},
                {"row_id": row_1["id"], "column_id": column_d["id"], "value": "=ROUND(B1,2)"},
                {"row_id": row_2["id"], "column_id": column_a["id"], "value": '=IF(AND(A1>=10,B1<3),"Yes","No")'},
                {"row_id": row_2["id"], "column_id": column_b["id"], "value": '=IF(A1<>9,"Different","Same")'},
                {"row_id": row_2["id"], "column_id": column_c["id"], "value": '=ABS(-5)+LEN(TRIM("  hi  "))'},
                {
                    "row_id": row_2["id"],
                    "column_id": column_d["id"],
                    "value": '=CONCAT(UPPER("north"),"-",LOWER("STAR"),"-",IF(NOT(FALSE),"ok","bad"))',
                },
            ]
        },
    )
    assert response.status_code == 200

    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    cell_map = {(cell["row_id"], cell["column_id"]): cell for cell in grid["cells"]}
    assert cell_map[(row_1["id"], column_c["id"])]["display_value"] == "Exact"
    assert cell_map[(row_1["id"], column_d["id"])]["display_value"] == "2.35"
    assert cell_map[(row_2["id"], column_a["id"])]["display_value"] == "Yes"
    assert cell_map[(row_2["id"], column_b["id"])]["display_value"] == "Different"
    assert cell_map[(row_2["id"], column_c["id"])]["display_value"] == "7"
    assert cell_map[(row_2["id"], column_d["id"])]["display_value"] == "NORTH-star-ok"


def test_typed_cell_validation(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Validation"}).json()
    due_date = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Due Date", "type": "date"},
    ).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": due_date["id"], "value": "not-date"}]},
    )
    assert response.status_code == 422


def test_date_column_accepts_month_name_and_year(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Month Year Date"}).json()
    date_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Reporting Month", "type": "date"},
    ).json()
    rows = client.get(f"/api/sheets/{sheet['id']}/grid").json()["rows"][:2]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": rows[0]["id"], "column_id": date_column["id"], "value": "Jun/25"},
                {"row_id": rows[1]["id"], "column_id": date_column["id"], "value": "Sept/25"},
            ]
        },
    )

    assert response.status_code == 200
    values = {cell["row_id"]: cell["value"] for cell in response.json()["cells"]}
    assert values[rows[0]["id"]] == "2025-06-01"
    assert values[rows[1]["id"]] == "2025-09-01"


def test_typed_cells_normalize_common_spreadsheet_paste_values(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Paste Types"}).json()
    number_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Count", "type": "number"},
    ).json()
    date_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Due", "type": "date"},
    ).json()
    datetime_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Meeting", "type": "datetime"},
    ).json()
    checkbox_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Ready", "type": "checkbox"},
    ).json()
    select_column = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Status", "type": "single-select", "options": {"choices": ["Open", "Closed"]}},
    ).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": row["id"], "column_id": number_column["id"], "value": "42.0"},
                {"row_id": row["id"], "column_id": date_column["id"], "value": "06/08/2026"},
                {"row_id": row["id"], "column_id": datetime_column["id"], "value": "06/08/2026 3:45 PM"},
                {"row_id": row["id"], "column_id": checkbox_column["id"], "value": " YES "},
                {"row_id": row["id"], "column_id": select_column["id"], "value": " Open "},
            ]
        },
    )

    assert response.status_code == 200
    cells = {cell["column_id"]: cell for cell in response.json()["cells"]}
    assert cells[number_column["id"]]["value"] == 42
    assert cells[date_column["id"]]["value"] == "2026-06-08"
    assert cells[datetime_column["id"]]["value"] == "2026-06-08T15:45:00"
    assert cells[checkbox_column["id"]]["value"] is True
    assert cells[select_column["id"]]["value"] == "Open"

    invalid_number = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": number_column["id"], "value": "42.5"}]},
    )
    assert invalid_number.status_code == 422


def test_column_type_update_supports_currency_and_email(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Types"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]

    updated = client.patch(
        f"/api/sheets/{sheet['id']}/columns/{column['id']}",
        json={"type": "currency"},
    )
    assert updated.status_code == 200
    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "123.4"}]},
    )
    assert response.status_code == 200
    assert response.json()["cells"][0]["display_value"] == "$123.40"

    updated = client.patch(
        f"/api/sheets/{sheet['id']}/columns/{column['id']}",
        json={"type": "email"},
    )
    assert updated.status_code == 200
    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "not-email"}]},
    )
    assert response.status_code == 422


def test_column_list_choices_are_saved_and_validated(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Choice Types"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    row = grid["rows"][0]
    column = grid["columns"][0]

    updated = client.patch(
        f"/api/sheets/{sheet['id']}/columns/{column['id']}",
        json={"type": "list", "options": {"choices": ["Open", "Closed"]}},
    )
    assert updated.status_code == 200
    assert updated.json()["options"]["choices"] == ["Open", "Closed"]

    valid = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Open"}]},
    )
    assert valid.status_code == 200
    assert valid.json()["cells"][0]["display_value"] == "Open"

    invalid = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={"edits": [{"row_id": row["id"], "column_id": column["id"], "value": "Blocked"}]},
    )
    assert invalid.status_code == 422


def test_saved_view_round_trip(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Views"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    column = grid["columns"][0]
    hidden_column = grid["columns"][1]

    response = client.post(
        f"/api/sheets/{sheet['id']}/views",
        json={
            "name": "Open Items",
            "filters": [
                {"column": "all", "operator": "contains", "value": "open"},
                {"column_id": column["id"], "operator": "contains", "value": "alpha"},
            ],
            "sorts": [{"column_id": column["id"], "direction": "desc"}],
            "hidden_columns": [hidden_column["id"]],
        },
    )
    assert response.status_code == 201
    view = response.json()
    assert view["name"] == "Open Items"

    updated_grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert updated_grid["views"][0]["filters"][0]["value"] == "open"
    assert updated_grid["views"][0]["filters"][1]["column_id"] == column["id"]
    assert updated_grid["views"][0]["sorts"][0]["column_id"] == column["id"]
    assert updated_grid["views"][0]["sorts"][0]["direction"] == "desc"
    assert updated_grid["views"][0]["hidden_columns"] == [hidden_column["id"]]


def test_workspace_project_scope_and_sheet_move(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Scoped Sheet"}).json()
    assert sheet["project_id"]

    workspaces = client.get("/api/workspaces")
    assert workspaces.status_code == 200
    default_scope = workspaces.json()[0]
    assert default_scope["projects"][0]["id"] == sheet["project_id"]

    workspace = client.post("/api/workspaces", json={"name": "Sales"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Q3 Forecast"},
    ).json()

    renamed_workspace = client.patch(
        f"/api/workspaces/{workspace['id']}",
        json={"name": "Revenue Operations"},
    )
    assert renamed_workspace.status_code == 200
    assert renamed_workspace.json()["name"] == "Revenue Operations"

    renamed_project = client.patch(
        f"/api/workspaces/{workspace['id']}/projects/{project['id']}",
        json={"name": "FY26 Forecast"},
    )
    assert renamed_project.status_code == 200
    assert renamed_project.json()["name"] == "FY26 Forecast"

    moved = client.patch(f"/api/sheets/{sheet['id']}", json={"project_id": project["id"]})
    assert moved.status_code == 200
    assert moved.json()["project_id"] == project["id"]

    sheets = client.get("/api/sheets").json()
    assert next(candidate for candidate in sheets if candidate["id"] == sheet["id"])["project_id"] == project["id"]


def test_delete_project_removes_project_and_sheets(client: TestClient) -> None:
    workspace = client.post("/api/workspaces", json={"name": "Delete Project Workspace"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Temporary Project"},
    ).json()
    sheet = client.post("/api/sheets", json={"name": "Temporary Sheet", "project_id": project["id"]}).json()

    response = client.delete(f"/api/workspaces/{workspace['id']}/projects/{project['id']}")

    assert response.status_code == 204
    assert client.get(f"/api/sheets/{sheet['id']}").status_code == 404
    assert all(candidate["id"] != sheet["id"] for candidate in client.get("/api/sheets").json())
    workspaces = client.get("/api/workspaces").json()
    deleted_workspace = next(candidate for candidate in workspaces if candidate["id"] == workspace["id"])
    assert all(candidate["id"] != project["id"] for candidate in deleted_workspace["projects"])


def test_delete_workspace_removes_workspace_projects_and_sheets(client: TestClient) -> None:
    workspace = client.post("/api/workspaces", json={"name": "Delete Workspace"}).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Nested Project"},
    ).json()
    sheet = client.post("/api/sheets", json={"name": "Nested Sheet", "project_id": project["id"]}).json()

    response = client.delete(f"/api/workspaces/{workspace['id']}")

    assert response.status_code == 204
    assert client.get(f"/api/sheets/{sheet['id']}").status_code == 404
    assert all(candidate["id"] != sheet["id"] for candidate in client.get("/api/sheets").json())
    assert all(candidate["id"] != workspace["id"] for candidate in client.get("/api/workspaces").json())


def test_tenant_isolation(client: TestClient) -> None:
    sheet = client.post(
        "/api/sheets",
        json={"name": "Tenant A"},
        headers={"X-SmartPage-Tenant": "tenant-a"},
    ).json()

    response = client.get(
        f"/api/sheets/{sheet['id']}/grid",
        headers={"X-SmartPage-Tenant": "tenant-b"},
    )
    assert response.status_code == 404
