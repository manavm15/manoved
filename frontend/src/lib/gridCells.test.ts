import { GridCellKind } from "@glideapps/glide-data-grid";
import { describe, expect, it } from "vitest";

import {
  cellReference,
  clampColumnWidth,
  clampRowHeight,
  columnLabel,
  defaultColumnName,
  normalizeFormatting,
  rawCellValue,
  sameFormatting,
  toGridCell,
  valueFromGridCell
} from "./gridCells";
import type { SheetColumn } from "../types";

const column = (type: SheetColumn["type"]): SheetColumn => ({
  id: "col-1",
  name: "Column",
  type,
  position: 0,
  width: 160,
  options: {},
  required: false,
  hidden: false
});

describe("grid cell conversion", () => {
  it("creates spreadsheet references", () => {
    expect(columnLabel(0)).toBe("A");
    expect(columnLabel(27)).toBe("AB");
    expect(defaultColumnName(0)).toBe("Column A");
    expect(cellReference(2, 4)).toBe("C5");
  });

  it("clamps persisted column widths to backend limits", () => {
    expect(clampColumnWidth(42)).toBe(80);
    expect(clampColumnWidth(260.4)).toBe(260);
    expect(clampColumnWidth(999)).toBe(480);
    expect(clampColumnWidth(Number.NaN)).toBe(160);
  });

  it("clamps persisted row heights to backend limits", () => {
    expect(clampRowHeight(12)).toBe(24);
    expect(clampRowHeight(42.7)).toBe(43);
    expect(clampRowHeight(999)).toBe(220);
    expect(clampRowHeight(Number.NaN)).toBe(38);
  });

  it("keeps the raw formula value for formula editing", () => {
    expect(
      rawCellValue({
        id: "cell-2",
        row_id: "row-1",
        column_id: "col-1",
        value: "=A1+B1",
        display_value: "12",
        formatting: {},
        version: 1,
        updated_at: new Date().toISOString()
      })
    ).toBe("=A1+B1");
  });

  it("normalizes supported formatting flags", () => {
    expect(normalizeFormatting({ bold: true, italic: 1, textColor: "#0D766E", horizontalAlign: "CENTER", wrapText: true, color: "red" })).toEqual({
      bold: true,
      italic: true,
      textColor: "#0d766e",
      horizontalAlign: "center",
      wrapText: true
    });
    expect(sameFormatting({ bold: true }, { bold: true, italic: false })).toBe(true);
    expect(sameFormatting({ underline: true }, {})).toBe(false);
    expect(sameFormatting({ backgroundColor: "#fff7cc" }, { backgroundColor: "#FFF7CC" })).toBe(true);
    expect(sameFormatting({ horizontalAlign: "right" }, { horizontalAlign: "left" })).toBe(false);
    expect(sameFormatting({ wrapText: true }, {})).toBe(false);
  });

  it("renders text cells", () => {
    const cell = toGridCell(column("text"), {
      id: "cell-1",
      row_id: "row-1",
      column_id: "col-1",
      value: "Alpha",
      display_value: "Alpha",
      formatting: {},
      version: 1,
      updated_at: new Date().toISOString()
    });
    expect(cell.kind).toBe(GridCellKind.Text);
  });

  it("extracts boolean edits", () => {
    expect(
      valueFromGridCell(column("checkbox"), {
        kind: GridCellKind.Boolean,
        data: true,
        allowOverlay: true
      })
    ).toBe(true);
  });
});
