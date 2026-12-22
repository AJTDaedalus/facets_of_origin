"""The table WebSocket (TASKS T0.7, T0.9; hardened after docs/REVIEW_dmsuite_p0.md).

A client opens /ws and sends {"type": "hello", "token", "campaign", "since"}. The server answers
{"type": "welcome", "role", "user_id", "username", "last_seq", "events", "more"}. When "more" is true,
{"type": "backlog", "events", "more"} pages follow until it's false. After that the server pushes
{"type": "event", "event"} for each new event this viewer may see (DESIGN D-S3, D-S4). A hello with
"presence": true also gets {"type": "presence", "users"}, the ids of the members with the table open, at once and
whenever that changes (T7.17).

Commands carry an optional client id `cid` (a short string), answered with {"type": "ack", "cid", "seq"}
or {"type": "error", "cid", "message"}:
  {"type": "chat", "text", "to": "all" | "gm" | <user id>}   a user id whispers to one member (T6.42): they and
      the GMs get it, and the sender keeps a copy of their own ("u:<sender>"); nobody else does. A whisper to a
      GM is a message to the GMs.
  {"type": "roll", "expr", "label"?, "secret"?, "card"?}   card: {"kind", "target"?}; attack cards get
                                                             "nat", "crit" and "fumble" from the first d20.
      A target is a label or a token id the roller can see (T3.10). With an id, the card names the token,
      and an attack card is judged "hit" or not against its AC. GMs get a copy with "ac" and players one
      without (P3-D6).
      "mode": "adv" | "dis" puts advantage or disadvantage on the roll's one d20 (P6-D3). A damage card's
      "crit": true doubles its dice; an attack card's "damage": [{expr, type?, magical?}, ...] rides along for the
      log's Damage button (P6-D4). A damage card with its own "damage" list is one hit of several types (T7.16):
      the server rolls each part, the total is theirs together, the card's "parts" say what each came to, and
      it's applied once. "expr" isn't used then.
      "by": a monster token's id, from a GM (T6.26): players' copies drop the expression, dice and text, and a
      d20 card's total, so the monster's bonus doesn't show. With "action", the stat block's action the attack
      comes from, the server spends it first (T6.46): a recharge action is marked spent, a counted one uses one,
      and one that can't be used is refused. The action isn't kept on the card.
  {"type": "cast", "char", "spell", "level"?, "pact"?, "ritual"?, "mode"?, "own"?, "targets"?, "other"?}   a spell
      from a sheet
      (T6.17): the server spends the slot (or pact slot; none for a cantrip or a ritual), sets concentration, saves
      the sheet, and rolls the spell's attack, damage or healing as one card carrying "spell" and any "dc".
      "targets" (T6.70) are token ids the caster can see, on the scene of its own token, up to the spell's count: an
      attack spell rolls one card per target, a save spell asks a group save of them with its damage rolled once,
      darts spread over them, and other damage or healing is rolled once, with a card each. "own" is the caster's
      conditions' mode, as for a roll.
      Damage that comes later (T6.72) isn't rolled; the card or log line carries it as "spell.later".
  {"type": "ping"}
  {"type": "point", "scene", "x", "y"}    a map ping: passed to everyone shown that scene and the GMs,
                                           as {"type": "point", "scene", "x", "y", "user"}, and never stored
GMs' sockets also get {"type": "member", "user_id", "username", "role"} when someone joins through an
invite or the DM changes a role, and {"type": "member.gone", "user_id"} when someone is removed (review P10).
They aren't stored either.

Every connection has its own bounded outgoing queue and sender task, so one slow client can't hold up
the rest of the table; a client that falls too far behind is disconnected and resyncs on reconnect.
The hub tracks connections per user: a role change, removal or logout takes effect on open sockets at
once ({"type": "closed", "reason"} is sent before a forced close), and tokens expire on open sockets too.
"""
import asyncio
import json
import math
import re
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from fastapi import HTTPException, WebSocket, WebSocketDisconnect

from dmsuite.rules5e import attacks as A
from dmsuite.rules5e.damage import TYPES as DAMAGE_TYPES
from dmsuite.rules5e.dice import DiceError, Roll, crit as crit_dice, parse as parse_dice, roll, with_mode
from dmsuite.server.auth import token_claims, user_from_token
from dmsuite.server.routes.campaigns import membership
from dmsuite.storage.models import TableState
from dmsuite.table.events import GM_ROLES, PAGE, Viewer, append, as_dict, backlog, can_see, clamp_seq

HELLO_TIMEOUT = 10
MAX_CHAT = 2000
MAX_LABEL = 80
QUEUE_MAX = 1000
SEND_TIMEOUT = 5.0
RATE = (30, 10.0)          # at most 30 commands per 10 seconds per user per campaign
ROLL_DETAIL_MAX = 30       # above this many dice, a roll event keeps its text and total but not each die
CARD_KINDS = ("attack", "damage", "save", "check", "initiative", "spell")


D20_TERM = re.compile(r"^\d*d20(k[hl]1|r[<>]?\d+|ro[<>]?\d+)*$")


def natural(parts: list, expr: str = "") -> int | None:
    """The natural d20 of a roll, when there is exactly one: one d20 term that keeps one die, and nothing that
    scales the total. Two d20 terms, 2d20 kept whole, exploding dice or a multiplier have none (review N11)."""
    if "*" in expr or "/" in expr:
        return None
    d20s = [p for p in parts if "d20" in p["expr"]]
    if len(d20s) != 1 or not D20_TERM.match(d20s[0]["expr"]):
        return None
    kept = [d["v"] for d in d20s[0].get("dice", []) if d.get("kept", True)]
    return kept[0] if len(kept) == 1 else None


def roll_card(card, parts: list, expr: str = "", target: dict | None = None, total: int = 0) -> dict | None:
    """A roll's card (TASKS T2.11), checked. A d20 card notes the natural d20, when the roll has one, and an
    attack card whether it's a natural 20 or 1. With a target token (T3.10) the card names it, and an attack
    is judged against its AC: a natural 20 always hits, a natural 1 always misses (P3-D6). "ac" is for GMs."""
    if card is None:
        return None
    if not isinstance(card, dict) or card.get("kind") not in CARD_KINDS:
        raise CommandError(f"a card's kind is one of {', '.join(CARD_KINDS)}")
    out = {"kind": card["kind"], "id": secrets.token_hex(6)}      # shared by every audience's copy (review C1)
    if target is not None:
        out["target"], out["target_id"] = target["name"], target["id"]
    elif card.get("target") is not None:
        if not isinstance(card["target"], str) or len(card["target"]) > 80:
            raise CommandError("a card's target is a name of at most 80 characters")
        out["target"] = card["target"]
    if card["kind"] == "damage":
        # a damage card's type and whether it's magical (T3.11), for resistances when it's applied
        if card.get("type") is not None:
            if card["type"] not in DAMAGE_TYPES:
                raise CommandError(f"a damage type is one of {', '.join(DAMAGE_TYPES)}")
            out["type"] = card["type"]
        if card.get("magical") is not None:
            if not isinstance(card["magical"], bool):
                raise CommandError("a card's magical is true or false")
            out["magical"] = card["magical"]
        if card.get("crit") is True:
            out["crit"] = True
    if card["kind"] == "attack" and card.get("damage") is not None:
        out["damage"] = attack_damage(card["damage"])
    if card["kind"] in ("attack", "save", "check", "initiative"):
        nat = natural(parts, expr)
        if nat is not None:
            out["nat"] = nat
            if card["kind"] == "attack":
                out["crit"], out["fumble"] = nat == 20, nat == 1
        if card["kind"] == "attack" and target is not None and target["ac"] is not None:
            out["hit"] = nat == 20 or (nat != 1 and total >= target["ac"])
            out["ac"] = target["ac"]
    return out


def roll_together(ds: list[dict], crit: bool) -> tuple[Roll, list[dict]]:
    """One hit of several damage types (T7.16): each part rolled, the whole as one Roll, and what each part came to."""
    rolls = [roll(crit_dice(d["expr"]) if crit else d["expr"]) for d in ds]
    amounts = [max(0, r.total) for r in rolls]
    text = "; ".join(f"{r.text}{' ' + d['type'] if d.get('type') else ''}" for r, d in zip(rolls, ds))
    return (Roll(" + ".join(r.expr for r in rolls), sum(amounts), [p for r in rolls for p in r.parts], text),
            [{"amount": n, **{k: v for k, v in d.items() if k != "expr"}} for n, d in zip(amounts, ds)])


def wants_crit(card) -> bool:
    """Whether a roll's card asks for critical damage (P6-D4), checked before the dice are rolled."""
    if not isinstance(card, dict) or "crit" not in card:
        return False
    if card.get("kind") != "damage":
        raise CommandError("crit goes on a damage card; an attack's crit comes from its natural 20")
    if not isinstance(card["crit"], bool):
        raise CommandError("a card's crit is true or false")
    return card["crit"]


def attack_damage(ds) -> list[dict]:
    """The damage an attack card carries for the log's Damage button (P6-D4), checked: one entry per damage
    type the attack deals (a bite's piercing and its poison), at most four."""
    if not isinstance(ds, list) or not 0 < len(ds) <= 4:
        raise CommandError("an attack's damage is a list of one to four {expr, type?, magical?}")
    return [_one_damage(d) for d in ds]


def _one_damage(d) -> dict:
    if not isinstance(d, dict) or not isinstance(d.get("expr"), str) or not 0 < len(d["expr"]) <= 100:
        raise CommandError("an attack's damage is {expr, type?, magical?} with an expression of at most 100 characters")
    try:
        parse_dice(d["expr"])
    except DiceError as e:
        raise CommandError(f"the attack's damage: {e}") from None
    out = {"expr": d["expr"]}
    if d.get("type") is not None:
        if d["type"] not in DAMAGE_TYPES:
            raise CommandError(f"a damage type is one of {', '.join(DAMAGE_TYPES)}")
        out["type"] = d["type"]
    if d.get("magical") is not None:
        if not isinstance(d["magical"], bool):
            raise CommandError("a card's magical is true or false")
        out["magical"] = d["magical"]
    return out


def numbers_off(payload: dict, by: int | None) -> dict:
    """Players' copy of a monster's roll (T6.26): no dice, expression or text, and for a d20 card no total and no
    natural roll, only the verdict (hit, critical hit, fumble), so the monster's bonus doesn't show. A damage card keeps its total, which the target takes."""
    if by is None:
        return payload
    drop = {"expr", "text", "parts"} | (set() if payload.get("card", {}).get("kind") == "damage" else {"total"})
    out = {k: v for k, v in payload.items() if k not in drop}
    if "card" in out:                 # the natural d20 brackets the bonus against a known AC (review M1)
        out["card"] = {k: v for k, v in out["card"].items() if k != "nat"}
    return out


def target_id(card) -> int | None:
    """A card's target as a token id, or None when it's a label or absent."""
    t = card.get("target") if isinstance(card, dict) else None
    return t if isinstance(t, int) and not isinstance(t, bool) else None


def clean_cid(value):
    return value if isinstance(value, str) and len(value) <= 64 else None


@dataclass(eq=False)
class Conn:
    ws: object
    campaign_id: int
    viewer: Viewer
    expires: float = float("inf")
    epoch: int = 0
    queue: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(QUEUE_MAX))
    task: asyncio.Task | None = None
    dead: bool = False
    presence: bool = False               # asked in its hello to be told who's here (T7.17)


class CommandError(Exception):
    pass


class Hub:
    def __init__(self, app):
        self.app = app
        self.rooms: dict[int, set[Conn]] = defaultdict(set)
        self.rate: dict[tuple[int, int], deque] = defaultdict(deque)
        self.present: dict[int, list[int]] = {}                # who was here at the last telling

    # --- connections ------------------------------------------------------------------------
    def add(self, conn: Conn) -> None:
        self.rooms[conn.campaign_id].add(conn)
        conn.task = asyncio.get_running_loop().create_task(self._sender(conn))

    def here(self, campaign_id: int) -> list[int]:
        """The members with the table open, by user id (T7.17)."""
        return sorted({c.viewer.user_id for c in self.rooms.get(campaign_id, ())})

    def tell_presence(self, campaign_id: int) -> None:
        """Say who's here to every connection that asked, whenever that changes. It's never stored."""
        now = self.here(campaign_id)
        if self.present.get(campaign_id) == now:
            return
        self.present[campaign_id] = now
        for conn in list(self.rooms.get(campaign_id, ())):
            if self.present.get(campaign_id) is not now:      # a push dropped someone, and the new list has gone out
                return
            if conn.presence:
                self.push(conn, {"type": "presence", "users": now})

    def push(self, conn: Conn, msg: dict) -> None:
        if conn.dead:
            return
        try:
            conn.queue.put_nowait(msg)
        except asyncio.QueueFull:
            self.kill(conn)

    async def _sender(self, conn: Conn) -> None:
        try:
            while True:
                msg = await conn.queue.get()
                if msg is None:
                    break
                await asyncio.wait_for(conn.ws.send_json(msg), SEND_TIMEOUT)
                if msg.get("type") == "closed":
                    break
        except Exception:
            pass
        finally:
            self.kill(conn)
            try:
                await conn.ws.close(code=4403)
            except Exception:
                pass

    def kill(self, conn: Conn) -> None:
        """Forget a connection; its sender task finishes and closes the socket."""
        if conn.dead:
            return
        conn.dead = True
        self.rooms[conn.campaign_id].discard(conn)
        try:
            conn.queue.put_nowait(None)
        except asyncio.QueueFull:
            if conn.task:
                conn.task.cancel()
        self.tell_presence(conn.campaign_id)

    def close_with(self, conn: Conn, reason: str) -> None:
        """Tell the client why, then close."""
        if conn.dead:
            return
        try:
            conn.queue.put_nowait({"type": "closed", "reason": reason})
        except asyncio.QueueFull:
            pass
        conn.dead = True
        self.rooms[conn.campaign_id].discard(conn)
        self.tell_presence(conn.campaign_id)

    async def close(self) -> None:
        for room in list(self.rooms.values()):
            for conn in list(room):
                self.kill(conn)
        tasks = [c.task for room in self.rooms.values() for c in room if c.task]
        self.rooms.clear()
        for t in tasks:
            t.cancel()

    # --- membership changes -----------------------------------------------------------------
    def conns_of(self, user_id: int, campaign_id: int | None = None) -> list[Conn]:
        rooms = [self.rooms.get(campaign_id, set())] if campaign_id is not None else list(self.rooms.values())
        return [c for room in rooms for c in list(room) if c.viewer.user_id == user_id]

    def refresh_member(self, campaign_id: int, user_id: int) -> None:
        with self.app.state.db.session() as s:
            m = membership(s, user_id, campaign_id)
        for conn in self.conns_of(user_id, campaign_id):
            if m is None:
                self.close_with(conn, "you are no longer a member of this campaign")
            else:
                conn.viewer = Viewer(user_id, m.role)

    def drop_user(self, user_id: int, reason: str) -> None:
        for conn in self.conns_of(user_id):
            self.close_with(conn, reason)

    def tell_gms(self, campaign_id: int, msg: dict | None) -> None:
        """Pass a notice that isn't a stored event (a new member, T6.15) to the GMs' open sockets."""
        if msg is None:
            return
        for conn in list(self.rooms.get(campaign_id, ())):
            if conn.viewer.is_gm:
                self.push(conn, msg)

    # --- events -----------------------------------------------------------------------------
    async def broadcast(self, campaign_id: int, event: dict) -> None:
        now = time.time()
        for conn in list(self.rooms.get(campaign_id, ())):
            if conn.expires < now:
                self.close_with(conn, "your login expired")
            elif can_see(event["audience"], conn.viewer):
                self.push(conn, {"type": "event", "event": event})

    def check_live(self, conn: Conn) -> Viewer:
        if conn.expires < time.time():
            self.close_with(conn, "your login expired")
            raise CommandError("your login expired")
        with self.app.state.db.session() as s:
            m = membership(s, conn.viewer.user_id, conn.campaign_id)
        if m is None:
            raise CommandError("you are no longer a member of this campaign")
        conn.viewer = Viewer(conn.viewer.user_id, m.role)
        return conn.viewer

    def rate_ok(self, conn: Conn) -> bool:
        q = self.rate[(conn.campaign_id, conn.viewer.user_id)]
        now = time.monotonic()
        while q and now - q[0] > RATE[1]:
            q.popleft()
        if len(q) >= RATE[0]:
            return False
        q.append(now)
        return True

    async def record(self, conn: Conn, type_: str, payload: dict, audience: str) -> int:
        return await self.record_many(conn, type_, [(payload, audience)])

    async def record_many(self, conn: Conn, type_: str, copies: list) -> int:
        """Several copies of one event for different audiences, written together; the last seq."""
        cid, uid = conn.campaign_id, conn.viewer.user_id
        evs = await self.app.state.db.write(
            lambda s: [as_dict(append(s, cid, uid, type_, p, a)) for p, a in copies])
        for ev in evs:
            await self.broadcast(cid, ev)
        return evs[-1]["seq"]

    async def roll(self, conn: Conn, viewer: Viewer, msg: dict, extra_card: dict | None = None,
                   shared: list | None = None) -> int:
        """Roll, judge and log one roll. `shared` holds the dice several cards share (review R15): the first card
        rolls into it and the rest take its result."""
        if viewer.role == "spectator":
            raise CommandError("spectators can't roll")
        target = None
        raw_card = msg.get("card")
        if target_id(raw_card) is not None:
            with self.app.state.db.session() as s:
                target = self.app.state.target_of(s, conn.campaign_id, viewer.user_id, viewer.is_gm,
                                                  target_id(raw_card))
            if target is None:
                raise CommandError("no such target")
        elif isinstance(raw_card, dict) and isinstance(raw_card.get("target"), bool):
            raise CommandError("a card's target is a name or a token id")
        by = self.monster_by(conn, viewer, raw_card)
        action = self.monster_action(raw_card, by)
        cover, ctx = self.attack_setup(conn, viewer, raw_card, target, by)
        mode = msg.get("mode") or None              # the roller's own pick
        if mode is not None and mode not in ("adv", "dis"):
            raise CommandError("a roll mode is adv or dis")
        own = msg.get("own") or None                # the roller's conditions, from the sheet, when it can't be told here
        if own is not None and own not in ("adv", "dis"):
            raise CommandError("a roll's own mode is adv or dis")
        effects, nat20 = [], None
        if ctx is not None:
            # every source of advantage and disadvantage counts once: the roller's pick, the attacker's
            # conditions (or `own` when the attacker isn't known) and the target's (review N4, N5)
            att = ctx.get("attacker")
            side = A.by_attacker(att["conditions"], att["exhaustion"]) if att is not None else []
            aimed = A.against(ctx["conditions"], ctx["near"])
            if cover == A.TOTAL:
                aimed.append({"mode": None, "why": A.TOTAL_WHY})
            effects = side + aimed
            roller = [mode, *([own] if att is None else []), *(e["mode"] for e in side)]
            every = roller + [e["mode"] for e in aimed]
            if {"adv", "dis"} <= set(every):
                effects.append({"mode": None, "why": "advantage and disadvantage cancel"})
            mine, mode = A.net(roller), A.net(every)
        else:
            mode = mine = A.net([mode, own])
        try:
            raw = str(msg.get("expr", ""))[:300]
            together = None
            if isinstance(raw_card, dict) and raw_card.get("kind") == "damage" and raw_card.get("damage") is not None:
                if mode:
                    raise CommandError("damage has no advantage or disadvantage")
                result, together = roll_together(attack_damage(raw_card["damage"]), wants_crit(raw_card))
            else:
                try:
                    expr = with_mode(raw, mode)
                except DiceError:
                    if msg.get("mode") or not (effects or own):
                        raise
                    mode = mine = None                   # a mode the roller didn't pick, on a roll with no single d20
                    expr = raw
                if wants_crit(raw_card):
                    expr = crit_dice(expr)
                result = shared[0] if shared else roll(expr)
            if shared is not None and not shared:
                shared.append(result)
        except DiceError as e:
            raise CommandError(str(e)) from None
        judged = {**target, "ac": target["ac"] + A.COVER.get(cover, 0)} if target and target["ac"] is not None else target
        card = roll_card(raw_card, result.parts, result.expr, judged, result.total)
        if card and together:
            card["parts"] = together
        if card and extra_card:                       # a cast's own fields (T6.17), from the server
            card.update(extra_card)
        if card and by is not None:
            card["by"] = by
        if card and ctx is not None:
            if effects:
                card["effects"] = effects
            if cover:
                card["cover"] = cover
            if ctx["from"] is not None:
                card["from"] = ctx["from"]
            why = A.crit_against(ctx["conditions"], ctx["near"])
            nat20 = card.get("crit")
            if cover == A.TOTAL:                         # no verdict on a target that can't be targeted (review N11)
                card.pop("hit", None)
            elif why and card.get("hit"):
                card["crit"], card["crit_why"] = True, why
        if action is not None:                       # spent before the roll is recorded, or refused (T6.46)
            try:
                await self.app.state.spend_action(conn.campaign_id, viewer.user_id, by, action)
            except HTTPException as e:
                raise CommandError(str(e.detail)) from None
        secret = bool(msg.get("secret"))
        audience = "all" if not secret else ("gm" if viewer.is_gm else f"gm+{viewer.user_id}")
        dice = sum(len(p["dice"]) for p in result.parts)
        payload = {"expr": result.expr, "label": str(msg.get("label", ""))[:MAX_LABEL], "total": result.total,
                   "text": result.text if len(result.text) <= 600 else result.text[:597] + "...",
                   "secret": secret}
        if mode:
            payload["mode"] = mode
        if dice <= ROLL_DETAIL_MAX:
            payload["parts"] = result.parts
        if card and target is not None:
            # GMs see the AC; a player who can see the target gets the verdict without it (P3-D6), and
            # one who can't gets the bare roll, so a hidden token isn't named
            # a GM's attack keeps its damage dice from players too (review F3)
            hide = {"ac", "by", "from"} | ({"damage"} if viewer.is_gm else set())
            cut = numbers_off({**payload, "card": {k: v for k, v in card.items() if k not in hide}}, by)
            # a player who can't see the target learns nothing of it: no verdict, conditions or cover (T6.29)
            blind = numbers_off({**payload, "card": {**{k: v for k, v in card.items() if k not in
                                                        hide | {"hit", "target", "target_id", "effects", "cover", "crit_why"}},
                                                     **({"crit": nat20} if "crit_why" in card else {})}}, by)
            if ctx is not None:
                # nor from the roll itself (review N2): the roller's own mode and expression, never the dice, which
                # the target's conditions may have doubled
                blind = {k: v for k, v in blind.items() if k not in ("mode", "parts", "text")}
                if "expr" in blind:
                    blind["expr"] = with_mode(crit_dice(raw) if wants_crit(raw_card) else raw, mine)
                if mine:
                    blind["mode"] = mine
            payload["card"] = card
            copies = [(payload, "gm")]
            if not secret:
                with self.app.state.db.session() as s:
                    everyone, seers = self.app.state.target_seers(s, conn.campaign_id, target["id"])
                if seers >= set(everyone):
                    copies.append((cut, "players"))
                else:
                    copies += [(cut if u in seers else blind, f"u:{u}") for u in everyone]
            elif not viewer.is_gm:
                copies.append((cut, f"u:{viewer.user_id}"))
            return await self.record_many(conn, "roll", copies)
        if card:
            payload["card"] = card
            if viewer.is_gm and ("damage" in card or by is not None) and audience == "all":
                shown = numbers_off({**payload, "card": {k: v for k, v in card.items() if k not in ("damage", "by")}}, by)
                return await self.record_many(conn, "roll", [(payload, "gm"), (shown, "players")])
        return await self.record(conn, "roll", payload, audience)

    def attack_setup(self, conn: Conn, viewer: Viewer, card, target: dict | None, by: int | None):
        """An attack card's cover and the table around it (T6.29): the target's conditions, the attacker
        (`from`, or the monster `by`) and whether it's within 5 ft. None for a card that isn't an attack on a
        token."""
        if not isinstance(card, dict):
            return None, None
        cover = card.get("cover")
        if cover is not None:
            if card.get("kind") != "attack" or target is None:
                raise CommandError("cover goes on an attack card aimed at a token")
            if cover not in A.COVER and cover != A.TOTAL:
                raise CommandError(f"cover is {', '.join(A.COVER)} or {A.TOTAL}")
        fid = card.get("from")
        if fid is not None and (card.get("kind") != "attack" or target is None):
            raise CommandError("from goes on an attack card aimed at a token")
        if card.get("kind") != "attack" or target is None:
            return None, None
        if by is not None:
            if fid is not None and fid != by:
                raise CommandError("a card's from and by name one token")
            fid = by
        with self.app.state.db.session() as s:
            try:
                ctx = self.app.state.attack_context(s, conn.campaign_id, viewer.user_id, viewer.is_gm, target["id"], fid)
            except ValueError as e:
                raise CommandError(f"from: {e}") from None
        return cover, ctx

    @staticmethod
    def monster_action(card, by: int | None) -> str | None:
        """A card's `action` (T6.46): the stat block's action a monster's attack comes from, checked."""
        if not isinstance(card, dict) or card.get("action") is None:
            return None
        action = card["action"]
        if by is None or card.get("kind") != "attack":
            raise CommandError("an action goes on a monster's attack card, with by")
        if not isinstance(action, str) or not 1 <= len(action) <= 120:
            raise CommandError("a card's action is the name of one of the monster's actions")
        return action

    def monster_by(self, conn: Conn, viewer: Viewer, card) -> int | None:
        """A card's `by`: the monster token a GM rolls for (T6.26), checked. Players' copies of its rolls keep
        the verdict and drop the numbers that would show the monster's bonuses."""
        if not isinstance(card, dict) or card.get("by") is None:
            return None
        by = card["by"]
        if not viewer.is_gm:
            raise CommandError("only a GM rolls for a monster")
        if not isinstance(by, int) or isinstance(by, bool):
            raise CommandError("a card's by is a monster token's id")
        with self.app.state.db.session() as s:
            if not self.app.state.is_monster(s, conn.campaign_id, by):
                raise CommandError("no such monster token")
        return by

    async def whisper(self, conn: Conn, viewer: Viewer, text: str, to: int) -> int:
        """Chat to one member (T6.42). The GMs see every whisper; another player or a spectator sees none."""
        from dmsuite.storage.models import User
        if to == viewer.user_id:
            raise CommandError("you can't whisper to yourself")
        with self.app.state.db.session() as s:
            m = membership(s, to, conn.campaign_id)
            name = s.get(User, to).username if m is not None else None
        if m is None:
            raise CommandError("whisper to someone in this campaign")
        if m.role in GM_ROLES:                            # to a GM: what "to GM" already does
            return await self.record(conn, "chat", {"text": text, "to": "gm"}, f"gm+{viewer.user_id}")
        if viewer.role == "spectator":                    # a spectator speaks to all or the GMs, as before (G14)
            raise CommandError("a spectator can speak to everyone or the GMs, not whisper to a player")
        payload = {"text": text, "to": "user", "to_user": to, "to_name": name}
        if viewer.is_gm:
            return await self.record(conn, "chat", payload, f"gm+{to}")
        return await self.record_many(conn, "chat", [(payload, f"u:{viewer.user_id}"), (payload, f"gm+{to}")])

    async def command(self, conn: Conn, msg: dict) -> int | None:
        kind = msg.get("type")
        if kind == "ping":
            return None
        viewer = self.check_live(conn)
        if kind == "chat":
            text = str(msg.get("text", "")).strip()
            if not text:
                raise CommandError("empty message")
            if len(text) > MAX_CHAT:
                raise CommandError(f"messages are limited to {MAX_CHAT} characters")
            to = msg.get("to", "all")
            if isinstance(to, int) and not isinstance(to, bool):
                return await self.whisper(conn, viewer, text, to)
            if to not in ("all", "gm"):
                raise CommandError("chat goes to 'all', 'gm' or one member's id")
            audience = "all" if to == "all" else f"gm+{viewer.user_id}"
            return await self.record(conn, "chat", {"text": text, "to": to}, audience)
        if kind == "roll":
            return await self.roll(conn, viewer, msg)
        if kind == "cast":
            # a spell from the sheet (T6.17): the slot is spent and the sheet saved first, then its one card
            if viewer.role == "spectator":
                raise CommandError("spectators can't cast")
            from fastapi import HTTPException
            if msg.get("own") not in (None, "", "adv", "dis"):          # before the slot is spent
                raise CommandError("a roll's own mode is adv or dis")
            try:
                specs = await self.app.state.cast_spell(conn.campaign_id, viewer.user_id, msg)
            except HTTPException as e:
                raise CommandError(str(e.detail)) from None
            seq, shared = None, {}                # the dice several targets share, by part of the damage (review R18)
            for spec in specs:                    # one card per beam or ray (review S2)
                out = {"expr": spec["expr"], "label": spec["label"], "card": spec["card"]}
                if spec["d20"] and msg.get("mode"):
                    out["mode"] = msg["mode"]
                if spec["d20"] and msg.get("own"):
                    out["own"] = msg["own"]
                seq = await self.roll(conn, viewer, out, extra_card=spec["extra"], 
                                      shared=shared.setdefault(spec["share"], []) if spec.get("share") else None)
            return seq
        if kind == "point":
            if viewer.role == "spectator":
                raise CommandError("spectators can't ping the map")         # review K3
            try:
                sid, x, y = int(msg["scene"]), float(msg["x"]), float(msg["y"])
            except (KeyError, TypeError, ValueError):
                raise CommandError("a point needs scene, x and y") from None
            if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 1e4 or abs(y) > 1e4:
                raise CommandError("a point must be on the map")
            with self.app.state.db.session() as s:
                st = s.get(TableState, conn.campaign_id)
                active, overrides = (st.scene_id, dict(st.overrides or {})) if st else (None, {})
            shown = lambda u: overrides.get(str(u), active)
            if not viewer.is_gm and shown(viewer.user_id) != sid:
                raise CommandError("you can only point at the scene you're shown")
            out = {"type": "point", "scene": sid, "x": x, "y": y, "user": viewer.user_id}
            for c in list(self.rooms.get(conn.campaign_id, ())):
                if c.viewer.is_gm or shown(c.viewer.user_id) == sid:
                    self.push(c, out)
            return None
        raise CommandError(f"unknown command {kind!r}")


def mount(app) -> None:
    hub = Hub(app)
    app.state.hub = hub

    async def refuse(ws: WebSocket, message: str, code: int) -> None:
        await ws.send_json({"type": "error", "cid": None, "message": message})
        await ws.close(code=code)

    @app.websocket("/ws")
    async def table_socket(ws: WebSocket):
        await ws.accept()
        try:
            hello = json.loads(await asyncio.wait_for(ws.receive_text(), HELLO_TIMEOUT))
        except (asyncio.TimeoutError, WebSocketDisconnect, ValueError, KeyError):
            await ws.close(code=4400)
            return
        if not isinstance(hello, dict) or hello.get("type") != "hello":
            await refuse(ws, "send a hello first", 4400)
            return
        token = str(hello.get("token", ""))
        user = user_from_token(app, token)
        try:
            cid, since = int(hello.get("campaign")), clamp_seq(int(hello.get("since", 0)))
        except (TypeError, ValueError):
            cid, since = -1, 0
        m = None
        if user is not None:
            with app.state.db.session() as s:
                m = membership(s, user.id, cid)
        if m is None:
            await refuse(ws, "not logged in, or not a member of that campaign", 4403)
            return
        claims = token_claims(app, token) or {}
        conn = Conn(ws, cid, Viewer(user.id, m.role), expires=float(claims.get("exp", 0)) or float("inf"),
                    presence=hello.get("presence") is True)
        # Join the room and read the backlog with no await in between: no broadcast can slip into the gap,
        # and an event read here and also broadcast later is dropped by the client by its sequence number.
        hub.add(conn)
        with app.state.db.session() as s:
            pages, last = backlog(s, cid, since, conn.viewer)
        first = pages[0] if pages else []
        hub.push(conn, {"type": "welcome", "role": m.role, "user_id": user.id, "username": user.username,
                        "last_seq": last, "events": first, "more": len(pages) > 1})
        for i, page in enumerate(pages[1:], 2):
            hub.push(conn, {"type": "backlog", "events": page, "more": i < len(pages)})
        hub.tell_presence(cid)
        if conn.presence:                        # a second tab changes nobody's list, but still needs it
            hub.push(conn, {"type": "presence", "users": hub.here(cid)})
        try:
            while not conn.dead:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except ValueError:
                    hub.push(conn, {"type": "error", "cid": None, "message": "send JSON objects"})
                    continue
                if not isinstance(msg, dict):
                    hub.push(conn, {"type": "error", "cid": None, "message": "send JSON objects"})
                    continue
                ref = clean_cid(msg.get("cid"))
                if msg.get("type") != "ping" and not hub.rate_ok(conn):
                    hub.push(conn, {"type": "error", "cid": ref, "message": "slow down"})
                    continue
                try:
                    seq = await hub.command(conn, msg)
                    hub.push(conn, {"type": "pong"} if msg.get("type") == "ping" else
                             {"type": "ack", "cid": ref, "seq": seq})
                except CommandError as e:
                    hub.push(conn, {"type": "error", "cid": ref, "message": str(e)})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            hub.kill(conn)
