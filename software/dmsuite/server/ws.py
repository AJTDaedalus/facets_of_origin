"""The table WebSocket (TASKS T0.7, T0.9).

A client opens /ws and sends {"type": "hello", "token", "campaign", "since"}. The server answers
{"type": "welcome", "role", "user_id", "last_seq", "events": [missed events this viewer may see]}, then
pushes {"type": "event", "event": {...}} for each new event the viewer may see (DESIGN D-S3, D-S4).

Commands carry an optional client id `cid`, answered with {"type": "ack", "cid", "seq"} or
{"type": "error", "cid", "message"}:
  {"type": "chat", "text", "to": "all" | "gm"}
  {"type": "roll", "expr", "label"?, "secret"?}
  {"type": "ping"}
Membership is re-read for every command, so a removed or demoted member loses access at once.
"""
import asyncio
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from fastapi import WebSocket, WebSocketDisconnect

from dmsuite.rules5e.dice import DiceError, roll
from dmsuite.server.auth import user_from_token
from dmsuite.server.routes.campaigns import membership
from dmsuite.table.events import Viewer, append, as_dict, can_see, last_seq, visible_since

HELLO_TIMEOUT = 10
MAX_CHAT = 2000
RATE = (30, 10.0)          # at most 30 commands per 10 seconds per connection


@dataclass(eq=False)
class Conn:
    ws: WebSocket
    campaign_id: int
    viewer: Viewer
    sent: deque = field(default_factory=deque)


class CommandError(Exception):
    pass


class Hub:
    def __init__(self, app):
        self.app = app
        self.rooms: dict[int, set[Conn]] = defaultdict(set)

    async def broadcast(self, campaign_id: int, event: dict) -> None:
        for conn in list(self.rooms.get(campaign_id, ())):
            if can_see(event["audience"], conn.viewer):
                try:
                    await conn.ws.send_json({"type": "event", "event": event})
                except Exception:
                    self.rooms[campaign_id].discard(conn)

    async def close(self) -> None:
        for room in self.rooms.values():
            for conn in list(room):
                try:
                    await conn.ws.close()
                except Exception:
                    pass
        self.rooms.clear()

    def current_viewer(self, conn: Conn) -> Viewer:
        with self.app.state.db.session() as s:
            m = membership(s, conn.viewer.user_id, conn.campaign_id)
        if m is None:
            raise CommandError("you are no longer a member of this campaign")
        conn.viewer = Viewer(conn.viewer.user_id, m.role)
        return conn.viewer

    async def record(self, conn: Conn, type_: str, payload: dict, audience: str) -> int:
        cid = conn.campaign_id
        ev = await self.app.state.db.write(
            lambda s: as_dict(append(s, cid, conn.viewer.user_id, type_, payload, audience)))
        await self.broadcast(cid, ev)
        return ev["seq"]

    async def command(self, conn: Conn, msg: dict) -> int | None:
        kind = msg.get("type")
        if kind == "ping":
            return None
        viewer = self.current_viewer(conn)
        if kind == "chat":
            text = str(msg.get("text", "")).strip()
            if not text:
                raise CommandError("empty message")
            if len(text) > MAX_CHAT:
                raise CommandError(f"messages are limited to {MAX_CHAT} characters")
            to = msg.get("to", "all")
            if to not in ("all", "gm"):
                raise CommandError("chat goes to 'all' or 'gm'")
            audience = "all" if to == "all" else f"gm+{viewer.user_id}"
            return await self.record(conn, "chat", {"text": text, "to": to}, audience)
        if kind == "roll":
            if viewer.role == "spectator":
                raise CommandError("spectators can't roll")
            expr = str(msg.get("expr", ""))
            label = str(msg.get("label", ""))[:80]
            try:
                result = roll(expr)
            except DiceError as e:
                raise CommandError(str(e)) from None
            secret = bool(msg.get("secret"))
            audience = "all" if not secret else ("gm" if viewer.is_gm else f"gm+{viewer.user_id}")
            payload = {"expr": result.expr, "label": label, "total": result.total, "text": result.text,
                       "parts": result.parts, "secret": secret}
            return await self.record(conn, "roll", payload, audience)
        raise CommandError(f"unknown command {kind!r}")


def _rate_ok(conn: Conn) -> bool:
    now = time.monotonic()
    while conn.sent and now - conn.sent[0] > RATE[1]:
        conn.sent.popleft()
    if len(conn.sent) >= RATE[0]:
        return False
    conn.sent.append(now)
    return True


def mount(app) -> None:
    hub = Hub(app)
    app.state.hub = hub

    @app.websocket("/ws")
    async def table_socket(ws: WebSocket):
        await ws.accept()
        try:
            hello = await asyncio.wait_for(ws.receive_json(), HELLO_TIMEOUT)
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError):
            await ws.close(code=4400)
            return
        user = user_from_token(app, str(hello.get("token", ""))) if hello.get("type") == "hello" else None
        try:
            cid, since = int(hello.get("campaign")), int(hello.get("since", 0))
        except (TypeError, ValueError):
            cid, since = -1, 0
        m = None
        if user is not None:
            with app.state.db.session() as s:
                m = membership(s, user.id, cid)
        if m is None:
            await ws.send_json({"type": "error", "message": "not logged in, or not a member of that campaign"})
            await ws.close(code=4403)
            return
        conn = Conn(ws, cid, Viewer(user.id, m.role))
        with app.state.db.session() as s:
            missed = visible_since(s, cid, since, conn.viewer)
            seq = last_seq(s, cid)
        hub.rooms[cid].add(conn)
        try:
            await ws.send_json({"type": "welcome", "role": m.role, "user_id": user.id, "username": user.username,
                                "last_seq": seq, "events": missed})
            while True:
                msg = await ws.receive_json()
                ref = msg.get("cid") if isinstance(msg, dict) else None
                if not isinstance(msg, dict):
                    await ws.send_json({"type": "error", "cid": None, "message": "send JSON objects"})
                    continue
                if not _rate_ok(conn):
                    await ws.send_json({"type": "error", "cid": ref, "message": "slow down"})
                    continue
                try:
                    seq = await hub.command(conn, msg)
                    await ws.send_json({"type": "pong"} if msg.get("type") == "ping" else
                                       {"type": "ack", "cid": ref, "seq": seq})
                except CommandError as e:
                    await ws.send_json({"type": "error", "cid": ref, "message": str(e)})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.rooms[cid].discard(conn)
