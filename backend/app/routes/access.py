from fastapi import APIRouter, HTTPException, Response, status

from app.deps import ActorDep, DbSession
from app.schemas import AccessGrantCreate, AccessGrantOut, AccessScopeOut, AccessShareCreate, AccessShareOut, DirectoryUserOut
from app.services.automations import send_automation_email
from app.services.permissions import (
    delete_scope_grant,
    effective_access_level,
    grant_scope_access,
    is_superuser,
    list_inherited_scope_grants,
    list_scope_grants,
    scope_name,
    search_directory_users,
)

router = APIRouter(prefix="/api/access", tags=["access"])


def _normalize_share_emails(emails: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for email in emails:
        normalized = str(email or "").strip().lower()
        if normalized and normalized not in seen:
            seen.add(normalized)
            result.append(normalized)
    return result


def _share_email_body(
    actor_email: str,
    scope_type: str,
    scope_name_value: str,
    level: str,
    link: str,
    message: str | None,
) -> str:
    custom_message = f"\n\nMessage from {actor_email}:\n{message.strip()}\n" if message and message.strip() else ""
    return (
        f"{actor_email} shared SmartPage {scope_type} \"{scope_name_value}\" with you.\n\n"
        f"Access level: {level}\n"
        f"Open it here: {link}"
        f"{custom_message}\n\n"
        "This invitation was sent by SmartPage."
    )


@router.get("/users", response_model=list[DirectoryUserOut])
def search_users(db: DbSession, actor: ActorDep, query: str = "") -> list[dict]:
    return search_directory_users(db, actor, query)


@router.get("/{scope_type}/{scope_id}", response_model=AccessScopeOut)
def get_scope_access(scope_type: str, scope_id: str, db: DbSession, actor: ActorDep) -> AccessScopeOut:
    grants = list_scope_grants(db, actor, scope_type, scope_id)
    inherited_grants = list_inherited_scope_grants(db, actor, scope_type, scope_id)
    return AccessScopeOut(
        scope_type=scope_type,
        scope_id=scope_id,
        scope_name=scope_name(db, actor.tenant_id, scope_type, scope_id),
        effective_level=effective_access_level(db, actor, scope_type, scope_id),
        is_superuser=is_superuser(actor),
        grants=grants,
        inherited_grants=inherited_grants,
    )


@router.post("/{scope_type}/{scope_id}", response_model=AccessGrantOut, status_code=status.HTTP_201_CREATED)
def upsert_scope_access(
    scope_type: str,
    scope_id: str,
    payload: AccessGrantCreate,
    db: DbSession,
    actor: ActorDep,
):
    grant = grant_scope_access(db, actor, scope_type, scope_id, payload.email, payload.level, payload.name)
    db.commit()
    db.refresh(grant)
    return grant


@router.post("/{scope_type}/{scope_id}/share", response_model=AccessShareOut)
def share_scope_access(
    scope_type: str,
    scope_id: str,
    payload: AccessShareCreate,
    db: DbSession,
    actor: ActorDep,
) -> AccessShareOut:
    emails = _normalize_share_emails(payload.emails)
    if not emails:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Enter at least one email.")
    scope_name_value = scope_name(db, actor.tenant_id, scope_type, scope_id)
    grants = [
        grant_scope_access(db, actor, scope_type, scope_id, email, payload.level, email.split("@", 1)[0])
        for email in emails
    ]
    db.commit()
    for grant in grants:
        db.refresh(grant)

    email_status = "skipped"
    email_message = "Email was not requested."
    if payload.send_email:
        email_result = send_automation_email(
            emails,
            f"SmartPage shared with you: {scope_name_value}",
            _share_email_body(actor.email, scope_type, scope_name_value, payload.level, payload.link, payload.message),
        )
        email_status = email_result.status
        email_message = email_result.message

    return AccessShareOut(link=payload.link, grants=grants, email_status=email_status, email_message=email_message)


@router.delete("/{scope_type}/{scope_id}/{grant_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_scope_access(scope_type: str, scope_id: str, grant_id: str, db: DbSession, actor: ActorDep) -> Response:
    delete_scope_grant(db, actor, scope_type, scope_id, grant_id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
