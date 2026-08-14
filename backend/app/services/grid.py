import re
import operator
import ast
import json
from datetime import datetime
from datetime import date
from typing import Any
from urllib.parse import urlparse

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AuditEvent, CellValue, ColumnType, Project, Sheet, SheetColumn, SheetRow, SyncJob, Workspace


DEFAULT_COLUMNS = [
    {
        "name": "Column A",
        "type": ColumnType.text.value,
        "position": 0,
        "width": 180,
        "options": {},
    },
    {
        "name": "Column B",
        "type": ColumnType.text.value,
        "position": 1,
        "width": 180,
        "options": {},
    },
    {
        "name": "Column C",
        "type": ColumnType.text.value,
        "position": 2,
        "width": 180,
        "options": {},
    },
    {
        "name": "Column D",
        "type": ColumnType.text.value,
        "position": 3,
        "width": 180,
        "options": {},
    },
]


def column_label(index: int) -> str:
    index += 1
    label = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        label = chr(65 + remainder) + label
    return label


def default_column_name(position: int) -> str:
    return f"Column {column_label(position)}"


def create_default_grid(db: Session, sheet: Sheet, row_count: int = 25) -> None:
    for column_def in DEFAULT_COLUMNS:
        db.add(SheetColumn(sheet_id=sheet.id, **column_def))
    for position in range(row_count):
        db.add(SheetRow(sheet_id=sheet.id, position=position))


def next_column_position(db: Session, sheet_id: str) -> int:
    value = db.scalar(
        select(func.max(SheetColumn.position)).where(
            SheetColumn.sheet_id == sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    )
    return 0 if value is None else value + 1


def next_row_position(db: Session, sheet_id: str) -> int:
    value = db.scalar(
        select(func.max(SheetRow.position)).where(
            SheetRow.sheet_id == sheet_id,
            SheetRow.deleted_at.is_(None),
        )
    )
    return 0 if value is None else value + 1


def choices_for(column: SheetColumn) -> list[str]:
    choices = column.options.get("choices", []) if column.options else []
    return [str(choice) for choice in choices]


def _normalize_month_name(value: str) -> str:
    return re.sub(r"^sept(?=/)", "Sep", value, flags=re.IGNORECASE)


def _parse_date_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    text = _normalize_month_name(str(value).strip())
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        pass
    for date_format in (
        "%m/%Y",
        "%m/%y",
        "%m/%d/%Y",
        "%m/%d/%y",
        "%d/%m/%Y",
        "%d/%m/%y",
        "%b/%Y",
        "%b/%y",
        "%B/%Y",
        "%B/%y",
    ):
        try:
            return datetime.strptime(text, date_format).date().isoformat()
        except ValueError:
            continue
    raise ValueError("Invalid date")


def _parse_datetime_value(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time()).isoformat()
    text = str(value).strip().replace("T", " ")
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
    except ValueError:
        pass
    for datetime_format in (
        "%m/%d/%Y %H:%M:%S",
        "%m/%d/%Y %H:%M",
        "%m/%d/%y %H:%M:%S",
        "%m/%d/%y %H:%M",
        "%m/%d/%Y %I:%M:%S %p",
        "%m/%d/%Y %I:%M %p",
        "%m/%d/%y %I:%M:%S %p",
        "%m/%d/%y %I:%M %p",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            return datetime.strptime(text, datetime_format).isoformat()
        except ValueError:
            continue
    return datetime.combine(date.fromisoformat(_parse_date_value(value)), datetime.min.time()).isoformat()


def normalize_cell_value(column: SheetColumn, value: Any) -> tuple[Any, str]:
    if value is None or value == "":
        if column.required:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} is required.",
            )
        return None, ""

    if isinstance(value, str) and value.strip().startswith("="):
        formula = value.strip()
        return formula, formula

    if column.type == ColumnType.text.value:
        text = str(value)
        return text, text

    if column.type == ColumnType.number.value:
        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a whole number.",
            ) from exc
        if not numeric_value.is_integer():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a whole number.",
            )
        number = int(numeric_value)
        return number, str(number)

    if column.type == ColumnType.float.value:
        try:
            number = float(value)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a decimal number.",
            ) from exc
        display = str(int(number)) if number.is_integer() else str(number)
        return number, display

    if column.type == ColumnType.currency.value:
        try:
            number = float(str(value).replace("$", "").replace(",", ""))
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a currency amount.",
            ) from exc
        return number, f"${number:,.2f}"

    if column.type == ColumnType.date.value:
        try:
            iso_value = _parse_date_value(value)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a date.",
            ) from exc
        format_text = str((column.options or {}).get("date_format") or "").strip()
        if not format_text:
            return iso_value, iso_value
        try:
            display_value = datetime.strptime(iso_value, "%Y-%m-%d").strftime(
                _translate_date_format(format_text)
            )
        except (ValueError, KeyError):
            display_value = iso_value
        return iso_value, display_value

    if column.type == ColumnType.datetime.value:
        try:
            iso_value = _parse_datetime_value(value)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be a date and time.",
            ) from exc
        return iso_value, iso_value

    if column.type == ColumnType.checkbox.value:
        text = str(value).strip().lower()
        if isinstance(value, bool):
            bool_value = value
        elif text in {"true", "1", "yes", "y", "checked"}:
            bool_value = True
        elif text in {"false", "0", "no", "n", "unchecked"}:
            bool_value = False
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be true or false.",
            )
        return bool_value, "true" if bool_value else "false"

    if column.type == ColumnType.single_select.value:
        text = str(value).strip()
        choices = choices_for(column)
        if choices and text not in choices:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be one of: {', '.join(choices)}.",
            )
        return text, text

    if column.type in {ColumnType.multi_select.value, ColumnType.list.value}:
        raw_values = value if isinstance(value, list) else [part.strip() for part in str(value).split(",")]
        selected = [str(item).strip() for item in raw_values if str(item).strip()]
        choices = choices_for(column)
        invalid = [item for item in selected if choices and item not in choices]
        if invalid:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} has invalid choices: {', '.join(invalid)}.",
            )
        return selected, ", ".join(selected)

    if column.type in {ColumnType.contact.value, ColumnType.email.value}:
        text = str(value).strip()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be an email address.",
            )
        return text, text

    if column.type == ColumnType.url.value:
        text = str(value).strip()
        parsed = urlparse(text)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"{column.name} must be an http or https URL.",
            )
        return text, text

    text = str(value)
    return text, text


def upsert_cell(
    db: Session,
    sheet: Sheet,
    row: SheetRow,
    column: SheetColumn,
    value: Any,
    user_id: str | None,
    formatting: dict[str, Any] | None = None,
) -> CellValue:
    normalized, display = normalize_cell_value(column, value)
    cell = db.scalar(
        select(CellValue).where(CellValue.row_id == row.id, CellValue.column_id == column.id)
    )
    if cell is None:
        cell = CellValue(
            sheet_id=sheet.id,
            row_id=row.id,
            column_id=column.id,
            value=normalized,
            display_value=display,
            formatting=formatting or {},
            version=1,
            updated_by=user_id,
        )
        db.add(cell)
    else:
        cell.value = normalized
        cell.display_value = display
        if formatting is not None:
            cell.formatting = formatting
        cell.version += 1
        cell.updated_by = user_id
    sheet.sync_status = "queued"
    return cell


def evaluate_formulas(db: Session, sheet: Sheet) -> list[CellValue]:
    tenant_sheets = db.scalars(select(Sheet).where(Sheet.tenant_id == sheet.tenant_id)).all()
    project_ids = {candidate.project_id for candidate in tenant_sheets if candidate.project_id}
    projects = {
        project.id: project
        for project in db.scalars(select(Project).where(Project.id.in_(project_ids))).all()
    } if project_ids else {}
    workspace_ids = {project.workspace_id for project in projects.values()}
    workspaces = {
        workspace.id: workspace
        for workspace in db.scalars(select(Workspace).where(Workspace.id.in_(workspace_ids))).all()
    } if workspace_ids else {}
    sheet_by_ref: dict[str, Sheet] = {}
    sheet_contexts: dict[str, dict[str, Any]] = {}

    def normalize_sheet_ref(value: str) -> str:
        return " ".join(str(value or "").strip().strip("'").split()).casefold()

    def add_sheet_ref(value: str, target_sheet: Sheet) -> None:
        key = normalize_sheet_ref(value)
        if key and key not in sheet_by_ref:
            sheet_by_ref[key] = target_sheet

    for candidate in tenant_sheets:
        project = projects.get(candidate.project_id or "")
        workspace = workspaces.get(project.workspace_id) if project else None
        add_sheet_ref(candidate.name, candidate)
        add_sheet_ref(candidate.id, candidate)
        if project:
            add_sheet_ref(f"{project.name}/{candidate.name}", candidate)
        if workspace and project:
            add_sheet_ref(f"{workspace.name}/{project.name}/{candidate.name}", candidate)
            add_sheet_ref(f"{workspace.name}/{candidate.name}", candidate)

    def context_for_sheet(sheet_id: str) -> dict[str, Any] | None:
        if sheet_id in sheet_contexts:
            return sheet_contexts[sheet_id]
        target_sheet = next((candidate for candidate in tenant_sheets if candidate.id == sheet_id), None)
        if target_sheet is None:
            return None
        columns = db.scalars(
            select(SheetColumn)
            .where(SheetColumn.sheet_id == target_sheet.id, SheetColumn.deleted_at.is_(None))
            .order_by(SheetColumn.position)
        ).all()
        rows = db.scalars(
            select(SheetRow)
            .where(SheetRow.sheet_id == target_sheet.id, SheetRow.deleted_at.is_(None))
            .order_by(SheetRow.position)
        ).all()
        cells = db.scalars(select(CellValue).where(CellValue.sheet_id == target_sheet.id)).all()
        context = {
            "columns": columns,
            "rows": rows,
            "cells": cells,
            "column_by_label": {column_label(index): column for index, column in enumerate(columns)},
            "column_index_by_label": {column_label(index): index for index, _column in enumerate(columns)},
            "row_by_number": {index + 1: row for index, row in enumerate(rows)},
            "cells_by_location": {(cell.row_id, cell.column_id): cell for cell in cells},
        }
        sheet_contexts[sheet_id] = context
        return context

    evaluating: set[tuple[str, str, str]] = set()
    formula_cells: list[CellValue] = []

    def resolve_sheet(sheet_ref: str) -> Sheet | None:
        return sheet_by_ref.get(normalize_sheet_ref(sheet_ref))

    def cell_value(base_sheet_id: str, row_id: str, column_id: str) -> Any:
        context = context_for_sheet(base_sheet_id)
        if context is None:
            return ""
        cell = context["cells_by_location"].get((row_id, column_id))
        if cell is None or cell.value is None:
            return ""
        if isinstance(cell.value, str) and cell.value.strip().startswith("="):
            location = (base_sheet_id, row_id, column_id)
            if location in evaluating:
                raise ValueError("Circular reference")
            evaluating.add(location)
            try:
                value = _evaluate_formula(
                    cell.value,
                    lambda label, row_number: resolve_reference(base_sheet_id, label, row_number),
                    lambda start_label, start_row_number, end_label, end_row_number: resolve_range(
                        base_sheet_id,
                        start_label,
                        start_row_number,
                        end_label,
                        end_row_number,
                    ),
                    resolve_external_reference,
                    resolve_external_range,
                )
            finally:
                evaluating.remove(location)
            cell.display_value = _format_formula_result(value)
            return value
        return cell.value

    def resolve_reference(base_sheet_id: str, label: str, row_number: int) -> Any:
        context = context_for_sheet(base_sheet_id)
        if context is None:
            return ""
        column = context["column_by_label"].get(label.upper())
        row = context["row_by_number"].get(row_number)
        if column is None or row is None:
            return ""
        return cell_value(base_sheet_id, row.id, column.id)

    def resolve_range(
        base_sheet_id: str,
        start_label: str,
        start_row_number: int,
        end_label: str,
        end_row_number: int,
    ) -> list[Any]:
        context = context_for_sheet(base_sheet_id)
        if context is None:
            return []
        start_column_index = context["column_index_by_label"].get(start_label.upper())
        end_column_index = context["column_index_by_label"].get(end_label.upper())
        if start_column_index is None or end_column_index is None:
            return []
        column_start, column_end = sorted((start_column_index, end_column_index))
        row_start, row_end = sorted((start_row_number, end_row_number))
        values: list[Any] = []
        for row_number in range(row_start, row_end + 1):
            row = context["row_by_number"].get(row_number)
            if row is None:
                continue
            for column_index in range(column_start, column_end + 1):
                column = context["column_by_label"].get(column_label(column_index))
                if column is not None:
                    values.append(cell_value(base_sheet_id, row.id, column.id))
        return values

    def resolve_external_reference(sheet_ref: str, label: str, row_number: int) -> Any:
        target_sheet = resolve_sheet(sheet_ref)
        if target_sheet is None:
            return ""
        return resolve_reference(target_sheet.id, label, row_number)

    def resolve_external_range(
        sheet_ref: str,
        start_label: str,
        start_row_number: int,
        end_label: str,
        end_row_number: int,
    ) -> list[Any]:
        target_sheet = resolve_sheet(sheet_ref)
        if target_sheet is None:
            return []
        return resolve_range(target_sheet.id, start_label, start_row_number, end_label, end_row_number)

    current_context = context_for_sheet(sheet.id)
    if current_context is None:
        return []
    for cell in current_context["cells"]:
        if isinstance(cell.value, str) and cell.value.strip().startswith("="):
            formula_cells.append(cell)
            try:
                result = _evaluate_formula(
                    cell.value,
                    lambda label, row_number: resolve_reference(sheet.id, label, row_number),
                    lambda start_label, start_row_number, end_label, end_row_number: resolve_range(
                        sheet.id,
                        start_label,
                        start_row_number,
                        end_label,
                        end_row_number,
                    ),
                    resolve_external_reference,
                    resolve_external_range,
                )
                cell.display_value = _format_formula_result(result)
            except (TypeError, ValueError, SyntaxError, ZeroDivisionError):
                cell.display_value = "#ERROR"
    return formula_cells


def _formula_sheet_ref_text(value: str) -> str:
    text = str(value or "").strip()
    if text.startswith("'") and text.endswith("'"):
        return text[1:-1].replace("''", "'").strip()
    return text.strip()


def _evaluate_formula(
    formula: str,
    resolve_reference: Any,
    resolve_range: Any,
    resolve_external_reference: Any | None = None,
    resolve_external_range: Any | None = None,
) -> Any:
    expression = formula.strip()[1:]
    sheet_ref_tokens: dict[str, str] = {}

    def sheet_ref_token(sheet_ref: str) -> str:
        token = f"__SPREF{len(sheet_ref_tokens)}__"
        sheet_ref_tokens[token] = _formula_sheet_ref_text(sheet_ref)
        return token

    expression = re.sub(
        r"(?<![A-Za-z0-9_])(?P<sheet>'(?:[^']|'')+'|[A-Za-z0-9_ ./-]+)!\$?(?P<c1>[A-Za-z]+)\$?(?P<r1>[1-9][0-9]*):\$?(?P<c2>[A-Za-z]+)\$?(?P<r2>[1-9][0-9]*)(?![A-Za-z0-9_])",
        lambda match: (
            f'RANGEX("{sheet_ref_token(match.group("sheet"))}",'
            f'"{match.group("c1").upper()}",{match.group("r1")},'
            f'"{match.group("c2").upper()}",{match.group("r2")})'
        ),
        expression,
    )
    expression = re.sub(
        r"(?<![A-Za-z0-9_])(?P<sheet>'(?:[^']|'')+'|[A-Za-z0-9_ ./-]+)!\$?(?P<c>[A-Za-z]+)\$?(?P<r>[1-9][0-9]*)(?![A-Za-z0-9_])",
        lambda match: (
            f'CELLX("{sheet_ref_token(match.group("sheet"))}",'
            f'"{match.group("c").upper()}",{match.group("r")})'
        ),
        expression,
    )
    expression = re.sub(
        r"(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*):\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])",
        lambda match: f'RANGE("{match.group(1).upper()}",{match.group(2)},"{match.group(3).upper()}",{match.group(4)})',
        expression,
    )
    expression = re.sub(
        r"(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])",
        lambda match: f'CELL("{match.group(1).upper()}",{match.group(2)})',
        expression,
    )
    for token, sheet_ref in sheet_ref_tokens.items():
        expression = expression.replace(f'"{token}"', json.dumps(sheet_ref))
    expression = _normalize_formula_operators(expression)
    return _safe_eval(expression, resolve_reference, resolve_range, resolve_external_reference, resolve_external_range)


def _normalize_formula_operators(expression: str) -> str:
    result: list[str] = []
    in_string: str | None = None
    index = 0
    while index < len(expression):
        character = expression[index]
        if in_string:
            result.append(character)
            if character == in_string and (index == 0 or expression[index - 1] != "\\"):
                in_string = None
            index += 1
            continue
        if character in {'"', "'"}:
            in_string = character
            result.append(character)
            index += 1
            continue
        next_character = expression[index + 1] if index + 1 < len(expression) else ""
        previous_character = expression[index - 1] if index > 0 else ""
        if character == "<" and next_character == ">":
            result.append("!=")
            index += 2
            continue
        if character == "=" and previous_character not in {"<", ">", "!", "="} and next_character != "=":
            result.append("==")
            index += 1
            continue
        if character == "^":
            result.append("**")
            index += 1
            continue
        result.append(character)
        index += 1
    return "".join(result)


def _safe_eval(
    expression: str,
    resolve_reference: Any,
    resolve_range: Any,
    resolve_external_reference: Any | None = None,
    resolve_external_range: Any | None = None,
) -> Any:
    operators = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
    }
    comparisons = {
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
    }

    def flatten(values: list[Any]) -> list[Any]:
        flattened: list[Any] = []
        for value in values:
            if isinstance(value, list):
                flattened.extend(flatten(value))
            else:
                flattened.append(value)
        return flattened

    def as_number(value: Any) -> float:
        if value is None or value == "":
            return 0.0
        if isinstance(value, bool):
            return 1.0 if value else 0.0
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value).strip().replace(",", "")
        if text.startswith("$"):
            text = text[1:]
        try:
            return float(text)
        except ValueError:
            return 0.0

    def as_numbers(values: list[Any]) -> list[float]:
        return [as_number(value) for value in flatten(values)]

    def as_bool(value: Any) -> bool:
        if isinstance(value, list):
            return any(as_bool(item) for item in flatten(value))
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return float(value) != 0
        text = str(value or "").strip().lower()
        if text in {"true", "yes", "y", "checked"}:
            return True
        if text in {"", "false", "no", "n", "unchecked"}:
            return False
        try:
            return float(text.replace(",", "").replace("$", "")) != 0
        except ValueError:
            return True

    def comparable(value: Any) -> Any:
        if isinstance(value, list):
            raise ValueError("Range cannot be compared directly")
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return float(value)
        text = str(value or "").strip()
        try:
            return float(text.replace(",", "").replace("$", ""))
        except ValueError:
            return text.lower()

    def compare_values(left: Any, right: Any, comparison: ast.cmpop) -> bool:
        left_value = comparable(left)
        right_value = comparable(right)
        operation = comparisons[type(comparison)]
        try:
            return bool(operation(left_value, right_value))
        except TypeError:
            return bool(operation(str(left_value), str(right_value)))

    def stringify(value: Any) -> str:
        if isinstance(value, list):
            return "".join(stringify(item) for item in value)
        return _format_formula_result(value)

    def evaluate(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return evaluate(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name) and node.id.upper() in {"TRUE", "FALSE"}:
            return node.id.upper() == "TRUE"
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            function_name = node.func.id.upper()
            if function_name == "CELL" and len(node.args) == 2:
                label_node, row_node = node.args
                if not (
                    isinstance(label_node, ast.Constant)
                    and isinstance(label_node.value, str)
                    and isinstance(row_node, ast.Constant)
                    and isinstance(row_node.value, (int, float))
                ):
                    raise ValueError("Invalid cell reference")
                return resolve_reference(label_node.value, int(row_node.value))
            if function_name == "RANGE" and len(node.args) == 4:
                start_label_node, start_row_node, end_label_node, end_row_node = node.args
                if not (
                    isinstance(start_label_node, ast.Constant)
                    and isinstance(start_label_node.value, str)
                    and isinstance(start_row_node, ast.Constant)
                    and isinstance(start_row_node.value, (int, float))
                    and isinstance(end_label_node, ast.Constant)
                    and isinstance(end_label_node.value, str)
                    and isinstance(end_row_node, ast.Constant)
                    and isinstance(end_row_node.value, (int, float))
                ):
                    raise ValueError("Invalid range reference")
                return resolve_range(
                    start_label_node.value,
                    int(start_row_node.value),
                    end_label_node.value,
                    int(end_row_node.value),
                )
            if function_name == "CELLX" and len(node.args) == 3 and resolve_external_reference is not None:
                sheet_node, label_node, row_node = node.args
                if not (
                    isinstance(sheet_node, ast.Constant)
                    and isinstance(sheet_node.value, str)
                    and isinstance(label_node, ast.Constant)
                    and isinstance(label_node.value, str)
                    and isinstance(row_node, ast.Constant)
                    and isinstance(row_node.value, (int, float))
                ):
                    raise ValueError("Invalid sheet cell reference")
                return resolve_external_reference(sheet_node.value, label_node.value, int(row_node.value))
            if function_name == "RANGEX" and len(node.args) == 5 and resolve_external_range is not None:
                sheet_node, start_label_node, start_row_node, end_label_node, end_row_node = node.args
                if not (
                    isinstance(sheet_node, ast.Constant)
                    and isinstance(sheet_node.value, str)
                    and isinstance(start_label_node, ast.Constant)
                    and isinstance(start_label_node.value, str)
                    and isinstance(start_row_node, ast.Constant)
                    and isinstance(start_row_node.value, (int, float))
                    and isinstance(end_label_node, ast.Constant)
                    and isinstance(end_label_node.value, str)
                    and isinstance(end_row_node, ast.Constant)
                    and isinstance(end_row_node.value, (int, float))
                ):
                    raise ValueError("Invalid sheet range reference")
                return resolve_external_range(
                    sheet_node.value,
                    start_label_node.value,
                    int(start_row_node.value),
                    end_label_node.value,
                    int(end_row_node.value),
                )
            if function_name == "IF" and len(node.args) in {2, 3}:
                condition = evaluate(node.args[0])
                if as_bool(condition):
                    return evaluate(node.args[1])
                if len(node.args) == 3:
                    return evaluate(node.args[2])
                return False
            args = [evaluate(arg) for arg in node.args]
            numbers = as_numbers(args)
            if function_name == "ABS" and len(args) == 1:
                return abs(as_number(args[0]))
            if function_name == "ROUND" and len(args) in {1, 2}:
                digits = int(as_number(args[1])) if len(args) == 2 else 0
                return round(as_number(args[0]), digits)
            if function_name == "SUM":
                return sum(numbers)
            if function_name in {"AVERAGE", "AVG"}:
                return sum(numbers) / len(numbers) if numbers else 0.0
            if function_name == "MIN":
                return min(numbers) if numbers else 0.0
            if function_name == "MAX":
                return max(numbers) if numbers else 0.0
            if function_name == "COUNT":
                return float(len(numbers))
            if function_name == "AND":
                return all(as_bool(arg) for arg in args)
            if function_name == "OR":
                return any(as_bool(arg) for arg in args)
            if function_name == "NOT" and len(args) == 1:
                return not as_bool(args[0])
            if function_name in {"CONCAT", "CONCATENATE"}:
                return "".join(stringify(arg) for arg in args)
            if function_name == "LEN" and len(args) == 1:
                return float(len(stringify(args[0])))
            if function_name == "UPPER" and len(args) == 1:
                return stringify(args[0]).upper()
            if function_name == "LOWER" and len(args) == 1:
                return stringify(args[0]).lower()
            if function_name == "TRIM" and len(args) == 1:
                return " ".join(stringify(args[0]).split())
            if function_name in {"TODAY", "CURRENTDATE", "CURRENT_DATE"} and not args:
                return date.today().isoformat()
            if function_name == "DATE":
                if not args:
                    return date.today().isoformat()
                if len(args) == 3:
                    return date(int(as_number(args[0])), int(as_number(args[1])), int(as_number(args[2]))).isoformat()
            if function_name in {"NOW", "CURRENTDATETIME", "CURRENT_DATETIME"} and not args:
                return datetime.now().replace(microsecond=0).isoformat(sep=" ")
            if function_name in {"TIME", "CURRENTTIME", "CURRENT_TIME"}:
                if not args:
                    return datetime.now().strftime("%H:%M:%S")
                if len(args) == 3:
                    return f"{int(as_number(args[0])):02d}:{int(as_number(args[1])):02d}:{int(as_number(args[2])):02d}"
            if function_name in {"DATEFORMAT", "FORMATDATE"} and len(args) == 2:
                return _format_date_value(args[0], stringify(args[1]))
            if function_name == "YEAR" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.year)
            if function_name == "MONTH" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.month)
            if function_name == "DAY" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.day)
            if function_name == "HOUR" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.hour)
            if function_name == "MINUTE" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.minute)
            if function_name == "SECOND" and len(args) == 1:
                parsed = _parse_formula_datetime(args[0])
                if parsed is not None:
                    return float(parsed.second)
            raise ValueError("Unsupported formula function")
        if isinstance(node, ast.BinOp) and type(node.op) in operators:
            left = evaluate(node.left)
            right = evaluate(node.right)
            if isinstance(left, list) or isinstance(right, list):
                raise ValueError("Range cannot be used directly in arithmetic")
            return operators[type(node.op)](as_number(left), as_number(right))
        if isinstance(node, ast.Compare) and all(type(comparison) in comparisons for comparison in node.ops):
            left = evaluate(node.left)
            for comparison, comparator in zip(node.ops, node.comparators, strict=True):
                right = evaluate(comparator)
                if not compare_values(left, right, comparison):
                    return False
                left = right
            return True
        if isinstance(node, ast.UnaryOp) and type(node.op) in operators:
            value = evaluate(node.operand)
            if isinstance(value, list):
                raise ValueError("Range cannot be used directly in arithmetic")
            return operators[type(node.op)](as_number(value))
        raise ValueError("Unsupported formula")

    result = evaluate(ast.parse(expression, mode="eval"))
    if isinstance(result, list):
        raise ValueError("Range cannot be the formula result")
    return result


def _format_date_value(value: Any, format_text: str) -> str:
    parsed = _parse_formula_datetime(value)
    if parsed is None:
        return _format_formula_result(value)
    if "%" in format_text:
        return parsed.strftime(format_text)
    return parsed.strftime(_translate_date_format(format_text))


def _parse_formula_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    text = str(value or "").strip()
    if not text:
        return None
    normalized = _normalize_month_name(text.replace("T", " "))
    try:
        return datetime.fromisoformat(normalized)
    except ValueError:
        pass
    for date_format in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%d",
        "%m/%d/%Y",
        "%m/%d/%y",
        "%d/%m/%Y",
        "%b/%Y",
        "%b/%y",
        "%B/%Y",
        "%B/%y",
        "%H:%M:%S",
        "%H:%M",
    ):
        try:
            return datetime.strptime(normalized, date_format)
        except ValueError:
            continue
    return None


def _translate_date_format(format_text: str) -> str:
    token_map = {
        "MMMM": "%B",
        "mmmm": "%B",
        "MMM": "%b",
        "mmm": "%b",
        "YYYY": "%Y",
        "yyyy": "%Y",
        "YY": "%y",
        "yy": "%y",
        "MM": "%m",
        "DD": "%d",
        "dd": "%d",
        "HH": "%H",
        "hh": "%I",
        "SS": "%S",
        "ss": "%S",
    }
    pattern = re.compile("|".join(re.escape(token) for token in sorted([*token_map, "mm"], key=len, reverse=True)))

    def replace_token(match: re.Match[str]) -> str:
        token = match.group(0)
        if token == "mm":
            before = format_text[max(0, match.start() - 3) : match.start()]
            after = format_text[match.end() : match.end() + 3]
            if re.search(r"[Hh]{1,2}\W*$", before) or re.search(r"^\W*[Ss]{1,2}", after):
                return "%M"
            return "%m"
        return token_map[token]

    return pattern.sub(replace_token, format_text)


def _format_formula_result(value: Any) -> str:
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        numeric_value = float(value)
        return str(int(numeric_value)) if numeric_value.is_integer() else f"{numeric_value:.8g}"
    if isinstance(value, date):
        return value.isoformat()
    if value is None:
        return ""
    return str(value)


def queue_sync_job(db: Session, sheet: Sheet) -> SyncJob:
    sheet.sync_status = "queued"
    existing = db.scalar(
        select(SyncJob).where(SyncJob.sheet_id == sheet.id, SyncJob.status == "pending")
    )
    if existing is not None:
        return existing
    job = SyncJob(tenant_id=sheet.tenant_id, sheet_id=sheet.id, status="pending")
    db.add(job)
    return job


def audit(db: Session, tenant_id: str, user_id: str | None, event_type: str, payload: dict[str, Any], sheet_id: str | None = None) -> None:
    db.add(
        AuditEvent(
            tenant_id=tenant_id,
            sheet_id=sheet_id,
            user_id=user_id,
            event_type=event_type,
            payload=payload,
        )
    )
