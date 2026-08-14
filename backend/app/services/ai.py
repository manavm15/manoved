import json
import re
from typing import Any

from fastapi import HTTPException, status

from app.config import Settings
from app.schemas import AIAgentAction, AIAgentResponse, AIFormulaResponse


SUPPORTED_FORMULA_FUNCTIONS = {
    "ABS",
    "AND",
    "AVERAGE",
    "AVG",
    "CONCAT",
    "CONCATENATE",
    "COUNT",
    "CURRENTDATE",
    "CURRENT_DATE",
    "CURRENTDATETIME",
    "CURRENT_DATETIME",
    "CURRENTTIME",
    "CURRENT_TIME",
    "DATE",
    "DATEFORMAT",
    "FALSE",
    "FORMATDATE",
    "HOUR",
    "IF",
    "LEN",
    "LOWER",
    "MAX",
    "MIN",
    "MINUTE",
    "MONTH",
    "NOT",
    "NOW",
    "OR",
    "ROUND",
    "SECOND",
    "SUM",
    "TIME",
    "TODAY",
    "TRIM",
    "TRUE",
    "UPPER",
    "YEAR",
}

SAFE_AGENT_ACTIONS = {
    "select_range",
    "copy_selection",
    "paste_values",
    "paste_clipboard",
    "fill_down",
    "fill_right",
    "set_formatting",
    "clear_formatting",
    "set_filter",
    "clear_filters",
    "set_sort",
    "insert_formula",
    "add_rows",
    "add_columns",
    "unsupported",
}

DESTRUCTIVE_AGENT_ACTIONS = {
    "delete_rows",
    "delete_columns",
    "clear_range",
    "change_column_type",
    "import_data",
    "export_data",
    "sync_sheet",
    "bulk_overwrite",
}

ALLOWED_AGENT_ACTIONS = SAFE_AGENT_ACTIONS | DESTRUCTIVE_AGENT_ACTIONS | {"confirmation_required"}
FILTER_OPERATORS = {
    "contains",
    "not_equal",
    "equals",
    "gt",
    "gte",
    "lt",
    "lte",
    "startswith",
    "endswith",
}

CELL_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])"
)
RANGE_REF_RE = re.compile(
    r"(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*):\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])"
)
FUNCTION_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")

FORMULA_RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "mode": {"type": "string", "enum": ["formula", "value"]},
        "formula": {"type": ["string", "null"]},
        "value": {"type": ["string", "number", "boolean", "null"]},
        "explanation": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["mode", "formula", "value", "explanation", "confidence", "warnings"],
}

AGENT_ACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "type": {"type": "string", "enum": sorted(ALLOWED_AGENT_ACTIONS)},
        "range": {"type": ["string", "null"]},
        "target_range": {"type": ["string", "null"]},
        "text": {"type": ["string", "null"]},
        "values": {
            "type": ["array", "null"],
            "items": {"type": "array", "items": {"type": "string"}},
        },
        "row_offset": {"type": ["integer", "null"]},
        "column_offset": {"type": ["integer", "null"]},
        "column_id": {"type": ["string", "null"]},
        "column_name": {"type": ["string", "null"]},
        "operator": {"type": ["string", "null"]},
        "value": {"type": ["string", "null"]},
        "sort_direction": {"type": ["string", "null"], "enum": ["asc", "desc", None]},
        "format": {
            "type": ["object", "null"],
            "additionalProperties": False,
            "properties": {
                "bold": {"type": ["boolean", "null"]},
                "italic": {"type": ["boolean", "null"]},
                "underline": {"type": ["boolean", "null"]},
                "wrapText": {"type": ["boolean", "null"]},
                "textColor": {"type": ["string", "null"]},
                "backgroundColor": {"type": ["string", "null"]},
                "horizontalAlign": {"type": ["string", "null"]},
            },
            "required": [
                "bold",
                "italic",
                "underline",
                "wrapText",
                "textColor",
                "backgroundColor",
                "horizontalAlign",
            ],
        },
        "formula": {"type": ["string", "null"]},
        "count": {"type": ["integer", "null"]},
        "requires_confirmation": {"type": "boolean"},
        "reason": {"type": ["string", "null"]},
    },
    "required": [
        "type",
        "range",
        "target_range",
        "text",
        "values",
        "row_offset",
        "column_offset",
        "column_id",
        "column_name",
        "operator",
        "value",
        "sort_direction",
        "format",
        "formula",
        "count",
        "requires_confirmation",
        "reason",
    ],
}

AGENT_RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "message": {"type": "string"},
        "actions": {"type": "array", "items": AGENT_ACTION_SCHEMA, "maxItems": 8},
        "confirmation_required": {"type": "boolean"},
        "warnings": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["message", "actions", "confirmation_required", "warnings"],
}


def ai_not_configured_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail={
            "code": "not_configured",
            "message": (
                "AI is not configured. Set SMARTPAGE_AI_ENABLED=true and OPENAI_API_KEY "
                "for the SmartPage backend."
            ),
        },
    )


def _ensure_configured(settings: Settings) -> None:
    if not settings.ai_configured:
        raise ai_not_configured_error()


def _column_label_to_index(label: str) -> int:
    value = 0
    for character in label.upper():
        code = ord(character)
        if code < 65 or code > 90:
            return -1
        value = value * 26 + code - 64
    return value - 1


def _strip_formula_strings(text: str) -> str:
    result: list[str] = []
    quote: str | None = None
    index = 0
    while index < len(text):
        character = text[index]
        if quote:
            if character == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
                result.append(character)
            else:
                result.append(" ")
            index += 1
            continue
        if character in {'"', "'"}:
            quote = character
            result.append(character)
        else:
            result.append(character)
        index += 1
    return "".join(result)


def validate_formula_references(formula: str, column_count: int, row_count: int) -> str:
    value = str(formula or "").strip()
    if not value.startswith("="):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="AI generated output must be a formula starting with =.",
        )
    expression = _strip_formula_strings(value[1:])
    unsupported_functions = sorted(
        {
            match.group(1).upper()
            for match in FUNCTION_RE.finditer(expression)
            if match.group(1).upper() not in SUPPORTED_FORMULA_FUNCTIONS
        }
    )
    if unsupported_functions:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported formula function: {', '.join(unsupported_functions)}.",
        )

    invalid_references: list[str] = []

    def check_reference(label: str, row_text: str) -> None:
        column_index = _column_label_to_index(label)
        row_number = int(row_text)
        if column_index < 0 or column_index >= column_count or row_number < 1 or row_number > row_count:
            invalid_references.append(f"{label.upper()}{row_number}")

    for match in RANGE_REF_RE.finditer(expression):
        check_reference(match.group(1), match.group(2))
        check_reference(match.group(3), match.group(4))

    expression_without_ranges = RANGE_REF_RE.sub(" ", expression)
    for match in CELL_REF_RE.finditer(expression_without_ranges):
        check_reference(match.group(1), match.group(2))

    if invalid_references:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Formula references are outside this sheet: {', '.join(sorted(set(invalid_references)))}.",
        )
    return value


def normalize_agent_response(
    payload: dict[str, Any],
    *,
    column_count: int,
    row_count: int,
) -> AIAgentResponse:
    actions: list[AIAgentAction] = []
    warnings = [str(item) for item in payload.get("warnings") or [] if str(item).strip()]
    confirmation_required = bool(payload.get("confirmation_required"))
    for raw_action in payload.get("actions") or []:
        if not isinstance(raw_action, dict):
            warnings.append("Ignored a malformed AI action.")
            continue
        action_type = str(raw_action.get("type") or "").strip()
        if action_type not in ALLOWED_AGENT_ACTIONS:
            warnings.append(f"Ignored unsupported AI action: {action_type or 'unknown'}.")
            continue
        if action_type in DESTRUCTIVE_AGENT_ACTIONS:
            raw_action = {
                **raw_action,
                "type": "confirmation_required",
                "requires_confirmation": True,
                "reason": raw_action.get("reason") or f"{action_type} needs confirmation.",
            }
            confirmation_required = True
        if action_type == "set_filter":
            operator_value = str(raw_action.get("operator") or "contains").strip()
            if operator_value not in FILTER_OPERATORS:
                raw_action["operator"] = "contains"
                warnings.append("Changed an unsupported filter operator to contains.")
        if action_type == "set_sort":
            direction = str(raw_action.get("sort_direction") or "asc").lower()
            raw_action["sort_direction"] = "desc" if direction == "desc" else "asc"
        if action_type == "insert_formula" and raw_action.get("formula"):
            raw_action["formula"] = validate_formula_references(
                str(raw_action["formula"]),
                column_count=column_count,
                row_count=row_count,
            )
        if action_type in {"add_rows", "add_columns"} and raw_action.get("count") is not None:
            limit = 500 if action_type == "add_rows" else 200
            raw_action["count"] = max(1, min(limit, int(raw_action["count"])))
        actions.append(AIAgentAction.model_validate(raw_action))
    return AIAgentResponse(
        message=str(payload.get("message") or ""),
        actions=actions,
        confirmation_required=confirmation_required,
        warnings=warnings,
    )


def _response_output_text(response: Any) -> str:
    text = getattr(response, "output_text", None)
    if text:
        return str(text)
    output = getattr(response, "output", None) or []
    parts: list[str] = []
    for item in output:
        for content in getattr(item, "content", []) or []:
            content_text = getattr(content, "text", None)
            if content_text:
                parts.append(str(content_text))
    return "\n".join(parts)


def _json_from_response(response: Any) -> dict[str, Any]:
    text = _response_output_text(response).strip()
    return _json_from_text(text)


def _json_from_chat_completion(response: Any) -> dict[str, Any]:
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned no choices.")
    message = getattr(choices[0], "message", None)
    text = str(getattr(message, "content", "") or "").strip()
    return _json_from_text(text)


def _json_from_text(text: str) -> dict[str, Any]:
    if not text:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned an empty response.")
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE).strip()
        text = re.sub(r"\s*```$", "", text).strip()
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="AI returned invalid output.")
    return payload


def _client(settings: Settings) -> Any:
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "dependency_missing",
                "message": "The openai package is not installed in this backend environment.",
            },
        ) from exc
    kwargs: dict[str, Any] = {
        "api_key": settings.openai_api_key,
        "timeout": settings.smartpage_ai_timeout_seconds,
    }
    if settings.smartpage_ai_base_url:
        kwargs["base_url"] = settings.smartpage_ai_base_url.rstrip("/")
    return OpenAI(**kwargs)


def _json_schema_prompt(name: str, schema: dict[str, Any]) -> str:
    return (
        f"Return only a valid JSON object for schema `{name}`. "
        "Do not wrap the JSON in markdown. The JSON must match this schema: "
        f"{json.dumps(schema, ensure_ascii=True)}"
    )


def _responses_json(
    settings: Settings,
    *,
    name: str,
    schema: dict[str, Any],
    system_prompt: str,
    context: dict[str, Any],
) -> dict[str, Any]:
    _ensure_configured(settings)
    client = _client(settings)
    if settings.ai_uses_chat_completions:
        response = client.chat.completions.create(
            model=settings.smartpage_ai_model,
            messages=[
                {"role": "system", "content": f"{system_prompt} {_json_schema_prompt(name, schema)}"},
                {"role": "user", "content": json.dumps(context, ensure_ascii=True)},
            ],
            max_tokens=settings.smartpage_ai_max_tokens,
        )
        return _json_from_chat_completion(response)

    response = client.responses.create(
        model=settings.smartpage_ai_model,
        input=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": json.dumps(context, ensure_ascii=True)},
        ],
        text={
            "format": {
                "type": "json_schema",
                "name": name,
                "schema": schema,
                "strict": True,
            }
        },
    )
    return _json_from_response(response)


def generate_formula(settings: Settings, context: dict[str, Any], column_count: int, row_count: int) -> AIFormulaResponse:
    payload = _responses_json(
        settings,
        name="smartpage_formula",
        schema=FORMULA_RESPONSE_SCHEMA,
        system_prompt=(
            "You convert spreadsheet user requests into SmartPage formulas or calculated results. "
            "Prefer mode=formula when the request can be represented with supported SmartPage functions. "
            "Use A1 references and ranges like A1:B10, and never invent columns outside the sheet context. "
            "If the user asks for a calculation that cannot be represented by supported functions, or asks "
            "you to calculate/apply a result now, use mode=value and return the computed literal value using "
            "only the supplied selected_values, sample_cells, columns, and sheet context. Do not invent missing "
            "cell values. For mode=formula, formula must start with =. For mode=value, formula must be null or empty."
        ),
        context={
            **context,
            "supported_functions": sorted(SUPPORTED_FORMULA_FUNCTIONS),
        },
    )
    mode = str(payload.get("mode") or "formula").strip().lower()
    if mode == "value":
        payload["mode"] = "value"
        payload["formula"] = ""
        if payload.get("value") is None:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="AI did not return a calculated value.",
            )
    else:
        payload["mode"] = "formula"
        payload["formula"] = validate_formula_references(
            str(payload.get("formula") or ""),
            column_count=column_count,
            row_count=row_count,
        )
        payload["value"] = None
    return AIFormulaResponse.model_validate(payload)


def generate_agent_plan(settings: Settings, context: dict[str, Any], column_count: int, row_count: int) -> AIAgentResponse:
    payload = _responses_json(
        settings,
        name="smartpage_agent_plan",
        schema=AGENT_RESPONSE_SCHEMA,
        system_prompt=(
            "You translate spreadsheet commands into SmartPage action objects. "
            "Use only allowed action types. Prefer safe, bounded actions. "
            "If a user asks for a calculation that SmartPage formulas do not support, calculate from the "
            "provided selected_values/sample_cells and return paste_values for the selected or requested target range. "
            "Never invent missing cell values. "
            "For destructive, broad, import/export, sync, or column type changes, return "
            "confirmation_required instead of applying directly. Keep all actions in the current sheet."
        ),
        context={
            **context,
            "safe_actions": sorted(SAFE_AGENT_ACTIONS),
            "confirmation_actions": sorted(DESTRUCTIVE_AGENT_ACTIONS),
            "supported_functions": sorted(SUPPORTED_FORMULA_FUNCTIONS),
        },
    )
    return normalize_agent_response(payload, column_count=column_count, row_count=row_count)
