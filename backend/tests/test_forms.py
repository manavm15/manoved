from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.models import CellValue, FormField, FormSubmission, SheetColumn, SheetRow
from app.routes.forms import _form_history_cutoff, _format_backend_timestamp


def test_form_history_cutoff_uses_configured_lookback_days() -> None:
    assert _form_history_cutoff(30, datetime(2026, 8, 11, 14, 30, tzinfo=timezone.utc)) == datetime(
        2026, 7, 12, 14, 30, tzinfo=timezone.utc
    )
    assert _form_history_cutoff(30, datetime(2026, 1, 5, 8, 0, tzinfo=timezone.utc)) == datetime(
        2025, 12, 6, 8, tzinfo=timezone.utc
    )


def test_backend_timestamp_uses_cet_and_cest() -> None:
    assert _format_backend_timestamp(datetime(2026, 1, 11, 9, tzinfo=timezone.utc)) == (
        "2026-01-11 10:00:00 CET"
    )
    assert _format_backend_timestamp(datetime(2026, 8, 11, 9, tzinfo=timezone.utc)) == (
        "2026-08-11 11:00:00 CEST"
    )


def test_form_builder_publishes_and_submits_to_sheet(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Intake"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    name_column, status_column = grid["columns"][:2]
    client.patch(
        f"/api/sheets/{sheet['id']}/columns/{status_column['id']}",
        json={"type": "list", "options": {"choices": ["New", "Approved"]}},
    )

    created = client.post(
        f"/api/sheets/{sheet['id']}/forms",
        json={"name": "Product request", "description": "Submit a request"},
    )
    assert created.status_code == 201
    form = created.json()
    assert len(form["fields"]) == len(grid["columns"])

    updated = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "confirmation_message": "Request received.",
            "fields": [
                {
                    "column_id": name_column["id"],
                    "label": "Product name",
                    "position": 0,
                    "required": True,
                },
                {
                    "column_id": status_column["id"],
                    "label": "Status",
                    "position": 1,
                    "required": False,
                    "control_type": "typeahead",
                    "choices": ["New", "Approved", "New"],
                },
            ],
        },
    )
    assert updated.status_code == 200
    published = updated.json()
    assert published["is_published"] is True
    assert published["fields"][0]["column_name"] == "Product name"
    assert published["fields"][1]["column_name"] == "Status"
    assert published["fields"][1]["column_options"]["choices"] == ["New", "Approved"]
    assert published["fields"][1]["control_type"] == "typeahead"
    assert published["fields"][1]["choices"] == ["New", "Approved"]
    field_ids = {field["column_id"]: field["id"] for field in published["fields"]}

    saved_again = client.patch(
        f"/api/forms/{form['id']}",
        json={"fields": published["fields"]},
    )
    assert saved_again.status_code == 200
    assert {field["column_id"]: field["id"] for field in saved_again.json()["fields"]} == field_ids

    public_form = client.get(f"/api/forms/public/{published['public_token']}")
    assert public_form.status_code == 200
    submission = client.post(
        f"/api/forms/public/{published['public_token']}/submissions",
        json={
            "values": {
                name_column["id"]: "Widget",
                status_column["id"]: "New",
            },
            "submitted_by_email": "respondent@example.com",
        },
    )
    assert submission.status_code == 201
    assert submission.json()["confirmation_message"] == "Request received."

    refreshed = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert [column["name"] for column in refreshed["columns"][:2]] == ["Product name", "Status"]
    submitted_row_id = submission.json()["row_id"]
    assert submitted_row_id == grid["rows"][0]["id"]
    assert len(refreshed["rows"]) == len(grid["rows"])
    cell_values = {
        cell["column_id"]: cell["value"]
        for cell in refreshed["cells"]
        if cell["row_id"] == submitted_row_id
    }
    system_columns = {
        column["options"].get("smartpage_system"): column
        for column in refreshed["columns"]
        if column["options"].get("smartpage_system")
    }
    assert cell_values[name_column["id"]] == "Widget"
    assert cell_values[status_column["id"]] == ["New"]
    assert cell_values[system_columns["submitted_by"]["id"]] == "local.user@smartpage.dev"
    assert "Created by local.user@smartpage.dev" in cell_values[system_columns["form_changes"]["id"]]
    assert "form_inserted_at" not in system_columns
    assert "form_updated_at" not in system_columns
    assert submission.json()["submitted_by_email"] == "local.user@smartpage.dev"

    forms = client.get(f"/api/sheets/{sheet['id']}/forms").json()
    assert forms[0]["submission_count"] == 1


def test_form_field_names_must_be_unique_when_renaming_columns(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Duplicate labels"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    form = client.post(f"/api/sheets/{sheet['id']}/forms", json={"name": "Intake"}).json()

    response = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "fields": [
                {
                    "column_id": grid["columns"][0]["id"],
                    "label": "Same name",
                    "position": 0,
                },
                {
                    "column_id": grid["columns"][1]["id"],
                    "label": "Same name",
                    "position": 1,
                },
            ]
        },
    )

    assert response.status_code == 422
    assert "must be unique" in response.json()["detail"]


def test_form_creates_columns_and_manual_columns_are_available_to_existing_forms(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Flexible intake"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    first_column = grid["columns"][0]
    primary_form = client.post(
        f"/api/sheets/{sheet['id']}/forms",
        json={"name": "Primary intake"},
    ).json()
    secondary_form = client.post(
        f"/api/sheets/{sheet['id']}/forms",
        json={"name": "Secondary intake"},
    ).json()

    saved = client.patch(
        f"/api/forms/{primary_form['id']}",
        json={
            "fields": [
                {
                    "column_id": first_column["id"],
                    "label": first_column["name"],
                    "position": 0,
                },
                {
                    "column_id": None,
                    "new_column_type": "currency",
                    "label": "Approved budget",
                    "position": 1,
                    "required": True,
                },
            ]
        },
    )
    assert saved.status_code == 200
    budget_field = next(field for field in saved.json()["fields"] if field["label"] == "Approved budget")
    assert budget_field["column_id"]
    assert budget_field["column_type"] == "currency"
    assert budget_field["hidden"] is False

    refreshed_grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    budget_column = next(column for column in refreshed_grid["columns"] if column["name"] == "Approved budget")
    assert budget_column["id"] == budget_field["column_id"]
    assert budget_column["type"] == "currency"

    secondary = client.get(f"/api/forms/{secondary_form['id']}").json()
    secondary_budget = next(field for field in secondary["fields"] if field["column_id"] == budget_column["id"])
    assert secondary_budget["hidden"] is True

    manual_column_response = client.post(
        f"/api/sheets/{sheet['id']}/columns",
        json={"name": "Internal notes", "type": "text"},
    )
    assert manual_column_response.status_code == 201
    manual_column = manual_column_response.json()

    primary = client.get(f"/api/forms/{primary_form['id']}").json()
    manual_field = next(field for field in primary["fields"] if field["column_id"] == manual_column["id"])
    assert manual_field["hidden"] is True

    fields_to_save = []
    for position, field in enumerate(primary["fields"]):
        fields_to_save.append(
            {
                "column_id": field["column_id"],
                "label": field["label"],
                "help_text": field["help_text"],
                "placeholder": field["placeholder"],
                "position": position,
                "required": field["required"],
                "hidden": False if field["column_id"] == manual_column["id"] else field["hidden"],
                "control_type": field["control_type"],
                "date_format": field["date_format"],
                "choices": field["choices"],
                "choice_source_sheet_id": field["choice_source_sheet_id"],
                "choice_source_column_id": field["choice_source_column_id"],
            }
        )
    shown = client.patch(f"/api/forms/{primary_form['id']}", json={"fields": fields_to_save})
    assert shown.status_code == 200
    shown_manual_field = next(
        field for field in shown.json()["fields"] if field["column_id"] == manual_column["id"]
    )
    assert shown_manual_field["hidden"] is False
    assert sum(column["id"] == manual_column["id"] for column in client.get(f"/api/sheets/{sheet['id']}/grid").json()["columns"]) == 1


def test_form_required_fields_and_unpublished_forms(client: TestClient) -> None:
    sheet = client.post("/api/sheets", json={"name": "Restricted Form"}).json()
    column = client.get(f"/api/sheets/{sheet['id']}/grid").json()["columns"][0]
    form = client.post(f"/api/sheets/{sheet['id']}/forms", json={"name": "Draft"}).json()

    assert client.get(f"/api/forms/public/{form['public_token']}").status_code == 404
    published = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "history_edit_enabled": True,
            "history_edit_window_days": 30,
            "fields": [
                {
                    "column_id": column["id"],
                    "label": "Required answer",
                    "position": 0,
                    "required": True,
                }
            ],
        },
    ).json()
    assert published["history_edit_enabled"] is True
    assert published["history_edit_window_days"] == 30

    missing = client.post(
        f"/api/forms/public/{published['public_token']}/submissions",
        json={"values": {}},
    )
    assert missing.status_code == 422
    assert missing.json()["detail"] == "Required answer is required."

    assert client.delete(f"/api/forms/{form['id']}").status_code == 204
    assert client.get(f"/api/forms/public/{published['public_token']}").status_code == 404


def test_form_dropdown_can_use_live_values_from_another_sheet(client: TestClient) -> None:
    source_sheet = client.post("/api/sheets", json={"name": "Product catalog"}).json()
    source_grid = client.get(f"/api/sheets/{source_sheet['id']}/grid").json()
    sku_column = source_grid["columns"][0]
    source_rows = source_grid["rows"][:4]
    response = client.post(
        f"/api/sheets/{source_sheet['id']}/cells/batch",
        json={
            "edits": [
                {"row_id": source_rows[0]["id"], "column_id": sku_column["id"], "value": "SKU-100"},
                {"row_id": source_rows[1]["id"], "column_id": sku_column["id"], "value": "SKU-200"},
                {"row_id": source_rows[2]["id"], "column_id": sku_column["id"], "value": "SKU-100"},
                {"row_id": source_rows[3]["id"], "column_id": sku_column["id"], "value": ""},
            ]
        },
    )
    assert response.status_code == 200

    target_sheet = client.post("/api/sheets", json={"name": "Product intake"}).json()
    target_grid = client.get(f"/api/sheets/{target_sheet['id']}/grid").json()
    target_column = target_grid["columns"][0]
    form = client.post(
        f"/api/sheets/{target_sheet['id']}/forms",
        json={"name": "Select a product"},
    ).json()
    updated = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "fields": [
                {
                    "column_id": target_column["id"],
                    "label": "SKU",
                    "position": 0,
                    "required": True,
                    "control_type": "typeahead",
                    "choice_source_sheet_id": source_sheet["id"],
                    "choice_source_column_id": sku_column["id"],
                }
            ],
        },
    )
    assert updated.status_code == 200
    field = updated.json()["fields"][0]
    assert field["choices"] == ["SKU-100", "SKU-200"]
    assert field["choice_source_sheet_name"] == "Product catalog"
    assert field["choice_source_column_name"] == sku_column["name"]
    assert field["choice_source_count"] == 2

    columns = client.get(f"/api/sheets/{source_sheet['id']}/form-source-columns")
    assert columns.status_code == 200
    assert columns.json()[0]["id"] == sku_column["id"]

    accepted = client.post(
        f"/api/forms/public/{updated.json()['public_token']}/submissions",
        json={"values": {target_column["id"]: "SKU-200"}},
    )
    assert accepted.status_code == 201
    rejected = client.post(
        f"/api/forms/public/{updated.json()['public_token']}/submissions",
        json={"values": {target_column["id"]: "SKU-999"}},
    )
    assert rejected.status_code == 422
    assert "available options" in rejected.json()["detail"]


def test_formatted_date_and_submitter_can_edit_original_response(client: TestClient, db_session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Monthly comments"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    month_column, comment_column = grid["columns"][:2]
    client.patch(
        f"/api/sheets/{sheet['id']}/columns/{month_column['id']}",
        json={"type": "date"},
    ).raise_for_status()
    form = client.post(f"/api/sheets/{sheet['id']}/forms", json={"name": "Monthly update"}).json()
    form = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "history_edit_enabled": True,
            "history_edit_window_days": 45,
            "fields": [
                {
                    "column_id": month_column["id"],
                    "label": "Reporting month",
                    "position": 0,
                    "required": True,
                    "control_type": "date-text",
                    "date_format": "MM/YY",
                },
                {
                    "column_id": comment_column["id"],
                    "label": "Comment",
                    "position": 1,
                    "required": True,
                },
            ],
        },
    ).json()
    user_headers = {"X-SmartPage-User": "jane.doe@example.com"}
    submission_response = client.post(
        f"/api/forms/public/{form['public_token']}/submissions",
        headers=user_headers,
        json={
            "values": {
                month_column["id"]: "06/25",
                comment_column["id"]: "Original comment",
            },
            "submitted_by_email": "spoofed@example.com",
        },
    )
    assert submission_response.status_code == 201
    submission = submission_response.json()
    assert submission["submitted_by_email"] == "jane.doe@example.com"
    assert submission["values"][month_column["id"]] == "06/25"

    original_submission = db_session.get(FormSubmission, submission["id"])
    assert original_submission is not None
    db_session.delete(original_submission)
    db_session.commit()

    history = client.get(
        f"/api/forms/public/{form['public_token']}/submissions/mine",
        headers=user_headers,
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["row_id"] == submission["row_id"]
    assert history.json()[0]["id"] != submission["id"]
    submission = history.json()[0]
    other_history = client.get(
        f"/api/forms/public/{form['public_token']}/submissions/mine",
        headers={"X-SmartPage-User": "another.user@example.com"},
    )
    assert other_history.status_code == 200
    assert other_history.json() == []

    corrected_response = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers=user_headers,
        json={
            "values": {
                month_column["id"]: "07/25",
                comment_column["id"]: "Corrected comment",
            }
        },
    )
    assert corrected_response.status_code == 200
    corrected = corrected_response.json()
    assert corrected["row_id"] == submission["row_id"]
    assert corrected["values"][month_column["id"]] == "07/25"
    assert corrected["values"][comment_column["id"]] == "Corrected comment"

    forbidden = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers={"X-SmartPage-User": "another.user@example.com"},
        json={"values": corrected["values"]},
    )
    assert forbidden.status_code == 403

    refreshed = client.get(f"/api/sheets/{sheet['id']}/grid", headers=user_headers).json()
    submitted_cells = {
        cell["column_id"]: cell
        for cell in refreshed["cells"]
        if cell["row_id"] == submission["row_id"]
    }
    system_columns = {
        column["options"].get("smartpage_system"): column
        for column in refreshed["columns"]
        if column["options"].get("smartpage_system")
    }
    assert submitted_cells[month_column["id"]]["value"] == "2025-07-01"
    assert submitted_cells[month_column["id"]]["display_value"] == "07/25"
    assert submitted_cells[comment_column["id"]]["value"] == "Corrected comment"
    assert submitted_cells[system_columns["submitted_by"]["id"]]["value"] == "jane.doe@example.com"
    changes = submitted_cells[system_columns["form_changes"]["id"]]["value"]
    assert "Comment: Original comment -> Corrected comment" in changes
    assert "Reporting month: 06/25 -> 07/25" in changes
    assert "form_inserted_at" not in system_columns
    assert "form_updated_at" not in system_columns
    assert datetime.fromisoformat(corrected["updated_at"]) >= datetime.fromisoformat(corrected["created_at"])

    short_month = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers=user_headers,
        json={
            "values": {
                month_column["id"]: "7/25",
                comment_column["id"]: "Still corrected",
            }
        },
    )
    assert short_month.status_code == 422
    assert short_month.json()["detail"] == "Enter the date exactly as MM/YY."

    invalid_date = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers=user_headers,
        json={
            "values": {
                month_column["id"]: "July 2025",
                comment_column["id"]: "Still corrected",
            }
        },
    )
    assert invalid_date.status_code == 422
    assert invalid_date.json()["detail"] == "Enter the date exactly as MM/YY."


    stored_submission = db_session.get(FormSubmission, submission["id"])
    assert stored_submission is not None
    expired_at = datetime.now(timezone.utc) - timedelta(days=70)
    stored_submission.created_at = expired_at
    stored_row = db_session.get(SheetRow, submission["row_id"])
    assert stored_row is not None
    stored_row.created_at = expired_at
    db_session.commit()

    expired_history = client.get(
        f"/api/forms/public/{form['public_token']}/submissions/mine",
        headers=user_headers,
    )
    assert expired_history.status_code == 200
    assert expired_history.json() == []
    expired_edit = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers=user_headers,
        json={"values": corrected["values"]},
    )
    assert expired_edit.status_code == 403
    assert expired_edit.json()["detail"] == "Responses can only be edited within 45 days of submission."

    disabled_form = client.patch(
        f"/api/forms/{form['id']}",
        json={"history_edit_enabled": False},
    )
    assert disabled_form.status_code == 200
    assert disabled_form.json()["history_edit_enabled"] is False

    disabled_history = client.get(
        f"/api/forms/public/{form['public_token']}/submissions/mine",
        headers=user_headers,
    )
    assert disabled_history.status_code == 403
    assert disabled_history.json()["detail"] == "Historical response editing is disabled for this form."
    disabled_edit = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        headers=user_headers,
        json={"values": corrected["values"]},
    )
    assert disabled_edit.status_code == 403
    assert disabled_edit.json()["detail"] == "Historical response editing is disabled for this form."
    disabled_submission = client.post(
        f"/api/forms/public/{form['public_token']}/submissions",
        headers=user_headers,
        json={
            "values": {
                month_column["id"]: "08/25",
                comment_column["id"]: "A new response is still allowed",
            }
        },
    )
    assert disabled_submission.status_code == 201


def test_edit_removes_legacy_form_timestamp_columns(client: TestClient, db_session) -> None:
    sheet = client.post("/api/sheets", json={"name": "Legacy timestamps"}).json()
    grid = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    comment_column = grid["columns"][0]
    form = client.post(f"/api/sheets/{sheet['id']}/forms", json={"name": "Comments"}).json()
    form = client.patch(
        f"/api/forms/{form['id']}",
        json={
            "is_published": True,
            "fields": [
                {
                    "column_id": comment_column["id"],
                    "label": "Comment",
                    "position": 0,
                    "required": True,
                }
            ],
        },
    ).json()
    submission = client.post(
        f"/api/forms/public/{form['public_token']}/submissions",
        json={"values": {comment_column["id"]: "Original"}},
    ).json()

    legacy_columns = [
        SheetColumn(
            sheet_id=sheet["id"],
            name="Inserted At",
            type="datetime",
            position=20,
            options={"smartpage_system": "form_inserted_at"},
        ),
        SheetColumn(
            sheet_id=sheet["id"],
            name="Updated At",
            type="datetime",
            position=21,
            options={"smartpage_system": "form_updated_at"},
        ),
    ]
    db_session.add_all(legacy_columns)
    db_session.flush()
    for position, column in enumerate(legacy_columns, start=20):
        db_session.add(
            FormField(
                form_id=form["id"],
                column_id=column.id,
                label=column.name,
                position=position,
            )
        )
        db_session.add(
            CellValue(
                sheet_id=sheet["id"],
                row_id=submission["row_id"],
                column_id=column.id,
                value="2026-08-12T10:00:00",
                display_value="2026-08-12T10:00:00",
            )
        )
    legacy_ids = {column.id for column in legacy_columns}
    db_session.commit()

    corrected = client.patch(
        f"/api/forms/public/{form['public_token']}/submissions/{submission['id']}",
        json={"values": {comment_column["id"]: "Corrected"}},
    )

    assert corrected.status_code == 200
    assert corrected.json()["values"][comment_column["id"]] == "Corrected"
    refreshed = client.get(f"/api/sheets/{sheet['id']}/grid").json()
    assert legacy_ids.isdisjoint({column["id"] for column in refreshed["columns"]})
    assert not {
        column["options"].get("smartpage_system")
        for column in refreshed["columns"]
    }.intersection({"form_inserted_at", "form_updated_at"})
    db_session.expire_all()
    assert all(db_session.get(SheetColumn, column_id) is None for column_id in legacy_ids)
