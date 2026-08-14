export type ColumnType =
  | "text"
  | "number"
  | "float"
  | "list"
  | "date"
  | "datetime"
  | "email"
  | "currency"
  | "checkbox"
  | "single-select"
  | "multi-select"
  | "contact"
  | "url";

export interface Sheet {
  id: string;
  project_id: string | null;
  name: string;
  description: string | null;
  sync_status: string;
  databricks_table_name: string | null;
  created_at: string;
  updated_at: string;
}

export interface Project {
  id: string;
  workspace_id: string;
  name: string;
  position: number;
  created_at: string;
  updated_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  position: number;
  projects: Project[];
  created_at: string;
  updated_at: string;
}

export interface CurrentUser {
  user_id: string;
  email: string;
  name: string;
  tenant_id: string;
  tenant_name: string;
  role: string;
}

export interface SheetColumn {
  id: string;
  name: string;
  type: ColumnType;
  position: number;
  width: number;
  options: Record<string, unknown>;
  required: boolean;
  hidden: boolean;
}

export interface SheetRow {
  id: string;
  position: number;
  height: number;
  hidden: boolean;
  created_at: string;
  updated_at: string;
}

export interface CellValue {
  id: string;
  row_id: string;
  column_id: string;
  value: unknown;
  display_value: string;
  formatting: Record<string, unknown>;
  version: number;
  updated_at: string;
}

export interface CellFormatting {
  bold?: boolean;
  italic?: boolean;
  underline?: boolean;
  textColor?: string;
  backgroundColor?: string;
  horizontalAlign?: "left" | "center" | "right";
  wrapText?: boolean;
}

export interface CellSelectionTarget {
  row_id: string;
  column_id: string;
}

export interface CellBatchResponse {
  cells: CellValue[];
  sync_status: string;
}

export interface ActiveCellSelection {
  row_id: string;
  column_id: string;
  reference: string;
  value: string;
  row_index: number;
  column_index: number;
}

export interface SheetView {
  id: string;
  name: string;
  filters: Array<Record<string, unknown>>;
  sorts: Array<Record<string, unknown>>;
  hidden_columns: string[];
}

export interface SyncJob {
  id: string;
  status: string;
  message: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface SyncTarget {
  catalog: string | null;
  schema_name: string | null;
  server_hostname: string | null;
  http_path: string | null;
  warehouse_id: string | null;
  table_name: string;
  qualified_table_name: string | null;
  persisted_table_name: string | null;
  auth_mode: string;
  sheet_id: string;
  workspace_name: string | null;
  project_name: string | null;
  sheet_name: string;
  ready: boolean;
}

export interface GridData {
  sheet: Sheet;
  columns: SheetColumn[];
  rows: SheetRow[];
  cells: CellValue[];
  views: SheetView[];
  latest_sync_job: SyncJob | null;
}

export interface CellEdit {
  row_id: string;
  column_id: string;
  value: unknown;
  formatting?: CellFormatting;
  client_id?: string;
}

export interface PresenceActiveCell {
  row_id: string;
  column_id: string;
  reference?: string;
}

export interface PresenceUser {
  connection_id: string;
  user_id: string;
  email: string;
  name?: string | null;
  active_cell?: PresenceActiveCell | null;
}

export type RealtimeEvent =
  | { type: "presence.updated"; users: PresenceUser[] }
  | { type: "cells.updated"; cells: CellValue[]; sync_status: string }
  | { type: "cell.updated"; cell: CellValue; sync_status: string }
  | { type: "row.created"; rows: SheetRow[] }
  | { type: "row.updated"; row: SheetRow }
  | { type: "row.deleted"; row_id: string; sync_status: string }
  | { type: "column.updated"; column: SheetColumn }
  | { type: "view.updated"; view: SheetView }
  | { type: "sync.status"; sync_status: string; message?: string | null }
  | { type: "pong" };
