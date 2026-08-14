from typing import Annotated
from typing import Any

from fastapi import APIRouter, Depends

from app.auth import AuthIdentity, ensure_actor, resolve_identity
from app.deps import DbSession
from app.schemas import Actor
from app.services.permissions import is_superuser

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/api/me")
def current_user(
    db: DbSession,
    identity: Annotated[AuthIdentity, Depends(resolve_identity)],
) -> dict[str, Any]:
    tenant, user, membership = ensure_actor(db, identity)
    actor = Actor(user_id=user.id, tenant_id=tenant.id, email=user.email, role=membership.role)
    return {
        "user_id": user.id,
        "email": user.email,
        "name": user.name or identity.name or user.email,
        "tenant_id": tenant.id,
        "tenant_name": tenant.name,
        "role": membership.role,
        "is_superuser": is_superuser(actor),
    }
