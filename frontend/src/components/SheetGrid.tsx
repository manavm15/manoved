import {
  CompactSelection,
  DataEditor,
  GridCellKind,
  type EditableGridCell,
  type GridColumn,
  type GridSelection,
  type Item
} from "@glideapps/glide-data-grid";
import { useEffect, useMemo, useState } from "react";

import { cellKey, cellReference, clampColumnWidth, rawCellValue, toGridCell, valueFromGridCell } from "../lib/gridCells";
import type { ActiveCellSelection, CellEdit, CellSelectionTarget, CellValue, GridData, PresenceUser } from "../types";

interface SelectionRange {
  x: number;
  y: number;
  width: number;
  height: number;
}

interface CellJumpCommand {
  rowIndex: number;
  columnIndex: number;
  requestId: number;
}

interface SheetGridProps {
  grid: GridData;
  search: string;
  sortColumnId: string;
  sortDirection: "asc" | "desc";
  viewHiddenColumnIds: string[];
  freezeFirstColumn: boolean;
  presence: PresenceUser[];
  cellJump: CellJumpCommand | null;
  onCellsEdited: (edits: CellEdit[]) => Promise<void>;
  onActiveCellChange: (selection: ActiveCellSelection | null) => void;
  onSelectionCellsChange: (targets: CellSelectionTarget[]) => void;
  onColumnWidthChanged: (columnId: string, width: number) => Promise<void>;
}

export function SheetGrid({
  grid,
  search,
  sortColumnId,
  sortDirection,
  viewHiddenColumnIds,
  freezeFirstColumn,
  presence,
  cellJump,
  onCellsEdited,
  onActiveCellChange,
  onSelectionCellsChange,
  onColumnWidthChanged
}: SheetGridProps): JSX.Element {
  const [gridSelection, setGridSelection] = useState<GridSelection>({
    columns: CompactSelection.empty(),
    rows: CompactSelection.empty()
  });
  const [columnWidthOverrides, setColumnWidthOverrides] = useState<Record<string, number>>({});

  const cellMap = useMemo(() => {
    return new Map(grid.cells.map((cell) => [cellKey(cell.row_id, cell.column_id), cell]));
  }, [grid.cells]);

  const visibleColumns = useMemo(() => {
    const viewHidden = new Set(viewHiddenColumnIds);
    return grid.columns.filter((column) => !column.hidden && !viewHidden.has(column.id));
  }, [grid.columns, viewHiddenColumnIds]);

  const visibleRows = useMemo(() => {
    const lowerSearch = search.trim().toLowerCase();
    let rows = grid.rows.filter((row) => !row.hidden);
    if (lowerSearch) {
      rows = rows.filter((row) =>
        visibleColumns.some((column) =>
          (cellMap.get(cellKey(row.id, column.id))?.display_value || "")
            .toLowerCase()
            .includes(lowerSearch)
        )
      );
    }
    if (sortColumnId) {
      rows = [...rows].sort((left, right) => {
        const leftValue = cellMap.get(cellKey(left.id, sortColumnId))?.display_value || "";
        const rightValue = cellMap.get(cellKey(right.id, sortColumnId))?.display_value || "";
        const result = leftValue.localeCompare(rightValue, undefined, { numeric: true, sensitivity: "base" });
        return sortDirection === "desc" ? -result : result;
      });
    }
    return rows;
  }, [cellMap, grid.rows, search, sortColumnId, sortDirection, visibleColumns]);

  const columns = useMemo<GridColumn[]>(
    () =>
      visibleColumns.map((column) => ({
        id: column.id,
        title: column.name,
        width: columnWidthOverrides[column.id] || column.width,
        hasMenu: true
      })),
    [columnWidthOverrides, visibleColumns]
  );

  const applyEdits = async (edits: Array<{ location: Item; value: EditableGridCell }>) => {
    const updates: CellEdit[] = edits
      .map(({ location, value }) => {
        const [columnIndex, rowIndex] = location;
        const row = visibleRows[rowIndex];
        const column = visibleColumns[columnIndex];
        if (!row || !column) return null;
        return {
          row_id: row.id,
          column_id: column.id,
          value: valueFromGridCell(column, value)
        };
      })
      .filter((edit): edit is CellEdit => edit !== null);

    if (updates.length > 0) {
      await onCellsEdited(updates);
    }
  };

  const compactSelectionIndexes = (selection: unknown, maxLength: number): number[] => {
    const candidate = selection as {
      toArray?: () => number[];
      hasIndex?: (index: number) => boolean;
    };
    if (typeof candidate?.toArray === "function") {
      return candidate.toArray().filter((index) => index >= 0 && index < maxLength);
    }
    if (typeof candidate?.hasIndex === "function") {
      return Array.from({ length: maxLength }, (_, index) => index).filter((index) => candidate.hasIndex?.(index));
    }
    return [];
  };

  const selectedCellTargets = (nextSelection: GridSelection): CellSelectionTarget[] => {
    const targets = new Map<string, CellSelectionTarget>();
    const addCell = (columnIndex: number, rowIndex: number) => {
      const row = visibleRows[rowIndex];
      const column = visibleColumns[columnIndex];
      if (!row || !column) return;
      targets.set(`${row.id}:${column.id}`, { row_id: row.id, column_id: column.id });
    };
    const addRange = (range?: SelectionRange) => {
      if (!range) return;
      const width = Math.max(1, range.width || 1);
      const height = Math.max(1, range.height || 1);
      for (let rowIndex = range.y; rowIndex < range.y + height; rowIndex += 1) {
        for (let columnIndex = range.x; columnIndex < range.x + width; columnIndex += 1) {
          addCell(columnIndex, rowIndex);
        }
      }
    };
    const current = nextSelection.current as
      | { cell?: Item; range?: SelectionRange; rangeStack?: SelectionRange[] }
      | undefined;

    addRange(current?.range);
    for (const range of current?.rangeStack || []) {
      addRange(range);
    }
    for (const rowIndex of compactSelectionIndexes(nextSelection.rows, visibleRows.length)) {
      for (let columnIndex = 0; columnIndex < visibleColumns.length; columnIndex += 1) {
        addCell(columnIndex, rowIndex);
      }
    }
    for (const columnIndex of compactSelectionIndexes(nextSelection.columns, visibleColumns.length)) {
      for (let rowIndex = 0; rowIndex < visibleRows.length; rowIndex += 1) {
        addCell(columnIndex, rowIndex);
      }
    }
    if (!targets.size && current?.cell) {
      const [columnIndex, rowIndex] = current.cell;
      addCell(columnIndex, rowIndex);
    }
    return [...targets.values()];
  };

  const selectionForCell = (columnIndex: number, rowIndex: number): GridSelection =>
    ({
      columns: CompactSelection.empty(),
      rows: CompactSelection.empty(),
      current: {
        cell: [columnIndex, rowIndex] as Item,
        range: { x: columnIndex, y: rowIndex, width: 1, height: 1 },
        rangeStack: []
      }
    }) as GridSelection;

  const activeSelectionFromCell = (cell?: Item): ActiveCellSelection | null => {
    if (!cell) return null;
    const [columnIndex, rowIndex] = cell;
    const row = visibleRows[rowIndex];
    const column = visibleColumns[columnIndex];
    if (!row || !column) return null;
    return {
      row_id: row.id,
      column_id: column.id,
      reference: cellReference(columnIndex, rowIndex),
      value: rawCellValue(cellMap.get(cellKey(row.id, column.id))),
      row_index: rowIndex,
      column_index: columnIndex
    };
  };

  const publishSelection = (nextSelection: GridSelection) => {
    onSelectionCellsChange(selectedCellTargets(nextSelection));
    onActiveCellChange(activeSelectionFromCell(nextSelection.current?.cell));
  };

  const selectionStats = useMemo(() => {
    const targets = selectedCellTargets(gridSelection);
    if (targets.length <= 1) return null;
    const numbers = targets
      .map((target) => {
        const value = rawCellValue(cellMap.get(cellKey(target.row_id, target.column_id))).replace(/[$,]/g, "").trim();
        if (!value) return null;
        const numericValue = Number(value);
        return Number.isFinite(numericValue) ? numericValue : null;
      })
      .filter((value): value is number => value !== null);
    if (!numbers.length) return { selected: targets.length };
    const sum = numbers.reduce((total, value) => total + value, 0);
    return {
      selected: targets.length,
      sum,
      average: sum / numbers.length,
      min: Math.min(...numbers),
      max: Math.max(...numbers)
    };
  }, [cellMap, gridSelection, selectedCellTargets]);

  const formatStatNumber = (value: number): string =>
    Number.isInteger(value) ? String(value) : value.toLocaleString(undefined, { maximumFractionDigits: 8 });

  const handleSelectionChange = (nextSelection: GridSelection | undefined) => {
    if (!nextSelection) {
      setGridSelection({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
      onActiveCellChange(null);
      onSelectionCellsChange([]);
      return;
    }
    setGridSelection(nextSelection);
    publishSelection(nextSelection);
  };

  useEffect(() => {
    if (!cellJump) return;
    if (!visibleRows[cellJump.rowIndex] || !visibleColumns[cellJump.columnIndex]) return;
    const nextSelection = selectionForCell(cellJump.columnIndex, cellJump.rowIndex);
    setGridSelection(nextSelection);
    publishSelection(nextSelection);
  }, [cellJump?.requestId]);

  const getCell = ([columnIndex, rowIndex]: Item) => {
    const row = visibleRows[rowIndex];
    const column = visibleColumns[columnIndex];
    if (!row || !column) {
      return {
        kind: GridCellKind.Loading,
        allowOverlay: false
      };
    }
    return toGridCell(column, cellMap.get(cellKey(row.id, column.id)) as CellValue | undefined);
  };

  const setColumnWidthOverride = (columnIndex: number, width: number) => {
    const column = visibleColumns[columnIndex];
    if (!column) return;
    setColumnWidthOverrides((current) => ({
      ...current,
      [column.id]: clampColumnWidth(width)
    }));
  };

  const persistColumnWidth = (columnIndex: number, width: number) => {
    const column = visibleColumns[columnIndex];
    if (!column) return;
    const nextWidth = clampColumnWidth(width);
    setColumnWidthOverrides((current) => ({
      ...current,
      [column.id]: nextWidth
    }));
    void onColumnWidthChanged(column.id, nextWidth);
  };

  return (
    <div className="grid-wrap">
      <div className="grid-meta">
        <span>{visibleRows.length} rows</span>
        <span>{visibleColumns.length} columns</span>
        <span>{presence.length} active</span>
        {selectionStats ? (
          <span className="selection-stats">
            <span>{selectionStats.selected} selected</span>
            {"sum" in selectionStats ? (
              <>
                <span>sum {formatStatNumber(selectionStats.sum)}</span>
                <span>avg {formatStatNumber(selectionStats.average)}</span>
                <span>min {formatStatNumber(selectionStats.min)}</span>
                <span>max {formatStatNumber(selectionStats.max)}</span>
              </>
            ) : null}
          </span>
        ) : null}
      </div>
      <DataEditor
        columns={columns}
        rows={visibleRows.length}
        getCellContent={getCell}
        minColumnWidth={80}
        maxColumnWidth={480}
        gridSelection={gridSelection}
        onGridSelectionChange={handleSelectionChange}
        onSelectionCleared={() => {
          setGridSelection({ columns: CompactSelection.empty(), rows: CompactSelection.empty() });
          onActiveCellChange(null);
          onSelectionCellsChange([]);
        }}
        onCellEdited={(location, value) => {
          void applyEdits([{ location, value }]);
        }}
        onCellsEdited={(values) => {
          void applyEdits([...values]);
          return true;
        }}
        onColumnResize={(_column, newSize, columnIndex) => {
          setColumnWidthOverride(columnIndex, newSize);
        }}
        onColumnResizeEnd={(_column, newSize, columnIndex) => {
          persistColumnWidth(columnIndex, newSize);
        }}
        getCellsForSelection
        freezeColumns={freezeFirstColumn && visibleColumns.length > 0 ? 1 : 0}
        fixedShadowX={freezeFirstColumn}
        rowHeight={(rowIndex) => visibleRows[rowIndex]?.height || 38}
        rowMarkers="both"
        smoothScrollX
        smoothScrollY
        width="100%"
        height="100%"
      />
    </div>
  );
}
