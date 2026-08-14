import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import delete
from sqlalchemy.orm import Session

import app.routes.access as access_routes
from app.config import Settings
from app.models import AccessGrant
from app.services import permissions as permission_service


SUPERUSER = "admin@example.com"
HOST = "smartpage.example.com"


def auth_headers(email: str) -> dict[str, str]:
    return {
        "X-Forwarded-Email": email,
        "X-Forwarded-Preferred-Username": email,
        "X-Forwarded-Host": HOST,
    }


def create_sheet_as_superuser(client: TestClient, name: str = "Private Sheet") -> dict:
    response = client.post("/api/sheets", json={"name": name}, headers=auth_headers(SUPERUSER))
    assert response.status_code == 201
    return response.json()


def grant_access(client: TestClient, scope_type: str, scope_id: str, email: str, level: str) -> dict:
    response = client.post(
        f"/api/access/{scope_type}/{scope_id}",
        json={"email": email, "level": level, "name": email.split("@")[0]},
        headers=auth_headers(SUPERUSER),
    )
    assert response.status_code == 201
    return response.json()


def test_sheet_view_can_open_but_not_edit(client: TestClient) -> None:
    sheet = create_sheet_as_superuser(client)
    grant_access(client, "sheet", sheet["id"], "viewer@example.com", "view")

    assert client.get(f"/api/sheets/{sheet['id']}/grid", headers=auth_headers("viewer@example.com")).status_code == 200
    assert client.patch(
        f"/api/sheets/{sheet['id']}",
        json={"name": "Viewer rename blocked"},
        headers=auth_headers("viewer@example.com"),
    ).status_code == 403

    hidden = client.get("/api/sheets", headers=auth_headers("other@example.com")).json()
    assert all(candidate["id"] != sheet["id"] for candidate in hidden)


def test_sheet_edit_can_update_cells_but_not_share(client: TestClient) -> None:
    sheet = create_sheet_as_superuser(client)
    grant_access(client, "sheet", sheet["id"], "editor@example.com", "edit")
    grid = client.get(f"/api/sheets/{sheet['id']}/grid", headers=auth_headers("editor@example.com")).json()

    edit_response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": grid["rows"][0]["id"],
                    "column_id": grid["columns"][0]["id"],
                    "value": "allowed",
                }
            ]
        },
        headers=auth_headers("editor@example.com"),
    )
    assert edit_response.status_code == 200

    share_response = client.post(
        f"/api/access/sheet/{sheet['id']}",
        json={"email": "friend@example.com", "level": "view"},
        headers=auth_headers("editor@example.com"),
    )
    assert share_response.status_code == 403


def test_sheet_share_can_manage_access(client: TestClient) -> None:
    sheet = create_sheet_as_superuser(client)
    grant_access(client, "sheet", sheet["id"], "sharer@example.com", "share")

    response = client.post(
        f"/api/access/sheet/{sheet['id']}",
        json={"email": "viewer@example.com", "level": "view"},
        headers=auth_headers("sharer@example.com"),
    )
    assert response.status_code == 201
    assert response.json()["user_email"] == "viewer@example.com"


def test_share_scope_grants_multiple_users_and_queues_email(client: TestClient, monkeypatch) -> None:
    sheet = create_sheet_as_superuser(client, "Shared Sheet")
    sent: dict[str, object] = {}

    def fake_send_email(recipients: list[str], subject: str, body: str):
        sent["recipients"] = recipients
        sent["subject"] = subject
        sent["body"] = body
        return SimpleNamespace(status="queued", message="Email queued.")

    monkeypatch.setattr(access_routes, "send_automation_email", fake_send_email)

    response = client.post(
        f"/api/access/sheet/{sheet['id']}/share",
        json={
            "emails": ["Alpha.User@example.com", "beta.user@example.com", "alpha.user@example.com"],
            "level": "edit",
            "link": f"https://{HOST}/?sheet={sheet['id']}",
            "send_email": True,
            "message": "Please review this sheet.",
        },
        headers=auth_headers(SUPERUSER),
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["email_status"] == "queued"
    assert payload["email_message"] == "Email queued."
    assert payload["link"] == f"https://{HOST}/?sheet={sheet['id']}"
    assert {grant["user_email"] for grant in payload["grants"]} == {
        "alpha.user@example.com",
        "beta.user@example.com",
    }
    assert all(grant["level"] == "edit" for grant in payload["grants"])
    assert sent["recipients"] == ["alpha.user@example.com", "beta.user@example.com"]
    assert "Shared Sheet" in str(sent["subject"])
    assert f"https://{HOST}/?sheet={sheet['id']}" in str(sent["body"])


def test_share_scope_can_skip_email(client: TestClient, monkeypatch) -> None:
    sheet = create_sheet_as_superuser(client, "Copy Link Only")
    called = False

    def fake_send_email(*args, **kwargs):
        nonlocal called
        called = True
        return SimpleNamespace(status="queued", message="Email queued.")

    monkeypatch.setattr(access_routes, "send_automation_email", fake_send_email)

    response = client.post(
        f"/api/access/sheet/{sheet['id']}/share",
        json={
            "emails": ["link.only@example.com"],
            "level": "view",
            "link": f"https://{HOST}/?sheet={sheet['id']}",
            "send_email": False,
        },
        headers=auth_headers(SUPERUSER),
    )

    assert response.status_code == 200
    assert response.json()["email_status"] == "skipped"
    assert called is False


def test_project_edit_grant_inherits_to_sheet(client: TestClient) -> None:
    workspace = client.post(
        "/api/workspaces",
        json={"name": "Secure Workspace"},
        headers=auth_headers(SUPERUSER),
    ).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Secure Project"},
        headers=auth_headers(SUPERUSER),
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Inherited Sheet", "project_id": project["id"]},
        headers=auth_headers(SUPERUSER),
    ).json()
    grant_access(client, "project", project["id"], "project-editor@example.com", "edit")
    grid = client.get(f"/api/sheets/{sheet['id']}/grid", headers=auth_headers("project-editor@example.com")).json()

    response = client.post(
        f"/api/sheets/{sheet['id']}/cells/batch",
        json={
            "edits": [
                {
                    "row_id": grid["rows"][0]["id"],
                    "column_id": grid["columns"][0]["id"],
                    "value": "project grant",
                }
            ]
        },
        headers=auth_headers("project-editor@example.com"),
    )
    assert response.status_code == 200


def test_superuser_bypasses_restrictions(client: TestClient) -> None:
    sheet = create_sheet_as_superuser(client)
    grant_access(client, "sheet", sheet["id"], "viewer@example.com", "view")

    response = client.delete(f"/api/sheets/{sheet['id']}", headers=auth_headers(SUPERUSER))
    assert response.status_code == 204


def test_access_user_search_returns_known_users(client: TestClient) -> None:
    client.get("/api/me", headers=auth_headers("known.user@example.com"))

    response = client.get("/api/access/users?query=known", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    assert any(user["email"] == "known.user@example.com" for user in response.json())


def test_access_user_search_uses_configured_databricks_group(client: TestClient, monkeypatch) -> None:
    permission_service._GROUP_DIRECTORY_CACHE.clear()

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self.payload).encode("utf-8")

    def fake_urlopen(request, timeout: int = 8):
        url = request.full_url
        if "Groups" in url:
            return FakeResponse(
                {
                    "Resources": [
                        {
                            "displayName": "SMARTPAGE_USERS",
                            "members": [
                                {"value": "u1", "display": "Ada Analyst"},
                                {"value": "u2", "display": "Ben Builder"},
                            ],
                        }
                    ]
                }
            )
        if url.endswith("/Users/u1"):
            return FakeResponse({"userName": "ada.analyst@example.com", "displayName": "Ada Analyst"})
        if url.endswith("/Users/u2"):
            return FakeResponse({"userName": "ben.builder@example.com", "displayName": "Ben Builder"})
        return FakeResponse({"Resources": []})

    monkeypatch.setattr(
        permission_service,
        "get_settings",
        lambda: Settings(
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_access_token="token",
            smartpage_access_group_name="SMARTPAGE_USERS",
        ),
    )
    monkeypatch.setattr(permission_service, "urlopen", fake_urlopen)

    response = client.get("/api/access/users?query=ada", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    assert response.json() == [
        {"email": "ada.analyst@example.com", "name": "Ada Analyst", "source": "SMARTPAGE_USERS"}
    ]


def test_access_user_search_expands_nested_databricks_group(client: TestClient, monkeypatch) -> None:
    permission_service._GROUP_DIRECTORY_CACHE.clear()

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self.payload).encode("utf-8")

    def fake_urlopen(request, timeout: int = 15):
        url = request.full_url
        if "Groups?count=100" in url:
            return FakeResponse(
                {
                    "Resources": [
                        {
                            "id": "g1",
                            "displayName": "SMARTPAGE_USERS",
                            "members": [{"value": "g2", "display": "Nested Analysts"}],
                        }
                    ]
                }
            )
        if url.endswith("/Groups/g1"):
            return FakeResponse(
                {
                    "id": "g1",
                    "displayName": "SMARTPAGE_USERS",
                    "members": [{"value": "g2", "display": "Nested Analysts"}],
                }
            )
        if url.endswith("/Groups/g2"):
            return FakeResponse(
                {
                    "id": "g2",
                    "displayName": "Nested Analysts",
                    "members": [{"value": "u3", "display": "Nia Nested"}],
                }
            )
        if url.endswith("/Users/u3"):
            return FakeResponse({"userName": "nia.nested@example.com", "displayName": "Nia Nested"})
        return FakeResponse({})

    monkeypatch.setattr(
        permission_service,
        "get_settings",
        lambda: Settings(
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_access_token="token",
            smartpage_access_group_name="SMARTPAGE_USERS",
        ),
    )
    monkeypatch.setattr(permission_service, "urlopen", fake_urlopen)

    response = client.get("/api/access/users?query=nested", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    assert response.json() == [
        {"email": "nia.nested@example.com", "name": "Nia Nested", "source": "SMARTPAGE_USERS"}
    ]


def test_access_user_search_falls_back_to_databricks_query_when_group_cache_misses(
    client: TestClient,
    monkeypatch,
) -> None:
    permission_service._GROUP_DIRECTORY_CACHE.clear()

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self.payload).encode("utf-8")

    def fake_urlopen(request, timeout: int = 15):
        url = request.full_url
        if "Groups?count=100" in url:
            return FakeResponse(
                {
                    "Resources": [
                        {
                            "id": "g1",
                            "displayName": "SMARTPAGE_USERS",
                            "members": [
                                {"value": "u1", "display": "Ada Analyst"},
                                {"value": "u2", "display": "Ben Builder"},
                            ],
                        }
                    ]
                }
            )
        if url.endswith("/Groups/g1"):
            return FakeResponse(
                {
                    "id": "g1",
                    "displayName": "SMARTPAGE_USERS",
                    "members": [
                        {"value": "u1", "display": "Ada Analyst"},
                        {"value": "u2", "display": "Ben Builder"},
                    ],
                }
            )
        if url.endswith("/Users/u1"):
            return FakeResponse({"userName": "ada.analyst@example.com", "displayName": "Ada Analyst"})
        if url.endswith("/Users/u2"):
            return FakeResponse({"userName": "ben.builder@example.com", "displayName": "Ben Builder"})
        if "/Users?" in url and "carla" in url.lower():
            return FakeResponse(
                {
                    "Resources": [
                        {"userName": "carla.catalog@example.com", "displayName": "Carla Catalog"}
                    ]
                }
            )
        return FakeResponse({"Resources": []})

    monkeypatch.setattr(
        permission_service,
        "get_settings",
        lambda: Settings(
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_access_token="token",
            smartpage_access_group_name="SMARTPAGE_USERS",
        ),
    )
    monkeypatch.setattr(permission_service, "urlopen", fake_urlopen)

    response = client.get("/api/access/users?query=carla", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    assert response.json() == [
        {
            "email": "carla.catalog@example.com",
            "name": "Carla Catalog",
            "source": "SMARTPAGE_USERS / Databricks search",
        }
    ]


def test_access_user_search_uses_workspace_users_when_group_members_are_not_readable(
    client: TestClient,
    monkeypatch,
) -> None:
    permission_service._GROUP_DIRECTORY_CACHE.clear()

    class FakeResponse:
        def __init__(self, payload: dict) -> None:
            self.payload = payload

        def __enter__(self):
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def read(self) -> bytes:
            return json.dumps(self.payload).encode("utf-8")

    def fake_urlopen(request, timeout: int = 15):
        url = request.full_url
        if "Groups?count=100" in url:
            return FakeResponse(
                {
                    "Resources": [
                        {
                            "id": "g1",
                            "displayName": "SMARTPAGE_USERS",
                        }
                    ]
                }
            )
        if url.endswith("/Groups/g1"):
            return FakeResponse({"id": "g1", "displayName": "SMARTPAGE_USERS"})
        if "/Users?" in url:
            return FakeResponse(
                {
                    "Resources": [
                        {"userName": "krpobst@example.com", "displayName": "K R Pobst"},
                        {"userName": "extra.user@example.com", "displayName": "Extra User"},
                    ],
                    "totalResults": 2,
                }
            )
        return FakeResponse({"Resources": []})

    monkeypatch.setattr(
        permission_service,
        "get_settings",
        lambda: Settings(
            databricks_server_hostname="your-workspace.cloud.databricks.com",
            databricks_access_token="token",
            smartpage_access_group_name="SMARTPAGE_USERS",
        ),
    )
    monkeypatch.setattr(permission_service, "urlopen", fake_urlopen)

    response = client.get("/api/access/users", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    assert {
        "email": "krpobst@example.com",
        "name": "K R Pobst",
        "source": "Databricks workspace search",
    } in response.json()


def test_access_dialog_returns_inherited_grants(client: TestClient) -> None:
    workspace = client.post(
        "/api/workspaces",
        json={"name": "Inherited Workspace"},
        headers=auth_headers(SUPERUSER),
    ).json()
    project = client.post(
        f"/api/workspaces/{workspace['id']}/projects",
        json={"name": "Inherited Project"},
        headers=auth_headers(SUPERUSER),
    ).json()
    sheet = client.post(
        "/api/sheets",
        json={"name": "Inherited Sheet", "project_id": project["id"]},
        headers=auth_headers(SUPERUSER),
    ).json()
    grant_access(client, "project", project["id"], "project-viewer@example.com", "view")

    response = client.get(f"/api/access/sheet/{sheet['id']}", headers=auth_headers(SUPERUSER))

    assert response.status_code == 200
    payload = response.json()
    assert any(grant["user_email"] == "project-viewer@example.com" for grant in payload["inherited_grants"])


def test_project_creator_keeps_owner_rights_if_explicit_grant_missing(
    client: TestClient,
    db_session: Session,
) -> None:
    creator = "creator.owner@example.com"
    workspace = client.post(
        "/api/workspaces",
        json={"name": "Creator Workspace"},
        headers=auth_headers(creator),
    ).json()
    db_session.execute(delete(AccessGrant).where(AccessGrant.user_email == creator))
    db_session.commit()

    response = client.patch(
        f"/api/workspaces/{workspace['id']}",
        json={"name": "Creator Workspace Renamed"},
        headers=auth_headers(creator),
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Creator Workspace Renamed"
