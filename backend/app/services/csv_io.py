import csv
import io
import posixpath
import re
from datetime import datetime, timedelta
from xml.etree import ElementTree as ET
import zipfile

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import CellValue, Sheet, SheetColumn, SheetRow
from app.services.grid import default_column_name, normalize_cell_value, next_column_position, next_row_position

MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
MAIN = f"{{{MAIN_NS}}}"
REL = f"{{{REL_NS}}}"
PKG_REL = f"{{{PKG_REL_NS}}}"

BUILTIN_DATE_FORMAT_IDS = {
    14,
    15,
    16,
    17,
    22,
    27,
    28,
    29,
    30,
    31,
    32,
    33,
    34,
    35,
    36,
    45,
    46,
    47,
    50,
    51,
    52,
    53,
    54,
    55,
    56,
    57,
    58,
}


def export_sheet_csv(db: Session, sheet: Sheet) -> str:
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
    cells = db.scalars(select(CellValue).where(CellValue.sheet_id == sheet.id)).all()
    cell_map = {(cell.row_id, cell.column_id): cell.display_value for cell in cells}

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([column.name for column in columns])
    for row in rows:
        writer.writerow([cell_map.get((row.id, column.id), "") for column in columns])
    return buffer.getvalue()


def _has_data(row: list[object]) -> bool:
    return any(value is not None and str(value).strip() != "" for value in row)


def _is_empty_cell_value(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


def _sheet_has_data(cells: list[CellValue]) -> bool:
    return any(not _is_empty_cell_value(cell.value) for cell in cells)


def _unique_name(base_name: object, used_names: set[str]) -> str:
    base = str(base_name).strip() or "Column"
    name = base[:160]
    suffix = 2
    while name.lower() in used_names:
        suffix_text = f" {suffix}"
        name = f"{base[: 160 - len(suffix_text)]}{suffix_text}"
        suffix += 1
    used_names.add(name.lower())
    return name


def _normalized_header(raw_header: list[object]) -> list[str]:
    used_names: set[str] = set()
    return [
        _unique_name(str(name).strip() or default_column_name(index), used_names)
        for index, name in enumerate(raw_header)
    ]


def import_sheet_rows(db: Session, sheet: Sheet, rows: list[list[object]], user_id: str) -> dict[str, int]:
    if not rows:
        return {"columns": 0, "rows": 0, "cells": 0}

    header = _normalized_header(rows[0])
    data_rows = [raw_row for raw_row in rows[1:] if _has_data(raw_row)]
    existing_cells = db.scalars(select(CellValue).where(CellValue.sheet_id == sheet.id)).all()
    if not _sheet_has_data(existing_cells):
        return _import_into_blank_sheet(db, sheet, header, data_rows, user_id)

    existing_columns = db.scalars(
        select(SheetColumn)
        .where(SheetColumn.sheet_id == sheet.id, SheetColumn.deleted_at.is_(None))
        .order_by(SheetColumn.position)
    ).all()
    columns_by_name = {column.name: column for column in existing_columns}
    created_columns = 0

    for name in header:
        if name not in columns_by_name:
            column = SheetColumn(
                sheet_id=sheet.id,
                name=name,
                type="text",
                position=next_column_position(db, sheet.id),
                width=180,
                options={},
            )
            db.add(column)
            db.flush()
            columns_by_name[name] = column
            created_columns += 1

    edited_cells = 0
    for raw_row in data_rows:
        row = SheetRow(sheet_id=sheet.id, position=next_row_position(db, sheet.id))
        db.add(row)
        db.flush()
        for index, raw_value in enumerate(raw_row[: len(header)]):
            column = columns_by_name[header[index]]
            value, display_value = normalize_cell_value(column, raw_value)
            if value is None:
                continue
            db.add(
                CellValue(
                    sheet_id=sheet.id,
                    row_id=row.id,
                    column_id=column.id,
                    value=value,
                    display_value=display_value,
                    updated_by=user_id,
                )
            )
            edited_cells += 1

    sheet.sync_status = "queued"
    return {"columns": created_columns, "rows": len(data_rows), "cells": edited_cells}


def _import_into_blank_sheet(
    db: Session,
    sheet: Sheet,
    header: list[str],
    data_rows: list[list[object]],
    user_id: str,
) -> dict[str, int]:
    existing_columns = db.scalars(
        select(SheetColumn)
        .where(SheetColumn.sheet_id == sheet.id, SheetColumn.deleted_at.is_(None))
        .order_by(SheetColumn.position)
    ).all()
    existing_rows = db.scalars(
        select(SheetRow)
        .where(SheetRow.sheet_id == sheet.id, SheetRow.deleted_at.is_(None))
        .order_by(SheetRow.position)
    ).all()

    for index, column in enumerate(existing_columns):
        column.name = f"__import_{column.id.replace('-', '')[:24]}_{index}"
    db.flush()

    columns: list[SheetColumn] = []
    used_names: set[str] = set()
    created_columns = 0
    for index, header_name in enumerate(header):
        if index < len(existing_columns):
            column = existing_columns[index]
            column.name = _unique_name(header_name, used_names)
            column.type = "text"
            column.hidden = False
            column.position = index
            if column.width < 160:
                column.width = 180
        else:
            column = SheetColumn(
                sheet_id=sheet.id,
                name=_unique_name(header_name, used_names),
                type="text",
                position=index,
                width=180,
                options={},
            )
            db.add(column)
            db.flush()
            created_columns += 1
        columns.append(column)

    for index, column in enumerate(existing_columns[len(header) :], start=len(header)):
        column.name = _unique_name(default_column_name(index), used_names)
        column.hidden = False
        column.position = index

    db.execute(delete(CellValue).where(CellValue.sheet_id == sheet.id))

    edited_cells = 0
    for row_index, raw_row in enumerate(data_rows):
        if row_index < len(existing_rows):
            row = existing_rows[row_index]
            row.hidden = False
            row.position = row_index
        else:
            row = SheetRow(sheet_id=sheet.id, position=row_index)
            db.add(row)
            db.flush()
        for column_index, raw_value in enumerate(raw_row[: len(columns)]):
            column = columns[column_index]
            value, display_value = normalize_cell_value(column, raw_value)
            if value is None:
                continue
            db.add(
                CellValue(
                    sheet_id=sheet.id,
                    row_id=row.id,
                    column_id=column.id,
                    value=value,
                    display_value=display_value,
                    updated_by=user_id,
                )
            )
            edited_cells += 1

    sheet.sync_status = "queued"
    return {"columns": created_columns, "rows": len(data_rows), "cells": edited_cells}


def import_sheet_csv(db: Session, sheet: Sheet, csv_text: str, user_id: str) -> dict[str, int]:
    reader = csv.reader(io.StringIO(csv_text))
    return import_sheet_rows(db, sheet, list(reader), user_id)


def import_sheet_excel(db: Session, sheet: Sheet, workbook_bytes: bytes, user_id: str) -> dict[str, int]:
    rows = xlsx_rows(workbook_bytes)
    return import_sheet_rows(db, sheet, rows, user_id)


def csv_response_filename(sheet_name: str) -> str:
    safe_name = "".join(char.lower() if char.isalnum() else "-" for char in sheet_name)
    safe_name = "-".join(part for part in safe_name.split("-") if part) or "sheet"
    return f"{safe_name}.csv"


def xlsx_rows(workbook_bytes: bytes) -> list[list[object]]:
    try:
        with zipfile.ZipFile(io.BytesIO(workbook_bytes)) as archive:
            workbook = ET.fromstring(archive.read("xl/workbook.xml"))
            sheet_path = _first_sheet_path(archive, workbook)
            shared_strings = _shared_strings(archive)
            date_style_indexes = _date_style_indexes(archive)
            worksheet = ET.fromstring(archive.read(sheet_path))
    except (KeyError, ET.ParseError, zipfile.BadZipFile) as exc:
        raise ValueError("Upload a valid .xlsx workbook.") from exc

    rows: list[list[object]] = []
    for row_element in worksheet.findall(f".//{MAIN}sheetData/{MAIN}row"):
        values: list[object] = []
        for cell in row_element.findall(f"{MAIN}c"):
            reference = cell.attrib.get("r", "")
            column_index = _column_index_from_reference(reference)
            if column_index is None:
                continue
            while len(values) <= column_index:
                values.append("")
            values[column_index] = _xlsx_cell_value(cell, shared_strings, date_style_indexes)
        while values and (values[-1] is None or str(values[-1]).strip() == ""):
            values.pop()
        if values:
            rows.append(values)
    return rows


def _first_sheet_path(archive: zipfile.ZipFile, workbook: ET.Element) -> str:
    first_sheet = workbook.find(f".//{MAIN}sheets/{MAIN}sheet")
    if first_sheet is None:
        raise ValueError("Workbook does not contain a sheet.")
    relation_id = first_sheet.attrib.get(f"{REL}id")
    if not relation_id:
        raise ValueError("Workbook sheet is missing a relationship.")
    relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
    for relationship in relationships.findall(f"{PKG_REL}Relationship"):
        if relationship.attrib.get("Id") != relation_id:
            continue
        target = relationship.attrib.get("Target", "")
        if target.startswith("/"):
            return target.lstrip("/")
        return posixpath.normpath(posixpath.join("xl", target))
    raise ValueError("Workbook sheet relationship was not found.")


def _shared_strings(archive: zipfile.ZipFile) -> list[str]:
    try:
        root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
    except KeyError:
        return []
    strings: list[str] = []
    for item in root.findall(f"{MAIN}si"):
        strings.append("".join(text.text or "" for text in item.iter(f"{MAIN}t")))
    return strings


def _date_style_indexes(archive: zipfile.ZipFile) -> set[int]:
    try:
        root = ET.fromstring(archive.read("xl/styles.xml"))
    except KeyError:
        return set()
    custom_formats: dict[int, str] = {}
    for number_format in root.findall(f".//{MAIN}numFmts/{MAIN}numFmt"):
        fmt_id = number_format.attrib.get("numFmtId")
        if fmt_id and fmt_id.isdigit():
            custom_formats[int(fmt_id)] = number_format.attrib.get("formatCode", "")
    indexes: set[int] = set()
    cell_formats = root.find(f".//{MAIN}cellXfs")
    if cell_formats is None:
        return indexes
    for index, cell_format in enumerate(cell_formats.findall(f"{MAIN}xf")):
        fmt_id = cell_format.attrib.get("numFmtId", "")
        if not fmt_id.isdigit():
            continue
        number_format_id = int(fmt_id)
        if number_format_id in BUILTIN_DATE_FORMAT_IDS or _looks_like_date_format(
            custom_formats.get(number_format_id, "")
        ):
            indexes.add(index)
    return indexes


def _looks_like_date_format(format_code: str) -> bool:
    cleaned = re.sub(r'"[^"]*"|\[[^\]]*\]|\\.', "", format_code.lower())
    return any(token in cleaned for token in ("yy", "dd", "hh", "ss")) or "m/" in cleaned or "/m" in cleaned


def _column_index_from_reference(reference: str) -> int | None:
    match = re.match(r"([A-Za-z]+)", reference)
    if not match:
        return None
    index = 0
    for char in match.group(1).upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _xlsx_cell_value(cell: ET.Element, shared_strings: list[str], date_style_indexes: set[int]) -> object:
    cell_type = cell.attrib.get("t")
    value_element = cell.find(f"{MAIN}v")
    if cell_type == "inlineStr":
        inline = cell.find(f"{MAIN}is")
        return "".join(text.text or "" for text in inline.iter(f"{MAIN}t")) if inline is not None else ""
    if value_element is None:
        return ""
    raw_value = value_element.text or ""
    if cell_type == "s":
        try:
            return shared_strings[int(raw_value)]
        except (IndexError, ValueError):
            return raw_value
    if cell_type == "b":
        return "TRUE" if raw_value == "1" else "FALSE"
    if cell_type in {"str", "e"}:
        return raw_value
    style_index = cell.attrib.get("s")
    if style_index and style_index.isdigit() and int(style_index) in date_style_indexes:
        try:
            return _excel_serial_datetime(float(raw_value))
        except ValueError:
            return raw_value
    try:
        number = float(raw_value)
    except ValueError:
        return raw_value
    return int(number) if number.is_integer() else number


def _excel_serial_datetime(value: float) -> str:
    parsed = datetime(1899, 12, 30) + timedelta(days=value)
    if parsed.time() == datetime.min.time():
        return parsed.date().isoformat()
    return parsed.replace(microsecond=0).isoformat(sep=" ")
