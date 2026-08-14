import type {
  CellBatchResponse,
  CellEdit,
  ColumnType,
  GridData,
  Project,
  SheetRow,
  Sheet,
  SheetColumn,
  SheetView,
  SyncJob,
  SyncTarget,
  Workspace,
  CurrentUser
} from "../types";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

type TokenProvider = () => Promise<string | null>;

export class SmartPageApi {
  constructor(private readonly tokenProvider: TokenProvider) {}

  async listSheets(): Promise<Sheet[]> {
    return this.request<Sheet[]>("/api/sheets");
  }

  async getCurrentUser(): Promise<CurrentUser> {
    return this.request<CurrentUser>("/api/me");
  }

  async listWorkspaces(): Promise<Workspace[]> {
    return this.request<Workspace[]>("/api/workspaces");
  }

  async createWorkspace(name: string): Promise<Workspace> {
    return this.request<Workspace>("/api/workspaces", {
      method: "POST",
      body: JSON.stringify({ name })
    });
  }

  async updateWorkspace(workspaceId: string, updates: { name: string }): Promise<Workspace> {
    return this.request<Workspace>(`/api/workspaces/${workspaceId}`, {
      method: "PATCH",
      body: JSON.stringify(updates)
    });
  }

  async createProject(workspaceId: string, name: string): Promise<Project> {
    return this.request<Project>(`/api/workspaces/${workspaceId}/projects`, {
      method: "POST",
      body: JSON.stringify({ name })
    });
  }

  async updateProject(workspaceId: string, projectId: string, updates: { name: string }): Promise<Project> {
    return this.request<Project>(`/api/workspaces/${workspaceId}/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(updates)
    });
  }

  async createSheet(name = "Untitled sheet", projectId?: string | null): Promise<Sheet> {
    return this.request<Sheet>("/api/sheets", {
      method: "POST",
      body: JSON.stringify({ name, project_id: projectId || undefined })
    });
  }

  async updateSheet(sheetId: string, updates: { name?: string; project_id?: string | null }): Promise<Sheet> {
    return this.request<Sheet>(`/api/sheets/${sheetId}`, {
      method: "PATCH",
      body: JSON.stringify(updates)
    });
  }

  async duplicateSheet(sheetId: string, name: string): Promise<Sheet> {
    return this.request<Sheet>(`/api/sheets/${sheetId}/duplicate`, {
      method: "POST",
      body: JSON.stringify({ name })
    });
  }

  async deleteSheet(sheetId: string): Promise<void> {
    await this.request(`/api/sheets/${sheetId}`, { method: "DELETE" });
  }

  async getGrid(sheetId: string): Promise<GridData> {
    return this.request<GridData>(`/api/sheets/${sheetId}/grid`);
  }

  async createColumn(
    sheetId: string,
    name: string,
    type: ColumnType = "text",
    position?: number
  ): Promise<SheetColumn> {
    return this.request<SheetColumn>(`/api/sheets/${sheetId}/columns`, {
      method: "POST",
      body: JSON.stringify({ name, type, position })
    });
  }

  async updateColumn(
    sheetId: string,
    columnId: string,
    updates: { name?: string; type?: ColumnType; width?: number; hidden?: boolean; options?: Record<string, unknown> }
  ): Promise<SheetColumn> {
    return this.request<SheetColumn>(`/api/sheets/${sheetId}/columns/${columnId}`, {
      method: "PATCH",
      body: JSON.stringify(updates)
    });
  }

  async deleteColumn(sheetId: string, columnId: string): Promise<void> {
    await this.request(`/api/sheets/${sheetId}/columns/${columnId}`, { method: "DELETE" });
  }

  async unhideColumns(sheetId: string): Promise<SheetColumn[]> {
    return this.request<SheetColumn[]>(`/api/sheets/${sheetId}/columns/unhide-all`, { method: "POST" });
  }

  async createRows(
    sheetId: string,
    count = 5,
    position?: { before_row_id?: string; after_row_id?: string }
  ): Promise<SheetRow[]> {
    return this.request<SheetRow[]>(`/api/sheets/${sheetId}/rows`, {
      method: "POST",
      body: JSON.stringify({ count, ...(position || {}) })
    });
  }

  async updateRow(sheetId: string, rowId: string, updates: { height?: number; hidden?: boolean; position?: number }): Promise<SheetRow> {
    return this.request<SheetRow>(`/api/sheets/${sheetId}/rows/${rowId}`, {
      method: "PATCH",
      body: JSON.stringify(updates)
    });
  }

  async deleteRow(sheetId: string, rowId: string): Promise<void> {
    await this.request(`/api/sheets/${sheetId}/rows/${rowId}`, { method: "DELETE" });
  }

  async unhideRows(sheetId: string): Promise<SheetRow[]> {
    return this.request<SheetRow[]>(`/api/sheets/${sheetId}/rows/unhide-all`, { method: "POST" });
  }

  async updateCells(sheetId: string, edits: CellEdit[]): Promise<CellBatchResponse> {
    return this.request<CellBatchResponse>(`/api/sheets/${sheetId}/cells/batch`, {
      method: "POST",
      body: JSON.stringify({ edits })
    });
  }

  async createView(
    sheetId: string,
    view: Pick<SheetView, "name" | "filters" | "sorts" | "hidden_columns">
  ): Promise<SheetView> {
    return this.request<SheetView>(`/api/sheets/${sheetId}/views`, {
      method: "POST",
      body: JSON.stringify(view)
    });
  }

  async importCsv(sheetId: string, file: File): Promise<void> {
    const body = new FormData();
    body.append("file", file);
    await this.request(`/api/sheets/${sheetId}/imports/csv`, {
      method: "POST",
      body,
      skipJsonContentType: true
    });
  }

  async exportCsv(sheet: Sheet): Promise<void> {
    await this.exportFile(sheet, "csv", "text/csv");
  }

  async exportXlsx(sheet: Sheet): Promise<void> {
    await this.exportFile(sheet, "xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
  }

  async exportPdf(sheet: Sheet): Promise<void> {
    await this.exportFile(sheet, "pdf", "application/pdf");
  }

  async exportFile(sheet: Sheet, extension: "csv" | "xlsx" | "pdf", fallbackType: string): Promise<void> {
    const response = await fetch(`${API_BASE_URL}/api/sheets/${sheet.id}/exports/${extension}`, {
      headers: await this.headers(false)
    });
    if (!response.ok) {
      throw new Error(await response.text());
    }
    const blob = new Blob([await response.blob()], { type: response.headers.get("content-type") || fallbackType });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${sheet.name.toLowerCase().replace(/[^a-z0-9]+/g, "-") || "sheet"}.${extension}`;
    anchor.click();
    URL.revokeObjectURL(url);
  }

  async queueSync(sheetId: string): Promise<SyncJob> {
    return this.request<SyncJob>(`/api/sheets/${sheetId}/sync`, { method: "POST" });
  }

  async getSyncTarget(sheetId: string): Promise<SyncTarget> {
    return this.request<SyncTarget>(`/api/sheets/${sheetId}/sync/target`);
  }

  private async request<T = unknown>(
    path: string,
    init: RequestInit & { skipJsonContentType?: boolean } = {}
  ): Promise<T> {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      headers: {
        ...(await this.headers(!init.skipJsonContentType)),
        ...(init.headers || {})
      }
    });

    if (!response.ok) {
      const detail = await response.text();
      throw new Error(detail || `Request failed with ${response.status}`);
    }

    if (response.status === 204) {
      return undefined as T;
    }
    return response.json() as Promise<T>;
  }

  private async headers(includeJson: boolean): Promise<Record<string, string>> {
    const token = await this.tokenProvider();
    const headers: Record<string, string> = {
      "X-SmartPage-User": "local.user@smartpage.dev",
      "X-SmartPage-Tenant": "local-workspace",
      "X-SmartPage-Tenant-Name": "Local Workspace"
    };
    if (includeJson) {
      headers["Content-Type"] = "application/json";
    }
    if (token) {
      headers.Authorization = `Bearer ${token}`;
    }
    return headers;
  }
}
