import {
  SignedIn,
  SignedOut,
  SignInButton,
  UserButton,
  useAuth,
  useOrganization,
  useUser
} from "@clerk/clerk-react";
import {
  ArrowDownUp,
  Bold,
  CheckCircle2,
  CloudUpload,
  Download,
  FileSpreadsheet,
  Filter,
  FolderPlus,
  Italic,
  Loader2,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Rows3,
  Save,
  Search,
  Redo2,
  Undo2,
  Underline,
  Upload,
  Wifi,
  WifiOff
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { SmartPageApi } from "./api/client";
import { SheetGrid } from "./components/SheetGrid";
import { useRealtime } from "./hooks/useRealtime";
import {
  cellKey,
  cellReference,
  clampRowHeight,
  defaultColumnName,
  normalizeFormatting,
  parseCellReference,
  rawCellValue,
  sameFormatting
} from "./lib/gridCells";
import type {
  ActiveCellSelection,
  CellEdit,
  CellFormatting,
  CellSelectionTarget,
  CellValue,
  ColumnType,
  CurrentUser,
  GridData,
  PresenceActiveCell,
  PresenceUser,
  Sheet,
  SyncTarget,
  Workspace as WorkspaceScope
} from "./types";

interface AppProps {
  authMode: "clerk" | "mock";
}

function SmartPageLogo(): JSX.Element {
  return (
    <span className="brand-logo" aria-hidden="true">
      <svg viewBox="0 0 32 32">
        <rect x="5" y="6" width="18" height="20" rx="4" fill="#ffffff" opacity="0.96" />
        <path d="M20 6h2.2c2.1 0 3.8 1.7 3.8 3.8V12h-6V6z" fill="#75d7cf" />
        <path d="M9 12h12M9 17h14M9 22h10" stroke="#172033" strokeWidth="1.7" strokeLinecap="round" />
        <path d="M13 10v14M18 10v14" stroke="#0d766e" strokeWidth="1.5" strokeLinecap="round" />
        <circle cx="24" cy="23" r="3.6" fill="#ffbf5f" />
      </svg>
    </span>
  );
}

export function App({ authMode }: AppProps): JSX.Element {
  if (authMode === "clerk") {
    return (
      <>
        <SignedOut>
          <div className="signed-out">
            <div>
              <h1>SmartPage</h1>
              <p>Sign in to open your workspace.</p>
            </div>
            <SignInButton mode="modal">
              <button className="primary-button">Sign in</button>
            </SignInButton>
          </div>
        </SignedOut>
        <SignedIn>
          <ClerkWorkspace />
        </SignedIn>
      </>
    );
  }

  return <Workspace userLabel="Local User" tokenProvider={() => Promise.resolve(null)} userControl={null} />;
}

function ClerkWorkspace(): JSX.Element {
  const { getToken } = useAuth();
  const { user } = useUser();
  const { organization } = useOrganization();
  const userLabel = organization?.name || user?.primaryEmailAddress?.emailAddress || "Workspace";

  return <Workspace userLabel={userLabel} tokenProvider={getToken} userControl={<UserButton />} />;
}

interface WorkspaceProps {
  userLabel: string;
  tokenProvider: () => Promise<string | null>;
  userControl: ReactNode;
}

interface CellHistoryEntry {
  undo: CellEdit[];
  redo: CellEdit[];
}

interface FormulaSnippet {
  label: string;
  snippet: string;
  cursorOffset: number;
  description: string;
}

interface FormulaSuggestionContext {
  start: number;
  end: number;
  selectedIndex: number;
  suggestions: FormulaSnippet[];
}

const columnTypes: ColumnType[] = [
  "text",
  "number",
  "float",
  "currency",
  "date",
  "datetime",
  "email",
  "url",
  "checkbox",
  "list",
  "single-select",
  "multi-select",
  "contact"
];

const formulaSnippets: FormulaSnippet[] = [
  { label: "SUM", snippet: "SUM()", cursorOffset: -1, description: "Add numbers in a range" },
  { label: "AVG", snippet: "AVERAGE()", cursorOffset: -1, description: "Average numbers in a range" },
  { label: "COUNT", snippet: "COUNT()", cursorOffset: -1, description: "Count values in a range" },
  { label: "MIN", snippet: "MIN()", cursorOffset: -1, description: "Smallest number in a range" },
  { label: "MAX", snippet: "MAX()", cursorOffset: -1, description: "Largest number in a range" },
  { label: "ROUND", snippet: "ROUND(,2)", cursorOffset: -3, description: "Round a number" },
  { label: "Today", snippet: "TODAY()", cursorOffset: 0, description: "Current date" },
  { label: "Date", snippet: "DATE(2026,1,1)", cursorOffset: 0, description: "Create a date" },
  { label: "Time", snippet: "CURRENTTIME()", cursorOffset: 0, description: "Current time" },
  { label: "Now", snippet: "NOW()", cursorOffset: 0, description: "Current date and time" },
  { label: "Date format", snippet: 'DATEFORMAT(TODAY(),"MM/DD/YYYY")', cursorOffset: 0, description: "Format a date" },
  { label: "Concat", snippet: 'CONCAT("","")', cursorOffset: -4, description: "Join text values" },
  { label: "IF", snippet: 'IF(A1>0,"yes","no")', cursorOffset: 0, description: "Conditional value" },
  { label: "UPPER", snippet: "UPPER()", cursorOffset: -1, description: "Uppercase text" },
  { label: "LOWER", snippet: "LOWER()", cursorOffset: -1, description: "Lowercase text" },
  { label: "TRIM", snippet: "TRIM()", cursorOffset: -1, description: "Remove extra spaces" }
];

function presenceUserLabel(user: PresenceUser): string {
  const name = String(user.name || "").trim();
  if (name) return name;
  const email = String(user.email || "").trim();
  if (email.includes("@")) return email.split("@")[0].replaceAll(".", " ");
  return email || "User";
}

function Workspace({ userLabel, tokenProvider, userControl }: WorkspaceProps): JSX.Element {
  const api = useMemo(() => new SmartPageApi(tokenProvider), [tokenProvider]);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const formulaInputRef = useRef<HTMLInputElement | null>(null);
  const [sheets, setSheets] = useState<Sheet[]>([]);
  const [workspaces, setWorkspaces] = useState<WorkspaceScope[]>([]);
  const [selectedSheetId, setSelectedSheetId] = useState<string | null>(null);
  const [grid, setGrid] = useState<GridData | null>(null);
  const [syncTarget, setSyncTarget] = useState<SyncTarget | null>(null);
  const [presence, setPresence] = useState<PresenceUser[]>([]);
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [search, setSearch] = useState("");
  const [sortColumnId, setSortColumnId] = useState<string>("");
  const [sortDirection, setSortDirection] = useState<"asc" | "desc">("asc");
  const [activeViewId, setActiveViewId] = useState<string>("");
  const [viewHiddenColumnIds, setViewHiddenColumnIds] = useState<string[]>([]);
  const [freezeFirstColumn, setFreezeFirstColumn] = useState(false);
  const [activeCell, setActiveCell] = useState<ActiveCellSelection | null>(null);
  const [selectedFormattingCells, setSelectedFormattingCells] = useState<CellSelectionTarget[]>([]);
  const [addressDraft, setAddressDraft] = useState("");
  const [cellJump, setCellJump] = useState<{ rowIndex: number; columnIndex: number; requestId: number } | null>(null);
  const [formulaDraft, setFormulaDraft] = useState("");
  const [formulaSuggestionContext, setFormulaSuggestionContext] = useState<FormulaSuggestionContext | null>(null);
  const [undoStack, setUndoStack] = useState<CellHistoryEntry[]>([]);
  const [redoStack, setRedoStack] = useState<CellHistoryEntry[]>([]);
  const [sidebarHidden, setSidebarHidden] = useState(false);
  const [sidebarPinned, setSidebarPinned] = useState(true);
  const [loading, setLoading] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadSheets = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const nextSheets = await api.listSheets();
      setSheets(nextSheets);
      setSelectedSheetId((current) => current || nextSheets[0]?.id || null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sheets.");
    } finally {
      setLoading(false);
    }
  }, [api]);

  const loadCurrentUser = useCallback(async () => {
    try {
      setCurrentUser(await api.getCurrentUser());
    } catch {
      setCurrentUser(null);
    }
  }, [api]);

  const loadWorkspaces = useCallback(async () => {
    try {
      setWorkspaces(await api.listWorkspaces());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load workspaces.");
    }
  }, [api]);

  const loadGrid = useCallback(
    async (sheetId: string) => {
      setLoading(true);
      setError(null);
      try {
        const [nextGrid, nextSyncTarget] = await Promise.all([
          api.getGrid(sheetId),
          api.getSyncTarget(sheetId).catch(() => null)
        ]);
        setGrid(nextGrid);
        setSyncTarget(nextSyncTarget);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to load grid.");
      } finally {
        setLoading(false);
      }
    },
    [api]
  );

  useEffect(() => {
    void loadCurrentUser();
    void loadSheets();
    void loadWorkspaces();
  }, [loadCurrentUser, loadSheets, loadWorkspaces]);

  useEffect(() => {
    if (selectedSheetId) {
      setSearch("");
      setSortColumnId("");
      setSortDirection("asc");
      setActiveViewId("");
      setViewHiddenColumnIds([]);
      setActiveCell(null);
      setSelectedFormattingCells([]);
      void loadGrid(selectedSheetId);
    } else {
      setGrid(null);
      setSyncTarget(null);
    }
  }, [selectedSheetId, loadGrid]);

  const applyCells = useCallback((cells: CellValue[], syncStatus?: string) => {
    setGrid((current) => {
      if (!current) return current;
      const byId = new Map(current.cells.map((cell) => [cell.id, cell]));
      const byLocation = new Map(current.cells.map((cell) => [`${cell.row_id}:${cell.column_id}`, cell.id]));
      for (const cell of cells) {
        const existingId = byLocation.get(`${cell.row_id}:${cell.column_id}`);
        if (existingId) {
          byId.set(existingId, cell);
        } else {
          byId.set(cell.id, cell);
        }
      }
      return {
        ...current,
        sheet: syncStatus ? { ...current.sheet, sync_status: syncStatus } : current.sheet,
        cells: Array.from(byId.values())
      };
    });
  }, []);

  const { connected, sendPresenceUpdate } = useRealtime(selectedSheetId, (event) => {
    if (event.type === "presence.updated") {
      setPresence(event.users);
    }
    if (event.type === "cells.updated") {
      applyCells(event.cells, event.sync_status);
    }
    if (event.type === "cell.updated") {
      applyCells([event.cell], event.sync_status);
    }
    if (event.type === "row.created") {
      setGrid((current) => (current ? { ...current, rows: [...current.rows, ...event.rows] } : current));
    }
    if (event.type === "row.updated") {
      setGrid((current) =>
        current
          ? {
              ...current,
              rows: current.rows
                .map((row) => (row.id === event.row.id ? event.row : row))
                .sort((a, b) => a.position - b.position)
            }
          : current
      );
    }
    if (event.type === "row.deleted") {
      setGrid((current) =>
        current
          ? {
              ...current,
              sheet: { ...current.sheet, sync_status: event.sync_status },
              rows: current.rows.filter((row) => row.id !== event.row_id)
            }
          : current
      );
    }
    if (event.type === "column.updated") {
      setGrid((current) =>
        current
          ? {
              ...current,
              columns: [
                ...current.columns.filter((column) => column.id !== event.column.id),
                event.column
              ].sort((a, b) => a.position - b.position)
            }
          : current
      );
    }
    if (event.type === "view.updated") {
      setGrid((current) =>
        current
          ? {
              ...current,
              views: [
                ...current.views.filter((view) => view.id !== event.view.id),
                event.view
              ]
            }
          : current
      );
    }
    if (event.type === "sync.status") {
      setGrid((current) =>
        current ? { ...current, sheet: { ...current.sheet, sync_status: event.sync_status } } : current
      );
      if (event.sync_status === "synced") {
        setError(null);
      } else if (event.message) {
        setError(event.message);
      }
      if (selectedSheetId) {
        void loadGrid(selectedSheetId);
        void api.getSyncTarget(selectedSheetId).then(setSyncTarget).catch(() => setSyncTarget(null));
      }
    }
  }, tokenProvider);

  const selectedSheet = grid?.sheet ?? sheets.find((sheet) => sheet.id === selectedSheetId) ?? null;
  const activeSyncTarget = syncTarget && selectedSheet && syncTarget.sheet_id === selectedSheet.id ? syncTarget : null;
  const unityCatalogTablePath =
    activeSyncTarget?.qualified_table_name ||
    (selectedSheet?.databricks_table_name ? `your_catalog.smartpage.${selectedSheet.databricks_table_name}` : "");
  const unityCatalogTableLabel = activeSyncTarget?.persisted_table_name
    ? "Unity Catalog table"
    : activeSyncTarget
      ? "Next Unity Catalog table"
      : "Unity Catalog table";
  const resolvedUserLabel = currentUser?.name || currentUser?.email || userLabel;
  const resolvedTenantLabel = currentUser?.tenant_name || userLabel;
  const syncNotice = grid?.latest_sync_job?.message ? grid.latest_sync_job : null;
  const syncNoticeTone =
    syncNotice?.status === "succeeded"
      ? "success"
      : syncNotice?.status === "pending" || syncNotice?.status === "running"
        ? "info"
        : "warning";
  const activePresenceUsers = useMemo(() => {
    const seen = new Set<string>();
    return presence.filter((user) => {
      if (currentUser?.user_id && user.user_id === currentUser.user_id) return false;
      if (!user.active_cell?.reference) return false;
      const key = user.connection_id || user.user_id || user.email;
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }, [currentUser?.user_id, presence]);
  const cellMap = useMemo(() => {
    return new Map((grid?.cells || []).map((cell) => [cellKey(cell.row_id, cell.column_id), cell]));
  }, [grid?.cells]);

  const visibleColumns = useMemo(() => {
    const viewHidden = new Set(viewHiddenColumnIds);
    return (grid?.columns || []).filter((column) => !column.hidden && !viewHidden.has(column.id));
  }, [grid?.columns, viewHiddenColumnIds]);
  const currentHiddenColumnIds = useMemo(() => {
    if (!grid?.columns) return [];
    const hidden = new Set(viewHiddenColumnIds);
    for (const column of grid.columns) {
      if (column.hidden) hidden.add(column.id);
    }
    return grid.columns.filter((column) => hidden.has(column.id)).map((column) => column.id);
  }, [grid?.columns, viewHiddenColumnIds]);
  const visibleRows = useMemo(() => {
    if (!grid) return [];
    const lowerSearch = search.trim().toLowerCase();
    let rows = grid.rows.filter((row) => !row.hidden);
    if (lowerSearch) {
      rows = rows.filter((row) =>
        visibleColumns.some((column) =>
          (cellMap.get(cellKey(row.id, column.id))?.display_value || "").toLowerCase().includes(lowerSearch)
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
  }, [cellMap, grid, search, sortColumnId, sortDirection, visibleColumns]);

  const activeColumn = activeCell ? visibleColumns[activeCell.column_index] || null : null;
  const activeRow = activeCell ? visibleRows[activeCell.row_index] || null : null;

  const sheetsByProject = useMemo(() => {
    const grouped = new Map<string | null, Sheet[]>();
    for (const sheet of sheets) {
      const key = sheet.project_id || null;
      grouped.set(key, [...(grouped.get(key) || []), sheet]);
    }
    return grouped;
  }, [sheets]);

  const firstProjectId = useCallback(() => {
    for (const workspace of workspaces) {
      if (workspace.projects.length) return workspace.projects[0].id;
    }
    return null;
  }, [workspaces]);

  const activeProjectId = useCallback(() => selectedSheet?.project_id || firstProjectId(), [firstProjectId, selectedSheet]);

  const workspaceIdForProject = useCallback(
    (projectId: string | null) => {
      for (const workspace of workspaces) {
        if (workspace.projects.some((project) => project.id === projectId)) {
          return workspace.id;
        }
      }
      return workspaces[0]?.id || null;
    },
    [workspaces]
  );

  const runAction = async (name: string, action: () => Promise<void>) => {
    setBusyAction(name);
    setError(null);
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Action failed.");
    } finally {
      setBusyAction(null);
    }
  };

  const historyValue = (rowId: string, columnId: string) => rawCellValue(cellMap.get(cellKey(rowId, columnId)));
  const cellFormatting = (rowId: string, columnId: string) => normalizeFormatting(cellMap.get(cellKey(rowId, columnId))?.formatting);
  const formattingTargets: CellSelectionTarget[] = selectedFormattingCells.length
    ? selectedFormattingCells
    : activeCell
      ? [{ row_id: activeCell.row_id, column_id: activeCell.column_id }]
      : [];
  const activeFormatting: CellFormatting = formattingTargets.length
    ? {
        ...(formattingTargets.every((target) => cellFormatting(target.row_id, target.column_id).bold) ? { bold: true } : {}),
        ...(formattingTargets.every((target) => cellFormatting(target.row_id, target.column_id).italic) ? { italic: true } : {}),
        ...(formattingTargets.every((target) => cellFormatting(target.row_id, target.column_id).underline) ? { underline: true } : {}),
        ...(formattingTargets.every((target) => cellFormatting(target.row_id, target.column_id).wrapText) ? { wrapText: true } : {})
      }
    : {};

  const historyEntryForEdits = (edits: CellEdit[]): CellHistoryEntry | null => {
    const undo: CellEdit[] = [];
    const redo: CellEdit[] = [];
    const seen = new Set<string>();
    for (const edit of edits) {
      const key = cellKey(edit.row_id, edit.column_id);
      if (seen.has(key)) continue;
      seen.add(key);
      const beforeValue = historyValue(edit.row_id, edit.column_id);
      const hasValueEdit = Object.prototype.hasOwnProperty.call(edit, "value");
      const afterValue = hasValueEdit ? edit.value ?? "" : beforeValue;
      const beforeFormatting = cellFormatting(edit.row_id, edit.column_id);
      const hasFormattingEdit = Object.prototype.hasOwnProperty.call(edit, "formatting");
      const afterFormatting = hasFormattingEdit ? normalizeFormatting(edit.formatting) : beforeFormatting;
      const valueChanged = String(beforeValue) !== String(afterValue);
      const formattingChanged = hasFormattingEdit && !sameFormatting(beforeFormatting, afterFormatting);
      if (!valueChanged && !formattingChanged) continue;
      undo.push({
        row_id: edit.row_id,
        column_id: edit.column_id,
        value: beforeValue,
        ...(formattingChanged ? { formatting: beforeFormatting } : {})
      });
      redo.push({
        row_id: edit.row_id,
        column_id: edit.column_id,
        value: afterValue,
        ...(formattingChanged ? { formatting: afterFormatting } : {})
      });
    }
    return undo.length ? { undo, redo } : null;
  };

  const pushHistoryEntry = (entry: CellHistoryEntry | null) => {
    if (!entry) return;
    setUndoStack((current) => [...current, entry].slice(-50));
    setRedoStack([]);
  };

  const applyCellEdits = async (edits: CellEdit[], recordHistory = true) => {
    if (!selectedSheetId || !edits.length) return;
    const sheetId = selectedSheetId;
    const historyEntry = recordHistory ? historyEntryForEdits(edits) : null;
    const response = await api.updateCells(sheetId, edits);
    applyCells(response.cells, response.sync_status);
    await loadGrid(sheetId);
    pushHistoryEntry(historyEntry);
  };

  const createSheet = () =>
    runAction("sheet", async () => {
      const sheet = await api.createSheet("Untitled sheet", activeProjectId());
      setSheets((current) => [sheet, ...current]);
      setSelectedSheetId(sheet.id);
      await loadWorkspaces();
    });

  const createSheetInProject = (projectId: string) =>
    runAction("sheet", async () => {
      const sheet = await api.createSheet("Untitled sheet", projectId);
      setSheets((current) => [sheet, ...current]);
      setSelectedSheetId(sheet.id);
      await loadWorkspaces();
    });

  const createWorkspace = () => {
    const name = window.prompt("Workspace name", `Workspace ${workspaces.length + 1}`);
    if (!name?.trim()) return;
    void runAction("workspace", async () => {
      await api.createWorkspace(name.trim());
      await loadWorkspaces();
    });
  };

  const createProject = (workspaceId: string | null) => {
    if (!workspaceId) return;
    const workspace = workspaces.find((candidate) => candidate.id === workspaceId);
    const name = window.prompt("Project name", `Project ${(workspace?.projects.length || 0) + 1}`);
    if (!name?.trim()) return;
    void runAction("project", async () => {
      await api.createProject(workspaceId, name.trim());
      await loadWorkspaces();
    });
  };

  const renameWorkspace = (workspaceId: string) => {
    const workspace = workspaces.find((candidate) => candidate.id === workspaceId);
    if (!workspace) return;
    const name = window.prompt("Workspace name", workspace.name);
    const nextName = name?.trim();
    if (!nextName || nextName === workspace.name) return;
    void runAction("workspace-name", async () => {
      await api.updateWorkspace(workspace.id, { name: nextName });
      await loadWorkspaces();
    });
  };

  const renameProject = (workspaceId: string, projectId: string) => {
    const workspace = workspaces.find((candidate) => candidate.id === workspaceId);
    const project = workspace?.projects.find((candidate) => candidate.id === projectId);
    if (!workspace || !project) return;
    const name = window.prompt("Project name", project.name);
    const nextName = name?.trim();
    if (!nextName || nextName === project.name) return;
    void runAction("project-name", async () => {
      await api.updateProject(workspace.id, project.id, { name: nextName });
      await loadWorkspaces();
    });
  };

  const moveSheetToProject = (sheetId: string, projectId: string) =>
    runAction("sheet-move", async () => {
      const updated = await api.updateSheet(sheetId, { project_id: projectId });
      setSheets((current) => current.map((sheet) => (sheet.id === updated.id ? updated : sheet)));
      if (grid?.sheet.id === updated.id) {
        setGrid((current) => (current ? { ...current, sheet: updated } : current));
      }
    });

  const saveSheetName = (nextName: string) => {
    if (!selectedSheet || nextName.trim() === "" || nextName === selectedSheet.name) return;
    void runAction("sheet-name", async () => {
      const updated = await api.updateSheet(selectedSheet.id, { name: nextName.trim() });
      setSheets((current) => current.map((sheet) => (sheet.id === updated.id ? updated : sheet)));
      setGrid((current) => (current ? { ...current, sheet: updated } : current));
    });
  };

  const renameSheetFromSidebar = (sheet: Sheet) => {
    const name = window.prompt("Sheet name", sheet.name);
    const nextName = name?.trim();
    if (!nextName || nextName === sheet.name) return;
    void runAction("sheet-name", async () => {
      const updated = await api.updateSheet(sheet.id, { name: nextName });
      setSheets((current) => current.map((candidate) => (candidate.id === updated.id ? updated : candidate)));
      setGrid((current) => (current && current.sheet.id === updated.id ? { ...current, sheet: updated } : current));
    });
  };

  const duplicateSheet = (sheet: Sheet) => {
    const name = window.prompt("Duplicate sheet as", `${sheet.name} copy`);
    const nextName = name?.trim();
    if (!nextName) return;
    void runAction("sheet-duplicate", async () => {
      const duplicate = await api.duplicateSheet(sheet.id, nextName);
      setSheets((current) => [duplicate, ...current]);
      setSelectedSheetId(duplicate.id);
      await loadWorkspaces();
    });
  };

  const deleteSheet = (sheet: Sheet) => {
    if (!window.confirm(`Delete "${sheet.name}"?`)) return;
    void runAction("sheet-delete", async () => {
      await api.deleteSheet(sheet.id);
      setSheets((current) => {
        const remaining = current.filter((candidate) => candidate.id !== sheet.id);
        if (selectedSheetId === sheet.id) {
          setSelectedSheetId(remaining[0]?.id || null);
        }
        return remaining;
      });
      if (selectedSheetId === sheet.id) {
        setGrid(null);
        setSyncTarget(null);
      }
      await loadWorkspaces();
    });
  };

  const openSheetMenu = (sheet: Sheet) => {
    const action = window.prompt("Sheet action: rename, duplicate, delete", "duplicate");
    const command = action?.trim().toLowerCase();
    if (command === "rename") renameSheetFromSidebar(sheet);
    if (command === "duplicate" || command === "copy") duplicateSheet(sheet);
    if (command === "delete" || command === "remove") deleteSheet(sheet);
  };

  const addColumn = () =>
    selectedSheetId &&
    runAction("column", async () => {
      const nextIndex = grid?.columns.length || 0;
      await api.createColumn(selectedSheetId, defaultColumnName(nextIndex));
      await loadGrid(selectedSheetId);
    });

  const addRows = () =>
    selectedSheetId &&
    runAction("rows", async () => {
      await api.createRows(selectedSheetId, 5);
      await loadGrid(selectedSheetId);
    });

  const insertActiveColumn = (side: "left" | "right") => {
    if (!selectedSheetId || !activeColumn) return;
    const position = activeColumn.position + (side === "right" ? 1 : 0);
    void runAction("column-insert", async () => {
      await api.createColumn(selectedSheetId, defaultColumnName(position), "text", position);
      await loadGrid(selectedSheetId);
    });
  };

  const insertActiveRow = (side: "above" | "below") => {
    if (!selectedSheetId || !activeRow) return;
    void runAction("row-insert", async () => {
      await api.createRows(
        selectedSheetId,
        1,
        side === "above" ? { before_row_id: activeRow.id } : { after_row_id: activeRow.id }
      );
      await loadGrid(selectedSheetId);
    });
  };

  const toggleActiveFormatting = (kind: keyof CellFormatting) => {
    if (!formattingTargets.length) return;
    const nextEnabled = !activeFormatting[kind];
    const seen = new Set<string>();
    const edits = formattingTargets
      .filter((target) => {
        const key = cellKey(target.row_id, target.column_id);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .map((target) => ({
        row_id: target.row_id,
        column_id: target.column_id,
        value: historyValue(target.row_id, target.column_id),
        formatting: normalizeFormatting({
          ...cellFormatting(target.row_id, target.column_id),
          [kind]: nextEnabled
        })
      }));
    void applyCellEdits(edits);
  };

  const clearSelectedValues = () => {
    if (!formattingTargets.length || busyAction) return;
    const seen = new Set<string>();
    const edits = formattingTargets
      .filter((target) => {
        const key = cellKey(target.row_id, target.column_id);
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      })
      .map((target) => ({
        row_id: target.row_id,
        column_id: target.column_id,
        value: ""
      }));
    void applyCellEdits(edits);
  };

  const changeActiveColumnType = (type: ColumnType) => {
    if (!selectedSheetId || !activeColumn) return;
    void runAction("column-type", async () => {
      await api.updateColumn(selectedSheetId, activeColumn.id, { type });
      await loadGrid(selectedSheetId);
    });
  };

  const updateColumnWidth = async (columnId: string, width: number) => {
    if (!selectedSheetId) return;
    await runAction("column-width", async () => {
      await api.updateColumn(selectedSheetId, columnId, { width });
      await loadGrid(selectedSheetId);
    });
  };

  const hideActiveColumn = () => {
    if (!selectedSheetId || !activeColumn) return;
    void runAction("column-hide", async () => {
      await api.updateColumn(selectedSheetId, activeColumn.id, { hidden: true });
      setViewHiddenColumnIds((current) => current.filter((id) => id !== activeColumn.id));
      setActiveViewId("");
      setActiveCell(null);
      await loadGrid(selectedSheetId);
    });
  };

  const deleteActiveColumn = () => {
    if (!selectedSheetId || !activeColumn) return;
    if (!window.confirm(`Delete ${activeColumn.name}?`)) return;
    void runAction("column-delete", async () => {
      await api.deleteColumn(selectedSheetId, activeColumn.id);
      setViewHiddenColumnIds((current) => current.filter((id) => id !== activeColumn.id));
      setActiveViewId("");
      setActiveCell(null);
      await loadGrid(selectedSheetId);
    });
  };

  const hideActiveRow = () => {
    if (!selectedSheetId || !activeRow) return;
    void runAction("row-hide", async () => {
      await api.updateRow(selectedSheetId, activeRow.id, { hidden: true });
      setActiveCell(null);
      await loadGrid(selectedSheetId);
    });
  };

  const updateActiveRowHeight = (height: number) => {
    if (!selectedSheetId || !activeRow) return;
    const nextHeight = clampRowHeight(height);
    void runAction("row-height", async () => {
      await api.updateRow(selectedSheetId, activeRow.id, { height: nextHeight });
      await loadGrid(selectedSheetId);
    });
  };

  const deleteActiveRow = () => {
    if (!selectedSheetId || !activeRow) return;
    if (!window.confirm(`Delete row ${activeCell ? activeCell.row_index + 1 : ""}?`)) return;
    void runAction("row-delete", async () => {
      await api.deleteRow(selectedSheetId, activeRow.id);
      setActiveCell(null);
      await loadGrid(selectedSheetId);
    });
  };

  const unhideAllColumns = () => {
    if (!selectedSheetId) return;
    void runAction("column-unhide", async () => {
      await api.unhideColumns(selectedSheetId);
      setViewHiddenColumnIds([]);
      setActiveViewId("");
      await loadGrid(selectedSheetId);
    });
  };

  const unhideAllRows = () => {
    if (!selectedSheetId) return;
    void runAction("row-unhide", async () => {
      await api.unhideRows(selectedSheetId);
      await loadGrid(selectedSheetId);
    });
  };

  const updateCells = async (edits: CellEdit[]) => {
    await applyCellEdits(edits);
  };

  const presenceCellFromSelection = (selection: ActiveCellSelection | null): PresenceActiveCell | null =>
    selection
      ? {
          row_id: selection.row_id,
          column_id: selection.column_id,
          reference: selection.reference
        }
      : null;

  const handleActiveCellChange = (selection: ActiveCellSelection | null) => {
    setActiveCell(selection);
    if (!selection) setSelectedFormattingCells([]);
    setAddressDraft(selection?.reference || "");
    setFormulaDraft(selection?.value || "");
    setFormulaSuggestionContext(null);
    sendPresenceUpdate(presenceCellFromSelection(selection));
  };

  useEffect(() => {
    if (!connected) return;
    sendPresenceUpdate(presenceCellFromSelection(activeCell));
  }, [activeCell, connected, sendPresenceUpdate]);

  useEffect(() => {
    if (!activeCell) {
      setFormulaDraft("");
      setAddressDraft("");
      setFormulaSuggestionContext(null);
      return;
    }
    const nextValue = historyValue(activeCell.row_id, activeCell.column_id);
    setActiveCell((current) => (current ? { ...current, value: nextValue } : current));
    setAddressDraft(activeCell.reference);
    setFormulaDraft(nextValue);
  }, [activeCell?.row_id, activeCell?.column_id, cellMap]);

  const goToAddress = (value: string): boolean => {
    const trimmedValue = value.trim();
    const parsed = parseCellReference(trimmedValue);
    if (!grid || !parsed || parsed.rowIndex >= visibleRows.length || parsed.columnIndex >= visibleColumns.length) {
      setError(`Cell ${trimmedValue || "address"} is outside the visible sheet.`);
      setAddressDraft(activeCell?.reference || "");
      return false;
    }
    const normalizedAddress = cellReference(parsed.columnIndex, parsed.rowIndex);
    setError(null);
    setAddressDraft(normalizedAddress);
    setCellJump((current) => ({
      rowIndex: parsed.rowIndex,
      columnIndex: parsed.columnIndex,
      requestId: (current?.requestId || 0) + 1
    }));
    return true;
  };

  const formulaName = (snippet: string): string => snippet.split("(")[0].toUpperCase();

  const isInsideFormulaString = (text: string): boolean => {
    let quote = "";
    for (let index = 0; index < text.length; index += 1) {
      const character = text[index];
      if (quote) {
        if (character === quote && text[index - 1] !== "\\") quote = "";
        continue;
      }
      if (character === '"' || character === "'") quote = character;
    }
    return Boolean(quote);
  };

  const formulaSuggestionInfo = (value: string, cursor: number): FormulaSuggestionContext | null => {
    const beforeCursor = value.slice(0, cursor);
    if (!beforeCursor.trimStart().startsWith("=") || isInsideFormulaString(beforeCursor)) return null;
    const tokenMatch = beforeCursor.match(/([A-Za-z_]*)$/);
    if (!tokenMatch) return null;
    const query = tokenMatch[1].toUpperCase();
    if (!query && !/[=(,+\-*/^:]$/.test(beforeCursor)) return null;
    const suggestions = formulaSnippets
      .filter((formula) => {
        const name = formulaName(formula.snippet);
        return !query || name.startsWith(query) || formula.label.toUpperCase().startsWith(query);
      })
      .slice(0, 8);
    if (!suggestions.length) return null;
    return {
      start: cursor - tokenMatch[1].length,
      end: cursor,
      selectedIndex: 0,
      suggestions
    };
  };

  const refreshFormulaSuggestions = (input: HTMLInputElement | null, value = formulaDraft) => {
    if (!input) {
      setFormulaSuggestionContext(null);
      return;
    }
    const cursor = input.selectionStart ?? value.length;
    setFormulaSuggestionContext(formulaSuggestionInfo(value, cursor));
  };

  const moveFormulaSuggestion = (direction: number) => {
    setFormulaSuggestionContext((current) => {
      if (!current) return current;
      const count = current.suggestions.length;
      return {
        ...current,
        selectedIndex: (current.selectedIndex + direction + count) % count
      };
    });
  };

  const applyFormulaSuggestion = (index = formulaSuggestionContext?.selectedIndex || 0) => {
    if (!formulaSuggestionContext) return;
    const formula = formulaSuggestionContext.suggestions[index] || formulaSuggestionContext.suggestions[0];
    if (!formula) return;
    const nextValue = `${formulaDraft.slice(0, formulaSuggestionContext.start)}${formula.snippet}${formulaDraft.slice(
      formulaSuggestionContext.end
    )}`;
    const nextCursor = Math.max(
      0,
      Math.min(nextValue.length, formulaSuggestionContext.start + formula.snippet.length + formula.cursorOffset)
    );
    setFormulaDraft(nextValue);
    setFormulaSuggestionContext(null);
    window.requestAnimationFrame(() => {
      formulaInputRef.current?.focus();
      formulaInputRef.current?.setSelectionRange(nextCursor, nextCursor);
    });
  };

  const commitFormulaBar = (nextValue = formulaDraft) => {
    if (!activeCell || nextValue === activeCell.value) return;
    setFormulaSuggestionContext(null);
    void applyCellEdits([
      {
        row_id: activeCell.row_id,
        column_id: activeCell.column_id,
        value: nextValue
      }
    ]);
    setActiveCell({ ...activeCell, value: nextValue });
  };

  const undoLastChange = () => {
    if (!undoStack.length || busyAction) return;
    const entry = undoStack[undoStack.length - 1];
    void runAction("undo", async () => {
      setUndoStack((current) => current.slice(0, -1));
      try {
        await applyCellEdits(entry.undo, false);
        setRedoStack((current) => [...current, entry]);
      } catch (err) {
        setUndoStack((current) => [...current, entry]);
        throw err;
      }
    });
  };

  const redoLastChange = () => {
    if (!redoStack.length || busyAction) return;
    const entry = redoStack[redoStack.length - 1];
    void runAction("redo", async () => {
      setRedoStack((current) => current.slice(0, -1));
      try {
        await applyCellEdits(entry.redo, false);
        setUndoStack((current) => [...current, entry]);
      } catch (err) {
        setRedoStack((current) => [...current, entry]);
        throw err;
      }
    });
  };

  const queueSync = () =>
    selectedSheetId &&
    runAction("sync", async () => {
      await api.queueSync(selectedSheetId);
      await loadGrid(selectedSheetId);
    });

  const importCsv = (file: File | undefined) => {
    if (!selectedSheetId || !file) return;
    void runAction("import", async () => {
      await api.importCsv(selectedSheetId, file);
      await loadGrid(selectedSheetId);
      if (fileInputRef.current) {
        fileInputRef.current.value = "";
      }
    });
  };

  const exportCsv = () =>
    selectedSheet &&
    runAction("export", async () => {
      await api.exportCsv(selectedSheet);
    });

  const exportXlsx = () =>
    selectedSheet &&
    runAction("export", async () => {
      await api.exportXlsx(selectedSheet);
    });

  const exportPdf = () =>
    selectedSheet &&
    runAction("export", async () => {
      await api.exportPdf(selectedSheet);
    });

  const saveView = () =>
    selectedSheetId &&
    runAction("view", async () => {
      const view = await api.createView(selectedSheetId, {
        name: `View ${(grid?.views.length || 0) + 1}`,
        filters: search ? [{ column: "all", operator: "contains", value: search }] : [],
        sorts: sortColumnId ? [{ column_id: sortColumnId, direction: sortDirection }] : [],
        hidden_columns: currentHiddenColumnIds
      });
      setActiveViewId(view.id);
      await loadGrid(selectedSheetId);
    });

  const applyView = (viewId: string) => {
    setActiveViewId(viewId);
    const view = grid?.views.find((candidate) => candidate.id === viewId);
    if (!view) {
      setSearch("");
      setSortColumnId("");
      setSortDirection("asc");
      setViewHiddenColumnIds([]);
      return;
    }
    const filter = view.filters[0];
    const sort = view.sorts[0];
    const columnIds = new Set((grid?.columns || []).map((column) => column.id));
    const nextHiddenColumnIds = (view.hidden_columns || []).filter((columnId) => columnIds.has(columnId));
    const nextHiddenColumnIdSet = new Set(nextHiddenColumnIds);
    setSearch(typeof filter?.value === "string" ? filter.value : "");
    setSortColumnId(typeof sort?.column_id === "string" ? sort.column_id : "");
    setSortDirection(sort?.direction === "desc" ? "desc" : "asc");
    setViewHiddenColumnIds(nextHiddenColumnIds);
    setActiveCell((current) => {
      if (!current) return current;
      const currentColumn = grid?.columns.find((column) => column.id === current.column_id);
      if (!currentColumn || currentColumn.hidden || nextHiddenColumnIdSet.has(currentColumn.id)) return null;
      return current;
    });
  };

  useEffect(() => {
    const handleKeyDown = (event: KeyboardEvent) => {
      const key = event.key.toLowerCase();
      const isShortcut = (event.ctrlKey || event.metaKey) && !event.altKey;
      const target = event.target as HTMLElement | null;
      const tagName = target?.tagName.toLowerCase();
      const isEditingText =
        tagName === "input" || tagName === "textarea" || tagName === "select" || Boolean(target?.isContentEditable);
      if (!isEditingText && !event.ctrlKey && !event.metaKey && !event.altKey && (key === "delete" || key === "backspace")) {
        event.preventDefault();
        clearSelectedValues();
        return;
      }
      if (!isShortcut) return;
      if (isEditingText) return;
      const wantsUndo = key === "z" && !event.shiftKey;
      const wantsRedo = key === "y" || (key === "z" && event.shiftKey);
      const wantsBold = key === "b" && !event.shiftKey;
      const wantsItalic = key === "i" && !event.shiftKey;
      const wantsUnderline = key === "u" && !event.shiftKey;
      if (!wantsUndo && !wantsRedo && !wantsBold && !wantsItalic && !wantsUnderline) return;
      event.preventDefault();
      if (wantsBold && activeCell) {
        toggleActiveFormatting("bold");
        return;
      }
      if (wantsItalic && activeCell) {
        toggleActiveFormatting("italic");
        return;
      }
      if (wantsUnderline && activeCell) {
        toggleActiveFormatting("underline");
        return;
      }
      if (wantsBold || wantsItalic || wantsUnderline) return;
      if (wantsRedo) {
        redoLastChange();
      } else {
        undoLastChange();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [activeCell, activeFormatting, busyAction, formattingTargets, redoStack, undoStack]);

  return (
    <div className={`app-shell ${sidebarHidden ? "sidebar-hidden" : ""} ${sidebarPinned ? "sidebar-pinned" : "sidebar-unpinned"}`}>
      {!sidebarHidden ? (
        <aside className="sidebar" aria-label="Sheets">
          <div className="brand-row">
            <div className="brand-title">
              <SmartPageLogo />
              <h1>SmartPage</h1>
            </div>
            <div className="pane-actions">
              <button className="mini-button" onClick={() => setSidebarPinned((current) => !current)} title={sidebarPinned ? "Unpin pane" : "Pin pane"}>
                {sidebarPinned ? <PanelLeftClose size={14} aria-hidden /> : <PanelLeftOpen size={14} aria-hidden />}
              </button>
              <button className="mini-button" onClick={() => setSidebarHidden(true)} title="Hide pane">
                <PanelLeftClose size={14} aria-hidden />
              </button>
            </div>
          </div>
          <button className="primary-button full-width" onClick={createSheet} disabled={busyAction === "sheet"}>
            <Plus size={16} aria-hidden />
            New sheet
          </button>
          <button className="text-button full-width" onClick={createWorkspace} disabled={busyAction === "workspace"}>
            <FolderPlus size={16} aria-hidden />
            Workspace
          </button>
          <div className="sheet-list">
            {workspaces.map((workspace) => (
              <section className="workspace-node" key={workspace.id}>
                <div className="workspace-row">
                  <span
                    className="scope-name"
                    onDoubleClick={() => renameWorkspace(workspace.id)}
                    title="Double-click to rename"
                  >
                    {workspace.name}
                  </span>
                  <button className="mini-button" onClick={() => createProject(workspace.id)} title="Add project">
                    <FolderPlus size={14} aria-hidden />
                  </button>
                </div>
                {workspace.projects.map((project) => {
                  const projectSheets = sheetsByProject.get(project.id) || [];
                  return (
                    <section
                      className="project-node"
                      key={project.id}
                      onDragOver={(event) => event.preventDefault()}
                      onDragEnter={(event) => event.currentTarget.classList.add("drop-active")}
                      onDragLeave={(event) => {
                        if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                          event.currentTarget.classList.remove("drop-active");
                        }
                      }}
                      onDrop={(event) => {
                        event.preventDefault();
                        event.currentTarget.classList.remove("drop-active");
                        const sheetId = event.dataTransfer.getData("text/smartpage-sheet-id");
                        if (sheetId && sheetId !== selectedSheetId) {
                          void moveSheetToProject(sheetId, project.id);
                        } else if (sheetId) {
                          void moveSheetToProject(sheetId, project.id);
                        }
                      }}
                    >
                      <div className="project-row">
                        <span
                          className="scope-name"
                          onDoubleClick={() => renameProject(workspace.id, project.id)}
                          title="Double-click to rename"
                        >
                          {project.name}
                        </span>
                        <button className="mini-button" onClick={() => createSheetInProject(project.id)} title="Add sheet">
                          <FileSpreadsheet size={14} aria-hidden />
                        </button>
                      </div>
                      <div className="project-sheets">
                        {projectSheets.length ? (
                          projectSheets.map((sheet) => (
                            <div className="sheet-entry" key={sheet.id}>
                              <button
                                className={sheet.id === selectedSheetId ? "sheet-button active" : "sheet-button"}
                                draggable
                                onClick={() => setSelectedSheetId(sheet.id)}
                                onDragStart={(event) => event.dataTransfer.setData("text/smartpage-sheet-id", sheet.id)}
                              >
                                <span>{sheet.name}</span>
                                <small>{sheet.sync_status}</small>
                              </button>
                              <button className="mini-button sheet-menu-button" onClick={() => openSheetMenu(sheet)} title="Sheet actions">
                                ...
                              </button>
                            </div>
                          ))
                        ) : (
                          <div className="empty-project">Drop sheets here</div>
                        )}
                      </div>
                    </section>
                  );
                })}
              </section>
            ))}
          </div>
        </aside>
      ) : null}

      <main className="workspace">
        {sidebarHidden ? (
          <button className="sidebar-reveal" onClick={() => setSidebarHidden(false)} title="Show sheets">
            <PanelLeftOpen size={16} aria-hidden />
          </button>
        ) : null}
        <header className="topbar">
          <div className="title-block">
            <input
              className="sheet-title-input"
              defaultValue={selectedSheet?.name || "No sheet selected"}
              disabled={!selectedSheet}
              key={selectedSheet?.id || "empty-sheet"}
              onBlur={(event) => saveSheetName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.currentTarget.blur();
              }}
            />
            <span>{unityCatalogTablePath ? unityCatalogTableLabel : resolvedTenantLabel}</span>
            {unityCatalogTablePath ? (
              <span className="uc-table" title={unityCatalogTablePath}>
                {unityCatalogTablePath}
              </span>
            ) : null}
            {activeSyncTarget?.auth_mode ? (
              <span className="uc-table" title="Databricks sync identity">
                Auth: {activeSyncTarget.auth_mode}
              </span>
            ) : null}
          </div>
          <div className="status-strip">
            <span className={connected ? "status-pill online" : "status-pill"}>
              {connected ? <Wifi size={14} aria-hidden /> : <WifiOff size={14} aria-hidden />}
              {connected ? "Live" : "Offline"}
            </span>
            <span className="status-pill">
              <CheckCircle2 size={14} aria-hidden />
              {selectedSheet?.sync_status || "idle"}
            </span>
            <span className="status-pill">{resolvedUserLabel}</span>
            {activePresenceUsers.slice(0, 3).map((user) => (
              <span className="status-pill presence-status" key={user.connection_id} title={`${presenceUserLabel(user)} at ${user.active_cell?.reference || ""}`}>
                {presenceUserLabel(user)} at {user.active_cell?.reference}
              </span>
            ))}
            {activePresenceUsers.length > 3 ? (
              <span className="status-pill presence-status">+{activePresenceUsers.length - 3} more</span>
            ) : null}
            {userControl}
          </div>
        </header>

        <div className="toolbar" aria-label="Sheet tools">
          <button className="icon-button" onClick={undoLastChange} disabled={!undoStack.length || Boolean(busyAction)} title="Undo">
            <Undo2 size={17} aria-hidden />
          </button>
          <button className="icon-button" onClick={redoLastChange} disabled={!redoStack.length || Boolean(busyAction)} title="Redo">
            <Redo2 size={17} aria-hidden />
          </button>
          <button
            className={activeFormatting.bold ? "icon-button active" : "icon-button"}
            onClick={() => toggleActiveFormatting("bold")}
            disabled={!activeCell || Boolean(busyAction)}
            title="Bold (Ctrl/Cmd+B)"
          >
            <Bold size={17} aria-hidden />
          </button>
          <button
            className={activeFormatting.italic ? "icon-button active" : "icon-button"}
            onClick={() => toggleActiveFormatting("italic")}
            disabled={!activeCell || Boolean(busyAction)}
            title="Italic (Ctrl/Cmd+I)"
          >
            <Italic size={17} aria-hidden />
          </button>
          <button
            className={activeFormatting.underline ? "icon-button active" : "icon-button"}
            onClick={() => toggleActiveFormatting("underline")}
            disabled={!activeCell || Boolean(busyAction)}
            title="Underline (Ctrl/Cmd+U)"
          >
            <Underline size={17} aria-hidden />
          </button>
          <div className="search-box">
            <Search size={16} aria-hidden />
            <input
              aria-label="Search sheet"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
              placeholder="Search"
            />
          </div>
          <label className="select-control">
            <ArrowDownUp size={16} aria-hidden />
            <select
              aria-label="Sort column"
              value={sortColumnId}
              onChange={(event) => {
                setSortColumnId(event.target.value);
                if (!event.target.value) setSortDirection("asc");
              }}
            >
              <option value="">Sort</option>
              {grid?.columns.map((column) => (
                <option key={column.id} value={column.id}>
                  {column.name}
                </option>
              ))}
            </select>
          </label>
          <label className="select-control compact-select-control">
            <select
              aria-label="Sort direction"
              value={sortDirection}
              disabled={!sortColumnId}
              onChange={(event) => setSortDirection(event.target.value === "desc" ? "desc" : "asc")}
            >
              <option value="asc">Ascending</option>
              <option value="desc">Descending</option>
            </select>
          </label>
          <label className="select-control">
            <Filter size={16} aria-hidden />
            <select aria-label="Saved view" value={activeViewId} onChange={(event) => applyView(event.target.value)}>
              <option value="">Default view</option>
              {grid?.views.map((view) => (
                <option key={view.id} value={view.id}>
                  {view.name}
                </option>
              ))}
            </select>
          </label>
          <button className="icon-button" onClick={saveView} disabled={!selectedSheetId || busyAction === "view"} title="Save view">
            <Save size={17} aria-hidden />
          </button>
          <button
            className={freezeFirstColumn ? "text-button active" : "text-button"}
            onClick={() => setFreezeFirstColumn((current) => !current)}
            disabled={!grid || Boolean(busyAction)}
            title={freezeFirstColumn ? "Unfreeze first visible column" : "Freeze first visible column"}
          >
            <FileSpreadsheet size={16} aria-hidden />
            {freezeFirstColumn ? "Unfreeze" : "Freeze"}
          </button>
          <button className="icon-button" onClick={addColumn} disabled={!selectedSheetId || busyAction === "column"} title="Add column">
            <Plus size={17} aria-hidden />
          </button>
          <button className="icon-button" onClick={addRows} disabled={!selectedSheetId || busyAction === "rows"} title="Add rows">
            <Rows3 size={17} aria-hidden />
          </button>
          <button
            className="icon-button"
            onClick={() => createProject(workspaceIdForProject(activeProjectId()))}
            disabled={!workspaces.length || busyAction === "project"}
            title="New project"
          >
            <FolderPlus size={17} aria-hidden />
          </button>
          <button className="icon-button" onClick={() => fileInputRef.current?.click()} disabled={!selectedSheetId} title="Import CSV">
            <Upload size={17} aria-hidden />
          </button>
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,text/csv"
            className="hidden-input"
            onChange={(event) => importCsv(event.target.files?.[0])}
          />
          <button className="icon-button" onClick={exportCsv} disabled={!selectedSheet} title="Export CSV">
            <Download size={17} aria-hidden />
          </button>
          <button className="text-button" onClick={exportXlsx} disabled={!selectedSheet || busyAction === "export"}>
            <Download size={16} aria-hidden />
            Excel
          </button>
          <button className="text-button" onClick={exportPdf} disabled={!selectedSheet || busyAction === "export"}>
            <Download size={16} aria-hidden />
            PDF
          </button>
          <button className="text-button" onClick={queueSync} disabled={!selectedSheetId || busyAction === "sync"}>
            {busyAction === "sync" ? <Loader2 size={16} className="spin" aria-hidden /> : <CloudUpload size={16} aria-hidden />}
            Sync
          </button>
        </div>

        <div className="formula-bar" aria-label="Formula bar">
          <input
            className="address-box"
            value={addressDraft}
            disabled={!grid || Boolean(busyAction)}
            aria-label="Go to cell"
            title="Go to cell"
            onChange={(event) => setAddressDraft(event.target.value)}
            onFocus={() => setAddressDraft(activeCell?.reference || "")}
            onBlur={() => setAddressDraft(activeCell?.reference || "")}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                if (goToAddress(event.currentTarget.value)) {
                  event.currentTarget.blur();
                }
              }
              if (event.key === "Escape") {
                event.preventDefault();
                setAddressDraft(activeCell?.reference || "");
                event.currentTarget.blur();
              }
            }}
          />
          <span className="formula-prefix">fx</span>
          <div className="formula-input-wrap">
            <input
              ref={formulaInputRef}
              className="formula-input"
              value={formulaDraft}
              disabled={!activeCell || Boolean(busyAction)}
              aria-label="Cell value or formula"
              autoComplete="off"
              onChange={(event) => {
                const nextValue = event.currentTarget.value;
                setFormulaDraft(nextValue);
                refreshFormulaSuggestions(event.currentTarget, nextValue);
              }}
              onFocus={(event) => refreshFormulaSuggestions(event.currentTarget, event.currentTarget.value)}
              onClick={(event) => refreshFormulaSuggestions(event.currentTarget, event.currentTarget.value)}
              onBlur={(event) => {
                commitFormulaBar(event.currentTarget.value);
                setFormulaSuggestionContext(null);
              }}
              onKeyUp={(event) => {
                if (!["ArrowDown", "ArrowUp", "Enter", "Tab", "Escape"].includes(event.key)) {
                  refreshFormulaSuggestions(event.currentTarget, event.currentTarget.value);
                }
              }}
              onKeyDown={(event) => {
                if (formulaSuggestionContext) {
                  if (event.key === "ArrowDown") {
                    event.preventDefault();
                    moveFormulaSuggestion(1);
                    return;
                  }
                  if (event.key === "ArrowUp") {
                    event.preventDefault();
                    moveFormulaSuggestion(-1);
                    return;
                  }
                  if (event.key === "Enter" || event.key === "Tab") {
                    event.preventDefault();
                    applyFormulaSuggestion();
                    return;
                  }
                  if (event.key === "Escape") {
                    event.preventDefault();
                    setFormulaSuggestionContext(null);
                    return;
                  }
                }
                if (event.key === "Enter") {
                  event.currentTarget.blur();
                }
                if (event.key === "Escape") {
                  const originalValue = activeCell?.value || "";
                  event.currentTarget.value = originalValue;
                  setFormulaDraft(originalValue);
                  setFormulaSuggestionContext(null);
                  event.currentTarget.blur();
                }
              }}
            />
            {formulaSuggestionContext ? (
              <div className="formula-suggestions" role="listbox" aria-label="Formula suggestions">
                {formulaSuggestionContext.suggestions.map((formula, index) => (
                  <button
                    className={index === formulaSuggestionContext.selectedIndex ? "formula-suggestion active" : "formula-suggestion"}
                    key={formula.snippet}
                    onMouseDown={(event) => {
                      event.preventDefault();
                      applyFormulaSuggestion(index);
                    }}
                    role="option"
                    aria-selected={index === formulaSuggestionContext.selectedIndex}
                  >
                    <strong>{formulaName(formula.snippet)}</strong>
                    <span>{formula.description}</span>
                  </button>
                ))}
              </div>
            ) : null}
          </div>
        </div>

        <div className="sync-slot">
          {syncNotice ? (
            <div className={`sync-message ${syncNoticeTone}`}>
              <strong>Sync {syncNotice.status}</strong>
              <span>{syncNotice.message}</span>
            </div>
          ) : null}
        </div>

        <div className="structure-bar" aria-label="Row and column actions">
          <span className="structure-label">{activeCell ? `Active ${activeCell.reference}` : "No active cell"}</span>
          <label className="select-control">
            <span>Type</span>
            <select
              aria-label="Active column type"
              value={activeColumn?.type || "text"}
              disabled={!activeColumn || Boolean(busyAction)}
              onChange={(event) => changeActiveColumnType(event.target.value as ColumnType)}
            >
              {columnTypes.map((type) => (
                <option key={type} value={type}>
                  {type}
                </option>
              ))}
            </select>
          </label>
          <button className="text-button" onClick={() => insertActiveColumn("left")} disabled={!activeColumn || Boolean(busyAction)}>
            Insert left
          </button>
          <button className="text-button" onClick={() => insertActiveColumn("right")} disabled={!activeColumn || Boolean(busyAction)}>
            Insert right
          </button>
          <button className="text-button" onClick={hideActiveColumn} disabled={!activeColumn || Boolean(busyAction)}>
            Hide column
          </button>
          <button className="text-button danger-button" onClick={deleteActiveColumn} disabled={!activeColumn || Boolean(busyAction)}>
            Delete column
          </button>
          <button className="text-button" onClick={hideActiveRow} disabled={!activeRow || Boolean(busyAction)}>
            Hide row
          </button>
          <button className="text-button" onClick={() => insertActiveRow("above")} disabled={!activeRow || Boolean(busyAction)}>
            Insert above
          </button>
          <button className="text-button" onClick={() => insertActiveRow("below")} disabled={!activeRow || Boolean(busyAction)}>
            Insert below
          </button>
          <label className="number-control">
            <span>Row height</span>
            <input
              type="number"
              min={24}
              max={220}
              step={1}
              defaultValue={activeRow?.height || 38}
              disabled={!activeRow || Boolean(busyAction)}
              key={activeRow?.id || "no-row-height"}
              aria-label="Active row height"
              onBlur={(event) => updateActiveRowHeight(Number(event.currentTarget.value))}
              onKeyDown={(event) => {
                if (event.key === "Enter") event.currentTarget.blur();
                if (event.key === "Escape") {
                  event.currentTarget.value = String(activeRow?.height || 38);
                  event.currentTarget.blur();
                }
              }}
            />
          </label>
          <button className="text-button danger-button" onClick={deleteActiveRow} disabled={!activeRow || Boolean(busyAction)}>
            Delete row
          </button>
          <button
            className="text-button"
            onClick={unhideAllColumns}
            disabled={
              !selectedSheetId ||
              (!viewHiddenColumnIds.length && !grid?.columns.some((column) => column.hidden)) ||
              Boolean(busyAction)
            }
          >
            Unhide columns
          </button>
          <button
            className="text-button"
            onClick={unhideAllRows}
            disabled={!selectedSheetId || !grid?.rows.some((row) => row.hidden) || Boolean(busyAction)}
          >
            Unhide rows
          </button>
        </div>

        {error ? <div className="error-banner">{error}</div> : null}

        <section className="sheet-surface">
          {loading && !grid ? (
            <div className="loading-state">
              <Loader2 size={28} className="spin" aria-hidden />
            </div>
          ) : grid ? (
            <SheetGrid
              grid={grid}
              search={search}
              sortColumnId={sortColumnId}
              sortDirection={sortDirection}
              viewHiddenColumnIds={viewHiddenColumnIds}
              freezeFirstColumn={freezeFirstColumn}
              presence={presence}
              cellJump={cellJump}
              onCellsEdited={updateCells}
              onActiveCellChange={handleActiveCellChange}
              onSelectionCellsChange={setSelectedFormattingCells}
              onColumnWidthChanged={updateColumnWidth}
            />
          ) : (
            <div className="empty-state">
              <button className="primary-button" onClick={createSheet}>
                <Plus size={16} aria-hidden />
                New sheet
              </button>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
