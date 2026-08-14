from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.deps import ActorDep, DbSession
from app.models import (
    AccessGrant,
    AutomationRule,
    AutomationRun,
    CellValue,
    Project,
    Sheet,
    SheetColumn,
    SheetRow,
    SyncJob,
    View,
    Workspace,
)
from app.schemas import (
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    WorkspaceCreate,
    WorkspaceOut,
    WorkspaceUpdate,
)
from app.services.databricks_import import import_databricks_catalog_if_actor_empty
from app.services.databricks_sync import rename_databricks_table_for_sheet
from app.services.grid import audit, queue_sync_job
from app.services.permissions import ensure_creator_all_grant, filter_workspaces_for_actor, require_scope_access
from app.services.scopes import ensure_default_scope, next_project_position, next_workspace_position

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"])


def _delete_sheet_records(db: DbSession, sheet_ids: list[str]) -> None:
    if not sheet_ids:
        return
    automation_rule_ids = db.scalars(select(AutomationRule.id).where(AutomationRule.sheet_id.in_(sheet_ids))).all()
    if automation_rule_ids:
        db.execute(delete(AutomationRun).where(AutomationRun.rule_id.in_(automation_rule_ids)))
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "sheet", AccessGrant.scope_id.in_(sheet_ids)))
    db.execute(delete(AutomationRule).where(AutomationRule.sheet_id.in_(sheet_ids)))
    db.execute(delete(CellValue).where(CellValue.sheet_id.in_(sheet_ids)))
    db.execute(delete(View).where(View.sheet_id.in_(sheet_ids)))
    db.execute(delete(SyncJob).where(SyncJob.sheet_id.in_(sheet_ids)))
    db.execute(delete(SheetColumn).where(SheetColumn.sheet_id.in_(sheet_ids)))
    db.execute(delete(SheetRow).where(SheetRow.sheet_id.in_(sheet_ids)))
    db.execute(delete(Sheet).where(Sheet.id.in_(sheet_ids)))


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
            )
        )
        sheet.sync_status = "failed"


@router.get("", response_model=list[WorkspaceOut])
def list_workspaces(
    db: DbSession,
    actor: ActorDep,
    refresh_catalog: bool = Query(default=True),
) -> list[Workspace]:
    if refresh_catalog:
        import_databricks_catalog_if_actor_empty(db, actor)
    ensure_default_scope(db, actor)
    db.commit()
    workspaces = db.scalars(
        select(Workspace)
        .options(selectinload(Workspace.projects))
        .where(Workspace.tenant_id == actor.tenant_id)
        .order_by(Workspace.position, Workspace.created_at)
    ).all()
    return filter_workspaces_for_actor(db, actor, workspaces)


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(payload: WorkspaceCreate, db: DbSession, actor: ActorDep) -> Workspace:
    workspace = Workspace(
        tenant_id=actor.tenant_id,
        name=payload.name.strip(),
        position=next_workspace_position(db, actor.tenant_id),
        created_by=actor.user_id,
    )
    db.add(workspace)
    db.flush()
    ensure_creator_all_grant(db, actor, "workspace", workspace.id, actor.email)
    project = Project(workspace_id=workspace.id, name="General", position=0, created_by=actor.user_id)
    db.add(project)
    db.flush()
    ensure_creator_all_grant(db, actor, "project", project.id, actor.email)
    db.commit()
    db.refresh(workspace)
    return workspace


@router.patch("/{workspace_id}", response_model=WorkspaceOut)
def update_workspace(
    workspace_id: str,
    payload: WorkspaceUpdate,
    db: DbSession,
    actor: ActorDep,
) -> Workspace:
    workspace = db.scalar(
        select(Workspace)
        .options(selectinload(Workspace.projects))
        .where(Workspace.id == workspace_id, Workspace.tenant_id == actor.tenant_id)
    )
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    require_scope_access(db, actor, "workspace", workspace.id, "all")
    next_name = payload.name.strip()
    if next_name != workspace.name:
        project_ids = db.scalars(select(Project.id).where(Project.workspace_id == workspace.id)).all()
        sheets = db.scalars(
            select(Sheet).where(
                Sheet.tenant_id == actor.tenant_id,
                Sheet.project_id.in_(project_ids),
            )
        ).all() if project_ids else []
        for sheet in sheets:
            project = db.get(Project, sheet.project_id) if sheet.project_id else None
            _try_rename_catalog_table(
                db,
                sheet,
                workspace_name=next_name,
                project_name=project.name if project else None,
                sheet_name=sheet.name,
            )
        workspace.name = next_name
        for sheet in sheets:
            queue_sync_job(db, sheet)
    db.commit()
    db.refresh(workspace)
    return workspace


@router.delete("/{workspace_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_workspace(workspace_id: str, db: DbSession, actor: ActorDep) -> Response:
    workspace = db.scalar(
        select(Workspace).where(Workspace.id == workspace_id, Workspace.tenant_id == actor.tenant_id)
    )
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    require_scope_access(db, actor, "workspace", workspace.id, "all")
    project_ids = db.scalars(select(Project.id).where(Project.workspace_id == workspace.id)).all()
    sheet_ids = db.scalars(
        select(Sheet.id).where(Sheet.tenant_id == actor.tenant_id, Sheet.project_id.in_(project_ids))
    ).all() if project_ids else []
    _delete_sheet_records(db, sheet_ids)
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "project", AccessGrant.scope_id.in_(project_ids)))
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "workspace", AccessGrant.scope_id == workspace.id))
    if project_ids:
        db.execute(delete(Project).where(Project.id.in_(project_ids)))
    db.delete(workspace)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "workspace.deleted",
        {
            "workspace_id": workspace.id,
            "project_ids": project_ids,
            "sheet_ids": sheet_ids,
            "name": workspace.name,
        },
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{workspace_id}/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    workspace_id: str,
    payload: ProjectCreate,
    db: DbSession,
    actor: ActorDep,
) -> Project:
    workspace = db.scalar(
        select(Workspace).where(Workspace.id == workspace_id, Workspace.tenant_id == actor.tenant_id)
    )
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")
    require_scope_access(db, actor, "workspace", workspace.id, "all")
    project = Project(
        workspace_id=workspace.id,
        name=payload.name.strip(),
        position=next_project_position(db, workspace.id),
        created_by=actor.user_id,
    )
    db.add(project)
    db.flush()
    ensure_creator_all_grant(db, actor, "project", project.id, actor.email)
    db.commit()
    db.refresh(project)
    return project


@router.delete("/{workspace_id}/projects/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(workspace_id: str, project_id: str, db: DbSession, actor: ActorDep) -> Response:
    project = db.scalar(
        select(Project)
        .join(Workspace)
        .where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Workspace.tenant_id == actor.tenant_id,
        )
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    require_scope_access(db, actor, "project", project.id, "all")
    sheet_ids = db.scalars(
        select(Sheet.id).where(Sheet.tenant_id == actor.tenant_id, Sheet.project_id == project.id)
    ).all()
    _delete_sheet_records(db, sheet_ids)
    db.execute(delete(AccessGrant).where(AccessGrant.scope_type == "project", AccessGrant.scope_id == project.id))
    db.delete(project)
    audit(
        db,
        actor.tenant_id,
        actor.user_id,
        "project.deleted",
        {
            "workspace_id": workspace_id,
            "project_id": project.id,
            "sheet_ids": sheet_ids,
            "name": project.name,
        },
    )
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{workspace_id}/projects/{project_id}", response_model=ProjectOut)
def update_project(
    workspace_id: str,
    project_id: str,
    payload: ProjectUpdate,
    db: DbSession,
    actor: ActorDep,
) -> Project:
    project = db.scalar(
        select(Project)
        .join(Workspace)
        .where(
            Project.id == project_id,
            Project.workspace_id == workspace_id,
            Workspace.tenant_id == actor.tenant_id,
        )
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    require_scope_access(db, actor, "project", project.id, "all")
    next_name = payload.name.strip()
    if next_name != project.name:
        sheets = db.scalars(
            select(Sheet).where(Sheet.tenant_id == actor.tenant_id, Sheet.project_id == project.id)
        ).all()
        for sheet in sheets:
            workspace = db.get(Workspace, project.workspace_id)
            _try_rename_catalog_table(
                db,
                sheet,
                workspace_name=workspace.name if workspace else None,
                project_name=next_name,
                sheet_name=sheet.name,
            )
        project.name = next_name
        for sheet in sheets:
            queue_sync_job(db, sheet)
    db.commit()
    db.refresh(project)
    return project
