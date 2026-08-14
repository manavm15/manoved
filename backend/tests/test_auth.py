from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import app.auth as auth
import app.services.scopes as scopes
from app.auth import AuthIdentity
from app.schemas import Actor


def test_databricks_forwarded_headers_override_mock_identity(client: TestClient) -> None:
    response = client.get(
        "/api/me",
        headers={
            "X-SmartPage-User": "local.user@smartpage.dev",
            "X-SmartPage-Tenant": "local-workspace",
            "X-SmartPage-Tenant-Name": "Local Workspace",
            "X-Forwarded-Email": "admin@example.com",
            "X-Forwarded-Preferred-Username": "admin@example.com",
            "X-Forwarded-User": "123456789",
            "X-Forwarded-Host": "smartpage.example.com",
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["email"] == "admin@example.com"
    assert payload["name"] == "admin@example.com"
    assert payload["tenant_name"] == "Smartpage Example Com"


def test_ensure_actor_retries_after_concurrent_unique_insert_race(
    db_session: Session,
    monkeypatch,
) -> None:
    identity = AuthIdentity(
        email="race.user@example.com",
        tenant_slug="smartpage-race",
        tenant_name="SmartPage Race",
        role="member",
        name="Race User",
    )
    original = auth._ensure_actor_once
    calls = 0

    def flaky_ensure_actor_once(db: Session, next_identity: AuthIdentity):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IntegrityError("INSERT INTO users", {}, Exception("UNIQUE constraint failed"))
        return original(db, next_identity)

    monkeypatch.setattr(auth, "_ensure_actor_once", flaky_ensure_actor_once)

    tenant, user, membership = auth.ensure_actor(db_session, identity)

    assert calls == 2
    assert tenant.slug == "smartpage-race"
    assert user.email == "race.user@example.com"
    assert membership.role == "member"


def test_ensure_default_scope_retries_after_concurrent_workspace_race(
    db_session: Session,
    monkeypatch,
) -> None:
    identity = AuthIdentity(
        email="scope.user@example.com",
        tenant_slug="smartpage-scope-race",
        tenant_name="SmartPage Scope Race",
        role="member",
        name="Scope User",
    )
    tenant, user, membership = auth.ensure_actor(db_session, identity)
    actor = Actor(
        user_id=user.id,
        tenant_id=tenant.id,
        email=user.email,
        role=membership.role,
    )
    original = scopes._ensure_default_scope_once
    calls = 0

    def flaky_ensure_default_scope_once(db: Session, next_actor: Actor):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise IntegrityError("INSERT INTO workspaces", {}, Exception("UNIQUE constraint failed"))
        return original(db, next_actor)

    monkeypatch.setattr(scopes, "_ensure_default_scope_once", flaky_ensure_default_scope_once)

    workspace, project = scopes.ensure_default_scope(db_session, actor)

    assert calls == 2
    assert workspace.tenant_id == tenant.id
    assert workspace.name == "Workspace"
    assert project.workspace_id == workspace.id
    assert project.name == "General"
