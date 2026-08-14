import html
import io
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CellValue, Sheet, SheetColumn, SheetRow


@dataclass(frozen=True)
class SheetExport:
    headers: list[str]
    rows: list[list[str]]
    column_widths: list[int]
    row_heights: list[int]
    formats: list[list[dict[str, Any]]]


class XlsxStyleRegistry:
    def __init__(self) -> None:
        self.fonts = [_font_xml({}), _font_xml({"bold": True})]
        self.fills = [_fill_xml(None), '<fill><patternFill patternType="gray125"/></fill>', _fill_xml("#eaf3f8")]
        self.font_ids = {self._font_key({}): 0, self._font_key({"bold": True}): 1}
        self.fill_ids = {"": 0, "#eaf3f8": 2}
        self.xfs = [
            '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>',
            '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>',
        ]
        self.style_ids: dict[tuple[int, int, str, bool], int] = {(0, 0, "", False): 0, (1, 2, "", False): 1}

    def style_id(self, formatting: dict[str, Any]) -> int:
        normalized = _normalize_export_formatting(formatting)
        if not normalized:
            return 0
        font_id = self._font_id(normalized)
        fill_id = self._fill_id(normalized.get("backgroundColor"))
        horizontal_align = _normalize_horizontal_align(normalized.get("horizontalAlign"))
        wrap_text = bool(normalized.get("wrapText"))
        if font_id == 0 and fill_id == 0 and not horizontal_align and not wrap_text:
            return 0
        key = (font_id, fill_id, horizontal_align, wrap_text)
        existing = self.style_ids.get(key)
        if existing is not None:
            return existing
        attributes = [f'fontId="{font_id}"', f'fillId="{fill_id}"', 'borderId="1"', 'xfId="0"', 'applyBorder="1"']
        if font_id:
            attributes.append('applyFont="1"')
        if fill_id:
            attributes.append('applyFill="1"')
        if horizontal_align or wrap_text:
            attributes.append('applyAlignment="1"')
            alignment_attrs = []
            if horizontal_align:
                alignment_attrs.append(f'horizontal="{horizontal_align}"')
            if wrap_text:
                alignment_attrs.append('wrapText="1"')
            self.xfs.append(f'<xf numFmtId="0" {" ".join(attributes)}><alignment {" ".join(alignment_attrs)}/></xf>')
        else:
            self.xfs.append(f'<xf numFmtId="0" {" ".join(attributes)}/>')
        style_id = len(self.xfs) - 1
        self.style_ids[key] = style_id
        return style_id

    def styles_xml(self) -> str:
        return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="{len(self.fonts)}">{"".join(self.fonts)}</fonts><fills count="{len(self.fills)}">{"".join(self.fills)}</fills><borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left style="thin"><color rgb="FFD9E1EC"/></left><right style="thin"><color rgb="FFD9E1EC"/></right><top style="thin"><color rgb="FFD9E1EC"/></top><bottom style="thin"><color rgb="FFD9E1EC"/></bottom><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="{len(self.xfs)}">{"".join(self.xfs)}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"""

    def _font_key(self, formatting: dict[str, Any]) -> tuple[bool, bool, bool, str]:
        return (
            bool(formatting.get("bold")),
            bool(formatting.get("italic")),
            bool(formatting.get("underline")),
            _normalize_hex_color(formatting.get("textColor")),
        )

    def _font_id(self, formatting: dict[str, Any]) -> int:
        key = self._font_key(formatting)
        existing = self.font_ids.get(key)
        if existing is not None:
            return existing
        self.fonts.append(_font_xml(formatting))
        font_id = len(self.fonts) - 1
        self.font_ids[key] = font_id
        return font_id

    def _fill_id(self, value: Any) -> int:
        color = _normalize_hex_color(value)
        if not color:
            return 0
        existing = self.fill_ids.get(color)
        if existing is not None:
            return existing
        self.fills.append(_fill_xml(color))
        fill_id = len(self.fills) - 1
        self.fill_ids[color] = fill_id
        return fill_id


def safe_export_filename(sheet_name: str, extension: str) -> str:
    safe_name = "".join(char.lower() if char.isalnum() else "-" for char in sheet_name)
    safe_name = "-".join(part for part in safe_name.split("-") if part) or "sheet"
    return f"{safe_name}.{extension}"


def sheet_export_data(db: Session, sheet: Sheet) -> SheetExport:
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
    format_map = {(cell.row_id, cell.column_id): cell.formatting or {} for cell in cells}
    return SheetExport(
        headers=[column.name for column in columns],
        rows=[[cell_map.get((row.id, column.id), "") for column in columns] for row in rows],
        column_widths=[column.width for column in columns],
        row_heights=[row.height for row in rows],
        formats=[
            [format_map.get((row.id, column.id), {}) for column in columns]
            for row in rows
        ],
    )


def export_sheet_xlsx(db: Session, sheet: Sheet) -> bytes:
    export = sheet_export_data(db, sheet)
    sheet_name = _xlsx_sheet_name(sheet.name)
    workbook_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{html.escape(sheet_name)}" sheetId="1" r:id="rId1"/></sheets></workbook>"""
    workbook_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>"""
    root_rels = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/><Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/></Relationships>"""
    content_types = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/><Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/></Types>"""
    created_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    core_xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"><dc:title>{html.escape(sheet.name)}</dc:title><dc:creator>SmartPage</dc:creator><dcterms:created xsi:type="dcterms:W3CDTF">{created_at}</dcterms:created></cp:coreProperties>"""
    app_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes"><Application>SmartPage</Application></Properties>"""
    style_registry = XlsxStyleRegistry()
    worksheet_xml = _worksheet_xml(export, style_registry)
    styles_xml = style_registry.styles_xml()

    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content_types)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", workbook_rels)
        archive.writestr("xl/worksheets/sheet1.xml", worksheet_xml)
        archive.writestr("xl/styles.xml", styles_xml)
        archive.writestr("docProps/core.xml", core_xml)
        archive.writestr("docProps/app.xml", app_xml)
    return output.getvalue()


def export_sheet_pdf(db: Session, sheet: Sheet) -> bytes:
    export = sheet_export_data(db, sheet)
    lines = [sheet.name, "", _pdf_row(export.headers), "-" * 108]
    lines.extend(_pdf_row(row) for row in export.rows)
    pages = list(_chunks([line[:112] for line in lines], 48)) or [[""]]
    return _build_pdf(pages)


def _worksheet_xml(export: SheetExport, style_registry: XlsxStyleRegistry) -> str:
    rows = [export.headers, *export.rows]
    row_heights = [32, *export.row_heights]
    row_formats = [[{} for _ in export.headers], *export.formats]
    cols_xml = "".join(
        f'<col min="{index + 1}" max="{index + 1}" width="{_xlsx_column_width(width)}" customWidth="1"/>'
        for index, width in enumerate(export.column_widths)
    )
    row_xml = []
    for row_index, row in enumerate(rows, start=1):
        cells = []
        for column_index, value in enumerate(row):
            cell_ref = f"{_xlsx_column_ref(column_index)}{row_index}"
            text = html.escape(str(value), quote=False)
            style_id = 1 if row_index == 1 else style_registry.style_id(row_formats[row_index - 1][column_index])
            style_attr = f' s="{style_id}"' if style_id else ""
            cells.append(f'<c r="{cell_ref}"{style_attr} t="inlineStr"><is><t>{text}</t></is></c>')
        height = row_heights[row_index - 1] if row_index - 1 < len(row_heights) else 38
        row_xml.append(
            f'<row r="{row_index}" ht="{_xlsx_row_height(height)}" customHeight="1">{"".join(cells)}</row>'
        )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><cols>{cols_xml}</cols><sheetData>{"".join(row_xml)}</sheetData></worksheet>"""


def _styles_xml() -> str:
    fonts = [_font_xml({}), _font_xml({"bold": True})]
    fonts.extend(_font_xml(_formatting_from_mask(mask)) for mask in range(1, 8))
    xfs = [
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1"/>',
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1"/>',
    ]
    xfs.extend(
        f'<xf numFmtId="0" fontId="{mask + 1}" fillId="0" borderId="1" xfId="0" applyFont="1" applyBorder="1"/>'
        for mask in range(1, 8)
    )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="{len(fonts)}">{"".join(fonts)}</fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FFEAF3F8"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border><border><left style="thin"><color rgb="FFD9E1EC"/></left><right style="thin"><color rgb="FFD9E1EC"/></right><top style="thin"><color rgb="FFD9E1EC"/></top><bottom style="thin"><color rgb="FFD9E1EC"/></bottom><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="{len(xfs)}">{"".join(xfs)}</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>"""


def _normalize_hex_color(value: Any) -> str:
    color = str(value or "").strip().lstrip("#")
    if len(color) == 6 and all(character in "0123456789abcdefABCDEF" for character in color):
        return f"#{color.lower()}"
    return ""


def _normalize_horizontal_align(value: Any) -> str:
    alignment = str(value or "").strip().lower()
    return alignment if alignment in {"left", "center", "right"} else ""


def _normalize_export_formatting(formatting: dict[str, Any]) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key in ("bold", "italic", "underline"):
        if formatting.get(key):
            normalized[key] = True
    for key in ("textColor", "backgroundColor"):
        color = _normalize_hex_color(formatting.get(key))
        if color:
            normalized[key] = color
    horizontal_align = _normalize_horizontal_align(formatting.get("horizontalAlign"))
    if horizontal_align:
        normalized["horizontalAlign"] = horizontal_align
    if formatting.get("wrapText"):
        normalized["wrapText"] = True
    return normalized


def _fill_xml(color: str | None) -> str:
    normalized = _normalize_hex_color(color)
    if not normalized:
        return "<fill><patternFill patternType=\"none\"/></fill>"
    return (
        '<fill><patternFill patternType="solid">'
        f'<fgColor rgb="FF{normalized[1:].upper()}"/><bgColor indexed="64"/>'
        "</patternFill></fill>"
    )


def _font_xml(formatting: dict[str, Any]) -> str:
    parts = []
    if formatting.get("bold"):
        parts.append("<b/>")
    if formatting.get("italic"):
        parts.append("<i/>")
    if formatting.get("underline"):
        parts.append("<u/>")
    text_color = _normalize_hex_color(formatting.get("textColor"))
    if text_color:
        parts.append(f'<color rgb="FF{text_color[1:].upper()}"/>')
    parts.extend(['<sz val="11"/>', '<name val="Calibri"/>', '<family val="2"/>', '<scheme val="minor"/>'])
    return f"<font>{''.join(parts)}</font>"


def _formatting_from_mask(mask: int) -> dict[str, bool]:
    return {
        "bold": bool(mask & 1),
        "italic": bool(mask & 2),
        "underline": bool(mask & 4),
    }


def _format_style_id(formatting: dict[str, Any]) -> int:
    mask = 0
    if formatting.get("bold"):
        mask |= 1
    if formatting.get("italic"):
        mask |= 2
    if formatting.get("underline"):
        mask |= 4
    return 1 + mask if mask else 0


def _xlsx_column_width(width: int) -> str:
    excel_width = max(8.0, min(80.0, round((width or 180) / 7, 2)))
    return f"{excel_width:g}"


def _xlsx_row_height(height: int) -> str:
    points = max(18.0, min(165.0, round((height or 38) * 0.75, 2)))
    return f"{points:g}"


def _xlsx_sheet_name(sheet_name: str) -> str:
    cleaned = "".join("_" if character in r'[]:*?/\\' else character for character in sheet_name).strip()
    return (cleaned or "Sheet1")[:31]


def _xlsx_column_ref(index: int) -> str:
    index += 1
    label = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        label = chr(65 + remainder) + label
    return label


def _pdf_row(values: list[str]) -> str:
    return " | ".join(str(value)[:24].ljust(24) for value in values)


def _chunks(lines: list[str], size: int) -> Iterable[list[str]]:
    for index in range(0, len(lines), size):
        yield lines[index : index + size]


def _pdf_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf(pages: list[list[str]]) -> bytes:
    objects: list[bytes] = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    font_id = 3 + (2 * len(pages))
    kids = " ".join(f"{3 + (index * 2)} 0 R" for index in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>".encode("latin-1"))
    for page_index, page_lines in enumerate(pages):
        page_id = 3 + (page_index * 2)
        content_id = page_id + 1
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 {font_id} 0 R >> >> /Contents {content_id} 0 R >>".encode(
                "latin-1"
            )
        )
        text = "BT /F1 10 Tf 36 756 Td 14 TL\n"
        for line in page_lines:
            text += f"({_pdf_escape(line)}) Tj T*\n"
        text += "ET"
        content = text.encode("latin-1", errors="replace")
        objects.append(b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    output = io.BytesIO()
    output.write(b"%PDF-1.4\n")
    offsets = [0]
    for object_id, payload in enumerate(objects, start=1):
        offsets.append(output.tell())
        output.write(f"{object_id} 0 obj\n".encode("ascii"))
        output.write(payload)
        output.write(b"\nendobj\n")
    xref_start = output.tell()
    output.write(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    output.write(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        output.write(f"{offset:010d} 00000 n \n".encode("ascii"))
    output.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return output.getvalue()
