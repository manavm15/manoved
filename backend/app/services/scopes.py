from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fastapi import HTTPException, status

from app.models import AccessGrant, Project, Sheet, Workspace
from app.schemas import Actor


def next_workspace_position(db: Session, tenant_id: str) -> int:
    value = db.scalar(select(func.max(Workspace.position)).where(Workspace.tenant_id == tenant_id))
    return 0 if value is None else value + 1


def next_project_position(db: Session, workspace_id: str) -> int:
    value = db.scalar(select(func.max(Project.position)).where(Project.workspace_id == workspace_id))
    return 0 if value is None else value + 1


def get_tenant_project(db: Session, actor: Actor, project_id: str) -> Project:
    project = db.scalar(
        select(Project)
        .join(Workspace)
        .where(Project.id == project_id, Workspace.tenant_id == actor.tenant_id)
    )
    if project is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Project not found.")
    return project


def _ensure_actor_grant(db: Session, actor: Actor, scope_type: str, scope_id: str) -> None:
    exists = db.scalar(
        select(AccessGrant.id).where(
            AccessGrant.tenant_id == actor.tenant_id,
            AccessGrant.scope_type == scope_type,
            AccessGrant.scope_id == scope_id,
            AccessGrant.user_email == actor.email.lower(),
        )
    )
    if exists:
        return
    db.add(
        AccessGrant(
            tenant_id=actor.tenant_id,
            scope_type=scope_type,
            scope_id=scope_id,
            user_id=actor.user_id,
            user_email=actor.email.lower(),
            level="all",
            created_by=actor.user_id,
        )
    )


def ensure_default_scope(db: Session, actor: Actor) -> tuple[Workspace, Project]:
    for attempt in range(2):
        try:
            return _ensure_default_scope_once(db, actor)
        except IntegrityError:
            db.rollback()
            if attempt:
                raise
    raise RuntimeError("Unable to resolve SmartPage workspace scope.")


def _ensure_default_scope_once(db: Session, actor: Actor) -> tuple[Workspace, Project]:
    created_workspace = False
    created_project = False
    workspace = db.scalar(
        select(Workspace)
        .where(Workspace.tenant_id == actor.tenant_id)
        .order_by(Workspace.position)
        .limit(1)
    )
    if workspace is None:
        workspace = Workspace(tenant_id=actor.tenant_id, name="Workspace", position=0, created_by=actor.user_id)
        db.add(workspace)
        db.flush()
        created_workspace = True

    project = db.scalar(
        select(Project)
        .where(Project.workspace_id == workspace.id)
        .order_by(Project.position)
        .limit(1)
    )
    if project is None:
        project = Project(workspace_id=workspace.id, name="General", position=0, created_by=actor.user_id)
        db.add(project)
        db.flush()
        created_project = True

    if created_workspace:
        _ensure_actor_grant(db, actor, "workspace", workspace.id)
    if created_project:
        _ensure_actor_grant(db, actor, "project", project.id)

    unscoped_sheets = db.scalars(
        select(Sheet).where(Sheet.tenant_id == actor.tenant_id, Sheet.project_id.is_(None))
    ).all()
    for sheet in unscoped_sheets:
        sheet.project_id = project.id
    if unscoped_sheets:
        db.flush()

    return workspace, project
