# Production UI

## Which Frontend Is Live

The Databricks App serves a no-build browser application from `backend/app/static/`:

- `index.html` supplies the root element and cache-busted CSS/JS URLs.
- `app.js` contains state, data access, spreadsheet behavior, rendering, and event handlers.
- `styles.css` contains the complete design system and responsive layout.

At the time of this handover, `index.html` references asset version `v=149`. Increment both asset query strings whenever deploying browser changes so old Databricks/browser caches cannot retain incompatible JavaScript or CSS.

`frontend/` is a separate React/Vite implementation. It demonstrates the original component approach and Glide Data Grid integration, but the current `backend/app.yaml` neither builds nor serves it.

## Application Structure

`app.js` is an IIFE with one central `state` object. Major state domains include:

- workspaces, projects (nested under workspaces), sheets, selected sheet, and grid data,
- selection, active/editing cell, multi-selection, reference highlights, and clipboard action,
- filters, sort, saved view, hidden columns, frozen first column,
- undo/redo history,
- forms, public-form draft/history/submission, and form source columns,
- automations and email readiness,
- access/share dialog and directory results,
- AI prompt/mode/status,
- sidebar, ribbon, context menu, action dialog, and sync toast,
- scroll/virtual-row positions,
- current user, WebSocket connection, and presence.

`render()` builds the main shell with `root.innerHTML`. A public form token in `?form=...` switches to the public form renderer. Grid edits and WebSocket updates use targeted patch helpers where possible to avoid a full render and preserve scroll/selection.

## Maintenance Map

The file is large, but functions are grouped by feature in a stable order:

| Approximate section | Responsibility |
| --- | --- |
| State/constants/helpers | App state, formula snippets, colors, filter/access literals |
| Selection/clipboard | Range semantics, multi-select, copy/cut/paste visuals |
| Filter/sort/visibility | Derived row/column lists and unique values |
| Virtual grid | Row metrics, virtual windows, scroll mapping, frozen column |
| Dialog/state helpers | Modal prompts and state transitions |
| Cell navigation/editing | Direct typing, double-click edit, arrows, Ctrl/Cmd jumps |
| AI | Context payload, formula call, agent action executor |
| History/clipboard | Undo/redo, operating-system clipboard, cut cleanup |
| API/realtime loading | Sheet/tree/grid loads, state polling, WebSocket lifecycle |
| Workspace tree | Create/rename/delete, move sheet, expand/collapse |
| Access | User lookup, grants, link sharing, email invitation |
| Grid structure | Column/row add, move, resize, hide, delete |
| Dropdown/filter tools | Choice editor and filter dialog |
| Fill/import/export | Pattern fill, date-month increment, CSV/XLSX import, exports |
| Automations | Flow builder, manager, save/test/toggle/delete |
| Renderers | Sync, tree, grid, context menu, ribbons, dialogs |
| Forms | Manager, builder, source picker, public form/history/edit |
| Event delegation | Click/input/change/keyboard/pointer/drag/contextmenu |
| Startup | Identity, AI, sheets/workspaces/grid, state polling |

Use `rg -n "function <name>" backend/app/static/app.js` to jump to a feature.

## Data Access

The `request()` helper sends JSON requests with local mock headers. Hosted Databricks proxy headers still determine the actual user on the server. It parses API errors into the app banner/dialog status.

Key load functions:

- `loadCurrentUser()` calls `/api/me`.
- `loadAiInfo()` calls `/api/ai/status`.
- `loadSheets()` calls `/api/sheets`.
- `loadWorkspaces()` calls `/api/workspaces`.
- `loadGrid()` calls `/api/sheets/{id}/grid` and the sync-target endpoint.
- `pullSharedState()` calls `/api/state/pull` and refreshes only when newer shared state exists.

Avoid calling `loadGrid()` after every small edit. `applyCells()` and `renderPatchedCells()` exist to update the current grid without losing the user's position.

## Rendering And Scroll Preservation

The grid is an HTML table with virtualized rows rather than Glide Data Grid. Important mechanisms:

- `visibleRows()` applies filters and sorting.
- `visibleColumns()` applies column and view hiding.
- `virtualRowWindow()` uses cumulative row heights and overscan.
- spacer rows preserve the full scrollable height.
- a mapped vertical scrollbar allows direct thumb movement to the actual top/bottom.
- `tableScrollSnapshot()`/`restoreTableScroll()` preserve position around necessary rerenders.
- `scheduleGridScrollRender()` batches scroll painting through `requestAnimationFrame`.

When adding UI state, do not call full `render()` from high-frequency scroll, input, mousemove, or WebSocket cell events. Update targeted DOM or schedule one animation frame.

## Selection And Editing Semantics

The UI supports:

- active cell border and formula-reference highlights,
- Shift plus arrows/click for contiguous ranges,
- Ctrl/Cmd plus click for discontiguous cells,
- full row/full column selection,
- right-click without discarding an existing selected range,
- direct typing into selected non-formula cells,
- double-click/F2/formula bar for existing formula edits,
- Enter and arrow traversal,
- Ctrl/Cmd plus arrows for data-region jumps,
- Ctrl/Cmd+Shift plus arrows for range extension,
- copy/cut/paste on Windows and macOS,
- undo/redo, bold, italic, underline, find, save, and select-all shortcuts,
- fill handle for copy/pattern increments, including month increments for dates.

The active cell and selection are different concepts. Changes to navigation must update `state.activeCell`, `state.selection`, `state.multiSelection`, focus, presence, and CSS classes together.

## Clipboard And History

SmartPage writes both plain text and the custom MIME type `application/x-smartpage-selection` when browser permissions allow it. The custom payload preserves source coordinates and operation type so formulas can shift and cut can clear the source after a successful paste.

`clipboardAction` drives the animated copy/cut border and dimming. Escape cancels the action. Undo/redo history stores inverse and forward cell edits and is capped at 50 entries.

Formatting is persisted in each cell's `formatting` JSON. Current keys include bold, italic, underline, wrapping, text/background colors, and alignment.

## Formula Editing

Formula snippets and suggestions live in the static UI, while validation/evaluation is authoritative in the backend. Reference clicks call `insertReference()` and add commas between independent references or preserve a `:` range selected by the user. Reference highlights use a rotating color palette and numbered badges.

Whenever a backend formula function is added:

1. Add it to the backend evaluator.
2. Add it to the AI supported-function set.
3. Add a snippet/help entry if users should discover it.
4. Add backend formula tests and at least one browser behavior check.

## Dropdown Columns

`columnChoices()` reads `column.options.choices`. The dropdown editor accepts values entered one per line or comma-separated and saves the resulting choices through the column update endpoint. A list/single-select cell renders with an in-cell selection marker. Since choices belong to the column, every cell in that column shares the list.

Forms can either copy their own choice list into the destination column or dynamically source choices from another SmartPage sheet/column.

## Event Delegation

Most handlers are attached once to `root` or `window` and switch on `data-action`. This is necessary because `render()` replaces DOM nodes.

When adding a control:

1. Render a stable `data-action` and IDs in `data-*` attributes.
2. Add the handler to the appropriate delegated listener.
3. Prevent default behavior only when SmartPage owns the shortcut/action.
4. Preserve native text-field behavior inside modal/form inputs.
5. Close or retain context menus intentionally.
6. Test after a full rerender, not only on the initial DOM.

## Dialogs And Menus

`actionDialog` powers confirmations, filter/dropdown editing, automation builder/manager, and form builder/manager. `accessDialog` is separate. Context-menu coordinates are clamped to the viewport so long menus open above/left when necessary.

Form builder input has special draft-capture and partial refresh helpers. Do not trigger a full render on every builder keystroke or source-sheet selection; doing so can close the dialog, reset focus, and move the underlying sheet scroll.

## Public Form Mode

When a `form` query parameter exists, startup loads identity and the public form only. The form page supports dropdowns, checkbox groups, typeahead, calendar date, strict formatted date text, submission confirmation, recent-history listing, and historical edit.

The hosted form still resolves a SmartPage actor. It is not anonymous public internet submission in the current tenant model.

## CSS Guidance

`styles.css` defines sidebar/tree, ribbon, formula bar, virtual grid, selection/clipboard/reference states, menus/dialogs, access, automation flow, form builder, and public form views. Keep new component dimensions stable because grid hover/selection markers must not change row or column geometry.

The app intentionally avoids external icon/runtime dependencies in production. Existing buttons frequently use text labels; if the production UI is modularized, introduce an icon system deliberately rather than mixing ad hoc inline SVGs and text glyphs.

## Recommended Refactor Boundary

The current UI works, but `app.js` is above 11,000 lines. The safest staged refactor is:

1. Extract pure grid math, formula-reference parsing, filters, and clipboard transforms into ES modules with unit tests.
2. Extract API/WebSocket clients.
3. Split feature renderers and delegated handlers by domain.
4. Keep the existing state shape and DOM contract until parity tests pass.
5. Only then decide whether to migrate to React/Glide or retain modular vanilla JavaScript.

A direct rewrite without production-interaction tests risks losing the accumulated Excel-like keyboard, selection, scroll, and dialog behavior.
