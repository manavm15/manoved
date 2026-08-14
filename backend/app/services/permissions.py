from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import AccessGrant, Project, Sheet, User, Workspace
from app.schemas import Actor

ACCESS_LEVEL_RANK: dict[str, int] = {
    "view": 10,
    "edit": 20,
    "share": 30,
    "all": 40,
}
RANK_ACCESS_LEVEL = {rank: level for level, rank in ACCESS_LEVEL_RANK.items()}
SCOPE_TYPES = {"workspace", "project", "sheet"}
_GROUP_DIRECTORY_CACHE: dict[str, tuple[float, list[dict[str, str | None]]]] = {}
_GROUP_DIRECTORY_TTL_SECONDS = 600


def normalize_email(email: str) -> str:
    return str(email or "").strip().lower()


def superuser_emails(settings: Settings | None = None) -> set[str]:
    settings = settings or get_settings()
    return {
        normalize_email(email)
        for email in settings.smartpage_superuser_emails.split(",")
        if normalize_email(email)
    }


def is_superuser(actor: Actor, settings: Settings | None = None) -> bool:
    return normalize_email(actor.email) in superuser_emails(settings)


def is_tenant_owner(actor: Actor) -> bool:
    return str(actor.role or "").lower() in {"owner", "admin"}


def level_rank(level: str | None) -> int:
    return ACCESS_LEVEL_RANK.get(str(level or "").lower(), 0)


def rank_level(rank: int) -> str | None:
    eligible = [value for value in ACCESS_LEVEL_RANK.values() if value <= rank]
    return RANK_ACCESS_LEVEL[max(eligible)] if eligible else None


def ensure_access_level(level: str) -> str:
    value = str(level or "").strip().lower()
    if value not in ACCESS_LEVEL_RANK:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Invalid access level.")
    return value


def _workspace_for_scope(db: Session, tenant_id: str, scope_type: str, scope_id: str) -> Workspace | None:
    if scope_type == "workspace":
        return db.scalar(select(Workspace).where(Workspace.id == scope_id, Workspace.tenant_id == tenant_id))
    if scope_type == "project":
        return db.scalar(
            select(Workspace)
            .join(Project)
            .where(Project.id == scope_id, Workspace.tenant_id == tenant_id)
        )
    if scope_type == "sheet":
        return db.scalar(
            select(Workspace)
            .join(Project)
            .join(Sheet)
            .where(Sheet.id == scope_id, Sheet.tenant_id == tenant_id)
        )
    return None


def scope_name(db: Session, tenant_id: str, scope_type: str, scope_id: str) -> str:
    scope = get_scope_object(db, tenant_id, scope_type, scope_id)
    return getattr(scope, "name", scope_id)


def get_scope_object(db: Session, tenant_id: str, scope_type: str, scope_id: str) -> Workspace | Project | Sheet:
    if scope_type not in SCOPE_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scope not found.")
    if scope_type == "workspace":
        scope = db.scalar(select(Workspace).where(Workspace.id == scope_id, Workspace.tenant_id == tenant_id))
    elif scope_type == "project":
        scope = db.scalar(
            select(Project)
            .join(Workspace)
            .where(Project.id == scope_id, Workspace.tenant_id == tenant_id)
        )
    else:
        scope = db.scalar(select(Sheet).where(Sheet.id == scope_id, Sheet.tenant_id == tenant_id))
    if scope is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scope not found.")
    return scope


def _scope_path(db: Session, tenant_id: str, scope_type: str, scope_id: str) -> list[tuple[str, str]]:
    if scope_type == "workspace":
        get_scope_object(db, tenant_id, scope_type, scope_id)
        return [("workspace", scope_id)]
    if scope_type == "project":
        project = get_scope_object(db, tenant_id, scope_type, scope_id)
        return [("workspace", project.workspace_id), ("project", project.id)]
    sheet = get_scope_object(db, tenant_id, scope_type, scope_id)
    path: list[tuple[str, str]] = []
    if sheet.project_id:
        project = db.get(Project, sheet.project_id)
        if project:
            path.append(("workspace", project.workspace_id))
            path.append(("project", project.id))
    path.append(("sheet", sheet.id))
    return path


def _creator_rank(db: Session, actor: Actor, scope_type: str, scope_id: str) -> int:
    if scope_type == "workspace":
        workspace = db.scalar(select(Workspace).where(Workspace.id == scope_id, Workspace.tenant_id == actor.tenant_id))
        return ACCESS_LEVEL_RANK["all"] if workspace and workspace.created_by == actor.user_id else 0
    if scope_type == "project":
        project = db.scalar(
            select(Project)
            .join(Workspace)
            .where(Project.id == scope_id, Workspace.tenant_id == actor.tenant_id)
        )
        if project and project.created_by == actor.user_id:
            return ACCESS_LEVEL_RANK["all"]
        if project:
            workspace = db.get(Workspace, project.workspace_id)
            if workspace and workspace.created_by == actor.user_id:
                return ACCESS_LEVEL_RANK["all"]
        return 0
    sheet = db.scalar(select(Sheet).where(Sheet.id == scope_id, Sheet.tenant_id == actor.tenant_id))
    if sheet and sheet.created_by == actor.user_id:
        return ACCESS_LEVEL_RANK["all"]
    if sheet and sheet.project_id:
        project = db.get(Project, sheet.project_id)
        if project and project.created_by == actor.user_id:
            return ACCESS_LEVEL_RANK["all"]
        if project:
            workspace = db.get(Workspace, project.workspace_id)
            if workspace and workspace.created_by == actor.user_id:
                return ACCESS_LEVEL_RANK["all"]
    return 0


def _path_clause(path: list[tuple[str, str]]) -> Any:
    return or_(
        *[
            (AccessGrant.scope_type == scope_type) & (AccessGrant.scope_id == scope_id)
            for scope_type, scope_id in path
        ]
    )


def scope_has_any_grants(db: Session, tenant_id: str, path: list[tuple[str, str]]) -> bool:
    if not path:
        return False
    return bool(
        db.scalar(
            select(AccessGrant.id)
            .where(AccessGrant.tenant_id == tenant_id, _path_clause(path))
            .limit(1)
        )
    )


def _actor_grant_rank(db: Session, tenant_id: str, actor: Actor, path: list[tuple[str, str]]) -> int:
    if not path:
        return 0
    email = normalize_email(actor.email)
    ranks = [
        level_rank(level)
        for level in db.scalars(
            select(AccessGrant.level).where(
                AccessGrant.tenant_id == tenant_id,
                AccessGrant.user_email == email,
                _path_clause(path),
            )
        ).all()
    ]
    return max(ranks) if ranks else 0


def effective_access_rank(db: Session, actor: Actor, scope_type: str, scope_id: str) -> int:
    if is_superuser(actor) or is_tenant_owner(actor):
        return ACCESS_LEVEL_RANK["all"]
    path = _scope_path(db, actor.tenant_id, scope_type, scope_id)
    creator_rank = _creator_rank(db, actor, scope_type, scope_id)
    if creator_rank:
        return creator_rank
    rank = _actor_grant_rank(db, actor.tenant_id, actor, path)
    if rank:
        return rank
    if not scope_has_any_grants(db, actor.tenant_id, path):
        return ACCESS_LEVEL_RANK["all"]
    return 0


def effective_access_level(db: Session, actor: Actor, scope_type: str, scope_id: str) -> str | None:
    return rank_level(effective_access_rank(db, actor, scope_type, scope_id))


def require_scope_access(db: Session, actor: Actor, scope_type: str, scope_id: str, required_level: str) -> None:
    required = level_rank(ensure_access_level(required_level))
    actual = effective_access_rank(db, actor, scope_type, scope_id)
    if actual < required:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You need {required_level} access for this {scope_type}.",
        )


def require_sheet_access(db: Session, actor: Actor, sheet: Sheet, required_level: str = "view") -> None:
    require_scope_access(db, actor, "sheet", sheet.id, required_level)


def _visible_sheet_ids(db: Session, actor: Actor) -> set[str] | None:
    if is_superuser(actor) or is_tenant_owner(actor):
        return None
    sheets = db.scalars(select(Sheet).where(Sheet.tenant_id == actor.tenant_id)).all()
    return {
        sheet.id
        for sheet in sheets
        if effective_access_rank(db, actor, "sheet", sheet.id) >= ACCESS_LEVEL_RANK["view"]
    }


def filter_sheets_for_actor(db: Session, actor: Actor, sheets: list[Sheet]) -> list[Sheet]:
    visible_ids = _visible_sheet_ids(db, actor)
    if visible_ids is None:
        return sheets
    return [sheet for sheet in sheets if sheet.id in visible_ids]


def filter_workspaces_for_actor(db: Session, actor: Actor, workspaces: list[Workspace]) -> list[Workspace]:
    if is_superuser(actor) or is_tenant_owner(actor):
        return workspaces
    visible_sheet_ids = _visible_sheet_ids(db, actor) or set()
    visible_project_ids = {
        project_id
        for project_id in db.scalars(
            select(Sheet.project_id).where(
                Sheet.tenant_id == actor.tenant_id,
                Sheet.id.in_(visible_sheet_ids),
                Sheet.project_id.is_not(None),
            )
        ).all()
        if project_id
    }
    result: list[Workspace] = []
    for workspace in workspaces:
        workspace_level = effective_access_rank(db, actor, "workspace", workspace.id)
        projects = []
        for project in workspace.projects:
            if (
                workspace_level >= ACCESS_LEVEL_RANK["view"]
                or effective_access_rank(db, actor, "project", project.id) >= ACCESS_LEVEL_RANK["view"]
                or project.id in visible_project_ids
            ):
                projects.append(project)
        if workspace_level >= ACCESS_LEVEL_RANK["view"] or projects:
            workspace.projects = projects
            result.append(workspace)
    return result


def grant_scope_access(
    db: Session,
    actor: Actor,
    scope_type: str,
    scope_id: str,
    email: str,
    level: str,
    name: str | None = None,
) -> AccessGrant:
    scope_type = str(scope_type or "").strip().lower()
    if scope_type not in SCOPE_TYPES:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Scope not found.")
    require_scope_access(db, actor, scope_type, scope_id, "share")
    normalized_email = normalize_email(email)
    if not normalized_email or "@" not in normalized_email:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail="Enter a valid user email.")
    level = ensure_access_level(level)
    target_user = db.scalar(select(User).where(func.lower(User.email) == normalized_email))
    grant = db.scalar(
        select(AccessGrant).where(
            AccessGrant.tenant_id == actor.tenant_id,
            AccessGrant.scope_type == scope_type,
            AccessGrant.scope_id == scope_id,
            AccessGrant.user_email == normalized_email,
        )
    )
    if grant is None:
        grant = AccessGrant(
            tenant_id=actor.tenant_id,
            scope_type=scope_type,
            scope_id=scope_id,
            user_email=normalized_email,
            created_by=actor.user_id,
        )
        db.add(grant)
    grant.user_id = target_user.id if target_user else None
    grant.user_name = name or (target_user.name if target_user else None)
    grant.level = level
    return grant


def delete_scope_grant(db: Session, actor: Actor, scope_type: str, scope_id: str, grant_id: str) -> None:
    scope_type = str(scope_type or "").strip().lower()
    require_scope_access(db, actor, scope_type, scope_id, "share")
    grant = db.scalar(
        select(AccessGrant).where(
            AccessGrant.id == grant_id,
            AccessGrant.tenant_id == actor.tenant_id,
            AccessGrant.scope_type == scope_type,
            AccessGrant.scope_id == scope_id,
        )
    )
    if grant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Access grant not found.")
    db.delete(grant)


def list_scope_grants(db: Session, actor: Actor, scope_type: str, scope_id: str) -> list[AccessGrant]:
    scope_type = str(scope_type or "").strip().lower()
    require_scope_access(db, actor, scope_type, scope_id, "share")
    return db.scalars(
        select(AccessGrant)
        .where(
            AccessGrant.tenant_id == actor.tenant_id,
            AccessGrant.scope_type == scope_type,
            AccessGrant.scope_id == scope_id,
        )
        .order_by(AccessGrant.user_email)
    ).all()


def list_inherited_scope_grants(db: Session, actor: Actor, scope_type: str, scope_id: str) -> list[AccessGrant]:
    scope_type = str(scope_type or "").strip().lower()
    require_scope_access(db, actor, scope_type, scope_id, "share")
    path = _scope_path(db, actor.tenant_id, scope_type, scope_id)
    if len(path) <= 1:
        return []
    inherited_path = path[:-1]
    return db.scalars(
        select(AccessGrant)
        .where(
            AccessGrant.tenant_id == actor.tenant_id,
            _path_clause(inherited_path),
        )
        .order_by(AccessGrant.scope_type, AccessGrant.user_email)
    ).all()


def ensure_creator_all_grant(db: Session, actor: Actor, scope_type: str, scope_id: str, name: str | None = None) -> None:
    grant_scope_access(db, actor, scope_type, scope_id, actor.email, "all", name=name)


def _local_directory_users(db: Session, tenant_id: str, query: str) -> list[dict[str, str | None]]:
    like = f"%{query.lower()}%"
    statement = (
        select(User)
        .where(
            or_(
                func.lower(User.email).like(like),
                func.lower(func.coalesce(User.name, "")).like(like),
            )
        )
        .order_by(User.email)
        .limit(25)
    )
    return [
        {"email": user.email, "name": user.name, "source": "local"}
        for user in db.scalars(statement).all()
    ]


def _databricks_scim_json(settings: Settings, resource: str, params: dict[str, str] | None = None) -> dict[str, Any]:
    url = (
        f"https://{settings.databricks_server_hostname}/api/2.0/preview/scim/v2/{resource}"
        f"{'?' + urlencode(params) if params else ''}"
    )
    request = Request(url, headers={"Authorization": f"Bearer {settings.databricks_access_token}"})
    with urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def _user_from_scim_item(item: dict[str, Any], source: str) -> dict[str, str | None] | None:
    email = normalize_email(item.get("userName") or "")
    if not email:
        emails = item.get("emails") or []
        if emails:
            email = normalize_email(emails[0].get("value") or "")
    if not email:
        return None
    return {
        "email": email,
        "name": item.get("displayName") or item.get("name", {}).get("formatted") or email,
        "source": source,
    }


def _databricks_scim_users(
    settings: Settings,
    params: dict[str, str],
    source: str = "databricks",
    max_results: int = 200,
) -> list[dict[str, str | None]]:
    request_params = dict(params)
    requested_count = int(request_params.get("count") or 100)
    start_index = int(request_params.get("startIndex") or 1)
    users: list[dict[str, str | None]] = []
    while len(users) < max_results:
        request_params["count"] = str(min(requested_count, max_results - len(users)))
        request_params["startIndex"] = str(start_index)
        payload = _databricks_scim_json(settings, "Users", request_params)
        resources = payload.get("Resources") or []
        for item in resources:
            user = _user_from_scim_item(item, source)
            if user:
                users.append(user)
        total_results = int(payload.get("totalResults") or len(resources))
        if not resources or start_index + len(resources) > total_results:
            break
        start_index += len(resources)
    return users


def _dedupe_directory_users(users: list[dict[str, str | None]]) -> list[dict[str, str | None]]:
    deduped: dict[str, dict[str, str | None]] = {}
    for user in users:
        email = normalize_email(str(user.get("email") or ""))
        if email and email not in deduped:
            deduped[email] = {**user, "email": email}
    return sorted(
        deduped.values(),
        key=lambda user: (str(user.get("name") or "").casefold(), str(user.get("email") or "")),
    )


def _databricks_query_users(settings: Settings, query: str, source: str = "databricks") -> list[dict[str, str | None]]:
    safe_query = query.replace('"', "").replace("\\", "").strip()
    if not safe_query:
        return _databricks_scim_users(settings, {"count": "100"}, source=source)
    users: list[dict[str, str | None]] = []
    for attribute in ("userName", "displayName", "emails.value"):
        try:
            users.extend(
                _databricks_scim_users(
                    settings,
                    {"count": "100", "filter": f'{attribute} co "{safe_query}"'},
                    source=source,
                )
            )
        except Exception:
            continue
    return _dedupe_directory_users(users)


def _user_from_group_member_display(member: dict[str, Any], source: str) -> dict[str, str | None] | None:
    display = str(member.get("display") or "").strip()
    if "@" not in display:
        return None
    email = normalize_email(display)
    if not email:
        return None
    return {"email": email, "name": display, "source": source}


def _databricks_group_member_users(
    settings: Settings,
    group_item: dict[str, Any],
    source: str,
    visited_group_ids: set[str] | None = None,
) -> list[dict[str, str | None]]:
    visited_group_ids = visited_group_ids or set()
    group_id = str(group_item.get("id") or "").strip()
    if group_id:
        if group_id in visited_group_ids:
            return []
        visited_group_ids.add(group_id)
        try:
            group_item = _databricks_scim_json(settings, f"Groups/{group_id}")
        except Exception:
            pass

    users: list[dict[str, str | None]] = []
    for member in group_item.get("members") or []:
        member_id = str(member.get("value") or "").strip()
        if not member_id:
            display_user = _user_from_group_member_display(member, source)
            if display_user:
                users.append(display_user)
            continue
        try:
            user = _user_from_scim_item(_databricks_scim_json(settings, f"Users/{member_id}"), source)
            if user:
                users.append(user)
                continue
        except Exception:
            pass
        try:
            nested_group = _databricks_scim_json(settings, f"Groups/{member_id}")
        except Exception:
            nested_group = {}
        if nested_group:
            users.extend(_databricks_group_member_users(settings, nested_group, source, visited_group_ids))
            continue
        display_user = _user_from_group_member_display(member, source)
        if display_user:
            users.append(display_user)
    return users


def _databricks_group_members(settings: Settings, group_name: str) -> list[dict[str, str | None]] | None:
    if not settings.databricks_server_hostname or not settings.databricks_access_token:
        return None
    clean_group = str(group_name or "").strip()
    if not clean_group:
        return None
    cache_key = f"{settings.databricks_server_hostname}:{clean_group}"
    cached = _GROUP_DIRECTORY_CACHE.get(cache_key)
    now = time.monotonic()
    if cached and now - cached[0] < _GROUP_DIRECTORY_TTL_SECONDS:
        return cached[1]
    payload = _databricks_scim_json(
        settings,
        "Groups",
        {"count": "100", "filter": f'displayName eq "{clean_group}"'},
    )
    groups = payload.get("Resources") or []
    if not groups:
        _GROUP_DIRECTORY_CACHE[cache_key] = (now, [])
        return []
    group = next(
        (candidate for candidate in groups if str(candidate.get("displayName") or "").casefold() == clean_group.casefold()),
        groups[0],
    )
    result = _dedupe_directory_users(_databricks_group_member_users(settings, group, clean_group))
    _GROUP_DIRECTORY_CACHE[cache_key] = (now, result)
    return result


def _filter_directory_users(users: list[dict[str, str | None]], query: str, limit: int = 200) -> list[dict[str, str | None]]:
    needle = query.casefold()
    if needle:
        users = [
            user
            for user in users
            if needle in str(user.get("email") or "").casefold()
            or needle in str(user.get("name") or "").casefold()
        ]
    return sorted(users, key=lambda user: (str(user.get("name") or "").casefold(), str(user.get("email") or "")))[:limit]


def _databricks_directory_users(settings: Settings, query: str) -> list[dict[str, str | None]]:
    if not settings.databricks_server_hostname or not settings.databricks_access_token:
        return []
    group_users = _databricks_group_members(settings, settings.smartpage_access_group_name)
    if group_users is not None:
        filtered_group_users = _filter_directory_users(group_users, query)
        if query and len(query.strip()) >= 2:
            direct_users = _databricks_query_users(
                settings,
                query,
                source=f"{settings.smartpage_access_group_name} / Databricks search",
            )
            return _filter_directory_users([*filtered_group_users, *direct_users], "")
        if not query and len(group_users) < 25:
            direct_users = _databricks_query_users(settings, "", source="Databricks workspace search")
            return _filter_directory_users([*group_users, *direct_users], "")
        return filtered_group_users
    return _databricks_query_users(settings, query)


def search_directory_users(db: Session, actor: Actor, query: str) -> list[dict[str, str | None]]:
    query = str(query or "").strip()[:120]
    settings = get_settings()
    users: list[dict[str, str | None]] = []
    try:
        users.extend(_databricks_directory_users(settings, query))
    except Exception:
        users = []
    users.extend(_local_directory_users(db, actor.tenant_id, query))
    return _dedupe_directory_users(users)[:200]
