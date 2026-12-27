import os

os.environ["WOC_DEBUG"] = "0"

import asyncio
import unittest
from typing import Any, cast

import server.room as room_module
from server.room import Player, Room, create_room, rooms


class FakeWebSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, data: dict[str, Any]) -> None:
        self.sent.append(data)


def make_player(websocket: FakeWebSocket, client_id: str) -> Player:
    return Player(cast(Any, websocket), client_id)


class RoomLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self._old_timeout = room_module.RECONNECT_SECONDS
        room_module.RECONNECT_SECONDS = 0.05

    async def asyncTearDown(self) -> None:
        room_module.RECONNECT_SECONDS = self._old_timeout

    async def test_leave_before_game_closes_room(self) -> None:
        room = Room("test-wait")
        rooms[room.room_id] = room
        p1 = make_player(FakeWebSocket(), "p1")
        ws2 = FakeWebSocket()
        p2 = make_player(ws2, "p2")
        await room.add_player(p1)
        await room.add_player(p2)
        self.assertEqual(room.state, "READY_CHECK")

        await room.player_left(p1)

        self.assertTrue(room.closed)
        self.assertNotIn(room.room_id, rooms)
        self.assertIsNone(p2.room)
        self.assertIn(
            "opponent_left",
            [msg.get("type") for msg in ws2.sent],
        )

    async def test_disconnect_timeout_forfeits_game(self) -> None:
        room = Room("test-game")
        rooms[room.room_id] = room
        p1 = make_player(FakeWebSocket(), "p1")
        ws2 = FakeWebSocket()
        p2 = make_player(ws2, "p2")
        await room.add_player(p1)
        await room.add_player(p2)
        await room.start_game()
        session = room.game_session
        assert session is not None

        await room.player_disconnected(p1)
        await asyncio.sleep(0.2)

        self.assertEqual(session.status.name, "FINISHED")
        self.assertTrue(any(
            msg.get("type") == "game_over" and msg.get("reason") == "disconnect"
            for msg in ws2.sent
        ))
        await room.player_left(p2)

    async def test_game_over_removes_room_from_matchmaking(self) -> None:
        room = create_room(vs_ai=True)
        human = make_player(FakeWebSocket(), "human")
        await room.add_player(human)
        await room.start_game()
        self.assertEqual(room.state, "IN_PROGRESS")
        session = room.game_session
        assert session is not None

        await session.broadcast_game_over("A", reason="surrender")

        self.assertEqual(room.state, "FINISHED")
        self.assertNotIn(room.room_id, rooms)
        await room.player_left(human)


if __name__ == "__main__":
    unittest.main()
