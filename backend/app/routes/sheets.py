from datetime import datetime, timezone
from io import BytesIO, StringIO

from fastapi import APIRouter, BackgroundTasks, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select, update

from app.database import SessionLocal
from app.deps import ActorDep, DbSession, get_tenant_sheet
from app.models import AccessGrant, AutomationRule, AutomationRun, CellValue, FormField, FormSubmission, Project, Sheet, SheetColumn, SheetForm, SheetRow, SyncJob, View, Workspace
from app.realtime import manager
from app.schemas import (
    AutomationRunOut,
    CellBatchRequest,
    CellBatchResponse,
    CellOut,
    ColumnBulkCreate,
    ColumnCreate,
    ColumnOut,
    ColumnUpdate,
    GridOut,
    IdBatchRequest,
    RowCreate,
    RowOut,
    RowUpdate,
    SheetCreate,
    SheetDuplicate,
    SheetOut,
    SheetUpdate,
    SyncJobOut,
    SyncTargetOut,
    ViewCreate,
    ViewOut,
    ViewUpdate,
)
from app.services.automations import trigger_sheet_automations
from app.services.csv_io import csv_response_filename, export_sheet_csv, import_sheet_csv, import_sheet_excel
from app.services.databricks_import import import_databricks_catalog, import_databricks_catalog_if_actor_empty
from app.services.databricks_sync import rename_databricks_table_for_sheet, run_sync_job_by_id, sync_target_for_sheet
from app.services.exports import export_sheet_pdf, export_sheet_xlsx, safe_export_filename
from app.services.grid import (
    audit,
    create_default_grid,
    default_column_name,
    next_column_position,
    next_row_position,
    queue_sync_job,
    evaluate_formulas,
    upsert_cell,
)
from app.services.forms import attach_columns_to_existing_forms
from app.services.permissions import ensure_creator_all_grant, filter_sheets_for_actor, require_scope_access
from app.services.scopes import ensure_default_scope, get_tenant_project

router = APIRouter(prefix="/api/sheets", tags=["sheets"])


def _automation_runs_payload(db: DbSession, runs: list) -> list[dict]:
    if not runs:
        return []
    db.commit()
    for run in runs:
        db.refresh(run)
    return [AutomationRunOut.model_validate(run).model_dump(mode="json") for run in runs]


async def _publish_queued_sync_job(job_id: str, sheet_id: str) -> None:
    sync_status = "queued"
    message: str | None = None
    automation_payload: list[dict] = []
    await manager.broadcast(sheet_id, {"type": "sync.status", "sync_status": "syncing"})
    with SessionLocal() as db:
        job = run_sync_job_by_id(db, job_id)
        sheet = db.get(Sheet, sheet_id)
        if sheet is not None:
            sync_status = sheet.sync_status
        if job is not None:
            message = job.message
        automation_event = None
        if sheet is not None and sync_status == "synced":
            automation_event = "sync_completed"
        elif sheet is not None and sync_status in {"failed", "needs_permission", "needs_config"}:
            automation_event = "sync_failed"
        if sheet is not None and automation_event:
            runs = trigger_sheet_automations(
                db,
                sheet,
                automation_event,
                actor_email="SmartPage Sync",
                context={"sync_status": sync_status, "message": message or ""},
            )
            automation_payload = _automation_runs_payload(db, runs)
    await manager.broadcast(
        sheet_id,
        {"type": "sync.status", "sync_status": sync_status, "message": message},
    )
    if automation_payload:
        await manager.broadcast(sheet_id, {"type": "automation.runs", "runs": automation_payload})


def _grid_payload(db: DbSession, sheet: Sheet) -> GridOut:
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
    views = db.scalars(select(View).where(View.sheet_id == sheet.id).order_by(View.created_at)).all()
    latest_sync_job = db.scalar(
        select(SyncJob).where(SyncJob.sheet_id == sheet.id).order_by(SyncJob.created_at.desc()).limit(1)
    )
    return GridOut(
        sheet=sheet,
        columns=columns,
        rows=rows,
        cells=cells,
        views=views,
        latest_sync_job=latest_sync_job,
    )


def _catalog_rename_failure_message(exc: Exception) -> str:
    return f"Catalog table rename failed: {' '.join(str(exc).split())[:900]}"


def _try_rename_catalog_table(
    db: DbSession,
    sheet: Sheet,
    workspace_name: str | None = None,
    project_name: str | None = None,
    sheet_name: str | None = None,
) -> None:
    try:
        rename_databricks_table_for_sheet(
            db,
            sheet,
            workspace_name=workspace_name,
            project_name=project_name,
            sheet_name=sheet_name,
        )
    except Exception as exc:
        db.add(
            SyncJob(
                tenant_id=sheet.tenant_id,
                sheet_id=sheet.id,
                status="failed",
                message=_catalog_rename_failure_message(exc),
                finished_at=datetime.now(timezone.utc),
            )
        )
        sheet.sync_status = "failed"


def _reconcile_catalog_table_names(db: DbSession, sheets: list[Sheet]) -> None:
    for sheet in sheets:
        previous_table_name = sheet.databricks_table_name
        _try_rename_catalog_table(db, sheet)
        if previous_table_name and sheet.databricks_table_name != previous_table_name:
            queue_sync_job(db, sheet)


@router.get("", response_model=list[SheetOut])
def list_sheets(
    db: DbSession,
    actor: ActorDep,
    refresh_catalog: bool = Query(default=True),
) -> list[Sheet]:
    if refresh_catalog:
        import_databricks_catalog_if_actor_empty(db, actor)
    ensure_default_scope(db, actor)
    db.commit()
    sheets = db.scalars(
        select(Sheet).where(Sheet.tenant_id == actor.tenant_id).order_by(Sheet.updated_at.desc())
    ).all()
    if refresh_catalog:
        _reconcile_catalog_table_names(db, sheets)
        db.commit()
    return filter_sheets_for_actor(db, actor, sheets)


@router.post("/imports/databricks")
def import_databricks_sheets(db: DbSession, actor: ActorDep) -> dict[str, int]:
    imported = import_databricks_catalog(db, actor)
    ensure_default_scope(db, actor)
    db.commit()
    return {"imported": imported}


@router.post("", response_model=SheetOut, status_code=status.HTTP_201_CREATED)
def create_sheet(payload: SheetCreate, db: DbSession, actor: ActorDep) -> Sheet:
    _, default_project = ensure_default_scope(db, actor)
    project_id = (
        get_tenant_project(db, actor, payload.project_id).id
        if payload.project_id
        else default_project.id
    )
    require_scope_access(db, actor, "project", project_id, "edit")
    sheet = Sheet(
        tenant_id=actor.tenant_id,
        project_id=project_id,
        name=payload.name,
        description=payload.description,
        created_by=actor.user_id,
    )
    db.add(sheet)
    db.flush()
    ensure_creator_all_grant(db, actor, "sheet", sheet.id, actor.email)
    create_default_grid(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "sheet.created",
        {"name": sheet.name},
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(sheet)
    return sheet


@router.get("/{sheet_id}", response_model=SheetOut)
def get_sheet(sheet_id: str, db: DbSession, actor: ActorDep) -> Sheet:
    return get_tenant_sheet(db, actor, sheet_id)


@router.patch("/{sheet_id}", response_model=SheetOut)
def update_sheet(sheet_id: str, payload: SheetUpdate, db: DbSession, actor: ActorDep) -> Sheet:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    updates = payload.model_dump(exclude_unset=True)
    next_name = payload.name if payload.name is not None else sheet.name
    target_project: Project | None = db.get(Project, sheet.project_id) if sheet.project_id else None
    if "project_id" in updates:
        _, default_project = ensure_default_scope(db, actor)
        target_project = (
            get_tenant_project(db, actor, payload.project_id)
            if payload.project_id
            else default_project
        )
        require_scope_access(db, actor, "project", target_project.id, "edit")
    target_workspace = db.get(Workspace, target_project.workspace_id) if target_project else None
    name_changed = payload.name is not None and payload.name != sheet.name
    project_changed = target_project is not None and target_project.id != sheet.project_id
    if name_changed or project_changed:
        _try_rename_catalog_table(
            db,
            sheet,
            workspace_name=target_workspace.name if target_workspace else None,
            project_name=target_project.name if target_project else None,
            sheet_name=next_name,
        )
    if payload.name is not None:
        sheet.name = payload.name
    if payload.description is not None:
        sheet.description = payload.description
    if target_project is not None and "project_id" in updates:
        sheet.project_id = target_project.id
    if name_changed or project_changed:
        queue_sync_job(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "sheet.updated",
        updates,
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(sheet)
    return sheet


@router.post("/{sheet_id}/duplicate", response_model=SheetOut, status_code=status.HTTP_201_CREATED)
def duplicate_sheet(
    sheet_id: str,
    db: DbSession,
    actor: ActorDep,
    payload: SheetDuplicate | None = None,
) -> Sheet:
    source = get_tenant_sheet(db, actor, sheet_id, "edit")
    target_project_id = (
        get_tenant_project(db, actor, payload.project_id).id
        if payload and payload.project_id
        else source.project_id
    )
    if target_project_id:
        require_scope_access(db, actor, "project", target_project_id, "edit")
    target = Sheet(
        tenant_id=actor.tenant_id,
        project_id=target_project_id,
        name=(payload.name.strip() if payload and payload.name else f"{source.name} copy"),
        description=source.description,
        created_by=actor.user_id,
    )
    db.add(target)
    db.flush()
    ensure_creator_all_grant(db, actor, "sheet", target.id, actor.email)

    column_map: dict[str, str] = {}
    source_columns = db.scalars(
        select(SheetColumn).where(SheetColumn.sheet_id == source.id).order_by(SheetColumn.position)
    ).all()
    for column in source_columns:
        copy = SheetColumn(
            sheet_id=target.id,
            name=column.name,
            type=column.type,
            position=column.position,
            width=column.width,
            options=column.options,
            required=column.required,
            hidden=column.hidden,
            deleted_at=column.deleted_at,
        )
        db.add(copy)
        db.flush()
        column_map[column.id] = copy.id

    row_map: dict[str, str] = {}
    source_rows = db.scalars(
        select(SheetRow).where(SheetRow.sheet_id == source.id).order_by(SheetRow.position)
    ).all()
    for row in source_rows:
        copy = SheetRow(
            sheet_id=target.id,
            position=row.position,
            height=row.height,
            hidden=row.hidden,
            deleted_at=row.deleted_at,
        )
        db.add(copy)
        db.flush()
        row_map[row.id] = copy.id

    source_cells = db.scalars(select(CellValue).where(CellValue.sheet_id == source.id)).all()
    for cell in source_cells:
        if cell.row_id not in row_map or cell.column_id not in column_map:
            continue
        db.add(
            CellValue(
                sheet_id=target.id,
                row_id=row_map[cell.row_id],
                column_id=column_map[cell.column_id],
                value=cell.value,
                display_value=cell.display_value,
                formatting=cell.formatting,
                version=1,
                updated_by=actor.user_id,
            )
        )

    source_views = db.scalars(select(View).where(View.sheet_id == source.id).order_by(View.created_at)).all()
    for view in source_views:
        db.add(
            View(
                sheet_id=target.id,
                name=view.name,
                filters=view.filters,
                sorts=view.sorts,
                hidden_columns=view.hidden_columns,
            )
        )

    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "sheet.duplicated",
        {"source_sheet_id": source.id, "name": target.name},
        sheet_id=target.id,
    )
    db.commit()
    db.refresh(target)
    return target


@router.delete("/{sheet_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_sheet(sheet_id: str, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "all")
    form_ids = db.scalars(select(SheetForm.id).where(SheetForm.sheet_id == sheet.id)).all()
    automation_rule_ids = db.scalars(select(AutomationRule.id).where(AutomationRule.sheet_id == sheet.id)).all()
    if automation_rule_ids:
        db.execute(delete(AutomationRun).where(AutomationRun.rule_id.in_(automation_rule_ids)))
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "sheet", AccessGrant.scope_id == sheet.id))
    db.execute(delete(AutomationRule).where(AutomationRule.sheet_id == sheet.id))
    if form_ids:
        db.execute(delete(FormSubmission).where(FormSubmission.form_id.in_(form_ids)))
        db.execute(delete(FormField).where(FormField.form_id.in_(form_ids)))
        db.execute(delete(SheetForm).where(SheetForm.id.in_(form_ids)))
    db.execute(delete(CellValue).where(CellValue.sheet_id == sheet.id))
    db.execute(delete(View).where(View.sheet_id == sheet.id))
    db.execute(delete(SyncJob).where(SyncJob.sheet_id == sheet.id))
    db.execute(delete(SheetColumn).where(SheetColumn.sheet_id == sheet.id))
    db.execute(delete(SheetRow).where(SheetRow.sheet_id == sheet.id))
    db.delete(sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "sheet.deleted",
        {"sheet_id": sheet.id, "name": sheet.name, "form_ids": list(form_ids)},
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{sheet_id}/grid", response_model=GridOut)
def get_grid(sheet_id: str, db: DbSession, actor: ActorDep) -> GridOut:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    if sheet.project_id is None:
        _, default_project = ensure_default_scope(db, actor)
        sheet.project_id = default_project.id
        db.commit()
        db.refresh(sheet)
    if evaluate_formulas(db, sheet):
        db.commit()
    return _grid_payload(db, sheet)


def _unique_column_name(base_name: str, existing_names: set[str]) -> str:
    name = base_name
    suffix = 2
    while name.lower() in existing_names:
        name = f"{base_name} {suffix}"
        suffix += 1
    existing_names.add(name.lower())
    return name


@router.post("/{sheet_id}/columns", response_model=ColumnOut, status_code=status.HTTP_201_CREATED)
async def create_column(sheet_id: str, payload: ColumnCreate, db: DbSession, actor: ActorDep) -> SheetColumn:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    next_position = next_column_position(db, sheet.id)
    position = payload.position if payload.position is not None else next_position
    position = max(0, min(position, next_position))
    db.execute(
        update(SheetColumn)
        .where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
            SheetColumn.position >= position,
        )
        .values(position=SheetColumn.position + 1)
    )
    column = SheetColumn(
        sheet_id=sheet.id,
        name=payload.name,
        type=payload.type,
        position=position,
        width=payload.width,
        options=payload.options,
        required=payload.required,
    )
    db.add(column)
    db.flush()
    attach_columns_to_existing_forms(db, sheet.id, [column])
    queue_sync_job(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "column.created",
        payload.model_dump(),
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(column)
    await manager.broadcast(sheet.id, {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")})
    return column


@router.post("/{sheet_id}/columns/batch", response_model=list[ColumnOut], status_code=status.HTTP_201_CREATED)
async def create_columns(sheet_id: str, payload: ColumnBulkCreate, db: DbSession, actor: ActorDep) -> list[SheetColumn]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    next_position = next_column_position(db, sheet.id)
    position = payload.position if payload.position is not None else next_position
    position = max(0, min(position, next_position))
    db.execute(
        update(SheetColumn)
        .where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.deleted_at.is_(None),
            SheetColumn.position >= position,
        )
        .values(position=SheetColumn.position + payload.count)
    )
    existing_names = {
        name.lower()
        for name in db.scalars(
            select(SheetColumn.name).where(
                SheetColumn.sheet_id == sheet.id,
                SheetColumn.deleted_at.is_(None),
            )
        )
    }
    columns = [
        SheetColumn(
            sheet_id=sheet.id,
            name=_unique_column_name(default_column_name(position + index), existing_names),
            type=payload.type,
            position=position + index,
            width=payload.width,
            options={},
        )
        for index in range(payload.count)
    ]
    db.add_all(columns)
    db.flush()
    attach_columns_to_existing_forms(db, sheet.id, columns)
    queue_sync_job(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "columns.created",
        payload.model_dump(exclude_none=True),
        sheet_id=sheet.id,
    )
    db.commit()
    for column in columns:
        db.refresh(column)
    await manager.broadcast(
        sheet.id,
        {"type": "column.updated", "columns": [ColumnOut.model_validate(column).model_dump(mode="json") for column in columns]},
    )
    return columns


@router.patch("/{sheet_id}/columns/{column_id}", response_model=ColumnOut)
async def update_column(
    sheet_id: str,
    column_id: str,
    payload: ColumnUpdate,
    db: DbSession,
    actor: ActorDep,
) -> SheetColumn:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    column = _target_column(db, sheet.id, column_id)
    updates = payload.model_dump(exclude_unset=True)
    target_position = updates.pop("position", None)
    if target_position is not None:
        max_position = next_column_position(db, sheet.id) - 1
        target_position = max(0, min(target_position, max_position))
        if target_position < column.position:
            db.execute(
                update(SheetColumn)
                .where(
                    SheetColumn.sheet_id == sheet.id,
                    SheetColumn.deleted_at.is_(None),
                    SheetColumn.id != column.id,
                    SheetColumn.position >= target_position,
                    SheetColumn.position < column.position,
                )
                .values(position=SheetColumn.position + 1)
            )
            column.position = target_position
        elif target_position > column.position:
            db.execute(
                update(SheetColumn)
                .where(
                    SheetColumn.sheet_id == sheet.id,
                    SheetColumn.deleted_at.is_(None),
                    SheetColumn.id != column.id,
                    SheetColumn.position > column.position,
                    SheetColumn.position <= target_position,
                )
                .values(position=SheetColumn.position - 1)
            )
            column.position = target_position
    for key, value in updates.items():
        setattr(column, key, value)
    queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "column.updated", updates, sheet_id=sheet.id)
    db.commit()
    db.refresh(column)
    await manager.broadcast(sheet.id, {"type": "column.updated", "column": ColumnOut.model_validate(column).model_dump(mode="json")})
    return column


def _target_row(db: DbSession, sheet_id: str, row_id: str) -> SheetRow:
    row = db.scalar(
        select(SheetRow).where(
            SheetRow.id == row_id,
            SheetRow.sheet_id == sheet_id,
            SheetRow.hidden.is_(False),
            SheetRow.deleted_at.is_(None),
        )
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Row not found.")
    return row


def _row_insert_position(db: DbSession, sheet_id: str, payload: RowCreate) -> int:
    if payload.after_row_id and payload.before_row_id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Use after_row_id or before_row_id, not both.",
        )
    if payload.after_row_id:
        return _target_row(db, sheet_id, payload.after_row_id).position + 1
    if payload.before_row_id:
        return _target_row(db, sheet_id, payload.before_row_id).position
    return next_row_position(db, sheet_id)


@router.post("/{sheet_id}/rows", response_model=list[RowOut], status_code=status.HTTP_201_CREATED)
async def create_rows(sheet_id: str, payload: RowCreate, db: DbSession, actor: ActorDep) -> list[SheetRow]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    start = _row_insert_position(db, sheet.id, payload)
    db.execute(
        update(SheetRow)
        .where(
            SheetRow.sheet_id == sheet.id,
            SheetRow.deleted_at.is_(None),
            SheetRow.position >= start,
        )
        .values(position=SheetRow.position + payload.count)
    )
    rows = [SheetRow(sheet_id=sheet.id, position=start + index) for index in range(payload.count)]
    db.add_all(rows)
    queue_sync_job(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "rows.created",
        payload.model_dump(exclude_none=True),
        sheet_id=sheet.id,
    )
    db.commit()
    for row in rows:
        db.refresh(row)
    rows_payload = [RowOut.model_validate(row).model_dump(mode="json") for row in rows]
    automation_payload = _automation_runs_payload(
        db,
        trigger_sheet_automations(
            db,
            sheet,
            "row_added",
            actor_user_id=actor.user_id,
            actor_email=actor.email,
            context={"rows": rows_payload},
        ),
    )
    await manager.broadcast(
        sheet.id,
        {"type": "row.created", "rows": rows_payload},
    )
    if automation_payload:
        await manager.broadcast(sheet.id, {"type": "automation.runs", "runs": automation_payload})
    return rows


def _target_column(db: DbSession, sheet_id: str, column_id: str) -> SheetColumn:
    column = db.scalar(
        select(SheetColumn).where(
            SheetColumn.id == column_id,
            SheetColumn.sheet_id == sheet_id,
            SheetColumn.deleted_at.is_(None),
        )
    )
    if column is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Column not found.")
    return column


def _resequence_columns(db: DbSession, sheet_id: str) -> None:
    columns = db.scalars(
        select(SheetColumn)
        .where(SheetColumn.sheet_id == sheet_id, SheetColumn.deleted_at.is_(None))
        .order_by(SheetColumn.position, SheetColumn.created_at)
    ).all()
    for position, column in enumerate(columns):
        column.position = position


def _resequence_rows(db: DbSession, sheet_id: str) -> None:
    rows = db.scalars(
        select(SheetRow)
        .where(SheetRow.sheet_id == sheet_id, SheetRow.deleted_at.is_(None))
        .order_by(SheetRow.position, SheetRow.created_at)
    ).all()
    for position, row in enumerate(rows):
        row.position = position


@router.delete("/{sheet_id}/columns/{column_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_column(sheet_id: str, column_id: str, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    column = _target_column(db, sheet.id, column_id)
    queue_sync_job(db, sheet)
    db.execute(delete(CellValue).where(CellValue.column_id == column.id))
    db.execute(delete(FormField).where(FormField.column_id == column.id))
    db.delete(column)
    db.flush()
    _resequence_columns(db, sheet.id)
    audit(db, actor.tenant_id, actor.user_id, "column.deleted", {"column_id": column.id}, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "column.updated", "column_id": column.id, "sync_status": sheet.sync_status})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{sheet_id}/columns/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_columns(sheet_id: str, payload: IdBatchRequest, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    column_ids = list(dict.fromkeys(payload.ids))
    columns = db.scalars(
        select(SheetColumn).where(
            SheetColumn.sheet_id == sheet.id,
            SheetColumn.id.in_(column_ids),
            SheetColumn.deleted_at.is_(None),
        )
    ).all()
    if len(columns) != len(column_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more columns were not found.")
    queue_sync_job(db, sheet)
    db.execute(delete(CellValue).where(CellValue.column_id.in_(column_ids)))
    db.execute(delete(FormField).where(FormField.column_id.in_(column_ids)))
    db.execute(delete(SheetColumn).where(SheetColumn.id.in_(column_ids)))
    _resequence_columns(db, sheet.id)
    audit(db, actor.tenant_id, actor.user_id, "columns.deleted", {"column_ids": column_ids}, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "column.updated", "column_ids": column_ids, "sync_status": sheet.sync_status})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{sheet_id}/rows/{row_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_row(sheet_id: str, row_id: str, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    row = _target_row(db, sheet.id, row_id)
    queue_sync_job(db, sheet)
    db.execute(delete(CellValue).where(CellValue.row_id == row.id))
    db.delete(row)
    db.flush()
    _resequence_rows(db, sheet.id)
    audit(db, actor.tenant_id, actor.user_id, "row.deleted", {"row_id": row.id}, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "row.deleted", "row_id": row.id, "sync_status": sheet.sync_status})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{sheet_id}/rows/delete", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rows(sheet_id: str, payload: IdBatchRequest, db: DbSession, actor: ActorDep) -> Response:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    row_ids = list(dict.fromkeys(payload.ids))
    rows = db.scalars(
        select(SheetRow).where(
            SheetRow.sheet_id == sheet.id,
            SheetRow.id.in_(row_ids),
            SheetRow.deleted_at.is_(None),
        )
    ).all()
    if len(rows) != len(row_ids):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="One or more rows were not found.")
    queue_sync_job(db, sheet)
    db.execute(delete(CellValue).where(CellValue.row_id.in_(row_ids)))
    db.execute(delete(SheetRow).where(SheetRow.id.in_(row_ids)))
    _resequence_rows(db, sheet.id)
    audit(db, actor.tenant_id, actor.user_id, "rows.deleted", {"row_ids": row_ids}, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "row.deleted", "row_ids": row_ids, "sync_status": sheet.sync_status})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{sheet_id}/rows/{row_id}", response_model=RowOut)
async def update_row(
    sheet_id: str,
    row_id: str,
    payload: RowUpdate,
    db: DbSession,
    actor: ActorDep,
) -> SheetRow:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    row = _target_row(db, sheet.id, row_id)
    if payload.position is not None:
        max_position = next_row_position(db, sheet.id) - 1
        target_position = max(0, min(payload.position, max_position))
        if target_position < row.position:
            db.execute(
                update(SheetRow)
                .where(
                    SheetRow.sheet_id == sheet.id,
                    SheetRow.deleted_at.is_(None),
                    SheetRow.id != row.id,
                    SheetRow.position >= target_position,
                    SheetRow.position < row.position,
                )
                .values(position=SheetRow.position + 1)
            )
            row.position = target_position
        elif target_position > row.position:
            db.execute(
                update(SheetRow)
                .where(
                    SheetRow.sheet_id == sheet.id,
                    SheetRow.deleted_at.is_(None),
                    SheetRow.id != row.id,
                    SheetRow.position > row.position,
                    SheetRow.position <= target_position,
                )
                .values(position=SheetRow.position - 1)
            )
            row.position = target_position
    if payload.height is not None:
        row.height = payload.height
    if payload.hidden is not None:
        row.hidden = payload.hidden
    queue_sync_job(db, sheet)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "row.updated",
        payload.model_dump(exclude_unset=True),
        sheet_id=sheet.id,
    )
    db.commit()
    db.refresh(row)
    await manager.broadcast(
        sheet.id,
        {"type": "row.updated", "row": RowOut.model_validate(row).model_dump(mode="json")},
    )
    return row


@router.post("/{sheet_id}/columns/unhide-all", response_model=list[ColumnOut])
async def unhide_columns(sheet_id: str, db: DbSession, actor: ActorDep) -> list[SheetColumn]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    columns = db.scalars(
        select(SheetColumn).where(SheetColumn.sheet_id == sheet.id, SheetColumn.deleted_at.is_(None))
    ).all()
    for column in columns:
        column.hidden = False
    queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "columns.unhidden", {"count": len(columns)}, sheet_id=sheet.id)
    db.commit()
    for column in columns:
        db.refresh(column)
    await manager.broadcast(sheet.id, {"type": "column.updated", "count": len(columns)})
    return columns


@router.post("/{sheet_id}/rows/unhide-all", response_model=list[RowOut])
async def unhide_rows(sheet_id: str, db: DbSession, actor: ActorDep) -> list[SheetRow]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    rows = db.scalars(
        select(SheetRow).where(SheetRow.sheet_id == sheet.id, SheetRow.deleted_at.is_(None))
    ).all()
    for row in rows:
        row.hidden = False
    queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "rows.unhidden", {"count": len(rows)}, sheet_id=sheet.id)
    db.commit()
    for row in rows:
        db.refresh(row)
    await manager.broadcast(sheet.id, {"type": "row.updated", "count": len(rows)})
    return rows


@router.post("/{sheet_id}/cells/batch", response_model=CellBatchResponse)
async def update_cells(
    sheet_id: str,
    payload: CellBatchRequest,
    db: DbSession,
    actor: ActorDep,
) -> CellBatchResponse:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    row_ids = {edit.row_id for edit in payload.edits}
    column_ids = {edit.column_id for edit in payload.edits}
    rows = {
        row.id: row
        for row in db.scalars(
            select(SheetRow).where(SheetRow.sheet_id == sheet.id, SheetRow.id.in_(row_ids))
        ).all()
    }
    columns = {
        column.id: column
        for column in db.scalars(
            select(SheetColumn).where(SheetColumn.sheet_id == sheet.id, SheetColumn.id.in_(column_ids))
        ).all()
    }

    updated_cells: list[CellValue] = []
    for edit in payload.edits:
        row = rows.get(edit.row_id)
        column = columns.get(edit.column_id)
        if row is None or column is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="One or more edited rows or columns were not found.",
            )
        updated_cells.append(
            upsert_cell(db, sheet, row, column, edit.value, actor.user_id, edit.formatting)
        )

    queue_sync_job(db, sheet)
    db.flush()
    formula_cells = evaluate_formulas(db, sheet)
    response_cells_by_id = {cell.id: cell for cell in updated_cells}
    for cell in formula_cells:
        response_cells_by_id[cell.id] = cell
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "cells.updated",
        {"count": len(updated_cells)},
        sheet_id=sheet.id,
    )
    db.commit()
    response_cells = list(response_cells_by_id.values())
    for cell in response_cells:
        db.refresh(cell)

    cells_payload = [CellOut.model_validate(cell).model_dump(mode="json") for cell in response_cells]
    automation_payload = _automation_runs_payload(
        db,
        trigger_sheet_automations(
            db,
            sheet,
            "cell_changed",
            actor_user_id=actor.user_id,
            actor_email=actor.email,
            context={"cells": cells_payload},
        ),
    )
    await manager.broadcast(
        sheet.id,
        {"type": "cells.updated", "cells": cells_payload, "sync_status": sheet.sync_status},
    )
    if automation_payload:
        await manager.broadcast(sheet.id, {"type": "automation.runs", "runs": automation_payload})
    return CellBatchResponse(cells=response_cells, sync_status=sheet.sync_status)


@router.get("/{sheet_id}/views", response_model=list[ViewOut])
def list_views(sheet_id: str, db: DbSession, actor: ActorDep) -> list[View]:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    return db.scalars(select(View).where(View.sheet_id == sheet.id).order_by(View.created_at)).all()


@router.post("/{sheet_id}/views", response_model=ViewOut, status_code=status.HTTP_201_CREATED)
async def create_view(sheet_id: str, payload: ViewCreate, db: DbSession, actor: ActorDep) -> View:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    view = View(sheet_id=sheet.id, **payload.model_dump())
    db.add(view)
    audit(db, actor.tenant_id, actor.user_id, "view.created", payload.model_dump(), sheet_id=sheet.id)
    db.commit()
    db.refresh(view)
    await manager.broadcast(sheet.id, {"type": "view.updated", "view": ViewOut.model_validate(view).model_dump(mode="json")})
    return view


@router.patch("/{sheet_id}/views/{view_id}", response_model=ViewOut)
async def update_view(
    sheet_id: str,
    view_id: str,
    payload: ViewUpdate,
    db: DbSession,
    actor: ActorDep,
) -> View:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    view = db.scalar(select(View).where(View.sheet_id == sheet.id, View.id == view_id))
    if view is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="View not found.")
    updates = payload.model_dump(exclude_unset=True)
    for key, value in updates.items():
        setattr(view, key, value)
    audit(db, actor.tenant_id, actor.user_id, "view.updated", updates, sheet_id=sheet.id)
    db.commit()
    db.refresh(view)
    await manager.broadcast(sheet.id, {"type": "view.updated", "view": ViewOut.model_validate(view).model_dump(mode="json")})
    return view


@router.post("/{sheet_id}/imports/csv")
async def import_csv(
    sheet_id: str,
    db: DbSession,
    actor: ActorDep,
    file: UploadFile = File(...),
) -> dict[str, int]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    content = await file.read()
    stats = import_sheet_csv(db, sheet, content.decode("utf-8-sig"), actor.user_id)
    queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "csv.imported", stats, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "sync.status", "sync_status": sheet.sync_status})
    return stats


@router.post("/{sheet_id}/imports/excel")
async def import_excel(
    sheet_id: str,
    db: DbSession,
    actor: ActorDep,
    file: UploadFile = File(...),
) -> dict[str, int]:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    content = await file.read()
    try:
        stats = import_sheet_excel(db, sheet, content, actor.user_id)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "excel.imported", stats, sheet_id=sheet.id)
    db.commit()
    await manager.broadcast(sheet.id, {"type": "sync.status", "sync_status": sheet.sync_status})
    return stats


@router.get("/{sheet_id}/exports/csv")
def export_csv(sheet_id: str, db: DbSession, actor: ActorDep) -> StreamingResponse:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    csv_text = export_sheet_csv(db, sheet)
    response = StreamingResponse(StringIO(csv_text), media_type="text/csv")
    response.headers["Content-Disposition"] = f'attachment; filename="{csv_response_filename(sheet.name)}"'
    return response


@router.get("/{sheet_id}/exports/xlsx")
def export_xlsx(sheet_id: str, db: DbSession, actor: ActorDep) -> StreamingResponse:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    workbook = export_sheet_xlsx(db, sheet)
    response = StreamingResponse(
        BytesIO(workbook),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{safe_export_filename(sheet.name, "xlsx")}"'
    )
    return response


@router.get("/{sheet_id}/exports/pdf")
def export_pdf(sheet_id: str, db: DbSession, actor: ActorDep) -> StreamingResponse:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    document = export_sheet_pdf(db, sheet)
    response = StreamingResponse(BytesIO(document), media_type="application/pdf")
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{safe_export_filename(sheet.name, "pdf")}"'
    )
    return response


@router.get("/{sheet_id}/sync", response_model=SyncJobOut | None)
def get_sync_status(sheet_id: str, db: DbSession, actor: ActorDep) -> SyncJob | None:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    return db.scalar(
        select(SyncJob).where(SyncJob.sheet_id == sheet.id).order_by(SyncJob.created_at.desc()).limit(1)
    )


@router.get("/{sheet_id}/sync/target", response_model=SyncTargetOut)
def get_sync_target(sheet_id: str, db: DbSession, actor: ActorDep) -> SyncTargetOut:
    sheet = get_tenant_sheet(db, actor, sheet_id)
    return SyncTargetOut.model_validate(sync_target_for_sheet(db, sheet))


@router.post("/{sheet_id}/sync", response_model=SyncJobOut, status_code=status.HTTP_202_ACCEPTED)
async def queue_sync(
    sheet_id: str,
    background_tasks: BackgroundTasks,
    db: DbSession,
    actor: ActorDep,
) -> SyncJob:
    sheet = get_tenant_sheet(db, actor, sheet_id, "edit")
    job = queue_sync_job(db, sheet)
    audit(db, actor.tenant_id, actor.user_id, "sync.queued", {}, sheet_id=sheet.id)
    db.commit()
    db.refresh(job)
    background_tasks.add_task(_publish_queued_sync_job, job.id, sheet.id)
    await manager.broadcast(sheet.id, {"type": "sync.status", "sync_status": sheet.sync_status})
    return job
