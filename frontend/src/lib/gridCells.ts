import { GridCellKind, type EditableGridCell, type GridCell } from "@glideapps/glide-data-grid";

import type { CellFormatting, CellValue, SheetColumn } from "../types";

export function cellKey(rowId: string, columnId: string): string {
  return `${rowId}:${columnId}`;
}

export function columnLabel(index: number): string {
  let value = index + 1;
  let label = "";
  while (value > 0) {
    const remainder = (value - 1) % 26;
    label = String.fromCharCode(65 + remainder) + label;
    value = Math.floor((value - 1) / 26);
  }
  return label;
}

export function cellReference(columnIndex: number, rowIndex: number): string {
  return `${columnLabel(columnIndex)}${rowIndex + 1}`;
}

export function columnIndexFromLabel(label: string): number {
  let value = 0;
  for (const character of label.toUpperCase()) {
    const code = character.charCodeAt(0);
    if (code < 65 || code > 90) return -1;
    value = value * 26 + (code - 64);
  }
  return value - 1;
}

export function parseCellReference(value: string): { rowIndex: number; columnIndex: number } | null {
  const match = value.trim().match(/^\$?([A-Za-z]+)\$?([1-9][0-9]*)$/);
  if (!match) return null;
  const columnIndex = columnIndexFromLabel(match[1]);
  const rowIndex = Number(match[2]) - 1;
  if (columnIndex < 0 || rowIndex < 0) return null;
  return { rowIndex, columnIndex };
}

export function defaultColumnName(index: number): string {
  return `Column ${columnLabel(index)}`;
}

export function clampColumnWidth(width: number): number {
  if (!Number.isFinite(width)) return 160;
  return Math.round(Math.max(80, Math.min(480, width)));
}

export function clampRowHeight(height: number): number {
  if (!Number.isFinite(height)) return 38;
  return Math.round(Math.max(24, Math.min(220, height)));
}

export function rawCellValue(cell?: CellValue): string {
  if (!cell || cell.value === null || cell.value === undefined) return "";
  return String(cell.value);
}

export function normalizeFormatting(formatting?: CellFormatting | Record<string, unknown> | null): CellFormatting {
  const textColor = normalizeColor(formatting?.textColor);
  const backgroundColor = normalizeColor(formatting?.backgroundColor);
  const horizontalAlign = normalizeHorizontalAlign(formatting?.horizontalAlign);
  return {
    ...(formatting?.bold ? { bold: true } : {}),
    ...(formatting?.italic ? { italic: true } : {}),
    ...(formatting?.underline ? { underline: true } : {}),
    ...(textColor ? { textColor } : {}),
    ...(backgroundColor ? { backgroundColor } : {}),
    ...(horizontalAlign ? { horizontalAlign } : {}),
    ...(formatting?.wrapText ? { wrapText: true } : {})
  };
}

function normalizeColor(value: unknown): string {
  const color = String(value || "").trim();
  return /^#[0-9a-fA-F]{6}$/.test(color) ? color.toLowerCase() : "";
}

function normalizeHorizontalAlign(value: unknown): "left" | "center" | "right" | "" {
  const alignment = String(value || "").trim().toLowerCase();
  return alignment === "left" || alignment === "center" || alignment === "right" ? alignment : "";
}

export function sameFormatting(
  left?: CellFormatting | Record<string, unknown> | null,
  right?: CellFormatting | Record<string, unknown> | null
): boolean {
  const leftFormatting = normalizeFormatting(left);
  const rightFormatting = normalizeFormatting(right);
  return (
    Boolean(leftFormatting.bold) === Boolean(rightFormatting.bold) &&
    Boolean(leftFormatting.italic) === Boolean(rightFormatting.italic) &&
    Boolean(leftFormatting.underline) === Boolean(rightFormatting.underline) &&
    normalizeColor(leftFormatting.textColor) === normalizeColor(rightFormatting.textColor) &&
    normalizeColor(leftFormatting.backgroundColor) === normalizeColor(rightFormatting.backgroundColor) &&
    normalizeHorizontalAlign(leftFormatting.horizontalAlign) === normalizeHorizontalAlign(rightFormatting.horizontalAlign) &&
    Boolean(leftFormatting.wrapText) === Boolean(rightFormatting.wrapText)
  );
}

function themeOverrideForFormatting(formatting: CellFormatting) {
  const fontStyle = `${formatting.italic ? "italic " : ""}${formatting.bold ? "bold " : ""}13px`;
  return {
    ...(formatting.bold || formatting.italic ? { baseFontStyle: fontStyle } : {}),
    ...(formatting.underline ? { textHeader: "#0d766e", accentLight: "rgba(13, 118, 110, 0.16)" } : {}),
    ...(formatting.textColor ? { textDark: formatting.textColor } : {}),
    ...(formatting.backgroundColor ? { bgCell: formatting.backgroundColor } : {})
  };
}

export function toGridCell(column: SheetColumn, cell?: CellValue): GridCell {
  const value = cell?.value;
  const displayValue = cell?.display_value ?? "";
  const formatting = normalizeFormatting(cell?.formatting);
  const themeOverride = themeOverrideForFormatting(formatting);

  if (column.type === "checkbox") {
    return {
      kind: GridCellKind.Boolean,
      data: Boolean(value),
      allowOverlay: true,
      themeOverride
    };
  }

  if (["number", "float"].includes(column.type)) {
    const numberValue = typeof value === "number" ? value : Number(value);
    return {
      kind: GridCellKind.Number,
      data: Number.isFinite(numberValue) ? numberValue : undefined,
      displayData: displayValue,
      allowOverlay: true,
      themeOverride
    };
  }

  if (["url", "email"].includes(column.type)) {
    return {
      kind: GridCellKind.Uri,
      data: displayValue,
      allowOverlay: true,
      themeOverride
    };
  }

  return {
    kind: GridCellKind.Text,
    data: displayValue,
    displayData: displayValue,
    allowOverlay: true,
    themeOverride
  };
}

export function valueFromGridCell(column: SheetColumn, cell: EditableGridCell): unknown {
  if (cell.kind === GridCellKind.Boolean) {
    return cell.data;
  }
  if (cell.kind === GridCellKind.Number) {
    return cell.data ?? null;
  }
  if ("data" in cell) {
    if (Array.isArray(cell.data)) {
      return column.type === "multi-select" ? cell.data : cell.data.join(", ");
    }
    return cell.data;
  }
  return null;
}
