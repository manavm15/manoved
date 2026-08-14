from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from app.config import get_settings
from app.deps import ActorDep, DbSession, get_tenant_sheet
from app.models import CellValue, Sheet, SheetColumn, SheetRow
from app.schemas import AIAgentRequest, AIAgentResponse, AIFormulaRequest, AIFormulaResponse, AIStatusOut
from app.services.ai import generate_agent_plan, generate_formula
from app.services.grid import column_label

router = APIRouter(prefix="/api/ai", tags=["ai"])


@router.get("/status", response_model=AIStatusOut)
def get_ai_status(actor: ActorDep) -> AIStatusOut:
    settings = get_settings()
    provider = "Databricks serving endpoint" if settings.smartpage_ai_base_url else "OpenAI"
    message = (
        f"AI is using {settings.smartpage_ai_model} via {provider}."
        if settings.ai_configured
        else "AI is disabled or missing an API key."
    )
    return AIStatusOut(
        enabled=settings.smartpage_ai_enabled,
        configured=settings.ai_configured,
        model=settings.smartpage_ai_model,
        provider=provider,
        api_style=settings.smartpage_ai_api_style,
        base_url_configured=bool(settings.smartpage_ai_base_url),
        message=message,
    )


def _sheet_shape(db: DbSession, sheet: Sheet) -> tuple[list[SheetColumn], list[SheetRow]]:
    columns = db.scalars(
        select(SheetColumn)
        .where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.hidden.is_(False),
            SheetColumn.deleted_at.is_(None),
        )
        .order_by(SheetColumn.position)
    ).all()
    rows = db.scalars(
        select(SheetRow)
        .where(
            SheetRow.sheet_id == sheet.id,
            SheetRow.hidden.is_(False),
            SheetRow.deleted_at.is_(None),
        )
        .order_by(SheetRow.position)
    ).all()
    return columns, rows


def _limited_cells_for_selection(
    db: DbSession,
    sheet: Sheet,
    rows: list[SheetRow],
    columns: list[SheetColumn],
    selected_range: Any,
) -> list[dict[str, str]]:
    if selected_range is None:
        return []
    row_start = selected_range.row_start if selected_range.row_start is not None else 0
    row_end = selected_range.row_end if selected_range.row_end is not None else row_start
    column_start = selected_range.column_start if selected_range.column_start is not None else 0
    column_end = selected_range.column_end if selected_range.column_end is not None else column_start
    row_start = max(0, min(len(rows) - 1, row_start)) if rows else 0
    row_end = max(row_start, min(len(rows) - 1, row_end)) if rows else 0
    column_start = max(0, min(len(columns) - 1, column_start)) if columns else 0
    column_end = max(column_start, min(len(columns) - 1, column_end)) if columns else 0

    row_ids = [row.id for row in rows[row_start : row_end + 1]][:20]
    column_ids = [column.id for column in columns[column_start : column_end + 1]][:12]
    if not row_ids or not column_ids:
        return []
    cells = db.scalars(
        select(CellValue).where(
            CellValue.sheet_id == sheet.id,
            CellValue.row_id.in_(row_ids),
            CellValue.column_id.in_(column_ids),
        )
    ).all()
    cell_map = {(cell.row_id, cell.column_id): cell for cell in cells}
    result: list[dict[str, str]] = []
    for row_index, row in enumerate(rows[row_start : row_end + 1][:20], start=row_start):
        for column_index, column in enumerate(columns[column_start : column_end + 1][:12], start=column_start):
            cell = cell_map.get((row.id, column.id))
            value = "" if cell is None or cell.value is None else str(cell.value)
            if not value and not (cell and cell.display_value):
                continue
            result.append(
                {
                    "reference": f"{column_label(column_index)}{row_index + 1}",
                    "column_name": column.name,
                    "value": value,
                    "display_value": cell.display_value if cell else "",
                }
            )
    return result[:80]


def _context(
    db: DbSession,
    sheet: Sheet,
    columns: list[SheetColumn],
    rows: list[SheetRow],
    payload: AIFormulaRequest | AIAgentRequest,
    actor: ActorDep,
) -> dict[str, Any]:
    return {
        "sheet": {
            "id": sheet.id,
            "name": sheet.name,
            "row_count": len(rows),
            "column_count": len(columns),
        },
        "user": {"email": actor.email, "role": actor.role},
        "instruction": payload.instruction,
        "selection": {
            "cell": payload.selected_cell.model_dump(exclude_none=True) if payload.selected_cell else None,
            "range": payload.selected_range.model_dump(exclude_none=True) if payload.selected_range else None,
        },
        "columns": [
            {
                "id": column.id,
                "name": column.name,
                "type": column.type,
                "label": column_label(index),
                "position": column.position,
            }
            for index, column in enumerate(columns[:200])
        ],
        "selected_values": payload.selected_values[:80],
        "sample_cells": _limited_cells_for_selection(db, sheet, rows, columns, payload.selected_range),
        "client_visible_columns": payload.visible_columns[:200],
    }


@router.post("/formula", response_model=AIFormulaResponse)
def create_formula(payload: AIFormulaRequest, db: DbSession, actor: ActorDep) -> AIFormulaResponse:
    sheet = get_tenant_sheet(db, actor, payload.sheet_id)
    columns, rows = _sheet_shape(db, sheet)
    return generate_formula(
        get_settings(),
        _context(db, sheet, columns, rows, payload, actor),
        column_count=len(columns),
        row_count=len(rows),
    )


@router.post("/agent", response_model=AIAgentResponse)
def create_agent_plan(payload: AIAgentRequest, db: DbSession, actor: ActorDep) -> AIAgentResponse:
    sheet = get_tenant_sheet(db, actor, payload.sheet_id)
    columns, rows = _sheet_shape(db, sheet)
    return generate_agent_plan(
        get_settings(),
        _context(db, sheet, columns, rows, payload, actor),
        column_count=len(columns),
        row_count=len(rows),
    )
