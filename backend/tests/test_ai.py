import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.routes.ai as ai_routes
from app.config import Settings
from app.schemas import AIAgentResponse, AIFormulaResponse
from app.services.ai import normalize_agent_response, validate_formula_references
from app.services import ai as ai_service


class DisabledAISettings:
    ai_configured = False


def test_ai_formula_returns_not_configured_when_disabled(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "AI disabled"}).json()
    monkeypatch.setattr(ai_routes, "get_settings", lambda: DisabledAISettings())

    response = client.post(
        "/api/ai/formula",
        json={"sheet_id": sheet["id"], "instruction": "sum A1 through A10"},
    )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "not_configured"


def test_ai_base_url_uses_chat_completions_style() -> None:
    settings = Settings(
        smartpage_ai_enabled=True,
        openai_api_key="token",
        smartpage_ai_base_url="https://your-workspace.cloud.databricks.com/serving-endpoints",
        smartpage_ai_api_style="auto",
    )

    assert settings.ai_configured is True
    assert settings.ai_uses_chat_completions is True


def test_ai_status_reports_configured_databricks_model(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    settings = Settings(
        smartpage_ai_enabled=True,
        openai_api_key="token",
        smartpage_ai_model="databricks-claude-opus-4-8",
        smartpage_ai_base_url="https://your-workspace.cloud.databricks.com/serving-endpoints",
        smartpage_ai_api_style="chat_completions",
    )
    monkeypatch.setattr(ai_routes, "get_settings", lambda: settings)

    response = client.get("/api/ai/status")

    assert response.status_code == 200
    payload = response.json()
    assert payload["enabled"] is True
    assert payload["configured"] is True
    assert payload["model"] == "databricks-claude-opus-4-8"
    assert payload["provider"] == "Databricks serving endpoint"
    assert payload["api_style"] == "chat_completions"


def test_ai_formula_endpoint_returns_generated_formula(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "AI formula"}).json()

    def fake_generate_formula(*args, **kwargs) -> AIFormulaResponse:
        return AIFormulaResponse(formula="=SUM(A1:A10)", explanation="Adds A1 through A10.", confidence=0.92)

    monkeypatch.setattr(ai_routes, "generate_formula", fake_generate_formula)

    response = client.post(
        "/api/ai/formula",
        json={"sheet_id": sheet["id"], "instruction": "sum A1 through A10"},
    )

    assert response.status_code == 200
    assert response.json()["formula"] == "=SUM(A1:A10)"


def test_ai_formula_endpoint_can_return_calculated_value(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "AI calculation"}).json()

    def fake_generate_formula(*args, **kwargs) -> AIFormulaResponse:
        return AIFormulaResponse(
            mode="value",
            value="42.5",
            explanation="Calculated from the selected values.",
            confidence=0.86,
        )

    monkeypatch.setattr(ai_routes, "generate_formula", fake_generate_formula)

    response = client.post(
        "/api/ai/formula",
        json={
            "sheet_id": sheet["id"],
            "instruction": "calculate a weighted score that does not exist as a formula",
            "selected_values": [["10", "20", "30"]],
        },
    )

    assert response.status_code == 200
    assert response.json()["mode"] == "value"
    assert response.json()["value"] == "42.5"
    assert response.json()["formula"] == ""


def test_generate_formula_accepts_ai_calculation_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        ai_service,
        "_responses_json",
        lambda *args, **kwargs: {
            "mode": "value",
            "formula": None,
            "value": 17.25,
            "explanation": "Calculated because the requested metric is not a supported formula.",
            "confidence": 0.8,
            "warnings": [],
        },
    )

    response = ai_service.generate_formula(
        Settings(smartpage_ai_enabled=True, openai_api_key="token"),
        {"instruction": "calculate custom score", "selected_values": [["12", "5.25"]]},
        column_count=4,
        row_count=20,
    )

    assert response.mode == "value"
    assert response.value == 17.25
    assert response.formula == ""


def test_formula_validation_rejects_unsupported_function() -> None:
    with pytest.raises(HTTPException) as exc:
        validate_formula_references("=VLOOKUP(A1,A1:B10,2)", column_count=4, row_count=25)

    assert exc.value.status_code == 422
    assert "Unsupported formula function" in str(exc.value.detail)


def test_formula_validation_rejects_references_outside_sheet() -> None:
    with pytest.raises(HTTPException) as exc:
        validate_formula_references("=SUM(A1:Z99)", column_count=4, row_count=25)

    assert exc.value.status_code == 422
    assert "outside this sheet" in str(exc.value.detail)


def test_agent_normalization_requires_confirmation_for_destructive_actions() -> None:
    response = normalize_agent_response(
        {
            "message": "This needs confirmation.",
            "confirmation_required": False,
            "warnings": [],
            "actions": [
                {
                    "type": "delete_rows",
                    "range": "1:25",
                    "target_range": None,
                    "text": None,
                    "values": None,
                    "row_offset": None,
                    "column_offset": None,
                    "column_id": None,
                    "column_name": None,
                    "operator": None,
                    "value": None,
                    "sort_direction": None,
                    "format": None,
                    "formula": None,
                    "count": None,
                    "requires_confirmation": False,
                    "reason": "Deletes rows.",
                }
            ],
        },
        column_count=4,
        row_count=25,
    )

    assert response.confirmation_required is True
    assert response.actions[0].type == "confirmation_required"
    assert response.actions[0].requires_confirmation is True


def test_ai_agent_endpoint_returns_safe_action_plan(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sheet = client.post("/api/sheets", json={"name": "AI agent"}).json()

    def fake_generate_agent_plan(*args, **kwargs) -> AIAgentResponse:
        return AIAgentResponse(
            message="Bolded selection.",
            actions=[{"type": "set_formatting", "format": {"bold": True}}],
            confirmation_required=False,
        )

    monkeypatch.setattr(ai_routes, "generate_agent_plan", fake_generate_agent_plan)

    response = client.post(
        "/api/ai/agent",
        json={"sheet_id": sheet["id"], "instruction": "bold selected cells"},
    )

    assert response.status_code == 200
    assert response.json()["actions"][0]["type"] == "set_formatting"
