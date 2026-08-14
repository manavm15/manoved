from collections import defaultdict
from dataclasses import asdict, dataclass
from typing import Any

from fastapi import WebSocket


@dataclass
class Presence:
    connection_id: str
    user_id: str
    email: str
    name: str | None = None
    active_cell: dict[str, str] | None = None


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[str, dict[str, WebSocket]] = defaultdict(dict)
        self._presence: dict[str, dict[str, Presence]] = defaultdict(dict)

    async def connect(self, sheet_id: str, connection_id: str, websocket: WebSocket, presence: Presence) -> None:
        await websocket.accept()
        self._connections[sheet_id][connection_id] = websocket
        self._presence[sheet_id][connection_id] = presence
        await self.broadcast_presence(sheet_id)

    async def disconnect(self, sheet_id: str, connection_id: str) -> None:
        self._connections[sheet_id].pop(connection_id, None)
        self._presence[sheet_id].pop(connection_id, None)
        if not self._connections[sheet_id]:
            self._connections.pop(sheet_id, None)
            self._presence.pop(sheet_id, None)
            return
        await self.broadcast_presence(sheet_id)

    async def update_presence(
        self,
        sheet_id: str,
        connection_id: str,
        active_cell: dict[str, str] | None,
    ) -> None:
        presence = self._presence.get(sheet_id, {}).get(connection_id)
        if presence is None:
            return
        presence.active_cell = active_cell
        await self.broadcast_presence(sheet_id)

    async def broadcast(self, sheet_id: str, event: dict[str, Any]) -> None:
        stale: list[str] = []
        for connection_id, websocket in self._connections.get(sheet_id, {}).items():
            try:
                await websocket.send_json(event)
            except RuntimeError:
                stale.append(connection_id)
        for connection_id in stale:
            await self.disconnect(sheet_id, connection_id)

    async def broadcast_presence(self, sheet_id: str) -> None:
        await self.broadcast(
            sheet_id,
            {
                "type": "presence.updated",
                "users": [asdict(presence) for presence in self._presence.get(sheet_id, {}).values()],
            },
        )


manager = ConnectionManager()
