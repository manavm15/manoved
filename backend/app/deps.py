from typing import Annotated

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import AuthIdentity, ensure_actor, resolve_identity
from app.database import get_db
from app.models import Sheet
from app.schemas import Actor
from app.services.permissions import require_sheet_access


DbSession = Annotated[Session, Depends(get_db)]


def get_actor(
    db: DbSession,
    identity: Annotated[AuthIdentity, Depends(resolve_identity)],
) -> Actor:
    tenant, user, membership = ensure_actor(db, identity)
    return Actor(user_id=user.id, tenant_id=tenant.id, email=user.email, role=membership.role)


ActorDep = Annotated[Actor, Depends(get_actor)]


def get_tenant_sheet(db: Session, actor: Actor, sheet_id: str, required_level: str = "view") -> Sheet:
    sheet = db.scalar(select(Sheet).where(Sheet.id == sheet_id, Sheet.tenant_id == actor.tenant_id))
    if sheet is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sheet not found.")
    require_sheet_access(db, actor, sheet, required_level)
    return sheet
