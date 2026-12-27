'''
房间的管理模块
'''
from __future__ import annotations
import asyncio
import random
from typing import Any, Literal
from .bot import BotConnection
from .game_session import GameSession
from fastapi import WebSocket

RECONNECT_SECONDS: float = 30
rooms: dict[str, Room] = {}


class Player:
    """
    将 websocket 封装为 Player 对象，便于管理玩家状态和发送消息
    """
    def __init__(self, websocket: WebSocket, client_id: str) -> None:
        self.websocket: WebSocket = websocket
        self.client_id: str = client_id
        self.ready: bool = False
        self.connected: bool = True
        self.room: Room | None = None
        self.side: Literal["A", "B"] | None = None  # 玩家在房间中的位置，"A" 或 "B"
        self.disconnect_task: asyncio.Task[None] | None = None

    async def send(self, data: dict[str, Any]) -> None:
        if not self.connected:
            return
        try:
            await self.websocket.send_json(data)
        except Exception:
            self.connected = False


class Room:
    '''
    房间类，管理房间内的玩家和游戏状态
    '''
    def __init__(self, room_id: str, vs_ai: bool = False) -> None:
        self.room_id: str = room_id
        self.players: list[Player] = []
        self.state: str = "WAITING"
        self.countdown_task: asyncio.Task[None] | None = None
        self.game_session: GameSession | None = None
        self.vs_ai: bool = vs_ai
        self.bot: BotConnection | None = None
        self.closed: bool = False

    def capacity(self) -> int:
        return 1 if self.vs_ai else 2

    def is_full(self) -> bool:
        return len(self.players) >= self.capacity()

    def all_ready(self) -> bool:
        return self.is_full() and all(player.ready for player in self.players)

    def _assign_sides(self) -> None:
        if self.vs_ai:
            for player in self.players:
                player.side = "A"
            return
        for index, player in enumerate(self.players):
            player.side = "A" if index == 0 else "B"

    def _cancel_countdown(self) -> None:
        task = self.countdown_task
        self.countdown_task = None
        if task is None or task.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        if task is not current:
            task.cancel()

    def _cancel_disconnect_task(self, player: Player) -> None:
        task = player.disconnect_task
        player.disconnect_task = None
        if task is None or task.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        if task is not current:
            task.cancel()

    async def add_player(self, player: Player) -> None:
        if self.closed or self.state not in ("WAITING", "READY_CHECK"):
            raise ValueError("房间不可加入")
        if self.is_full():
            raise ValueError("房间已满人")
        if player in self.players:
            return
        self.players.append(player)
        player.room = self
        player.ready = False
        self._assign_sides()
        if self.vs_ai:
            return
        if self.is_full():
            self.state = "READY_CHECK"
            await self.broadcast({
                "type": "ready_check",
                "countdown": 10
            })
            self._cancel_countdown()
            self.countdown_task = asyncio.create_task(self.start_countdown())

    async def broadcast(self, data: dict[str, Any], exclude: Player | None = None) -> None:
        for player in list(self.players):
            if exclude is not None and player is exclude:
                continue
            if not player.connected:
                continue
            try:
                await player.send(data)
            except Exception as err:
                print(f"Error sending message to player: {err}")

    async def player_disconnected(self, player: Player) -> None:
        if player not in self.players or self.closed:
            return
        player.connected = False
        if self.state not in ("FINISHED", "CLOSED"):
            await self.broadcast({
                "type": "opponent_disconnected",
                "reconnect_seconds": RECONNECT_SECONDS,
            }, exclude=player)
        self._cancel_disconnect_task(player)
        player.disconnect_task = asyncio.create_task(
            self.disconnect_timeout(player)
        )

    async def player_reconnected(self, player: Player) -> None:
        if player not in self.players or self.closed:
            return
        player.connected = True
        self._cancel_disconnect_task(player)
        if self.state != "FINISHED":
            await self.broadcast({
                "type": "opponent_reconnected",
            }, exclude=player)

    async def disconnect_timeout(self, player: Player) -> None:
        try:
            await asyncio.sleep(RECONNECT_SECONDS)
            if player.connected or player not in self.players or self.closed:
                return
            await self.player_left(player)
        except asyncio.CancelledError:
            pass

    async def check_ready(self) -> None:
        if self.state not in ("READY_CHECK",):
            return
        await self.broadcast({
            "type": "ready_check",
            "countdown": 10,
        })

    async def player_ready(self, player: Player) -> None:
        if self.closed or self.state != "READY_CHECK":
            return
        if player not in self.players or player.ready:
            return
        player.ready = True
        await self.broadcast({
            "type": "player_ready",
            "player_id": id(player),
        })
        if self.all_ready():
            self._cancel_countdown()
            await self.start_game()

    async def start_game(self) -> None:
        if self.closed or self.state in ("IN_PROGRESS", "FINISHED"):
            return
        if self.vs_ai:
            if len(self.players) != 1:
                return
            conn_a: Any = self.players[0]
            if self.bot is None:
                self.bot = BotConnection()
            conn_b: Any = self.bot
            bot_side: Literal["B"] | None = "B"
        else:
            if len(self.players) != 2:
                return
            by_side = {player.side: player for player in self.players}
            if "A" not in by_side or "B" not in by_side:
                self._assign_sides()
                by_side = {player.side: player for player in self.players}
            conn_a = by_side["A"]
            conn_b = by_side["B"]
            bot_side = None
        self.state = "IN_PROGRESS"
        self._cancel_countdown()
        self.game_session = GameSession(
            conn_a,
            conn_b,
            self.broadcast,
            bot_side=bot_side,
            on_game_over=self._on_game_over,
        )
        await self.broadcast({
            "type": "game_start",
            "room_id": self.room_id,
            "vs_ai": self.vs_ai,
        })
        await self.game_session.start_game()

    def _on_game_over(self) -> None:
        """对局结束后房间不再接受新玩家；玩家仍可通过重连拿到结算结果。"""
        self.state = "FINISHED"
        if rooms.get(self.room_id) is self:
            rooms.pop(self.room_id, None)

    async def player_left(self, player: Player) -> None:
        """玩家离开房间。等待中的房间会直接解散；对局中离开按掉线判负处理。"""
        if player not in self.players:
            player.room = None
            player.side = None
            player.ready = False
            return
        side = player.side
        self._cancel_disconnect_task(player)
        self.players.remove(player)
        player.room = None
        player.side = None
        player.ready = False

        if self.state in ("WAITING", "READY_CHECK"):
            await self._close(notify_left=True)
            return
        if self.state == "IN_PROGRESS":
            if self.game_session is not None:
                winner: Literal["A", "B"] = "B" if side == "A" else "A"
                finished = await self.game_session.broadcast_game_over(
                    winner, reason="disconnect"
                )
                if not finished:
                    await self._close(notify_left=True)
            else:
                await self._close(notify_left=True)
        if self.state == "FINISHED" and not self.players:
            self.game_session = None

    async def _close(self, notify_left: bool = False) -> None:
        if self.closed:
            return
        self.closed = True
        self._cancel_countdown()
        if rooms.get(self.room_id) is self:
            rooms.pop(self.room_id, None)
        if notify_left:
            await self.broadcast({"type": "opponent_left"})
        remaining = list(self.players)
        self.players.clear()
        self.state = "CLOSED"
        for player in remaining:
            self._cancel_disconnect_task(player)
            player.room = None
            player.side = None
            player.ready = False
        if self.game_session is not None:
            self.game_session.close()
        self.game_session = None

    async def start_countdown(self) -> None:
        try:
            countdown = 10
            while countdown > 0:
                if self.closed or self.state != "READY_CHECK" or not self.is_full():
                    return
                await self.broadcast({
                    "type": "update_countdown",
                    "countdown": countdown,
                })
                await asyncio.sleep(1)
                countdown -= 1
            if self.closed or self.state != "READY_CHECK":
                return
            await self.start_game()
        except asyncio.CancelledError:
            pass


def create_room(vs_ai: bool = False) -> Room:
    room_id = ""
    for _ in range(1000):
        room_id = "".join(
            str(random.choice(list(range(10))))
            for _ in range(6)
        )
        if room_id not in rooms:
            break
    else:
        raise RuntimeError("无法生成唯一房间号")

    rooms[room_id] = Room(room_id, vs_ai)
    return rooms[room_id]
