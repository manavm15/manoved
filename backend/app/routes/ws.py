import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.auth import ensure_actor, resolve_identity_from_headers
from app.database import get_db
from app.deps import get_tenant_sheet
from app.realtime import Presence, manager
from app.schemas import Actor

router = APIRouter(tags=["realtime"])


def active_cell_from_payload(payload: Any) -> dict[str, str] | None:
    if not isinstance(payload, dict):
        return None
    row_id = str(payload.get("row_id") or "").strip()
    column_id = str(payload.get("column_id") or "").strip()
    reference = str(payload.get("reference") or "").strip().upper()
    if not row_id or not column_id:
        return None
    return {
        "row_id": row_id[:80],
        "column_id": column_id[:80],
        "reference": reference[:24],
    }


@router.websocket("/ws/sheets/{sheet_id}")
async def sheet_websocket(
    websocket: WebSocket,
    sheet_id: str,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> None:
    headers = dict(websocket.headers)
    if token:
        headers["authorization"] = f"Bearer {token}"
    identity = resolve_identity_from_headers(
        headers,
        x_smartpage_user=headers.get("x-smartpage-user"),
        x_smartpage_tenant=headers.get("x-smartpage-tenant"),
        x_smartpage_tenant_name=headers.get("x-smartpage-tenant-name"),
    )
    tenant, user, membership = ensure_actor(db, identity)
    actor = Actor(user_id=user.id, tenant_id=tenant.id, email=user.email, role=membership.role)
    get_tenant_sheet(db, actor, sheet_id)

    connection_id = str(uuid.uuid4())
    await manager.connect(
        sheet_id,
        connection_id,
        websocket,
        Presence(connection_id=connection_id, user_id=user.id, email=user.email, name=user.name),
    )
    try:
        while True:
            payload = await websocket.receive_json()
            if payload.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
            if payload.get("type") == "presence.update":
                await manager.update_presence(
                    sheet_id,
                    connection_id,
                    active_cell_from_payload(payload.get("active_cell")),
                )
    except WebSocketDisconnect:
        await manager.disconnect(sheet_id, connection_id)
