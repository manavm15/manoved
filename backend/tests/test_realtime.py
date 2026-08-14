import asyncio

from app.realtime import ConnectionManager, Presence
from app.routes.ws import active_cell_from_payload


class FakeWebSocket:
    def __init__(self) -> None:
        self.accepted = False
        self.messages: list[dict] = []

    async def accept(self) -> None:
        self.accepted = True

    async def send_json(self, event: dict) -> None:
        self.messages.append(event)


def test_presence_update_broadcasts_active_cell() -> None:
    async def scenario() -> tuple[FakeWebSocket, FakeWebSocket]:
        manager = ConnectionManager()
        first = FakeWebSocket()
        second = FakeWebSocket()
        await manager.connect(
            "sheet-1",
            "connection-1",
            first,
            Presence(connection_id="connection-1", user_id="user-1", email="one@example.com", name="One"),
        )
        await manager.connect(
            "sheet-1",
            "connection-2",
            second,
            Presence(connection_id="connection-2", user_id="user-2", email="two@example.com", name="Two"),
        )

        await manager.update_presence(
            "sheet-1",
            "connection-1",
            {"row_id": "row-1", "column_id": "column-1", "reference": "A1"},
        )
        return first, second

    first, second = asyncio.run(scenario())

    assert first.accepted is True
    assert second.accepted is True
    for websocket in (first, second):
        last_message = websocket.messages[-1]
        first_user = next(user for user in last_message["users"] if user["connection_id"] == "connection-1")
        assert first_user["active_cell"] == {"row_id": "row-1", "column_id": "column-1", "reference": "A1"}


def test_active_cell_payload_is_sanitized() -> None:
    assert active_cell_from_payload({"row_id": " row ", "column_id": " col ", "reference": "a1"}) == {
        "row_id": "row",
        "column_id": "col",
        "reference": "A1",
    }
    assert active_cell_from_payload({"row_id": "", "column_id": "col", "reference": "A1"}) is None
    assert active_cell_from_payload(None) is None
