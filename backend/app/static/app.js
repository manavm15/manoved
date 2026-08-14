(function () {
  const root = document.getElementById("root");
  const localDemoEmail = "local.user@smartpage.dev";
  const mockAuthHeaders = {
    "X-SmartPage-User": localDemoEmail,
    "X-SmartPage-Tenant": "local-workspace",
    "X-SmartPage-Tenant-Name": "Local Workspace"
  };
  const headers = {
    "Content-Type": "application/json",
    ...mockAuthHeaders
  };
  const publicFormToken = new URLSearchParams(window.location.search).get("form") || "";

  const state = {
    workspaces: [],
    sheets: [],
    selectedSheetId: null,
    grid: null,
    syncTarget: null,
    syncToast: null,
    automations: [],
    forms: [],
    formSourceColumns: {},
    publicForm: null,
    publicFormLoading: Boolean(publicFormToken),
    publicFormLoadError: "",
    publicFormStatus: "",
    publicFormError: "",
    publicFormSubmission: null,
    publicFormEditing: false,
    publicFormDraftValues: {},
    publicFormHistory: [],
    publicFormHistoryOpen: false,
    publicFormHistoryLoading: false,
    publicFormHistoryError: "",
    automationEmailStatus: null,
    automationStatus: "",
    search: "",
    findText: "",
    replaceText: "",
    findMatchIndex: -1,
    columnFilters: {},
    viewHiddenColumnIds: [],
    sortColumnId: "",
    sortDirection: "asc",
    activeViewId: "",
    activeCell: null,
    selection: null,
    selectionMode: "cells",
    multiSelection: [],
    editingCell: null,
    referenceHighlights: [],
    clipboardAction: null,
    ribbonTab: "home",
    aiPrompt: "",
    aiMode: "formula",
    aiStatus: "",
    aiInfo: null,
    sidebarHidden: false,
    sidebarPinned: true,
    collapsedWorkspaces: {},
    collapsedProjects: {},
    linkedScopeApplied: false,
    freezeFirstColumn: false,
    contextMenu: null,
    accessDialog: null,
    actionDialog: null,
    gridScrollTop: 0,
    gridScrollLeft: 0,
    gridViewportHeight: 620,
    gridVirtualStart: 0,
    gridVirtualEnd: 0,
    presence: [],
    currentUser: null,
    connected: false,
    sharedStateSavedAt: "",
    undoStack: [],
    redoStack: [],
    busy: false,
    error: ""
  };

  let socket = null;
  let socketSheetId = null;
  let activeInput = null;
  let formulaInput = null;
  let formulaSuggestEl = null;
  let formulaSuggestionContext = null;
  let preserveSelectionOnFocus = false;
  let pendingContextSelection = null;
  let lastPresenceCellSignature = "";
  let socketGeneration = 0;
  let sharedStatePollInFlight = false;
  let sharedStatePollTimer = null;
  let syncToastTimer = null;
  let realtimeGridRefreshInFlight = false;
  let realtimeGridRefreshPendingSheetId = null;
  let actionDialogResolve = null;
  let gridScrollRenderFrame = null;
  let scrollbarDrag = null;
  let lastHandledClipboardEventAt = 0;
  let pendingGridScrollSnapshot = null;
  let accessUserSearchTimer = null;
  let gridDerivedCache = {};

  const ribbonTabs = ["home", "insert", "formulas", "ai", "data", "forms", "automations", "view", "export"];
  const historyLimit = 50;
  const defaultRowHeight = 38;
  const minColumnWidth = 80;
  const maxColumnWidth = 720;
  const virtualRowOverscan = 54;
  const wheelScrollMultiplier = 1.65;
  const formattingKeys = ["bold", "italic", "underline", "wrapText"];
  const formattingColorKeys = ["textColor", "backgroundColor"];
  const formattingAlignmentValues = ["left", "center", "right"];
  const smartpageClipboardMime = "application/x-smartpage-selection";
  const textColorSwatches = ["#172033", "#0d766e", "#2f80ff", "#8a1f11", "#7a3db8"];
  const fillColorSwatches = ["", "#fff7cc", "#e6f6f2", "#edf6ff", "#f4e8ff", "#fff0ec"];
  const referenceColors = [
    { color: "#2f80ff", background: "rgba(47, 128, 255, 0.14)" },
    { color: "#d65a31", background: "rgba(214, 90, 49, 0.14)" },
    { color: "#7a3db8", background: "rgba(122, 61, 184, 0.14)" },
    { color: "#0d8b62", background: "rgba(13, 139, 98, 0.14)" },
    { color: "#c08a00", background: "rgba(192, 138, 0, 0.15)" },
    { color: "#c23a7a", background: "rgba(194, 58, 122, 0.14)" },
    { color: "#3c6f8f", background: "rgba(60, 111, 143, 0.14)" },
    { color: "#8f5b2f", background: "rgba(143, 91, 47, 0.14)" }
  ];
  const formulaSnippets = [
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
    { label: "Year", snippet: "YEAR()", cursorOffset: -1, description: "Year from a date" },
    { label: "Month", snippet: "MONTH()", cursorOffset: -1, description: "Month from a date" },
    { label: "Day", snippet: "DAY()", cursorOffset: -1, description: "Day from a date" },
    { label: "Hour", snippet: "HOUR()", cursorOffset: -1, description: "Hour from a time" },
    { label: "Minute", snippet: "MINUTE()", cursorOffset: -1, description: "Minute from a time" },
    { label: "Second", snippet: "SECOND()", cursorOffset: -1, description: "Second from a time" },
    { label: "Concat", snippet: 'CONCAT("","")', cursorOffset: -4, description: "Join text values" },
    { label: "IF", snippet: 'IF(A1>0,"yes","no")', cursorOffset: 0, description: "Conditional value" },
    { label: "UPPER", snippet: "UPPER()", cursorOffset: -1, description: "Uppercase text" },
    { label: "LOWER", snippet: "LOWER()", cursorOffset: -1, description: "Lowercase text" },
    { label: "TRIM", snippet: "TRIM()", cursorOffset: -1, description: "Remove extra spaces" }
  ];
  const filterOperators = [
    ["contains", "Contains"],
    ["not_equal", "Not equal"],
    ["equals", "Equals"],
    ["gt", ">"],
    ["gte", ">="],
    ["lt", "<"],
    ["lte", "<="],
    ["startswith", "Starts with"],
    ["endswith", "Ends with"]
  ];
  const filterOperatorSet = new Set(filterOperators.map(([value]) => value));
  const accessLevels = [
    ["view", "Can view"],
    ["edit", "Can edit"],
    ["share", "Can share"],
    ["all", "All rights"]
  ];

  function clamp(value, min, max) {
    return Math.max(min, Math.min(max, value));
  }

  function escapeHtml(value) {
    return String(value || "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#039;");
  }

  function escapeRegExp(value) {
    return String(value || "").replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  function displayUserName(user) {
    const name = typeof user === "object" && user ? String(user.name || "").trim() : "";
    if (name && name !== localDemoEmail) return name;
    const email = typeof user === "object" && user ? user.email : user;
    const value = String(email || "").trim();
    if (!value || value === localDemoEmail) return "You";
    if (value.endsWith("@smartpage.dev")) return value.replace(/@smartpage\.dev$/i, "");
    if (value.includes("@")) return value.split("@")[0].replaceAll(".", " ");
    return value;
  }

  function syncToastTone(status) {
    const value = String(status || "").toLowerCase();
    if (["synced", "succeeded", "skipped"].includes(value)) return "success";
    if (["failed", "blocked", "needs_permission", "needs_config"].includes(value)) return "warning";
    return "info";
  }

  function syncToastTitle(status) {
    const value = String(status || "").toLowerCase();
    if (value === "queued" || value === "pending") return "Queued";
    if (value === "syncing" || value === "running") return "Syncing...";
    if (value === "waiting") return "Waiting";
    if (value === "synced" || value === "succeeded") return "Synced";
    if (value === "skipped") return "Sync skipped";
    if (value === "needs_permission") return "Permission needed";
    if (value === "needs_config") return "Configuration needed";
    if (value === "failed" || value === "blocked") return "Sync failed";
    return value ? value.replaceAll("_", " ") : "Sync";
  }

  function setSyncToast(status, message = "") {
    const value = String(status || "").toLowerCase();
    if (!value) return;
    if (syncToastTimer) {
      window.clearTimeout(syncToastTimer);
      syncToastTimer = null;
    }
    const now = new Date();
    state.syncToast = {
      status: value,
      tone: syncToastTone(value),
      title: syncToastTitle(value),
      message: message || (value === "synced" ? `Synced at ${now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}` : ""),
      at: now.getTime()
    };
    if (value === "synced" || value === "succeeded" || value === "skipped") {
      const toastAt = state.syncToast.at;
      syncToastTimer = window.setTimeout(() => {
        if (state.syncToast && state.syncToast.at === toastAt) {
          state.syncToast = null;
          updateSyncToastDom();
        }
      }, 3600);
    }
  }

  function applySyncStatus(status, message = "") {
    if (!status) return;
    setSyncToast(status, message);
    if (state.grid) {
      state.grid.sheet.sync_status = status;
      state.sheets = state.sheets.map((sheet) =>
        sheet.id === state.grid.sheet.id ? { ...sheet, sync_status: status } : sheet
      );
    }
  }

  function brandLogoHtml() {
    return `
      <span class="brand-logo" aria-hidden="true">
        <svg viewBox="0 0 32 32">
          <rect x="5" y="6" width="18" height="20" rx="4" fill="#ffffff" opacity="0.96"></rect>
          <path d="M20 6h2.2c2.1 0 3.8 1.7 3.8 3.8V12h-6V6z" fill="#75d7cf"></path>
          <path d="M9 12h12M9 17h14M9 22h10" stroke="#172033" stroke-width="1.7" stroke-linecap="round"></path>
          <path d="M13 10v14M18 10v14" stroke="#0d766e" stroke-width="1.5" stroke-linecap="round"></path>
          <circle cx="24" cy="23" r="3.6" fill="#ffbf5f"></circle>
        </svg>
      </span>
    `;
  }

  async function request(path, options) {
    const isForm = options && options.body instanceof FormData;
    const response = await fetch(path, {
      ...options,
      headers: {
        ...(isForm ? {} : headers),
        ...(options && options.headers ? options.headers : {})
      }
    });
    if (!response.ok) {
      const text = await response.text();
      let message = text;
      try {
        const payload = JSON.parse(text);
        if (payload && payload.detail) {
          message =
            typeof payload.detail === "string"
              ? payload.detail
              : payload.detail.message || payload.detail.code || text;
        }
      } catch {
        // Keep the raw response body when it is not JSON.
      }
      throw new Error(message || `Request failed with ${response.status}`);
    }
    if (response.status === 204) return null;
    return response.json();
  }

  function cellKey(rowId, columnId) {
    return `${rowId}:${columnId}`;
  }

  function columnLabel(index) {
    let value = index + 1;
    let label = "";
    while (value > 0) {
      const remainder = (value - 1) % 26;
      label = String.fromCharCode(65 + remainder) + label;
      value = Math.floor((value - 1) / 26);
    }
    return label;
  }

  function defaultColumnName(index) {
    return `Column ${columnLabel(index)}`;
  }

  function cellReference(columnIndex, rowIndex) {
    return `${columnLabel(columnIndex)}${rowIndex + 1}`;
  }

  function columnIndexFromLabel(label) {
    let value = 0;
    for (const character of label.toUpperCase()) {
      const code = character.charCodeAt(0);
      if (code < 65 || code > 90) return -1;
      value = value * 26 + (code - 64);
    }
    return value - 1;
  }

  function parseCellReference(value) {
    const match = String(value || "")
      .trim()
      .match(/^\$?([A-Za-z]+)\$?([1-9][0-9]*)$/);
    if (!match) return null;
    const columnIndex = columnIndexFromLabel(match[1]);
    const rowIndex = Number(match[2]) - 1;
    if (columnIndex < 0 || rowIndex < 0) return null;
    return { rowIndex, columnIndex };
  }

  function parseColumnReference(value) {
    const match = String(value || "")
      .trim()
      .match(/^\$?([A-Za-z]+)$/);
    if (!match) return null;
    const columnIndex = columnIndexFromLabel(match[1]);
    return columnIndex < 0 ? null : columnIndex;
  }

  function parseRowReference(value) {
    const match = String(value || "")
      .trim()
      .match(/^\$?([1-9][0-9]*)$/);
    if (!match) return null;
    const rowIndex = Number(match[1]) - 1;
    return rowIndex < 0 ? null : rowIndex;
  }

  function parseAddressRange(value) {
    const text = String(value || "").trim();
    if (!text) return null;
    const parts = text.split(":").map((part) => part.trim()).filter(Boolean);
    if (parts.length === 1) {
      const parsed = parseCellReference(parts[0]);
      return parsed
        ? {
            rowStart: parsed.rowIndex,
            rowEnd: parsed.rowIndex,
            columnStart: parsed.columnIndex,
            columnEnd: parsed.columnIndex,
            mode: "cells"
          }
        : null;
    }
    if (parts.length !== 2) return null;
    const start = parseCellReference(parts[0]);
    const end = parseCellReference(parts[1]);
    if (start && end) {
      return {
        rowStart: Math.min(start.rowIndex, end.rowIndex),
        rowEnd: Math.max(start.rowIndex, end.rowIndex),
        columnStart: Math.min(start.columnIndex, end.columnIndex),
        columnEnd: Math.max(start.columnIndex, end.columnIndex),
        mode: "cells"
      };
    }
    const startColumn = parseColumnReference(parts[0]);
    const endColumn = parseColumnReference(parts[1]);
    if (startColumn !== null && endColumn !== null) {
      return {
        rowStart: 0,
        rowEnd: Number.MAX_SAFE_INTEGER,
        columnStart: Math.min(startColumn, endColumn),
        columnEnd: Math.max(startColumn, endColumn),
        mode: "columns"
      };
    }
    const startRow = parseRowReference(parts[0]);
    const endRow = parseRowReference(parts[1]);
    if (startRow !== null && endRow !== null) {
      return {
        rowStart: Math.min(startRow, endRow),
        rowEnd: Math.max(startRow, endRow),
        columnStart: 0,
        columnEnd: Number.MAX_SAFE_INTEGER,
        mode: "rows"
      };
    }
    return null;
  }

  function cycleReferenceLock(input) {
    if (!input || !input.value || !input.value.trim().startsWith("=")) return false;
    const cursor = input.selectionStart ?? input.value.length;
    const references = [...input.value.matchAll(/\$?[A-Za-z]+\$?[1-9][0-9]*/g)];
    const match = references.find((candidate) => {
      const start = candidate.index || 0;
      const end = start + candidate[0].length;
      return cursor >= start && cursor <= end;
    });
    if (!match) return false;
    const start = match.index || 0;
    const end = start + match[0].length;
    const parts = match[0].match(/^(\$?)([A-Za-z]+)(\$?)([1-9][0-9]*)$/);
    if (!parts) return false;
    const [, columnAbsolute, label, rowAbsolute, rowNumber] = parts;
    const currentMode =
      columnAbsolute && rowAbsolute
        ? "both"
        : rowAbsolute
          ? "row"
          : columnAbsolute
            ? "column"
            : "relative";
    const nextMode =
      currentMode === "relative"
        ? "both"
        : currentMode === "both"
          ? "row"
          : currentMode === "row"
            ? "column"
            : "relative";
    const nextReference =
      nextMode === "both"
        ? `$${label.toUpperCase()}$${rowNumber}`
        : nextMode === "row"
          ? `${label.toUpperCase()}$${rowNumber}`
          : nextMode === "column"
            ? `$${label.toUpperCase()}${rowNumber}`
            : `${label.toUpperCase()}${rowNumber}`;
    input.value = `${input.value.slice(0, start)}${nextReference}${input.value.slice(end)}`;
    const nextCursor = start + nextReference.length;
    input.setSelectionRange(nextCursor, nextCursor);
    formulaInput = input;
    updateReferenceHighlights(input.value);
    applyReferenceHighlightClasses();
    updateFormulaSuggestions(input);
    return true;
  }

  function sameCell(cell, rowId, columnId) {
    return Boolean(cell && cell.rowId === rowId && cell.columnId === columnId);
  }

  function cellControlFromElement(element) {
    if (!element || !element.closest) return null;
    const directControl = element.closest(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']");
    if (directControl) return directControl;
    const cell = element.closest("td[data-row-index][data-column-index]");
    return cell ? cell.querySelector(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']") : null;
  }

  function selectedRange() {
    if (!state.selection) return null;
    return {
      rowStart: Math.min(state.selection.anchorRow, state.selection.focusRow),
      rowEnd: Math.max(state.selection.anchorRow, state.selection.focusRow),
      columnStart: Math.min(state.selection.anchorColumn, state.selection.focusColumn),
      columnEnd: Math.max(state.selection.anchorColumn, state.selection.focusColumn)
    };
  }

  function snapshotSelection() {
    return {
      selection: state.selection ? { ...state.selection } : null,
      selectionMode: state.selectionMode,
      multiSelection: state.multiSelection.map((cell) => ({ ...cell }))
    };
  }

  function restoreSelection(snapshot) {
    if (!snapshot) return;
    state.selection = snapshot.selection ? { ...snapshot.selection } : null;
    state.selectionMode = snapshot.selectionMode || "cells";
    state.multiSelection = (snapshot.multiSelection || []).map((cell) => ({ ...cell }));
  }

  function isFullColumnRange(range, rows) {
    return Boolean(range && rows.length && range.rowStart === 0 && range.rowEnd === rows.length - 1);
  }

  function isFullRowRange(range, columns) {
    return Boolean(range && columns.length && range.columnStart === 0 && range.columnEnd === columns.length - 1);
  }

  function selectedAddressLabel() {
    const data = activeCellData();
    if (!data) return "";
    const range = selectedRange();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!range || state.multiSelection.length) return data.reference;
    if (range.rowStart === range.rowEnd && range.columnStart === range.columnEnd) {
      return cellReference(range.columnStart, range.rowStart);
    }
    if (state.selectionMode === "columns" || isFullColumnRange(range, rows)) {
      const start = columnLabel(range.columnStart);
      const end = columnLabel(range.columnEnd);
      return start === end ? start : `${start}:${end}`;
    }
    if (state.selectionMode === "rows" || isFullRowRange(range, columns)) {
      const start = String(range.rowStart + 1);
      const end = String(range.rowEnd + 1);
      return start === end ? start : `${start}:${end}`;
    }
    const start = cellReference(range.columnStart, range.rowStart);
    const end = cellReference(range.columnEnd, range.rowEnd);
    return start === end ? start : `${start}:${end}`;
  }

  function selectedCellCount() {
    if (state.multiSelection.length) return selectedCells().length;
    const range = selectedRange();
    if (!range) return 0;
    return (range.rowEnd - range.rowStart + 1) * (range.columnEnd - range.columnStart + 1);
  }

  function selectedCellKey(rowId, columnId) {
    return `${rowId}:${columnId}`;
  }

  function isCellSelected(rowIndex, columnIndex) {
    if (state.multiSelection.length) {
      const row = visibleRows()[rowIndex];
      const column = visibleColumns()[columnIndex];
      if (!row || !column) return false;
      return state.multiSelection.some(
        (cell) => cell.rowId === row.id && cell.columnId === column.id
      );
    }
    const range = selectedRange();
    if (!range) return false;
    return (
      rowIndex >= range.rowStart &&
      rowIndex <= range.rowEnd &&
      columnIndex >= range.columnStart &&
      columnIndex <= range.columnEnd
    );
  }

  function shouldPreserveSelectionForFocusedCell(input) {
    if (!input || !state.grid || selectedCellCount() <= 1) return false;
    const rowIndex = Number(input.dataset.rowIndex);
    const columnIndex = Number(input.dataset.columnIndex);
    if (!Number.isInteger(rowIndex) || !Number.isInteger(columnIndex)) return false;
    return isCellSelected(rowIndex, columnIndex);
  }

  function selectRange(
    anchorRow,
    anchorColumn,
    focusRow = anchorRow,
    focusColumn = anchorColumn,
    keepMultiSelection = false,
    mode = "cells"
  ) {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) {
      state.selection = null;
      state.selectionMode = "cells";
      if (!keepMultiSelection) state.multiSelection = [];
      return;
    }
    if (!keepMultiSelection) state.multiSelection = [];
    state.selectionMode = mode;
    state.selection = {
      anchorRow: Math.max(0, Math.min(rows.length - 1, anchorRow)),
      anchorColumn: Math.max(0, Math.min(columns.length - 1, anchorColumn)),
      focusRow: Math.max(0, Math.min(rows.length - 1, focusRow)),
      focusColumn: Math.max(0, Math.min(columns.length - 1, focusColumn))
    };
  }

  function extractFormulaReferences(value) {
    const text = String(value || "").trim();
    if (!text.startsWith("=")) return [];
    const references = new Map();
    const addReference = (reference) => {
      const normalized = String(reference || "").toUpperCase();
      if (!normalized || references.has(normalized)) return;
      const color = referenceColors[references.size % referenceColors.length];
      references.set(normalized, {
        reference: normalized,
        order: references.size + 1,
        color: color.color,
        background: color.background
      });
    };
    for (const match of text.matchAll(/(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*):\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])/g)) {
      const startColumnIndex = columnIndexFromLabel(match[1]);
      const endColumnIndex = columnIndexFromLabel(match[3]);
      const startRowIndex = Number(match[2]) - 1;
      const endRowIndex = Number(match[4]) - 1;
      if (startColumnIndex < 0 || endColumnIndex < 0) continue;
      const columns = visibleColumns();
      const rows = visibleRows();
      const columnStart = Math.max(0, Math.min(startColumnIndex, endColumnIndex));
      const columnEnd = Math.min(columns.length - 1, Math.max(startColumnIndex, endColumnIndex));
      const rowStart = Math.max(0, Math.min(startRowIndex, endRowIndex));
      const rowEnd = Math.min(rows.length - 1, Math.max(startRowIndex, endRowIndex));
      for (let rowIndex = rowStart; rowIndex <= rowEnd; rowIndex += 1) {
        for (let columnIndex = columnStart; columnIndex <= columnEnd; columnIndex += 1) {
          addReference(cellReference(columnIndex, rowIndex));
        }
      }
    }
    for (const match of text.matchAll(/(?<![A-Za-z0-9_])\$?([A-Za-z]+)\$?([1-9][0-9]*)(?![A-Za-z0-9_])/g)) {
      addReference(`${match[1].toUpperCase()}${match[2]}`);
    }
    return [...references.values()];
  }

  function updateReferenceHighlights(value) {
    state.referenceHighlights = extractFormulaReferences(value);
  }

  function referenceHighlightFor(reference) {
    return state.referenceHighlights.find((highlight) => highlight.reference === reference);
  }

  function referenceCellStyle(highlight) {
    if (!highlight) return "";
    return `--reference-color:${highlight.color};--reference-bg:${highlight.background};`;
  }

  function renderReferenceBadge(highlight) {
    return highlight ? `<span class="reference-badge">${highlight.order}</span>` : "";
  }

  function applyReferenceHighlightClasses() {
    root.querySelectorAll("td.reference-cell").forEach((cell) => {
      cell.classList.remove("reference-cell");
      cell.style.removeProperty("--reference-color");
      cell.style.removeProperty("--reference-bg");
      cell.removeAttribute("data-reference-order");
      cell.querySelectorAll(".reference-badge").forEach((badge) => badge.remove());
    });
    state.referenceHighlights.forEach((highlight) => {
      const cell = root.querySelector(`td[data-ref="${highlight.reference}"]`);
      if (!cell) return;
      cell.classList.add("reference-cell");
      cell.style.setProperty("--reference-color", highlight.color);
      cell.style.setProperty("--reference-bg", highlight.background);
      cell.setAttribute("data-reference-order", String(highlight.order));
      const badge = document.createElement("span");
      badge.className = "reference-badge";
      badge.textContent = String(highlight.order);
      cell.appendChild(badge);
    });
  }

  function applySelectionClasses() {
    root.querySelectorAll("td.selected-cell,td.range-selected,td.selection-corner").forEach((cell) => {
      cell.classList.remove("selected-cell", "range-selected", "selection-corner");
    });
    root.querySelectorAll("th.selected-column").forEach((header) => header.classList.remove("selected-column"));
    root.querySelectorAll("td.row-num.selected-row").forEach((header) => header.classList.remove("selected-row"));
    root.querySelectorAll("th.row-num.selected-all").forEach((header) => header.classList.remove("selected-all"));
    if (state.multiSelection.length) {
      for (const { rowIndex, columnIndex } of selectedCells()) {
        const cell = root.querySelector(`td[data-row-index="${rowIndex}"][data-column-index="${columnIndex}"]`);
        if (cell) cell.classList.add("selected-cell");
      }
      return;
    }
    const range = selectedRange();
    if (!range) return;
    const isMultiSelection =
      range.rowStart !== range.rowEnd || range.columnStart !== range.columnEnd;
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const cell = root.querySelector(`td[data-row-index="${rowIndex}"][data-column-index="${columnIndex}"]`);
        if (cell) {
          cell.classList.add("selected-cell");
          if (isMultiSelection) cell.classList.add("range-selected");
          if (isMultiSelection && rowIndex === range.rowEnd && columnIndex === range.columnEnd) {
            cell.classList.add("selection-corner");
          }
        }
      }
    }
    for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
      const header = root.querySelector(`th[data-column-index="${columnIndex}"]`);
      if (header) header.classList.add("selected-column");
    }
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      const header = root.querySelector(`td.row-num[data-row-index="${rowIndex}"]`);
      if (header) header.classList.add("selected-row");
    }
    const rows = visibleRows();
    const columns = visibleColumns();
    if (
      rows.length &&
      columns.length &&
      range.rowStart === 0 &&
      range.columnStart === 0 &&
      range.rowEnd === rows.length - 1 &&
      range.columnEnd === columns.length - 1
    ) {
      const header = root.querySelector("th.row-num");
      if (header) header.classList.add("selected-all");
    }
  }

  function clipboardCellKeySet(action = state.clipboardAction) {
    if (!action || !Array.isArray(action.cells)) return new Set();
    return new Set(action.cells.map((cell) => selectedCellKey(cell.rowId, cell.columnId)));
  }

  function clearClipboardClasses() {
    root.querySelectorAll("td.clipboard-copy-cell,td.clipboard-cut-cell").forEach((cell) => {
      cell.classList.remove("clipboard-copy-cell", "clipboard-cut-cell");
    });
  }

  function applyClipboardClasses() {
    clearClipboardClasses();
    const action = state.clipboardAction;
    if (!state.grid || !action || action.sheetId !== state.grid.sheet.id) return;
    const keys = clipboardCellKeySet(action);
    root.querySelectorAll("td[data-row-id][data-column-id]").forEach((cell) => {
      const key = selectedCellKey(cell.dataset.rowId, cell.dataset.columnId);
      if (!keys.has(key)) return;
      cell.classList.add(action.operation === "cut" ? "clipboard-cut-cell" : "clipboard-copy-cell");
    });
  }

  function setClipboardAction(operation, payload = null) {
    if (!state.grid) return;
    const cells = selectedCells().map(({ row, column }) => ({
      rowId: row.id,
      columnId: column.id
    }));
    if (!cells.length) return;
    state.clipboardAction = {
      operation: operation === "cut" ? "cut" : "copy",
      sheetId: state.grid.sheet.id,
      cells,
      payload,
      createdAt: Date.now()
    };
    applyClipboardClasses();
  }

  function cancelClipboardAction(renderAfter = false) {
    if (!state.clipboardAction) return false;
    state.clipboardAction = null;
    if (renderAfter) {
      render();
    } else {
      clearClipboardClasses();
    }
    return true;
  }

  function activeClipboardPayload() {
    if (!state.grid || !state.clipboardAction) return null;
    if (state.clipboardAction.sheetId !== state.grid.sheet.id) return null;
    return state.clipboardAction.payload || null;
  }

  function applyActiveCellClass() {
    root.querySelectorAll("td.active-cell").forEach((element) => element.classList.remove("active-cell"));
    if (!state.activeCell) return;
    const cell = root.querySelector(
      `td [data-row-id="${state.activeCell.rowId}"][data-column-id="${state.activeCell.columnId}"]`
    );
    if (cell) cell.closest("td").classList.add("active-cell");
  }

  function clearFillRange() {
    root.querySelectorAll("td.fill-range,td.fill-target").forEach((cell) => {
      cell.classList.remove("fill-range", "fill-target");
    });
  }

  function markFillRange(sourceRowIndex, sourceColumnIndex, targetRowIndex, targetColumnIndex) {
    clearFillRange();
    const rowStart = Math.min(sourceRowIndex, targetRowIndex);
    const rowEnd = Math.max(sourceRowIndex, targetRowIndex);
    const columnStart = Math.min(sourceColumnIndex, targetColumnIndex);
    const columnEnd = Math.max(sourceColumnIndex, targetColumnIndex);
    for (let rowIndex = rowStart; rowIndex <= rowEnd; rowIndex += 1) {
      for (let columnIndex = columnStart; columnIndex <= columnEnd; columnIndex += 1) {
        const cell = root.querySelector(`td[data-row-index="${rowIndex}"][data-column-index="${columnIndex}"]`);
        if (cell) cell.classList.add("fill-range");
      }
    }
    const target = root.querySelector(`td[data-row-index="${targetRowIndex}"][data-column-index="${targetColumnIndex}"]`);
    if (target) target.classList.add("fill-target");
  }

  function referenceForRange(sourceRowIndex, sourceColumnIndex, targetRowIndex, targetColumnIndex) {
    const rowStart = Math.min(sourceRowIndex, targetRowIndex);
    const rowEnd = Math.max(sourceRowIndex, targetRowIndex);
    const columnStart = Math.min(sourceColumnIndex, targetColumnIndex);
    const columnEnd = Math.max(sourceColumnIndex, targetColumnIndex);
    const startReference = cellReference(columnStart, rowStart);
    const endReference = cellReference(columnEnd, rowEnd);
    return startReference === endReference ? startReference : `${startReference}:${endReference}`;
  }

  function invalidateGridDerivedCache() {
    gridDerivedCache = {};
  }

  function normalizeFilterRule(rule) {
    if (!rule || typeof rule !== "object") return null;
    const columnId = typeof rule.column_id === "string" ? rule.column_id : "";
    const operator = filterOperatorSet.has(rule.operator) ? rule.operator : "contains";
    const value = String(rule.value ?? "").trim();
    if (!columnId || !value) return null;
    return { column_id: columnId, operator, value };
  }

  function splitFilterValues(value) {
    return String(value ?? "")
      .split(",")
      .map((part) => part.trim())
      .filter(Boolean);
  }

  function combineFilterValues(values) {
    const seen = new Set();
    const combined = [];
    for (const value of values) {
      const cleanValue = String(value ?? "").trim();
      const key = cleanValue.toLowerCase();
      if (!cleanValue || seen.has(key)) continue;
      seen.add(key);
      combined.push(cleanValue);
    }
    return combined.join(", ");
  }

  function uniqueColumnValues(columnId) {
    if (!state.grid || !columnId) return [];
    const cellMap = getCellMap();
    const seen = new Set();
    const values = [];
    for (const row of state.grid.rows || []) {
      const value = displayValue(cellMap.get(cellKey(row.id, columnId))).trim();
      const key = value.toLowerCase();
      if (!value || seen.has(key)) continue;
      seen.add(key);
      values.push(value);
    }
    return values.sort((left, right) => left.localeCompare(right, undefined, { numeric: true, sensitivity: "base" }));
  }

  function filterState(model = state.columnFilters) {
    if (model && typeof model === "object" && Array.isArray(model.rules)) {
      return {
        logic: model.logic === "or" ? "or" : "and",
        negated: Boolean(model.negated),
        rules: model.rules.map(normalizeFilterRule).filter(Boolean)
      };
    }
    const legacyRules = Object.entries(model || {})
      .filter(([, value]) => String(value || "").trim())
      .map(([columnId, value]) => ({
        column_id: columnId,
        operator: "contains",
        value: String(value || "").trim()
      }));
    return { logic: "and", negated: false, rules: legacyRules };
  }

  function setFilterState(nextState) {
    const normalized = filterState(nextState);
    state.columnFilters = {
      logic: normalized.logic,
      negated: normalized.negated,
      rules: normalized.rules
    };
  }

  function filtersWithoutColumns(columnIds) {
    const remove = new Set(Array.isArray(columnIds) ? columnIds : [columnIds]);
    const current = filterState();
    return {
      ...current,
      rules: current.rules.filter((rule) => !remove.has(rule.column_id))
    };
  }

  function columnFilterRules(columnId) {
    return filterState().rules.filter((rule) => rule.column_id === columnId);
  }

  function defaultFilterRule(columnId = "") {
    const columns = visibleColumns();
    const fallbackColumn = columns.find((column) => !column.hidden) || columns[0];
    return {
      column_id: columnId || (fallbackColumn ? fallbackColumn.id : ""),
      operator: "contains",
      value: ""
    };
  }

  function filterDialogRules(columnId = "") {
    const current = filterState();
    const rules = current.rules.length ? current.rules.map((rule) => ({ ...rule })) : [defaultFilterRule(columnId)];
    if (columnId && !rules.some((rule) => rule.column_id === columnId)) {
      rules.push(defaultFilterRule(columnId));
    }
    return rules;
  }

  function filterDialogDraftFromForm(form, options = {}) {
    const logicControl = form.querySelector('[data-action="filter-dialog-logic"]');
    const negateControl = form.querySelector('[data-action="filter-dialog-negated"]');
    const rules = [...form.querySelectorAll("[data-filter-rule]")]
      .map((row) => {
        const columnId = row.querySelector('[data-action="filter-rule-column"]')?.value || "";
        const operator = row.querySelector('[data-action="filter-rule-operator"]')?.value || "contains";
        const inputValue = row.querySelector('[data-action="filter-rule-value"]')?.value || "";
        const selectedValues = [...row.querySelectorAll('[data-action="filter-rule-values"] option:checked')].map(
          (option) => option.value
        );
        const value =
          operator === "contains"
            ? combineFilterValues([...selectedValues, ...splitFilterValues(inputValue)])
            : inputValue;
        if (options.keepEmpty) {
          return {
            column_id: columnId,
            operator: filterOperatorSet.has(operator) ? operator : "contains",
            value: String(value || "").trim()
          };
        }
        return normalizeFilterRule({
          column_id: columnId,
          operator,
          value
        });
      })
      .filter(Boolean);
    return {
      logic: logicControl && logicControl.value === "or" ? "or" : "and",
      negated: Boolean(negateControl && negateControl.checked),
      rules
    };
  }

  function openFilterDialog(columnId = "") {
    const current = filterState();
    state.contextMenu = null;
    state.actionDialog = {
      kind: "filters",
      title: "Filter rows",
      logic: current.logic,
      negated: current.negated,
      rules: filterDialogRules(columnId)
    };
    render();
  }

  function updateFilterDialogFromForm(mutator) {
    const form = root.querySelector("[data-dialog-form]");
    const draft = form ? filterDialogDraftFromForm(form, { keepEmpty: true }) : filterState();
    const rules = draft.rules.length ? draft.rules : [defaultFilterRule()];
    mutator(rules);
    state.actionDialog = {
      kind: "filters",
      title: "Filter rows",
      logic: draft.logic,
      negated: draft.negated,
      rules: rules.length ? rules : [defaultFilterRule()]
    };
    render();
  }

  function addFilterRuleToDialog() {
    updateFilterDialogFromForm((rules) => {
      rules.push(defaultFilterRule());
    });
  }

  function removeFilterRuleFromDialog(index) {
    updateFilterDialogFromForm((rules) => {
      rules.splice(index, 1);
    });
  }

  function applyFilterDialog(form) {
    setFilterState(filterDialogDraftFromForm(form));
    state.activeViewId = "";
    state.actionDialog = null;
    state.contextMenu = null;
    resetGridScroll();
    render();
  }

  function filterCacheKey() {
    const current = filterState();
    return JSON.stringify({
      logic: current.logic,
      negated: current.negated,
      rules: [...current.rules].sort((left, right) =>
        `${left.column_id}:${left.operator}:${left.value}`.localeCompare(
          `${right.column_id}:${right.operator}:${right.value}`
        )
      )
    });
  }

  function visibleColumnsCacheKey() {
    if (!state.grid) return "";
    const hiddenByView = new Set(state.viewHiddenColumnIds || []);
    return state.grid.columns
      .map((column) => `${column.id}:${column.hidden ? 1 : 0}:${hiddenByView.has(column.id) ? 1 : 0}`)
      .join("|");
  }

  function getCellMap() {
    if (!state.grid) return new Map();
    if (
      gridDerivedCache.cellMap &&
      gridDerivedCache.cellMapGrid === state.grid &&
      gridDerivedCache.cellMapCells === state.grid.cells &&
      gridDerivedCache.cellMapLength === state.grid.cells.length
    ) {
      return gridDerivedCache.cellMap;
    }
    const map = new Map();
    for (const cell of state.grid.cells) {
      map.set(cellKey(cell.row_id, cell.column_id), cell);
    }
    gridDerivedCache.cellMap = map;
    gridDerivedCache.cellMapGrid = state.grid;
    gridDerivedCache.cellMapCells = state.grid.cells;
    gridDerivedCache.cellMapLength = state.grid.cells.length;
    return map;
  }

  function displayValue(cell) {
    return cell ? cell.display_value || "" : "";
  }

  function rawValue(cell) {
    if (!cell || cell.value === null || cell.value === undefined) return "";
    return String(cell.value);
  }

  function cellFormatting(cell) {
    return cell && cell.formatting ? cell.formatting : {};
  }

  function columnChoices(column) {
    const choices = column && column.options && Array.isArray(column.options.choices) ? column.options.choices : [];
    return choices.map((choice) => String(choice)).filter((choice) => choice.trim());
  }

  function isChoiceColumnType(type) {
    return ["list", "single-select", "multi-select"].includes(type);
  }

  function parseDropdownChoices(value) {
    const seen = new Set();
    return String(value || "")
      .split(/[\n,]/)
      .map((choice) => choice.trim())
      .filter(Boolean)
      .filter((choice) => {
        const key = choice.toLowerCase();
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
      });
  }

  function dropdownDialogRowsFromForm(form) {
    return Array.from(form.querySelectorAll("[data-dropdown-choice-input]")).map((input) => input.value.trim());
  }

  function dropdownDialogChoicesForSave(form) {
    const rows = dropdownDialogRowsFromForm(form);
    const bulk = form.querySelector("[data-dropdown-choice-bulk]")?.value || "";
    return parseDropdownChoices([...rows, bulk].join("\n"));
  }

  function listIdForColumn(column) {
    return `choices-${String(column.id).replace(/[^A-Za-z0-9_-]/g, "-")}`;
  }

  function editorValue(column, cell, isEditing) {
    if (!isEditing) return displayValue(cell);
    const value = rawValue(cell);
    if (column.type === "date") return value.slice(0, 10);
    if (column.type === "datetime") return value.replace("Z", "").replace(/[+-]\d\d:\d\d$/, "").slice(0, 16);
    return value;
  }

  function editorAttributes(column, cell, isEditing) {
    if (!isEditing || rawValue(cell).trim().startsWith("=")) {
      return { type: "text", extra: "" };
    }
    if (column.type === "number") {
      return { type: "number", extra: ' inputmode="numeric" step="1"' };
    }
    if (["float", "currency"].includes(column.type)) {
      return { type: "number", extra: ' inputmode="decimal" step="any"' };
    }
    if (column.type === "date") {
      return { type: "text", extra: ' inputmode="text"' };
    }
    if (column.type === "datetime") {
      return { type: "datetime-local", extra: "" };
    }
    if (["email", "contact"].includes(column.type)) {
      return { type: "email", extra: "" };
    }
    if (column.type === "url") {
      return { type: "url", extra: "" };
    }
    if (isChoiceColumnType(column.type)) {
      return { type: "text", extra: ` list="${listIdForColumn(column)}"` };
    }
    return { type: "text", extra: "" };
  }

  function isDropdownCell(column, cell) {
    return (
      column &&
      ["list", "single-select"].includes(column.type) &&
      !rawValue(cell).trim().startsWith("=")
    );
  }

  function dropdownOptionsHtml(column, value) {
    const selected = String(value || "");
    const choices = columnChoices(column);
    const options = [`<option value="" ${selected ? "" : "selected"}></option>`];
    if (!choices.length && !selected) {
      options.push('<option value="" disabled>No dropdown values set</option>');
    }
    if (selected && !choices.includes(selected)) {
      options.push(`<option value="${escapeHtml(selected)}" selected>${escapeHtml(selected)}</option>`);
    }
    for (const choice of choices) {
      options.push(
        `<option value="${escapeHtml(choice)}" ${choice === selected ? "selected" : ""}>${escapeHtml(choice)}</option>`
      );
    }
    return options.join("");
  }

  function normalizeColor(value) {
    const color = String(value || "").trim();
    return /^#[0-9a-fA-F]{6}$/.test(color) ? color.toLowerCase() : "";
  }

  function normalizeAlignment(value) {
    const alignment = String(value || "").trim().toLowerCase();
    return formattingAlignmentValues.includes(alignment) ? alignment : "";
  }

  function normalizeFormatting(formatting) {
    const normalized = {};
    for (const key of formattingKeys) {
      if (formatting && formatting[key]) normalized[key] = true;
    }
    for (const key of formattingColorKeys) {
      const color = normalizeColor(formatting && formatting[key]);
      if (color) normalized[key] = color;
    }
    const horizontalAlign = normalizeAlignment(formatting && formatting.horizontalAlign);
    if (horizontalAlign) normalized.horizontalAlign = horizontalAlign;
    return normalized;
  }

  function sameFormatting(left, right) {
    return (
      formattingKeys.every((key) => Boolean(left && left[key]) === Boolean(right && right[key])) &&
      formattingColorKeys.every((key) => normalizeColor(left && left[key]) === normalizeColor(right && right[key])) &&
      normalizeAlignment(left && left.horizontalAlign) === normalizeAlignment(right && right.horizontalAlign)
    );
  }

  function historyValue(cell) {
    if (!cell || cell.value === null || cell.value === undefined) return "";
    return cell.value;
  }

  function historyEntryForEdits(edits) {
    const cellMap = getCellMap();
    const undo = [];
    const redo = [];
    const seen = new Set();
    for (const edit of edits) {
      if (!edit || !edit.row_id || !edit.column_id) continue;
      const key = cellKey(edit.row_id, edit.column_id);
      if (seen.has(key)) continue;
      seen.add(key);
      const cell = cellMap.get(key);
      const before = {
        row_id: edit.row_id,
        column_id: edit.column_id,
        value: historyValue(cell),
        formatting: normalizeFormatting(cellFormatting(cell))
      };
      const after = {
        row_id: edit.row_id,
        column_id: edit.column_id,
        value: Object.prototype.hasOwnProperty.call(edit, "value") ? edit.value : historyValue(cell)
      };
      if (Object.prototype.hasOwnProperty.call(edit, "formatting")) {
        after.formatting = normalizeFormatting(edit.formatting);
      }
      const valueChanged = String(before.value ?? "") !== String(after.value ?? "");
      const formattingChanged =
        Object.prototype.hasOwnProperty.call(after, "formatting") &&
        !sameFormatting(before.formatting, after.formatting);
      if (valueChanged || formattingChanged) {
        undo.push(before);
        redo.push(after);
      }
    }
    return undo.length ? { undo, redo } : null;
  }

  function updateHistoryButtons() {
    root.querySelectorAll('[data-action="undo"]').forEach((button) => {
      button.disabled = state.busy || state.undoStack.length === 0;
    });
    root.querySelectorAll('[data-action="redo"]').forEach((button) => {
      button.disabled = state.busy || state.redoStack.length === 0;
    });
  }

  function pushHistoryEntry(entry) {
    if (!entry) return;
    state.undoStack.push(entry);
    if (state.undoStack.length > historyLimit) {
      state.undoStack.shift();
    }
    state.redoStack = [];
    updateHistoryButtons();
  }

  function clearHistory() {
    state.undoStack = [];
    state.redoStack = [];
    updateHistoryButtons();
  }

  function formatStyle(cell) {
    const formatting = cellFormatting(cell);
    const declarations = [];
    if (formatting.bold) declarations.push("font-weight:700");
    if (formatting.italic) declarations.push("font-style:italic");
    if (formatting.underline) declarations.push("text-decoration:underline");
    if (normalizeColor(formatting.textColor)) declarations.push(`color:${normalizeColor(formatting.textColor)}`);
    if (normalizeColor(formatting.backgroundColor)) {
      declarations.push(`background-color:${normalizeColor(formatting.backgroundColor)}`);
    }
    if (normalizeAlignment(formatting.horizontalAlign)) {
      declarations.push(`text-align:${normalizeAlignment(formatting.horizontalAlign)}`);
    }
    if (formatting.wrapText) declarations.push("white-space:pre-wrap;overflow-wrap:anywhere");
    return declarations.join(";");
  }

  function applyFormattingToInput(input, formatting) {
    if (!input) return;
    input.style.fontWeight = formatting.bold ? "700" : "";
    input.style.fontStyle = formatting.italic ? "italic" : "";
    input.style.textDecoration = formatting.underline ? "underline" : "";
    input.style.color = normalizeColor(formatting.textColor) || "";
    input.style.backgroundColor = normalizeColor(formatting.backgroundColor) || "";
    input.style.textAlign = normalizeAlignment(formatting.horizontalAlign) || "";
    input.style.whiteSpace = formatting.wrapText ? "pre-wrap" : "";
    input.style.overflowWrap = formatting.wrapText ? "anywhere" : "";
  }

  function selectedFormattingState() {
    const targets = selectedCells();
    if (!targets.length) return {};
    const cellMap = getCellMap();
    const firstFormatting = cellFormatting(cellMap.get(cellKey(targets[0].row.id, targets[0].column.id)));
    const stateForSelection = {
      bold: true,
      italic: true,
      underline: true,
      wrapText: true,
      sameTextColor: true,
      sameBackgroundColor: true,
      sameHorizontalAlign: true
    };
    const firstTextColor = normalizeColor(firstFormatting.textColor);
    const firstBackgroundColor = normalizeColor(firstFormatting.backgroundColor);
    const firstHorizontalAlign = normalizeAlignment(firstFormatting.horizontalAlign);
    for (const { row, column } of targets) {
      const formatting = cellFormatting(cellMap.get(cellKey(row.id, column.id)));
      stateForSelection.bold = stateForSelection.bold && Boolean(formatting.bold);
      stateForSelection.italic = stateForSelection.italic && Boolean(formatting.italic);
      stateForSelection.underline = stateForSelection.underline && Boolean(formatting.underline);
      stateForSelection.wrapText = stateForSelection.wrapText && Boolean(formatting.wrapText);
      stateForSelection.sameTextColor =
        stateForSelection.sameTextColor && normalizeColor(formatting.textColor) === firstTextColor;
      stateForSelection.sameBackgroundColor =
        stateForSelection.sameBackgroundColor && normalizeColor(formatting.backgroundColor) === firstBackgroundColor;
      stateForSelection.sameHorizontalAlign =
        stateForSelection.sameHorizontalAlign && normalizeAlignment(formatting.horizontalAlign) === firstHorizontalAlign;
    }
    return {
      bold: stateForSelection.bold,
      italic: stateForSelection.italic,
      underline: stateForSelection.underline,
      wrapText: stateForSelection.wrapText,
      textColor: stateForSelection.sameTextColor ? firstTextColor : "",
      backgroundColor: stateForSelection.sameBackgroundColor ? firstBackgroundColor : "",
      horizontalAlign: stateForSelection.sameHorizontalAlign ? firstHorizontalAlign : ""
    };
  }

  function formatButtonClass(kind, formattingState = selectedFormattingState()) {
    return `icon ${formattingState[kind] ? "active" : ""}`;
  }

  function numericSelectionStats() {
    const targets = selectedCells();
    if (!targets.length) return null;
    const cellMap = getCellMap();
    const numbers = [];
    for (const { row, column } of targets) {
      const cell = cellMap.get(cellKey(row.id, column.id));
      const value = rawValue(cell).replace(/[$,]/g, "").trim();
      if (!value) continue;
      const numericValue = Number(value);
      if (Number.isFinite(numericValue)) numbers.push(numericValue);
    }
    const result = { selected: targets.length, numeric: numbers.length };
    if (!numbers.length) return result;
    const sum = numbers.reduce((total, value) => total + value, 0);
    return {
      ...result,
      sum,
      average: sum / numbers.length,
      min: Math.min(...numbers),
      max: Math.max(...numbers)
    };
  }

  function formatStatNumber(value) {
    if (!Number.isFinite(value)) return "";
    return Number.isInteger(value) ? String(value) : value.toLocaleString(undefined, { maximumFractionDigits: 8 });
  }

  function measuredTextWidth(text, font = "13px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif") {
    const value = String(text || "");
    try {
      if (!measuredTextWidth.canvas) {
        measuredTextWidth.canvas = document.createElement("canvas");
      }
      const context = measuredTextWidth.canvas.getContext("2d");
      context.font = font;
      return context.measureText(value).width;
    } catch {
      return value.length * 7.5;
    }
  }

  function autoFitColumnWidthValue(columnId) {
    if (!state.grid || !columnId) return null;
    const columns = visibleColumns();
    const rows = visibleRows();
    const columnIndex = columns.findIndex((column) => column.id === columnId);
    const column = columns[columnIndex];
    if (!column) return null;
    const cellMap = getCellMap();
    const headerText = `${columnLabel(columnIndex)} ${column.name || ""}`.trim();
    let width = measuredTextWidth(headerText, "700 13px system-ui, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif") + 64;
    for (const row of rows) {
      const cell = cellMap.get(cellKey(row.id, column.id));
      const value = displayValue(cell) || rawValue(cell);
      const longestLine = String(value || "")
        .split(/\r?\n/)
        .reduce((longest, line) => (line.length > longest.length ? line : longest), "");
      width = Math.max(width, measuredTextWidth(longestLine) + 34);
    }
    return Math.max(minColumnWidth, Math.min(maxColumnWidth, Math.ceil(width)));
  }

  function renderSelectionStats() {
    const stats = numericSelectionStats();
    if (!stats || stats.selected <= 1) return "";
    const numericStats =
      stats.numeric > 0
        ? `
          <span>sum ${formatStatNumber(stats.sum)}</span>
          <span>avg ${formatStatNumber(stats.average)}</span>
          <span>min ${formatStatNumber(stats.min)}</span>
          <span>max ${formatStatNumber(stats.max)}</span>
        `
        : "";
    return `
      <span class="selection-stats">
        <span>${stats.selected} selected</span>
        ${numericStats}
      </span>
    `;
  }

  function comparableFilterValue(value) {
    const text = String(value ?? "").trim();
    if (text === "") return { type: "string", value: "" };
    const numeric = Number(text.replace(/[$,]/g, ""));
    if (Number.isFinite(numeric) && /^[$,\s+\-.\d]+$/.test(text)) {
      return { type: "number", value: numeric };
    }
    const timestamp = Date.parse(text);
    if (Number.isFinite(timestamp) && /[-/:\sT]/.test(text)) {
      return { type: "date", value: timestamp };
    }
    return { type: "string", value: text.toLowerCase() };
  }

  function compareFilterValues(left, right) {
    const leftComparable = comparableFilterValue(left);
    const rightComparable = comparableFilterValue(right);
    if (leftComparable.type === rightComparable.type && leftComparable.type !== "string") {
      return leftComparable.value === rightComparable.value ? 0 : leftComparable.value > rightComparable.value ? 1 : -1;
    }
    return String(left ?? "").trim().toLowerCase().localeCompare(String(right ?? "").trim().toLowerCase(), undefined, {
      numeric: true,
      sensitivity: "base"
    });
  }

  function filterRuleMatches(value, rule) {
    const actual = String(value ?? "");
    const expected = String(rule.value ?? "");
    const actualLower = actual.toLowerCase();
    const expectedLower = expected.toLowerCase();
    if (rule.operator === "contains") {
      const expectedValues = splitFilterValues(expected);
      return expectedValues.length
        ? expectedValues.some((expectedValue) => actualLower.includes(expectedValue.toLowerCase()))
        : actualLower.includes(expectedLower);
    }
    if (rule.operator === "not_equal") return compareFilterValues(actual, expected) !== 0;
    if (rule.operator === "equals") return compareFilterValues(actual, expected) === 0;
    if (rule.operator === "gt") return compareFilterValues(actual, expected) > 0;
    if (rule.operator === "gte") return compareFilterValues(actual, expected) >= 0;
    if (rule.operator === "lt") return compareFilterValues(actual, expected) < 0;
    if (rule.operator === "lte") return compareFilterValues(actual, expected) <= 0;
    if (rule.operator === "startswith") return actualLower.startsWith(expectedLower);
    if (rule.operator === "endswith") return actualLower.endsWith(expectedLower);
    return actualLower.includes(expectedLower);
  }

  function rowMatchesFilters(row, filterModel, cellMap) {
    if (!filterModel.rules.length) return true;
    const matched =
      filterModel.logic === "or"
        ? filterModel.rules.some((rule) =>
            filterRuleMatches(displayValue(cellMap.get(cellKey(row.id, rule.column_id))), rule)
          )
        : filterModel.rules.every((rule) =>
            filterRuleMatches(displayValue(cellMap.get(cellKey(row.id, rule.column_id))), rule)
          );
    return filterModel.negated ? !matched : matched;
  }

  function visibleRows() {
    if (!state.grid) return [];
    const columnKey = visibleColumnsCacheKey();
    const cacheKey = [
      String(state.search || "").trim().toLowerCase(),
      filterCacheKey(),
      state.sortColumnId || "",
      state.sortDirection || "asc",
      columnKey
    ].join("::");
    if (
      gridDerivedCache.visibleRows &&
      gridDerivedCache.visibleRowsGrid === state.grid &&
      gridDerivedCache.visibleRowsRows === state.grid.rows &&
      gridDerivedCache.visibleRowsKey === cacheKey
    ) {
      return gridDerivedCache.visibleRows;
    }
    const cellMap = getCellMap();
    const columns = visibleColumns();
    let rows = state.grid.rows;
    const query = state.search.trim().toLowerCase();
    if (query) {
      rows = rows.filter((row) =>
        columns.some((column) =>
          displayValue(cellMap.get(cellKey(row.id, column.id))).toLowerCase().includes(query)
        )
      );
    }
    const activeFilters = filterState();
    if (activeFilters.rules.length) {
      rows = rows.filter((row) => rowMatchesFilters(row, activeFilters, cellMap));
    }
    if (state.sortColumnId) {
      rows = [...rows].sort((left, right) => {
        const leftValue = displayValue(cellMap.get(cellKey(left.id, state.sortColumnId)));
        const rightValue = displayValue(cellMap.get(cellKey(right.id, state.sortColumnId)));
        const result = leftValue.localeCompare(rightValue, undefined, { numeric: true, sensitivity: "base" });
        return state.sortDirection === "desc" ? -result : result;
      });
    }
    gridDerivedCache.visibleRows = rows;
    gridDerivedCache.visibleRowsGrid = state.grid;
    gridDerivedCache.visibleRowsRows = state.grid.rows;
    gridDerivedCache.visibleRowsKey = cacheKey;
    return rows;
  }

  function visibleColumns() {
    if (!state.grid) return [];
    const cacheKey = visibleColumnsCacheKey();
    if (
      gridDerivedCache.visibleColumns &&
      gridDerivedCache.visibleColumnsGrid === state.grid &&
      gridDerivedCache.visibleColumnsColumns === state.grid.columns &&
      gridDerivedCache.visibleColumnsKey === cacheKey
    ) {
      return gridDerivedCache.visibleColumns;
    }
    const viewHiddenColumns = new Set(state.viewHiddenColumnIds || []);
    const columns = state.grid.columns.filter((column) => !column.hidden && !viewHiddenColumns.has(column.id));
    gridDerivedCache.visibleColumns = columns;
    gridDerivedCache.visibleColumnsGrid = state.grid;
    gridDerivedCache.visibleColumnsColumns = state.grid.columns;
    gridDerivedCache.visibleColumnsKey = cacheKey;
    return columns;
  }

  function rowHeight(row) {
    return Number(row && row.height) || defaultRowHeight;
  }

  function rowMetrics(rows) {
    if (
      gridDerivedCache.rowMetrics &&
      gridDerivedCache.rowMetricsRows === rows &&
      gridDerivedCache.rowMetricsLength === rows.length
    ) {
      return gridDerivedCache.rowMetrics;
    }
    const offsets = [0];
    for (const row of rows) {
      offsets.push(offsets[offsets.length - 1] + rowHeight(row));
    }
    const metrics = {
      offsets,
      totalHeight: offsets[offsets.length - 1] || 0
    };
    gridDerivedCache.rowMetrics = metrics;
    gridDerivedCache.rowMetricsRows = rows;
    gridDerivedCache.rowMetricsLength = rows.length;
    return metrics;
  }

  function rowsHeight(rows, start = 0, end = rows.length) {
    const safeStart = Math.max(0, start);
    const safeEnd = Math.min(rows.length, end);
    const metrics = rowMetrics(rows);
    return Math.max(0, metrics.offsets[safeEnd] - metrics.offsets[safeStart]);
  }

  function rowOffsetBefore(rows, rowIndex) {
    const metrics = rowMetrics(rows);
    return metrics.offsets[Math.max(0, Math.min(rows.length, rowIndex))] || 0;
  }

  function rowIndexAtOffset(rows, scrollTop) {
    if (!rows.length) return 0;
    const metrics = rowMetrics(rows);
    const target = Math.max(0, Math.min(scrollTop, metrics.totalHeight));
    let low = 0;
    let high = rows.length;
    while (low < high) {
      const mid = Math.floor((low + high) / 2);
      if (metrics.offsets[mid + 1] <= target) {
        low = mid + 1;
      } else {
        high = mid;
      }
    }
    return Math.max(0, Math.min(rows.length - 1, low));
  }

  function virtualRowWindow(rows) {
    if (!rows.length) {
      return { start: 0, end: 0, topHeight: 0, bottomHeight: 0, totalHeight: 0 };
    }
    const viewportHeight = Math.max(260, Number(state.gridViewportHeight) || 620);
    const scrollTop = Math.max(0, Number(state.gridScrollTop) || 0);
    const metrics = rowMetrics(rows);
    const totalHeight = metrics.totalHeight;
    const firstVisible = rowIndexAtOffset(rows, scrollTop);
    const start = Math.max(0, firstVisible - virtualRowOverscan);
    const targetBottom = scrollTop + viewportHeight + virtualRowOverscan * defaultRowHeight;
    let end = Math.min(rows.length, rowIndexAtOffset(rows, targetBottom) + 1 + virtualRowOverscan);
    if (scrollTop + viewportHeight >= totalHeight - defaultRowHeight) {
      end = rows.length;
    }
    const topHeight = rowOffsetBefore(rows, start);
    const renderedHeight = rowsHeight(rows, start, end);
    return {
      start,
      end,
      topHeight,
      bottomHeight: Math.max(0, totalHeight - topHeight - renderedHeight),
      totalHeight
    };
  }

  function scrollRowIntoView(rows, rowIndex) {
    if (!rows.length || rowIndex < 0 || rowIndex >= rows.length) return;
    const viewportHeight = Math.max(260, Number(state.gridViewportHeight) || 620);
    const rowTop = rowOffsetBefore(rows, rowIndex);
    const rowBottom = rowTop + rowHeight(rows[rowIndex]);
    let nextTop = Math.max(0, Number(state.gridScrollTop) || 0);
    if (rowTop < nextTop) {
      nextTop = rowTop;
    } else if (rowBottom > nextTop + viewportHeight) {
      nextTop = Math.max(0, rowBottom - viewportHeight);
    }
    state.gridScrollTop = nextTop;
  }

  function pageJumpRowCount(rows = visibleRows()) {
    const viewportHeight = Math.max(260, Number(state.gridViewportHeight) || 620);
    const averageRowHeight = rows.length ? Math.max(24, rowMetrics(rows).totalHeight / rows.length) : defaultRowHeight;
    return Math.max(1, Math.floor(viewportHeight / averageRowHeight) - 1);
  }

  function jumpByPage(key, extendSelection = false) {
    if (!state.grid || !state.activeCell || !["PageUp", "PageDown"].includes(key)) return false;
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return false;
    const direction = key === "PageDown" ? 1 : -1;
    const targetRowIndex = Math.max(0, Math.min(rows.length - 1, indexes.rowIndex + pageJumpRowCount(rows) * direction));
    return focusCellAtWithSelection(targetRowIndex, indexes.columnIndex, extendSelection);
  }

  function jumpHomeEnd(key, toEdge = false, extendSelection = false) {
    if (!state.grid || !state.activeCell || !["Home", "End"].includes(key)) return false;
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return false;
    const targetRowIndex = toEdge
      ? key === "Home"
        ? 0
        : rows.length - 1
      : indexes.rowIndex;
    const targetColumnIndex = key === "Home" ? 0 : columns.length - 1;
    return focusCellAtWithSelection(targetRowIndex, targetColumnIndex, extendSelection);
  }

  function cellControlSelector(row, column) {
    return `.cell-input[data-row-id="${row.id}"][data-column-id="${column.id}"],[data-action='edit-checkbox'][data-row-id="${row.id}"][data-column-id="${column.id}"],[data-action='edit-list'][data-row-id="${row.id}"][data-column-id="${column.id}"]`;
  }

  function restoreGridScrollFromState() {
    const tableWrap = root.querySelector(".table-wrap");
    if (!tableWrap) return;
    tableWrap.scrollTop = Math.max(0, Number(state.gridScrollTop) || 0);
    tableWrap.scrollLeft = Math.max(0, Number(state.gridScrollLeft) || 0);
    state.gridViewportHeight = tableWrap.clientHeight || state.gridViewportHeight;
  }

  function gridMaxScrollTop(tableWrap, rows = visibleRows()) {
    const viewportHeight = tableWrap ? tableWrap.clientHeight || state.gridViewportHeight : state.gridViewportHeight;
    return Math.max(0, rowMetrics(rows).totalHeight - viewportHeight);
  }

  function gridMaxScrollLeft(tableWrap) {
    return tableWrap ? Math.max(0, tableWrap.scrollWidth - tableWrap.clientWidth) : 0;
  }

  function verticalScrollbarMetrics(rows = visibleRows(), tableWrap = root.querySelector(".table-wrap")) {
    const viewportHeight = Math.max(1, tableWrap ? tableWrap.clientHeight || state.gridViewportHeight : state.gridViewportHeight);
    const totalHeight = rowMetrics(rows).totalHeight;
    const maxScrollTop = Math.max(0, totalHeight - viewportHeight);
    if (!maxScrollTop || !totalHeight) {
      return {
        viewportHeight,
        totalHeight,
        maxScrollTop,
        thumbHeight: viewportHeight,
        thumbTop: 0,
        travel: 0
      };
    }
    const thumbHeight = clamp(Math.round((viewportHeight / totalHeight) * viewportHeight), 34, viewportHeight);
    const travel = Math.max(1, viewportHeight - thumbHeight);
    const thumbTop = clamp((Number(state.gridScrollTop) || 0) / maxScrollTop, 0, 1) * travel;
    return {
      viewportHeight,
      totalHeight,
      maxScrollTop,
      thumbHeight,
      thumbTop,
      travel
    };
  }

  function renderVirtualVerticalScrollbar(rows) {
    const metrics = verticalScrollbarMetrics(rows, null);
    if (!metrics.maxScrollTop) return "";
    return `
      <div class="virtual-scrollbar virtual-scrollbar-vertical" data-scrollbar-axis="vertical" title="Drag to scroll through the full sheet">
        <div class="virtual-scrollbar-track">
          <div class="virtual-scrollbar-thumb" style="--thumb-top:${metrics.thumbTop}px;--thumb-height:${metrics.thumbHeight}px"></div>
        </div>
      </div>
    `;
  }

  function setVirtualVerticalScroll(tableWrap, event, dragState = {}) {
    if (!tableWrap || !event || !state.grid) return;
    const activeTableWrap = root.querySelector(".table-wrap") || tableWrap;
    const rows = visibleRows();
    const metrics = verticalScrollbarMetrics(rows, activeTableWrap);
    if (!metrics.maxScrollTop) return;
    const track = dragState.track || root.querySelector(".virtual-scrollbar-track");
    const trackRect = track ? track.getBoundingClientRect() : activeTableWrap.getBoundingClientRect();
    const trackTop = Number.isFinite(dragState.trackTop) ? dragState.trackTop : trackRect.top;
    const trackHeight = Number.isFinite(dragState.trackHeight) ? Math.max(1, dragState.trackHeight) : Math.max(1, trackRect.height);
    const thumbHeight = Number.isFinite(dragState.thumbHeight)
      ? Math.min(dragState.thumbHeight, trackHeight)
      : Math.min(metrics.thumbHeight, trackHeight);
    const travel = Number.isFinite(dragState.travel) ? Math.max(1, dragState.travel) : Math.max(1, trackHeight - thumbHeight);
    const offset = Number(dragState.pointerOffset) || 0;
    const thumbTop = clamp(event.clientY - trackTop - offset, 0, travel);
    const ratio = travel ? thumbTop / travel : 0;
    const nextTop = metrics.maxScrollTop * ratio;
    state.gridScrollTop = nextTop;
    state.gridViewportHeight = activeTableWrap.clientHeight || state.gridViewportHeight;
    activeTableWrap.scrollTop = nextTop;
  }

  function scrollbarHitTest(tableWrap, event) {
    if (!tableWrap || !event) return null;
    const rect = tableWrap.getBoundingClientRect();
    const verticalGutterWidth = Math.max(0, tableWrap.offsetWidth - tableWrap.clientWidth);
    const horizontalGutterHeight = Math.max(0, tableWrap.offsetHeight - tableWrap.clientHeight);
    const inVerticalScrollbar =
      verticalGutterWidth > 0 &&
      event.clientX >= rect.right - verticalGutterWidth &&
      event.clientX <= rect.right &&
      event.clientY >= rect.top &&
      event.clientY <= rect.top + tableWrap.clientHeight;
    const inHorizontalScrollbar =
      horizontalGutterHeight > 0 &&
      event.clientY >= rect.bottom - horizontalGutterHeight &&
      event.clientY <= rect.bottom &&
      event.clientX >= rect.left &&
      event.clientX <= rect.left + tableWrap.clientWidth;
    if (inVerticalScrollbar) return "vertical";
    if (inHorizontalScrollbar) return "horizontal";
    return null;
  }

  function setScrollbarMappedScroll(tableWrap, event, mode) {
    if (!tableWrap || !event || !mode) return;
    const rect = tableWrap.getBoundingClientRect();
    if (mode === "vertical") {
      const trackHeight = Math.max(1, tableWrap.clientHeight);
      const ratio = clamp((event.clientY - rect.top) / trackHeight, 0, 1);
      tableWrap.scrollTop = gridMaxScrollTop(tableWrap) * ratio;
    }
    if (mode === "horizontal") {
      const trackWidth = Math.max(1, tableWrap.clientWidth);
      const ratio = clamp((event.clientX - rect.left) / trackWidth, 0, 1);
      tableWrap.scrollLeft = gridMaxScrollLeft(tableWrap) * ratio;
    }
    state.gridScrollTop = clamp(tableWrap.scrollTop, 0, gridMaxScrollTop(tableWrap));
    state.gridScrollLeft = clamp(tableWrap.scrollLeft, 0, gridMaxScrollLeft(tableWrap));
    state.gridViewportHeight = tableWrap.clientHeight || state.gridViewportHeight;
  }

  function resetGridScroll() {
    state.gridScrollTop = 0;
    state.gridScrollLeft = 0;
    state.gridVirtualStart = 0;
    state.gridVirtualEnd = 0;
  }

  function currentHiddenColumnIds() {
    if (!state.grid) return [];
    const hidden = new Set(state.viewHiddenColumnIds || []);
    for (const column of state.grid.columns) {
      if (column.hidden) hidden.add(column.id);
    }
    return state.grid.columns.filter((column) => hidden.has(column.id)).map((column) => column.id);
  }

  function findMatches() {
    if (!state.grid) return [];
    const query = state.findText.trim();
    if (!query) return [];
    const normalizedQuery = query.toLowerCase();
    const cellMap = getCellMap();
    const rows = visibleRows();
    const columns = visibleColumns();
    const matches = [];
    for (let rowIndex = 0; rowIndex < rows.length; rowIndex += 1) {
      for (let columnIndex = 0; columnIndex < columns.length; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        const cell = cellMap.get(cellKey(row.id, column.id));
        const value = rawValue(cell);
        if (value.toLowerCase().includes(normalizedQuery)) {
          matches.push({ row, column, rowIndex, columnIndex, value });
        }
      }
    }
    return matches;
  }

  function activeFindMatchIndex(matches) {
    if (!state.activeCell) return -1;
    return matches.findIndex(
      (match) => match.row.id === state.activeCell.rowId && match.column.id === state.activeCell.columnId
    );
  }

  function focusFindInput() {
    state.ribbonTab = "data";
    render();
    window.setTimeout(() => {
      const input = root.querySelector('[data-action="find-text"]');
      if (input) {
        input.focus();
        input.select();
      }
    }, 0);
  }

  function focusFindMatch(direction = 1) {
    const matches = findMatches();
    if (!matches.length) {
      setState({ error: state.findText.trim() ? "No matches found." : "Enter text to find." });
      return false;
    }
    const activeIndex = activeFindMatchIndex(matches);
    const startIndex =
      activeIndex >= 0 ? activeIndex : Math.max(-1, Math.min(matches.length - 1, state.findMatchIndex));
    const step = direction < 0 ? -1 : 1;
    const nextIndex = (startIndex + step + matches.length) % matches.length;
    const match = matches[nextIndex];
    state.findMatchIndex = nextIndex;
    state.error = "";
    focusCellAt(match.rowIndex, match.columnIndex, false);
    return true;
  }

  function replaceMatchesInValue(value) {
    const query = state.findText.trim();
    if (!query) return String(value || "");
    return String(value || "").replace(new RegExp(escapeRegExp(query), "gi"), state.replaceText);
  }

  async function replaceCurrentMatch() {
    const matches = findMatches();
    if (!matches.length) {
      setState({ error: state.findText.trim() ? "No matches found." : "Enter text to find." });
      return;
    }
    let index = activeFindMatchIndex(matches);
    if (index < 0) index = 0;
    const match = matches[index];
    const nextValue = replaceMatchesInValue(match.value);
    if (nextValue === match.value) {
      setState({ error: "No replacement needed." });
      return;
    }
    state.findMatchIndex = Math.max(-1, index - 1);
    await updateCells([
      {
        row_id: match.row.id,
        column_id: match.column.id,
        value: nextValue
      }
    ]);
    window.setTimeout(() => {
      focusCellAt(match.rowIndex, match.columnIndex, false);
    }, 0);
  }

  async function replaceAllMatches() {
    const matches = findMatches();
    if (!matches.length) {
      setState({ error: state.findText.trim() ? "No matches found." : "Enter text to find." });
      return;
    }
    const edits = matches
      .map((match) => ({
        row_id: match.row.id,
        column_id: match.column.id,
        value: replaceMatchesInValue(match.value)
      }))
      .filter((edit, index) => edit.value !== matches[index].value);
    if (!edits.length) {
      setState({ error: "No replacement needed." });
      return;
    }
    const firstMatch = matches[0];
    state.findMatchIndex = -1;
    await updateCells(edits);
    window.setTimeout(() => {
      focusCellAt(firstMatch.rowIndex, firstMatch.columnIndex, false);
    }, 0);
  }

  function activeFilterCount() {
    return filterState().rules.length;
  }

  function setState(patch) {
    Object.assign(state, patch);
    render();
  }

  function focusActionDialogInput() {
    window.setTimeout(() => {
      const input = root.querySelector(".action-dialog-input");
      if (!input) return;
      input.focus();
      input.select();
    }, 0);
  }

  function openActionDialog(config) {
    if (actionDialogResolve) {
      actionDialogResolve(null);
      actionDialogResolve = null;
    }
    return new Promise((resolve) => {
      actionDialogResolve = resolve;
      state.actionDialog = { error: "", ...config };
      render();
      if (config.kind !== "confirm") {
        focusActionDialogInput();
      }
    });
  }

  function closeActionDialog(value = null) {
    const resolve = actionDialogResolve;
    actionDialogResolve = null;
    state.actionDialog = null;
    render();
    if (resolve) {
      resolve(value);
    }
    flushPendingRealtimeRefreshSoon();
  }

  function showDialogError(message) {
    if (!state.actionDialog) return;
    state.actionDialog = { ...state.actionDialog, error: message };
    render();
    focusActionDialogInput();
  }

  async function askForName({ title, label, value = "", submitLabel = "Save" }) {
    const result = await openActionDialog({
      kind: "text",
      title,
      label,
      value,
      submitLabel
    });
    if (result === null) return null;
    return result.trim();
  }

  async function askForText({
    title,
    label,
    value = "",
    submitLabel = "Save",
    multiline = false,
    required = true,
    message = ""
  }) {
    const result = await openActionDialog({
      kind: multiline ? "textarea" : "text",
      title,
      label,
      value,
      submitLabel,
      required,
      message
    });
    if (result === null) return null;
    return String(result);
  }

  async function askForConfirmation({ title, message, submitLabel = "Confirm", danger = false }) {
    return openActionDialog({
      kind: "confirm",
      title,
      message,
      submitLabel,
      danger
    });
  }

  function activeInputSelector() {
    if (!state.activeCell) return "";
    return `.cell-input[data-row-id="${state.activeCell.rowId}"][data-column-id="${state.activeCell.columnId}"]`;
  }

  function activateCell(input, editMode = false) {
    activeInput = input;
    state.activeCell = { rowId: input.dataset.rowId, columnId: input.dataset.columnId };
    if (!editMode) {
      selectRange(Number(input.dataset.rowIndex), Number(input.dataset.columnIndex));
    }
    if (editMode) {
      state.editingCell = { ...state.activeCell };
      input.readOnly = false;
      input.classList.add("editing-cell");
      if (input.dataset.raw && input.dataset.raw.startsWith("=")) {
        input.value = input.dataset.raw;
        input.dataset.original = input.dataset.raw;
      }
      formulaInput = input.value.trim().startsWith("=") ? input : null;
      input.focus();
      if (input.select) input.select();
    } else if (!sameCell(state.editingCell, input.dataset.rowId, input.dataset.columnId)) {
      input.readOnly = true;
      formulaInput = null;
    }
    updateReferenceHighlights(input.dataset.raw || input.value);
    applyReferenceHighlightClasses();
    applyActiveCellClass();
    applySelectionClasses();
    sendActiveCellPresence();
    root.querySelectorAll('[data-action^="format-"],[data-action="clear-formatting"]').forEach((button) => {
      button.disabled = false;
    });
  }

  function beginTypingInSelectedCell(value) {
    const input = root.querySelector(activeInputSelector());
    if (!input) return false;
    if (input.dataset.action === "edit-list") return false;
    const data = activeCellData();
    if (data && rawValue(data.cell).trim().startsWith("=")) {
      return false;
    }
    activateCell(input, true);
    input.value = value;
    input.dataset.original = input.dataset.raw || "";
    formulaInput = input.value.trim().startsWith("=") ? input : null;
    updateReferenceHighlights(input.value);
    applyReferenceHighlightClasses();
    return true;
  }

  function focusCellAt(rowIndex, columnIndex, editMode = false) {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return false;
    const nextRowIndex = Math.max(0, Math.min(rows.length - 1, rowIndex));
    const nextColumnIndex = Math.max(0, Math.min(columns.length - 1, columnIndex));
    const row = rows[nextRowIndex];
    const column = columns[nextColumnIndex];
    let input = root.querySelector(cellControlSelector(row, column));
    if (!input) {
      scrollRowIntoView(rows, nextRowIndex);
      render();
      restoreGridScrollFromState();
      input = root.querySelector(cellControlSelector(row, column));
    }
    if (!input) return false;
    input.focus();
    if (input.classList && input.classList.contains("cell-input")) {
      activateCell(input, editMode);
    } else {
      activeInput = input;
      state.activeCell = { rowId: input.dataset.rowId, columnId: input.dataset.columnId };
      selectRange(nextRowIndex, nextColumnIndex);
      applyActiveCellClass();
      applySelectionClasses();
      sendActiveCellPresence();
    }
    return true;
  }

  function focusCellAtWithSelection(rowIndex, columnIndex, extendSelection = false) {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return false;
    const nextRowIndex = Math.max(0, Math.min(rows.length - 1, rowIndex));
    const nextColumnIndex = Math.max(0, Math.min(columns.length - 1, columnIndex));
    const row = rows[nextRowIndex];
    const column = columns[nextColumnIndex];
    let input = root.querySelector(cellControlSelector(row, column));
    if (!input) {
      scrollRowIntoView(rows, nextRowIndex);
      render();
      restoreGridScrollFromState();
      input = root.querySelector(cellControlSelector(row, column));
    }
    if (!input) return false;
    if (extendSelection) {
      const anchorRow = state.selection ? state.selection.anchorRow : Number(activeInput ? activeInput.dataset.rowIndex : nextRowIndex);
      const anchorColumn = state.selection
        ? state.selection.anchorColumn
        : Number(activeInput ? activeInput.dataset.columnIndex : nextColumnIndex);
      selectRange(anchorRow, anchorColumn, nextRowIndex, nextColumnIndex);
      state.activeCell = { rowId: row.id, columnId: column.id };
      state.editingCell = null;
      formulaInput = null;
      activeInput = input;
      updateReferenceHighlights(input.dataset.raw || input.value || "");
      applyReferenceHighlightClasses();
      applyActiveCellClass();
      applySelectionClasses();
      sendActiveCellPresence();
      focusCellControl(nextRowIndex, nextColumnIndex);
      return true;
    }
    input.focus();
    if (input.classList && input.classList.contains("cell-input")) {
      activateCell(input, false);
    } else {
      activeInput = input;
      state.activeCell = { rowId: input.dataset.rowId, columnId: input.dataset.columnId };
      selectRange(nextRowIndex, nextColumnIndex);
      sendActiveCellPresence();
      render();
    }
    return true;
  }

  function selectedCells() {
    if (!state.grid) return [];
    const rows = visibleRows();
    const columns = visibleColumns();
    if (state.multiSelection.length) {
      const rowIndexes = new Map(rows.map((row, index) => [row.id, index]));
      const columnIndexes = new Map(columns.map((column, index) => [column.id, index]));
      const unique = new Map();
      for (const cell of state.multiSelection) {
        const rowIndex = rowIndexes.get(cell.rowId);
        const columnIndex = columnIndexes.get(cell.columnId);
        if (rowIndex === undefined || columnIndex === undefined) continue;
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        unique.set(selectedCellKey(row.id, column.id), { row, column, rowIndex, columnIndex });
      }
      return Array.from(unique.values()).sort(
        (a, b) => a.rowIndex - b.rowIndex || a.columnIndex - b.columnIndex
      );
    }
    const range = selectedRange();
    if (!range) return [];
    const cells = [];
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        if (!row || !column) continue;
        cells.push({ row, column, rowIndex, columnIndex });
      }
    }
    return cells;
  }

  function toggleSpecificCellSelection(input) {
    if (!state.grid || !input) return false;
    const existing = state.multiSelection.length
      ? [...state.multiSelection]
      : selectedCells().map(({ row, column }) => ({ rowId: row.id, columnId: column.id }));
    const key = selectedCellKey(input.dataset.rowId, input.dataset.columnId);
    const next = [];
    let removed = false;
    const seen = new Set();
    for (const cell of existing) {
      const candidateKey = selectedCellKey(cell.rowId, cell.columnId);
      if (candidateKey === key) {
        removed = true;
        continue;
      }
      if (seen.has(candidateKey)) continue;
      seen.add(candidateKey);
      next.push(cell);
    }
    if (!removed && !seen.has(key)) {
      next.push({ rowId: input.dataset.rowId, columnId: input.dataset.columnId });
    }
    if (!next.length) {
      next.push({ rowId: input.dataset.rowId, columnId: input.dataset.columnId });
    }
    state.multiSelection = next;
    selectRange(
      Number(input.dataset.rowIndex),
      Number(input.dataset.columnIndex),
      Number(input.dataset.rowIndex),
      Number(input.dataset.columnIndex),
      true
    );
    state.activeCell = { rowId: input.dataset.rowId, columnId: input.dataset.columnId };
    state.editingCell = null;
    formulaInput = null;
    activeInput = input;
    updateReferenceHighlights(input.dataset.raw || input.value);
    applyReferenceHighlightClasses();
    applyActiveCellClass();
    applySelectionClasses();
    sendActiveCellPresence();
    input.focus();
    return true;
  }

  function focusCellControl(rowIndex, columnIndex) {
    const rows = visibleRows();
    const columns = visibleColumns();
    const row = rows[rowIndex];
    const column = columns[columnIndex];
    if (!row || !column) return;
    let input = root.querySelector(cellControlSelector(row, column));
    if (!input) {
      scrollRowIntoView(rows, rowIndex);
      render();
      restoreGridScrollFromState();
      input = root.querySelector(cellControlSelector(row, column));
    }
    if (input && input.focus) {
      activeInput = input;
      preserveSelectionOnFocus = input.classList && input.classList.contains("cell-input");
      input.focus();
    }
  }

  function activeCellIndexes() {
    if (!state.activeCell) return null;
    const rows = visibleRows();
    const columns = visibleColumns();
    const rowIndex = rows.findIndex((row) => row.id === state.activeCell.rowId);
    const columnIndex = columns.findIndex((column) => column.id === state.activeCell.columnId);
    if (rowIndex < 0 || columnIndex < 0) return null;
    return { rowIndex, columnIndex };
  }

  function cellHasContent(row, column, cellMap = getCellMap()) {
    const cell = row && column ? cellMap.get(cellKey(row.id, column.id)) : null;
    return Boolean(rawValue(cell).trim() || displayValue(cell).trim());
  }

  function sameSelectionRange(left, right) {
    return Boolean(
      left &&
        right &&
        left.rowStart === right.rowStart &&
        left.rowEnd === right.rowEnd &&
        left.columnStart === right.columnStart &&
        left.columnEnd === right.columnEnd
    );
  }

  function currentDataRegion() {
    if (!state.grid || !state.activeCell) return null;
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return null;
    const fullGrid = {
      rowStart: 0,
      rowEnd: rows.length - 1,
      columnStart: 0,
      columnEnd: columns.length - 1
    };
    const cellMap = getCellMap();
    if (!cellHasContent(rows[indexes.rowIndex], columns[indexes.columnIndex], cellMap)) {
      return fullGrid;
    }
    const rowHasContentBetween = (rowIndex, columnStart, columnEnd) => {
      const row = rows[rowIndex];
      if (!row) return false;
      for (let columnIndex = columnStart; columnIndex <= columnEnd; columnIndex += 1) {
        if (cellHasContent(row, columns[columnIndex], cellMap)) return true;
      }
      return false;
    };
    const columnHasContentBetween = (columnIndex, rowStart, rowEnd) => {
      const column = columns[columnIndex];
      if (!column) return false;
      for (let rowIndex = rowStart; rowIndex <= rowEnd; rowIndex += 1) {
        if (cellHasContent(rows[rowIndex], column, cellMap)) return true;
      }
      return false;
    };
    let rowStart = indexes.rowIndex;
    let rowEnd = indexes.rowIndex;
    let columnStart = indexes.columnIndex;
    let columnEnd = indexes.columnIndex;
    let changed = true;
    while (changed) {
      changed = false;
      while (rowStart > 0 && rowHasContentBetween(rowStart - 1, columnStart, columnEnd)) {
        rowStart -= 1;
        changed = true;
      }
      while (rowEnd < rows.length - 1 && rowHasContentBetween(rowEnd + 1, columnStart, columnEnd)) {
        rowEnd += 1;
        changed = true;
      }
      while (columnStart > 0 && columnHasContentBetween(columnStart - 1, rowStart, rowEnd)) {
        columnStart -= 1;
        changed = true;
      }
      while (columnEnd < columns.length - 1 && columnHasContentBetween(columnEnd + 1, rowStart, rowEnd)) {
        columnEnd += 1;
        changed = true;
      }
    }
    return { rowStart, rowEnd, columnStart, columnEnd };
  }

  function selectCurrentRegionOrGrid() {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return;
    const region = currentDataRegion();
    if (!region) {
      selectVisibleGrid();
      return;
    }
    const fullGrid = {
      rowStart: 0,
      rowEnd: rows.length - 1,
      columnStart: 0,
      columnEnd: columns.length - 1
    };
    const currentRange = selectedRange();
    if (currentRange && sameSelectionRange(currentRange, region) && !sameSelectionRange(region, fullGrid)) {
      selectVisibleGrid();
      return;
    }
    selectVisibleRange(
      region.rowStart,
      region.columnStart,
      region.rowEnd,
      region.columnEnd,
      sameSelectionRange(region, fullGrid) ? "all" : "cells"
    );
  }

  function excelVerticalJumpIndex(direction) {
    if (!state.grid || !state.activeCell || !["up", "down"].includes(direction)) return null;
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return null;
    const column = columns[indexes.columnIndex];
    const cellMap = getCellMap();
    const edgeIndex = direction === "down" ? rows.length - 1 : 0;
    if (indexes.rowIndex === edgeIndex) return edgeIndex;
    const step = direction === "down" ? 1 : -1;
    const currentHasContent = cellHasContent(rows[indexes.rowIndex], column, cellMap);
    let rowIndex = indexes.rowIndex + step;
    if (!currentHasContent) {
      while (rowIndex >= 0 && rowIndex < rows.length) {
        if (cellHasContent(rows[rowIndex], column, cellMap)) return rowIndex;
        rowIndex += step;
      }
      return edgeIndex;
    }
    let lastContentIndex = indexes.rowIndex;
    while (rowIndex >= 0 && rowIndex < rows.length) {
      if (!cellHasContent(rows[rowIndex], column, cellMap)) break;
      lastContentIndex = rowIndex;
      rowIndex += step;
    }
    if (lastContentIndex !== indexes.rowIndex) return lastContentIndex;
    while (rowIndex >= 0 && rowIndex < rows.length) {
      if (cellHasContent(rows[rowIndex], column, cellMap)) return rowIndex;
      rowIndex += step;
    }
    return edgeIndex;
  }

  function excelHorizontalJumpIndex(direction) {
    if (!state.grid || !state.activeCell || !["left", "right"].includes(direction)) return null;
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return null;
    const row = rows[indexes.rowIndex];
    const cellMap = getCellMap();
    const edgeIndex = direction === "right" ? columns.length - 1 : 0;
    if (indexes.columnIndex === edgeIndex) return edgeIndex;
    const step = direction === "right" ? 1 : -1;
    const currentHasContent = cellHasContent(row, columns[indexes.columnIndex], cellMap);
    let columnIndex = indexes.columnIndex + step;
    if (!currentHasContent) {
      while (columnIndex >= 0 && columnIndex < columns.length) {
        if (cellHasContent(row, columns[columnIndex], cellMap)) return columnIndex;
        columnIndex += step;
      }
      return edgeIndex;
    }
    let lastContentIndex = indexes.columnIndex;
    while (columnIndex >= 0 && columnIndex < columns.length) {
      if (!cellHasContent(row, columns[columnIndex], cellMap)) break;
      lastContentIndex = columnIndex;
      columnIndex += step;
    }
    if (lastContentIndex !== indexes.columnIndex) return lastContentIndex;
    while (columnIndex >= 0 && columnIndex < columns.length) {
      if (cellHasContent(row, columns[columnIndex], cellMap)) return columnIndex;
      columnIndex += step;
    }
    return edgeIndex;
  }

  function jumpVerticallyByContent(key, extendSelection = false) {
    const direction = key === "ArrowDown" ? "down" : key === "ArrowUp" ? "up" : "";
    const targetRowIndex = excelVerticalJumpIndex(direction);
    if (targetRowIndex === null) return false;
    const indexes = activeCellIndexes();
    if (!indexes) return false;
    return focusCellAtWithSelection(targetRowIndex, indexes.columnIndex, extendSelection);
  }

  function jumpHorizontallyByContent(key, extendSelection = false) {
    const direction = key === "ArrowRight" ? "right" : key === "ArrowLeft" ? "left" : "";
    const targetColumnIndex = excelHorizontalJumpIndex(direction);
    if (targetColumnIndex === null) return false;
    const indexes = activeCellIndexes();
    if (!indexes) return false;
    return focusCellAtWithSelection(indexes.rowIndex, targetColumnIndex, extendSelection);
  }

  function extendSelectionFromActiveKey(key, toEdge = false) {
    if (!state.grid || !state.activeCell || !["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(key)) {
      return false;
    }
    const indexes = activeCellIndexes();
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!indexes || !rows.length || !columns.length) return false;
    const range = selectedRange();
    if ((state.selectionMode === "columns" || isFullColumnRange(range, rows)) && (key === "ArrowLeft" || key === "ArrowRight")) {
      const anchorColumn = state.selection ? state.selection.anchorColumn : indexes.columnIndex;
      const targetColumnIndex = Math.max(
        0,
        Math.min(
          columns.length - 1,
          toEdge
            ? key === "ArrowLeft"
              ? 0
              : columns.length - 1
            : indexes.columnIndex + (key === "ArrowLeft" ? -1 : 1)
        )
      );
      selectRange(0, anchorColumn, rows.length - 1, targetColumnIndex, false, "columns");
      state.activeCell = { rowId: rows[0].id, columnId: columns[targetColumnIndex].id };
      state.editingCell = null;
      formulaInput = null;
      activeInput = root.querySelector(
        `.cell-input[data-row-id="${rows[0].id}"][data-column-id="${columns[targetColumnIndex].id}"],[data-action='edit-checkbox'][data-row-id="${rows[0].id}"][data-column-id="${columns[targetColumnIndex].id}"],[data-action='edit-list'][data-row-id="${rows[0].id}"][data-column-id="${columns[targetColumnIndex].id}"]`
      );
      updateReferenceHighlights(activeInput ? activeInput.dataset.raw || activeInput.value || "" : "");
      applyReferenceHighlightClasses();
      applyActiveCellClass();
      applySelectionClasses();
      sendActiveCellPresence();
      focusCellControl(0, targetColumnIndex);
      return true;
    }
    if ((state.selectionMode === "rows" || isFullRowRange(range, columns)) && (key === "ArrowUp" || key === "ArrowDown")) {
      const anchorRow = state.selection ? state.selection.anchorRow : indexes.rowIndex;
      const targetRowIndex = Math.max(
        0,
        Math.min(
          rows.length - 1,
          toEdge
            ? key === "ArrowUp"
              ? 0
              : rows.length - 1
            : indexes.rowIndex + (key === "ArrowUp" ? -1 : 1)
        )
      );
      selectRange(anchorRow, 0, targetRowIndex, columns.length - 1, false, "rows");
      state.activeCell = { rowId: rows[targetRowIndex].id, columnId: columns[0].id };
      state.editingCell = null;
      formulaInput = null;
      activeInput = root.querySelector(
        `.cell-input[data-row-id="${rows[targetRowIndex].id}"][data-column-id="${columns[0].id}"],[data-action='edit-checkbox'][data-row-id="${rows[targetRowIndex].id}"][data-column-id="${columns[0].id}"],[data-action='edit-list'][data-row-id="${rows[targetRowIndex].id}"][data-column-id="${columns[0].id}"]`
      );
      updateReferenceHighlights(activeInput ? activeInput.dataset.raw || activeInput.value || "" : "");
      applyReferenceHighlightClasses();
      applyActiveCellClass();
      applySelectionClasses();
      sendActiveCellPresence();
      focusCellControl(targetRowIndex, 0);
      return true;
    }
    const rowDelta = key === "ArrowUp" ? -1 : key === "ArrowDown" ? 1 : 0;
    const columnDelta = key === "ArrowLeft" ? -1 : key === "ArrowRight" ? 1 : 0;
    const targetRowIndex = toEdge
      ? key === "ArrowUp"
        ? 0
        : key === "ArrowDown"
          ? rows.length - 1
          : indexes.rowIndex
      : indexes.rowIndex + rowDelta;
    const targetColumnIndex = toEdge
      ? key === "ArrowLeft"
        ? 0
        : key === "ArrowRight"
          ? columns.length - 1
          : indexes.columnIndex
      : indexes.columnIndex + columnDelta;
    return focusCellAtWithSelection(targetRowIndex, targetColumnIndex, true);
  }

  function activeCellData() {
    if (!state.grid || !state.activeCell) return null;
    const indexes = activeCellIndexes();
    if (!indexes) return null;
    const rows = visibleRows();
    const columns = visibleColumns();
    const row = rows[indexes.rowIndex];
    const column = columns[indexes.columnIndex];
    if (!row || !column) return null;
    const cell = getCellMap().get(cellKey(row.id, column.id));
    return {
      ...indexes,
      row,
      column,
      cell,
      reference: cellReference(indexes.columnIndex, indexes.rowIndex)
    };
  }

  function goToAddress(value) {
    const parsed = parseAddressRange(value);
    const rows = visibleRows();
    const columns = visibleColumns();
    const label = String(value || "").trim() || "address";
    const rowEnd =
      parsed && parsed.mode === "columns" ? rows.length - 1 : parsed ? parsed.rowEnd : Number.MAX_SAFE_INTEGER;
    const columnEnd =
      parsed && parsed.mode === "rows" ? columns.length - 1 : parsed ? parsed.columnEnd : Number.MAX_SAFE_INTEGER;
    if (
      !parsed ||
      !rows.length ||
      !columns.length ||
      parsed.rowStart >= rows.length ||
      rowEnd >= rows.length ||
      parsed.columnStart >= columns.length ||
      columnEnd >= columns.length
    ) {
      setState({ error: `Address ${label} is outside the visible sheet.` });
      return false;
    }
    state.error = "";
    if (parsed.mode === "cells" && parsed.rowStart === rowEnd && parsed.columnStart === columnEnd) {
      focusCellAt(parsed.rowStart, parsed.columnStart, false);
      return true;
    }
    selectVisibleRange(parsed.rowStart, parsed.columnStart, rowEnd, columnEnd, parsed.mode || "cells");
    return true;
  }

  function currentPresencePayload() {
    const data = activeCellData();
    if (!data) return null;
    return {
      row_id: data.row.id,
      column_id: data.column.id,
      reference: data.reference
    };
  }

  function sendActiveCellPresence(payload = currentPresencePayload(), force = false) {
    if (!socket || socket.readyState !== WebSocket.OPEN) return;
    const signature = payload ? `${payload.row_id}:${payload.column_id}:${payload.reference || ""}` : "none";
    if (!force && signature === lastPresenceCellSignature) return;
    lastPresenceCellSignature = signature;
    socket.send(
      JSON.stringify({
        type: "presence.update",
        active_cell: payload
      })
    );
  }

  async function commitFormulaBar(input) {
    const data = activeCellData();
    if (!data || !input) return;
    const nextValue = input.value;
    const originalValue = input.dataset.original || "";
    if (nextValue === originalValue) {
      updateReferenceHighlights(originalValue);
      applyReferenceHighlightClasses();
      return;
    }
    input.dataset.original = nextValue;
    await updateCell(data.row.id, data.column.id, nextValue);
  }

  function selectVisibleRange(rowStart, columnStart, rowEnd, columnEnd, mode = "cells") {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return;
    selectRange(rowStart, columnStart, rowEnd, columnEnd, false, mode);
    const activeRowIndex = Math.max(0, Math.min(rows.length - 1, rowStart));
    const activeColumnIndex = Math.max(0, Math.min(columns.length - 1, columnStart));
    const row = rows[activeRowIndex];
    const column = columns[activeColumnIndex];
    state.activeCell = { rowId: row.id, columnId: column.id };
    state.editingCell = null;
    formulaInput = null;
    state.referenceHighlights = [];
    sendActiveCellPresence();
    render();
    window.setTimeout(() => {
      focusCellControl(activeRowIndex, activeColumnIndex);
    }, 0);
  }

  function selectVisibleColumn(columnIndex) {
    const rows = visibleRows();
    if (!rows.length) return;
    selectVisibleRange(0, columnIndex, rows.length - 1, columnIndex, "columns");
  }

  function selectVisibleColumnWithMode(columnIndex, extendSelection) {
    const rows = visibleRows();
    const range = selectedRange();
    if (!extendSelection || !range || !rows.length) {
      selectVisibleColumn(columnIndex);
      return;
    }
    selectVisibleRange(0, range.columnStart, rows.length - 1, columnIndex, "columns");
  }

  function selectVisibleRow(rowIndex) {
    const columns = visibleColumns();
    if (!columns.length) return;
    selectVisibleRange(rowIndex, 0, rowIndex, columns.length - 1, "rows");
  }

  function selectVisibleRowWithMode(rowIndex, extendSelection) {
    const columns = visibleColumns();
    const range = selectedRange();
    if (!extendSelection || !range || !columns.length) {
      selectVisibleRow(rowIndex);
      return;
    }
    selectVisibleRange(range.rowStart, 0, rowIndex, columns.length - 1, "rows");
  }

  function selectVisibleGrid() {
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return;
    selectVisibleRange(0, 0, rows.length - 1, columns.length - 1, "all");
  }

  function selectedRangeText() {
    if (!state.grid) return "";
    const cellMap = getCellMap();
    if (state.multiSelection.length) {
      return selectedCells()
        .map(({ row, column }) => rawValue(cellMap.get(cellKey(row.id, column.id))))
        .join("\n");
    }
    const rows = visibleRows();
    const columns = visibleColumns();
    const range = selectedRange();
    if (!range) {
      if (!state.activeCell) return "";
      const cell = cellMap.get(cellKey(state.activeCell.rowId, state.activeCell.columnId));
      return rawValue(cell);
    }
    const lines = [];
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      const values = [];
      for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        values.push(row && column ? rawValue(cellMap.get(cellKey(row.id, column.id))) : "");
      }
      lines.push(values.join("\t"));
    }
    return lines.join("\n");
  }

  function activeOrSelectedRange() {
    const range = selectedRange();
    if (range) return range;
    const indexes = activeCellIndexes();
    if (!indexes) return null;
    return {
      rowStart: indexes.rowIndex,
      rowEnd: indexes.rowIndex,
      columnStart: indexes.columnIndex,
      columnEnd: indexes.columnIndex
    };
  }

  function selectedClipboardPayload(operation = "copy") {
    if (!state.grid || state.multiSelection.length) return null;
    const range = activeOrSelectedRange();
    if (!range) return null;
    const rows = visibleRows();
    const columns = visibleColumns();
    const cellMap = getCellMap();
    const values = [];
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      const rowValues = [];
      for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        rowValues.push(row && column ? rawValue(cellMap.get(cellKey(row.id, column.id))) : "");
      }
      values.push(rowValues);
    }
    return {
      version: 1,
      sheetId: state.grid.sheet.id,
      operation,
      range,
      values
    };
  }

  function formulaCapabilitiesForAI() {
    return [
      "SUM",
      "AVERAGE",
      "AVG",
      "COUNT",
      "MIN",
      "MAX",
      "ROUND",
      "ABS",
      "IF",
      "AND",
      "OR",
      "NOT",
      "CONCAT",
      "CONCATENATE",
      "LEN",
      "UPPER",
      "LOWER",
      "TRIM",
      "TODAY",
      "NOW",
      "CURRENTTIME",
      "DATE",
      "DATEFORMAT",
      "YEAR",
      "MONTH",
      "DAY",
      "HOUR",
      "MINUTE",
      "SECOND"
    ];
  }

  function selectedValuesForAI(limitRows = 20, limitColumns = 12) {
    if (!state.grid) return [];
    const range = activeOrSelectedRange();
    if (!range) return [];
    const rows = visibleRows();
    const columns = visibleColumns();
    const cellMap = getCellMap();
    const values = [];
    for (let rowIndex = range.rowStart; rowIndex <= Math.min(range.rowEnd, range.rowStart + limitRows - 1); rowIndex += 1) {
      const rowValues = [];
      for (
        let columnIndex = range.columnStart;
        columnIndex <= Math.min(range.columnEnd, range.columnStart + limitColumns - 1);
        columnIndex += 1
      ) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        rowValues.push(row && column ? rawValue(cellMap.get(cellKey(row.id, column.id))) : "");
      }
      values.push(rowValues);
    }
    return values;
  }

  function aiRequestPayload(instruction) {
    const data = activeCellData();
    const range = activeOrSelectedRange();
    const columns = visibleColumns();
    return {
      sheet_id: state.grid && state.grid.sheet ? state.grid.sheet.id : "",
      instruction,
      selected_cell: data
        ? {
            row_id: data.row.id,
            column_id: data.column.id,
            reference: data.reference
          }
        : null,
      selected_range: range
        ? {
            address: selectedAddressLabel(),
            row_start: range.rowStart,
            row_end: range.rowEnd,
            column_start: range.columnStart,
            column_end: range.columnEnd
          }
        : null,
      visible_columns: columns.map((column, index) => ({
        id: column.id,
        name: column.name,
        type: column.type,
        label: columnLabel(index)
      })),
      selected_values: selectedValuesForAI(),
      formula_capabilities: formulaCapabilitiesForAI()
    };
  }

  function aiPromptValue() {
    const input = root.querySelector('[data-action="ai-prompt"]');
    return String((input && input.value) || state.aiPrompt || "").trim();
  }

  async function runAiFormulaCommand() {
    if (!state.grid || !state.activeCell) {
      setState({ error: "Select a cell before asking AI for a formula." });
      return;
    }
    const instruction = aiPromptValue();
    if (!instruction) {
      setState({ error: "Enter an AI instruction first." });
      return;
    }
    const data = activeCellData();
    if (!data) return;
    state.busy = true;
    state.aiStatus = "Generating formula...";
    state.error = "";
    render();
    try {
      const response = await request("/api/ai/formula", {
        method: "POST",
        body: JSON.stringify(aiRequestPayload(instruction))
      });
      state.busy = false;
      const appliedValue = response.mode === "value" ? response.value : response.formula;
      if (appliedValue === null || appliedValue === undefined || String(appliedValue).trim() === "") {
        throw new Error("AI did not return a formula or calculated value.");
      }
      await updateCell(data.row.id, data.column.id, appliedValue);
      state.aiStatus =
        response.explanation ||
        (response.mode === "value" ? `Applied calculated value ${appliedValue}` : `Applied ${response.formula}`);
      state.error = "";
      render();
    } catch (error) {
      state.busy = false;
      setState({ error: error instanceof Error ? error.message : "AI formula failed.", aiStatus: "" });
    }
  }

  function findColumnForAiAction(action) {
    if (!state.grid || !action) return null;
    const columns = visibleColumns();
    if (action.column_id) {
      const byId = columns.find((column) => column.id === action.column_id);
      if (byId) return byId;
    }
    const name = String(action.column_name || "").trim().toLowerCase();
    if (!name) return null;
    return (
      columns.find((column) => column.name.toLowerCase() === name) ||
      columns.find((column, index) => columnLabel(index).toLowerCase() === name) ||
      columns.find((column) => column.name.toLowerCase().includes(name))
    );
  }

  async function applyFormattingPatch(formattingPatch) {
    if (!state.grid || !state.activeCell) return false;
    const patch = formattingPatch && typeof formattingPatch === "object" ? formattingPatch : {};
    const targets = selectedCells();
    if (!targets.length) return false;
    const cellMap = getCellMap();
    const edits = targets.map(({ row, column }) => {
      const cell = cellMap.get(cellKey(row.id, column.id));
      const formatting = normalizeFormatting(cellFormatting(cell));
      for (const key of formattingKeys) {
        if (Object.prototype.hasOwnProperty.call(patch, key)) {
          if (patch[key]) formatting[key] = true;
          else delete formatting[key];
        }
      }
      for (const key of formattingColorKeys) {
        if (Object.prototype.hasOwnProperty.call(patch, key)) {
          const color = normalizeColor(patch[key]);
          if (color) formatting[key] = color;
          else delete formatting[key];
        }
      }
      if (Object.prototype.hasOwnProperty.call(patch, "horizontalAlign")) {
        const alignment = normalizeAlignment(patch.horizontalAlign);
        if (alignment) formatting.horizontalAlign = alignment;
        else delete formatting.horizontalAlign;
      }
      return {
        row_id: row.id,
        column_id: column.id,
        value: rawValue(cell),
        formatting
      };
    });
    await updateCells(edits);
    return true;
  }

  function setAiFilter(action) {
    const column = findColumnForAiAction(action);
    if (!column) return false;
    const operator = filterOperatorSet.has(action.operator) ? action.operator : "contains";
    const value = String(action.value || action.text || "").trim();
    const current = filterState();
    const rules = current.rules.filter((rule) => rule.column_id !== column.id);
    if (value) rules.push({ column_id: column.id, operator, value });
    setFilterState({ ...current, rules });
    state.activeViewId = "";
    resetGridScroll();
    render();
    return true;
  }

  function valuesToClipboardText(values, text = "") {
    if (Array.isArray(values) && values.length) {
      return values
        .map((row) => (Array.isArray(row) ? row : [row]).map((value) => String(value ?? "")).join("\t"))
        .join("\n");
    }
    return String(text || "");
  }

  async function executeAiAction(action) {
    if (!action || action.requires_confirmation || action.type === "confirmation_required") return false;
    const targetRange = action.target_range || action.range || "";
    if (targetRange && ["select_range", "paste_values", "paste_clipboard", "fill_down", "fill_right", "set_formatting", "clear_formatting", "insert_formula"].includes(action.type)) {
      if (!goToAddress(targetRange)) return false;
    }
    if (action.type === "select_range") return goToAddress(action.range || action.target_range || "");
    if (action.type === "copy_selection") {
      await copyGridSelectionToClipboard();
      return true;
    }
    if (action.type === "paste_clipboard") {
      await pasteClipboardTextAtActiveCell();
      return true;
    }
    if (action.type === "paste_values") {
      const text = valuesToClipboardText(action.values, action.text);
      if (!text) return false;
      const indexes = activeCellIndexes();
      if (!indexes) return false;
      if (text.includes("\t") || text.includes("\n") || text.includes("\r")) {
        await pasteClipboardGridAt(indexes.rowIndex, indexes.columnIndex, text);
      } else if (selectedCellCount() > 1) {
        await pasteValueIntoSelection(text);
      } else {
        await pasteTextAtActiveCell(text);
      }
      return true;
    }
    if (action.type === "fill_down") return fillSelectedRangeDown();
    if (action.type === "fill_right") return fillSelectedRangeRight();
    if (action.type === "set_formatting") return applyFormattingPatch(action.format || {});
    if (action.type === "clear_formatting") {
      await clearSelectedFormatting();
      return true;
    }
    if (action.type === "set_filter") return setAiFilter(action);
    if (action.type === "clear_filters") {
      clearAllFilters();
      return true;
    }
    if (action.type === "set_sort") {
      const column = findColumnForAiAction(action);
      if (!column) return false;
      setColumnSort(column.id, action.sort_direction === "desc" ? "desc" : "asc");
      return true;
    }
    if (action.type === "insert_formula") {
      const data = activeCellData();
      if (!data || !action.formula) return false;
      await updateCell(data.row.id, data.column.id, action.formula);
      return true;
    }
    if (action.type === "add_rows") {
      await addRows(action.count || 1);
      return true;
    }
    if (action.type === "add_columns") {
      await addColumns(action.count || 1);
      return true;
    }
    return false;
  }

  async function runAiAgentCommand() {
    if (!state.grid) {
      setState({ error: "Open a sheet before using AI." });
      return;
    }
    const instruction = aiPromptValue();
    if (!instruction) {
      setState({ error: "Enter an AI instruction first." });
      return;
    }
    state.busy = true;
    state.aiStatus = "Planning action...";
    state.error = "";
    render();
    try {
      const response = await request("/api/ai/agent", {
        method: "POST",
        body: JSON.stringify(aiRequestPayload(instruction))
      });
      state.busy = false;
      if (response.confirmation_required || (response.actions || []).some((action) => action.requires_confirmation)) {
        const message =
          response.message ||
          (response.actions || []).map((action) => action.reason).filter(Boolean).join("\n") ||
          "This AI action needs confirmation.";
        await askForConfirmation({
          title: "Confirm AI action",
          message,
          submitLabel: "OK",
          danger: true
        });
        state.aiStatus = "Confirmation required. No destructive action was auto-applied.";
        render();
        return;
      }
      let applied = 0;
      for (const action of response.actions || []) {
        if (await executeAiAction(action)) applied += 1;
      }
      state.aiStatus = response.message || `${applied} AI action${applied === 1 ? "" : "s"} applied.`;
      state.error = "";
      render();
    } catch (error) {
      state.busy = false;
      setState({ error: error instanceof Error ? error.message : "AI agent failed.", aiStatus: "" });
    }
  }

  function runAiCommand(mode = state.aiMode) {
    state.aiMode = mode === "agent" ? "agent" : "formula";
    if (state.aiMode === "agent") {
      runAiAgentCommand();
      return;
    }
    runAiFormulaCommand();
  }

  function clipboardPayloadFromEvent(event) {
    if (!event.clipboardData) return null;
    const json = event.clipboardData.getData(smartpageClipboardMime);
    if (!json) return null;
    try {
      const payload = JSON.parse(json);
      if (!payload || payload.version !== 1 || !Array.isArray(payload.values)) return null;
      if (!payload.range || !Number.isInteger(payload.range.rowStart) || !Number.isInteger(payload.range.columnStart)) {
        return null;
      }
      return payload;
    } catch {
      return null;
    }
  }

  function adjustedClipboardValue(payload, value, targetRowIndex, targetColumnIndex, sourceRowIndex, sourceColumnIndex) {
    if (!payload || payload.operation === "cut") return value;
    const adjusted = adjustedFormulaValue(value, targetRowIndex - sourceRowIndex, targetColumnIndex - sourceColumnIndex);
    return adjusted === null ? value : adjusted;
  }

  function clipboardPayloadDimensions(payload) {
    const rowCount = payload && Array.isArray(payload.values) ? payload.values.length : 0;
    const columnCount = rowCount
      ? payload.values.reduce((maximum, row) => Math.max(maximum, Array.isArray(row) ? row.length : 0), 0)
      : 0;
    return { rowCount, columnCount };
  }

  function clearEditsForCutPayload(payload, targetKeys = new Set()) {
    if (state.clipboardAction && state.clipboardAction.operation === "cut") {
      return clearEditsForClipboardAction(state.clipboardAction, targetKeys);
    }
    if (!state.grid || !payload || payload.operation !== "cut" || payload.sheetId !== state.grid.sheet.id) return [];
    const rows = visibleRows();
    const columns = visibleColumns();
    const { rowCount, columnCount } = clipboardPayloadDimensions(payload);
    const edits = [];
    for (let rowOffset = 0; rowOffset < rowCount; rowOffset += 1) {
      for (let columnOffset = 0; columnOffset < columnCount; columnOffset += 1) {
        const row = rows[payload.range.rowStart + rowOffset];
        const column = columns[payload.range.columnStart + columnOffset];
        if (!row || !column) continue;
        const key = selectedCellKey(row.id, column.id);
        if (targetKeys.has(key)) continue;
        edits.push({ row_id: row.id, column_id: column.id, value: "" });
      }
    }
    return edits;
  }

  function clearEditsForClipboardAction(action = state.clipboardAction, targetKeys = new Set()) {
    if (!state.grid || !action || action.operation !== "cut" || action.sheetId !== state.grid.sheet.id) return [];
    const edits = [];
    const seen = new Set();
    for (const cell of action.cells || []) {
      const key = selectedCellKey(cell.rowId, cell.columnId);
      if (!cell.rowId || !cell.columnId || targetKeys.has(key) || seen.has(key)) continue;
      seen.add(key);
      edits.push({ row_id: cell.rowId, column_id: cell.columnId, value: "" });
    }
    return edits;
  }

  function targetKeysFromEdits(edits) {
    return new Set((edits || []).map((edit) => selectedCellKey(edit.row_id, edit.column_id)));
  }

  async function updateCellsWithClipboardCut(edits, targetKeys = targetKeysFromEdits(edits)) {
    const hadCutAction = Boolean(
      state.clipboardAction &&
        state.clipboardAction.operation === "cut" &&
        state.grid &&
        state.clipboardAction.sheetId === state.grid.sheet.id
    );
    const clearEdits = clearEditsForClipboardAction(state.clipboardAction, targetKeys);
    await updateCells([...edits, ...clearEdits]);
    if (hadCutAction) cancelClipboardAction(false);
  }

  async function pasteSmartPagePayloadAt(startRowIndex, startColumnIndex, payload) {
    if (!state.grid || !payload) return false;
    const { rowCount, columnCount } = clipboardPayloadDimensions(payload);
    if (!rowCount || !columnCount) return false;
    const paddedRows = payload.values.map((row) => {
      const values = Array.isArray(row) ? [...row] : [];
      while (values.length < columnCount) values.push("");
      return values;
    });
    if (!(await ensurePasteArea(startRowIndex, startColumnIndex, paddedRows))) return true;
    const rows = visibleRows();
    const columns = visibleColumns();
    const edits = [];
    const targetKeys = new Set();
    for (let rowOffset = 0; rowOffset < paddedRows.length; rowOffset += 1) {
      for (let columnOffset = 0; columnOffset < columnCount; columnOffset += 1) {
        const rowIndex = startRowIndex + rowOffset;
        const columnIndex = startColumnIndex + columnOffset;
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        if (!row || !column) continue;
        const sourceRowIndex = payload.range.rowStart + rowOffset;
        const sourceColumnIndex = payload.range.columnStart + columnOffset;
        const value = String(paddedRows[rowOffset][columnOffset] ?? "");
        targetKeys.add(selectedCellKey(row.id, column.id));
        edits.push({
          row_id: row.id,
          column_id: column.id,
          value: adjustedClipboardValue(payload, value, rowIndex, columnIndex, sourceRowIndex, sourceColumnIndex)
        });
      }
    }
    await updateCells([...edits, ...clearEditsForCutPayload(payload, targetKeys)]);
    if (payload.operation === "cut") cancelClipboardAction(false);
    return true;
  }

  async function pasteSingleValuePayloadIntoSelection(payload) {
    if (!state.grid || !payload || !payload.values.length || !Array.isArray(payload.values[0])) return false;
    const value = String(payload.values[0][0] ?? "");
    const targets = selectedCells();
    if (targets.length <= 1) return false;
    const edits = targets.map(({ row, column, rowIndex, columnIndex }) => ({
      row_id: row.id,
      column_id: column.id,
      value: adjustedClipboardValue(payload, value, rowIndex, columnIndex, payload.range.rowStart, payload.range.columnStart)
    }));
    const targetKeys = new Set(targets.map(({ row, column }) => selectedCellKey(row.id, column.id)));
    await updateCells([...edits, ...clearEditsForCutPayload(payload, targetKeys)]);
    if (payload.operation === "cut") cancelClipboardAction(false);
    return true;
  }

  function shouldUseNativeTextClipboard(target) {
    if (!target) return false;
    const tag = target.tagName ? target.tagName.toLowerCase() : "";
    const action = target.dataset && target.dataset.action;
    if (["formula-bar", "search", "find-text", "replace-text", "address-box", "ai-prompt"].includes(action)) {
      return true;
    }
    if (target.classList && target.classList.contains("sheet-name-input")) {
      return true;
    }
    if (target.classList && target.classList.contains("cell-input") && !target.readOnly) {
      return true;
    }
    if (target.classList && target.classList.contains("column-input")) {
      return target.selectionStart !== target.selectionEnd;
    }
    return ["input", "textarea"].includes(tag) && !(target.classList && target.classList.contains("cell-input"));
  }

  function shouldKeepNativeSpreadsheetShortcut(target) {
    if (!target) return false;
    if (shouldUseNativeTextClipboard(target)) return true;
    if (target.isContentEditable) return true;
    return false;
  }

  async function writeClipboardText(text) {
    if (!navigator.clipboard || !navigator.clipboard.writeText) {
      setState({ error: "Clipboard write is not available in this browser." });
      return false;
    }
    await navigator.clipboard.writeText(text);
    return true;
  }

  async function readClipboardText() {
    if (!navigator.clipboard || !navigator.clipboard.readText) {
      setState({ error: "Clipboard read is not available in this browser." });
      return "";
    }
    return navigator.clipboard.readText();
  }

  async function copyGridSelectionToClipboard() {
    if (!state.grid || !state.activeCell) return;
    try {
      const payload = selectedClipboardPayload("copy");
      const copied = await writeClipboardText(selectedRangeText());
      if (copied) setClipboardAction("copy", payload);
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Copy failed." });
    }
  }

  async function cutGridSelectionToClipboard() {
    if (!state.grid || !state.activeCell) return;
    try {
      const payload = selectedClipboardPayload("cut");
      const copied = await writeClipboardText(selectedRangeText());
      if (copied) setClipboardAction("cut", payload);
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Cut failed." });
    }
  }

  function runCopyCutShortcut(action) {
    if (!state.grid || !state.activeCell) return false;
    if (action === "cut") {
      cutGridSelectionToClipboard();
      return true;
    }
    copyGridSelectionToClipboard();
    return true;
  }

  async function pasteClipboardTextAtActiveCell() {
    if (!state.grid || !state.activeCell) return;
    try {
      const payload = activeClipboardPayload();
      if (payload) {
        const indexes = activeCellIndexes();
        if (indexes) await pasteSmartPagePayloadAt(indexes.rowIndex, indexes.columnIndex, payload);
        return;
      }
      const text = await readClipboardText();
      if (!text) return;
      await pasteTextAtActiveCell(text);
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Paste failed." });
    }
  }

  async function pasteTextAtActiveCell(text) {
    if (!state.grid || !state.activeCell || !text) return;
    const indexes = activeCellIndexes();
    if (!indexes) return;
    if (text.includes("\t") || text.includes("\n") || text.includes("\r")) {
      await pasteClipboardGridAt(indexes.rowIndex, indexes.columnIndex, text);
      return;
    }
    if (selectedCellCount() > 1) {
      await pasteValueIntoSelection(text);
      return;
    }
    await updateCellsWithClipboardCut([
      {
        row_id: state.activeCell.rowId,
        column_id: state.activeCell.columnId,
        value: text
      }
    ]);
  }

  function markClipboardEventHandled() {
    lastHandledClipboardEventAt = performance.now();
  }

  function scheduleClipboardShortcutFallback(event, action) {
    if (!state.grid || !state.activeCell || shouldUseNativeTextClipboard(event.target)) return false;
    const shortcutAt = performance.now();
    window.setTimeout(() => {
      if (lastHandledClipboardEventAt >= shortcutAt || !state.grid || !state.activeCell) return;
      if (action === "copy") {
        copyGridSelectionToClipboard();
        return;
      }
      if (action === "cut") {
        cutGridSelectionToClipboard();
        return;
      }
      if (action === "paste") {
        pasteClipboardTextAtActiveCell();
      }
    }, 40);
    return true;
  }

  function handleGridCopyEvent(event, cut = false) {
    if (!state.grid || !state.activeCell || !event.clipboardData) return false;
    if (shouldUseNativeTextClipboard(event.target)) return false;
    event.clipboardData.setData("text/plain", selectedRangeText());
    const payload = selectedClipboardPayload(cut ? "cut" : "copy");
    if (payload) {
      event.clipboardData.setData(smartpageClipboardMime, JSON.stringify(payload));
    }
    event.preventDefault();
    markClipboardEventHandled();
    setClipboardAction(cut ? "cut" : "copy", payload);
    return true;
  }

  function handleGridPasteEvent(event) {
    if (!state.grid || !state.activeCell || !event.clipboardData) return false;
    if (shouldUseNativeTextClipboard(event.target)) return false;
    const text = event.clipboardData.getData("text/plain");
    const smartpagePayload = clipboardPayloadFromEvent(event) || activeClipboardPayload();
    if (!text && !smartpagePayload) return false;
    const target =
      event.target && typeof event.target.closest === "function"
        ? event.target.closest(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']")
        : null;
    event.preventDefault();
    markClipboardEventHandled();
    if (target && root.contains(target)) {
      if (smartpagePayload) {
        if (selectedCellCount() > 1 && smartpagePayload.values.length === 1 && smartpagePayload.values[0].length === 1) {
          pasteSingleValuePayloadIntoSelection(smartpagePayload);
          return true;
        }
        pasteSmartPagePayloadAt(Number(target.dataset.rowIndex), Number(target.dataset.columnIndex), smartpagePayload);
        return true;
      }
      if (text.includes("\t") || text.includes("\n") || text.includes("\r")) {
        pasteClipboardGrid(target, text);
        return true;
      }
      if (selectedCellCount() > 1 && target.readOnly) {
        pasteValueIntoSelection(text);
        return true;
      }
      if (target.readOnly || target.dataset.action === "edit-checkbox" || target.dataset.action === "edit-list") {
        updateCellsWithClipboardCut([
          {
            row_id: target.dataset.rowId,
            column_id: target.dataset.columnId,
            value: text
          }
        ]);
        return true;
      }
      cancelClipboardAction(false);
      const start = target.selectionStart ?? target.value.length;
      const end = target.selectionEnd ?? target.value.length;
      target.value = `${target.value.slice(0, start)}${text}${target.value.slice(end)}`;
      target.setSelectionRange(start + text.length, start + text.length);
      if (target.value.trim().startsWith("=")) {
        formulaInput = target;
        updateFormulaSuggestions(target);
        updateReferenceHighlights(target.value);
        applyReferenceHighlightClasses();
      }
      return true;
    }
    pasteTextAtActiveCell(text);
    return true;
  }

  function handleSpreadsheetShortcut(event) {
    const commandKey = event.ctrlKey || event.metaKey;
    if (!commandKey || event.altKey) return false;
    const key = event.key.toLowerCase();
    const wantsUndo = key === "z" && !event.shiftKey;
    const wantsRedo = key === "y" || (key === "z" && event.shiftKey);
    const wantsBold = key === "b" && !event.shiftKey;
    const wantsItalic = key === "i" && !event.shiftKey;
    const wantsUnderline = key === "u" && !event.shiftKey;
    const wantsFillDown = key === "d" && !event.shiftKey;
    const wantsFillRight = key === "r" && !event.shiftKey;
    const wantsSelectAll = key === "a";
    if (!(wantsUndo || wantsRedo || wantsBold || wantsItalic || wantsUnderline || wantsFillDown || wantsFillRight || wantsSelectAll)) return false;
    if (!state.grid || !state.activeCell) return false;
    if (shouldKeepNativeSpreadsheetShortcut(event.target)) return false;
    event.preventDefault();
    if (wantsRedo) {
      redoLastChange();
      return true;
    }
    if (wantsUndo) {
      undoLastChange();
      return true;
    }
    if (wantsBold) {
      updateCellFormatting("bold");
      return true;
    }
    if (wantsItalic) {
      updateCellFormatting("italic");
      return true;
    }
    if (wantsUnderline) {
      updateCellFormatting("underline");
      return true;
    }
    if (wantsFillDown) {
      fillSelectedRangeDown();
      return true;
    }
    if (wantsFillRight) {
      fillSelectedRangeRight();
      return true;
    }
    if (wantsSelectAll) {
      selectCurrentRegionOrGrid();
      return true;
    }
    return false;
  }

  async function clearSelectedCells() {
    const edits = selectedCells().map(({ row, column }) => ({
      row_id: row.id,
      column_id: column.id,
      value: ""
    }));
    await updateCells(edits);
  }

  async function pasteValueIntoSelection(value) {
    const targets = selectedCells();
    const edits = targets.map(({ row, column }) => ({
      row_id: row.id,
      column_id: column.id,
      value
    }));
    await updateCellsWithClipboardCut(edits);
  }

  async function fillSelectedRangeDown() {
    if (!state.grid || !state.activeCell) return false;
    const range = activeOrSelectedRange();
    if (!range) return false;
    const rows = visibleRows();
    const columns = visibleColumns();
    const cellMap = getCellMap();
    const sourceRowIndex = range.rowStart === range.rowEnd ? range.rowStart - 1 : range.rowStart;
    if (sourceRowIndex < 0) return false;
    const targetRowStart = range.rowStart === range.rowEnd ? range.rowStart : range.rowStart + 1;
    const edits = [];
    for (let rowIndex = targetRowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      for (let columnIndex = range.columnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        const sourceCell = rawCellAt(sourceRowIndex, columnIndex, rows, columns, cellMap);
        if (!row || !column || !sourceCell) continue;
        const sourceValue = rawValue(sourceCell);
        const adjusted = adjustedFormulaValue(sourceValue, rowIndex - sourceRowIndex, 0);
        edits.push({
          row_id: row.id,
          column_id: column.id,
          value: adjusted === null ? sourceValue : adjusted,
          formatting: cellFormatting(sourceCell)
        });
      }
    }
    if (!edits.length) return false;
    await updateCells(edits);
    return true;
  }

  async function fillSelectedRangeRight() {
    if (!state.grid || !state.activeCell) return false;
    const range = activeOrSelectedRange();
    if (!range) return false;
    const rows = visibleRows();
    const columns = visibleColumns();
    const cellMap = getCellMap();
    const sourceColumnIndex = range.columnStart === range.columnEnd ? range.columnStart - 1 : range.columnStart;
    if (sourceColumnIndex < 0) return false;
    const targetColumnStart = range.columnStart === range.columnEnd ? range.columnStart : range.columnStart + 1;
    const edits = [];
    for (let rowIndex = range.rowStart; rowIndex <= range.rowEnd; rowIndex += 1) {
      for (let columnIndex = targetColumnStart; columnIndex <= range.columnEnd; columnIndex += 1) {
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        const sourceCell = rawCellAt(rowIndex, sourceColumnIndex, rows, columns, cellMap);
        if (!row || !column || !sourceCell) continue;
        const sourceValue = rawValue(sourceCell);
        const adjusted = adjustedFormulaValue(sourceValue, 0, columnIndex - sourceColumnIndex);
        edits.push({
          row_id: row.id,
          column_id: column.id,
          value: adjusted === null ? sourceValue : adjusted,
          formatting: cellFormatting(sourceCell)
        });
      }
    }
    if (!edits.length) return false;
    await updateCells(edits);
    return true;
  }

  async function commitCellInput(input, rowDelta = 1, columnDelta = 0) {
    if (!state.grid || !input) return;
    const rowIndex = Number(input.dataset.rowIndex);
    const columnIndex = Number(input.dataset.columnIndex);
    const wasEditing = sameCell(state.editingCell, input.dataset.rowId, input.dataset.columnId);
    const changed = wasEditing && input.value !== input.dataset.original;
    state.editingCell = null;
    formulaInput = null;
    state.referenceHighlights = [];
    try {
      if (changed) {
        await persistCellEdits([
          {
            row_id: input.dataset.rowId,
            column_id: input.dataset.columnId,
            value: input.value
          }
        ]);
      }
      render();
      flushPendingRealtimeRefreshSoon();
      window.setTimeout(() => {
        focusCellAt(rowIndex + rowDelta, columnIndex + columnDelta, false);
      }, 0);
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Cell update failed." });
    }
  }

  function postCellEdits(edits) {
    return request(`/api/sheets/${state.grid.sheet.id}/cells/batch`, {
      method: "POST",
      body: JSON.stringify({ edits })
    });
  }

  async function persistCellEdits(edits, recordHistory = true) {
    if (!state.grid || edits.length === 0) return null;
    const historyEntry = recordHistory ? historyEntryForEdits(edits) : null;
    const response = await postCellEdits(edits);
    applyCells(response && response.cells, response && response.sync_status);
    pushHistoryEntry(historyEntry);
    return historyEntry;
  }

  async function applyHistoryEdits(edits) {
    if (!state.grid || edits.length === 0) return false;
    setState({ busy: true, error: "" });
    try {
      await persistCellEdits(edits, false);
      return true;
    } catch (error) {
      state.error = error instanceof Error ? error.message : "History update failed.";
      return false;
    } finally {
      state.busy = false;
      render();
    }
  }

  async function undoLastChange() {
    if (!state.undoStack.length || state.busy) return;
    const entry = state.undoStack.pop();
    updateHistoryButtons();
    const applied = await applyHistoryEdits(entry.undo);
    if (applied) {
      state.redoStack.push(entry);
    } else {
      state.undoStack.push(entry);
    }
    render();
  }

  async function redoLastChange() {
    if (!state.redoStack.length || state.busy) return;
    const entry = state.redoStack.pop();
    updateHistoryButtons();
    const applied = await applyHistoryEdits(entry.redo);
    if (applied) {
      state.undoStack.push(entry);
    } else {
      state.redoStack.push(entry);
    }
    render();
  }

  async function run(action) {
    setState({ busy: true, error: "" });
    try {
      await action();
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Action failed." });
    } finally {
      setState({ busy: false });
    }
  }

  async function loadSheets({ refreshCatalog = false } = {}) {
    const sheets = await request(`/api/sheets?refresh_catalog=${refreshCatalog ? "true" : "false"}`);
    state.sheets = sheets;
    const linkedSheetId = linkedScopeFromLocation().sheet;
    if (linkedSheetId && sheets.some((sheet) => sheet.id === linkedSheetId)) {
      state.selectedSheetId = linkedSheetId;
      return;
    }
    const selectedExists = sheets.some((sheet) => sheet.id === state.selectedSheetId);
    state.selectedSheetId = selectedExists ? state.selectedSheetId : (sheets[0] && sheets[0].id) || null;
  }

  async function loadCurrentUser() {
    state.currentUser = await request("/api/me");
  }

  async function loadAiInfo() {
    try {
      state.aiInfo = await request("/api/ai/status");
    } catch {
      state.aiInfo = null;
    }
  }

  async function loadWorkspaces({ refreshCatalog = false } = {}) {
    state.workspaces = await request(`/api/workspaces?refresh_catalog=${refreshCatalog ? "true" : "false"}`);
  }

  function firstProjectId() {
    for (const workspace of state.workspaces) {
      if (workspace.projects && workspace.projects.length) {
        return workspace.projects[0].id;
      }
    }
    return null;
  }

  function activeProjectId() {
    const sheet = state.grid
      ? state.grid.sheet
      : state.sheets.find((candidate) => candidate.id === state.selectedSheetId);
    return (sheet && sheet.project_id) || firstProjectId();
  }

  function workspaceIdForProject(projectId) {
    for (const workspace of state.workspaces) {
      if ((workspace.projects || []).some((project) => project.id === projectId)) {
        return workspace.id;
      }
    }
    return state.workspaces[0] ? state.workspaces[0].id : null;
  }

  function expandWorkspaceProject(workspaceId, projectId = "") {
    if (workspaceId) {
      state.collapsedWorkspaces = { ...state.collapsedWorkspaces, [workspaceId]: false };
    }
    if (projectId) {
      state.collapsedProjects = { ...state.collapsedProjects, [projectId]: false };
    }
  }

  function applyLinkedScopeSelection() {
    if (state.linkedScopeApplied) return;
    const linked = linkedScopeFromLocation();
    if (!linked.sheet && !linked.project && !linked.workspace) {
      state.linkedScopeApplied = true;
      return;
    }

    if (linked.sheet) {
      const sheet = state.sheets.find((candidate) => candidate.id === linked.sheet);
      if (sheet) {
        state.selectedSheetId = sheet.id;
        if (sheet.project_id) expandWorkspaceProject(workspaceIdForProject(sheet.project_id), sheet.project_id);
      }
      state.linkedScopeApplied = true;
      return;
    }

    if (linked.project) {
      const workspaceId = workspaceIdForProject(linked.project);
      expandWorkspaceProject(workspaceId, linked.project);
      const projectSheet = state.sheets.find((sheet) => sheet.project_id === linked.project);
      if (projectSheet) state.selectedSheetId = projectSheet.id;
      state.linkedScopeApplied = true;
      return;
    }

    const workspace = state.workspaces.find((candidate) => candidate.id === linked.workspace);
    if (workspace) {
      expandWorkspaceProject(workspace.id);
      const projectIds = (workspace.projects || []).map((project) => project.id);
      projectIds.forEach((projectId) => expandWorkspaceProject(workspace.id, projectId));
      const workspaceSheet = state.sheets.find((sheet) => projectIds.includes(sheet.project_id));
      if (workspaceSheet) state.selectedSheetId = workspaceSheet.id;
    }
    state.linkedScopeApplied = true;
  }

  async function loadGrid(sheetId) {
    if (!sheetId) {
      state.grid = null;
      state.syncTarget = null;
      state.automations = [];
      state.forms = [];
      state.automationEmailStatus = null;
      state.automationStatus = "";
      invalidateGridDerivedCache();
      return;
    }
    state.grid = await request(`/api/sheets/${sheetId}/grid`);
    invalidateGridDerivedCache();
    state.forms = await request(`/api/sheets/${sheetId}/forms`);
    state.automations = await request(`/api/sheets/${sheetId}/automations`);
    state.automationEmailStatus = await request(`/api/sheets/${sheetId}/automations/email-status`);
    state.automationStatus = "";
    try {
      state.syncTarget = await request(`/api/sheets/${sheetId}/sync/target`);
    } catch {
      state.syncTarget = null;
    }
    connectRealtime(sheetId);
  }

  function tableScrollSnapshot() {
    const tableWrap = root.querySelector(".table-wrap");
    if (!tableWrap) return null;
    return {
      left: tableWrap.scrollLeft,
      top: tableWrap.scrollTop
    };
  }

  function restoreTableScroll(snapshot) {
    if (!snapshot) return;
    const tableWrap = root.querySelector(".table-wrap");
    state.gridScrollLeft = Number(snapshot.left) || 0;
    state.gridScrollTop = Number(snapshot.top) || 0;
    if (!tableWrap) return;
    restoreGridScrollFromState();
  }

  function scheduleGridScrollRender() {
    pendingGridScrollSnapshot = {
      top: state.gridScrollTop,
      left: state.gridScrollLeft
    };
    if (gridScrollRenderFrame) return;
    gridScrollRenderFrame = window.requestAnimationFrame(() => {
      gridScrollRenderFrame = null;
      const snapshot = pendingGridScrollSnapshot || {
        top: state.gridScrollTop,
        left: state.gridScrollLeft
      };
      pendingGridScrollSnapshot = null;
      render();
      restoreTableScroll(snapshot);
    });
  }

  function activeCellStillExists(cell) {
    if (!state.grid || !cell) return false;
    return Boolean(
      state.grid.rows.some((row) => row.id === cell.rowId) &&
        state.grid.columns.some((column) => column.id === cell.columnId)
    );
  }

  function applyCells(cells, syncStatus) {
    if (!state.grid) return;
    if (Array.isArray(cells) && cells.length) {
      const byId = new Map(state.grid.cells.map((cell) => [cell.id, cell]));
      const idByLocation = new Map(state.grid.cells.map((cell) => [cellKey(cell.row_id, cell.column_id), cell.id]));
      for (const cell of cells) {
        const locationKey = cellKey(cell.row_id, cell.column_id);
        const existingId = idByLocation.get(locationKey);
        if (existingId) {
          byId.set(existingId, cell);
        } else {
          byId.set(cell.id, cell);
        }
      }
      state.grid.cells = Array.from(byId.values());
      invalidateGridDerivedCache();
    }
    if (syncStatus) {
      applySyncStatus(syncStatus);
    }
  }

  function restoreInteractionSnapshot(snapshot) {
    if (!snapshot || !state.grid) return;
    const rows = visibleRows();
    const columns = visibleColumns();
    if (!rows.length || !columns.length) return;
    if (activeCellStillExists(snapshot.activeCell)) {
      state.activeCell = { ...snapshot.activeCell };
    } else {
      state.activeCell = null;
    }
    if (snapshot.selection && state.activeCell) {
      state.selectionMode = snapshot.selectionMode || "cells";
      selectRange(
        snapshot.selection.anchorRow,
        snapshot.selection.anchorColumn,
        snapshot.selection.focusRow,
        snapshot.selection.focusColumn,
        Boolean(snapshot.multiSelection && snapshot.multiSelection.length),
        state.selectionMode
      );
    }
    state.multiSelection = (snapshot.multiSelection || []).filter((cell) => activeCellStillExists(cell));
    if (state.multiSelection.length && !state.selection) {
      const first = state.multiSelection[0];
      const rowIndex = rows.findIndex((row) => row.id === first.rowId);
      const columnIndex = columns.findIndex((column) => column.id === first.columnId);
      if (rowIndex >= 0 && columnIndex >= 0) {
        selectRange(rowIndex, columnIndex, rowIndex, columnIndex, true);
      }
    }
  }

  function isInteractiveInputActive() {
    if (state.editingCell) return true;
    const activeElement = document.activeElement;
    if (!activeElement || activeElement === document.body) return false;
    const tagName = activeElement.tagName ? activeElement.tagName.toLowerCase() : "";
    if (tagName === "textarea" || tagName === "select") return true;
    if (tagName === "input") {
      return !activeElement.readOnly && !activeElement.disabled;
    }
    return Boolean(activeElement.isContentEditable);
  }

  async function pullSharedState() {
    if (sharedStatePollInFlight || state.busy || state.actionDialog || isInteractiveInputActive()) return;
    sharedStatePollInFlight = true;
    try {
      const result = await request("/api/state/pull");
      if (!result || !result.refreshed) return;
      const previousSheetId = state.selectedSheetId;
      const scrollSnapshot = tableScrollSnapshot();
      const interactionSnapshot = {
        activeCell: state.activeCell ? { ...state.activeCell } : null,
        ...snapshotSelection()
      };
      await loadCurrentUser();
      await loadSheets();
      await loadWorkspaces();
      if (previousSheetId && state.sheets.some((sheet) => sheet.id === previousSheetId)) {
        state.selectedSheetId = previousSheetId;
      } else {
        state.selectedSheetId = (state.sheets[0] && state.sheets[0].id) || null;
      }
      state.contextMenu = null;
      state.editingCell = null;
      state.undoStack = [];
      state.redoStack = [];
      state.sharedStateSavedAt = result.saved_at || state.sharedStateSavedAt;
      if (state.selectedSheetId) {
        await loadGrid(state.selectedSheetId);
      } else {
        state.grid = null;
        state.syncTarget = null;
        invalidateGridDerivedCache();
      }
      if (state.selectedSheetId === previousSheetId) {
        restoreInteractionSnapshot(interactionSnapshot);
      }
      render();
      if (state.selectedSheetId === previousSheetId) {
        restoreTableScroll(scrollSnapshot);
        applyActiveCellClass();
        applySelectionClasses();
      }
    } catch {
      // Keep the live-state poll quiet; regular actions still surface their own errors.
    } finally {
      sharedStatePollInFlight = false;
    }
  }

  function startSharedStatePolling() {
    if (sharedStatePollTimer) return;
    sharedStatePollTimer = window.setInterval(() => {
      pullSharedState();
    }, 5000);
  }

  async function recoverRemoteSheetsAfterStartup() {
    if (sharedStatePollInFlight) return;
    sharedStatePollInFlight = true;
    const previousSheetId = state.selectedSheetId;
    let refreshedState = false;
    let importedSheets = 0;
    let recoveryError = "";
    try {
      try {
        const stateResult = await request("/api/state/pull?force=true");
        refreshedState = Boolean(stateResult && stateResult.refreshed);
      } catch (error) {
        recoveryError = error instanceof Error ? error.message : "Shared state could not be loaded.";
      }
      try {
        const importResult = await request("/api/sheets/imports/databricks", { method: "POST" });
        importedSheets = Number(importResult && importResult.imported) || 0;
      } catch (error) {
        if (!recoveryError) {
          recoveryError = error instanceof Error ? error.message : "Catalog sheets could not be loaded.";
        }
      }

      await loadSheets();
      await loadWorkspaces();
      if (previousSheetId && state.sheets.some((sheet) => sheet.id === previousSheetId)) {
        state.selectedSheetId = previousSheetId;
      } else {
        state.selectedSheetId = (state.sheets[0] && state.sheets[0].id) || null;
      }
      state.linkedScopeApplied = false;
      applyLinkedScopeSelection();
      if (state.selectedSheetId && (refreshedState || importedSheets || !state.grid || state.grid.sheet.id !== state.selectedSheetId)) {
        await loadGrid(state.selectedSheetId);
      }
      if (!state.selectedSheetId) {
        state.grid = null;
        state.syncTarget = null;
        invalidateGridDerivedCache();
        if (recoveryError) state.error = recoveryError;
      }
      render();
    } catch (error) {
      if (!state.sheets.length) {
        state.error = error instanceof Error ? error.message : "Sheets could not be loaded.";
        render();
      }
    } finally {
      sharedStatePollInFlight = false;
    }
  }

  function flushPendingRealtimeRefreshSoon() {
    const pendingSheetId = realtimeGridRefreshPendingSheetId;
    if (
      !pendingSheetId ||
      pendingSheetId !== state.selectedSheetId ||
      state.busy ||
      state.actionDialog ||
      isInteractiveInputActive() ||
      state.contextMenu
    ) {
      return;
    }
    realtimeGridRefreshPendingSheetId = null;
    window.setTimeout(() => {
      refreshGridFromRealtime(pendingSheetId);
    }, 0);
  }

  async function refreshGridFromRealtime(sheetId) {
    if (!sheetId || sheetId !== state.selectedSheetId) return;
    if (state.busy || state.actionDialog || state.contextMenu || isInteractiveInputActive()) {
      realtimeGridRefreshPendingSheetId = sheetId;
      return;
    }
    if (realtimeGridRefreshInFlight) {
      realtimeGridRefreshPendingSheetId = sheetId;
      return;
    }
    realtimeGridRefreshInFlight = true;
    try {
      const scrollSnapshot = tableScrollSnapshot();
      const interactionSnapshot = {
        activeCell: state.activeCell ? { ...state.activeCell } : null,
        ...snapshotSelection()
      };
      await loadGrid(sheetId);
      restoreInteractionSnapshot(interactionSnapshot);
      render();
      restoreTableScroll(scrollSnapshot);
      applyActiveCellClass();
      applySelectionClasses();
    } catch {
      // Realtime refreshes are best-effort; normal actions still surface their own errors.
    } finally {
      realtimeGridRefreshInFlight = false;
      flushPendingRealtimeRefreshSoon();
    }
  }

  function renderPatchedCells(cells, syncStatus) {
    if (!state.grid) return;
    const scrollSnapshot = tableScrollSnapshot();
    const interactionSnapshot = {
      activeCell: state.activeCell ? { ...state.activeCell } : null,
      ...snapshotSelection()
    };
    applyCells(cells, syncStatus);
    restoreInteractionSnapshot(interactionSnapshot);
    render();
    restoreTableScroll(scrollSnapshot);
    applyActiveCellClass();
    applySelectionClasses();
  }

  function connectRealtime(sheetId) {
    if (
      socket &&
      socketSheetId === sheetId &&
      (socket.readyState === WebSocket.CONNECTING || socket.readyState === WebSocket.OPEN)
    ) {
      return;
    }
    closeSocketAfterOpen(socket);
    lastPresenceCellSignature = "";
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const generation = socketGeneration + 1;
    socketGeneration = generation;
    socket = new WebSocket(`${protocol}//${window.location.host}/ws/sheets/${sheetId}`);
    socketSheetId = sheetId;
    const currentSocket = socket;
    socket.onopen = () => {
      if (socket !== currentSocket || socketGeneration !== generation) {
        currentSocket.close();
        return;
      }
      state.connected = true;
      updateLiveStatusDom();
      sendActiveCellPresence(currentPresencePayload(), true);
    };
    socket.onclose = () => {
      if (socket === currentSocket && socketGeneration === generation) {
        socket = null;
        socketSheetId = null;
        state.connected = false;
        updateLiveStatusDom();
      }
    };
    socket.onerror = () => {
      if (socket === currentSocket && socketGeneration === generation) {
        state.connected = false;
        updateLiveStatusDom();
      }
    };
    socket.onmessage = (message) => {
      if (socket !== currentSocket || socketGeneration !== generation) return;
      const event = JSON.parse(message.data);
      if (event.type === "cells.updated") {
        if (state.busy || state.actionDialog || state.contextMenu || isInteractiveInputActive()) {
          applyCells(event.cells || [], event.sync_status);
        } else {
          renderPatchedCells(event.cells || [], event.sync_status);
        }
        return;
      }
      if (["row.created", "row.updated", "row.deleted", "column.updated", "view.updated"].includes(event.type)) {
        refreshGridFromRealtime(sheetId);
      }
      if (event.type === "presence.updated") {
        state.presence = event.users || [];
        updateLiveStatusDom();
      }
      if (event.type === "sync.status" && state.grid) {
        applySyncStatus(event.sync_status, event.message || "");
        if (event.sync_status === "synced" || event.sync_status === "waiting" || event.sync_status === "syncing") {
          state.error = "";
        } else if (event.message && ["failed", "blocked", "needs_permission", "needs_config"].includes(String(event.sync_status || "").toLowerCase())) {
          state.error = event.message;
        }
        updateLiveStatusDom();
        updateSyncToastDom();
      }
      if (event.type === "automation.runs") {
        const run = event.runs && event.runs[0];
        if (run) {
          state.automationStatus = `${run.status}: ${run.message || "Automation ran."}`;
          loadAutomations()
            .catch(() => {})
            .finally(() => render());
        }
      }
    };
  }

  function closeSocketAfterOpen(existingSocket) {
    if (!existingSocket) return;
    if (existingSocket.readyState === WebSocket.CONNECTING) {
      existingSocket.onmessage = null;
      existingSocket.onerror = null;
      existingSocket.onclose = null;
      existingSocket.onopen = () => existingSocket.close();
      return;
    }
    if (existingSocket.readyState === WebSocket.OPEN) {
      existingSocket.close();
    }
  }

  async function createSheet() {
    const name = await askForName({
      title: "New sheet",
      label: "Sheet name",
      value: "Untitled sheet",
      submitLabel: "Create sheet"
    });
    if (name === null) return;
    const sheetName = name || "Untitled sheet";
    await run(async () => {
      const sheet = await request("/api/sheets", {
        method: "POST",
        body: JSON.stringify({ name: sheetName, project_id: activeProjectId() })
      });
      state.sheets = [sheet, ...state.sheets];
      state.selectedSheetId = sheet.id;
      resetGridScroll();
      await loadWorkspaces();
      await loadGrid(sheet.id);
    });
  }

  async function createSheetInProject(projectId) {
    const name = await askForName({
      title: "New sheet",
      label: "Sheet name",
      value: "Untitled sheet",
      submitLabel: "Create sheet"
    });
    if (name === null) return;
    const sheetName = name || "Untitled sheet";
    await run(async () => {
      const sheet = await request("/api/sheets", {
        method: "POST",
        body: JSON.stringify({ name: sheetName, project_id: projectId })
      });
      state.sheets = [sheet, ...state.sheets];
      state.selectedSheetId = sheet.id;
      resetGridScroll();
      await loadWorkspaces();
      await loadGrid(sheet.id);
    });
  }

  async function createSheetDirect(name, projectId = activeProjectId()) {
    const sheet = await request("/api/sheets", {
      method: "POST",
      body: JSON.stringify({ name: name || "Untitled sheet", project_id: projectId || null })
    });
    state.sheets = [sheet, ...state.sheets.filter((candidate) => candidate.id !== sheet.id)];
    state.selectedSheetId = sheet.id;
    resetGridScroll();
    await loadWorkspaces();
    await loadGrid(sheet.id);
    return sheet;
  }

  async function createWorkspace() {
    const name = await askForName({
      title: "New workspace",
      label: "Workspace name",
      value: `Workspace ${state.workspaces.length + 1}`,
      submitLabel: "Create workspace"
    });
    if (name === null) return;
    const nextName = name || `Workspace ${state.workspaces.length + 1}`;
    await run(async () => {
      await request("/api/workspaces", {
        method: "POST",
        body: JSON.stringify({ name: nextName })
      });
      await loadWorkspaces();
    });
  }

  async function createProject(workspaceId) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    const defaultName = `Project ${(workspace && workspace.projects.length + 1) || 1}`;
    const name = await askForName({
      title: "New project",
      label: "Project name",
      value: defaultName,
      submitLabel: "Create project"
    });
    if (name === null) return;
    const nextName = name || defaultName;
    await run(async () => {
      await request(`/api/workspaces/${workspaceId}/projects`, {
        method: "POST",
        body: JSON.stringify({ name: nextName })
      });
      await loadWorkspaces();
    });
  }

  async function renameWorkspace(workspaceId) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    if (!workspace) return;
    const name = await askForName({
      title: "Rename workspace",
      label: "Workspace name",
      value: workspace.name,
      submitLabel: "Rename"
    });
    if (name === null) return;
    const nextName = name.trim();
    if (!nextName || nextName === workspace.name) return;
    await run(async () => {
      await request(`/api/workspaces/${workspace.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name: nextName })
      });
      await loadWorkspaces();
    });
  }

  async function renameProject(workspaceId, projectId) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    const project = workspace ? (workspace.projects || []).find((candidate) => candidate.id === projectId) : null;
    if (!workspace || !project) return;
    const name = await askForName({
      title: "Rename project",
      label: "Project name",
      value: project.name,
      submitLabel: "Rename"
    });
    if (name === null) return;
    const nextName = name.trim();
    if (!nextName || nextName === project.name) return;
    await run(async () => {
      await request(`/api/workspaces/${workspace.id}/projects/${project.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name: nextName })
      });
      await loadWorkspaces();
    });
  }

  async function selectFirstAvailableSheet() {
    const selectedExists = state.sheets.some((sheet) => sheet.id === state.selectedSheetId);
    if (!selectedExists) {
      state.selectedSheetId = state.sheets[0] ? state.sheets[0].id : null;
    }
    if (state.selectedSheetId) {
      await loadGrid(state.selectedSheetId);
    } else {
      state.grid = null;
      state.syncTarget = null;
      state.automations = [];
      state.automationEmailStatus = null;
      invalidateGridDerivedCache();
    }
  }

  async function deleteWorkspaceFromSidebar(workspaceId) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    if (!workspace) return;
    const projectIds = new Set((workspace.projects || []).map((project) => project.id));
    const sheetCount = state.sheets.filter((sheet) => projectIds.has(sheet.project_id)).length;
    const confirmed = await askForConfirmation({
      title: "Delete workspace",
      message: `Delete "${workspace.name}" and ${sheetCount} sheet${sheetCount === 1 ? "" : "s"}? This cannot be undone.`,
      submitLabel: "Delete",
      danger: true
    });
    if (!confirmed) return;
    await run(async () => {
      await request(`/api/workspaces/${workspace.id}`, { method: "DELETE" });
      await loadSheets();
      await loadWorkspaces();
      await selectFirstAvailableSheet();
    });
  }

  async function deleteProjectFromSidebar(workspaceId, projectId) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    const project = workspace ? (workspace.projects || []).find((candidate) => candidate.id === projectId) : null;
    if (!workspace || !project) return;
    const sheetCount = state.sheets.filter((sheet) => sheet.project_id === project.id).length;
    const confirmed = await askForConfirmation({
      title: "Delete project",
      message: `Delete "${project.name}" and ${sheetCount} sheet${sheetCount === 1 ? "" : "s"}? This cannot be undone.`,
      submitLabel: "Delete",
      danger: true
    });
    if (!confirmed) return;
    await run(async () => {
      await request(`/api/workspaces/${workspace.id}/projects/${project.id}`, { method: "DELETE" });
      await loadSheets();
      await loadWorkspaces();
      await selectFirstAvailableSheet();
    });
  }

  async function moveSheetToProject(sheetId, projectId) {
    await run(async () => {
      const sheet = await request(`/api/sheets/${sheetId}`, {
        method: "PATCH",
        body: JSON.stringify({ project_id: projectId })
      });
      state.sheets = state.sheets.map((candidate) => (candidate.id === sheet.id ? sheet : candidate));
      if (state.grid && state.grid.sheet.id === sheet.id) {
        state.grid.sheet = sheet;
      }
      await loadWorkspaces();
    });
  }

  async function selectSheet(sheetId) {
    await run(async () => {
      state.selectedSheetId = sheetId;
      state.activeCell = null;
      state.selection = null;
      state.editingCell = null;
      state.referenceHighlights = [];
      setFilterState({ logic: "and", negated: false, rules: [] });
      state.viewHiddenColumnIds = [];
      state.sortColumnId = "";
      state.sortDirection = "asc";
      state.search = "";
      state.activeViewId = "";
      resetGridScroll();
      clearHistory();
      await loadGrid(sheetId);
    });
  }

  async function updateSheetName(currentName, nextName) {
    if (!state.grid) return;
    const name = nextName.trim();
    if (!name || name === currentName) return;
    await run(async () => {
      const sheet = await request(`/api/sheets/${state.grid.sheet.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name })
      });
      state.sheets = state.sheets.map((candidate) =>
        candidate.id === sheet.id ? { ...candidate, name: sheet.name } : candidate
      );
      await loadGrid(sheet.id);
    });
  }

  async function renameSheetFromSidebar(sheetId) {
    const sheet = state.sheets.find((candidate) => candidate.id === sheetId);
    if (!sheet) return;
    const name = await askForName({
      title: "Rename sheet",
      label: "Sheet name",
      value: sheet.name,
      submitLabel: "Rename"
    });
    if (name === null) return;
    const nextName = name.trim();
    if (!nextName || nextName === sheet.name) return;
    await run(async () => {
      const updated = await request(`/api/sheets/${sheet.id}`, {
        method: "PATCH",
        body: JSON.stringify({ name: nextName })
      });
      state.sheets = state.sheets.map((candidate) => (candidate.id === updated.id ? updated : candidate));
      if (state.grid && state.grid.sheet.id === updated.id) {
        await loadGrid(updated.id);
      }
      await loadWorkspaces();
    });
  }

  async function duplicateSheet(sheetId) {
    const sheet = state.sheets.find((candidate) => candidate.id === sheetId);
    if (!sheet) return;
    const name = await askForName({
      title: "Duplicate sheet",
      label: "Copy name",
      value: `${sheet.name} copy`,
      submitLabel: "Duplicate"
    });
    if (name === null) return;
    const nextName = name.trim();
    if (!nextName) return;
    await run(async () => {
      const duplicate = await request(`/api/sheets/${sheet.id}/duplicate`, {
        method: "POST",
        body: JSON.stringify({ name: nextName })
      });
      state.sheets = [duplicate, ...state.sheets];
      state.selectedSheetId = duplicate.id;
      resetGridScroll();
      await loadWorkspaces();
      await loadGrid(duplicate.id);
    });
  }

  async function deleteSheetFromSidebar(sheetId) {
    const sheet = state.sheets.find((candidate) => candidate.id === sheetId);
    if (!sheet) return;
    const confirmed = await askForConfirmation({
      title: "Delete sheet",
      message: `Delete "${sheet.name}"? This cannot be undone.`,
      submitLabel: "Delete",
      danger: true
    });
    if (!confirmed) return;
    await run(async () => {
      await request(`/api/sheets/${sheet.id}`, { method: "DELETE" });
      state.sheets = state.sheets.filter((candidate) => candidate.id !== sheet.id);
      if (state.selectedSheetId === sheet.id) {
        state.selectedSheetId = state.sheets[0] ? state.sheets[0].id : null;
        state.grid = null;
        state.syncTarget = null;
        invalidateGridDerivedCache();
        if (state.selectedSheetId) {
          await loadGrid(state.selectedSheetId);
        }
      }
      await loadWorkspaces();
    });
  }

  function projectById(projectId) {
    for (const workspace of state.workspaces) {
      const project = (workspace.projects || []).find((candidate) => candidate.id === projectId);
      if (project) return { workspace, project };
    }
    return { workspace: null, project: null };
  }

  function sidebarGroupCount(workspace, sheetsByProject) {
    return (workspace.projects || []).reduce(
      (count, project) => count + ((sheetsByProject.get(project.id) || []).length),
      0
    );
  }

  function toggleSidebarWorkspace(workspaceId) {
    if (!workspaceId) return;
    state.collapsedWorkspaces = {
      ...state.collapsedWorkspaces,
      [workspaceId]: !state.collapsedWorkspaces[workspaceId]
    };
    render();
  }

  function toggleSidebarProject(projectId) {
    if (!projectId) return;
    state.collapsedProjects = {
      ...state.collapsedProjects,
      [projectId]: !state.collapsedProjects[projectId]
    };
    render();
  }

  function menuCoordinates(trigger) {
    const rect = trigger && trigger.getBoundingClientRect ? trigger.getBoundingClientRect() : null;
    if (!rect) {
      return { x: 24, y: 74 };
    }
    return {
      x: Math.round(rect.right - 4),
      y: Math.round(rect.bottom + 6)
    };
  }

  function openActionMenu(menuType, payload, trigger) {
    state.contextMenu = {
      menuType,
      ...payload,
      ...menuCoordinates(trigger)
    };
    render();
  }

  function openSheetMenu(sheetId, trigger) {
    const sheet = state.sheets.find((candidate) => candidate.id === sheetId);
    if (!sheet) return;
    openActionMenu(
      "sheet",
      {
        sheetId: sheet.id,
        projectId: sheet.project_id,
        name: sheet.name,
        syncStatus: sheet.sync_status
      },
      trigger
    );
  }

  function openWorkspaceMenu(workspaceId, trigger) {
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId);
    if (!workspace) return;
    openActionMenu(
      "workspace",
      {
        workspaceId: workspace.id,
        name: workspace.name
      },
      trigger
    );
  }

  function openProjectMenu(workspaceId, projectId, trigger) {
    const { workspace, project } = projectById(projectId);
    if (!project) return;
    openActionMenu(
      "project",
      {
        workspaceId: (workspace && workspace.id) || workspaceId,
        projectId: project.id,
        name: project.name
      },
      trigger
    );
  }

  function accessLevelLabel(level) {
    const match = accessLevels.find(([value]) => value === level);
    return match ? match[1] : level || "No access";
  }

  function accessScopeTitle(scopeType, name) {
    const value = String(scopeType || "scope");
    const label = value.charAt(0).toUpperCase() + value.slice(1);
    return `Share ${label} - ${name || "SmartPage"}`;
  }

  function linkedScopeFromLocation() {
    const params = new URLSearchParams(window.location.search || "");
    return {
      workspace: params.get("workspace") || "",
      project: params.get("project") || "",
      sheet: params.get("sheet") || ""
    };
  }

  function accessShareLink(scopeType, scopeId) {
    const url = new URL(window.location.href);
    url.searchParams.delete("workspace");
    url.searchParams.delete("project");
    url.searchParams.delete("sheet");
    url.searchParams.set(scopeType, scopeId);
    url.hash = "";
    return url.toString();
  }

  function parseShareRecipients(value) {
    return String(value || "")
      .split(/[,\n;]+/)
      .map((recipient) => recipient.trim())
      .filter(Boolean);
  }

  function accessShareSearchToken(value) {
    const parts = String(value || "").split(/[,\n;]+/);
    return (parts[parts.length - 1] || "").trim();
  }

  function addShareRecipient(value, email) {
    const existing = parseShareRecipients(value).filter(
      (recipient) => recipient.toLowerCase() !== String(email || "").toLowerCase()
    );
    if (email) existing.push(email);
    return existing.length ? `${existing.join(", ")}${existing.length ? ", " : ""}` : "";
  }

  async function fetchAccessUsers(query = "") {
    const suffix = query ? `?query=${encodeURIComponent(query)}` : "";
    return request(`/api/access/users${suffix}`);
  }

  function accessUserOptionsHtml(users) {
    return (users || [])
      .map(
        (user) =>
          `<option value="${escapeHtml(user.email)}">${escapeHtml(
            `${user.name || user.email}${user.source ? ` - ${user.source}` : ""}`
          )}</option>`
      )
      .join("");
  }

  function accessUserSuggestionsHtml(users, action = "access-user-select") {
    const visibleUsers = users || [];
    if (!visibleUsers.length) return `<div class="access-suggestion-empty">No users found in SMARTPAGE_USERS.</div>`;
    const rows = visibleUsers
      .map(
        (user) => `
          <button type="button" class="access-suggestion" data-action="${escapeHtml(action)}" data-email="${escapeHtml(user.email)}" data-name="${escapeHtml(user.name || "")}">
            <span>${escapeHtml(user.name || user.email)}</span>
            <small>${escapeHtml(user.email)}${user.source ? ` - ${escapeHtml(user.source)}` : ""}</small>
          </button>
        `
      )
      .join("");
    return `<div class="access-suggestion-count">${visibleUsers.length} user${visibleUsers.length === 1 ? "" : "s"} found</div>${rows}`;
  }

  function updateAccessUserOptions(users) {
    if (!state.accessDialog) return;
    state.accessDialog.users = users || [];
    const datalist = root.querySelector("#access-user-options");
    if (datalist) {
      datalist.innerHTML = accessUserOptionsHtml(state.accessDialog.users);
    }
    const suggestions = root.querySelector("#access-user-suggestions");
    if (suggestions) {
      suggestions.innerHTML = accessUserSuggestionsHtml(state.accessDialog.users);
    }
    const shareSuggestions = root.querySelector("#access-share-user-suggestions");
    if (shareSuggestions) {
      shareSuggestions.innerHTML = accessUserSuggestionsHtml(state.accessDialog.users, "access-share-user-select");
    }
  }

  function setAccessPickerOpen(picker) {
    if (!state.accessDialog) return;
    state.accessDialog.activePicker = picker || "";
    root.querySelectorAll(".access-picker-field").forEach((field) => {
      field.classList.toggle("access-picker-open", field.dataset.accessPicker === state.accessDialog.activePicker);
    });
  }

  function closeAccessPicker() {
    setAccessPickerOpen("");
  }

  function scheduleAccessUserSearch(query) {
    if (accessUserSearchTimer) {
      window.clearTimeout(accessUserSearchTimer);
      accessUserSearchTimer = null;
    }
    accessUserSearchTimer = window.setTimeout(() => {
      refreshAccessUsers(query);
    }, 220);
  }

  async function openAccessDialog(scopeType, scopeId, scopeName) {
    state.contextMenu = null;
    state.accessDialog = {
      scopeType,
      scopeId,
      scopeName,
      loading: true,
      error: "",
      query: "",
      users: [],
      grants: [],
      inheritedGrants: [],
      effectiveLevel: "",
      isSuperuser: false,
      shareRecipients: "",
      shareLevel: "view",
      shareSendEmail: true,
      shareMessage: "",
      shareStatus: "",
      activePicker: ""
    };
    render();
    try {
      const [access, users] = await Promise.all([
        request(`/api/access/${scopeType}/${scopeId}`),
        fetchAccessUsers("")
      ]);
      state.accessDialog = {
        ...state.accessDialog,
        loading: false,
        grants: access.grants || [],
        inheritedGrants: access.inherited_grants || [],
        effectiveLevel: access.effective_level || "",
        isSuperuser: Boolean(access.is_superuser),
        scopeName: access.scope_name || scopeName,
        users: users || []
      };
      render();
    } catch (error) {
      state.accessDialog = {
        ...state.accessDialog,
        loading: false,
        error: error instanceof Error ? error.message : "Access settings could not be loaded."
      };
      render();
    }
  }

  async function refreshAccessUsers(queryOverride = null) {
    if (!state.accessDialog) return;
    const input = root.querySelector('[data-action="access-email"]');
    const query = queryOverride !== null ? String(queryOverride || "").trim() : input ? input.value.trim() : "";
    state.accessDialog.query = query;
    state.accessDialog.error = "";
    try {
      const users = await fetchAccessUsers(query);
      updateAccessUserOptions(users || []);
    } catch (error) {
      state.accessDialog = {
        ...state.accessDialog,
        error: error instanceof Error ? error.message : "User search failed."
      };
      render();
    }
  }

  async function saveAccessGrant() {
    if (!state.accessDialog || !state.accessDialog.scopeType || !state.accessDialog.scopeId) return;
    const emailInput = root.querySelector('[data-action="access-email"]');
    const levelInput = root.querySelector('[data-action="access-level"]');
    const email = emailInput ? emailInput.value.trim() : "";
    const level = levelInput ? levelInput.value : "view";
    const selectedUser = (state.accessDialog.users || []).find(
      (user) => String(user.email || "").toLowerCase() === email.toLowerCase()
    );
    if (!email) {
      state.accessDialog = { ...state.accessDialog, error: "Choose or enter a user email." };
      render();
      return;
    }
    try {
      await request(`/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}`, {
        method: "POST",
        body: JSON.stringify({ email, level, name: selectedUser ? selectedUser.name : "" })
      });
      const access = await request(`/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}`);
      state.accessDialog = {
        ...state.accessDialog,
        grants: access.grants || [],
        inheritedGrants: access.inherited_grants || [],
        effectiveLevel: access.effective_level || "",
        error: ""
      };
      if (emailInput) emailInput.value = "";
      render();
    } catch (error) {
      state.accessDialog = {
        ...state.accessDialog,
        error: error instanceof Error ? error.message : "Access could not be saved."
      };
      render();
    }
  }

  async function copyAccessShareLink() {
    if (!state.accessDialog) return;
    const link = accessShareLink(state.accessDialog.scopeType, state.accessDialog.scopeId);
    try {
      await navigator.clipboard.writeText(link);
      state.accessDialog.shareStatus = "Link copied.";
    } catch {
      state.accessDialog.shareStatus = "Copy failed. Select the link and copy it manually.";
    }
    render();
  }

  async function shareAccessWithRecipients() {
    if (!state.accessDialog || !state.accessDialog.scopeType || !state.accessDialog.scopeId) return;
    const recipients = parseShareRecipients(state.accessDialog.shareRecipients);
    if (!recipients.length) {
      state.accessDialog.shareStatus = "Enter at least one email address.";
      render();
      return;
    }
    const link = accessShareLink(state.accessDialog.scopeType, state.accessDialog.scopeId);
    state.accessDialog.shareStatus = "Sharing...";
    render();
    try {
      const response = await request(
        `/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}/share`,
        {
          method: "POST",
          body: JSON.stringify({
            emails: recipients,
            level: state.accessDialog.shareLevel || "view",
            link,
            send_email: Boolean(state.accessDialog.shareSendEmail),
            message: state.accessDialog.shareMessage || null
          })
        }
      );
      const access = await request(`/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}`);
      state.accessDialog = {
        ...state.accessDialog,
        grants: access.grants || [],
        inheritedGrants: access.inherited_grants || [],
        effectiveLevel: access.effective_level || "",
        shareRecipients: "",
        shareStatus: response.email_message || `Shared with ${recipients.length} recipient${recipients.length === 1 ? "" : "s"}.`
      };
      render();
    } catch (error) {
      state.accessDialog = {
        ...state.accessDialog,
        shareStatus: "",
        error: error instanceof Error ? error.message : "Share failed."
      };
      render();
    }
  }

  async function deleteAccessGrant(grantId) {
    if (!state.accessDialog || !state.accessDialog.scopeType || !state.accessDialog.scopeId || !grantId) return;
    try {
      await request(`/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}/${grantId}`, {
        method: "DELETE"
      });
      const access = await request(`/api/access/${state.accessDialog.scopeType}/${state.accessDialog.scopeId}`);
      state.accessDialog = {
        ...state.accessDialog,
        grants: access.grants || [],
        inheritedGrants: access.inherited_grants || [],
        effectiveLevel: access.effective_level || "",
        error: ""
      };
      render();
    } catch (error) {
      state.accessDialog = {
        ...state.accessDialog,
        error: error instanceof Error ? error.message : "Access could not be removed."
      };
      render();
    }
  }

  async function addColumn() {
    if (!state.grid) return;
    const name = uniqueColumnName(defaultColumnName(state.grid.columns.length));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns`, {
        method: "POST",
        body: JSON.stringify({ name, type: "text" })
      });
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  function uniqueColumnName(baseName) {
    const existing = new Set((state.grid ? state.grid.columns : []).map((column) => column.name.toLowerCase()));
    return uniqueColumnNameFromExisting(baseName, existing);
  }

  function uniqueColumnNameFromExisting(baseName, existing) {
    let name = baseName;
    let suffix = 2;
    while (existing.has(name.toLowerCase())) {
      name = `${baseName} ${suffix}`;
      suffix += 1;
    }
    existing.add(name.toLowerCase());
    return name;
  }

  async function insertColumnAt(position, side = "right") {
    if (!state.grid) return;
    const insertPosition = side === "left" ? position : position + 1;
    const name = uniqueColumnName(defaultColumnName(insertPosition));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns`, {
        method: "POST",
        body: JSON.stringify({ name, type: "text", position: insertPosition })
      });
      state.contextMenu = null;
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function addColumns(count = 1) {
    if (!state.grid) return;
    const amount = Math.max(1, Math.min(200, Number(count) || 1));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/batch`, {
        method: "POST",
        body: JSON.stringify({ count: amount })
      });
      state.contextMenu = null;
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function duplicateColumn(columnId) {
    if (!state.grid) return;
    const source = visibleColumns().find((column) => column.id === columnId);
    if (!source) return;
    const cellMap = getCellMap();
    const rows = visibleRows();
    await run(async () => {
      const created = await request(`/api/sheets/${state.grid.sheet.id}/columns`, {
        method: "POST",
        body: JSON.stringify({
          name: uniqueColumnName(`${source.name} copy`),
          type: source.type,
          position: source.position + 1,
          width: source.width,
          options: source.options || {},
          required: source.required
        })
      });
      const edits = rows
        .map((row) => {
          const cell = cellMap.get(cellKey(row.id, source.id));
          if (!cell) return null;
          return {
            row_id: row.id,
            column_id: created.id,
            value: rawValue(cell),
            formatting: cellFormatting(cell)
          };
        })
        .filter(Boolean);
      if (edits.length) {
        await postCellEdits(edits);
      }
      state.contextMenu = null;
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function clearColumnValues(columnId) {
    if (!state.grid) return;
    state.contextMenu = null;
    const edits = visibleRows().map((row) => ({
      row_id: row.id,
      column_id: columnId,
      value: "",
      formatting: {}
    }));
    await updateCells(edits);
  }

  async function updateColumnName(columnId, currentName, nextName) {
    if (!state.grid) return;
    const name = nextName.trim();
    if (!name || name === currentName) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
        method: "PATCH",
        body: JSON.stringify({ name })
      });
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function updateColumnWidth(columnId, width) {
    if (!state.grid) return;
    const nextWidth = Math.max(minColumnWidth, Math.min(maxColumnWidth, Math.round(width)));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
        method: "PATCH",
        body: JSON.stringify({ width: nextWidth })
      });
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function autoFitColumnWidth(columnId) {
    const width = autoFitColumnWidthValue(columnId);
    if (width === null) return;
    await updateColumnWidth(columnId, width);
  }

  async function moveColumn(columnId, position) {
    if (!state.grid || !columnId || !Number.isInteger(position)) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
        method: "PATCH",
        body: JSON.stringify({ position })
      });
      state.contextMenu = null;
      clearHistory();
      await loadGrid(state.grid.sheet.id);
      const columns = visibleColumns();
      const rows = visibleRows();
      const columnIndex = columns.findIndex((column) => column.id === columnId);
      if (columnIndex >= 0 && rows.length) {
        state.activeCell = { rowId: rows[0].id, columnId };
        selectRange(0, columnIndex, rows.length - 1, columnIndex, false, "columns");
        state.editingCell = null;
        formulaInput = null;
      }
    });
  }

  function clearColumnDragMarkers() {
    root.querySelectorAll("th.column-dragging,th.column-drop-target").forEach((element) => {
      element.classList.remove("column-dragging", "column-drop-target");
    });
  }

  function columnHeaderFromPoint(clientX, clientY) {
    const element = document.elementFromPoint(clientX, clientY);
    return element ? element.closest("th.column-header[data-column-id]") : null;
  }

  function startColumnReorderDrag(event, columnSelector) {
    const sourceHeader = columnSelector.closest("th.column-header[data-column-id]");
    if (!sourceHeader) return false;
    const sourceColumnId = columnSelector.dataset.columnId;
    const sourceColumnIndex = Number(columnSelector.dataset.columnIndex);
    if (!sourceColumnId || !Number.isInteger(sourceColumnIndex)) return false;

    const startX = event.clientX;
    const startY = event.clientY;
    let dragging = false;
    let targetHeader = null;

    const move = (moveEvent) => {
      if (!dragging) {
        const distance = Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY);
        if (distance < 7) return;
        dragging = true;
        sourceHeader.classList.add("column-dragging");
      }
      const nextTarget = columnHeaderFromPoint(moveEvent.clientX, moveEvent.clientY);
      if (!nextTarget || nextTarget === targetHeader) return;
      root.querySelectorAll("th.column-drop-target").forEach((element) => {
        if (element !== nextTarget) element.classList.remove("column-drop-target");
      });
      targetHeader = nextTarget;
      targetHeader.classList.add("column-drop-target");
    };

    const up = (upEvent) => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      if (dragging) {
        if (!targetHeader) {
          targetHeader = columnHeaderFromPoint(upEvent.clientX, upEvent.clientY);
        }
        const targetColumnId = targetHeader ? targetHeader.dataset.columnId : "";
        const targetPosition = targetHeader ? Number(targetHeader.dataset.columnPosition) : NaN;
        clearColumnDragMarkers();
        if (targetColumnId && targetColumnId !== sourceColumnId && Number.isInteger(targetPosition)) {
          moveColumn(sourceColumnId, targetPosition);
          return;
        }
      } else {
        clearColumnDragMarkers();
      }
    };

    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
    return true;
  }

  async function hideColumn(columnId) {
    if (!state.grid) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
        method: "PATCH",
        body: JSON.stringify({ hidden: true })
      });
      state.contextMenu = null;
      if (state.activeCell && state.activeCell.columnId === columnId) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      setFilterState(filtersWithoutColumns(columnId));
      state.viewHiddenColumnIds = (state.viewHiddenColumnIds || []).filter((id) => id !== columnId);
      if (state.sortColumnId === columnId) state.sortColumnId = "";
      state.activeViewId = "";
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function deleteColumn(columnId) {
    if (!state.grid) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, { method: "DELETE" });
      state.contextMenu = null;
      if (state.activeCell && state.activeCell.columnId === columnId) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      setFilterState(filtersWithoutColumns(columnId));
      state.viewHiddenColumnIds = (state.viewHiddenColumnIds || []).filter((id) => id !== columnId);
      if (state.sortColumnId === columnId) state.sortColumnId = "";
      state.activeViewId = "";
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  function selectedColumnIdsForContext(menu) {
    if (!state.grid || !menu) return [];
    const rows = visibleRows();
    const columns = visibleColumns();
    const range = selectedRange();
    const clickedIndex = Number(menu.columnIndex);
    if (
      range &&
      rows.length &&
      isFullColumnRange(range, rows) &&
      clickedIndex >= range.columnStart &&
      clickedIndex <= range.columnEnd
    ) {
      return columns.slice(range.columnStart, range.columnEnd + 1).map((column) => column.id);
    }
    return menu.columnId ? [menu.columnId] : [];
  }

  async function deleteContextColumn(fallbackColumnId) {
    if (!state.grid) return;
    const menu = state.contextMenu && state.contextMenu.menuType === "column" ? state.contextMenu : null;
    const columnIds = menu ? selectedColumnIdsForContext(menu) : [fallbackColumnId].filter(Boolean);
    const uniqueColumnIds = Array.from(new Set(columnIds));
    if (!uniqueColumnIds.length) return;
    await run(async () => {
      if (uniqueColumnIds.length === 1) {
        await request(`/api/sheets/${state.grid.sheet.id}/columns/${uniqueColumnIds[0]}`, { method: "DELETE" });
      } else {
        await request(`/api/sheets/${state.grid.sheet.id}/columns/delete`, {
          method: "POST",
          body: JSON.stringify({ ids: uniqueColumnIds })
        });
      }
      state.contextMenu = null;
      if (state.activeCell && uniqueColumnIds.includes(state.activeCell.columnId)) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      setFilterState(filtersWithoutColumns(uniqueColumnIds));
      state.viewHiddenColumnIds = (state.viewHiddenColumnIds || []).filter((id) => !uniqueColumnIds.includes(id));
      if (uniqueColumnIds.includes(state.sortColumnId)) state.sortColumnId = "";
      state.activeViewId = "";
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function hideContextColumn(fallbackColumnId) {
    if (!state.grid) return;
    const menu = state.contextMenu && state.contextMenu.menuType === "column" ? state.contextMenu : null;
    const columnIds = menu ? selectedColumnIdsForContext(menu) : [fallbackColumnId].filter(Boolean);
    const uniqueColumnIds = Array.from(new Set(columnIds));
    if (!uniqueColumnIds.length) return;
    await run(async () => {
      for (const columnId of uniqueColumnIds) {
        await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
          method: "PATCH",
          body: JSON.stringify({ hidden: true })
        });
      }
      state.contextMenu = null;
      if (state.activeCell && uniqueColumnIds.includes(state.activeCell.columnId)) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      setFilterState(filtersWithoutColumns(uniqueColumnIds));
      state.viewHiddenColumnIds = (state.viewHiddenColumnIds || []).filter((id) => !uniqueColumnIds.includes(id));
      if (uniqueColumnIds.includes(state.sortColumnId)) state.sortColumnId = "";
      state.activeViewId = "";
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function unhideAllColumns() {
    if (!state.grid) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/columns/unhide-all`, { method: "POST" });
      state.viewHiddenColumnIds = [];
      state.activeViewId = "";
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function unhideAllRows() {
    if (!state.grid) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/rows/unhide-all`, { method: "POST" });
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function updateRowHeight(rowId, height) {
    if (!state.grid) return;
    const nextHeight = Math.max(24, Math.min(220, Math.round(height)));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/rows/${rowId}`, {
        method: "PATCH",
        body: JSON.stringify({ height: nextHeight })
      });
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function moveRow(rowId, position) {
    if (!state.grid || !rowId || !Number.isInteger(position)) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/rows/${rowId}`, {
        method: "PATCH",
        body: JSON.stringify({ position })
      });
      state.contextMenu = null;
      clearHistory();
      await loadGrid(state.grid.sheet.id);
      const columns = visibleColumns();
      const rows = visibleRows();
      const rowIndex = rows.findIndex((row) => row.id === rowId);
      if (rowIndex >= 0 && columns.length) {
        state.activeCell = { rowId, columnId: columns[0].id };
        selectRange(rowIndex, 0, rowIndex, columns.length - 1, false, "rows");
        state.editingCell = null;
        formulaInput = null;
      }
    });
  }

  function clearRowDragMarkers() {
    root.querySelectorAll("td.row-num.row-dragging,td.row-num.row-drop-target").forEach((element) => {
      element.classList.remove("row-dragging", "row-drop-target");
    });
  }

  function rowHeaderFromPoint(clientX, clientY) {
    const element = document.elementFromPoint(clientX, clientY);
    return element ? element.closest("td.row-num[data-row-id]") : null;
  }

  function startRowReorderDrag(event, rowHeader) {
    if (!rowHeader || event.target.closest(".row-resize-handle")) return false;
    const sourceRowId = rowHeader.dataset.rowId;
    const sourceRowIndex = Number(rowHeader.dataset.rowIndex);
    if (!sourceRowId || !Number.isInteger(sourceRowIndex)) return false;

    const startX = event.clientX;
    const startY = event.clientY;
    let dragging = false;
    let targetHeader = null;

    const move = (moveEvent) => {
      if (!dragging) {
        const distance = Math.hypot(moveEvent.clientX - startX, moveEvent.clientY - startY);
        if (distance < 7) return;
        dragging = true;
        rowHeader.classList.add("row-dragging");
      }
      const nextTarget = rowHeaderFromPoint(moveEvent.clientX, moveEvent.clientY);
      if (!nextTarget || nextTarget === targetHeader) return;
      root.querySelectorAll("td.row-num.row-drop-target").forEach((element) => {
        if (element !== nextTarget) element.classList.remove("row-drop-target");
      });
      targetHeader = nextTarget;
      targetHeader.classList.add("row-drop-target");
    };

    const up = (upEvent) => {
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      if (dragging) {
        if (!targetHeader) {
          targetHeader = rowHeaderFromPoint(upEvent.clientX, upEvent.clientY);
        }
        const targetRowId = targetHeader ? targetHeader.dataset.rowId : "";
        const targetPosition = targetHeader ? Number(targetHeader.dataset.rowPosition) : NaN;
        clearRowDragMarkers();
        if (targetRowId && targetRowId !== sourceRowId && Number.isInteger(targetPosition)) {
          moveRow(sourceRowId, targetPosition);
          return;
        }
      } else {
        clearRowDragMarkers();
      }
    };

    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
    return true;
  }

  async function addRows(count = 5) {
    if (!state.grid) return;
    const amount = Math.max(1, Math.min(500, Number(count) || 5));
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/rows`, {
        method: "POST",
        body: JSON.stringify({ count: amount })
      });
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function createRowsAt(payload) {
    if (!state.grid) return [];
    return request(`/api/sheets/${state.grid.sheet.id}/rows`, {
      method: "POST",
      body: JSON.stringify(payload)
    });
  }

  async function deleteRow(rowId) {
    if (!state.grid) return;
    await request(`/api/sheets/${state.grid.sheet.id}/rows/${rowId}`, { method: "DELETE" });
  }

  async function updateCell(rowId, columnId, value) {
    if (!state.grid) return;
    await updateCells([{ row_id: rowId, column_id: columnId, value }]);
  }

  async function updateCells(edits) {
    if (!state.grid || edits.length === 0) return;
    await run(async () => {
      await persistCellEdits(edits);
    });
  }

  function parseClipboardGrid(text) {
    const normalized = text.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
    const lines = normalized.split("\n");
    if (lines[lines.length - 1] === "") {
      lines.pop();
    }
    return lines.map((line) => line.split("\t"));
  }

  async function ensurePasteArea(startRowIndex, startColumnIndex, pastedRows) {
    if (!state.grid || !pastedRows.length) return false;
    const pastedColumnCount = pastedRows.reduce((max, row) => Math.max(max, row.length), 0);
    if (!pastedColumnCount) return false;
    const sheetId = state.grid.sheet.id;
    const missingRows = Math.max(0, startRowIndex + pastedRows.length - visibleRows().length);
    const missingColumns = Math.max(0, startColumnIndex + pastedColumnCount - visibleColumns().length);
    if (!missingRows && !missingColumns) return true;

    let rowsToCreate = missingRows;
    while (rowsToCreate > 0) {
      const count = Math.min(rowsToCreate, 500);
      await createRowsAt({ count });
      rowsToCreate -= count;
    }

    if (missingColumns) {
      const existingNames = new Set(state.grid.columns.map((column) => column.name.toLowerCase()));
      const baseIndex = state.grid.columns.length;
      for (let index = 0; index < missingColumns; index += 1) {
        const name = uniqueColumnNameFromExisting(defaultColumnName(baseIndex + index), existingNames);
        await request(`/api/sheets/${sheetId}/columns`, {
          method: "POST",
          body: JSON.stringify({
            name,
            type: "text",
            position: baseIndex + index
          })
        });
      }
    }

    await loadGrid(sheetId);
    return true;
  }

  async function pasteClipboardGridAt(startRowIndex, startColumnIndex, text) {
    if (!state.grid) return;
    if (!Number.isInteger(startRowIndex) || !Number.isInteger(startColumnIndex)) return;
    if (startRowIndex < 0 || startColumnIndex < 0) return;

    try {
      const pastedRows = parseClipboardGrid(text);
      if (!(await ensurePasteArea(startRowIndex, startColumnIndex, pastedRows))) return;
      const rows = visibleRows();
      const columns = visibleColumns();
      const edits = [];
      const targetKeys = new Set();
      for (let rowOffset = 0; rowOffset < pastedRows.length; rowOffset += 1) {
        for (let columnOffset = 0; columnOffset < pastedRows[rowOffset].length; columnOffset += 1) {
          const row = rows[startRowIndex + rowOffset];
          const column = columns[startColumnIndex + columnOffset];
          if (!row || !column) continue;
          targetKeys.add(selectedCellKey(row.id, column.id));
          edits.push({
            row_id: row.id,
            column_id: column.id,
            value: pastedRows[rowOffset][columnOffset]
          });
        }
      }
      await updateCellsWithClipboardCut(edits, targetKeys);
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Paste failed." });
    }
  }

  async function pasteClipboardGrid(target, text) {
    await pasteClipboardGridAt(Number(target.dataset.rowIndex), Number(target.dataset.columnIndex), text);
  }

  async function updateCellFormatting(kind) {
    if (!state.grid || !state.activeCell) return;
    const cellMap = getCellMap();
    const activeCell = cellMap.get(cellKey(state.activeCell.rowId, state.activeCell.columnId));
    const activeFormatting = cellFormatting(activeCell);
    const nextEnabled = !activeFormatting[kind];
    const targets = selectedCells().length ? selectedCells() : [];
    if (!targets.length) return;
    const edits = targets.map(({ row, column }) => {
      const cell = cellMap.get(cellKey(row.id, column.id));
      return {
        row_id: row.id,
        column_id: column.id,
        value: rawValue(cell),
        formatting: normalizeFormatting({ ...cellFormatting(cell), [kind]: nextEnabled })
      };
    });
    const historyEntry = historyEntryForEdits(edits);
    edits.forEach((edit) => {
      const cell = cellMap.get(cellKey(edit.row_id, edit.column_id));
      if (cell) cell.formatting = edit.formatting;
      const input = root.querySelector(
        `.cell-input[data-row-id="${edit.row_id}"][data-column-id="${edit.column_id}"]`
      );
      applyFormattingToInput(input, edit.formatting);
    });
    const activeElement = root.querySelector(activeInputSelector());
    if (activeElement) activeElement.focus();
    postCellEdits(edits)
      .then((response) => {
        applyCells(response && response.cells, response && response.sync_status);
        pushHistoryEntry(historyEntry);
      })
      .catch((error) => {
        setState({ error: error instanceof Error ? error.message : "Formatting failed." });
      });
  }

  async function updateCellColor(kind, color) {
    if (!state.grid || !state.activeCell || !formattingColorKeys.includes(kind)) return;
    const normalizedColor = normalizeColor(color);
    const cellMap = getCellMap();
    const targets = selectedCells().length ? selectedCells() : [];
    if (!targets.length) return;
    const edits = targets.map(({ row, column }) => {
      const cell = cellMap.get(cellKey(row.id, column.id));
      const formatting = normalizeFormatting(cellFormatting(cell));
      if (normalizedColor) {
        formatting[kind] = normalizedColor;
      } else {
        delete formatting[kind];
      }
      return {
        row_id: row.id,
        column_id: column.id,
        value: rawValue(cell),
        formatting
      };
    });
    const historyEntry = historyEntryForEdits(edits);
    edits.forEach((edit) => {
      const cell = cellMap.get(cellKey(edit.row_id, edit.column_id));
      if (cell) cell.formatting = edit.formatting;
      const input = root.querySelector(
        `.cell-input[data-row-id="${edit.row_id}"][data-column-id="${edit.column_id}"]`
      );
      applyFormattingToInput(input, edit.formatting);
    });
    const activeElement = root.querySelector(activeInputSelector());
    if (activeElement) activeElement.focus();
    postCellEdits(edits)
      .then((response) => {
        applyCells(response && response.cells, response && response.sync_status);
        pushHistoryEntry(historyEntry);
        render();
      })
      .catch((error) => {
        setState({ error: error instanceof Error ? error.message : "Color formatting failed." });
      });
  }

  async function updateCellAlignment(alignment) {
    if (!state.grid || !state.activeCell) return;
    const normalizedAlignment = normalizeAlignment(alignment);
    if (!normalizedAlignment) return;
    const cellMap = getCellMap();
    const targets = selectedCells().length ? selectedCells() : [];
    if (!targets.length) return;
    const edits = targets.map(({ row, column }) => {
      const cell = cellMap.get(cellKey(row.id, column.id));
      const formatting = normalizeFormatting(cellFormatting(cell));
      formatting.horizontalAlign = normalizedAlignment;
      return {
        row_id: row.id,
        column_id: column.id,
        value: rawValue(cell),
        formatting
      };
    });
    const historyEntry = historyEntryForEdits(edits);
    edits.forEach((edit) => {
      const cell = cellMap.get(cellKey(edit.row_id, edit.column_id));
      if (cell) cell.formatting = edit.formatting;
      const input = root.querySelector(
        `.cell-input[data-row-id="${edit.row_id}"][data-column-id="${edit.column_id}"]`
      );
      applyFormattingToInput(input, edit.formatting);
    });
    const activeElement = root.querySelector(activeInputSelector());
    if (activeElement) activeElement.focus();
    postCellEdits(edits)
      .then((response) => {
        applyCells(response && response.cells, response && response.sync_status);
        pushHistoryEntry(historyEntry);
        render();
      })
      .catch((error) => {
        setState({ error: error instanceof Error ? error.message : "Alignment formatting failed." });
      });
  }

  function hasVisibleFormatting(formatting) {
    return (
      formattingKeys.some((key) => Boolean(formatting && formatting[key])) ||
      formattingColorKeys.some((key) => Boolean(normalizeColor(formatting && formatting[key]))) ||
      Boolean(normalizeAlignment(formatting && formatting.horizontalAlign))
    );
  }

  async function clearSelectedFormatting() {
    if (!state.grid || !state.activeCell) return;
    const cellMap = getCellMap();
    const targets = selectedCells().length ? selectedCells() : [];
    if (!targets.length) return;
    const edits = targets
      .map(({ row, column }) => {
        const cell = cellMap.get(cellKey(row.id, column.id));
        return {
          row_id: row.id,
          column_id: column.id,
          value: rawValue(cell),
          formatting: {}
        };
      })
      .filter((edit) => hasVisibleFormatting(cellFormatting(cellMap.get(cellKey(edit.row_id, edit.column_id)))));
    if (!edits.length) return;
    const historyEntry = historyEntryForEdits(edits);
    edits.forEach((edit) => {
      const cell = cellMap.get(cellKey(edit.row_id, edit.column_id));
      if (cell) cell.formatting = {};
      const input = root.querySelector(
        `.cell-input[data-row-id="${edit.row_id}"][data-column-id="${edit.column_id}"]`
      );
      applyFormattingToInput(input, {});
    });
    const activeElement = root.querySelector(activeInputSelector());
    if (activeElement) activeElement.focus();
    postCellEdits(edits)
      .then((response) => {
        applyCells(response && response.cells, response && response.sync_status);
        pushHistoryEntry(historyEntry);
        render();
      })
      .catch((error) => {
        setState({ error: error instanceof Error ? error.message : "Clear formatting failed." });
      });
  }

  async function setColumnType(columnId, type) {
    if (!state.grid) return;
    let completed = false;
    await run(async () => {
      const payload = { type };
      if (isChoiceColumnType(type)) {
        const column = state.grid.columns.find((candidate) => candidate.id === columnId);
        payload.options = column && column.options ? column.options : { choices: [] };
      }
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${columnId}`, {
        method: "PATCH",
        body: JSON.stringify(payload)
      });
      state.contextMenu = null;
      await loadGrid(state.grid.sheet.id);
      completed = true;
    });
    if (completed && type === "list") {
      await editColumnChoices(columnId, { forceList: true });
    }
  }

  async function editColumnChoices(columnId, { forceList = true } = {}) {
    if (!state.grid) return;
    const column = state.grid.columns.find((candidate) => candidate.id === columnId);
    if (!column) return;
    state.contextMenu = null;
    openActionDialog({
      kind: "dropdown-choices",
      title: "Dropdown values",
      columnId,
      columnName: column.name,
      forceList,
      choices: columnChoices(column),
      submitLabel: "Apply to column"
    });
  }

  function updateDropdownDialogChoices(mutator) {
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "dropdown-choices") return;
    const form = root.querySelector("[data-dialog-form]");
    const choices = form ? dropdownDialogRowsFromForm(form) : [...(dialog.choices || [])];
    mutator(choices);
    state.actionDialog = { ...dialog, choices, error: "" };
    render();
    const inputs = root.querySelectorAll("[data-dropdown-choice-input]");
    const lastInput = inputs[inputs.length - 1];
    if (lastInput) window.setTimeout(() => lastInput.focus(), 0);
  }

  function addDropdownDialogChoice() {
    updateDropdownDialogChoices((choices) => choices.push(""));
  }

  function removeDropdownDialogChoice(index) {
    updateDropdownDialogChoices((choices) => {
      choices.splice(index, 1);
      if (!choices.length) choices.push("");
    });
  }

  async function saveDropdownChoicesDialog(form) {
    if (!state.grid || !state.actionDialog || state.actionDialog.kind !== "dropdown-choices") return;
    const dialog = state.actionDialog;
    const column = state.grid.columns.find((candidate) => candidate.id === dialog.columnId);
    if (!column) {
      showDialogError("Column was not found.");
      return;
    }
    const choices = dropdownDialogChoicesForSave(form);
    state.actionDialog = { ...dialog, choices: dropdownDialogRowsFromForm(form), error: "" };
    state.busy = true;
    render();
    try {
      const payload = {
        options: { ...(column.options || {}), choices }
      };
      if (dialog.forceList && !isChoiceColumnType(column.type)) {
        payload.type = "list";
      }
      await request(`/api/sheets/${state.grid.sheet.id}/columns/${dialog.columnId}`, {
        method: "PATCH",
        body: JSON.stringify(payload)
      });
      state.busy = false;
      closeActionDialog(true);
      await loadGrid(state.grid.sheet.id);
      render();
    } catch (error) {
      const message = error instanceof Error ? error.message : "Dropdown values could not be saved.";
      state.busy = false;
      showDialogError(message);
    }
  }

  function applyColumnFilterValue(columnId, value, closeMenu = true) {
    if (!columnId) return;
    const current = filterState();
    const cleanValue = String(value || "").trim();
    const rules = current.rules.filter((rule) => rule.column_id !== columnId);
    if (cleanValue) rules.push({ column_id: columnId, operator: "contains", value: cleanValue });
    setFilterState({ ...current, rules });
    state.activeViewId = "";
    if (closeMenu) state.contextMenu = null;
    resetGridScroll();
    render();
  }

  async function setColumnFilter(columnId) {
    openFilterDialog(columnId);
  }

  function clearColumnFilter(columnId) {
    setFilterState(filtersWithoutColumns(columnId));
    state.activeViewId = "";
    state.contextMenu = null;
    resetGridScroll();
    render();
  }

  function setColumnSort(columnId, direction) {
    if (!columnId) return;
    state.sortColumnId = columnId;
    state.sortDirection = direction === "desc" ? "desc" : "asc";
    state.activeViewId = "";
    state.contextMenu = null;
    resetGridScroll();
    render();
  }

  function clearColumnSort(columnId) {
    if (state.sortColumnId === columnId) {
      state.sortColumnId = "";
      state.sortDirection = "asc";
      state.activeViewId = "";
      resetGridScroll();
    }
    state.contextMenu = null;
    render();
  }

  function clearAllFilters() {
    state.search = "";
    setFilterState({ logic: "and", negated: false, rules: [] });
    state.sortColumnId = "";
    state.sortDirection = "asc";
    state.activeViewId = "";
    resetGridScroll();
    render();
  }

  function clearContextCell() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    state.contextMenu = null;
    if (selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex)) {
      clearSelectedCells();
      return;
    }
    updateCell(menu.rowId, menu.columnId, "");
  }

  function contextCell() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return null;
    return getCellMap().get(cellKey(state.contextMenu.rowId, state.contextMenu.columnId)) || null;
  }

  function copyContextReference() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const reference = state.contextMenu.reference;
    if (navigator.clipboard) {
      navigator.clipboard.writeText(reference).catch(() => undefined);
    }
    state.contextMenu = null;
    render();
  }

  function copyContextValue() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    const cell = contextCell();
    const payload = selectedClipboardPayload("copy");
    if (navigator.clipboard) {
      const text =
        selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex)
          ? selectedRangeText()
          : rawValue(cell);
      navigator.clipboard.writeText(text).then(() => setClipboardAction("copy", payload)).catch(() => undefined);
    } else {
      setClipboardAction("copy", payload);
    }
    state.contextMenu = null;
    render();
  }

  async function cutContextValue() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    const cell = contextCell();
    const hasSelection = selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex);
    state.contextMenu = null;
    if (!navigator.clipboard) {
      setState({ error: "Clipboard access is not available in this browser." });
      return;
    }
    try {
      const payload = selectedClipboardPayload("cut");
      await navigator.clipboard.writeText(hasSelection ? selectedRangeText() : rawValue(cell));
      setClipboardAction("cut", payload);
      render();
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Clipboard cut failed." });
    }
  }

  async function pasteContextValue() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    state.contextMenu = null;
    if (!navigator.clipboard) {
      setState({ error: "Clipboard access is not available in this browser." });
      return;
    }
    try {
      const payload = activeClipboardPayload();
      if (payload) {
        await pasteSmartPagePayloadAt(menu.rowIndex, menu.columnIndex, payload);
        return;
      }
      const text = await navigator.clipboard.readText();
      if (text.includes("\t") || text.includes("\n") || text.includes("\r")) {
        await pasteClipboardGridAt(menu.rowIndex, menu.columnIndex, text);
      } else if (selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex)) {
        await pasteValueIntoSelection(text);
      } else {
        await updateCellsWithClipboardCut([
          {
            row_id: menu.rowId,
            column_id: menu.columnId,
            value: text
          }
        ]);
      }
    } catch (error) {
      setState({ error: error instanceof Error ? error.message : "Clipboard paste failed." });
    }
  }

  async function fillContextCellDown() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    if (selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex)) {
      state.contextMenu = null;
      await fillSelectedRangeDown();
      return;
    }
    const rows = visibleRows();
    const nextRow = rows[menu.rowIndex + 1];
    const cell = contextCell();
    state.contextMenu = null;
    if (!nextRow) {
      render();
      return;
    }
    await updateCells([
      {
        row_id: nextRow.id,
        column_id: menu.columnId,
        value: filledValue(rawValue(cell), 1, 1, 0),
        formatting: cellFormatting(cell)
      }
    ]);
  }

  async function fillContextCellRight() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    const menu = state.contextMenu;
    if (selectedCellCount() > 1 && isCellSelected(menu.rowIndex, menu.columnIndex)) {
      state.contextMenu = null;
      await fillSelectedRangeRight();
      return;
    }
    const columns = visibleColumns();
    const nextColumn = columns[menu.columnIndex + 1];
    const cell = contextCell();
    state.contextMenu = null;
    if (!nextColumn) {
      render();
      return;
    }
    const sourceValue = rawValue(cell);
    const adjusted = adjustedFormulaValue(sourceValue, 0, 1);
    await updateCells([
      {
        row_id: menu.rowId,
        column_id: nextColumn.id,
        value: adjusted === null ? sourceValue : adjusted,
        formatting: cellFormatting(cell)
      }
    ]);
  }

  function formatContextCell(kind) {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    state.activeCell = { rowId: state.contextMenu.rowId, columnId: state.contextMenu.columnId };
    state.contextMenu = null;
    updateCellFormatting(kind);
    const menu = document.querySelector(".context-menu");
    if (menu) menu.remove();
  }

  function clearContextCellFormatting() {
    if (!state.contextMenu || state.contextMenu.menuType !== "cell") return;
    state.activeCell = { rowId: state.contextMenu.rowId, columnId: state.contextMenu.columnId };
    state.contextMenu = null;
    clearSelectedFormatting();
    const menu = document.querySelector(".context-menu");
    if (menu) menu.remove();
  }

  async function insertContextRow(position) {
    if (!state.contextMenu || state.contextMenu.menuType !== "row") return;
    const menu = state.contextMenu;
    state.contextMenu = null;
    await run(async () => {
      const payload =
        position === "below"
          ? { count: 1, after_row_id: menu.rowId }
          : menu.previousRowId
            ? { count: 1, after_row_id: menu.previousRowId }
            : { count: 1, before_row_id: menu.rowId };
      await createRowsAt(payload);
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function duplicateContextRow() {
    if (!state.contextMenu || state.contextMenu.menuType !== "row" || !state.grid) return;
    const menu = state.contextMenu;
    const cellMap = getCellMap();
    state.contextMenu = null;
    await run(async () => {
      const createdRows = await createRowsAt({ count: 1, after_row_id: menu.rowId });
      const newRow = createdRows[0];
      const columns = visibleColumns();
      const edits = columns
        .map((column) => {
          const cell = cellMap.get(cellKey(menu.rowId, column.id));
          if (!cell) return null;
          return {
            row_id: newRow.id,
            column_id: column.id,
            value: rawValue(cell),
            formatting: cellFormatting(cell)
          };
        })
        .filter(Boolean);
      if (edits.length) {
        await request(`/api/sheets/${state.grid.sheet.id}/cells/batch`, {
          method: "POST",
          body: JSON.stringify({ edits })
        });
      }
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  async function clearContextRow() {
    if (!state.contextMenu || state.contextMenu.menuType !== "row" || !state.grid) return;
    const menu = state.contextMenu;
    state.contextMenu = null;
    const edits = visibleColumns().map((column) => ({
      row_id: menu.rowId,
      column_id: column.id,
      value: "",
      formatting: {}
    }));
    await updateCells(edits);
  }

  async function hideContextRow() {
    if (!state.contextMenu || state.contextMenu.menuType !== "row") return;
    const menu = state.contextMenu;
    const rowIds = Array.from(new Set(selectedRowIdsForContext(menu)));
    state.contextMenu = null;
    if (!rowIds.length) return;
    await run(async () => {
      for (const rowId of rowIds) {
        await request(`/api/sheets/${state.grid.sheet.id}/rows/${rowId}`, {
          method: "PATCH",
          body: JSON.stringify({ hidden: true })
        });
      }
      if (state.activeCell && rowIds.includes(state.activeCell.rowId)) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  function selectedRowIdsForContext(menu) {
    if (!state.grid || !menu) return [];
    const rows = visibleRows();
    const columns = visibleColumns();
    const range = selectedRange();
    const clickedIndex = Number(menu.rowIndex);
    if (
      range &&
      columns.length &&
      isFullRowRange(range, columns) &&
      clickedIndex >= range.rowStart &&
      clickedIndex <= range.rowEnd
    ) {
      return rows.slice(range.rowStart, range.rowEnd + 1).map((row) => row.id);
    }
    return menu.rowId ? [menu.rowId] : [];
  }

  async function deleteContextRow() {
    if (!state.contextMenu || state.contextMenu.menuType !== "row") return;
    const menu = state.contextMenu;
    const rowIds = Array.from(new Set(selectedRowIdsForContext(menu)));
    state.contextMenu = null;
    if (!rowIds.length) return;
    await run(async () => {
      if (rowIds.length === 1) {
        await deleteRow(rowIds[0]);
      } else {
        await request(`/api/sheets/${state.grid.sheet.id}/rows/delete`, {
          method: "POST",
          body: JSON.stringify({ ids: rowIds })
        });
      }
      if (state.activeCell && rowIds.includes(state.activeCell.rowId)) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
      clearHistory();
      await loadGrid(state.grid.sheet.id);
    });
  }

  function parseFillDate(value) {
    const text = String(value ?? "").trim();
    const match = text.match(/^(\d{4})-(\d{2})-(\d{2})(.*)$/);
    if (!match) return null;
    const year = Number(match[1]);
    const month = Number(match[2]);
    const day = Number(match[3]);
    const date = new Date(Date.UTC(year, month - 1, day));
    if (
      date.getUTCFullYear() !== year ||
      date.getUTCMonth() !== month - 1 ||
      date.getUTCDate() !== day
    ) {
      return null;
    }
    return { year, month, day, suffix: match[4] || "" };
  }

  function daysInMonth(year, month) {
    return new Date(Date.UTC(year, month, 0)).getUTCDate();
  }

  function addMonthsToFillDate(value, monthStep) {
    const parsed = parseFillDate(value);
    if (!parsed) return null;
    const zeroBasedMonth = parsed.month - 1 + monthStep;
    const nextYear = parsed.year + Math.floor(zeroBasedMonth / 12);
    const nextMonthIndex = ((zeroBasedMonth % 12) + 12) % 12;
    const nextMonth = nextMonthIndex + 1;
    const nextDay = Math.min(parsed.day, daysInMonth(nextYear, nextMonth));
    return `${String(nextYear).padStart(4, "0")}-${String(nextMonth).padStart(2, "0")}-${String(nextDay).padStart(2, "0")}${parsed.suffix}`;
  }

  function monthDifference(left, right) {
    const leftDate = parseFillDate(left);
    const rightDate = parseFillDate(right);
    if (!leftDate || !rightDate) return null;
    return (leftDate.year - rightDate.year) * 12 + (leftDate.month - rightDate.month);
  }

  function incrementedValue(value, step) {
    const incrementedDate = addMonthsToFillDate(value, step);
    if (incrementedDate !== null) return incrementedDate;
    const text = String(value ?? "");
    if (/^-?\d+(\.\d+)?$/.test(text.trim())) {
      const next = Number(text) + step;
      return Number.isInteger(next) ? String(next) : String(Number(next.toFixed(8)));
    }
    const match = text.match(/^(.*?)(-?\d+)(\D*)$/);
    if (!match) return text;
    const nextNumber = Number(match[2]) + step;
    return `${match[1]}${nextNumber}${match[3]}`;
  }

  function shiftedCellReference(columnAbsolute, label, rowAbsolute, rowNumber, rowOffset, columnOffset) {
    const sourceColumnIndex = columnIndexFromLabel(label);
    const nextColumnIndex = columnAbsolute ? sourceColumnIndex : sourceColumnIndex + columnOffset;
    const nextRowNumber = rowAbsolute ? Number(rowNumber) : Number(rowNumber) + rowOffset;
    if (nextColumnIndex < 0 || nextRowNumber < 1) return "#REF!";
    return `${columnAbsolute}${columnLabel(nextColumnIndex)}${rowAbsolute}${nextRowNumber}`;
  }

  function adjustedFormulaValue(value, rowOffset, columnOffset) {
    const text = String(value ?? "");
    if (!text.trim().startsWith("=")) return null;
    const placeholders = [];
    const rangeAdjusted = text.replace(
      /\b(\$?)([A-Za-z]+)(\$?)([1-9][0-9]*):(\$?)([A-Za-z]+)(\$?)([1-9][0-9]*)\b/g,
      (
        _match,
        startColumnAbsolute,
        startLabel,
        startRowAbsolute,
        startRowNumber,
        endColumnAbsolute,
        endLabel,
        endRowAbsolute,
        endRowNumber
      ) => {
        const startReference = shiftedCellReference(
          startColumnAbsolute,
          startLabel,
          startRowAbsolute,
          startRowNumber,
          rowOffset,
          columnOffset
        );
        const endReference = shiftedCellReference(
          endColumnAbsolute,
          endLabel,
          endRowAbsolute,
          endRowNumber,
          rowOffset,
          columnOffset
        );
        const token = `__SMARTPAGE_RANGE_${placeholders.length}__`;
        placeholders.push(`${startReference}:${endReference}`);
        return token;
      }
    );
    let adjusted = rangeAdjusted.replace(
      /\b(\$?)([A-Za-z]+)(\$?)([1-9][0-9]*)\b/g,
      (_match, columnAbsolute, label, rowAbsolute, rowNumber) =>
        shiftedCellReference(columnAbsolute, label, rowAbsolute, rowNumber, rowOffset, columnOffset)
    );
    placeholders.forEach((reference, index) => {
      adjusted = adjusted.replaceAll(`__SMARTPAGE_RANGE_${index}__`, reference);
    });
    return adjusted;
  }

  function filledValue(value, step, rowOffset, columnOffset) {
    const adjustedFormula = adjustedFormulaValue(value, rowOffset, columnOffset);
    return adjustedFormula === null ? incrementedValue(value, step) : adjustedFormula;
  }

  function edgePatternValue(values, steps, direction) {
    const sourceValues = values.map((value) => String(value ?? ""));
    if (sourceValues.length < 2) return null;
    const edge = direction === "forward" ? sourceValues[sourceValues.length - 1] : sourceValues[0];
    const neighbor = direction === "forward" ? sourceValues[sourceValues.length - 2] : sourceValues[1];
    const edgeNumber = Number(edge.trim());
    const neighborNumber = Number(neighbor.trim());
    if (edge.trim() && neighbor.trim() && Number.isFinite(edgeNumber) && Number.isFinite(neighborNumber)) {
      const next = edgeNumber + (edgeNumber - neighborNumber) * steps;
      return Number.isInteger(next) ? String(next) : String(Number(next.toFixed(8)));
    }
    const dateStep = monthDifference(edge, neighbor);
    if (dateStep !== null) {
      return addMonthsToFillDate(edge, dateStep * steps);
    }
    const edgeMatch = edge.match(/^(.*?)(-?\d+)(\D*)$/);
    const neighborMatch = neighbor.match(/^(.*?)(-?\d+)(\D*)$/);
    if (
      edgeMatch &&
      neighborMatch &&
      edgeMatch[1] === neighborMatch[1] &&
      edgeMatch[3] === neighborMatch[3]
    ) {
      const nextNumber = Number(edgeMatch[2]) + (Number(edgeMatch[2]) - Number(neighborMatch[2])) * steps;
      return `${edgeMatch[1]}${nextNumber}${edgeMatch[3]}`;
    }
    return null;
  }

  function rawCellAt(rowIndex, columnIndex, rows, columns, cellMap) {
    const row = rows[rowIndex];
    const column = columns[columnIndex];
    return row && column ? cellMap.get(cellKey(row.id, column.id)) : null;
  }

  function selectedPatternFillEdit(range, rowIndex, columnIndex, rows, columns, cellMap) {
    if (isCellSelected(rowIndex, columnIndex)) return null;
    const row = rows[rowIndex];
    const column = columns[columnIndex];
    if (!row || !column) return null;
    const isBelow = rowIndex > range.rowEnd;
    const isAbove = rowIndex < range.rowStart;
    const isRight = columnIndex > range.columnEnd;
    const isLeft = columnIndex < range.columnStart;
    let sourceRowIndex = Math.max(range.rowStart, Math.min(range.rowEnd, rowIndex));
    let sourceColumnIndex = Math.max(range.columnStart, Math.min(range.columnEnd, columnIndex));
    let value = null;

    if ((isBelow || isAbove) && columnIndex >= range.columnStart && columnIndex <= range.columnEnd) {
      sourceRowIndex = isBelow ? range.rowEnd : range.rowStart;
      sourceColumnIndex = columnIndex;
      const values = [];
      for (let index = range.rowStart; index <= range.rowEnd; index += 1) {
        values.push(rawValue(rawCellAt(index, columnIndex, rows, columns, cellMap)));
      }
      value = edgePatternValue(values, isBelow ? rowIndex - range.rowEnd : range.rowStart - rowIndex, isBelow ? "forward" : "backward");
    }

    if (value === null && (isRight || isLeft) && rowIndex >= range.rowStart && rowIndex <= range.rowEnd) {
      sourceRowIndex = rowIndex;
      sourceColumnIndex = isRight ? range.columnEnd : range.columnStart;
      const values = [];
      for (let index = range.columnStart; index <= range.columnEnd; index += 1) {
        values.push(rawValue(rawCellAt(rowIndex, index, rows, columns, cellMap)));
      }
      value = edgePatternValue(values, isRight ? columnIndex - range.columnEnd : range.columnStart - columnIndex, isRight ? "forward" : "backward");
    }

    if (isBelow) sourceRowIndex = range.rowEnd;
    if (isAbove) sourceRowIndex = range.rowStart;
    if (isRight) sourceColumnIndex = range.columnEnd;
    if (isLeft) sourceColumnIndex = range.columnStart;
    const sourceCell = rawCellAt(sourceRowIndex, sourceColumnIndex, rows, columns, cellMap);
    if (value === null) {
      value = filledValue(
        rawValue(sourceCell),
        Math.max(Math.abs(rowIndex - sourceRowIndex), Math.abs(columnIndex - sourceColumnIndex), 1),
        rowIndex - sourceRowIndex,
        columnIndex - sourceColumnIndex
      );
    }
    return {
      row_id: row.id,
      column_id: column.id,
      value,
      formatting: cellFormatting(sourceCell)
    };
  }

  async function fillFromSelectedRange(targetRowIndex, targetColumnIndex) {
    if (!state.grid) return;
    const range = selectedRange();
    if (!range) return;
    const rows = visibleRows();
    const columns = visibleColumns();
    const cellMap = getCellMap();
    const rowStart = Math.min(range.rowStart, targetRowIndex);
    const rowEnd = Math.max(range.rowEnd, targetRowIndex);
    const columnStart = Math.min(range.columnStart, targetColumnIndex);
    const columnEnd = Math.max(range.columnEnd, targetColumnIndex);
    const edits = [];
    for (let rowIndex = rowStart; rowIndex <= rowEnd; rowIndex += 1) {
      for (let columnIndex = columnStart; columnIndex <= columnEnd; columnIndex += 1) {
        const edit = selectedPatternFillEdit(range, rowIndex, columnIndex, rows, columns, cellMap);
        if (edit) edits.push(edit);
      }
    }
    await updateCells(edits);
  }

  async function fillFromHandle(sourceRowIndex, sourceColumnIndex, targetRowIndex, targetColumnIndex, sourceValue) {
    if (!state.grid) return;
    const rows = visibleRows();
    const columns = visibleColumns();
    const sourceRow = rows[sourceRowIndex];
    const sourceColumn = columns[sourceColumnIndex];
    const sourceCell = sourceRow && sourceColumn ? getCellMap().get(cellKey(sourceRow.id, sourceColumn.id)) : null;
    const rowStart = Math.min(sourceRowIndex, targetRowIndex);
    const rowEnd = Math.max(sourceRowIndex, targetRowIndex);
    const columnStart = Math.min(sourceColumnIndex, targetColumnIndex);
    const columnEnd = Math.max(sourceColumnIndex, targetColumnIndex);
    const edits = [];
    let step = 1;
    for (let rowIndex = rowStart; rowIndex <= rowEnd; rowIndex += 1) {
      for (let columnIndex = columnStart; columnIndex <= columnEnd; columnIndex += 1) {
        if (rowIndex === sourceRowIndex && columnIndex === sourceColumnIndex) continue;
        const row = rows[rowIndex];
        const column = columns[columnIndex];
        if (!row || !column) continue;
        edits.push({
          row_id: row.id,
          column_id: column.id,
          value: filledValue(sourceValue, step, rowIndex - sourceRowIndex, columnIndex - sourceColumnIndex),
          formatting: cellFormatting(sourceCell)
        });
        step += 1;
      }
    }
    await updateCells(edits);
  }

  function importEndpointForFile(file) {
    const name = (file && file.name ? file.name : "").toLowerCase();
    const type = (file && file.type ? file.type : "").toLowerCase();
    if (name.endsWith(".csv") || type.includes("csv")) return "csv";
    if (
      name.endsWith(".xlsx") ||
      type === "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    ) {
      return "excel";
    }
    if (name.endsWith(".xls")) {
      setState({ error: "Legacy .xls files are not supported yet. Save it as .xlsx or CSV, then import again." });
      return "";
    }
    setState({ error: "Choose a CSV or Excel .xlsx file to import." });
    return "";
  }

  function sheetNameFromImportFile(file) {
    const rawName = String((file && file.name) || "").trim();
    const withoutExtension = rawName.replace(/\.(csv|xlsx)$/i, "");
    const readable = withoutExtension.replace(/[_-]+/g, " ").replace(/\s+/g, " ").trim();
    return (readable || "Imported sheet").slice(0, 200);
  }

  async function importDataFile(file, mode = "current") {
    if (!file) return;
    const endpoint = importEndpointForFile(file);
    if (!endpoint) return;
    await run(async () => {
      let targetSheetId = state.grid && state.grid.sheet ? state.grid.sheet.id : null;
      if (mode === "new" || !targetSheetId) {
        const importedSheet = await createSheetDirect(sheetNameFromImportFile(file));
        targetSheetId = importedSheet.id;
      }
      if (!targetSheetId) return;
      const formData = new FormData();
      formData.append("file", file);
      await request(`/api/sheets/${targetSheetId}/imports/${endpoint}`, {
        method: "POST",
        body: formData,
        headers: mockAuthHeaders
      });
      clearHistory();
      state.selectedSheetId = targetSheetId;
      await loadSheets();
      await loadWorkspaces();
      await loadGrid(targetSheetId);
      const rows = visibleRows();
      const columns = visibleColumns();
      if (rows.length && columns.length) {
        state.activeCell = { rowId: rows[0].id, columnId: columns[0].id };
        selectRange(0, 0);
        state.editingCell = null;
        window.setTimeout(() => focusCellAt(0, 0, false), 0);
      }
    });
  }

  async function syncSheet() {
    if (!state.grid) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/sync`, { method: "POST" });
      await loadGrid(state.grid.sheet.id);
    });
  }

  function automationDraftValue(action) {
    const element = root.querySelector(`[data-action="${action}"]`);
    return element && "value" in element ? element.value.trim() : "";
  }

  function automationRecipients(value) {
    return String(value || "")
      .split(/[;,]/)
      .map((recipient) => recipient.trim())
      .filter(Boolean);
  }

  function currentUserEmail() {
    return (
      (state.currentUser && (state.currentUser.email || state.currentUser.username || state.currentUser.name)) ||
      localDemoEmail
    );
  }

  function formatShortTime(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function automationIntervalLabel(minutes) {
    const value = Number(minutes) || 60;
    if (value % 1440 === 0) return value === 1440 ? "daily" : `every ${value / 1440} days`;
    if (value % 60 === 0) return value === 60 ? "hourly" : `every ${value / 60} hours`;
    return `every ${value} minutes`;
  }

  function automationRuleMeta(rule) {
    const action = automationActionLabel(rule.action_type || "email");
    const recipients = (rule.recipients || []).join(", ");
    const actionDetail = rule.action_type === "email" || !rule.action_type ? `${action}: ${recipients}` : action;
    if (rule.trigger_event === "scheduled") {
      const nextRun = rule.next_run_at ? `, next ${formatShortTime(rule.next_run_at)}` : "";
      return `${automationIntervalLabel(rule.schedule_interval_minutes)}${nextRun} -> ${actionDetail}`;
    }
    return `${automationEventLabel(rule.trigger_event)} -> ${actionDetail}`;
  }

  function automationActionLabel(actionType) {
    return {
      email: "Notify email",
      copy_row: "Copy row",
      move_row: "Move row",
      copy_value: "Copy / paste value",
      paste_value: "Paste fixed value"
    }[actionType || "email"] || "Notify email";
  }

  function automationActionIcon(actionType) {
    return {
      email: "@",
      copy_row: "C",
      move_row: "M",
      copy_value: "P",
      paste_value: "V"
    }[actionType || "email"] || "@";
  }

  function automationActionDescription(actionType) {
    return {
      email: "Send Outlook email through SmartPage Automation.",
      copy_row: "Duplicate every matching row at the bottom of this sheet.",
      move_row: "Move every matching row to the bottom of this sheet.",
      copy_value: "Copy a value from one column into another column on matching rows.",
      paste_value: "Paste the same fixed value into a column on matching rows."
    }[actionType || "email"] || "Send Outlook email through SmartPage Automation.";
  }

  function automationActionConfig(automation) {
    return automation && automation.action_config && typeof automation.action_config === "object"
      ? automation.action_config
      : {};
  }

  function automationConditionsFor(automation) {
    const config = automationActionConfig(automation);
    const conditions = Array.isArray(config.conditions)
      ? config.conditions
          .filter((condition) => condition && typeof condition === "object")
          .map((condition) => ({
            column_id: condition.column_id || "",
            operator: condition.operator || "any",
            value: condition.value || ""
          }))
      : [];
    if (conditions.length) return conditions;
    if (automation && automation.condition_operator && automation.condition_operator !== "any") {
      return [
        {
          column_id: automation.condition_column_id || "",
          operator: automation.condition_operator || "equals",
          value: automation.condition_value || ""
        }
      ];
    }
    return [{ column_id: "", operator: "any", value: "" }];
  }

  function automationConditionLogic(automation) {
    const logic = String(automationActionConfig(automation).condition_logic || "and").toLowerCase();
    return logic === "or" ? "or" : "and";
  }

  function openAutomationBuilder(rule = null) {
    if (!state.grid) return;
    const actionConfig = automationActionConfig(rule || {});
    const automation = {
      id: rule?.id || "",
      name: rule?.name || "Notify by email",
      trigger_event: rule?.trigger_event || "cell_changed",
      trigger_column_id: rule?.trigger_column_id || "",
      schedule_interval_minutes: rule?.schedule_interval_minutes || 60,
      condition_column_id: rule?.condition_column_id || "",
      condition_operator: rule?.condition_operator || "any",
      condition_value: rule?.condition_value || "",
      action_type: rule?.action_type || "email",
      action_config: {
        ...actionConfig,
        condition_logic: actionConfig.condition_logic || "and",
        conditions: automationConditionsFor(rule || {})
      },
      recipients: (rule?.recipients || [currentUserEmail()]).join("; "),
      subject: rule?.subject || "SmartPage notification: {sheet}",
      message: rule?.message || "{user} triggered {event} on {sheet}.\n\n{changes}"
    };
    openActionDialog({
      kind: "automation-flow",
      title: rule ? "Edit automation" : "Create automation",
      automation,
      submitLabel: rule ? "Save automation" : "Create automation"
    });
  }

  async function openAutomationManager() {
    if (!state.grid) return;
    openActionDialog({
      kind: "automation-manager",
      title: "Manage automations",
      loading: true
    });
    try {
      await loadAutomations();
      if (state.actionDialog && state.actionDialog.kind === "automation-manager") {
        state.actionDialog = { ...state.actionDialog, loading: false, error: "" };
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : "Automations could not be loaded.";
      if (state.actionDialog && state.actionDialog.kind === "automation-manager") {
        state.actionDialog = { ...state.actionDialog, loading: false, error: message };
      }
    }
    render();
  }

  function automationFlowPayloadFromForm(form) {
    const valueFor = (selector) => form.querySelector(selector)?.value.trim() || "";
    const triggerEvent = valueFor('[data-action="automation-flow-trigger"]') || "cell_changed";
    const actionType =
      form.querySelector('[name="automation-action-type"]:checked')?.value ||
      valueFor('[data-action="automation-flow-action-type"]') ||
      "email";
    const recipients = automationRecipients(valueFor('[data-action="automation-flow-recipients"]'));
    const conditionLogic = valueFor('[data-action="automation-flow-condition-logic"]') === "or" ? "or" : "and";
    const conditions = Array.from(form.querySelectorAll("[data-automation-condition-row]"))
      .map((row) => ({
        column_id: row.querySelector('[data-action="automation-flow-condition-column"]')?.value || "",
        operator: row.querySelector('[data-action="automation-flow-condition-operator"]')?.value || "any",
        value: row.querySelector('[data-action="automation-flow-condition-value"]')?.value.trim() || ""
      }))
      .filter((condition) => condition.operator === "any" || condition.column_id);
    const normalizedConditions = conditions.length ? conditions : [{ column_id: "", operator: "any", value: "" }];
    const primaryCondition = normalizedConditions[0] || { column_id: "", operator: "any", value: "" };
    const actionConfig = {
      condition_logic: conditionLogic,
      conditions: normalizedConditions,
      source_column_id: valueFor('[data-action="automation-flow-source-column"]') || null,
      target_column_id: valueFor('[data-action="automation-flow-target-column"]') || null,
      paste_value: valueFor('[data-action="automation-flow-paste-value"]'),
      else_action_type: valueFor('[data-action="automation-flow-else-action"]') || "none"
    };
    const payload = {
      name: valueFor('[data-action="automation-flow-name"]') || "Notify by email",
      trigger_event: triggerEvent,
      trigger_column_id:
        triggerEvent === "scheduled" ? null : valueFor('[data-action="automation-flow-trigger-column"]') || null,
      schedule_interval_minutes:
        triggerEvent === "scheduled"
          ? Math.max(1, Number(valueFor('[data-action="automation-flow-interval"]')) || 60)
          : null,
      condition_column_id: primaryCondition.operator === "any" ? null : primaryCondition.column_id || null,
      condition_operator: primaryCondition.operator || "any",
      condition_value: primaryCondition.operator === "any" ? null : primaryCondition.value || null,
      action_type: actionType,
      action_config: actionConfig,
      recipients,
      subject: valueFor('[data-action="automation-flow-subject"]') || "SmartPage notification: {sheet}",
      message: valueFor('[data-action="automation-flow-message"]') || "{user} triggered {event} on {sheet}.\n\n{changes}"
    };
    if (primaryCondition.operator === "any") {
      payload.condition_column_id = null;
      payload.condition_value = null;
    }
    return payload;
  }

  function updateAutomationFlowDraftFromForm(form, mutator = null) {
    if (!state.actionDialog || state.actionDialog.kind !== "automation-flow") return;
    const payload = automationFlowPayloadFromForm(form);
    const automationId = state.actionDialog.automation?.id || "";
    const nextAutomation = {
      ...payload,
      id: automationId,
      recipients: payload.recipients.join("; ")
    };
    if (typeof mutator === "function") {
      mutator(nextAutomation);
    }
    state.actionDialog = { ...state.actionDialog, automation: nextAutomation, error: "" };
    render();
  }

  async function loadAutomations() {
    if (!state.grid) {
      state.automations = [];
      state.automationEmailStatus = null;
      return;
    }
    state.automations = await request(`/api/sheets/${state.grid.sheet.id}/automations`);
    state.automationEmailStatus = await request(`/api/sheets/${state.grid.sheet.id}/automations/email-status`);
  }

  async function createAutomation(payload = null, automationId = "") {
    if (!state.grid) return false;
    const recipients = payload ? payload.recipients || [] : automationRecipients(automationDraftValue("automation-recipients"));
    const actionType = payload ? payload.action_type || "email" : "email";
    if (actionType === "email" && !recipients.length) {
      state.automationStatus = "Add at least one email recipient.";
      render();
      return false;
    }
    const requestPayload =
      payload || {
        name: automationDraftValue("automation-name") || "Notify by email",
        trigger_event: automationDraftValue("automation-trigger") || "cell_changed",
        trigger_column_id: automationDraftValue("automation-trigger-column") || null,
        condition_column_id: automationDraftValue("automation-condition-column") || null,
        condition_operator: automationDraftValue("automation-condition-operator") || "any",
        condition_value: automationDraftValue("automation-condition-value") || null,
        action_type: "email",
        action_config: {},
        recipients,
        subject: automationDraftValue("automation-subject") || "SmartPage notification: {sheet}",
        message: "{user} triggered {event} on {sheet}.\n\n{changes}"
      };
    state.busy = true;
    state.automationStatus = automationId ? "Updating automation..." : "Saving automation...";
    render();
    try {
      const rule = await request(`/api/sheets/${state.grid.sheet.id}/automations${automationId ? `/${automationId}` : ""}`, {
        method: automationId ? "PATCH" : "POST",
        body: JSON.stringify(requestPayload)
      });
      await loadAutomations();
      state.automations = state.automations.some((automation) => automation.id === rule.id)
        ? state.automations
        : [rule, ...state.automations];
      state.automationStatus = automationId
        ? "Automation updated."
        : requestPayload.action_type === "email"
          ? "Automation saved. Use Test email to send a sample notification."
          : "Automation saved.";
      state.error = "";
      return true;
    } catch (error) {
      const message = error instanceof Error ? error.message : "Automation could not be saved.";
      state.automationStatus = `Create failed: ${message}`;
      state.error = message;
      return false;
    } finally {
      state.busy = false;
      render();
    }
  }

  async function saveAutomationFlowDialog(form) {
    if (!state.grid || !state.actionDialog || state.actionDialog.kind !== "automation-flow") return;
    const dialog = state.actionDialog;
    const payload = automationFlowPayloadFromForm(form);
    if (payload.action_type === "email" && !payload.recipients.length) {
      showDialogError("Add at least one email recipient.");
      return;
    }
    const automationId = dialog.automation?.id || "";
    state.actionDialog = {
      ...dialog,
      automation: {
        ...payload,
        id: automationId,
        recipients: payload.recipients.join("; ")
      },
      error: ""
    };
    const saved = await createAutomation(payload, automationId);
    if (saved) {
      closeActionDialog(true);
    } else if (state.error) {
      showDialogError(state.error);
    }
  }

  async function toggleAutomation(automationId, enabled) {
    if (!state.grid || !automationId) return;
    state.busy = true;
    render();
    try {
      const rule = await request(`/api/sheets/${state.grid.sheet.id}/automations/${automationId}`, {
        method: "PATCH",
        body: JSON.stringify({ enabled })
      });
      state.automations = state.automations.map((automation) => (automation.id === automationId ? rule : automation));
      state.automationStatus = enabled ? "Automation enabled." : "Automation disabled.";
      state.error = "";
    } catch (error) {
      const message = error instanceof Error ? error.message : "Automation could not be updated.";
      state.automationStatus = `Update failed: ${message}`;
      state.error = message;
    } finally {
      state.busy = false;
      render();
    }
  }

  async function deleteAutomation(automationId) {
    if (!state.grid || !automationId) return;
    const confirmed = await askForConfirmation({
      title: "Delete automation",
      message: "Delete this automation rule?",
      submitLabel: "Delete",
      danger: true
    });
    if (!confirmed) return;
    await run(async () => {
      await request(`/api/sheets/${state.grid.sheet.id}/automations/${automationId}`, { method: "DELETE" });
      state.automations = state.automations.filter((automation) => automation.id !== automationId);
      state.automationStatus = "Automation deleted.";
    });
  }

  async function testAutomation(automationId) {
    if (!state.grid || !automationId) return;
    state.busy = true;
    state.automationStatus = "Sending test email...";
    render();
    try {
      const runs = await request(`/api/sheets/${state.grid.sheet.id}/automations/${automationId}/test`, {
        method: "POST"
      });
      await loadAutomations();
      const runResult = runs && runs[0];
      state.automationStatus = runResult
        ? `${runResult.status}: ${runResult.message || "Test complete."}`
        : "No automation run was created.";
      state.error = "";
    } catch (error) {
      const message = error instanceof Error ? error.message : "Automation test failed.";
      state.automationStatus = `Test failed: ${message}`;
      state.error = message;
    } finally {
      state.busy = false;
      render();
    }
  }

  function saveCurrentSheetFromShortcut(target) {
    if (!state.grid) return false;
    const syncAfter = (promise) => {
      Promise.resolve(promise)
        .catch((error) => {
          setState({ error: error instanceof Error ? error.message : "Save failed." });
        })
        .finally(() => {
          syncSheet();
        });
    };
    if (target && target.dataset && target.dataset.action === "formula-bar") {
      syncAfter(commitFormulaBar(target));
      return true;
    }
    if (target && target.classList && target.classList.contains("cell-input") && !target.readOnly) {
      const changed = target.value !== target.dataset.original;
      const rowId = target.dataset.rowId;
      const columnId = target.dataset.columnId;
      state.editingCell = null;
      formulaInput = null;
      target.readOnly = true;
      target.classList.remove("editing-cell");
      syncAfter(changed ? updateCell(rowId, columnId, target.value) : Promise.resolve());
      return true;
    }
    if (target && target.classList && target.classList.contains("sheet-name-input")) {
      syncAfter(updateSheetName(target.dataset.original || "", target.value));
      return true;
    }
    syncSheet();
    return true;
  }

  async function importDatabricksCatalog() {
    const previousSheetId = state.selectedSheetId;
    await run(async () => {
      await request("/api/sheets/imports/databricks", { method: "POST" });
      await loadSheets();
      await loadWorkspaces();
      state.selectedSheetId = state.sheets.some((sheet) => sheet.id === previousSheetId)
        ? previousSheetId
        : (state.sheets[0] && state.sheets[0].id) || null;
      clearHistory();
      await loadGrid(state.selectedSheetId);
    });
  }

  async function saveView() {
    if (!state.grid) return;
    const viewName = await askForName({
      title: "Save view",
      label: "View name",
      value: `View ${(state.grid.views || []).length + 1}`,
      submitLabel: "Save view"
    });
    const name = viewName ? viewName.trim() : "";
    if (!name) return;
    const currentFilters = filterState();
    await run(async () => {
      const view = await request(`/api/sheets/${state.grid.sheet.id}/views`, {
        method: "POST",
        body: JSON.stringify({
          name,
          filters: [
            ...(state.search ? [{ column: "all", operator: "contains", value: state.search }] : []),
            ...(currentFilters.rules.length
              ? [
                  {
                    column: "__filter_options__",
                    operator: currentFilters.logic,
                    value: currentFilters.negated ? "not" : ""
                  }
                ]
              : []),
            ...currentFilters.rules.map((rule) => ({
              column_id: rule.column_id,
              operator: rule.operator,
              value: rule.value
            }))
          ],
          sorts: state.sortColumnId ? [{ column_id: state.sortColumnId, direction: state.sortDirection }] : [],
          hidden_columns: currentHiddenColumnIds()
        })
      });
      state.activeViewId = view.id;
      await loadGrid(state.grid.sheet.id);
    });
  }

  function applyView(viewId) {
    state.activeViewId = viewId;
    const view = state.grid ? state.grid.views.find((candidate) => candidate.id === viewId) : null;
    if (!view) {
      state.search = "";
      setFilterState({ logic: "and", negated: false, rules: [] });
      state.viewHiddenColumnIds = [];
      state.sortColumnId = "";
      state.sortDirection = "asc";
      resetGridScroll();
      render();
      return;
    }
    const sort = view.sorts && view.sorts[0];
    const columnIds = new Set(state.grid.columns.map((column) => column.id));
    state.search = "";
    const nextFilters = { logic: "and", negated: false, rules: [] };
    state.viewHiddenColumnIds = (view.hidden_columns || []).filter((columnId) => columnIds.has(columnId));
    if (state.activeCell) {
      const activeColumn = state.grid.columns.find((column) => column.id === state.activeCell.columnId);
      if (!activeColumn || activeColumn.hidden || state.viewHiddenColumnIds.includes(activeColumn.id)) {
        state.activeCell = null;
        state.selection = null;
        state.editingCell = null;
      }
    }
    for (const candidate of view.filters || []) {
      if (candidate.column === "all" && typeof candidate.value === "string") {
        state.search = candidate.value;
      }
      if (candidate.column === "__filter_options__") {
        nextFilters.logic = candidate.operator === "or" ? "or" : "and";
        nextFilters.negated = candidate.value === "not" || candidate.negated === true;
      }
      if (typeof candidate.column_id === "string" && typeof candidate.value === "string") {
        const rule = normalizeFilterRule(candidate);
        if (rule && columnIds.has(rule.column_id)) nextFilters.rules.push(rule);
      }
    }
    setFilterState(nextFilters);
    state.sortColumnId = sort && typeof sort.column_id === "string" ? sort.column_id : "";
    state.sortDirection = sort && sort.direction === "desc" ? "desc" : "asc";
    resetGridScroll();
    render();
  }

  function exportCsv() {
    if (state.grid) {
      window.open(`/api/sheets/${state.grid.sheet.id}/exports/csv`, "_blank");
    }
  }

  function exportXlsx() {
    if (state.grid) {
      window.open(`/api/sheets/${state.grid.sheet.id}/exports/xlsx`, "_blank");
    }
  }

  function exportPdf() {
    if (state.grid) {
      window.open(`/api/sheets/${state.grid.sheet.id}/exports/pdf`, "_blank");
    }
  }

  function renderSyncNotice() {
    const job = state.grid && state.grid.latest_sync_job;
    if (!job || !job.message) return "";
    const status = String(job.status || "").toLowerCase();
    const tone = status === "succeeded" ? "success" : status === "pending" || status === "running" ? "info" : "warning";
    return `
      <div class="sync-message ${tone}">
        <strong>Sync ${escapeHtml(job.status)}</strong>
        <span>${escapeHtml(job.message)}</span>
      </div>
    `;
  }

  function renderSyncToast() {
    if (!state.syncToast) return "";
    return `
      <div class="sync-toast ${escapeHtml(state.syncToast.tone)}" role="status" aria-live="polite">
        <strong>${escapeHtml(state.syncToast.title)}</strong>
        ${state.syncToast.message ? `<span>${escapeHtml(state.syncToast.message)}</span>` : ""}
      </div>
    `;
  }

  function updateSyncToastDom() {
    const existing = root.querySelector(".sync-toast");
    if (!state.syncToast) {
      if (existing) existing.remove();
      return;
    }
    const replacement = htmlElementFromString(renderSyncToast());
    if (!replacement) return;
    if (existing) existing.replaceWith(replacement);
    else root.append(replacement);
  }

  function updateLiveStatusDom() {
    const container = root.querySelector("[data-live-status]");
    const activeSheet = state.grid
      ? state.grid.sheet
      : state.sheets.find((sheet) => sheet.id === state.selectedSheetId);
    if (container) {
      container.innerHTML = `
        <span class="live-dot ${state.connected ? "online" : ""}"></span>
        <span>${state.connected ? "Live" : "Offline"} - ${escapeHtml(activeSheet ? activeSheet.sync_status : "idle")}</span>
        ${renderPresenceUsers()}
      `;
    }
    if (activeSheet) {
      const sidebarStatus = root.querySelector(`.sheet-button[data-sheet-id="${activeSheet.id}"] small`);
      if (sidebarStatus) sidebarStatus.textContent = activeSheet.sync_status || "idle";
    }
  }

  function renderSheetEntries(sheets) {
    return sheets
      .map(
        (sheet) => `
          <div class="sheet-entry">
            <button class="sheet-button ${sheet.id === state.selectedSheetId ? "active" : ""}" draggable="true" data-action="select-sheet" data-sheet-id="${sheet.id}">
              <span>${escapeHtml(sheet.name)}</span>
              <small>${escapeHtml(sheet.sync_status)}</small>
            </button>
            <button class="mini-icon sheet-menu-button ${
              state.contextMenu &&
              state.contextMenu.menuType === "sheet" &&
              state.contextMenu.sheetId === sheet.id
                ? "active"
                : ""
            }" data-action="sheet-menu" data-sheet-id="${sheet.id}" title="Sheet actions">...</button>
          </div>
        `
      )
      .join("");
  }

  function renderUngroupedSheets(sheets) {
    if (!sheets.length) return "";
    return `
      <section class="workspace-node recovered-sheets-node">
        <div class="workspace-row">
          <span class="scope-toggle" aria-hidden="true">
            <span class="scope-icon workspace-icon">S</span>
          </span>
          <span class="scope-name">Available sheets</span>
          <span class="scope-count">${sheets.length}</span>
        </div>
        <div class="project-sheets recovered-sheet-list">${renderSheetEntries(sheets)}</div>
      </section>
    `;
  }

  function renderSheetList() {
    const sheetsByProject = new Map();
    for (const sheet of state.sheets) {
      if (!sheetsByProject.has(sheet.project_id)) {
        sheetsByProject.set(sheet.project_id, []);
      }
      sheetsByProject.get(sheet.project_id).push(sheet);
    }
    const visibleProjectIds = new Set(
      state.workspaces.flatMap((workspace) => (workspace.projects || []).map((project) => project.id))
    );
    const ungroupedSheets = state.sheets.filter((sheet) => !visibleProjectIds.has(sheet.project_id));
    if (!state.workspaces.length) {
      return renderUngroupedSheets(ungroupedSheets) || `<div class="empty-project">No sheets available</div>`;
    }
    const groupedHtml = state.workspaces
      .map((workspace) => {
        const workspaceCollapsed = Boolean(state.collapsedWorkspaces[workspace.id]);
        const workspaceSheetCount = sidebarGroupCount(workspace, sheetsByProject);
        const projects = (workspace.projects || [])
          .map((project) => {
            const sheets = sheetsByProject.get(project.id) || [];
            const projectCollapsed = Boolean(state.collapsedProjects[project.id]);
            const sheetsHtml = renderSheetEntries(sheets);
            return `
              <section class="project-node drop-project ${projectCollapsed ? "collapsed" : ""}" data-project-id="${project.id}">
                <div class="project-row">
                  <button class="scope-toggle" data-action="toggle-project-group" data-project-id="${project.id}" title="${projectCollapsed ? "Expand project" : "Collapse project"}">
                    <span class="scope-caret">${projectCollapsed ? ">" : "v"}</span>
                    <span class="scope-icon project-icon">P</span>
                  </button>
                  <span class="scope-name" data-action="rename-project" data-workspace-id="${workspace.id}" data-project-id="${project.id}" title="Double-click to rename">${escapeHtml(project.name)}</span>
                  <span class="scope-count">${sheets.length}</span>
                  <div class="scope-actions">
                    <button class="mini-icon" data-action="new-sheet-project" data-project-id="${project.id}" title="Add sheet">+</button>
                    <button class="mini-icon ${
                      state.contextMenu &&
                      state.contextMenu.menuType === "project" &&
                      state.contextMenu.projectId === project.id
                        ? "active"
                        : ""
                    }" data-action="project-menu" data-workspace-id="${workspace.id}" data-project-id="${project.id}" title="Project actions">...</button>
                  </div>
                </div>
                ${projectCollapsed ? "" : `<div class="project-sheets">${sheetsHtml || `<div class="empty-project">Drop sheets here</div>`}</div>`}
              </section>
            `;
          })
          .join("");
        return `
          <section class="workspace-node ${workspaceCollapsed ? "collapsed" : ""}">
            <div class="workspace-row">
              <button class="scope-toggle" data-action="toggle-workspace-group" data-workspace-id="${workspace.id}" title="${workspaceCollapsed ? "Expand workspace" : "Collapse workspace"}">
                <span class="scope-caret">${workspaceCollapsed ? ">" : "v"}</span>
                <span class="scope-icon workspace-icon">W</span>
              </button>
              <span class="scope-name" data-action="rename-workspace" data-workspace-id="${workspace.id}" title="Double-click to rename">${escapeHtml(workspace.name)}</span>
              <span class="scope-count">${workspaceSheetCount}</span>
              <div class="scope-actions">
                <button class="mini-icon" data-action="new-project" data-workspace-id="${workspace.id}" title="Add project">+</button>
                <button class="mini-icon ${
                  state.contextMenu &&
                  state.contextMenu.menuType === "workspace" &&
                  state.contextMenu.workspaceId === workspace.id
                    ? "active"
                    : ""
                }" data-action="workspace-menu" data-workspace-id="${workspace.id}" title="Workspace actions">...</button>
              </div>
            </div>
            ${workspaceCollapsed ? "" : projects}
          </section>
        `;
      })
      .join("");
    return `${groupedHtml}${renderUngroupedSheets(ungroupedSheets)}`;
  }

  function renderPresenceUsers() {
    const seen = new Set();
    const users = (state.presence || []).filter((user) => {
      const key = user.user_id || user.email || user.name;
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    if (!users.length) {
      users.push(state.currentUser || { email: localDemoEmail, name: "You" });
    }
    return users
      .map((user) => `<span class="presence-pill">${escapeHtml(displayUserName(user))}</span>`)
      .join("");
  }

  function presenceColorForUser(user) {
    const key = String((user && (user.user_id || user.email || user.name)) || "");
    let hash = 0;
    for (const character of key) {
      hash = (hash * 31 + character.charCodeAt(0)) % 9973;
    }
    return referenceColors[Math.abs(hash) % referenceColors.length].color;
  }

  function activePresenceUsersForCell(rowId, columnId) {
    const currentUserId = state.currentUser && state.currentUser.user_id;
    const seen = new Set();
    return (state.presence || []).filter((user) => {
      if (currentUserId && user.user_id === currentUserId) return false;
      const activeCell = user.active_cell || {};
      if (activeCell.row_id !== rowId || activeCell.column_id !== columnId) return false;
      const key = user.connection_id || user.user_id || user.email || user.name;
      if (!key || seen.has(key)) return false;
      seen.add(key);
      return true;
    });
  }

  function renderCellPresence(users) {
    if (!users.length) return "";
    const firstName = displayUserName(users[0]);
    const label = users.length === 1 ? firstName : `${firstName} +${users.length - 1}`;
    const title = users
      .map((user) => {
        const reference = user.active_cell && user.active_cell.reference ? ` at ${user.active_cell.reference}` : "";
        return `${displayUserName(user)}${reference}`;
      })
      .join(", ");
    return `<span class="cell-presence" style="--presence-color:${presenceColorForUser(users[0])}" title="${escapeHtml(title)}">${escapeHtml(label)}</span>`;
  }

  function renderGrid() {
    if (!state.grid) {
      return `
        <div class="empty-state">
          <button class="primary" data-action="new-sheet">+ New sheet</button>
        </div>
      `;
    }

    const cellMap = getCellMap();
    const rows = visibleRows();
    const columns = visibleColumns();
    const currentSelection = selectedRange();
    const activeClipboardAction =
      state.clipboardAction && state.clipboardAction.sheetId === state.grid.sheet.id ? state.clipboardAction : null;
    const activeClipboardKeys = clipboardCellKeySet(activeClipboardAction);
    const virtualWindow = virtualRowWindow(rows);
    state.gridVirtualStart = virtualWindow.start;
    state.gridVirtualEnd = virtualWindow.end;
    const renderedRows = rows.slice(virtualWindow.start, virtualWindow.end);
    const headersHtml = columns
      .map((column, columnIndex) => {
        const isColumnSelected =
          currentSelection &&
          columnIndex >= currentSelection.columnStart &&
          columnIndex <= currentSelection.columnEnd;
        return `
          <th class="column-header ${isColumnSelected ? "selected-column" : ""}" style="width:${Number(column.width) || 180}px" data-column-id="${column.id}" data-column-index="${columnIndex}" data-column-position="${column.position}">
            <button class="column-selector" draggable="true" data-column-id="${column.id}" data-column-index="${columnIndex}" data-column-position="${column.position}" title="Click to select. Drag to reorder.">${columnLabel(columnIndex)}</button>
            <input class="column-input" value="${escapeHtml(column.name)}" data-original="${escapeHtml(column.name)}" data-column-id="${column.id}" data-column-type="${column.type}" />
            <span class="resize-handle" data-column-id="${column.id}" data-width="${Number(column.width) || 180}" title="Drag to resize. Double-click to auto-fit."></span>
          </th>
        `;
      })
      .join("");
    const rowsHtml = renderedRows
      .map((row, renderedRowIndex) => {
        const rowIndex = virtualWindow.start + renderedRowIndex;
        const cellsHtml = columns
          .map((column, columnIndex) => {
            const cell = cellMap.get(cellKey(row.id, column.id));
            const reference = cellReference(columnIndex, rowIndex);
            const isActive =
              state.activeCell &&
              state.activeCell.rowId === row.id &&
              state.activeCell.columnId === column.id;
            const isEditing = sameCell(state.editingCell, row.id, column.id);
            const referenceHighlight = referenceHighlightFor(reference);
            const isSelected = isCellSelected(rowIndex, columnIndex);
            const clipboardClass = activeClipboardKeys.has(selectedCellKey(row.id, column.id))
              ? activeClipboardAction.operation === "cut"
                ? "clipboard-cut-cell"
                : "clipboard-copy-cell"
              : "";
            const isMultiSelection =
              currentSelection &&
              (currentSelection.rowStart !== currentSelection.rowEnd ||
                currentSelection.columnStart !== currentSelection.columnEnd);
            const isSelectionCorner =
              isMultiSelection && rowIndex === currentSelection.rowEnd && columnIndex === currentSelection.columnEnd;
            const activePresenceUsers = activePresenceUsersForCell(row.id, column.id);
            const tdClass =
              `${isActive ? "active-cell" : ""} ${isSelected ? "selected-cell" : ""} ${isMultiSelection && isSelected ? "range-selected" : ""} ${isSelectionCorner ? "selection-corner" : ""} ${referenceHighlight ? "reference-cell" : ""} ${activePresenceUsers.length ? "presence-cell" : ""} ${clipboardClass}`.trim();
            const presenceStyle = activePresenceUsers.length
              ? `--presence-color:${presenceColorForUser(activePresenceUsers[0])};`
              : "";
            const tdStyle = `height:${Number(row.height) || 38}px;${referenceCellStyle(referenceHighlight)}${presenceStyle}`;
            const referenceOrderAttr = referenceHighlight ? ` data-reference-order="${referenceHighlight.order}"` : "";
            const referenceBadge = renderReferenceBadge(referenceHighlight);
            const presenceBadge = renderCellPresence(activePresenceUsers);
            const fillHandle = `<span class="fill-handle" data-row-index="${rowIndex}" data-column-index="${columnIndex}" data-value="${escapeHtml(rawValue(cell))}" data-selection-fill="${isSelectionCorner ? "true" : "false"}"></span>`;
            const editor = editorAttributes(column, cell, isEditing);
            const formatting = cellFormatting(cell);
            const usesWrappedEditor = Boolean(formatting.wrapText && editor.type === "text");
            const editorClass = `cell-input ${usesWrappedEditor ? "wrapped-cell-input" : ""} ${
              isEditing ? "editing-cell" : ""
            }`.trim();
            const baseEditorData =
              `style="${formatStyle(cell)}" data-original="${escapeHtml(rawValue(cell))}" data-raw="${escapeHtml(rawValue(cell))}" ` +
              `data-row-id="${row.id}" data-column-id="${column.id}" data-column-type="${column.type}" ` +
              `data-row-index="${rowIndex}" data-column-index="${columnIndex}" data-ref="${reference}"`;
            const editorData = `${baseEditorData} ${isEditing ? "" : "readonly"}`;
            const dropdownData = `${baseEditorData} data-action="edit-list"`;
            if (column.type === "checkbox") {
              return `
                <td class="${tdClass}" style="${tdStyle}" data-ref="${reference}" data-row-id="${row.id}" data-column-id="${column.id}" data-row-index="${rowIndex}" data-column-index="${columnIndex}"${referenceOrderAttr}>
                  ${referenceBadge}
                  ${presenceBadge}
                  <label class="checkbox-cell">
                    <input type="checkbox" ${cell && cell.value ? "checked" : ""} data-action="edit-checkbox" data-row-id="${row.id}" data-column-id="${column.id}" data-row-index="${rowIndex}" data-column-index="${columnIndex}" data-ref="${reference}" />
                  </label>
                  ${fillHandle}
                </td>
              `;
            }
            return `
              <td class="${tdClass}" style="${tdStyle}" data-ref="${reference}" data-row-id="${row.id}" data-column-id="${column.id}" data-row-index="${rowIndex}" data-column-index="${columnIndex}"${referenceOrderAttr}>
                ${referenceBadge}
                ${presenceBadge}
                ${
                  isDropdownCell(column, cell)
                    ? `<select class="${editorClass} dropdown-cell-input" ${dropdownData}>${dropdownOptionsHtml(
                        column,
                        rawValue(cell)
                      )}</select>`
                    : usesWrappedEditor
                    ? `<textarea class="${editorClass}" ${editorData}>${escapeHtml(
                        editorValue(column, cell, isEditing)
                      )}</textarea>`
                    : `<input class="${editorClass}" type="${editor.type}"${editor.extra} value="${escapeHtml(
                        editorValue(column, cell, isEditing)
                      )}" ${editorData} />`
                }
                ${fillHandle}
              </td>
            `;
          })
          .join("");
        const previousRow = rows[rowIndex - 1];
        const isRowSelected =
          currentSelection &&
          rowIndex >= currentSelection.rowStart &&
          rowIndex <= currentSelection.rowEnd;
        return `<tr style="height:${Number(row.height) || 38}px"><td class="row-num ${isRowSelected ? "selected-row" : ""}" draggable="true" title="Click to select. Drag to reorder." style="height:${Number(row.height) || 38}px" data-row-id="${row.id}" data-row-index="${rowIndex}" data-row-position="${row.position}" data-previous-row-id="${previousRow ? previousRow.id : ""}">${rowIndex + 1}<span class="row-resize-handle" data-row-id="${row.id}" data-height="${Number(row.height) || 38}"></span></td>${cellsHtml}</tr>`;
      })
      .join("");
    const spacerColspan = columns.length + 1;
    const topSpacer =
      virtualWindow.topHeight > 0
        ? `<tr class="virtual-spacer" style="height:${virtualWindow.topHeight}px"><td colspan="${spacerColspan}" style="height:${virtualWindow.topHeight}px"></td></tr>`
        : "";
    const bottomSpacer =
      virtualWindow.bottomHeight > 0
        ? `<tr class="virtual-spacer" style="height:${virtualWindow.bottomHeight}px"><td colspan="${spacerColspan}" style="height:${virtualWindow.bottomHeight}px"></td></tr>`
        : "";
    const isAllSelected =
      currentSelection &&
      rows.length &&
      columns.length &&
      currentSelection.rowStart === 0 &&
      currentSelection.columnStart === 0 &&
      currentSelection.rowEnd === rows.length - 1 &&
      currentSelection.columnEnd === columns.length - 1;

    return `
      <div class="grid-card">
        <div class="grid-meta">
          <span>${rows.length} rows</span>
          <span>${columns.length} columns</span>
          <span>${activeFilterCount()} filters</span>
          <span>${state.grid.latest_sync_job ? escapeHtml(state.grid.latest_sync_job.status) : "no sync jobs"}</span>
          ${renderSelectionStats()}
        </div>
        <div class="sync-slot">${renderSyncNotice()}</div>
        <div class="grid-body">
          <div class="table-wrap ${state.freezeFirstColumn ? "freeze-first-column" : ""}">
            <table>
              <thead><tr><th class="row-num ${isAllSelected ? "selected-all" : ""}" title="Select all">#</th>${headersHtml}</tr></thead>
              <tbody>${topSpacer}${rowsHtml}${bottomSpacer}</tbody>
            </table>
            ${columns
              .filter((column) => ["list", "single-select", "multi-select"].includes(column.type))
              .map(
                (column) => `
                  <datalist id="${listIdForColumn(column)}">
                    ${columnChoices(column)
                      .map((choice) => `<option value="${escapeHtml(choice)}"></option>`)
                      .join("")}
                  </datalist>
                `
              )
              .join("")}
          </div>
          ${renderVirtualVerticalScrollbar(rows)}
        </div>
      </div>
    `;
  }

  function contextMenuStyle() {
    if (!state.contextMenu) return "";
    const menu = state.contextMenu;
    const viewportWidth = Math.max(document.documentElement.clientWidth || 0, window.innerWidth || 0);
    const viewportHeight = Math.max(document.documentElement.clientHeight || 0, window.innerHeight || 0);
    const itemCounts = { row: 6, cell: 22, column: 26, sheet: 8, workspace: 7, project: 7 };
    const requestedWidth = ["row", "sheet", "workspace", "project"].includes(menu.menuType) ? 230 : 260;
    const menuWidth = Math.max(150, Math.min(requestedWidth, viewportWidth - 16));
    const estimatedHeight = 14 + (itemCounts[menu.menuType] || 12) * 32 + (menu.menuType === "row" ? 0 : 54);
    const maxHeight = Math.max(140, viewportHeight - 16);
    const menuHeight = Math.min(maxHeight, estimatedHeight);
    const left = Math.max(8, Math.min(menu.x, viewportWidth - menuWidth - 8));
    const top = Math.max(8, Math.min(menu.y, viewportHeight - menuHeight - 8));
    return `left:${Math.round(left)}px;top:${Math.round(top)}px;width:${menuWidth}px;max-height:${Math.round(maxHeight)}px`;
  }

  function contextMenuButton(label, shortcut = "") {
    return `${escapeHtml(label)}${shortcut ? `<span class="context-shortcut">${escapeHtml(shortcut)}</span>` : ""}`;
  }

  function renderAccessDialog() {
    const dialog = state.accessDialog;
    if (!dialog) return "";
    if (!dialog.scopeType || !dialog.scopeId) return "";
    const userOptions = accessUserOptionsHtml(dialog.users || []);
    const userSuggestions = accessUserSuggestionsHtml(dialog.users || []);
    const grants = dialog.grants || [];
    const inheritedGrants = dialog.inheritedGrants || [];
    const shareLink = accessShareLink(dialog.scopeType, dialog.scopeId);
    const grantScopeLabel = (grant) =>
      grant.scope_type === dialog.scopeType && grant.scope_id === dialog.scopeId
        ? "Specific"
        : `${String(grant.scope_type || "scope").charAt(0).toUpperCase()}${String(grant.scope_type || "scope").slice(1)}`;
    return `
      <div class="action-dialog-backdrop" data-action="access-dialog-close">
        <section class="action-dialog access-dialog" role="dialog" aria-modal="true">
          <div class="action-dialog-title">${escapeHtml(accessScopeTitle(dialog.scopeType, dialog.scopeName))}</div>
          <p class="action-dialog-message">
            Add Databricks/AAD users from SMARTPAGE_USERS and choose what they can do. Specific access is added here; inherited access comes from parent workspace or project.
          </p>
          ${
            dialog.loading
              ? `<div class="access-loading">Loading access settings...</div>`
              : `
                <div class="access-effective">
                  <span>Your access</span>
                  <strong>${escapeHtml(dialog.isSuperuser ? "Superuser - all rights" : accessLevelLabel(dialog.effectiveLevel))}</strong>
                </div>
                <div class="access-share-panel">
                  <div class="access-list-heading">Share link</div>
                  <div class="access-link-row">
                    <input class="action-dialog-input" data-action="access-share-link" value="${escapeHtml(shareLink)}" readonly />
                    <button type="button" class="button" data-action="access-link-copy">Copy link</button>
                  </div>
                  <div class="access-share-grid">
                    <label class="action-dialog-field access-picker-field access-share-people-field ${
                      dialog.activePicker === "share" ? "access-picker-open" : ""
                    }" data-access-picker="share">
                      <span>People</span>
                      <textarea class="action-dialog-input access-share-recipients" data-action="access-share-recipients" placeholder="Start typing a name or email; use comma, semicolon, or new line for more">${escapeHtml(dialog.shareRecipients || "")}</textarea>
                      <div class="access-suggestions access-share-suggestions" id="access-share-user-suggestions">${accessUserSuggestionsHtml(dialog.users || [], "access-share-user-select")}</div>
                    </label>
                    <label class="action-dialog-field">
                      <span>Access level</span>
                      <select class="action-dialog-input" data-action="access-share-level">
                        ${accessLevels
                          .map(
                            ([value, label]) =>
                              `<option value="${value}" ${(dialog.shareLevel || "view") === value ? "selected" : ""}>${escapeHtml(label)}</option>`
                          )
                          .join("")}
                      </select>
                    </label>
                  </div>
                  <label class="access-share-toggle">
                    <input type="checkbox" data-action="access-share-send-email" ${dialog.shareSendEmail === false ? "" : "checked"} />
                    <span>Send email invitation</span>
                  </label>
                  <label class="action-dialog-field">
                    <span>Message</span>
                    <textarea class="action-dialog-input access-share-message" data-action="access-share-message" placeholder="Optional note for the invitation">${escapeHtml(dialog.shareMessage || "")}</textarea>
                  </label>
                  <button type="button" class="primary access-share-button" data-action="access-share-send">Share</button>
                  ${dialog.shareStatus ? `<div class="access-share-status">${escapeHtml(dialog.shareStatus)}</div>` : ""}
                </div>
                <div class="access-grant-row">
                  <label class="action-dialog-field access-picker-field ${
                    dialog.activePicker === "grant" ? "access-picker-open" : ""
                  }" data-access-picker="grant">
                    <span>Databricks/AAD user</span>
                    <input class="action-dialog-input" data-action="access-email" list="access-user-options" placeholder="Start typing a name or email" autocomplete="off" />
                    <datalist id="access-user-options">${userOptions}</datalist>
                    <div class="access-suggestions" id="access-user-suggestions">${userSuggestions}</div>
                  </label>
                  <label class="action-dialog-field">
                    <span>Access level</span>
                    <select class="action-dialog-input" data-action="access-level">
                      ${accessLevels
                        .map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`)
                        .join("")}
                    </select>
                  </label>
                  <button type="button" class="primary access-save" data-action="access-grant-save">Add / update</button>
                </div>
                <div class="access-list">
                  <div class="access-list-heading">Specific access</div>
                  ${
                    grants.length
                      ? grants
                          .map(
                            (grant) => `
                              <div class="access-grant">
                                <div>
                                  <strong>${escapeHtml(grant.user_name || grant.user_email)}</strong>
                                  <span>${escapeHtml(grant.user_email)}</span>
                                </div>
                                <span class="access-level-pill">${escapeHtml(accessLevelLabel(grant.level))}</span>
                                <button type="button" class="mini-icon danger" data-action="access-grant-delete" data-grant-id="${grant.id}" title="Remove access">Remove</button>
                              </div>
                            `
                          )
                          .join("")
                      : `<div class="access-empty">No explicit users added yet.</div>`
                  }
                </div>
                <div class="access-list">
                  <div class="access-list-heading">Inherited access</div>
                  ${
                    inheritedGrants.length
                      ? inheritedGrants
                          .map(
                            (grant) => `
                              <div class="access-grant inherited">
                                <div>
                                  <strong>${escapeHtml(grant.user_name || grant.user_email)}</strong>
                                  <span>${escapeHtml(grant.user_email)} - inherited from ${escapeHtml(grantScopeLabel(grant))}</span>
                                </div>
                                <span class="access-level-pill inherited">${escapeHtml(accessLevelLabel(grant.level))}</span>
                              </div>
                            `
                          )
                          .join("")
                      : `<div class="access-empty">No inherited users for this scope.</div>`
                  }
                </div>
              `
          }
          ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
          <div class="action-dialog-actions">
            <button type="button" class="button" data-action="access-dialog-close">Close</button>
          </div>
        </section>
      </div>
    `;
  }

  function columnTypeLabel(type) {
    return (
      {
        list: "Dropdown list",
        datetime: "Date & time",
        float: "Decimal"
      }[type] || type
    );
  }

  function renderContextMenu() {
    if (!state.contextMenu) return "";
    const types = ["text", "number", "float", "list", "date", "datetime", "email", "currency"];
    const isChoiceColumn = isChoiceColumnType(state.contextMenu.type);
    const dropdownChoiceCount = columnChoices({ options: state.contextMenu.options || {} }).length;
    const dropdownActionLabel = isChoiceColumn ? "Edit dropdown values..." : "Set dropdown values...";
    const dropdownActionHint = isChoiceColumn
      ? `${dropdownChoiceCount} ${dropdownChoiceCount === 1 ? "value" : "values"}`
      : "Make dropdown";
    const menuStyle = contextMenuStyle();
    if (state.contextMenu.menuType === "sheet") {
      const isSelected = state.selectedSheetId === state.contextMenu.sheetId;
      return `
        <div class="context-menu scope-context-menu" style="${menuStyle}">
          <div class="context-label">Sheet</div>
          <div class="context-heading" title="${escapeHtml(state.contextMenu.name || "Sheet")}">${escapeHtml(state.contextMenu.name || "Sheet")}</div>
          <button data-action="select-sheet-menu" ${isSelected ? "disabled" : ""}>Open sheet</button>
          <button data-action="share-sheet-menu">Share sheet...</button>
          <button data-action="manage-forms-sheet-menu">Forms...</button>
          <button data-action="rename-sheet-menu">Rename sheet</button>
          <button data-action="duplicate-sheet-menu">Duplicate sheet</button>
          <button data-action="open-access-sheet-menu">Manage access</button>
          <button class="danger" data-action="delete-sheet-menu">Delete sheet</button>
        </div>
      `;
    }
    if (state.contextMenu.menuType === "workspace") {
      return `
        <div class="context-menu scope-context-menu" style="${menuStyle}">
          <div class="context-label">Workspace</div>
          <div class="context-heading" title="${escapeHtml(state.contextMenu.name || "Workspace")}">${escapeHtml(state.contextMenu.name || "Workspace")}</div>
          <button data-action="new-project-workspace-menu">New project</button>
          <button data-action="share-workspace-menu">Share workspace...</button>
          <button data-action="open-access-workspace-menu">Manage access</button>
          <button data-action="rename-workspace-menu">Rename workspace</button>
          <button class="danger" data-action="delete-workspace-menu">Delete workspace</button>
        </div>
      `;
    }
    if (state.contextMenu.menuType === "project") {
      return `
        <div class="context-menu scope-context-menu" style="${menuStyle}">
          <div class="context-label">Project</div>
          <div class="context-heading" title="${escapeHtml(state.contextMenu.name || "Project")}">${escapeHtml(state.contextMenu.name || "Project")}</div>
          <button data-action="new-sheet-project-menu">New sheet</button>
          <button data-action="share-project-menu">Share project...</button>
          <button data-action="open-access-project-menu">Manage access</button>
          <button data-action="rename-project-menu">Rename project</button>
          <button class="danger" data-action="delete-project-menu">Delete project</button>
        </div>
      `;
    }
    if (state.contextMenu.menuType === "cell") {
      return `
        <div class="context-menu" style="${menuStyle}">
          <button data-action="undo" ${!state.undoStack.length || state.busy ? "disabled" : ""}>${contextMenuButton("Undo", "Ctrl/Cmd+Z")}</button>
          <button data-action="redo" ${!state.redoStack.length || state.busy ? "disabled" : ""}>${contextMenuButton("Redo", "Ctrl/Cmd+Y")}</button>
          <button data-action="copy-cell-ref">${contextMenuButton(`Copy reference ${state.contextMenu.reference}`)}</button>
          <button data-action="copy-cell-value">${contextMenuButton("Copy value", "Ctrl/Cmd+C")}</button>
          <button data-action="cut-cell-value">${contextMenuButton("Cut value", "Ctrl/Cmd+X")}</button>
          <button data-action="paste-cell-value">${contextMenuButton("Paste", "Ctrl/Cmd+V")}</button>
          <button data-action="fill-cell-down">${contextMenuButton("Fill down", "Ctrl/Cmd+D")}</button>
          <button data-action="fill-cell-right">${contextMenuButton("Fill right", "Ctrl/Cmd+R")}</button>
          <button data-action="clear-cell">${contextMenuButton("Clear cell", "Del")}</button>
          <button data-action="format-cell-bold">${contextMenuButton("Bold", "Ctrl/Cmd+B")}</button>
          <button data-action="format-cell-italic">${contextMenuButton("Italic", "Ctrl/Cmd+I")}</button>
          <button data-action="format-cell-underline">${contextMenuButton("Underline", "Ctrl/Cmd+U")}</button>
          <button data-action="format-cell-wrap">${contextMenuButton("Wrap text")}</button>
          <button data-action="clear-cell-formatting">${contextMenuButton("Clear formatting")}</button>
          <div class="context-label">Column type</div>
          ${types
            .map(
              (type) => `
                <button class="${type === state.contextMenu.type ? "active" : ""}" data-action="set-column-type" data-column-id="${state.contextMenu.columnId}" data-type="${type}">
                  ${escapeHtml(columnTypeLabel(type))}
                </button>
              `
            )
            .join("")}
          <button data-action="edit-column-choices" data-column-id="${state.contextMenu.columnId}">${contextMenuButton(dropdownActionLabel, dropdownActionHint)}</button>
        </div>
      `;
    }
    if (state.contextMenu.menuType === "row") {
      const selectedRowCount = selectedRowIdsForContext(state.contextMenu).length;
      const deleteRowLabel = selectedRowCount > 1 ? `Delete ${selectedRowCount} rows` : "Delete row";
      const hideRowLabel = selectedRowCount > 1 ? `Hide ${selectedRowCount} rows` : "Hide row";
      return `
        <div class="context-menu" style="${menuStyle}">
          <button data-action="insert-row-above">${contextMenuButton("Insert row above")}</button>
          <button data-action="insert-row-below">${contextMenuButton("Insert row below")}</button>
          <button data-action="duplicate-row">Duplicate row</button>
          <button data-action="hide-row">${contextMenuButton(hideRowLabel)}</button>
          <button data-action="clear-row">${contextMenuButton("Clear row", "Del")}</button>
          <button data-action="delete-row">${contextMenuButton(deleteRowLabel)}</button>
        </div>
      `;
    }
    const selectedColumnCount = selectedColumnIdsForContext(state.contextMenu).length;
    const deleteColumnLabel = selectedColumnCount > 1 ? `Delete ${selectedColumnCount} columns` : "Delete column";
    const hideColumnLabel = selectedColumnCount > 1 ? `Hide ${selectedColumnCount} columns` : "Hide column";
    const currentColumnFilterCount = columnFilterRules(state.contextMenu.columnId).length;
    return `
      <div class="context-menu" style="${menuStyle}">
        <button data-action="insert-column-left" data-column-position="${state.contextMenu.columnPosition}">${contextMenuButton("Insert column left")}</button>
        <button data-action="insert-column-right" data-column-position="${state.contextMenu.columnPosition}">${contextMenuButton("Insert column right")}</button>
        <button data-action="duplicate-column" data-column-id="${state.contextMenu.columnId}">Duplicate column</button>
        <button data-action="clear-column-values" data-column-id="${state.contextMenu.columnId}">${contextMenuButton("Clear column", "Del")}</button>
        <div class="context-label">Column</div>
        <button class="${state.sortColumnId === state.contextMenu.columnId && state.sortDirection === "asc" ? "active" : ""}" data-action="sort-column" data-column-id="${state.contextMenu.columnId}" data-direction="asc">${contextMenuButton("Sort A to Z")}</button>
        <button class="${state.sortColumnId === state.contextMenu.columnId && state.sortDirection === "desc" ? "active" : ""}" data-action="sort-column" data-column-id="${state.contextMenu.columnId}" data-direction="desc">${contextMenuButton("Sort Z to A")}</button>
        <button data-action="clear-column-sort" data-column-id="${state.contextMenu.columnId}" ${state.sortColumnId === state.contextMenu.columnId ? "" : "disabled"}>Clear sort</button>
        <button data-action="filter-column" data-column-id="${state.contextMenu.columnId}" data-column-name="${escapeHtml(state.contextMenu.name || "Column")}">${contextMenuButton("Filter...", currentColumnFilterCount ? `${currentColumnFilterCount} active` : "")}</button>
        <button data-action="clear-column-filter" data-column-id="${state.contextMenu.columnId}" ${currentColumnFilterCount ? "" : "disabled"}>Clear column filter</button>
        <button data-action="hide-column" data-column-id="${state.contextMenu.columnId}">${contextMenuButton(hideColumnLabel)}</button>
        <button data-action="delete-column" data-column-id="${state.contextMenu.columnId}">${contextMenuButton(deleteColumnLabel)}</button>
        <div class="context-label">Column type</div>
        ${types
          .map(
            (type) => `
              <button class="${type === state.contextMenu.type ? "active" : ""}" data-action="set-column-type" data-column-id="${state.contextMenu.columnId}" data-type="${type}">
                ${escapeHtml(columnTypeLabel(type))}
              </button>
            `
          )
          .join("")}
        <button data-action="edit-column-choices" data-column-id="${state.contextMenu.columnId}">${contextMenuButton(dropdownActionLabel, dropdownActionHint)}</button>
      </div>
    `;
  }

  function renderActionDialog() {
    const dialog = state.actionDialog;
    if (!dialog) return "";
    if (dialog.kind === "filters") {
      const columns = visibleColumns();
      const rules = Array.isArray(dialog.rules) && dialog.rules.length ? dialog.rules : [defaultFilterRule()];
      const columnOptions = (selectedColumnId) =>
        columns
          .map(
            (column) =>
              `<option value="${column.id}" ${column.id === selectedColumnId ? "selected" : ""}>${escapeHtml(column.name)}</option>`
          )
          .join("");
      const operatorOptions = (selectedOperator) =>
        filterOperators
          .map(
            ([value, label]) =>
              `<option value="${value}" ${value === selectedOperator ? "selected" : ""}>${escapeHtml(label)}</option>`
          )
          .join("");
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <form class="action-dialog filter-dialog" data-dialog-form>
            <div class="action-dialog-title">${escapeHtml(dialog.title || "Filter rows")}</div>
            <div class="filter-dialog-toolbar">
              <label class="filter-dialog-field">
                <span>Match</span>
                <select class="filter-dialog-select" data-action="filter-dialog-logic">
                  <option value="and" ${dialog.logic === "or" ? "" : "selected"}>All conditions</option>
                  <option value="or" ${dialog.logic === "or" ? "selected" : ""}>Any condition</option>
                </select>
              </label>
              <label class="filter-negate">
                <input type="checkbox" data-action="filter-dialog-negated" ${dialog.negated ? "checked" : ""} />
                <span>NOT</span>
              </label>
            </div>
            <div class="filter-rules">
              ${rules
                .map((rule, index) => {
                  const operator = filterOperatorSet.has(rule.operator) ? rule.operator : "contains";
                  const selectedValueKeys = new Set(splitFilterValues(rule.value).map((value) => value.toLowerCase()));
                  const columnValues = operator === "contains" ? uniqueColumnValues(rule.column_id) : [];
                  const selectSize = Math.min(8, Math.max(3, columnValues.length || 3));
                  return `
                    <div class="filter-rule-row" data-filter-rule>
                      <select class="filter-dialog-select" data-action="filter-rule-column" data-filter-rule-index="${index}">
                        ${columnOptions(rule.column_id)}
                      </select>
                      <select class="filter-dialog-select operator-select" data-action="filter-rule-operator" data-filter-rule-index="${index}">
                        ${operatorOptions(operator)}
                      </select>
                      <div class="filter-value-cell">
                        <input class="filter-dialog-input" value="${escapeHtml(rule.value || "")}" data-action="filter-rule-value" data-filter-rule-index="${index}" placeholder="${operator === "contains" ? "Type values, comma separated" : "Value"}" autocomplete="off" />
                        ${
                          operator === "contains"
                            ? `
                              <select class="filter-dialog-select filter-value-select" multiple size="${selectSize}" data-action="filter-rule-values" data-filter-rule-index="${index}" aria-label="Unique values">
                                ${columnValues
                                  .map(
                                    (value) =>
                                      `<option value="${escapeHtml(value)}" ${selectedValueKeys.has(value.toLowerCase()) ? "selected" : ""}>${escapeHtml(value)}</option>`
                                  )
                                  .join("")}
                              </select>
                              <div class="filter-value-help">Select one or more unique values, or type comma-separated values.</div>
                            `
                            : ""
                        }
                      </div>
                      <button type="button" class="mini-icon filter-remove" data-action="remove-filter-rule" data-filter-rule-index="${index}" title="Remove condition">x</button>
                    </div>
                  `;
                })
                .join("")}
            </div>
            <button type="button" class="button filter-add" data-action="add-filter-rule">Add condition</button>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            <div class="action-dialog-actions">
              <button type="button" class="button" data-action="dialog-cancel">Cancel</button>
              <button type="submit" class="primary">Apply filters</button>
            </div>
          </form>
        </div>
      `;
    }
    if (dialog.kind === "dropdown-choices") {
      const choices = Array.isArray(dialog.choices) && dialog.choices.length ? dialog.choices : [""];
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <form class="action-dialog dropdown-dialog" data-dialog-form>
            <div>
              <div class="action-dialog-title">${escapeHtml(dialog.title || "Dropdown values")}</div>
              <p class="action-dialog-message">Edit the saved list for ${escapeHtml(
                dialog.columnName || "this column"
              )}. Press Enter for separate lines, or paste comma-separated values below.</p>
            </div>
            <div class="dropdown-choice-list">
              ${choices
                .map(
                  (choice, index) => `
                    <div class="dropdown-choice-row">
                      <input class="action-dialog-input" data-dropdown-choice-input value="${escapeHtml(choice)}" placeholder="Dropdown value" autocomplete="off" />
                      <button type="button" class="icon" data-action="remove-dropdown-choice" data-choice-index="${index}" title="Remove value">x</button>
                    </div>
                  `
                )
                .join("")}
            </div>
            <button type="button" class="button dropdown-add" data-action="add-dropdown-choice">Add value</button>
            <label class="action-dialog-field">
              <span>Add many values</span>
              <textarea class="action-dialog-input action-dialog-textarea dropdown-bulk-input" data-dropdown-choice-bulk placeholder="Paste values separated by commas or new lines"></textarea>
            </label>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            <div class="action-dialog-actions">
              <button type="button" class="button" data-action="dialog-cancel">Cancel</button>
              <button type="submit" class="primary" ${state.busy ? "disabled" : ""}>${escapeHtml(dialog.submitLabel || "Apply to column")}</button>
            </div>
          </form>
        </div>
      `;
    }
    if (dialog.kind === "form-manager") {
      const forms = state.forms || [];
      const rows = dialog.loading
        ? `<div class="automation-manager-empty">Loading saved forms...</div>`
        : forms.length
          ? forms
              .map(
                (form) => `
                  <article class="form-manager-item">
                    <div class="form-manager-main">
                      <div class="form-manager-title-row">
                        <strong>${escapeHtml(form.name)}</strong>
                        <span class="form-publish-pill ${form.is_published ? "published" : "draft"}">${form.is_published ? "Published" : "Draft"}</span>
                      </div>
                      <span>${form.fields.filter((field) => !field.hidden).length} fields - ${form.submission_count || 0} submissions - ${form.history_edit_enabled ? `${Number(form.history_edit_window_days || 30)}-day editing` : "history editing off"}</span>
                    </div>
                    <div class="form-manager-actions">
                      <button type="button" class="button" data-action="form-edit" data-form-id="${form.id}">Edit</button>
                      <button type="button" class="button" data-action="form-copy-link" data-form-id="${form.id}" ${form.is_published ? "" : "disabled"}>Copy link</button>
                      <button type="button" class="button" data-action="form-open" data-form-id="${form.id}" ${form.is_published ? "" : "disabled"}>Open</button>
                      <button type="button" class="mini-icon danger" data-action="form-delete" data-form-id="${form.id}">Delete</button>
                    </div>
                  </article>
                `
              )
              .join("")
          : `<div class="automation-manager-empty">No forms have been created for this sheet.</div>`;
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <section class="action-dialog form-manager-dialog" role="dialog" aria-modal="true">
            <div class="automation-manager-header">
              <div>
                <div class="action-dialog-title">${escapeHtml(dialog.title || "Manage forms")}</div>
                <p class="action-dialog-message">${escapeHtml(state.grid?.sheet?.name || "Current sheet")}</p>
              </div>
              <button type="button" class="primary" data-action="form-create">Create form</button>
            </div>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            ${dialog.status ? `<div class="form-manager-status">${escapeHtml(dialog.status)}</div>` : ""}
            <div class="form-manager-list">${rows}</div>
            <div class="action-dialog-actions"><button type="button" class="button" data-action="dialog-cancel">Close</button></div>
          </section>
        </div>
      `;
    }
    if (dialog.kind === "form-builder") {
      const form = dialog.form || {};
      const fields = form.fields || [];
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <form class="action-dialog form-builder-dialog" data-dialog-form>
            <div class="form-builder-header">
              <div>
                <div class="form-builder-kicker">SMARTPAGE FORMS</div>
                <div class="action-dialog-title">${escapeHtml(form.name || dialog.title || "Form builder")}</div>
                <p class="action-dialog-message">Each response adds a row to <strong>${escapeHtml(state.grid?.sheet?.name || "this sheet")}</strong>.</p>
              </div>
              <label class="form-publish-toggle"><input type="checkbox" data-form-control="published" ${form.is_published ? "checked" : ""} /><span><b>${form.is_published ? "Published" : "Draft"}</b><small>${form.is_published ? "Accepting responses" : "Only editors can configure it"}</small></span></label>
            </div>
            <div class="form-builder-intro">
              <label class="action-dialog-field"><span>Form name</span><input class="action-dialog-input" data-form-control="name" value="${escapeHtml(form.name || "")}" /></label>
              <label class="action-dialog-field form-builder-description"><span>Welcome message</span><textarea class="action-dialog-input action-dialog-textarea" data-form-control="description" placeholder="Tell people what this form is for">${escapeHtml(form.description || "")}</textarea></label>
              <label class="action-dialog-field"><span>Button text</span><input class="action-dialog-input" data-form-control="submit-label" value="${escapeHtml(form.submit_button_label || "Submit")}" /></label>
              <label class="action-dialog-field"><span>After submission</span><input class="action-dialog-input" data-form-control="confirmation" value="${escapeHtml(form.confirmation_message || "Your response was submitted.")}" /></label>
            </div>
            <section class="form-history-settings ${form.history_edit_enabled === false ? "disabled" : ""}">
              <label class="form-history-toggle">
                <input type="checkbox" data-form-control="history-enabled" ${form.history_edit_enabled === false ? "" : "checked"} />
                <span><strong>Allow historical editing</strong><small>Respondents can reopen and correct responses they submitted.</small></span>
              </label>
              <label class="form-history-window">
                <span>Editable for</span>
                <span class="form-history-window-input"><input class="action-dialog-input" type="number" min="1" max="3650" step="1" data-form-control="history-days" value="${Number(form.history_edit_window_days || 30)}" ${form.history_edit_enabled === false ? "disabled" : ""} /><b>days</b></span>
              </label>
            </section>
            <div class="form-builder-section-heading">
              <div><strong>Questions</strong><span>Choose what people see and where each answer is stored.</span></div>
              <div class="form-builder-heading-actions">
                <span class="form-builder-field-count">${fields.filter((field) => !field.hidden).length} shown</span>
                <button type="button" class="button" data-action="form-field-add">Add question</button>
              </div>
            </div>
            <div class="form-builder-fields">
              ${fields.map((field, index) => renderFormBuilderField(field, index, fields.length)).join("")}
            </div>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            ${dialog.status ? `<div class="form-manager-status">${escapeHtml(dialog.status)}</div>` : ""}
            <div class="action-dialog-actions form-builder-actions">
              <button type="button" class="button" data-action="dialog-cancel">Close</button>
              <button type="button" class="button" data-action="form-copy-link" data-form-id="${form.id}" ${form.is_published ? "" : "disabled"}>Copy link</button>
              <button type="button" class="button" data-action="form-open" data-form-id="${form.id}" ${form.is_published ? "" : "disabled"}>Open form</button>
              <button type="submit" class="primary" ${state.busy ? "disabled" : ""}>Save form</button>
            </div>
          </form>
        </div>
      `;
    }
    if (dialog.kind === "automation-flow") {
      const automation = dialog.automation || {};
      const selectedTrigger = automation.trigger_event || "cell_changed";
      const triggerOptions = [
        ["cell_changed", "Live: cell changes"],
        ["row_added", "Live: row is added"],
        ["sync_completed", "Live: sync completes"],
        ["sync_failed", "Live: sync fails"],
        ["scheduled", "Scheduled"]
      ]
        .map(
          ([value, label]) =>
            `<option value="${value}" ${value === selectedTrigger ? "selected" : ""}>${escapeHtml(label)}</option>`
        )
        .join("");
      const intervalOptions = [
        [5, "Every 5 minutes"],
        [10, "Every 10 minutes"],
        [15, "Every 15 minutes"],
        [30, "Every 30 minutes"],
        [60, "Hourly"],
        [240, "Every 4 hours"],
        [1440, "Daily"]
      ]
        .map(
          ([value, label]) =>
            `<option value="${value}" ${Number(automation.schedule_interval_minutes || 60) === value ? "selected" : ""}>${escapeHtml(label)}</option>`
        )
        .join("");
      const conditionOperatorOptions = (selectedOperator) => [
        ["any", "Any row"],
        ["equals", "Equals"],
        ["not_equals", "Not equals"],
        ["contains", "Contains"],
        ["is_empty", "Is empty"],
        ["is_not_empty", "Is not empty"]
      ]
        .map(
          ([value, label]) =>
            `<option value="${value}" ${value === (selectedOperator || "any") ? "selected" : ""}>${escapeHtml(label)}</option>`
        )
        .join("");
      const actionType = automation.action_type || "email";
      const actionConfig = automationActionConfig(automation);
      const conditions = automationConditionsFor(automation);
      const conditionLogic = automationConditionLogic(automation);
      const conditionRows = conditions
        .map(
          (condition, index) => `
            <div class="automation-condition-row" data-automation-condition-row>
              <select class="select" data-action="automation-flow-condition-column">
                ${automationColumnOptions(condition.column_id || "", "Select column")}
              </select>
              <select class="select" data-action="automation-flow-condition-operator">
                ${conditionOperatorOptions(condition.operator || "any")}
              </select>
              <input class="action-dialog-input" data-action="automation-flow-condition-value" value="${escapeHtml(
                condition.value || ""
              )}" placeholder="Value" autocomplete="off" />
              <button type="button" class="mini-icon" data-action="remove-automation-condition" data-condition-index="${index}" title="Remove condition">x</button>
            </div>
          `
        )
        .join("");
      const actionTypes = ["email", "copy_row", "move_row", "copy_value", "paste_value"];
      const actionCards = actionTypes
        .map(
          (type) => `
            <label class="automation-action-card ${actionType === type ? "active" : ""}">
              <input type="radio" name="automation-action-type" value="${type}" data-action="automation-flow-action-type" ${actionType === type ? "checked" : ""} />
              <span class="automation-card-icon">${escapeHtml(automationActionIcon(type))}</span>
              <span>
                <strong>${escapeHtml(automationActionLabel(type))}</strong>
                <small>${escapeHtml(automationActionDescription(type))}</small>
              </span>
            </label>
          `
        )
        .join("");
      const elseOptions = ["none", ...actionTypes]
        .map((type) => {
          const label = type === "none" ? "Do nothing" : automationActionLabel(type);
          return `<option value="${type}" ${(actionConfig.else_action_type || "none") === type ? "selected" : ""}>${escapeHtml(label)}</option>`;
        })
        .join("");
      const actionFields =
        actionType === "email"
          ? `
            <div class="automation-step-grid action-grid">
              <label class="action-dialog-field">
                <span>Email recipients</span>
                <input class="action-dialog-input" data-action="automation-flow-recipients" value="${escapeHtml(
                  automation.recipients || ""
                )}" placeholder="name@company.com; team@company.com" autocomplete="off" />
              </label>
              <label class="action-dialog-field">
                <span>Subject</span>
                <input class="action-dialog-input" data-action="automation-flow-subject" value="${escapeHtml(
                  automation.subject || "SmartPage notification: {sheet}"
                )}" autocomplete="off" />
              </label>
              <label class="action-dialog-field action-message-field">
                <span>Message</span>
                <textarea class="action-dialog-input action-dialog-textarea" data-action="automation-flow-message">${escapeHtml(
                  automation.message || "{user} triggered {event} on {sheet}.\n\n{changes}"
                )}</textarea>
              </label>
            </div>
          `
          : `
            <div class="automation-step-grid action-grid">
              ${
                actionType === "copy_value"
                  ? `
                    <label class="action-dialog-field">
                      <span>Copy from column</span>
                      <select class="select" data-action="automation-flow-source-column">
                        ${automationColumnOptions(actionConfig.source_column_id || "", "Source column")}
                      </select>
                    </label>
                  `
                  : ""
              }
              ${
                actionType === "copy_value" || actionType === "paste_value"
                  ? `
                    <label class="action-dialog-field">
                      <span>Paste into column</span>
                      <select class="select" data-action="automation-flow-target-column">
                        ${automationColumnOptions(actionConfig.target_column_id || "", "Target column")}
                      </select>
                    </label>
                  `
                  : ""
              }
              ${
                actionType === "paste_value"
                  ? `
                    <label class="action-dialog-field">
                      <span>Value to paste</span>
                      <input class="action-dialog-input" data-action="automation-flow-paste-value" value="${escapeHtml(
                        actionConfig.paste_value || ""
                      )}" autocomplete="off" />
                    </label>
                  `
                  : ""
              }
              <div class="automation-action-note">${escapeHtml(automationActionDescription(actionType))}</div>
            </div>
            <input type="hidden" data-action="automation-flow-recipients" value="${escapeHtml(automation.recipients || currentUserEmail())}" />
            <input type="hidden" data-action="automation-flow-subject" value="${escapeHtml(automation.subject || "SmartPage notification: {sheet}")}" />
            <textarea hidden data-action="automation-flow-message">${escapeHtml(automation.message || "{user} triggered {event} on {sheet}.\n\n{changes}")}</textarea>
          `;
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <form class="action-dialog automation-flow-dialog" data-dialog-form>
            <div class="automation-flow-header">
              <div class="action-dialog-title">${escapeHtml(dialog.title || "Create automation")}</div>
              <span>${escapeHtml(state.grid?.sheet?.name || "Current sheet")}</span>
            </div>
            <label class="action-dialog-field">
              <span>Automation name</span>
              <input class="action-dialog-input" data-dialog-input data-action="automation-flow-name" value="${escapeHtml(
                automation.name || "Notify by email"
              )}" autocomplete="off" />
            </label>
            <div class="automation-flow">
              <section class="automation-step">
                <div class="automation-step-number">W</div>
                <div class="automation-step-body">
                  <h3>When this happens</h3>
                  <div class="automation-step-grid">
                    <label class="action-dialog-field">
                      <span>When</span>
                      <select class="select" data-action="automation-flow-trigger">${triggerOptions}</select>
                    </label>
                    <label class="action-dialog-field">
                      <span>Column</span>
                      <select class="select" data-action="automation-flow-trigger-column">
                        ${automationColumnOptions(automation.trigger_column_id || "", "Any changed column")}
                      </select>
                    </label>
                    <label class="action-dialog-field">
                      <span>Schedule</span>
                      <select class="select" data-action="automation-flow-interval">${intervalOptions}</select>
                    </label>
                  </div>
                </div>
              </section>
              <section class="automation-step">
                <div class="automation-step-number">IF</div>
                <div class="automation-step-body">
                  <div class="automation-step-heading">
                    <h3>Condition</h3>
                    <label class="action-dialog-field">
                      <span>Match</span>
                      <select class="select" data-action="automation-flow-condition-logic">
                        <option value="and" ${conditionLogic === "or" ? "" : "selected"}>All conditions (AND)</option>
                        <option value="or" ${conditionLogic === "or" ? "selected" : ""}>Any condition (OR)</option>
                      </select>
                    </label>
                  </div>
                  <div class="automation-condition-list">${conditionRows}</div>
                  <button type="button" class="button automation-add-condition" data-action="add-automation-condition">Add condition</button>
                </div>
              </section>
              <section class="automation-step">
                <div class="automation-step-number">T</div>
                <div class="automation-step-body">
                  <h3>Then do this</h3>
                  <div class="automation-action-cards">${actionCards}</div>
                  ${actionFields}
                </div>
              </section>
              <section class="automation-step automation-else-step">
                <div class="automation-step-number">E</div>
                <div class="automation-step-body">
                  <h3>Else</h3>
                  <label class="action-dialog-field">
                    <span>If the IF condition does not match</span>
                    <select class="select" data-action="automation-flow-else-action">${elseOptions}</select>
                  </label>
                </div>
              </section>
            </div>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            <div class="action-dialog-actions">
              <button type="button" class="button" data-action="dialog-cancel">Cancel</button>
              <button type="submit" class="primary" ${state.busy ? "disabled" : ""}>${escapeHtml(dialog.submitLabel || "Save automation")}</button>
            </div>
          </form>
        </div>
      `;
    }
    if (dialog.kind === "automation-manager") {
      const disabled = !state.grid || state.busy ? "disabled" : "";
      const rules = state.automations || [];
      const ruleRows = dialog.loading
        ? `<div class="automation-manager-empty">Loading saved automations...</div>`
        : rules.length
          ? rules
              .map((rule) => {
                const status = rule.last_status || "not run";
                const lastRun = rule.last_run_at ? `Last run ${formatShortTime(rule.last_run_at)}` : "Not run yet";
                return `
                  <article class="automation-manager-rule">
                    <div class="automation-manager-main">
                      <div class="automation-manager-title-row">
                        <label class="automation-toggle" title="${rule.enabled ? "Disable automation" : "Enable automation"}">
                          <input type="checkbox" data-action="automation-toggle" data-automation-id="${rule.id}" ${rule.enabled ? "checked" : ""} ${disabled} />
                          <span>${escapeHtml(rule.name)}</span>
                        </label>
                        <span class="automation-status-pill ${rule.enabled ? "enabled" : "disabled"}">${rule.enabled ? "Enabled" : "Disabled"}</span>
                        <span class="automation-status-pill">${escapeHtml(status)}</span>
                      </div>
                      <div class="automation-manager-meta">${escapeHtml(automationRuleMeta(rule))}</div>
                      <div class="automation-manager-meta">${escapeHtml(lastRun)}${rule.last_message ? ` - ${escapeHtml(rule.last_message)}` : ""}</div>
                    </div>
                    <div class="automation-manager-actions">
                      <button type="button" class="button" data-action="automation-edit" data-automation-id="${rule.id}" ${disabled}>Edit</button>
                      <button type="button" class="button" data-action="automation-test" data-automation-id="${rule.id}" ${disabled}>Test email</button>
                      <button type="button" class="button danger-button" data-action="automation-delete" data-automation-id="${rule.id}" ${disabled}>Delete</button>
                    </div>
                  </article>
                `;
              })
              .join("")
          : `<div class="automation-manager-empty">No saved automations yet.</div>`;
      return `
        <div class="action-dialog-backdrop" data-action="dialog-cancel">
          <div class="action-dialog automation-manager-dialog" role="dialog" aria-modal="true" aria-label="${escapeHtml(dialog.title || "Manage automations")}">
            <div class="automation-manager-header">
              <div>
                <div class="action-dialog-title">${escapeHtml(dialog.title || "Manage automations")}</div>
                <p class="action-dialog-message">${escapeHtml(state.grid?.sheet?.name || "Current sheet")}</p>
              </div>
              <button type="button" class="primary" data-action="automation-open-builder" ${disabled}>Create new automation</button>
            </div>
            ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
            <div class="automation-manager-list">${ruleRows}</div>
            ${state.automationStatus ? `<span class="automation-status">${escapeHtml(state.automationStatus)}</span>` : ""}
            <div class="action-dialog-actions">
              <button type="button" class="button" data-action="dialog-cancel">Close</button>
            </div>
          </div>
        </div>
      `;
    }
    const isConfirm = dialog.kind === "confirm";
    const isMultiline = dialog.kind === "textarea";
    return `
      <div class="action-dialog-backdrop" data-action="dialog-cancel">
        <form class="action-dialog" data-dialog-form>
          <div class="action-dialog-title">${escapeHtml(dialog.title || "SmartPage")}</div>
          ${
            isConfirm
              ? `<p class="action-dialog-message">${escapeHtml(dialog.message || "")}</p>`
              : `
                <label class="action-dialog-field">
                  <span>${escapeHtml(dialog.label || "Name")}</span>
                  ${
                    isMultiline
                      ? `<textarea class="action-dialog-input action-dialog-textarea" data-dialog-input>${escapeHtml(
                          dialog.value || ""
                        )}</textarea>`
                      : `<input class="action-dialog-input" value="${escapeHtml(
                          dialog.value || ""
                        )}" data-dialog-input autocomplete="off" />`
                  }
                </label>
                ${dialog.message ? `<p class="action-dialog-message">${escapeHtml(dialog.message)}</p>` : ""}
              `
          }
          ${dialog.error ? `<div class="action-dialog-error">${escapeHtml(dialog.error)}</div>` : ""}
          <div class="action-dialog-actions">
            <button type="button" class="button" data-action="dialog-cancel">Cancel</button>
            <button type="submit" class="primary ${dialog.danger ? "danger-primary" : ""}">${escapeHtml(dialog.submitLabel || "Save")}</button>
          </div>
        </form>
      </div>
    `;
  }

  function renderRibbonButton(tab) {
    const label = tab.charAt(0).toUpperCase() + tab.slice(1);
    return `<button class="ribbon-tab ${state.ribbonTab === tab ? "active" : ""}" data-action="set-ribbon-tab" data-tab="${tab}">${label}</button>`;
  }

  function renderHistoryControls() {
    return `
      <button class="button" data-action="undo" title="Undo (Ctrl/Cmd+Z)" ${!state.undoStack.length || state.busy ? "disabled" : ""}>Undo</button>
      <button class="button" data-action="redo" title="Redo (Ctrl/Cmd+Y or Ctrl/Cmd+Shift+Z)" ${!state.redoStack.length || state.busy ? "disabled" : ""}>Redo</button>
    `;
  }

  function renderColorSwatches(kind, colors, activeColor) {
    const label = kind === "textColor" ? "Text color" : "Fill color";
    return `
      <div class="color-swatch-group" role="group" aria-label="${label}">
        ${colors
          .map((color) => {
            const normalizedColor = normalizeColor(color);
            const isClear = !normalizedColor;
            const buttonStyle = isClear
              ? ""
              : `--swatch-color:${normalizedColor};${kind === "textColor" ? "--swatch-bg:#ffffff;" : ""}`;
            const buttonClass = `color-swatch ${isClear ? "clear-swatch" : ""} ${
              normalizeColor(activeColor) === normalizedColor ? "active" : ""
            }`.trim();
            const title = isClear ? `Clear ${label.toLowerCase()}` : `${label} ${normalizedColor}`;
            return `<button class="${buttonClass}" data-action="format-color" data-format-kind="${kind}" data-color="${normalizedColor}" style="${buttonStyle}" title="${title}" ${!state.activeCell || state.busy ? "disabled" : ""}></button>`;
          })
          .join("")}
      </div>
    `;
  }

  function renderAlignmentControls(activeAlignment) {
    const options = [
      ["left", "L", "Align left"],
      ["center", "C", "Align center"],
      ["right", "R", "Align right"]
    ];
    return `
      <div class="align-button-group" role="group" aria-label="Text alignment">
        ${options
          .map(
            ([alignment, label, title]) =>
              `<button class="align-button ${activeAlignment === alignment ? "active" : ""}" data-action="format-align" data-align="${alignment}" title="${title}" ${!state.activeCell || state.busy ? "disabled" : ""}>${label}</button>`
          )
          .join("")}
      </div>
    `;
  }

  function formShareUrl(form) {
    const url = new URL(window.location.origin + window.location.pathname);
    url.searchParams.set("form", form.public_token);
    return url.toString();
  }

  async function loadForms() {
    if (!state.grid) {
      state.forms = [];
      return;
    }
    state.forms = await request(`/api/sheets/${state.grid.sheet.id}/forms`);
  }

  async function openFormManager() {
    if (!state.grid) return;
    state.actionDialog = { kind: "form-manager", title: "Manage forms", loading: true, error: "" };
    render();
    try {
      await loadForms();
      if (state.actionDialog && state.actionDialog.kind === "form-manager") {
        state.actionDialog = { ...state.actionDialog, loading: false };
        render();
      }
    } catch (error) {
      if (state.actionDialog && state.actionDialog.kind === "form-manager") {
        state.actionDialog = {
          ...state.actionDialog,
          loading: false,
          error: error instanceof Error ? error.message : "Forms could not be loaded."
        };
        render();
      }
    }
  }

  async function loadFormSourceColumns(sheetId) {
    if (!sheetId) return [];
    if (Object.prototype.hasOwnProperty.call(state.formSourceColumns, sheetId)) {
      return state.formSourceColumns[sheetId];
    }
    const columns = await request(`/api/sheets/${sheetId}/form-source-columns`);
    state.formSourceColumns = { ...state.formSourceColumns, [sheetId]: columns };
    return columns;
  }

  function formWithAvailableSheetColumns(form) {
    const fields = JSON.parse(JSON.stringify(form.fields || []));
    const existingColumnIds = new Set(fields.map((field) => field.column_id));
    for (const column of state.grid?.columns || []) {
      if (existingColumnIds.has(column.id) || column.options?.smartpage_system) continue;
      fields.push({
        id: `available:${column.id}`,
        column_id: column.id,
        column_name: column.name,
        label: column.name,
        help_text: null,
        placeholder: null,
        position: fields.length,
        required: false,
        hidden: true,
        column_type: column.type,
        column_options: column.options || {},
        control_type: "auto",
        date_format: column.options?.date_format || "MM/DD/YYYY",
        choices: column.options?.choices || [],
        available_from_sheet: true
      });
      existingColumnIds.add(column.id);
    }
    return { ...form, fields };
  }

  async function openFormBuilder(form) {
    if (!form) return;
    const availableForm = formWithAvailableSheetColumns(form);
    state.actionDialog = {
      kind: "form-builder",
      title: "Form builder",
      form: availableForm,
      error: ""
    };
    render();
    const sourceSheetIds = Array.from(
      new Set((availableForm.fields || []).map((field) => field.choice_source_sheet_id).filter(Boolean))
    );
    if (!sourceSheetIds.length) return;
    try {
      await Promise.all(sourceSheetIds.map((sheetId) => loadFormSourceColumns(sheetId)));
      if (state.actionDialog && state.actionDialog.kind === "form-builder" && state.actionDialog.form.id === form.id) {
        refreshFormBuilderSourcePickers();
      }
    } catch (error) {
      if (state.actionDialog && state.actionDialog.kind === "form-builder") {
        state.actionDialog = {
          ...state.actionDialog,
          error: error instanceof Error ? error.message : "Source columns could not be loaded."
        };
        updateFormBuilderFeedback();
      }
    }
  }

  async function createSheetForm() {
    if (!state.grid) return;
    const name = await askForName({
      title: "Create form",
      label: "Form name",
      value: `${state.grid.sheet.name} form`,
      submitLabel: "Create"
    });
    if (!name) return;
    await run(async () => {
      const form = await request(`/api/sheets/${state.grid.sheet.id}/forms`, {
        method: "POST",
        body: JSON.stringify({ name })
      });
      await loadForms();
      openFormBuilder(form);
    });
  }

  function readFormBuilderFields(formElement, dialog) {
    const fieldRows = Array.from(formElement.querySelectorAll("[data-form-builder-field]"));
    const currentFields = (dialog && dialog.form && dialog.form.fields) || [];
    return fieldRows.map((row, position) => {
      const current = currentFields.find((field) => field.column_id === row.dataset.columnId) || {};
      const sourceMode = row.querySelector('[data-form-source-control="mode"]:checked')?.value || "manual";
      return {
        ...current,
        column_id: row.dataset.columnId,
        label: row.querySelector('[data-form-field-control="label"]')?.value.trim() || "Field",
        help_text: row.querySelector('[data-form-field-control="help"]')?.value.trim() || null,
        placeholder: row.querySelector('[data-form-field-control="placeholder"]')?.value.trim() || null,
        position,
        required: Boolean(row.querySelector('[data-form-field-control="required"]')?.checked),
        hidden: !row.querySelector('[data-form-field-control="included"]')?.checked,
        control_type: row.querySelector('[data-form-field-control="control-type"]')?.value || "auto",
        date_format:
          row.querySelector('[data-form-field-control="date-format"]')?.value.trim() || current.date_format || "MM/DD/YYYY",
        choices: Array.from(
          new Set(
            (row.querySelector('[data-form-field-control="choices"]')?.value || "")
              .split(/[\n,]+/)
              .map((choice) => choice.trim())
              .filter(Boolean)
          )
        ),
        choice_source_mode: sourceMode,
        choice_source_workspace_id:
          sourceMode === "sheet" ? row.querySelector('[data-form-source-control="workspace"]')?.value || null : null,
        choice_source_project_id:
          sourceMode === "sheet" ? row.querySelector('[data-form-source-control="project"]')?.value || null : null,
        choice_source_sheet_id:
          sourceMode === "sheet" ? row.querySelector('[data-form-source-control="sheet"]')?.value || null : null,
        choice_source_column_id:
          sourceMode === "sheet" ? row.querySelector('[data-form-source-control="column"]')?.value || null : null,
        new_column_type:
          row.querySelector('[data-form-field-control="new-column-type"]')?.value ||
          current.new_column_type ||
          current.column_type ||
          "text",
        column_type: current.is_new
          ? row.querySelector('[data-form-field-control="new-column-type"]')?.value || current.column_type || "text"
          : current.column_type
      };
    });
  }

  function captureFormBuilderDraft(formElement) {
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return null;
    const form = {
      ...dialog.form,
      name: formElement.querySelector('[data-form-control="name"]')?.value || dialog.form.name,
      description: formElement.querySelector('[data-form-control="description"]')?.value || "",
      confirmation_message:
        formElement.querySelector('[data-form-control="confirmation"]')?.value || dialog.form.confirmation_message,
      submit_button_label:
        formElement.querySelector('[data-form-control="submit-label"]')?.value || dialog.form.submit_button_label,
      is_published: Boolean(formElement.querySelector('[data-form-control="published"]')?.checked),
      history_edit_enabled: Boolean(formElement.querySelector('[data-form-control="history-enabled"]')?.checked),
      history_edit_window_days: Math.max(
        1,
        Math.min(
          3650,
          Number.parseInt(formElement.querySelector('[data-form-control="history-days"]')?.value || "30", 10) || 30
        )
      ),
      fields: readFormBuilderFields(formElement, dialog)
    };
    state.actionDialog = { ...dialog, form };
    return form;
  }

  function captureFormBuilderInput(target) {
    const dialog = state.actionDialog;
    const formElement = target.closest(".form-builder-dialog");
    if (!formElement || !dialog || dialog.kind !== "form-builder") return;
    const formControl = target.dataset.formControl || "";
    const formControlKeys = {
      name: "name",
      description: "description",
      confirmation: "confirmation_message",
      "submit-label": "submit_button_label",
      "history-days": "history_edit_window_days"
    };
    if (formControlKeys[formControl]) {
      state.actionDialog = {
        ...dialog,
        form: {
          ...dialog.form,
          [formControlKeys[formControl]]:
            formControl === "history-days" ? Number.parseInt(target.value || "30", 10) || 30 : target.value
        }
      };
      return;
    }
    const fieldElement = target.closest("[data-form-builder-field]");
    const fieldControl = target.dataset.formFieldControl || "";
    if (!fieldElement || !fieldControl) return;
    const fields = (dialog.form.fields || []).map((field) => {
      if (field.column_id !== fieldElement.dataset.columnId) return field;
      const next = { ...field };
      if (fieldControl === "label") next.label = target.value;
      if (fieldControl === "help") next.help_text = target.value;
      if (fieldControl === "placeholder") next.placeholder = target.value;
      if (fieldControl === "date-format") next.date_format = target.value;
      if (fieldControl === "new-column-type") {
        next.new_column_type = target.value;
        next.column_type = target.value;
      }
      if (fieldControl === "choices") {
        next.choices = Array.from(
          new Set(target.value.split(/[\n,]+/).map((choice) => choice.trim()).filter(Boolean))
        );
      }
      return next;
    });
    state.actionDialog = { ...dialog, form: { ...dialog.form, fields } };
  }

  function formBuilderFieldElement(columnId) {
    return Array.from(root.querySelectorAll("[data-form-builder-field]")).find(
      (element) => element.dataset.columnId === columnId
    );
  }

  function htmlElementFromString(html) {
    const template = document.createElement("template");
    template.innerHTML = html.trim();
    return template.content.firstElementChild;
  }

  function updateFormBuilderFeedback() {
    const dialog = state.actionDialog;
    const formElement = root.querySelector(".form-builder-dialog");
    if (!dialog || dialog.kind !== "form-builder" || !formElement) return;
    formElement.querySelectorAll("[data-form-builder-feedback]").forEach((element) => element.remove());
    const message = dialog.error || dialog.status;
    if (!message) return;
    const feedback = document.createElement("div");
    feedback.dataset.formBuilderFeedback = "";
    feedback.className = dialog.error ? "action-dialog-error" : "form-manager-status";
    feedback.textContent = message;
    formElement.querySelector(".form-builder-actions")?.before(feedback);
  }

  function refreshFormBuilderSourcePicker(fieldElement, field) {
    if (!fieldElement) return;
    const currentPanel = fieldElement.querySelector(".form-option-panel");
    if (!currentPanel) return;
    const nextPanel = htmlElementFromString(formSourcePickerHtml(field));
    if (nextPanel) currentPanel.replaceWith(nextPanel);
  }

  function refreshFormBuilderSourcePickers() {
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return;
    for (const field of dialog.form.fields || []) {
      if (!field.choice_source_sheet_id) continue;
      refreshFormBuilderSourcePicker(formBuilderFieldElement(field.column_id), field);
    }
  }

  function refreshFormBuilderField(fieldElement, field) {
    const dialog = state.actionDialog;
    if (!fieldElement || !dialog || dialog.kind !== "form-builder") return;
    const fields = dialog.form.fields || [];
    const index = fields.findIndex((candidate) => candidate.column_id === field.column_id);
    if (index < 0) return;
    const replacement = htmlElementFromString(renderFormBuilderField(field, index, fields.length));
    if (replacement) fieldElement.replaceWith(replacement);
    const count = root.querySelector(".form-builder-field-count");
    if (count) count.textContent = `${fields.filter((candidate) => !candidate.hidden).length} shown`;
  }

  async function saveFormBuilder(formElement) {
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return;
    const draft = captureFormBuilderDraft(formElement);
    const fields = (draft.fields || []).map((field) => ({
      column_id: field.column_id,
      new_column_type: field.is_new ? field.new_column_type || field.column_type || "text" : null,
      label: field.label,
      help_text: field.help_text,
      placeholder: field.placeholder,
      position: field.position,
      required: field.required,
      hidden: field.hidden,
      control_type: field.control_type,
      date_format: field.date_format || "MM/DD/YYYY",
      choices: field.choice_source_sheet_id ? [] : field.choices,
      choice_source_sheet_id: field.choice_source_sheet_id || null,
      choice_source_column_id: field.choice_source_column_id || null
    }));
    for (const field of fields) {
      if (String(field.column_id || "").startsWith("new:")) field.column_id = null;
    }
    const payload = {
      name: formElement.querySelector('[data-form-control="name"]')?.value.trim(),
      description: formElement.querySelector('[data-form-control="description"]')?.value.trim() || null,
      confirmation_message:
        formElement.querySelector('[data-form-control="confirmation"]')?.value.trim() || "Your response was submitted.",
      submit_button_label: formElement.querySelector('[data-form-control="submit-label"]')?.value.trim() || "Submit",
      is_published: Boolean(formElement.querySelector('[data-form-control="published"]')?.checked),
      history_edit_enabled: Boolean(formElement.querySelector('[data-form-control="history-enabled"]')?.checked),
      history_edit_window_days: Math.max(
        1,
        Math.min(
          3650,
          Number.parseInt(formElement.querySelector('[data-form-control="history-days"]')?.value || "30", 10) || 30
        )
      ),
      fields
    };
    if (!payload.name) {
      showDialogError("Enter a form name.");
      return;
    }
    const builderScrollTop = formElement.querySelector(".form-builder-fields")?.scrollTop || 0;
    const submitButton = formElement.querySelector('button[type="submit"]');
    state.busy = true;
    if (submitButton) {
      submitButton.disabled = true;
      submitButton.textContent = "Saving...";
    }
    try {
      const saved = await request(`/api/forms/${dialog.form.id}`, {
        method: "PATCH",
        body: JSON.stringify(payload)
      });
      if (state.grid && state.grid.sheet.id === saved.sheet_id) {
        const namesByColumnId = new Map((saved.fields || []).map((field) => [field.column_id, field.column_name]));
        state.grid.columns = state.grid.columns.map((column) =>
          namesByColumnId.has(column.id) ? { ...column, name: namesByColumnId.get(column.id) } : column
        );
        invalidateGridDerivedCache();
      }
      await loadForms();
      state.busy = false;
      state.actionDialog = {
        ...dialog,
        form: JSON.parse(JSON.stringify(saved)),
        error: "",
        status: "Form saved."
      };
      render();
      window.requestAnimationFrame(() => {
        const builderFields = root.querySelector(".form-builder-fields");
        if (builderFields) builderFields.scrollTop = builderScrollTop;
      });
    } catch (error) {
      state.busy = false;
      state.actionDialog = {
        ...dialog,
        error: error instanceof Error ? error.message : "The form could not be saved."
      };
      render();
      window.requestAnimationFrame(() => {
        const builderFields = root.querySelector(".form-builder-fields");
        if (builderFields) builderFields.scrollTop = builderScrollTop;
      });
    }
  }

  function moveFormField(columnId, direction) {
    const formElement = root.querySelector(".form-builder-dialog");
    if (formElement) captureFormBuilderDraft(formElement);
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return;
    const fields = [...(dialog.form.fields || [])];
    const index = fields.findIndex((field) => field.column_id === columnId);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= fields.length) return;
    [fields[index], fields[target]] = [fields[target], fields[index]];
    state.actionDialog = { ...dialog, form: { ...dialog.form, fields } };
    render();
  }

  function addFormField() {
    const formElement = root.querySelector(".form-builder-dialog");
    if (formElement) captureFormBuilderDraft(formElement);
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return;
    const temporaryId = `new:${window.crypto?.randomUUID?.() || `${Date.now()}-${Math.random()}`}`;
    const fields = [
      ...(dialog.form.fields || []),
      {
        id: temporaryId,
        column_id: temporaryId,
        column_name: "New sheet column",
        label: "New field",
        help_text: null,
        placeholder: null,
        position: (dialog.form.fields || []).length,
        required: false,
        hidden: false,
        column_type: "text",
        new_column_type: "text",
        column_options: {},
        control_type: "auto",
        date_format: "MM/DD/YYYY",
        choices: [],
        is_new: true
      }
    ];
    state.actionDialog = { ...dialog, form: { ...dialog.form, fields }, error: "", status: "" };
    render();
    window.requestAnimationFrame(() => {
      const container = root.querySelector(".form-builder-fields");
      if (container) container.scrollTop = container.scrollHeight;
      formBuilderFieldElement(temporaryId)?.querySelector('[data-form-field-control="label"]')?.select();
    });
  }

  function removeNewFormField(columnId) {
    const formElement = root.querySelector(".form-builder-dialog");
    if (formElement) captureFormBuilderDraft(formElement);
    const dialog = state.actionDialog;
    if (!dialog || dialog.kind !== "form-builder") return;
    const field = (dialog.form.fields || []).find((candidate) => candidate.column_id === columnId);
    if (!field?.is_new) return;
    const fields = dialog.form.fields
      .filter((candidate) => candidate.column_id !== columnId)
      .map((candidate, position) => ({ ...candidate, position }));
    state.actionDialog = { ...dialog, form: { ...dialog.form, fields } };
    render();
  }

  function firstSourceWorkspace() {
    return (
      state.workspaces.find((workspace) =>
        (workspace.projects || []).some((project) => state.sheets.some((sheet) => sheet.project_id === project.id))
      ) || state.workspaces[0] || null
    );
  }

  async function handleFormBuilderConfigurationChange(target) {
    const formElement = target.closest("[data-dialog-form]");
    const fieldElement = target.closest("[data-form-builder-field]");
    if (!formElement || !fieldElement || !state.actionDialog || state.actionDialog.kind !== "form-builder") return;
    const draft = captureFormBuilderDraft(formElement);
    const field = (draft.fields || []).find((candidate) => candidate.column_id === fieldElement.dataset.columnId);
    if (!field) return;
    const sourceControl = target.dataset.formSourceControl || "";
    const fieldControl = target.dataset.formFieldControl || "";
    if (!sourceControl && !["control-type", "included", "new-column-type"].includes(fieldControl)) return;

    if (sourceControl === "mode" && target.value === "manual") {
      field.choice_source_mode = "manual";
      field.choice_source_workspace_id = null;
      field.choice_source_project_id = null;
      field.choice_source_sheet_id = null;
      field.choice_source_column_id = null;
      field.choice_source_count = 0;
    } else if (sourceControl) {
      field.choice_source_mode = "sheet";
      let workspace = state.workspaces.find((candidate) => candidate.id === field.choice_source_workspace_id);
      if (sourceControl === "mode" && target.value === "sheet") workspace = firstSourceWorkspace();
      if (sourceControl === "workspace") workspace = state.workspaces.find((candidate) => candidate.id === target.value);
      field.choice_source_workspace_id = (workspace && workspace.id) || null;

      const projects = (workspace && workspace.projects) || [];
      let project = projects.find((candidate) => candidate.id === field.choice_source_project_id);
      if (sourceControl === "workspace" || !project) {
        project = projects.find((candidate) => state.sheets.some((sheet) => sheet.project_id === candidate.id)) || projects[0] || null;
      }
      if (sourceControl === "project") project = projects.find((candidate) => candidate.id === target.value) || null;
      field.choice_source_project_id = (project && project.id) || null;

      const sheets = state.sheets.filter((sheet) => project && sheet.project_id === project.id);
      let sourceSheet = sheets.find((sheet) => sheet.id === field.choice_source_sheet_id);
      if (["workspace", "project", "mode"].includes(sourceControl) || !sourceSheet) sourceSheet = sheets[0] || null;
      if (sourceControl === "sheet") sourceSheet = sheets.find((sheet) => sheet.id === target.value) || null;
      field.choice_source_sheet_id = (sourceSheet && sourceSheet.id) || null;

      if (["workspace", "project", "sheet", "mode"].includes(sourceControl)) {
        field.choice_source_column_id = null;
        field.choice_source_count = 0;
      }
      if (sourceControl === "column") field.choice_source_column_id = target.value || null;

      state.actionDialog = { ...state.actionDialog, form: { ...draft, fields: draft.fields } };
      refreshFormBuilderSourcePicker(fieldElement, field);

      if (field.choice_source_sheet_id) {
        try {
          const columns = await loadFormSourceColumns(field.choice_source_sheet_id);
          if (!columns.some((column) => column.id === field.choice_source_column_id)) {
            field.choice_source_column_id = (columns[0] && columns[0].id) || null;
          }
        } catch (error) {
          state.actionDialog = {
            ...state.actionDialog,
            error: error instanceof Error ? error.message : "Source columns could not be loaded."
          };
          updateFormBuilderFeedback();
        }
      }
    }
    state.actionDialog = { ...state.actionDialog, form: { ...draft, fields: draft.fields } };
    const currentFieldElement = formBuilderFieldElement(field.column_id) || fieldElement;
    if (sourceControl) {
      refreshFormBuilderSourcePicker(currentFieldElement, field);
    } else {
      refreshFormBuilderField(currentFieldElement, field);
    }
  }

  async function deleteSheetForm(formId) {
    const form = state.forms.find((candidate) => candidate.id === formId);
    if (!form) return;
    const confirmed = await askForConfirmation({
      title: "Delete form",
      message: `Delete ${form.name}? Existing sheet rows will be kept.`,
      submitLabel: "Delete",
      danger: true
    });
    if (!confirmed) return;
    await run(async () => {
      await request(`/api/forms/${formId}`, { method: "DELETE" });
      await openFormManager();
    });
  }

  async function copyFormLink(formId) {
    const form = state.forms.find((candidate) => candidate.id === formId) || state.actionDialog?.form;
    if (!form || form.id !== formId) return;
    await navigator.clipboard.writeText(formShareUrl(form));
    state.actionDialog = { ...state.actionDialog, status: "Form link copied." };
    render();
  }

  function formFieldChoices(field) {
    const fieldChoices = field && Array.isArray(field.choices) ? field.choices : [];
    const choices = fieldChoices.length ? fieldChoices : field && field.column_options ? field.column_options.choices : [];
    return Array.isArray(choices) ? choices.map((choice) => String(choice)) : [];
  }

  function formSourceProject(field) {
    const sourceSheet = state.sheets.find((sheet) => sheet.id === field.choice_source_sheet_id);
    const projectId = field.choice_source_project_id || (sourceSheet && sourceSheet.project_id) || "";
    for (const workspace of state.workspaces) {
      const project = (workspace.projects || []).find((candidate) => candidate.id === projectId);
      if (project) return project;
    }
    return null;
  }

  function formSourceWorkspaceId(field) {
    if (field.choice_source_workspace_id) return field.choice_source_workspace_id;
    const project = formSourceProject(field);
    return (project && project.workspace_id) || "";
  }

  function formSourcePickerHtml(field) {
    const sourceMode = field.choice_source_mode === "sheet" || field.choice_source_sheet_id ? "sheet" : "manual";
    const workspaceId = formSourceWorkspaceId(field);
    const workspace = state.workspaces.find((candidate) => candidate.id === workspaceId) || null;
    const projects = (workspace && workspace.projects) || [];
    const project = formSourceProject(field) || projects[0] || null;
    const projectId = (project && project.id) || "";
    const sheets = state.sheets.filter((sheet) => sheet.project_id === projectId);
    const sourceSheetId = field.choice_source_sheet_id || ((sheets[0] && sheets[0].id) || "");
    const sourceSheet = sheets.find((sheet) => sheet.id === sourceSheetId) || null;
    const sourceColumns = state.formSourceColumns[sourceSheetId];
    const sourceColumnId = field.choice_source_column_id || "";
    const sourceColumn = (sourceColumns || []).find((column) => column.id === sourceColumnId) || null;
    const sourceCount = Number(field.choice_source_count || 0);
    const breadcrumb = [
      (workspace && workspace.name) || field.choice_source_workspace_name,
      (project && project.name) || field.choice_source_project_name,
      (sourceSheet && sourceSheet.name) || field.choice_source_sheet_name,
      (sourceColumn && sourceColumn.name) || field.choice_source_column_name
    ]
      .filter(Boolean)
      .join(" / ");
    return `
      <div class="form-option-panel">
        <div class="form-option-heading">
          <div><strong>Where should the choices come from?</strong><span>Keep a short list here, or connect a maintained sheet.</span></div>
          ${sourceMode === "sheet" && sourceCount ? `<span class="form-source-count">${sourceCount} values</span>` : ""}
        </div>
        <div class="form-source-modes" role="radiogroup" aria-label="Choice source">
          <label class="form-source-mode ${sourceMode === "manual" ? "active" : ""}">
            <input type="radio" name="source-${field.column_id}" value="manual" data-form-source-control="mode" ${sourceMode === "manual" ? "checked" : ""} />
            <span><b>Enter values</b><small>Best for a short, fixed list</small></span>
          </label>
          <label class="form-source-mode ${sourceMode === "sheet" ? "active" : ""}">
            <input type="radio" name="source-${field.column_id}" value="sheet" data-form-source-control="mode" ${sourceMode === "sheet" ? "checked" : ""} />
            <span><b>Use another sheet</b><small>Updates as that sheet changes</small></span>
          </label>
        </div>
        ${
          sourceMode === "manual"
            ? `<label class="form-field-config form-field-choices"><span>Dropdown values</span><textarea class="action-dialog-input" data-form-field-control="choices" placeholder="Type one value per line, or paste comma-separated values">${escapeHtml(formFieldChoices(field).join("\n"))}</textarea><small>Example: Active, Pending, Complete</small></label>`
            : `<div class="form-source-picker">
                <label class="form-field-config"><span>Workspace</span><select class="select" data-form-source-control="workspace">
                  <option value="">Choose workspace</option>
                  ${state.workspaces.map((candidate) => `<option value="${candidate.id}" ${candidate.id === workspaceId ? "selected" : ""}>${escapeHtml(candidate.name)}</option>`).join("")}
                </select></label>
                <label class="form-field-config"><span>Project</span><select class="select" data-form-source-control="project" ${workspace ? "" : "disabled"}>
                  <option value="">Choose project</option>
                  ${projects.map((candidate) => `<option value="${candidate.id}" ${candidate.id === projectId ? "selected" : ""}>${escapeHtml(candidate.name)}</option>`).join("")}
                </select></label>
                <label class="form-field-config"><span>Sheet</span><select class="select" data-form-source-control="sheet" ${project ? "" : "disabled"}>
                  <option value="">Choose sheet</option>
                  ${sheets.map((candidate) => `<option value="${candidate.id}" ${candidate.id === sourceSheetId ? "selected" : ""}>${escapeHtml(candidate.name)}</option>`).join("")}
                </select></label>
                <label class="form-field-config"><span>Column with choices</span><select class="select" data-form-source-control="column" ${sourceSheetId ? "" : "disabled"}>
                  <option value="">${sourceColumns ? "Choose column" : "Loading columns..."}</option>
                  ${(sourceColumns || []).map((column) => `<option value="${column.id}" ${column.id === sourceColumnId ? "selected" : ""}>${escapeHtml(column.name)}</option>`).join("")}
                </select></label>
                <div class="form-source-summary">
                  <strong>${breadcrumb ? escapeHtml(breadcrumb) : "Choose a sheet and column"}</strong>
                  <span>Blank and duplicate values are removed automatically. Up to 5,000 current values are shown.</span>
                </div>
              </div>`
        }
      </div>
    `;
  }

  function renderFormBuilderField(field, index, fieldCount) {
    const controlType = effectiveFormControlType(field);
    const supportsChoices = ["dropdown", "checkboxes", "typeahead"].includes(controlType);
    const supportsDateFormat = controlType === "date-text";
    const fieldOrigin = field.is_new
      ? `Creates a new ${columnTypeLabel(field.new_column_type || field.column_type || "text")} column when saved`
      : field.available_from_sheet
        ? `Available from sheet - ${columnTypeLabel(field.column_type)}`
        : `Writes to ${field.column_name || "sheet column"} - ${columnTypeLabel(field.column_type)}`;
    return `
      <article class="form-builder-field ${field.hidden ? "excluded" : ""} ${field.is_new ? "new-field" : ""}" data-form-builder-field data-column-id="${field.column_id}">
        <header class="form-field-card-header">
          <div class="form-field-number">${index + 1}</div>
          <div class="form-field-identity">
            <strong>${escapeHtml(field.label || field.column_name || "Field")}</strong>
            <span>${escapeHtml(fieldOrigin)}</span>
          </div>
          <div class="form-field-card-actions">
            <label><input type="checkbox" data-form-field-control="included" ${field.hidden ? "" : "checked"} /> Show</label>
            <label><input type="checkbox" data-form-field-control="required" ${field.required ? "checked" : ""} /> Required</label>
            <button type="button" class="mini-icon" data-action="form-field-up" data-column-id="${field.column_id}" title="Move field up" ${index === 0 ? "disabled" : ""}>Up</button>
            <button type="button" class="mini-icon" data-action="form-field-down" data-column-id="${field.column_id}" title="Move field down" ${index === fieldCount - 1 ? "disabled" : ""}>Down</button>
            ${field.is_new ? `<button type="button" class="mini-icon danger" data-action="form-field-remove" data-column-id="${field.column_id}" title="Remove new question" aria-label="Remove new question">x</button>` : ""}
          </div>
        </header>
        <div class="form-field-editor">
          ${
            field.is_new
              ? `<div class="form-new-column-config">
                  <div><strong>New sheet column</strong><span>This question and its column are created together when you save the form.</span></div>
                  <label class="form-field-config"><span>Data type</span><select class="select" data-form-field-control="new-column-type">${formNewColumnTypeOptions(field)}</select></label>
                </div>`
              : ""
          }
          <div class="form-field-basics">
            <label class="form-field-config"><span>Field name</span><input class="action-dialog-input" data-form-field-control="label" value="${escapeHtml(field.label || "")}" aria-label="Field name for ${escapeHtml(field.column_name || "sheet column")}" /></label>
            <label class="form-field-config"><span>Helper text</span><input class="action-dialog-input" data-form-field-control="help" value="${escapeHtml(field.help_text || "")}" placeholder="Optional guidance for the person filling this out" aria-label="Help text" /></label>
            <label class="form-field-config"><span>Placeholder</span><input class="action-dialog-input" data-form-field-control="placeholder" value="${escapeHtml(field.placeholder || "")}" placeholder="Example answer" aria-label="Placeholder" /></label>
            <label class="form-field-config"><span>Answer style</span><select class="select" data-form-field-control="control-type">${formControlTypeOptions(field)}</select></label>
          </div>
          ${supportsChoices ? formSourcePickerHtml(field) : ""}
          ${
            supportsDateFormat
              ? `<div class="form-option-panel form-date-format-panel">
                  <div class="form-option-heading"><div><strong>Date entry format</strong><span>People type the date in this format instead of using a calendar.</span></div></div>
                  <label class="form-field-config"><span>Format</span><input class="action-dialog-input" data-form-field-control="date-format" value="${escapeHtml(field.date_format || "MM/YY")}" list="smartpage-date-formats" placeholder="MM/YY" /><small>Examples: MM/YY, MMM/YY, DD/MM/YYYY, MM/DD/YYYY, YYYY-MM-DD</small></label>
                  <datalist id="smartpage-date-formats">
                    <option value="MM/YY"></option><option value="MMM/YY"></option><option value="MM/DD/YYYY"></option><option value="DD/MM/YYYY"></option><option value="YYYY-MM-DD"></option><option value="MMMM DD, YYYY"></option>
                  </datalist>
                </div>`
              : ""
          }
        </div>
      </article>
    `;
  }

  function formNewColumnTypeOptions(field) {
    const selected = field.new_column_type || field.column_type || "text";
    return [
      ["text", "Text"],
      ["number", "Whole number"],
      ["float", "Decimal number"],
      ["list", "Dropdown list"],
      ["multi-select", "Multiple choice"],
      ["date", "Date"],
      ["datetime", "Date and time"],
      ["email", "Email"],
      ["currency", "Currency"],
      ["checkbox", "Checkbox"],
      ["url", "Web link"]
    ]
      .map(([value, label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`)
      .join("");
  }

  function formControlTypeOptions(field) {
    const selected = field.control_type || "auto";
    return [
      ["auto", "Automatic from column"],
      ["text", "Type in"],
      ["dropdown", "Dropdown list"],
      ["checkboxes", "Checkboxes"],
      ["typeahead", "Searchable dropdown (best for long lists)"],
      ["date", "Calendar date picker"],
      ["date-text", "Formatted date (type instead of calendar)"]
    ]
      .map(([value, label]) => `<option value="${value}" ${selected === value ? "selected" : ""}>${label}</option>`)
      .join("");
  }

  function effectiveFormControlType(field) {
    if (field.control_type && field.control_type !== "auto") return field.control_type;
    if (["list", "single-select"].includes(field.column_type)) return "dropdown";
    if (field.column_type === "multi-select") return "checkboxes";
    if (field.column_type === "checkbox") return "checkboxes";
    if (field.column_type === "date") return "date";
    return "auto";
  }

  function renderPublicFormControl(field) {
    const required = field.required ? "required" : "";
    const placeholder = field.placeholder ? `placeholder="${escapeHtml(field.placeholder)}"` : "";
    const choices = formFieldChoices(field);
    const controlType = effectiveFormControlType(field);
    const draftValue = Object.prototype.hasOwnProperty.call(state.publicFormDraftValues || {}, field.column_id)
      ? state.publicFormDraftValues[field.column_id]
      : "";
    const selectedValues = new Set((Array.isArray(draftValue) ? draftValue : [draftValue]).map((value) => String(value)));
    if (controlType === "dropdown") {
      return `
        <select class="public-form-control" data-public-field="${field.column_id}" ${required}>
          <option value="">Select...</option>
          ${choices.map((choice) => `<option value="${escapeHtml(choice)}" ${selectedValues.has(choice) ? "selected" : ""}>${escapeHtml(choice)}</option>`).join("")}
        </select>
      `;
    }
    if (controlType === "checkboxes" && choices.length) {
      return `
        <div class="public-form-checkbox-group" role="group">
          ${choices.map((choice) => `<label class="public-form-checkbox"><input type="checkbox" data-public-field="${field.column_id}" data-public-checkbox-choice value="${escapeHtml(choice)}" ${selectedValues.has(choice) ? "checked" : ""} /> <span>${escapeHtml(choice)}</span></label>`).join("")}
        </div>
      `;
    }
    if (controlType === "checkboxes") {
      return `<label class="public-form-checkbox"><input type="checkbox" data-public-field="${field.column_id}" ${draftValue === true || String(draftValue).toLowerCase() === "true" ? "checked" : ""} /> Yes</label>`;
    }
    if (controlType === "typeahead") {
      const listId = `form-options-${field.column_id}`;
      const searchPlaceholder = placeholder || 'placeholder="Start typing to search..."';
      return `<input class="public-form-control" type="text" list="${listId}" data-public-field="${field.column_id}" value="${escapeHtml(draftValue)}" ${searchPlaceholder} ${required} /><datalist id="${listId}">${choices.map((choice) => `<option value="${escapeHtml(choice)}"></option>`).join("")}</datalist>`;
    }
    if (controlType === "date") {
      return `<input class="public-form-control" type="date" data-public-field="${field.column_id}" value="${escapeHtml(draftValue)}" ${required} />`;
    }
    if (controlType === "date-text") {
      const format = field.date_format || "MM/YY";
      const pattern = strictDateInputPattern(format);
      return `<input class="public-form-control" type="text" inputmode="text" data-public-field="${field.column_id}" data-public-date-format="${escapeHtml(format)}" value="${escapeHtml(draftValue)}" placeholder="${escapeHtml(field.placeholder || format)}" pattern="${escapeHtml(pattern)}" title="Enter exactly as ${escapeHtml(format)}" aria-describedby="date-format-${field.id}" ${required} /><small class="public-form-date-hint" id="date-format-${field.id}">Required format: <strong>${escapeHtml(format)}</strong>. Other date formats are not accepted.</small>`;
    }
    const type = {
      number: "number",
      float: "number",
      currency: "number",
      date: "date",
      datetime: "datetime-local",
      email: "email",
      url: "url"
    }[field.column_type] || "text";
    const extra = ["float", "currency"].includes(field.column_type) ? 'step="any"' : "";
    return `<input class="public-form-control" type="${type}" data-public-field="${field.column_id}" value="${escapeHtml(draftValue)}" ${placeholder} ${required} ${extra} />`;
  }

  function strictDateInputPattern(format) {
    const tokens = ["MMMM", "mmmm", "MMM", "mmm", "YYYY", "yyyy", "YY", "yy", "MM", "mm", "DD", "dd"];
    const tokenPatterns = {
      MMMM: "[A-Za-z]+",
      mmmm: "[A-Za-z]+",
      MMM: "[A-Za-z]{3}",
      mmm: "[A-Za-z]{3}",
      YYYY: "[0-9]{4}",
      yyyy: "[0-9]{4}",
      YY: "[0-9]{2}",
      yy: "[0-9]{2}",
      MM: "[0-9]{2}",
      mm: "[0-9]{2}",
      DD: "[0-9]{2}",
      dd: "[0-9]{2}"
    };
    let index = 0;
    let pattern = "";
    while (index < format.length) {
      const token = tokens.find((candidate) => format.startsWith(candidate, index));
      if (token) {
        pattern += tokenPatterns[token];
        index += token.length;
      } else {
        pattern += format[index].replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        index += 1;
      }
    }
    return pattern;
  }

  function publicFormHistoryTime(value) {
    if (!value) return "";
    const parsed = new Date(value);
    if (Number.isNaN(parsed.getTime())) return String(value);
    return new Intl.DateTimeFormat(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
      hour: "numeric",
      minute: "2-digit",
      timeZoneName: "short"
    }).format(parsed);
  }

  function publicFormHistoryWindowLabel(form) {
    const days = Math.max(1, Number(form?.history_edit_window_days || 30));
    return days === 1 ? "the past day" : `the past ${days} days`;
  }

  function publicFormHistorySummary(submission) {
    const visibleFields = (state.publicForm?.fields || []).filter((field) => !field.hidden);
    const populated = visibleFields
      .map((field) => ({ field, value: submission.values?.[field.column_id] }))
      .filter(({ value }) => value !== null && value !== undefined && value !== "" && (!Array.isArray(value) || value.length));
    populated.sort((left, right) => {
      const leftComment = /comment|note|remark|reason|update/i.test(left.field.label || "") ? 0 : 1;
      const rightComment = /comment|note|remark|reason|update/i.test(right.field.label || "") ? 0 : 1;
      return leftComment - rightComment;
    });
    const primary = populated[0];
    const primaryValue = Array.isArray(primary?.value) ? primary.value.join(", ") : primary?.value;
    const details = populated
      .slice(1, 4)
      .map(({ field, value }) => `${field.label}: ${Array.isArray(value) ? value.join(", ") : value}`)
      .join(" | ");
    return {
      primary: primaryValue ? String(primaryValue) : "Response with no comment text",
      details
    };
  }

  function renderPublicFormHistory(form) {
    const content = state.publicFormHistoryLoading
      ? `<div class="public-form-history-empty">Loading your recent responses...</div>`
      : state.publicFormHistoryError
        ? `<div class="action-dialog-error">${escapeHtml(state.publicFormHistoryError)}</div>`
        : state.publicFormHistory.length
          ? state.publicFormHistory
              .map((submission) => {
                const summary = publicFormHistorySummary(submission);
                return `<button type="button" class="public-form-history-item" data-action="public-form-history-edit" data-submission-id="${submission.id}">
                  <span class="public-form-history-date">Submitted ${escapeHtml(publicFormHistoryTime(submission.created_at))}</span>
                  <strong>${escapeHtml(summary.primary)}</strong>
                  ${summary.details ? `<span>${escapeHtml(summary.details)}</span>` : ""}
                  <small>${submission.updated_at && submission.updated_at !== submission.created_at ? `Last updated ${escapeHtml(publicFormHistoryTime(submission.updated_at))}` : "Click to review and edit"}</small>
                </button>`;
              })
              .join("")
          : `<div class="public-form-history-empty"><strong>No editable responses</strong><span>Responses you submitted during ${escapeHtml(publicFormHistoryWindowLabel(form))} will appear here.</span></div>`;
    return `<main class="public-form-page"><div class="public-form-shell public-form-history-shell">
      <div class="public-form-brand">${brandLogoHtml()}<strong>SmartPage</strong></div>
      <header class="public-form-history-header">
        <div><span>RESPONSE HISTORY</span><h1>Edit a previous response</h1><p>${escapeHtml(form.name)} keeps your responses editable for ${escapeHtml(publicFormHistoryWindowLabel(form))}.</p></div>
        <button type="button" class="button" data-action="public-form-history-close">Back to form</button>
      </header>
      <div class="public-form-history-list">${content}</div>
    </div></main>`;
  }

  function renderPublicFormPage() {
    if (state.publicFormLoading) {
      return `<main class="public-form-page"><div class="public-form-shell"><div class="public-form-brand">${brandLogoHtml()}<strong>SmartPage</strong></div><p>Loading form...</p></div></main>`;
    }
    if (state.publicFormLoadError || !state.publicForm) {
      return `<main class="public-form-page"><div class="public-form-shell"><div class="public-form-brand">${brandLogoHtml()}<strong>SmartPage</strong></div><h1>Form unavailable</h1><p>${escapeHtml(state.publicFormLoadError || "This form is not accepting responses.")}</p></div></main>`;
    }
    const form = state.publicForm;
    if (state.publicFormHistoryOpen) return renderPublicFormHistory(form);
    if (state.publicFormStatus) {
      return `<main class="public-form-page"><div class="public-form-shell public-form-success"><div class="public-form-brand">${brandLogoHtml()}<strong>SmartPage</strong></div><h1>${state.publicFormSubmission && state.publicFormSubmission.was_edited ? "Response updated" : "Response submitted"}</h1><p>${escapeHtml(state.publicFormStatus)}</p><div class="public-form-success-actions">${form.history_edit_enabled ? '<button class="primary" data-action="public-form-edit">Edit this response</button><button class="button" data-action="public-form-history">Edit previous response</button>' : ""}<button class="button" data-action="public-form-another">Submit another response</button></div></div></main>`;
    }
    const fields = (form.fields || []).filter((field) => !field.hidden);
    return `
      <main class="public-form-page">
        <div class="public-form-shell">
          <div class="public-form-brand">${brandLogoHtml()}<strong>SmartPage</strong></div>
          <header class="public-form-header">
            <h1>${escapeHtml(form.name)}</h1>
            ${form.description ? `<p>${escapeHtml(form.description)}</p>` : ""}
            ${state.publicFormEditing ? `<span class="form-publish-pill published">Editing your response</span>` : ""}
            ${state.currentUser ? `<p class="public-form-identity">Your response will be recorded as <strong>${escapeHtml(state.currentUser.email || displayUserName(state.currentUser))}</strong>.</p>` : ""}
            ${form.history_edit_enabled ? '<button type="button" class="button public-form-history-button" data-action="public-form-history">Edit previous response</button>' : ""}
          </header>
          <form class="public-form" data-public-form>
            ${fields
              .map(
                (field) => `
                  <div class="public-form-field">
                    <span>${escapeHtml(field.label)}${field.required ? '<b aria-label="required">*</b>' : ""}</span>
                    ${field.help_text ? `<small>${escapeHtml(field.help_text)}</small>` : ""}
                    ${renderPublicFormControl(field)}
                  </div>
                `
              )
              .join("")}
            ${state.publicFormError ? `<div class="action-dialog-error">${escapeHtml(state.publicFormError)}</div>` : ""}
            <div class="public-form-submit-actions">
              ${state.publicFormEditing ? `<button class="button" type="button" data-action="public-form-edit-cancel">Cancel editing</button>` : ""}
              <button class="primary public-form-submit" type="submit" ${state.busy ? "disabled" : ""}>${escapeHtml(state.publicFormEditing ? "Save corrections" : form.submit_button_label || "Submit")}</button>
            </div>
          </form>
        </div>
      </main>
    `;
  }

  async function loadPublicForm() {
    state.publicFormLoading = true;
    state.publicFormLoadError = "";
    state.publicFormError = "";
    state.publicFormStatus = "";
    state.publicFormSubmission = null;
    state.publicFormEditing = false;
    state.publicFormDraftValues = {};
    state.publicFormHistory = [];
    state.publicFormHistoryOpen = false;
    state.publicFormHistoryError = "";
    render();
    try {
      state.publicForm = await request(`/api/forms/public/${encodeURIComponent(publicFormToken)}`);
    } catch (error) {
      state.publicFormLoadError = error instanceof Error ? error.message : "This form is unavailable.";
    } finally {
      state.publicFormLoading = false;
      render();
    }
  }

  async function loadPublicFormHistory() {
    if (!state.publicForm) return;
    state.publicFormHistoryOpen = true;
    state.publicFormHistoryLoading = true;
    state.publicFormHistoryError = "";
    state.publicFormError = "";
    render();
    try {
      state.publicFormHistory = await request(
        `/api/forms/public/${encodeURIComponent(publicFormToken)}/submissions/mine`
      );
    } catch (error) {
      state.publicFormHistoryError = error instanceof Error ? error.message : "Your response history could not be loaded.";
    } finally {
      state.publicFormHistoryLoading = false;
      render();
    }
  }

  function startHistoricalFormEdit(submissionId) {
    const submission = state.publicFormHistory.find((candidate) => candidate.id === submissionId);
    if (!submission) return;
    state.publicFormSubmission = submission;
    state.publicFormDraftValues = { ...(submission.values || {}) };
    state.publicFormEditing = true;
    state.publicFormHistoryOpen = false;
    state.publicFormStatus = "";
    state.publicFormError = "";
    render();
  }

  async function submitPublicForm(formElement) {
    if (!state.publicForm) return;
    let invalidDateControl = null;
    for (const control of formElement.querySelectorAll("[data-public-date-format]")) {
      const format = control.dataset.publicDateFormat || "MM/YY";
      control.setCustomValidity("");
      const pattern = new RegExp(`^(?:${strictDateInputPattern(format)})$`);
      if (control.value && !pattern.test(control.value)) {
        control.setCustomValidity(`Enter the date exactly as ${format}.`);
        invalidDateControl = control;
        break;
      }
    }
    if (invalidDateControl || !formElement.reportValidity()) {
      (invalidDateControl || formElement.querySelector(":invalid"))?.focus();
      return;
    }
    const values = {};
    for (const field of (state.publicForm.fields || []).filter((candidate) => !candidate.hidden)) {
      const controls = Array.from(formElement.querySelectorAll(`[data-public-field="${field.column_id}"]`));
      if (!controls.length) continue;
      const controlType = effectiveFormControlType(field);
      if (controlType === "checkboxes" && controls.some((control) => control.hasAttribute("data-public-checkbox-choice"))) {
        values[field.column_id] = controls.filter((control) => control.checked).map((control) => control.value);
      } else if (controlType === "checkboxes") {
        values[field.column_id] = controls[0].checked;
      } else {
        values[field.column_id] = controls[0].value;
      }
    }
    const editingSubmission = state.publicFormEditing ? state.publicFormSubmission : null;
    state.publicFormDraftValues = values;
    state.busy = true;
    state.publicFormError = "";
    render();
    try {
      const submissionPath = editingSubmission
        ? `/api/forms/public/${encodeURIComponent(publicFormToken)}/submissions/${encodeURIComponent(editingSubmission.id)}`
        : `/api/forms/public/${encodeURIComponent(publicFormToken)}/submissions`;
      const result = await request(submissionPath, {
        method: editingSubmission ? "PATCH" : "POST",
        body: JSON.stringify({ values })
      });
      state.publicFormSubmission = { ...result, was_edited: Boolean(editingSubmission) };
      state.publicFormHistory = [
        state.publicFormSubmission,
        ...state.publicFormHistory.filter((submission) => submission.id !== result.id)
      ];
      state.publicFormDraftValues = result.values || values;
      state.publicFormEditing = false;
      state.publicFormStatus = editingSubmission
        ? "Your corrections were saved to the sheet."
        : result.confirmation_message || "Your response was submitted.";
    } catch (error) {
      state.publicFormError = error instanceof Error ? error.message : "Your response could not be submitted.";
    } finally {
      state.busy = false;
      render();
    }
  }

  function renderFormsPanel() {
    const disabled = !state.grid || state.busy ? "disabled" : "";
    return `
      <button class="primary" data-action="form-create" ${disabled}>Create form</button>
      <button class="button" data-action="form-manage" ${disabled}>Manage forms (${state.forms.length})</button>
      <span class="formula-help">Publish a sheet-backed form for structured data entry.</span>
    `;
  }

  function automationColumnOptions(selectedColumnId, firstLabel = "Any column") {
    const options = [`<option value="">${escapeHtml(firstLabel)}</option>`];
    if (state.grid) {
      for (const column of visibleColumns()) {
        options.push(
          `<option value="${column.id}" ${column.id === selectedColumnId ? "selected" : ""}>${escapeHtml(column.name)}</option>`
        );
      }
    }
    return options.join("");
  }

  function automationEventLabel(eventType) {
    return {
      cell_changed: "Cell changes",
      row_added: "Row is added",
      sync_completed: "Sync completes",
      sync_failed: "Sync fails",
      scheduled: "Scheduled"
    }[eventType] || eventType;
  }

  function renderAutomationEmailStatus() {
    const status = state.automationEmailStatus;
    if (!status) return "";
    const ready = Boolean(status.configured);
    const missing = Array.isArray(status.missing) && status.missing.length ? status.missing.join(", ") : "";
    const provider = String(status.provider || "smtp").toUpperCase();
    const providerDetail =
      provider === "GRAPH"
        ? "Microsoft Graph"
        : provider === "DATABRICKS_OUTBOX" || provider === "OUTBOX"
          ? "Databricks email outbox"
          : `${escapeHtml(status.host || "SMTP")}:${escapeHtml(status.port || "")}`;
    return `
      <div class="automation-email-status ${ready ? "ready" : "missing"}">
        <strong>${ready ? `Email ready (${provider})` : `Email not configured (${provider})`}</strong>
        <span>${escapeHtml(status.message || "")}</span>
        ${
          ready
            ? `<span>${escapeHtml(status.from_name || "SmartPage Automation")} via ${providerDetail}</span>`
            : `<span>Missing: ${escapeHtml(missing || "SMTP credentials")}</span>`
        }
      </div>
    `;
  }

  function renderAutomationPanel() {
    const disabled = !state.grid || state.busy ? "disabled" : "";
    const rules = state.automations || [];
    const ruleList = rules.length
      ? rules
          .map(
            (rule) => `
              <div class="automation-rule">
                <label class="automation-toggle" title="${rule.enabled ? "Disable automation" : "Enable automation"}">
                  <input type="checkbox" data-action="automation-toggle" data-automation-id="${rule.id}" ${rule.enabled ? "checked" : ""} ${disabled} />
                  <span>${escapeHtml(rule.name)}</span>
                </label>
                <span class="automation-rule-meta">${escapeHtml(automationRuleMeta(rule))}</span>
                <span class="automation-rule-status">${escapeHtml(rule.last_status || "not run")}</span>
                <button class="button" data-action="automation-edit" data-automation-id="${rule.id}" ${disabled}>Edit</button>
                <button class="button" data-action="automation-test" data-automation-id="${rule.id}" ${disabled}>Test email</button>
                <button class="icon" data-action="automation-delete" data-automation-id="${rule.id}" title="Delete automation" ${disabled}>x</button>
              </div>
            `
          )
          .join("")
      : `<span class="automation-empty">No automations yet</span>`;
    return `
      <div class="automation-panel">
        ${renderAutomationEmailStatus()}
        <div class="automation-builder">
          <button class="primary" data-action="automation-open-builder" ${disabled}>Create new automation</button>
          <button class="button" data-action="automation-manage" ${disabled}>Manage automations (${rules.length})</button>
          <span class="automation-empty">Build live or scheduled email flows for this sheet.</span>
        </div>
        <div class="automation-rules">${ruleList}</div>
        ${state.automationStatus ? `<span class="automation-status">${escapeHtml(state.automationStatus)}</span>` : ""}
      </div>
    `;
  }

  function renderRibbonPanel() {
    const sortControl = `
      <select class="select" data-action="sort">
        <option value="">Sort</option>
        ${
          state.grid
            ? visibleColumns()
                .map(
                  (column) =>
                    `<option value="${column.id}" ${column.id === state.sortColumnId ? "selected" : ""}>${escapeHtml(column.name)}</option>`
                )
                .join("")
            : ""
        }
      </select>
      <select class="select compact-select" data-action="sort-direction" ${!state.sortColumnId ? "disabled" : ""}>
        <option value="asc" ${state.sortDirection === "asc" ? "selected" : ""}>Ascending</option>
        <option value="desc" ${state.sortDirection === "desc" ? "selected" : ""}>Descending</option>
      </select>
    `;
    const viewControl = `
      <select class="select" data-action="view" ${!state.grid ? "disabled" : ""}>
        <option value="">Default view</option>
        ${
          state.grid
            ? state.grid.views
                .map(
                  (view) =>
                    `<option value="${view.id}" ${view.id === state.activeViewId ? "selected" : ""}>${escapeHtml(view.name)}</option>`
                )
                .join("")
            : ""
        }
      </select>
    `;
    const bulkInsertControls = `
      <div class="bulk-add-group">
        <input class="count-input" type="number" min="1" max="200" value="1" data-action="column-count" title="Columns to add" aria-label="Columns to add" ${!state.grid || state.busy ? "disabled" : ""} />
        <button class="button" data-action="add-column" ${!state.grid || state.busy ? "disabled" : ""}>Add columns</button>
      </div>
      <div class="bulk-add-group">
        <input class="count-input" type="number" min="1" max="500" value="5" data-action="row-count" title="Rows to add" aria-label="Rows to add" ${!state.grid || state.busy ? "disabled" : ""} />
        <button class="button" data-action="add-rows" ${!state.grid || state.busy ? "disabled" : ""}>Add rows</button>
      </div>
    `;
    if (state.ribbonTab === "insert") {
      return `
        <button class="button" data-action="new-sheet" ${state.busy ? "disabled" : ""}>New sheet</button>
        ${bulkInsertControls}
        <span class="ribbon-divider"></span>
        <button class="button" data-action="new-workspace">New workspace</button>
        <button class="button" data-action="new-project-active" ${!state.workspaces.length ? "disabled" : ""}>New project</button>
      `;
    }
    if (state.ribbonTab === "formulas") {
      const disabled = !state.activeCell || state.busy ? "disabled" : "";
      return `
        <span class="formula-group-label">Insert function</span>
        ${formulaSnippets
          .filter((formula) =>
            [
              "SUM",
              "AVG",
              "COUNT",
              "Today",
              "Time",
              "Now",
              "Date format",
              "Year",
              "Month",
              "Day",
              "Hour",
              "Minute",
              "Second",
              "Concat",
              "IF"
            ].includes(formula.label)
          )
          .map(
            (formula) =>
              `<button class="button formula-snippet-button" data-action="insert-formula" data-formula-snippet="${escapeHtml(
                formula.snippet
              )}" data-cursor-offset="${formula.cursorOffset}" title="${escapeHtml(formula.description)}" ${disabled}>${escapeHtml(formula.label)}</button>`
          )
          .join("")}
        <span class="ribbon-divider"></span>
        <span class="formula-help">Click a cell while editing a formula to insert its reference.</span>
      `;
    }
    if (state.ribbonTab === "ai") {
      const disabled = !state.grid || state.busy ? "disabled" : "";
      const aiInfo = state.aiInfo;
      const aiInfoText = aiInfo
        ? `${aiInfo.configured ? "Ready" : "Not configured"} - ${aiInfo.model || "AI model"}`
        : "AI status unavailable";
      const aiInfoTitle = aiInfo
        ? `${aiInfo.message || ""} Provider: ${aiInfo.provider || "AI"}. API style: ${aiInfo.api_style || "auto"}.`
        : "AI status could not be loaded.";
      return `
        <div class="ai-command-group">
          <select class="select compact-select" data-action="ai-mode" ${disabled}>
            <option value="formula" ${state.aiMode === "formula" ? "selected" : ""}>Formula</option>
            <option value="agent" ${state.aiMode === "agent" ? "selected" : ""}>Action</option>
          </select>
          <input class="search ai-prompt" value="${escapeHtml(state.aiPrompt)}" placeholder="Ask AI" data-action="ai-prompt" ${disabled} />
          <button class="primary" data-action="ai-run" data-ai-mode="${state.aiMode}" ${disabled || !state.activeCell ? "disabled" : ""}>Run</button>
          <button class="button" data-action="ai-run-formula" ${disabled || !state.activeCell ? "disabled" : ""}>Formula</button>
          <button class="button" data-action="ai-run-agent" ${disabled ? "disabled" : ""}>Action</button>
        </div>
        <span class="ai-model-pill ${aiInfo && aiInfo.configured ? "ready" : "missing"}" title="${escapeHtml(aiInfoTitle)}">${escapeHtml(aiInfoText)}</span>
        ${state.aiStatus ? `<span class="ai-status">${escapeHtml(state.aiStatus)}</span>` : ""}
      `;
    }
    if (state.ribbonTab === "data") {
      const findDisabled = !state.grid || state.busy ? "disabled" : "";
      return `
        <input class="search" value="${escapeHtml(state.search)}" placeholder="Search" data-action="search" />
        <div class="find-replace">
          <input class="search find-input" value="${escapeHtml(state.findText)}" placeholder="Find" data-action="find-text" ${findDisabled} />
          <input class="search find-input" value="${escapeHtml(state.replaceText)}" placeholder="Replace" data-action="replace-text" ${findDisabled} />
          <button class="button" data-action="find-next" title="Find next" ${findDisabled}>Find</button>
          <button class="button" data-action="replace-current" title="Replace current match" ${findDisabled}>Replace</button>
          <button class="button" data-action="replace-all" title="Replace all matches" ${findDisabled}>All</button>
        </div>
        ${sortControl}
        ${viewControl}
        <button class="button" data-action="open-filters" ${!state.grid || state.busy ? "disabled" : ""}>Filters...</button>
        <button class="button" data-action="clear-filters" ${!state.search && !activeFilterCount() ? "disabled" : ""}>Clear filters</button>
        <button class="button" data-action="save-view" ${!state.grid || state.busy ? "disabled" : ""}>Save view</button>
        <button class="button" data-action="import-data" data-import-mode="current" ${!state.grid || state.busy ? "disabled" : ""}>Import into sheet</button>
        <button class="button" data-action="import-data-new" data-import-mode="new" ${state.busy ? "disabled" : ""}>Import as new sheet</button>
        <button class="button" data-action="import-databricks" ${state.busy ? "disabled" : ""}>Load catalog sheets</button>
        <input class="hidden" type="file" accept=".csv,text/csv,.xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" data-action="file-input" data-import-mode="current" />
      `;
    }
    if (state.ribbonTab === "forms") {
      return renderFormsPanel();
    }
    if (state.ribbonTab === "automations") {
      return renderAutomationPanel();
    }
    if (state.ribbonTab === "view") {
      return `
        <button class="button" data-action="toggle-sidebar">${state.sidebarHidden ? "Show pane" : "Hide pane"}</button>
        <button class="button" data-action="toggle-pin">${state.sidebarPinned ? "Unpin pane" : "Pin pane"}</button>
        <button class="button ${state.freezeFirstColumn ? "active" : ""}" data-action="toggle-freeze-first-column" ${!state.grid ? "disabled" : ""}>${state.freezeFirstColumn ? "Unfreeze first column" : "Freeze first column"}</button>
        <button class="button" data-action="unhide-columns" ${!state.grid || state.busy ? "disabled" : ""}>Unhide columns</button>
        <button class="button" data-action="unhide-rows" ${!state.grid || state.busy ? "disabled" : ""}>Unhide rows</button>
        ${viewControl}
        <button class="button" data-action="save-view" ${!state.grid || state.busy ? "disabled" : ""}>Save view</button>
      `;
    }
    if (state.ribbonTab === "export") {
      return `
        <button class="button" data-action="export-csv" ${!state.grid ? "disabled" : ""}>Export CSV</button>
        <button class="button" data-action="export-xlsx" ${!state.grid ? "disabled" : ""}>Export Excel</button>
        <button class="button" data-action="export-pdf" ${!state.grid ? "disabled" : ""}>Export PDF</button>
        <span class="ribbon-divider"></span>
        <button class="primary" data-action="sync" title="Sync (Ctrl/Cmd+S)" ${!state.grid || state.busy ? "disabled" : ""}>Sync</button>
      `;
    }
    const formattingState = selectedFormattingState();
    return `
      <input class="search" value="${escapeHtml(state.search)}" placeholder="Search" data-action="search" />
      ${sortControl}
      <button class="${formatButtonClass("bold", formattingState)}" data-action="format-bold" ${!state.activeCell || state.busy ? "disabled" : ""} title="Bold (Ctrl/Cmd+B)">B</button>
      <button class="${formatButtonClass("italic", formattingState)}" data-action="format-italic" ${!state.activeCell || state.busy ? "disabled" : ""} title="Italic (Ctrl/Cmd+I)"><em>I</em></button>
      <button class="${formatButtonClass("underline", formattingState)}" data-action="format-underline" ${!state.activeCell || state.busy ? "disabled" : ""} title="Underline (Ctrl/Cmd+U)"><u>U</u></button>
      ${renderColorSwatches("textColor", textColorSwatches, formattingState.textColor)}
      ${renderColorSwatches("backgroundColor", fillColorSwatches, formattingState.backgroundColor)}
      ${renderAlignmentControls(formattingState.horizontalAlign)}
      <button class="button ${formattingState.wrapText ? "active" : ""}" data-action="format-wrap" ${!state.activeCell || state.busy ? "disabled" : ""} title="Wrap text">Wrap text</button>
      <button class="button" data-action="clear-formatting" ${!state.activeCell || state.busy ? "disabled" : ""} title="Clear formatting">Clear format</button>
      <span class="ribbon-divider"></span>
      ${bulkInsertControls}
    `;
  }

  function renderRibbon() {
    return `
      <div class="ribbon">
        <div class="ribbon-head">
          <div class="ribbon-quick">${renderHistoryControls()}</div>
          <div class="ribbon-tabs">${ribbonTabs.map(renderRibbonButton).join("")}</div>
        </div>
        <div class="ribbon-panel">${renderRibbonPanel()}</div>
      </div>
    `;
  }

  function renderFormulaBar() {
    const data = activeCellData();
    const value = data ? rawValue(data.cell) : "";
    const address = selectedAddressLabel();
    return `
      <div class="formula-bar">
        <input class="address-box" value="${escapeHtml(address)}" data-original="${escapeHtml(address)}" data-action="address-box" title="Go to cell" ${!data || state.busy ? "disabled" : ""} />
        <span class="formula-prefix">fx</span>
        <input class="formula-input" value="${escapeHtml(value)}" data-original="${escapeHtml(value)}" data-action="formula-bar" ${!data || state.busy ? "disabled" : ""} />
      </div>
    `;
  }

  function unityCatalogTablePath(sheet) {
    if (state.syncTarget && (!sheet || state.syncTarget.sheet_id === sheet.id)) {
      return state.syncTarget.qualified_table_name || state.syncTarget.table_name || "";
    }
    if (!sheet || !sheet.databricks_table_name) return "";
    return `your_catalog.smartpage.${sheet.databricks_table_name}`;
  }

  function unityCatalogTableLabel(sheet) {
    if (state.syncTarget && (!sheet || state.syncTarget.sheet_id === sheet.id)) {
      return state.syncTarget.persisted_table_name ? "Unity Catalog table" : "Next Unity Catalog table";
    }
    return sheet && sheet.databricks_table_name ? "Unity Catalog table" : "";
  }

  function syncAuthModeLabel(sheet) {
    if (state.syncTarget && (!sheet || state.syncTarget.sheet_id === sheet.id) && state.syncTarget.auth_mode) {
      return state.syncTarget.auth_mode;
    }
    return "";
  }

  function render() {
    hideFormulaSuggestions();
    if (publicFormToken) {
      root.innerHTML = renderPublicFormPage();
      return;
    }
    const activeSheet = state.grid
      ? state.grid.sheet
      : state.sheets.find((sheet) => sheet.id === state.selectedSheetId);
    const ucTablePath = unityCatalogTablePath(activeSheet);
    const ucTableLabel = unityCatalogTableLabel(activeSheet);
    const syncAuthMode = syncAuthModeLabel(activeSheet);
    const tenantLabel = state.currentUser ? state.currentUser.tenant_name : "Local Workspace";
    root.innerHTML = `
      <div class="shell ${state.sidebarHidden ? "sidebar-hidden" : ""} ${state.sidebarPinned ? "sidebar-pinned" : "sidebar-unpinned"}">
        <aside class="sidebar">
          <div class="brand">
            <div class="brand-name">
              ${brandLogoHtml()}
              <h1>SmartPage</h1>
            </div>
            <div class="pane-actions">
              <button class="mini-icon" data-action="toggle-pin" title="${state.sidebarPinned ? "Unpin pane" : "Pin pane"}">${state.sidebarPinned ? "Pin" : "Unpin"}</button>
              <button class="mini-icon" data-action="toggle-sidebar" title="Hide pane">Hide</button>
            </div>
          </div>
          <button class="primary" data-action="new-sheet" ${state.busy ? "disabled" : ""}>+ New sheet</button>
          <button class="button full-width" data-action="new-workspace">+ Workspace</button>
          <div class="sheet-list">${renderSheetList()}</div>
        </aside>
        <main class="workspace">
          <header class="topbar">
            <div class="topbar-left">
              ${state.sidebarHidden ? `<button class="sidebar-reveal" data-action="toggle-sidebar">Show sheets</button>` : ""}
              <div class="title">
                <input class="sheet-name-input" value="${escapeHtml(activeSheet ? activeSheet.name : "No sheet selected")}" data-original="${escapeHtml(activeSheet ? activeSheet.name : "")}" ${!activeSheet ? "disabled" : ""} />
                <span>${ucTablePath ? escapeHtml(ucTableLabel) : escapeHtml(tenantLabel)}</span>
                ${ucTablePath ? `<span class="uc-table" title="${escapeHtml(ucTablePath)}">${escapeHtml(ucTablePath)}</span>` : ""}
                ${syncAuthMode ? `<span class="uc-table" title="Databricks sync identity">Auth: ${escapeHtml(syncAuthMode)}</span>` : ""}
              </div>
            </div>
            <div class="meta live-users" data-live-status>
              <span class="live-dot ${state.connected ? "online" : ""}"></span>
              <span>${state.connected ? "Live" : "Offline"} - ${escapeHtml(activeSheet ? activeSheet.sync_status : "idle")}</span>
              ${renderPresenceUsers()}
            </div>
          </header>
          ${renderRibbon()}
          ${renderFormulaBar()}
          ${state.error ? `<div class="banner">${escapeHtml(state.error)}</div>` : ""}
          <section class="grid-shell">${renderGrid()}</section>
        </main>
      </div>
      ${renderContextMenu()}
      ${renderActionDialog()}
      ${renderAccessDialog()}
      ${renderSyncToast()}
    `;
    restoreGridScrollFromState();
  }

  root.addEventListener("click", (event) => {
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "dialog-cancel") {
      if (target.classList.contains("action-dialog-backdrop") && event.target !== target) return;
      event.preventDefault();
      closeActionDialog(null);
      return;
    }
    if (action === "access-dialog-close") {
      if (target.classList.contains("action-dialog-backdrop") && event.target !== target) return;
      event.preventDefault();
      state.accessDialog = null;
      render();
      return;
    }
    if (action === "add-dropdown-choice") {
      event.preventDefault();
      addDropdownDialogChoice();
      return;
    }
    if (action === "remove-dropdown-choice") {
      event.preventDefault();
      removeDropdownDialogChoice(Number(target.dataset.choiceIndex) || 0);
      return;
    }
    if (action === "access-user-search") {
      event.preventDefault();
      refreshAccessUsers();
      return;
    }
    if (action === "access-grant-save") {
      event.preventDefault();
      saveAccessGrant();
      return;
    }
    if (action === "access-link-copy") {
      event.preventDefault();
      copyAccessShareLink();
      return;
    }
    if (action === "access-share-send") {
      event.preventDefault();
      shareAccessWithRecipients();
      return;
    }
    if (action === "access-grant-delete") {
      event.preventDefault();
      deleteAccessGrant(target.dataset.grantId);
      return;
    }
    if (action === "access-user-select") {
      event.preventDefault();
      const input = root.querySelector('[data-action="access-email"]');
      if (input) input.value = target.dataset.email || "";
      if (state.accessDialog) {
        state.accessDialog.query = target.dataset.email || "";
      }
      closeAccessPicker();
      return;
    }
    if (action === "access-share-user-select") {
      event.preventDefault();
      const input = root.querySelector('[data-action="access-share-recipients"]');
      const nextValue = addShareRecipient(input ? input.value : state.accessDialog?.shareRecipients || "", target.dataset.email || "");
      if (input) {
        input.value = nextValue;
        input.focus();
      }
      if (state.accessDialog) {
        state.accessDialog.shareRecipients = nextValue;
        state.accessDialog.query = "";
      }
      setAccessPickerOpen("share");
      scheduleAccessUserSearch("");
      return;
    }
    if (action === "add-filter-rule") {
      event.preventDefault();
      addFilterRuleToDialog();
      return;
    }
    if (action === "remove-filter-rule") {
      event.preventDefault();
      removeFilterRuleFromDialog(Number(target.dataset.filterRuleIndex) || 0);
      return;
    }
    if (action === "add-automation-condition") {
      event.preventDefault();
      const form = target.closest("[data-dialog-form]");
      if (form) {
        updateAutomationFlowDraftFromForm(form, (automation) => {
          const config = automation.action_config || {};
          const conditions = Array.isArray(config.conditions) ? config.conditions : [];
          automation.action_config = {
            ...config,
            conditions: [...conditions, { column_id: "", operator: "equals", value: "" }]
          };
        });
      }
      return;
    }
    if (action === "remove-automation-condition") {
      event.preventDefault();
      const form = target.closest("[data-dialog-form]");
      if (form) {
        updateAutomationFlowDraftFromForm(form, (automation) => {
          const config = automation.action_config || {};
          const conditions = Array.isArray(config.conditions) ? [...config.conditions] : [];
          const index = Number(target.dataset.conditionIndex) || 0;
          conditions.splice(index, 1);
          automation.action_config = {
            ...config,
            conditions: conditions.length ? conditions : [{ column_id: "", operator: "any", value: "" }]
          };
        });
      }
      return;
    }
    if (action === "rename-workspace" || action === "rename-project") return;
    const contextActions = new Set([
      "set-column-type",
      "copy-cell-ref",
      "copy-cell-value",
      "cut-cell-value",
      "paste-cell-value",
      "fill-cell-down",
      "fill-cell-right",
      "sort-column",
      "clear-column-sort",
      "filter-column",
      "clear-column-filter",
      "edit-column-choices",
      "insert-column-left",
      "insert-column-right",
      "duplicate-column",
      "clear-column-values",
      "hide-column",
      "delete-column",
      "clear-cell",
      "format-cell-bold",
      "format-cell-italic",
      "format-cell-underline",
      "format-cell-wrap",
      "clear-cell-formatting",
      "insert-row-above",
      "insert-row-below",
      "duplicate-row",
      "hide-row",
      "clear-row",
      "delete-row",
      "select-sheet-menu",
      "share-sheet-menu",
      "manage-forms-sheet-menu",
      "open-access-sheet-menu",
      "rename-sheet-menu",
      "duplicate-sheet-menu",
      "delete-sheet-menu",
      "new-project-workspace-menu",
      "share-workspace-menu",
      "open-access-workspace-menu",
      "rename-workspace-menu",
      "delete-workspace-menu",
      "new-sheet-project-menu",
      "share-project-menu",
      "open-access-project-menu",
      "rename-project-menu",
      "delete-project-menu"
    ]);
    const menuTriggerActions = new Set(["sheet-menu", "workspace-menu", "project-menu"]);
    if (!contextActions.has(action) && !menuTriggerActions.has(action) && state.contextMenu) {
      state.contextMenu = null;
      render();
      return;
    }
    if (
      [
        "select-sheet-menu",
        "manage-forms-sheet-menu",
        "open-access-sheet-menu",
        "rename-sheet-menu",
        "duplicate-sheet-menu",
        "delete-sheet-menu",
        "new-project-workspace-menu",
        "share-workspace-menu",
        "open-access-workspace-menu",
        "rename-workspace-menu",
        "delete-workspace-menu",
        "new-sheet-project-menu",
        "share-project-menu",
        "open-access-project-menu",
        "rename-project-menu",
        "delete-project-menu",
        "share-sheet-menu"
      ].includes(action)
    ) {
      const menu = state.contextMenu ? { ...state.contextMenu } : null;
      state.contextMenu = null;
      render();
      if (!menu) return;
      if (action === "select-sheet-menu") selectSheet(menu.sheetId);
      if (action === "share-sheet-menu") openAccessDialog("sheet", menu.sheetId, menu.name);
      if (action === "manage-forms-sheet-menu") {
        if (state.selectedSheetId === menu.sheetId) openFormManager();
        else selectSheet(menu.sheetId).then(() => openFormManager());
      }
      if (action === "open-access-sheet-menu") openAccessDialog("sheet", menu.sheetId, menu.name);
      if (action === "rename-sheet-menu") renameSheetFromSidebar(menu.sheetId);
      if (action === "duplicate-sheet-menu") duplicateSheet(menu.sheetId);
      if (action === "delete-sheet-menu") deleteSheetFromSidebar(menu.sheetId);
      if (action === "new-project-workspace-menu") createProject(menu.workspaceId);
      if (action === "share-workspace-menu") openAccessDialog("workspace", menu.workspaceId, menu.name);
      if (action === "open-access-workspace-menu") openAccessDialog("workspace", menu.workspaceId, menu.name);
      if (action === "rename-workspace-menu") renameWorkspace(menu.workspaceId);
      if (action === "delete-workspace-menu") deleteWorkspaceFromSidebar(menu.workspaceId);
      if (action === "new-sheet-project-menu") createSheetInProject(menu.projectId);
      if (action === "share-project-menu") openAccessDialog("project", menu.projectId, menu.name);
      if (action === "open-access-project-menu") openAccessDialog("project", menu.projectId, menu.name);
      if (action === "rename-project-menu") renameProject(menu.workspaceId, menu.projectId);
      if (action === "delete-project-menu") deleteProjectFromSidebar(menu.workspaceId, menu.projectId);
      return;
    }
    if (action === "new-sheet") createSheet();
    if (action === "undo") undoLastChange();
    if (action === "redo") redoLastChange();
    if (action === "select-sheet") selectSheet(target.dataset.sheetId);
    if (action === "sheet-menu") openSheetMenu(target.dataset.sheetId, target);
    if (action === "workspace-menu") openWorkspaceMenu(target.dataset.workspaceId, target);
    if (action === "project-menu") openProjectMenu(target.dataset.workspaceId, target.dataset.projectId, target);
    if (action === "set-ribbon-tab") {
      state.ribbonTab = target.dataset.tab || "home";
      render();
      if (state.ribbonTab === "forms") {
        loadForms()
          .then(() => render())
          .catch((error) => {
            state.error = error instanceof Error ? error.message : "Saved forms could not be loaded.";
            render();
          });
      }
    }
    if (action === "toggle-sidebar") {
      state.sidebarHidden = !state.sidebarHidden;
      render();
    }
    if (action === "toggle-pin") {
      state.sidebarPinned = !state.sidebarPinned;
      if (state.sidebarPinned) state.sidebarHidden = false;
      render();
    }
    if (action === "toggle-workspace-group") toggleSidebarWorkspace(target.dataset.workspaceId);
    if (action === "toggle-project-group") toggleSidebarProject(target.dataset.projectId);
    if (action === "toggle-freeze-first-column") {
      state.freezeFirstColumn = !state.freezeFirstColumn;
      render();
    }
    if (action === "new-workspace") createWorkspace();
    if (action === "new-project") createProject(target.dataset.workspaceId);
    if (action === "new-project-active") {
      const workspaceId = workspaceIdForProject(activeProjectId());
      if (workspaceId) createProject(workspaceId);
    }
    if (action === "new-sheet-project") createSheetInProject(target.dataset.projectId);
    if (action === "unhide-columns") unhideAllColumns();
    if (action === "unhide-rows") unhideAllRows();
    if (action === "add-column") {
      addColumns(Number(root.querySelector('[data-action="column-count"]')?.value) || 1);
    }
    if (action === "add-rows") {
      addRows(Number(root.querySelector('[data-action="row-count"]')?.value) || 5);
    }
    if (action === "save-view") saveView();
    if (action === "open-filters") openFilterDialog();
    if (action === "clear-filters") clearAllFilters();
    if (action === "find-next") focusFindMatch(1);
    if (action === "replace-current") replaceCurrentMatch();
    if (action === "replace-all") replaceAllMatches();
    if (action === "set-column-type") setColumnType(target.dataset.columnId, target.dataset.type);
    if (action === "edit-column-choices") editColumnChoices(target.dataset.columnId);
    if (action === "sort-column") setColumnSort(target.dataset.columnId, target.dataset.direction);
    if (action === "clear-column-sort") clearColumnSort(target.dataset.columnId);
    if (action === "filter-column") setColumnFilter(target.dataset.columnId, target.dataset.columnName);
    if (action === "clear-column-filter") clearColumnFilter(target.dataset.columnId);
    if (action === "insert-column-left") insertColumnAt(Number(target.dataset.columnPosition), "left");
    if (action === "insert-column-right") insertColumnAt(Number(target.dataset.columnPosition), "right");
    if (action === "duplicate-column") duplicateColumn(target.dataset.columnId);
    if (action === "clear-column-values") clearColumnValues(target.dataset.columnId);
    if (action === "hide-column") hideContextColumn(target.dataset.columnId);
    if (action === "delete-column") deleteContextColumn(target.dataset.columnId);
    if (action === "copy-cell-ref") copyContextReference();
    if (action === "copy-cell-value") copyContextValue();
    if (action === "cut-cell-value") cutContextValue();
    if (action === "paste-cell-value") pasteContextValue();
    if (action === "fill-cell-down") fillContextCellDown();
    if (action === "fill-cell-right") fillContextCellRight();
    if (action === "clear-cell") clearContextCell();
    if (action === "format-cell-bold") formatContextCell("bold");
    if (action === "format-cell-italic") formatContextCell("italic");
    if (action === "format-cell-underline") formatContextCell("underline");
    if (action === "format-cell-wrap") formatContextCell("wrapText");
    if (action === "clear-cell-formatting") clearContextCellFormatting();
    if (action === "insert-row-above") insertContextRow("above");
    if (action === "insert-row-below") insertContextRow("below");
    if (action === "duplicate-row") duplicateContextRow();
    if (action === "hide-row") hideContextRow();
    if (action === "clear-row") clearContextRow();
    if (action === "delete-row") deleteContextRow();
    if (action === "insert-formula") {
      insertFormulaSnippet(target.dataset.formulaSnippet || "", Number(target.dataset.cursorOffset) || 0);
    }
    if (action === "ai-run") runAiCommand(target.dataset.aiMode || state.aiMode);
    if (action === "ai-run-formula") runAiCommand("formula");
    if (action === "ai-run-agent") runAiCommand("agent");
    if (action === "import-data" || action === "import-data-new" || action === "import-csv") {
      const input = root.querySelector('[data-action="file-input"]');
      if (input) {
        input.dataset.importMode = target.dataset.importMode || (action === "import-data-new" ? "new" : "current");
        input.click();
      }
    }
    if (action === "import-databricks") importDatabricksCatalog();
    if (action === "form-create") createSheetForm();
    if (action === "form-manage") openFormManager();
    if (action === "form-edit") {
      const form = state.forms.find((candidate) => candidate.id === target.dataset.formId);
      if (form) openFormBuilder(form);
    }
    if (action === "form-delete") deleteSheetForm(target.dataset.formId);
    if (action === "form-copy-link") copyFormLink(target.dataset.formId);
    if (action === "form-open") {
      const form = state.forms.find((candidate) => candidate.id === target.dataset.formId) || state.actionDialog?.form;
      if (form && form.id === target.dataset.formId) window.open(formShareUrl(form), "_blank", "noopener");
    }
    if (action === "form-field-up") moveFormField(target.dataset.columnId, -1);
    if (action === "form-field-down") moveFormField(target.dataset.columnId, 1);
    if (action === "form-field-add") addFormField();
    if (action === "form-field-remove") removeNewFormField(target.dataset.columnId);
    if (action === "public-form-another") {
      state.publicFormStatus = "";
      state.publicFormError = "";
      state.publicFormSubmission = null;
      state.publicFormEditing = false;
      state.publicFormDraftValues = {};
      render();
    }
    if (action === "public-form-history") loadPublicFormHistory();
    if (action === "public-form-history-close") {
      state.publicFormHistoryOpen = false;
      state.publicFormHistoryError = "";
      render();
    }
    if (action === "public-form-history-edit") startHistoricalFormEdit(target.dataset.submissionId);
    if (action === "public-form-edit" && state.publicFormSubmission) {
      state.publicFormStatus = "";
      state.publicFormError = "";
      state.publicFormEditing = true;
      state.publicFormDraftValues = { ...(state.publicFormSubmission.values || {}) };
      render();
    }
    if (action === "public-form-edit-cancel") {
      state.publicFormEditing = false;
      state.publicFormSubmission = null;
      state.publicFormDraftValues = {};
      state.publicFormError = "";
      render();
    }
    if (action === "automation-create" || action === "automation-open-builder") openAutomationBuilder();
    if (action === "automation-manage") openAutomationManager();
    if (action === "automation-edit") {
      const rule = state.automations.find((automation) => automation.id === target.dataset.automationId);
      if (rule) openAutomationBuilder(rule);
    }
    if (action === "automation-test") testAutomation(target.dataset.automationId);
    if (action === "automation-delete") deleteAutomation(target.dataset.automationId);
    if (action === "export-csv") exportCsv();
    if (action === "export-xlsx") exportXlsx();
    if (action === "export-pdf") exportPdf();
    if (action === "sync") syncSheet();
  });

  root.addEventListener("input", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (target?.matches("[data-public-date-format]")) target.setCustomValidity("");
    if (!target || !target.closest(".form-builder-dialog")) return;
    captureFormBuilderInput(target);
  });

  root.addEventListener("change", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    const builder = target && target.closest(".form-builder-dialog");
    if (builder) captureFormBuilderDraft(builder);
    if (builder && target?.matches('[data-form-control="history-enabled"]')) {
      const settings = builder.querySelector(".form-history-settings");
      const daysInput = builder.querySelector('[data-form-control="history-days"]');
      settings?.classList.toggle("disabled", !target.checked);
      if (daysInput) daysInput.disabled = !target.checked;
    }
    if (!target || !target.closest('[data-dialog-form]') || !target.closest('[data-form-builder-field]')) return;
    if (
      !target.dataset.formSourceControl &&
      !["control-type", "included", "new-column-type"].includes(target.dataset.formFieldControl)
    ) {
      return;
    }
    handleFormBuilderConfigurationChange(target).catch((error) => {
      if (state.actionDialog && state.actionDialog.kind === "form-builder") {
        state.actionDialog = {
          ...state.actionDialog,
          error: error instanceof Error ? error.message : "The form field could not be updated."
        };
        render();
      }
    });
  });

  root.addEventListener("submit", (event) => {
    const publicForm = event.target.closest("[data-public-form]");
    if (publicForm) {
      event.preventDefault();
      submitPublicForm(publicForm);
      return;
    }
    const form = event.target.closest("[data-dialog-form]");
    if (!form || !state.actionDialog) return;
    event.preventDefault();
    const dialog = state.actionDialog;
    if (dialog.kind === "confirm") {
      closeActionDialog(true);
      return;
    }
    if (dialog.kind === "filters") {
      applyFilterDialog(form);
      return;
    }
    if (dialog.kind === "dropdown-choices") {
      saveDropdownChoicesDialog(form);
      return;
    }
    if (dialog.kind === "automation-flow") {
      saveAutomationFlowDialog(form);
      return;
    }
    if (dialog.kind === "form-builder") {
      saveFormBuilder(form);
      return;
    }
    const input = form.querySelector("[data-dialog-input]");
    const value = input ? input.value.trim() : "";
    if (!value && dialog.required !== false) {
      showDialogError("Enter a name to continue.");
      return;
    }
    closeActionDialog(value);
  });

  root.addEventListener(
    "wheel",
    (event) => {
      const target = event.target instanceof Element ? event.target : null;
      const tableWrap = target && target.closest(".table-wrap");
      if (!tableWrap || !state.grid || event.ctrlKey || event.metaKey) return;
      if (!event.deltaY && !event.deltaX) return;
      const rows = visibleRows();
      const viewportHeight = tableWrap.clientHeight || state.gridViewportHeight;
      const maxScrollTop = Math.max(0, rowMetrics(rows).totalHeight - viewportHeight);
      const modeMultiplier =
        event.deltaMode === WheelEvent.DOM_DELTA_PAGE
          ? viewportHeight
          : event.deltaMode === WheelEvent.DOM_DELTA_LINE
            ? defaultRowHeight
            : 1;
      event.preventDefault();
      if (event.shiftKey && Math.abs(event.deltaY) >= Math.abs(event.deltaX)) {
        tableWrap.scrollLeft += event.deltaY * modeMultiplier * wheelScrollMultiplier;
        state.gridScrollLeft = tableWrap.scrollLeft;
        return;
      }
      const nextScrollTop = clamp(
        (Number(state.gridScrollTop) || tableWrap.scrollTop || 0) + event.deltaY * modeMultiplier * wheelScrollMultiplier,
        0,
        maxScrollTop
      );
      state.gridScrollTop = nextScrollTop;
      state.gridViewportHeight = viewportHeight;
      tableWrap.scrollTop = nextScrollTop;
      if (event.deltaX) {
        tableWrap.scrollLeft += event.deltaX * modeMultiplier;
        state.gridScrollLeft = tableWrap.scrollLeft;
      }
      if (!state.editingCell) {
        scheduleGridScrollRender();
      }
    },
    { capture: true, passive: false }
  );

  root.addEventListener(
    "scroll",
    (event) => {
      const target = event.target instanceof Element ? event.target : null;
      const tableWrap = target && target.classList.contains("table-wrap") ? target : null;
      if (!tableWrap || !state.grid) return;
      const rows = visibleRows();
      const viewportHeight = tableWrap.clientHeight || state.gridViewportHeight;
      const maxScrollTop = gridMaxScrollTop(tableWrap, rows);
      const nearBottom = tableWrap.scrollTop + viewportHeight >= tableWrap.scrollHeight - defaultRowHeight;
      state.gridScrollTop = nearBottom ? maxScrollTop : Math.min(tableWrap.scrollTop, maxScrollTop);
      state.gridScrollLeft = tableWrap.scrollLeft;
      state.gridViewportHeight = viewportHeight;
      if (state.editingCell) return;
      const nextWindow = virtualRowWindow(rows);
      if (nextWindow.start === state.gridVirtualStart && nextWindow.end === state.gridVirtualEnd) return;
      scheduleGridScrollRender();
    },
    true
  );

  root.addEventListener(
    "mousedown",
    (event) => {
      if (event.button !== 0 || !state.grid) return;
      const target = event.target instanceof Element ? event.target : null;
      const virtualScrollbar = target && target.closest(".virtual-scrollbar[data-scrollbar-axis='vertical']");
      if (virtualScrollbar) {
        const gridBody = virtualScrollbar.closest(".grid-body");
        const tableWrap = gridBody && gridBody.querySelector(".table-wrap");
        const track = virtualScrollbar.querySelector(".virtual-scrollbar-track");
        const thumb = virtualScrollbar.querySelector(".virtual-scrollbar-thumb");
        if (!tableWrap || !track || !thumb) return;
        event.preventDefault();
        event.stopPropagation();
        const rows = visibleRows();
        const metrics = verticalScrollbarMetrics(rows, tableWrap);
        const trackRect = track.getBoundingClientRect();
        const thumbRect = thumb.getBoundingClientRect();
        const isThumbDrag = Boolean(target.closest(".virtual-scrollbar-thumb"));
        const pointerOffset = isThumbDrag ? clamp(event.clientY - thumbRect.top, 0, thumbRect.height) : thumbRect.height / 2;
        scrollbarDrag = {
          mode: "virtual-vertical",
          pointerOffset,
          scrollbar: virtualScrollbar,
          tableWrap,
          track,
          trackTop: trackRect.top,
          trackHeight: trackRect.height,
          thumbHeight: metrics.thumbHeight,
          travel: Math.max(1, trackRect.height - metrics.thumbHeight)
        };
        virtualScrollbar.classList.add("dragging");
        setVirtualVerticalScroll(tableWrap, event, scrollbarDrag);
        scheduleGridScrollRender();
        const move = (moveEvent) => {
          if (!scrollbarDrag || scrollbarDrag.mode !== "virtual-vertical") return;
          setVirtualVerticalScroll(scrollbarDrag.tableWrap, moveEvent, scrollbarDrag);
          scheduleGridScrollRender();
        };
        const up = (upEvent) => {
          document.removeEventListener("mousemove", move);
          document.removeEventListener("mouseup", up);
          if (scrollbarDrag && scrollbarDrag.mode === "virtual-vertical") {
            setVirtualVerticalScroll(scrollbarDrag.tableWrap, upEvent, scrollbarDrag);
            scrollbarDrag.scrollbar.classList.remove("dragging");
          }
          scrollbarDrag = null;
          scheduleGridScrollRender();
        };
        document.addEventListener("mousemove", move);
        document.addEventListener("mouseup", up);
        return;
      }
      const tableWrap = target && target.closest(".table-wrap");
      if (!tableWrap) return;
      const mode = scrollbarHitTest(tableWrap, event);
      if (!mode) return;
      event.preventDefault();
      event.stopPropagation();
      scrollbarDrag = { mode };
      setScrollbarMappedScroll(tableWrap, event, mode);
      scheduleGridScrollRender();
      const move = (moveEvent) => {
        if (!scrollbarDrag) return;
        setScrollbarMappedScroll(tableWrap, moveEvent, scrollbarDrag.mode);
        scheduleGridScrollRender();
      };
      const up = (upEvent) => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        if (scrollbarDrag) {
          setScrollbarMappedScroll(tableWrap, upEvent, scrollbarDrag.mode);
        }
        scrollbarDrag = null;
        scheduleGridScrollRender();
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
    },
    true
  );

  root.addEventListener("dblclick", (event) => {
    const resizeHandle = event.target.closest(".resize-handle");
    if (resizeHandle) {
      event.preventDefault();
      event.stopPropagation();
      autoFitColumnWidth(resizeHandle.dataset.columnId);
      return;
    }
    const target = event.target.closest("[data-action]");
    if (!target) return;
    const action = target.dataset.action;
    if (action === "rename-workspace") {
      event.preventDefault();
      renameWorkspace(target.dataset.workspaceId);
    }
    if (action === "rename-project") {
      event.preventDefault();
      renameProject(target.dataset.workspaceId, target.dataset.projectId);
    }
  });

  root.addEventListener("dragstart", (event) => {
    const columnSelector = event.target.closest(".column-selector[data-column-id]");
    if (columnSelector && event.dataTransfer) {
      event.dataTransfer.setData("application/x-smartpage-column", columnSelector.dataset.columnId);
      event.dataTransfer.effectAllowed = "move";
      columnSelector.closest(".column-header").classList.add("column-dragging");
      return;
    }
    const rowHeader = event.target.closest("td.row-num[data-row-id]");
    if (rowHeader && !event.target.closest(".row-resize-handle") && event.dataTransfer) {
      event.dataTransfer.setData("application/x-smartpage-row", rowHeader.dataset.rowId);
      event.dataTransfer.effectAllowed = "move";
      rowHeader.classList.add("row-dragging");
      return;
    }
    const sheetButton = event.target.closest(".sheet-button[data-sheet-id]");
    if (!sheetButton || !event.dataTransfer) return;
    event.dataTransfer.setData("text/plain", sheetButton.dataset.sheetId);
    event.dataTransfer.effectAllowed = "move";
    sheetButton.classList.add("dragging");
  });

  root.addEventListener("dragend", () => {
    root.querySelectorAll(".dragging,.drop-active,.row-dragging,.row-drop-target,.column-dragging,.column-drop-target").forEach((element) => {
      element.classList.remove("dragging", "drop-active", "row-dragging", "row-drop-target", "column-dragging", "column-drop-target");
    });
  });

  root.addEventListener("dragover", (event) => {
    const columnTarget = event.target.closest("th.column-header[data-column-id]");
    if (
      columnTarget &&
      event.dataTransfer &&
      Array.from(event.dataTransfer.types || []).includes("application/x-smartpage-column")
    ) {
      event.preventDefault();
      root.querySelectorAll("th.column-drop-target").forEach((element) => {
        if (element !== columnTarget) element.classList.remove("column-drop-target");
      });
      columnTarget.classList.add("column-drop-target");
      event.dataTransfer.dropEffect = "move";
      return;
    }
    const rowTarget = event.target.closest("td.row-num[data-row-id]");
    if (
      rowTarget &&
      event.dataTransfer &&
      Array.from(event.dataTransfer.types || []).includes("application/x-smartpage-row")
    ) {
      event.preventDefault();
      rowTarget.classList.add("row-drop-target");
      event.dataTransfer.dropEffect = "move";
      return;
    }
    const project = event.target.closest(".drop-project");
    if (!project) return;
    event.preventDefault();
    project.classList.add("drop-active");
    if (event.dataTransfer) {
      event.dataTransfer.dropEffect = "move";
    }
  });

  root.addEventListener("dragleave", (event) => {
    const columnTarget = event.target.closest("th.column-header[data-column-id]");
    if (columnTarget && !columnTarget.contains(event.relatedTarget)) {
      columnTarget.classList.remove("column-drop-target");
      return;
    }
    const rowTarget = event.target.closest("td.row-num[data-row-id]");
    if (rowTarget && !rowTarget.contains(event.relatedTarget)) {
      rowTarget.classList.remove("row-drop-target");
      return;
    }
    const project = event.target.closest(".drop-project");
    if (project && !project.contains(event.relatedTarget)) {
      project.classList.remove("drop-active");
    }
  });

  root.addEventListener("drop", (event) => {
    const columnTarget = event.target.closest("th.column-header[data-column-id]");
    if (
      columnTarget &&
      event.dataTransfer &&
      Array.from(event.dataTransfer.types || []).includes("application/x-smartpage-column")
    ) {
      event.preventDefault();
      const columnId = event.dataTransfer.getData("application/x-smartpage-column");
      columnTarget.classList.remove("column-drop-target");
      if (columnId && columnId !== columnTarget.dataset.columnId) {
        moveColumn(columnId, Number(columnTarget.dataset.columnPosition));
      }
      return;
    }
    const rowTarget = event.target.closest("td.row-num[data-row-id]");
    if (
      rowTarget &&
      event.dataTransfer &&
      Array.from(event.dataTransfer.types || []).includes("application/x-smartpage-row")
    ) {
      event.preventDefault();
      const rowId = event.dataTransfer.getData("application/x-smartpage-row");
      rowTarget.classList.remove("row-drop-target");
      if (rowId && rowId !== rowTarget.dataset.rowId) {
        moveRow(rowId, Number(rowTarget.dataset.rowPosition));
      }
      return;
    }
    const project = event.target.closest(".drop-project");
    if (!project || !event.dataTransfer) return;
    event.preventDefault();
    const sheetId = event.dataTransfer.getData("text/plain");
    project.classList.remove("drop-active");
    if (sheetId && project.dataset.projectId) {
      moveSheetToProject(sheetId, project.dataset.projectId);
    }
  });

  root.addEventListener("input", (event) => {
    const target = event.target;
    if (target.dataset.action === "search") {
      state.search = target.value;
      state.activeViewId = "";
      resetGridScroll();
      render();
    }
    if (target.dataset.action === "find-text") {
      state.findText = target.value;
      state.findMatchIndex = -1;
    }
    if (target.dataset.action === "replace-text") {
      state.replaceText = target.value;
    }
    if (target.dataset.action === "ai-prompt") {
      state.aiPrompt = target.value;
    }
    if (target.dataset.action === "access-email") {
      setAccessPickerOpen("grant");
      scheduleAccessUserSearch(target.value || "");
    }
    if (target.dataset.action === "access-share-recipients" && state.accessDialog) {
      state.accessDialog.shareRecipients = target.value || "";
      setAccessPickerOpen("share");
      scheduleAccessUserSearch(accessShareSearchToken(target.value || ""));
    }
    if (target.dataset.action === "access-share-level" && state.accessDialog) {
      state.accessDialog.shareLevel = target.value || "view";
    }
    if (target.dataset.action === "access-share-message" && state.accessDialog) {
      state.accessDialog.shareMessage = target.value || "";
    }
    if (target.dataset.action === "sort") {
      state.sortColumnId = target.value;
      if (!state.sortColumnId) state.sortDirection = "asc";
      state.activeViewId = "";
      resetGridScroll();
      render();
    }
    if (target.dataset.action === "sort-direction") {
      state.sortDirection = target.value === "desc" ? "desc" : "asc";
      state.activeViewId = "";
      resetGridScroll();
      render();
    }
    if (target.classList && target.classList.contains("cell-input")) {
      formulaInput = target.value.trim().startsWith("=") ? target : null;
      updateReferenceHighlights(target.value);
      applyReferenceHighlightClasses();
      updateFormulaSuggestions(target);
    }
    if (target.dataset.action === "formula-bar") {
      formulaInput = target.value.trim().startsWith("=") ? target : null;
      updateReferenceHighlights(target.value);
      applyReferenceHighlightClasses();
      updateFormulaSuggestions(target);
    }
  });

  root.addEventListener("change", (event) => {
    const target = event.target;
    if (target.dataset.action === "file-input") {
      importDataFile(target.files && target.files[0], target.dataset.importMode || "current");
      target.value = "";
    }
    if (target.dataset.action === "edit-checkbox") {
      updateCell(target.dataset.rowId, target.dataset.columnId, target.checked);
    }
    if (target.dataset.action === "edit-list") {
      updateCell(target.dataset.rowId, target.dataset.columnId, target.value);
    }
    if (target.dataset.action === "view") {
      applyView(target.value);
    }
    if (target.dataset.action === "filter-rule-column" || target.dataset.action === "filter-rule-operator") {
      updateFilterDialogFromForm(() => undefined);
    }
    if (target.dataset.action === "automation-toggle") {
      toggleAutomation(target.dataset.automationId, Boolean(target.checked));
    }
    if (target.dataset.action === "access-share-send-email" && state.accessDialog) {
      state.accessDialog.shareSendEmail = Boolean(target.checked);
    }
    if (target.dataset.action === "access-share-level" && state.accessDialog) {
      state.accessDialog.shareLevel = target.value || "view";
    }
    if (target.dataset.action === "automation-flow-action-type") {
      const form = target.closest("[data-dialog-form]");
      if (form) {
        updateAutomationFlowDraftFromForm(form);
      }
    }
    if (target.dataset.action === "ai-mode") {
      state.aiMode = target.value === "agent" ? "agent" : "formula";
      render();
    }
  });

  root.addEventListener("copy", (event) => {
    handleGridCopyEvent(event);
  });

  root.addEventListener("cut", (event) => {
    handleGridCopyEvent(event, true);
  });

  root.addEventListener("paste", (event) => {
    handleGridPasteEvent(event);
  });

  root.addEventListener(
    "blur",
    (event) => {
      const target = event.target;
      if (target.classList && target.classList.contains("cell-input")) {
        const wasEditing = sameCell(state.editingCell, target.dataset.rowId, target.dataset.columnId);
        let updatePromise = null;
        if (wasEditing && target.value !== target.dataset.original) {
          updatePromise = updateCell(target.dataset.rowId, target.dataset.columnId, target.value);
        }
        if (wasEditing) {
          state.editingCell = null;
          target.readOnly = true;
          target.classList.remove("editing-cell");
          if (updatePromise) {
            updatePromise.finally(() => {
              flushPendingRealtimeRefreshSoon();
            });
          } else {
            flushPendingRealtimeRefreshSoon();
          }
        }
        if (target === formulaInput) {
          formulaInput = null;
        }
        updateReferenceHighlights(target.dataset.raw || target.dataset.original);
        hideFormulaSuggestions();
      }
      if (target.classList && target.classList.contains("column-input")) {
        updateColumnName(target.dataset.columnId, target.dataset.original, target.value);
      }
      if (target.classList && target.classList.contains("sheet-name-input")) {
        updateSheetName(target.dataset.original, target.value);
      }
      if (target.dataset.action === "formula-bar") {
        commitFormulaBar(target);
        if (target === formulaInput) {
          formulaInput = null;
        }
        hideFormulaSuggestions();
        flushPendingRealtimeRefreshSoon();
      }
      if (target.dataset.action === "address-box") {
        target.value = target.dataset.original || "";
      }
    },
    true
  );

  root.addEventListener("keydown", (event) => {
    const isCellInput = event.target.classList && event.target.classList.contains("cell-input");
    const isCheckboxCell = event.target.dataset && event.target.dataset.action === "edit-checkbox";
    const isGridCell = isCellInput || isCheckboxCell;
    const isPrintable = event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey;
    const targetTag = event.target.tagName ? event.target.tagName.toLowerCase() : "";
    const isFormField = ["input", "select", "textarea"].includes(targetTag) || event.target.isContentEditable;
    const key = event.key.toLowerCase();
    const commandKey = event.ctrlKey || event.metaKey;
    const wantsUndo = commandKey && !event.altKey && key === "z" && !event.shiftKey;
    const wantsRedo =
      commandKey &&
      !event.altKey &&
      (key === "y" || (key === "z" && event.shiftKey));
    const wantsCopy = commandKey && !event.altKey && !event.shiftKey && key === "c";
    const wantsCut = commandKey && !event.altKey && !event.shiftKey && key === "x";
    const wantsPaste = commandKey && !event.altKey && !event.shiftKey && key === "v";
    const wantsBold = commandKey && !event.altKey && !event.shiftKey && key === "b";
    const wantsItalic = commandKey && !event.altKey && !event.shiftKey && key === "i";
    const wantsUnderline = commandKey && !event.altKey && !event.shiftKey && key === "u";
    const wantsFind = commandKey && !event.altKey && !event.shiftKey && key === "f";
    const wantsSave = commandKey && !event.altKey && !event.shiftKey && key === "s";
    const isEditingText = isFormField && !(isCellInput && event.target.readOnly);
    const blocksSelectedCellTyping = isFormField && !(isCellInput && event.target.readOnly);
    const wantsSelectAll = commandKey && !event.altKey && key === "a";
    if (state.actionDialog) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeActionDialog(null);
      }
      return;
    }
    if (wantsSave && state.grid) {
      event.preventDefault();
      saveCurrentSheetFromShortcut(event.target);
      return;
    }
    if (
      event.key === "F4" &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey &&
      (event.target === formulaInput || (event.target.dataset && event.target.dataset.action === "formula-bar"))
    ) {
      if (cycleReferenceLock(event.target)) {
        event.preventDefault();
        return;
      }
    }
    if (formulaSuggestionContext && formulaSuggestionContext.input === event.target) {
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
        hideFormulaSuggestions();
        return;
      }
    }
    if (event.target.dataset && event.target.dataset.action === "address-box") {
      if (event.key === "Enter") {
        event.preventDefault();
        goToAddress(event.target.value);
        event.target.blur();
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.target.value = event.target.dataset.original || "";
        event.target.blur();
        return;
      }
    }
    if (event.target.dataset && event.target.dataset.action === "formula-bar") {
      if (event.key === "Enter") {
        event.preventDefault();
        commitFormulaBar(event.target);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.target.value = event.target.dataset.original || "";
        formulaInput = null;
        updateReferenceHighlights(event.target.dataset.original || "");
        applyReferenceHighlightClasses();
        event.target.blur();
        return;
      }
    }
    if (event.target.dataset && event.target.dataset.action === "ai-prompt") {
      if (event.key === "Enter") {
        event.preventDefault();
        state.aiPrompt = event.target.value;
        runAiCommand(state.aiMode);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.target.blur();
        return;
      }
    }
    if (event.target.dataset && event.target.dataset.action === "find-text") {
      if (event.key === "Enter") {
        event.preventDefault();
        focusFindMatch(event.shiftKey ? -1 : 1);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.target.blur();
        return;
      }
    }
    if (event.target.dataset && event.target.dataset.action === "replace-text") {
      if (event.key === "Enter") {
        event.preventDefault();
        replaceCurrentMatch();
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        event.target.blur();
        return;
      }
    }
    if (event.key === "Escape" && state.contextMenu) {
      event.preventDefault();
      state.contextMenu = null;
      render();
      return;
    }
    if (event.key === "Escape" && state.clipboardAction && !isEditingText) {
      event.preventDefault();
      cancelClipboardAction(true);
      return;
    }
    if (handleSpreadsheetShortcut(event)) {
      return;
    }
    const structuralSelectionActive =
      state.grid &&
      state.activeCell &&
      event.shiftKey &&
      !event.altKey &&
      ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key) &&
      selectedCellCount() > 1 &&
      ["columns", "rows", "all"].includes(state.selectionMode);
    const excludedStructuralTarget =
      event.target.dataset &&
      ["formula-bar", "search", "find-text", "replace-text", "address-box"].includes(event.target.dataset.action);
    const editingCellText = isCellInput && !event.target.readOnly;
    if (structuralSelectionActive && !excludedStructuralTarget && !editingCellText) {
      event.preventDefault();
      extendSelectionFromActiveKey(event.key, commandKey);
      return;
    }
    if (wantsFind) {
      event.preventDefault();
      focusFindInput();
      return;
    }
    if ((wantsUndo || wantsRedo) && !isEditingText) {
      event.preventDefault();
      if (wantsRedo) {
        redoLastChange();
      } else {
        undoLastChange();
      }
      return;
    }
    if ((wantsCopy || wantsCut) && !isEditingText && state.grid && state.activeCell) {
      event.preventDefault();
      if (runCopyCutShortcut(wantsCut ? "cut" : "copy")) return;
      scheduleClipboardShortcutFallback(event, wantsCut ? "cut" : "copy");
      return;
    }
    if (wantsPaste && !isEditingText && state.grid && state.activeCell) {
      scheduleClipboardShortcutFallback(event, "paste");
      return;
    }
    if ((wantsBold || wantsItalic || wantsUnderline) && !(isFormField && !isCellInput) && state.grid && state.activeCell) {
      event.preventDefault();
      if (wantsBold) updateCellFormatting("bold");
      if (wantsItalic) updateCellFormatting("italic");
      if (wantsUnderline) updateCellFormatting("underline");
      return;
    }
    if (wantsSelectAll && !isEditingText && state.grid) {
      event.preventDefault();
      selectCurrentRegionOrGrid();
      return;
    }
    if (commandKey && !event.altKey && !event.shiftKey && event.key === " " && !isEditingText && state.grid) {
      const indexes = activeCellIndexes();
      if (indexes) {
        event.preventDefault();
        selectVisibleColumn(indexes.columnIndex);
      }
      return;
    }
    if (commandKey && !event.altKey && !isEditingText && state.grid && ["ArrowUp", "ArrowDown"].includes(event.key)) {
      event.preventDefault();
      jumpVerticallyByContent(event.key, event.shiftKey);
      return;
    }
    if (commandKey && !event.altKey && !isEditingText && state.grid && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      jumpHorizontallyByContent(event.key, event.shiftKey);
      return;
    }
    if (!event.altKey && !isEditingText && state.grid && state.activeCell && ["PageUp", "PageDown"].includes(event.key)) {
      event.preventDefault();
      jumpByPage(event.key, event.shiftKey);
      return;
    }
    if (!event.altKey && !isEditingText && state.grid && state.activeCell && ["Home", "End"].includes(event.key)) {
      event.preventDefault();
      jumpHomeEnd(event.key, commandKey, event.shiftKey);
      return;
    }
    if (commandKey && event.shiftKey && !event.altKey && !isEditingText && state.grid && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      extendSelectionFromActiveKey(event.key, true);
      return;
    }
    if (!commandKey && !event.altKey && event.shiftKey && !isEditingText && state.grid && state.activeCell && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      extendSelectionFromActiveKey(event.key, false);
      return;
    }
    if (!commandKey && !event.altKey && !event.shiftKey && !isEditingText && state.grid && state.activeCell && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      const indexes = activeCellIndexes();
      if (indexes) {
        event.preventDefault();
        const rowDelta = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
        const columnDelta = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
        focusCellAtWithSelection(indexes.rowIndex + rowDelta, indexes.columnIndex + columnDelta, false);
      }
      return;
    }
    if (!event.ctrlKey && !event.metaKey && !event.altKey && event.shiftKey && event.key === " " && !isEditingText && state.grid) {
      const indexes = activeCellIndexes();
      if (indexes) {
        event.preventDefault();
        selectVisibleRow(indexes.rowIndex);
      }
      return;
    }
    if (!event.ctrlKey && !event.metaKey && !event.altKey && event.key === "F2" && state.grid && state.activeCell) {
      const indexes = activeCellIndexes();
      if (indexes) {
        event.preventDefault();
        focusCellAt(indexes.rowIndex, indexes.columnIndex, true);
      }
      return;
    }
    if (isCellInput && event.key === "Enter") {
      event.preventDefault();
      commitCellInput(event.target, event.shiftKey ? -1 : 1, 0);
      return;
    }
    if (isCellInput && event.key === "Tab") {
      event.preventDefault();
      commitCellInput(event.target, 0, event.shiftKey ? -1 : 1);
      return;
    }
    if (isGridCell && (isCheckboxCell || event.target.readOnly) && ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      const rowDelta = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
      const columnDelta = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
      focusCellAtWithSelection(
        Number(event.target.dataset.rowIndex) + rowDelta,
        Number(event.target.dataset.columnIndex) + columnDelta,
        event.shiftKey
      );
      return;
    }
    if (state.grid && state.activeCell && isPrintable && !blocksSelectedCellTyping) {
      event.preventDefault();
      beginTypingInSelectedCell(event.key);
      return;
    }
    if (isGridCell && (isCheckboxCell || event.target.readOnly) && ["Backspace", "Delete"].includes(event.key)) {
      event.preventDefault();
      const data = activeCellData();
      if (selectedCellCount() === 1 && data && rawValue(data.cell).trim().startsWith("=")) {
        return;
      }
      if (selectedCellCount() > 1) {
        clearSelectedCells();
      } else {
        updateCell(event.target.dataset.rowId, event.target.dataset.columnId, "");
      }
      return;
    }
    if (event.target.classList && event.target.classList.contains("cell-input") && event.key === "Escape") {
      event.target.value = event.target.dataset.original || "";
      state.editingCell = null;
      formulaInput = null;
      event.target.blur();
      render();
    }
    if (event.target.classList && event.target.classList.contains("column-input") && event.key === "Enter") {
      event.target.blur();
    }
    if (event.target.classList && event.target.classList.contains("sheet-name-input") && event.key === "Enter") {
      event.target.blur();
    }
  });

  root.addEventListener(
    "focus",
    (event) => {
      const target = event.target;
      if (target.classList && target.classList.contains("cell-input")) {
        if (preserveSelectionOnFocus || shouldPreserveSelectionForFocusedCell(target)) {
          preserveSelectionOnFocus = false;
          activeInput = target;
          target.readOnly = true;
          state.activeCell = { rowId: target.dataset.rowId, columnId: target.dataset.columnId };
          applyActiveCellClass();
          applySelectionClasses();
          return;
        }
        activateCell(target, sameCell(state.editingCell, target.dataset.rowId, target.dataset.columnId));
      }
      if (target.dataset && target.dataset.action === "formula-bar") {
        formulaInput = target.value.trim().startsWith("=") ? target : null;
        updateReferenceHighlights(target.value);
        applyReferenceHighlightClasses();
        updateFormulaSuggestions(target);
      }
      if (target.dataset && target.dataset.action === "access-email") {
        setAccessPickerOpen("grant");
        scheduleAccessUserSearch(target.value || "");
      }
      if (target.dataset && target.dataset.action === "access-share-recipients") {
        setAccessPickerOpen("share");
        scheduleAccessUserSearch(accessShareSearchToken(target.value || ""));
      }
    },
    true
  );

  document.addEventListener("keydown", (event) => {
    if (root.contains(event.target)) return;
    if (event.key === "Escape" && state.clipboardAction) {
      event.preventDefault();
      cancelClipboardAction(true);
      return;
    }
    if (handleSpreadsheetShortcut(event)) return;
    const commandKey = event.ctrlKey || event.metaKey;
    const key = event.key.toLowerCase();
    if (commandKey && !event.altKey && !event.shiftKey && key === "s" && state.grid) {
      event.preventDefault();
      saveCurrentSheetFromShortcut(event.target);
      return;
    }
    if (commandKey && !event.altKey && !event.shiftKey && state.grid && state.activeCell) {
      if (key === "c" || key === "x" || key === "v") {
        if (key === "c" || key === "x") {
          event.preventDefault();
          runCopyCutShortcut(key === "x" ? "cut" : "copy");
          return;
        }
        scheduleClipboardShortcutFallback(event, key === "x" ? "cut" : key === "v" ? "paste" : "copy");
        return;
      }
    }
    if (commandKey && !event.altKey && state.grid && state.activeCell && ["ArrowUp", "ArrowDown"].includes(event.key)) {
      event.preventDefault();
      jumpVerticallyByContent(event.key, event.shiftKey);
      return;
    }
    if (commandKey && !event.altKey && state.grid && state.activeCell && ["ArrowLeft", "ArrowRight"].includes(event.key)) {
      event.preventDefault();
      jumpHorizontallyByContent(event.key, event.shiftKey);
      return;
    }
    if (!event.altKey && state.grid && state.activeCell && ["PageUp", "PageDown"].includes(event.key)) {
      event.preventDefault();
      jumpByPage(event.key, event.shiftKey);
      return;
    }
    if (!event.altKey && state.grid && state.activeCell && ["Home", "End"].includes(event.key)) {
      event.preventDefault();
      jumpHomeEnd(event.key, commandKey, event.shiftKey);
      return;
    }
    if (event.altKey || commandKey || !state.grid || !state.activeCell || !["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    if (event.shiftKey) {
      extendSelectionFromActiveKey(event.key, false);
      return;
    }
    const indexes = activeCellIndexes();
    if (!indexes) return;
    const rowDelta = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
    const columnDelta = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
    focusCellAtWithSelection(indexes.rowIndex + rowDelta, indexes.columnIndex + columnDelta, false);
  });

  document.addEventListener("copy", (event) => {
    if (root.contains(event.target)) return;
    handleGridCopyEvent(event);
  });

  document.addEventListener("cut", (event) => {
    if (root.contains(event.target)) return;
    handleGridCopyEvent(event, true);
  });

  document.addEventListener("paste", (event) => {
    if (root.contains(event.target)) return;
    handleGridPasteEvent(event);
  });

  root.addEventListener(
    "mousedown",
    (event) => {
      if (event.button !== 2) return;
      const targetCell = cellControlFromElement(event.target);
      if (!targetCell) {
        pendingContextSelection = null;
        return;
      }
      const rowIndex = Number(targetCell.dataset.rowIndex);
      const columnIndex = Number(targetCell.dataset.columnIndex);
      if (selectedCellCount() > 1 && isCellSelected(rowIndex, columnIndex)) {
        pendingContextSelection = snapshotSelection();
        state.activeCell = {
          rowId: targetCell.dataset.rowId,
          columnId: targetCell.dataset.columnId
        };
        activeInput = targetCell;
        preserveSelectionOnFocus = targetCell.classList && targetCell.classList.contains("cell-input");
        event.preventDefault();
        applyActiveCellClass();
        applySelectionClasses();
        sendActiveCellPresence();
        return;
      }
      pendingContextSelection = null;
    },
    true
  );

  root.addEventListener("dblclick", (event) => {
    const input = event.target.closest(".cell-input");
    if (!input) return;
    event.preventDefault();
    activateCell(input, true);
  });

  root.addEventListener("mousedown", (event) => {
    const formulaButton = event.target.closest('[data-action="insert-formula"]');
    if (formulaButton) {
      event.preventDefault();
      return;
    }

    const formatButton = event.target.closest(
      '[data-action="format-bold"],[data-action="format-italic"],[data-action="format-underline"],[data-action="format-wrap"],[data-action="format-color"],[data-action="format-align"],[data-action="clear-formatting"]'
    );
    if (formatButton) {
      event.preventDefault();
      const action = formatButton.dataset.action;
      if (action === "format-bold") updateCellFormatting("bold");
      if (action === "format-italic") updateCellFormatting("italic");
      if (action === "format-underline") updateCellFormatting("underline");
      if (action === "format-wrap") updateCellFormatting("wrapText");
      if (action === "format-color") updateCellColor(formatButton.dataset.formatKind, formatButton.dataset.color || "");
      if (action === "format-align") updateCellAlignment(formatButton.dataset.align || "");
      if (action === "clear-formatting") clearSelectedFormatting();
      return;
    }

    const handle = event.target.closest(".resize-handle");
    if (handle) {
      event.preventDefault();
      const startX = event.clientX;
      const startWidth = Number(handle.dataset.width) || 180;
      const columnId = handle.dataset.columnId;
      const header = handle.closest("th");
      const move = (moveEvent) => {
        const width = Math.max(minColumnWidth, Math.min(maxColumnWidth, startWidth + moveEvent.clientX - startX));
        header.style.width = `${width}px`;
        handle.dataset.nextWidth = String(width);
      };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        updateColumnWidth(columnId, Number(handle.dataset.nextWidth) || startWidth);
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
      return;
    }

    const rowHandle = event.target.closest(".row-resize-handle");
    if (rowHandle) {
      event.preventDefault();
      const startY = event.clientY;
      const startHeight = Number(rowHandle.dataset.height) || 38;
      const rowId = rowHandle.dataset.rowId;
      const rowElement = rowHandle.closest("tr");
      const move = (moveEvent) => {
        const height = Math.max(24, Math.min(220, startHeight + moveEvent.clientY - startY));
        rowElement.style.height = `${height}px`;
        rowElement.querySelectorAll("td").forEach((cell) => {
          cell.style.height = `${height}px`;
        });
        rowHandle.dataset.nextHeight = String(height);
      };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        updateRowHeight(rowId, Number(rowHandle.dataset.nextHeight) || startHeight);
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
      return;
    }

    const columnSelector = event.target.closest(".column-selector");
    if (columnSelector && event.button === 0) {
      event.preventDefault();
      selectVisibleColumnWithMode(Number(columnSelector.dataset.columnIndex), event.shiftKey);
      if (!event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
        startColumnReorderDrag(event, columnSelector);
      }
      return;
    }

    const columnHeaderDragTarget = event.target.closest("th.column-header[data-column-id]");
    if (
      columnHeaderDragTarget &&
      event.button === 0 &&
      !event.target.closest(".column-input,.resize-handle") &&
      !event.shiftKey &&
      !event.ctrlKey &&
      !event.metaKey &&
      !event.altKey
    ) {
      const selector = columnHeaderDragTarget.querySelector(".column-selector");
      if (selector) {
        event.preventDefault();
        selectVisibleColumnWithMode(Number(selector.dataset.columnIndex), false);
        startColumnReorderDrag(event, selector);
      }
      return;
    }

    const allHeader = event.target.closest("th.row-num");
    if (allHeader && event.button === 0) {
      event.preventDefault();
      selectVisibleGrid();
      return;
    }

    const rowHeaderSelector = event.target.closest("td.row-num");
    if (rowHeaderSelector && event.button === 0 && !event.target.closest(".row-resize-handle")) {
      event.preventDefault();
      selectVisibleRowWithMode(Number(rowHeaderSelector.dataset.rowIndex), event.shiftKey);
      if (!event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
        startRowReorderDrag(event, rowHeaderSelector);
      }
      return;
    }

    const fillHandle = event.target.closest(".fill-handle");
    if (fillHandle) {
      event.preventDefault();
      const sourceRowIndex = Number(fillHandle.dataset.rowIndex);
      const sourceColumnIndex = Number(fillHandle.dataset.columnIndex);
      const sourceValue = fillHandle.dataset.value || "";
      const useSelectionFill = fillHandle.dataset.selectionFill === "true";
      const fillSourceRange = selectedRange();
      let target = null;
      const move = (moveEvent) => {
        const element = document.elementFromPoint(moveEvent.clientX, moveEvent.clientY);
        target = element ? element.closest(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']") : null;
        if (target && target.dataset.rowIndex !== undefined && target.dataset.columnIndex !== undefined) {
          if (useSelectionFill && fillSourceRange) {
            markFillRange(
              fillSourceRange.rowStart,
              fillSourceRange.columnStart,
              Number(target.dataset.rowIndex),
              Number(target.dataset.columnIndex)
            );
          } else {
            markFillRange(sourceRowIndex, sourceColumnIndex, Number(target.dataset.rowIndex), Number(target.dataset.columnIndex));
          }
        }
      };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        clearFillRange();
        if (target && target.dataset.rowIndex !== undefined && target.dataset.columnIndex !== undefined) {
          if (useSelectionFill) {
            fillFromSelectedRange(Number(target.dataset.rowIndex), Number(target.dataset.columnIndex));
          } else {
            fillFromHandle(
              sourceRowIndex,
              sourceColumnIndex,
              Number(target.dataset.rowIndex),
              Number(target.dataset.columnIndex),
              sourceValue
            );
          }
        }
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
      return;
    }

    const targetCell = event.target.closest(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']");
    if (formulaInput && targetCell && targetCell !== formulaInput && targetCell.dataset.ref) {
      event.preventDefault();
      const formulaEditor = formulaInput;
      const sourceRowIndex = Number(targetCell.dataset.rowIndex);
      const sourceColumnIndex = Number(targetCell.dataset.columnIndex);
      let target = targetCell;
      markFillRange(sourceRowIndex, sourceColumnIndex, sourceRowIndex, sourceColumnIndex);
      const move = (moveEvent) => {
        const element = document.elementFromPoint(moveEvent.clientX, moveEvent.clientY);
        const nextTarget = element ? element.closest(".cell-input,[data-action='edit-checkbox'],[data-action='edit-list']") : null;
        if (
          !nextTarget ||
          nextTarget === formulaEditor ||
          nextTarget.dataset.rowIndex === undefined ||
          nextTarget.dataset.columnIndex === undefined
        ) {
          return;
        }
        target = nextTarget;
        markFillRange(
          sourceRowIndex,
          sourceColumnIndex,
          Number(target.dataset.rowIndex),
          Number(target.dataset.columnIndex)
        );
      };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        clearFillRange();
        if (target && target.dataset.rowIndex !== undefined && target.dataset.columnIndex !== undefined) {
          insertReference(
            formulaEditor,
            referenceForRange(
              sourceRowIndex,
              sourceColumnIndex,
              Number(target.dataset.rowIndex),
              Number(target.dataset.columnIndex)
            )
          );
        }
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
      return;
    }

    const rightClickCell = cellControlFromElement(event.target);
    if (rightClickCell && event.button === 2) {
      const rowIndex = Number(rightClickCell.dataset.rowIndex);
      const columnIndex = Number(rightClickCell.dataset.columnIndex);
      if (selectedCellCount() > 1 && isCellSelected(rowIndex, columnIndex)) {
        state.activeCell = {
          rowId: rightClickCell.dataset.rowId,
          columnId: rightClickCell.dataset.columnId
        };
        activeInput = rightClickCell;
        preserveSelectionOnFocus = rightClickCell.classList && rightClickCell.classList.contains("cell-input");
        applyActiveCellClass();
        applySelectionClasses();
        sendActiveCellPresence();
      }
      return;
    }

    const selectableInput = cellControlFromElement(event.target);
    const isReadonlyTextCell =
      selectableInput && selectableInput.classList && selectableInput.classList.contains("cell-input") && selectableInput.readOnly;
    const isCheckboxCell = selectableInput && selectableInput.dataset.action === "edit-checkbox";
    const directCheckboxClick = isCheckboxCell && event.target.closest("[data-action='edit-checkbox']") === selectableInput;
    const shouldSelectCell =
      selectableInput &&
      event.button === 0 &&
      (isReadonlyTextCell || event.shiftKey || event.ctrlKey || event.metaKey || (isCheckboxCell && !directCheckboxClick));
    if (shouldSelectCell) {
      event.preventDefault();
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey) {
        toggleSpecificCellSelection(selectableInput);
        return;
      }
      if (event.shiftKey) {
        focusCellAtWithSelection(
          Number(selectableInput.dataset.rowIndex),
          Number(selectableInput.dataset.columnIndex),
          true
        );
        return;
      }
      const anchorRow = Number(selectableInput.dataset.rowIndex);
      const anchorColumn = Number(selectableInput.dataset.columnIndex);
      let dragged = false;
      activeInput = selectableInput;
      state.activeCell = {
        rowId: selectableInput.dataset.rowId,
        columnId: selectableInput.dataset.columnId
      };
      selectRange(anchorRow, anchorColumn);
      updateReferenceHighlights(selectableInput.dataset.raw || selectableInput.value);
      applyReferenceHighlightClasses();
      applyActiveCellClass();
      applySelectionClasses();
      sendActiveCellPresence();
      selectableInput.focus();

      const move = (moveEvent) => {
        const element = document.elementFromPoint(moveEvent.clientX, moveEvent.clientY);
        const target = cellControlFromElement(element);
        if (!target || target.dataset.rowIndex === undefined || target.dataset.columnIndex === undefined) return;
        dragged = true;
        state.activeCell = {
          rowId: target.dataset.rowId,
          columnId: target.dataset.columnId
        };
        activeInput = target;
        selectRange(anchorRow, anchorColumn, Number(target.dataset.rowIndex), Number(target.dataset.columnIndex));
        applyActiveCellClass();
        applySelectionClasses();
      };
      const up = () => {
        document.removeEventListener("mousemove", move);
        document.removeEventListener("mouseup", up);
        if (dragged) {
          applyActiveCellClass();
          applySelectionClasses();
        }
        if (activeInput && activeInput.focus) activeInput.focus();
        sendActiveCellPresence();
      };
      document.addEventListener("mousemove", move);
      document.addEventListener("mouseup", up);
    }
  });

  document.addEventListener("mousedown", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const suggestion = target.closest(".formula-suggestion");
    if (suggestion && formulaSuggestEl && formulaSuggestEl.contains(suggestion)) {
      event.preventDefault();
      applyFormulaSuggestion(Number(suggestion.dataset.formulaIndex) || 0);
      return;
    }
    if (
      formulaSuggestionContext &&
      target !== formulaSuggestionContext.input &&
      !target.closest(".formula-suggestions") &&
      !target.closest('[data-action="insert-formula"]')
    ) {
      hideFormulaSuggestions();
    }
    if (state.contextMenu && !target.closest(".context-menu")) {
      state.contextMenu = null;
      render();
      flushPendingRealtimeRefreshSoon();
    }
    if (state.accessDialog && !target.closest(".access-picker-field")) {
      closeAccessPicker();
    }
  });

  root.addEventListener("contextmenu", (event) => {
    const cellTarget = cellControlFromElement(event.target);
    if (cellTarget) {
      event.preventDefault();
      const column = state.grid
        ? visibleColumns().find((candidate) => candidate.id === cellTarget.dataset.columnId)
        : null;
      const rowIndex = Number(cellTarget.dataset.rowIndex);
      const columnIndex = Number(cellTarget.dataset.columnIndex);
      if (pendingContextSelection) {
        restoreSelection(pendingContextSelection);
        pendingContextSelection = null;
      }
      const keepExistingSelection = selectedCellCount() > 1 && isCellSelected(rowIndex, columnIndex);
      state.activeCell = {
        rowId: cellTarget.dataset.rowId,
        columnId: cellTarget.dataset.columnId
      };
      activeInput = cellTarget;
      if (!keepExistingSelection) {
        selectRange(rowIndex, columnIndex);
      }
      sendActiveCellPresence();
      setState({
        contextMenu: {
          menuType: "cell",
          x: event.clientX,
          y: event.clientY,
          rowId: cellTarget.dataset.rowId,
          columnId: cellTarget.dataset.columnId,
          rowIndex,
          columnIndex,
          reference: cellTarget.dataset.ref,
          type: column ? column.type : "text",
          options: column ? column.options || {} : {}
        }
      });
      return;
    }

    const rowHeader = event.target.closest("td.row-num");
    if (rowHeader) {
      event.preventDefault();
      const columns = visibleColumns();
      const rowIndex = Number(rowHeader.dataset.rowIndex);
      const range = selectedRange();
      const keepExistingSelection =
        selectedCellCount() > 1 &&
        range &&
        isFullRowRange(range, columns) &&
        rowIndex >= range.rowStart &&
        rowIndex <= range.rowEnd;
      if (columns.length) {
        if (!keepExistingSelection) {
          selectRange(rowIndex, 0, rowIndex, columns.length - 1);
        }
        state.activeCell = { rowId: rowHeader.dataset.rowId, columnId: columns[0].id };
        sendActiveCellPresence();
      }
      setState({
        contextMenu: {
          menuType: "row",
          x: event.clientX,
          y: event.clientY,
          rowId: rowHeader.dataset.rowId,
          rowIndex,
          previousRowId: rowHeader.dataset.previousRowId || ""
        }
      });
      return;
    }

    const header = event.target.closest("th");
    if (!header) return;
    const input = header.querySelector(".column-input");
    if (!input) return;
    event.preventDefault();
    const rows = visibleRows();
    const columnIndex = Number(header.dataset.columnIndex);
    const sourceColumn = state.grid.columns.find((column) => column.id === input.dataset.columnId);
    const range = selectedRange();
    const keepExistingSelection =
      selectedCellCount() > 1 &&
      range &&
      isFullColumnRange(range, rows) &&
      columnIndex >= range.columnStart &&
      columnIndex <= range.columnEnd;
    if (rows.length && Number.isInteger(columnIndex)) {
      if (!keepExistingSelection) {
        selectRange(0, columnIndex, rows.length - 1, columnIndex);
      }
      state.activeCell = { rowId: rows[0].id, columnId: input.dataset.columnId };
      sendActiveCellPresence();
    }
    setState({
      contextMenu: {
        menuType: "column",
        x: event.clientX,
        y: event.clientY,
      columnId: input.dataset.columnId,
      columnIndex,
      columnPosition: sourceColumn ? sourceColumn.position : columnIndex,
      type: input.dataset.columnType,
      name: input.value,
      options: sourceColumn ? sourceColumn.options || {} : {},
      filterCount: columnFilterRules(input.dataset.columnId).length
    }
    });
  });

  function activeFormulaEditor() {
    if (formulaInput && root.contains(formulaInput) && !formulaInput.disabled) {
      return formulaInput;
    }
    const formulaBar = root.querySelector('[data-action="formula-bar"]');
    return formulaBar && !formulaBar.disabled ? formulaBar : null;
  }

  function formulaName(snippet) {
    return String(snippet || "").split("(")[0].toUpperCase();
  }

  function isInsideFormulaString(text) {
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
  }

  function formulaSuggestionInfo(input) {
    if (!input || input.disabled) return null;
    const cursor = input.selectionStart ?? input.value.length;
    const beforeCursor = input.value.slice(0, cursor);
    const prefix = beforeCursor.trimStart();
    if (!prefix.startsWith("=") || isInsideFormulaString(beforeCursor)) return null;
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
      input,
      start: cursor - tokenMatch[1].length,
      end: cursor,
      suggestions,
      selectedIndex: 0
    };
  }

  function hideFormulaSuggestions() {
    if (formulaSuggestEl) {
      formulaSuggestEl.remove();
      formulaSuggestEl = null;
    }
    formulaSuggestionContext = null;
  }

  function renderFormulaSuggestions(context) {
    if (!formulaSuggestEl) {
      formulaSuggestEl = document.createElement("div");
      formulaSuggestEl.className = "formula-suggestions";
      document.body.appendChild(formulaSuggestEl);
    }
    const rect = context.input.getBoundingClientRect();
    const viewportWidth = Math.max(document.documentElement.clientWidth || 0, window.innerWidth || 0);
    const menuWidth = Math.min(360, Math.max(240, rect.width));
    const left = Math.max(8, Math.min(rect.left, viewportWidth - menuWidth - 8));
    formulaSuggestEl.style.left = `${Math.round(left)}px`;
    formulaSuggestEl.style.top = `${Math.round(rect.bottom + 4)}px`;
    formulaSuggestEl.style.width = `${Math.round(menuWidth)}px`;
    formulaSuggestEl.innerHTML = context.suggestions
      .map(
        (formula, index) => `
          <button class="formula-suggestion ${index === context.selectedIndex ? "active" : ""}" data-formula-index="${index}">
            <strong>${escapeHtml(formulaName(formula.snippet))}</strong>
            <span>${escapeHtml(formula.description)}</span>
          </button>
        `
      )
      .join("");
  }

  function updateFormulaSuggestions(input) {
    const context = formulaSuggestionInfo(input);
    if (!context) {
      hideFormulaSuggestions();
      return;
    }
    formulaSuggestionContext = context;
    renderFormulaSuggestions(context);
  }

  function moveFormulaSuggestion(direction) {
    if (!formulaSuggestionContext) return;
    const count = formulaSuggestionContext.suggestions.length;
    formulaSuggestionContext.selectedIndex = (formulaSuggestionContext.selectedIndex + direction + count) % count;
    renderFormulaSuggestions(formulaSuggestionContext);
  }

  function applyFormulaSuggestion(index = formulaSuggestionContext ? formulaSuggestionContext.selectedIndex : 0) {
    const context = formulaSuggestionContext;
    if (!context || !context.input || !root.contains(context.input)) return;
    const formula = context.suggestions[index] || context.suggestions[0];
    if (!formula) return;
    const input = context.input;
    input.value = `${input.value.slice(0, context.start)}${formula.snippet}${input.value.slice(context.end)}`;
    const cursor = Math.max(0, Math.min(input.value.length, context.start + formula.snippet.length + formula.cursorOffset));
    input.setSelectionRange(cursor, cursor);
    input.focus();
    formulaInput = input;
    updateReferenceHighlights(input.value);
    applyReferenceHighlightClasses();
    hideFormulaSuggestions();
  }

  function insertFormulaSnippet(snippet, cursorOffset = 0) {
    const input = activeFormulaEditor();
    if (!input) {
      setState({ error: "Select a cell before inserting a formula." });
      return;
    }
    const formulaSnippet = String(snippet || "").trim();
    if (!formulaSnippet) return;
    if (!input.value.trim().startsWith("=")) {
      input.value = `=${formulaSnippet}`;
      const cursor = Math.max(0, Math.min(input.value.length, input.value.length + cursorOffset));
      input.setSelectionRange(cursor, cursor);
    } else {
      const start = input.selectionStart ?? input.value.length;
      const end = input.selectionEnd ?? input.value.length;
      input.value = `${input.value.slice(0, start)}${formulaSnippet}${input.value.slice(end)}`;
      const cursor = Math.max(0, Math.min(input.value.length, start + formulaSnippet.length + cursorOffset));
      input.setSelectionRange(cursor, cursor);
    }
    input.focus();
    formulaInput = input;
    updateReferenceHighlights(input.value);
    applyReferenceHighlightClasses();
    hideFormulaSuggestions();
  }

  function formulaReferencePrefixSeparator(beforeText) {
    const before = String(beforeText || "").replace(/\s+$/g, "");
    if (!before || before === "=") return "";
    const last = before.at(-1);
    if (!last || "=([{,+-*/^&<>:".includes(last)) return "";
    return ", ";
  }

  function formulaReferenceSuffixSeparator(afterText) {
    const after = String(afterText || "").replace(/^\s+/g, "");
    if (!after) return "";
    const first = after.at(0);
    if (!first || ")]},+-*/^&<>:".includes(first)) return "";
    return ", ";
  }

  function insertReference(input, reference) {
    const start = input.selectionStart ?? input.value.length;
    const end = input.selectionEnd ?? input.value.length;
    const prefix = input.value.startsWith("=") ? "" : "=";
    const before = input.value.slice(0, start);
    const after = input.value.slice(end);
    const replacing = start !== end;
    const separatorBefore = replacing ? "" : formulaReferencePrefixSeparator(`${prefix}${before}`);
    const separatorAfter = replacing ? "" : formulaReferenceSuffixSeparator(after);
    input.value = `${prefix}${before}${separatorBefore}${reference}${separatorAfter}${after}`;
    const cursor = prefix.length + before.length + separatorBefore.length + reference.length;
    input.setSelectionRange(cursor, cursor);
    input.focus();
    formulaInput = input;
    updateReferenceHighlights(input.value);
    applyReferenceHighlightClasses();
  }

  run(async () => {
    if (publicFormToken) {
      await loadCurrentUser().catch(() => {
        state.currentUser = null;
      });
      await loadPublicForm();
      return;
    }
    await loadCurrentUser();
    await loadAiInfo();
    await loadSheets();
    await loadWorkspaces();
    applyLinkedScopeSelection();
    if (!state.selectedSheetId) {
      state.grid = null;
      state.syncTarget = null;
      invalidateGridDerivedCache();
      startSharedStatePolling();
      window.setTimeout(() => recoverRemoteSheetsAfterStartup(), 0);
      return;
    }
    await loadGrid(state.selectedSheetId);
    startSharedStatePolling();
    window.setTimeout(() => recoverRemoteSheetsAfterStartup(), 0);
  });
})();
