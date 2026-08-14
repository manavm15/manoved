from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

FormControlTypeName = Literal["auto", "text", "dropdown", "checkboxes", "typeahead", "date", "date-text"]

ColumnTypeName = Literal[
    "text",
    "number",
    "float",
    "list",
    "date",
    "datetime",
    "email",
    "currency",
    "checkbox",
    "single-select",
    "multi-select",
    "contact",
    "url",
]

AutomationTriggerEvent = Literal["cell_changed", "row_added", "sync_completed", "sync_failed", "scheduled"]
AutomationConditionOperator = Literal[
    "any",
    "equals",
    "not_equals",
    "contains",
    "is_empty",
    "is_not_empty",
]
AutomationActionType = Literal["email", "copy_row", "move_row", "copy_value", "paste_value"]
AccessScopeType = Literal["workspace", "project", "sheet"]
AccessLevel = Literal["view", "edit", "share", "all"]


class Actor(BaseModel):
    user_id: str
    tenant_id: str
    email: str
    role: str = "member"


class DirectoryUserOut(BaseModel):
    email: str
    name: str | None = None
    source: str = "local"


class AccessGrantCreate(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    level: AccessLevel
    name: str | None = Field(default=None, max_length=240)


class AccessGrantOut(BaseModel):
    id: str
    scope_type: str
    scope_id: str
    user_email: str
    user_name: str | None
    level: AccessLevel
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AccessScopeOut(BaseModel):
    scope_type: AccessScopeType
    scope_id: str
    scope_name: str
    effective_level: AccessLevel | None
    is_superuser: bool
    grants: list[AccessGrantOut] = Field(default_factory=list)
    inherited_grants: list[AccessGrantOut] = Field(default_factory=list)


class AccessShareCreate(BaseModel):
    emails: list[str] = Field(default_factory=list, min_length=1, max_length=100)
    level: AccessLevel = "view"
    link: str = Field(min_length=1, max_length=2000)
    send_email: bool = True
    message: str | None = Field(default=None, max_length=2000)


class AccessShareOut(BaseModel):
    link: str
    grants: list[AccessGrantOut] = Field(default_factory=list)
    email_status: str
    email_message: str | None = None


class SheetCreate(BaseModel):
    name: str = Field(default="Untitled sheet", min_length=1, max_length=200)
    description: str | None = None
    project_id: str | None = None


class SheetUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    project_id: str | None = None


class SheetDuplicate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    project_id: str | None = None


class SheetOut(BaseModel):
    id: str
    project_id: str | None
    name: str
    description: str | None
    sync_status: str
    databricks_table_name: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkspaceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class WorkspaceUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class ProjectUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=160)


class ProjectOut(BaseModel):
    id: str
    workspace_id: str
    name: str
    position: int
    created_by: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WorkspaceOut(BaseModel):
    id: str
    name: str
    position: int
    created_by: str | None
    projects: list[ProjectOut] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ColumnCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    type: ColumnTypeName = "text"
    position: int | None = None
    width: int = Field(default=160, ge=80, le=720)
    options: dict[str, Any] = Field(default_factory=dict)
    required: bool = False


class ColumnBulkCreate(BaseModel):
    count: int = Field(default=1, ge=1, le=200)
    position: int | None = Field(default=None, ge=0)
    type: ColumnTypeName = "text"
    width: int = Field(default=160, ge=80, le=720)


class ColumnUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    type: ColumnTypeName | None = None
    position: int | None = None
    width: int | None = Field(default=None, ge=80, le=720)
    options: dict[str, Any] | None = None
    required: bool | None = None
    hidden: bool | None = None


class ColumnOut(BaseModel):
    id: str
    name: str
    type: ColumnTypeName
    position: int
    width: int
    options: dict[str, Any]
    required: bool
    hidden: bool

    model_config = {"from_attributes": True}


class RowCreate(BaseModel):
    count: int = Field(default=1, ge=1, le=500)
    after_row_id: str | None = None
    before_row_id: str | None = None


class RowOut(BaseModel):
    id: str
    position: int
    height: int
    hidden: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class RowUpdate(BaseModel):
    height: int | None = Field(default=None, ge=24, le=220)
    hidden: bool | None = None
    position: int | None = Field(default=None, ge=0)


class CellEdit(BaseModel):
    row_id: str
    column_id: str
    value: Any = None
    formatting: dict[str, Any] | None = None
    client_id: str | None = None


class CellOut(BaseModel):
    id: str
    row_id: str
    column_id: str
    value: Any
    display_value: str
    formatting: dict[str, Any]
    version: int
    updated_at: datetime

    model_config = {"from_attributes": True}


class CellBatchRequest(BaseModel):
    edits: list[CellEdit] = Field(min_length=1, max_length=5000)


class CellBatchResponse(BaseModel):
    cells: list[CellOut]
    sync_status: str


class IdBatchRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)


class ViewCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    filters: list[dict[str, Any]] = Field(default_factory=list)
    sorts: list[dict[str, Any]] = Field(default_factory=list)
    hidden_columns: list[str] = Field(default_factory=list)


class ViewUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    filters: list[dict[str, Any]] | None = None
    sorts: list[dict[str, Any]] | None = None
    hidden_columns: list[str] | None = None


class ViewOut(BaseModel):
    id: str
    name: str
    filters: list[dict[str, Any]]
    sorts: list[dict[str, Any]]
    hidden_columns: list[str]

    model_config = {"from_attributes": True}


class FormFieldUpdate(BaseModel):
    column_id: str | None = None
    new_column_type: ColumnTypeName | None = None
    label: str = Field(min_length=1, max_length=200)
    help_text: str | None = Field(default=None, max_length=500)
    placeholder: str | None = Field(default=None, max_length=240)
    position: int = Field(default=0, ge=0)
    required: bool = False
    hidden: bool = False
    control_type: FormControlTypeName = "auto"
    date_format: str = Field(default="MM/DD/YYYY", min_length=2, max_length=40)
    choices: list[str] = Field(default_factory=list, max_length=200)
    choice_source_sheet_id: str | None = None
    choice_source_column_id: str | None = None


class SheetFormCreate(BaseModel):
    name: str = Field(default="New form", min_length=1, max_length=200)
    description: str | None = None
    confirmation_message: str = Field(default="Your response was submitted.", min_length=1, max_length=500)
    submit_button_label: str = Field(default="Submit", min_length=1, max_length=80)
    is_published: bool = False
    history_edit_enabled: bool = True
    history_edit_window_days: int = Field(default=30, ge=1, le=3650)


class SheetFormUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    confirmation_message: str | None = Field(default=None, min_length=1, max_length=500)
    submit_button_label: str | None = Field(default=None, min_length=1, max_length=80)
    is_published: bool | None = None
    history_edit_enabled: bool | None = None
    history_edit_window_days: int | None = Field(default=None, ge=1, le=3650)
    fields: list[FormFieldUpdate] | None = Field(default=None, min_length=1, max_length=200)


class FormFieldOut(BaseModel):
    id: str
    column_id: str
    column_name: str
    label: str
    help_text: str | None
    placeholder: str | None
    position: int
    required: bool
    hidden: bool
    column_type: ColumnTypeName
    column_options: dict[str, Any] = Field(default_factory=dict)
    control_type: FormControlTypeName = "auto"
    date_format: str = "MM/DD/YYYY"
    choices: list[str] = Field(default_factory=list)
    choice_source_sheet_id: str | None = None
    choice_source_column_id: str | None = None
    choice_source_workspace_name: str | None = None
    choice_source_project_name: str | None = None
    choice_source_sheet_name: str | None = None
    choice_source_column_name: str | None = None
    choice_source_count: int = 0


class SheetFormOut(BaseModel):
    id: str
    sheet_id: str
    name: str
    description: str | None
    confirmation_message: str
    submit_button_label: str
    is_published: bool
    history_edit_enabled: bool
    history_edit_window_days: int
    public_token: str
    fields: list[FormFieldOut] = Field(default_factory=list)
    submission_count: int = 0
    created_at: datetime
    updated_at: datetime


class FormSubmissionCreate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    submitted_by_email: str | None = Field(default=None, max_length=320)


class FormSubmissionUpdate(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class FormSubmissionOut(BaseModel):
    id: str
    row_id: str
    values: dict[str, Any] = Field(default_factory=dict)
    submitted_by_email: str | None = None
    confirmation_message: str
    created_at: datetime
    updated_at: datetime


class SyncJobOut(BaseModel):
    id: str
    status: str
    message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class SyncTargetOut(BaseModel):
    catalog: str | None
    schema_name: str | None
    server_hostname: str | None
    http_path: str | None
    warehouse_id: str | None
    table_name: str
    qualified_table_name: str | None
    persisted_table_name: str | None
    auth_mode: str
    sheet_id: str
    workspace_name: str | None
    project_name: str | None
    sheet_name: str
    ready: bool

    model_config = {"from_attributes": True}


class AutomationCreate(BaseModel):
    name: str = Field(default="Notify by email", min_length=1, max_length=200)
    enabled: bool = True
    trigger_event: AutomationTriggerEvent = "cell_changed"
    trigger_column_id: str | None = None
    schedule_interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    condition_column_id: str | None = None
    condition_operator: AutomationConditionOperator = "any"
    condition_value: str | None = None
    action_type: AutomationActionType = "email"
    action_config: dict[str, Any] = Field(default_factory=dict)
    recipients: list[str] = Field(default_factory=list, max_length=50)
    subject: str = Field(default="SmartPage notification: {sheet}", min_length=1, max_length=300)
    message: str = Field(
        default="{user} triggered {event} on {sheet}.\n\n{changes}",
        max_length=4000,
    )


class AutomationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    trigger_event: AutomationTriggerEvent | None = None
    trigger_column_id: str | None = None
    schedule_interval_minutes: int | None = Field(default=None, ge=1, le=10080)
    condition_column_id: str | None = None
    condition_operator: AutomationConditionOperator | None = None
    condition_value: str | None = None
    action_type: AutomationActionType | None = None
    action_config: dict[str, Any] | None = None
    recipients: list[str] | None = Field(default=None, max_length=50)
    subject: str | None = Field(default=None, min_length=1, max_length=300)
    message: str | None = Field(default=None, max_length=4000)


class AutomationOut(BaseModel):
    id: str
    sheet_id: str
    name: str
    enabled: bool
    trigger_event: AutomationTriggerEvent
    trigger_column_id: str | None
    schedule_interval_minutes: int | None
    next_run_at: datetime | None
    condition_column_id: str | None
    condition_operator: AutomationConditionOperator
    condition_value: str | None
    action_type: AutomationActionType
    action_config: dict[str, Any]
    recipients: list[str]
    subject: str
    message: str
    last_run_at: datetime | None
    last_status: str | None
    last_message: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AutomationRunOut(BaseModel):
    id: str
    rule_id: str
    sheet_id: str
    event_type: str
    status: str
    message: str | None
    context: dict[str, Any]
    created_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class AutomationEmailStatusOut(BaseModel):
    enabled: bool
    configured: bool
    provider: str
    host: str
    port: int
    from_name: str
    smtp_auth_required: bool
    from_email_configured: bool
    username_configured: bool
    password_configured: bool
    graph_tenant_configured: bool
    graph_client_configured: bool
    graph_secret_configured: bool
    graph_from_user_configured: bool
    missing: list[str]
    message: str


class GridOut(BaseModel):
    sheet: SheetOut
    columns: list[ColumnOut]
    rows: list[RowOut]
    cells: list[CellOut]
    views: list[ViewOut]
    latest_sync_job: SyncJobOut | None


class AISelectionCell(BaseModel):
    row_id: str | None = None
    column_id: str | None = None
    reference: str | None = None


class AISelectionRange(BaseModel):
    address: str | None = None
    row_start: int | None = None
    row_end: int | None = None
    column_start: int | None = None
    column_end: int | None = None


class AIFormulaRequest(BaseModel):
    sheet_id: str
    instruction: str = Field(min_length=1, max_length=1200)
    selected_cell: AISelectionCell | None = None
    selected_range: AISelectionRange | None = None
    visible_columns: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    selected_values: list[list[str]] = Field(default_factory=list, max_length=60)
    formula_capabilities: list[str] = Field(default_factory=list, max_length=80)


class AIFormulaResponse(BaseModel):
    mode: str = "formula"
    formula: str = ""
    value: Any = None
    explanation: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    warnings: list[str] = Field(default_factory=list)


class AIStatusOut(BaseModel):
    enabled: bool
    configured: bool
    model: str
    provider: str
    api_style: str
    base_url_configured: bool
    message: str


class AIAgentRequest(BaseModel):
    sheet_id: str
    instruction: str = Field(min_length=1, max_length=1600)
    selected_cell: AISelectionCell | None = None
    selected_range: AISelectionRange | None = None
    visible_columns: list[dict[str, Any]] = Field(default_factory=list, max_length=200)
    selected_values: list[list[str]] = Field(default_factory=list, max_length=80)


class AIAgentAction(BaseModel):
    type: str
    range: str | None = None
    target_range: str | None = None
    text: str | None = None
    values: list[list[str]] | None = None
    row_offset: int | None = None
    column_offset: int | None = None
    column_id: str | None = None
    column_name: str | None = None
    operator: str | None = None
    value: str | None = None
    sort_direction: str | None = None
    format: dict[str, Any] | None = None
    formula: str | None = None
    count: int | None = None
    requires_confirmation: bool = False
    reason: str | None = None


class AIAgentResponse(BaseModel):
    message: str = ""
    actions: list[AIAgentAction] = Field(default_factory=list)
    confirmation_required: bool = False
    warnings: list[str] = Field(default_factory=list)
