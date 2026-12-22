"""The table (TASKS T2.1-T2.7): assets, scenes, the scene each viewer is shown, tokens and drawings.

Players only ever receive the scene they're shown, projected for them (DESIGN D-S4), and only the images
that scene uses. GMs can look at any scene of their campaign.
"""
import asyncio
import json
import math
import re
import threading
import secrets
from pathlib import Path
from typing import Annotated, Literal

import yaml

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from dmsuite.server.auth import current_user
from dmsuite.server.routes.campaigns import ANY, membership, require_role
from dmsuite.rules5e import attacks as A
from dmsuite.rules5e import damage as DMG
from dmsuite.rules5e import monsters as MO
from dmsuite.rules5e import saves as SV
from dmsuite.rules5e.core import CONDITIONS, INCAPACITATING
from dmsuite.rules5e.play import roll_modes
from dmsuite.rules5e.sheet import HP, DeathSaves, Lookup, Sheet, derive
from dmsuite.storage.models import (Asset, Campaign, Character, Event, Explored, KeyValue, Membership, Scene,
                                    TableState, Token, User)
from dmsuite.rules5e.dice import DiceError, parse as parse_dice, roll as roll_dice, with_mode
from dmsuite.table import fog as F
from dmsuite.table import grid as GR
from dmsuite.table import light as L
from dmsuite.table import view as PV
from dmsuite.table import templates as TP
from dmsuite.table import walls as W
from dmsuite.table.movement import can_move
from dmsuite.table import initiative as IN
from dmsuite.table.initiative import Tracker
from dmsuite.table.tokens import COLOR, KINDS, armor_class, edge_feet, hit_points, project_token, size_of
from dmsuite.table.events import Viewer, append, as_dict, can_see
from dmsuite.table.scenes import (MAX_IMAGE_BYTES, MAX_UVTT_BYTES, AssetStore, SceneFileError, clean_image,
                                  export_uvtt, map_library, read_dd2vtt, read_image_scene, resolve_source, scene_name)

GM = ("dm", "codm")
UVTT = (".dd2vtt", ".uvtt")
DECODE = asyncio.Semaphore(2)            # at most two images decoded at once (review S4)


class ImportBody(BaseModel):
    source: str = Field(max_length=300)
    name: str | None = Field(default=None, max_length=80)
    grid: int | None = None


class SceneEdit(BaseModel):
    model_config = {"extra": "forbid"}
    name: str | None = Field(default=None, min_length=1, max_length=80)
    light: Literal["bright", "dim", "dark"] | None = None
    vision: Literal["manual", "dynamic"] | None = None
    # lining the grid up with the picture after import (T6.38): pixels a square and where square (0, 0) starts
    grid: float | None = Field(default=None, ge=8, le=1024)
    offset_x: float | None = Field(default=None, ge=0, le=1024)
    offset_y: float | None = Field(default=None, ge=0, le=1024)
    show_grid: bool | None = None


class CustomLight(BaseModel):
    model_config = {"extra": "forbid"}
    bright: int = Field(ge=0, le=300)
    dim: int = Field(ge=0, le=300)


class TokenVision(BaseModel):
    """None for darkvision or blindsight means the stat block's or race's own (in feet)."""
    model_config = {"extra": "forbid"}
    darkvision: int | None = Field(default=None, ge=0, le=300)
    blindsight: int | None = Field(default=None, ge=0, le=300)
    light: Literal["torch", "lantern", "light", "candle"] | CustomLight | None = None


class Activate(BaseModel):
    scene: int | None
    user: int | None = None


class NewToken(BaseModel):
    scene: int
    kind: str
    name: str | None = Field(default=None, max_length=80)
    character: int | None = None
    monster: str | None = Field(default=None, max_length=80)
    x: float = 0
    y: float = 0
    size: float | None = None
    layer: Literal["token", "gm"] = "token"
    hidden: bool = False
    hp_max: int | None = Field(default=None, ge=1, le=10000)
    ac: int | None = Field(default=None, ge=0, le=50)
    controllers: list[int] = Field(default=[], max_length=10)
    art: str | None = None
    color: str | None = None


class TokenEdit(BaseModel):
    model_config = {"extra": "forbid"}
    x: float | None = None
    y: float | None = None
    name: str | None = Field(default=None, min_length=1, max_length=80)
    size: float | None = None
    layer: Literal["token", "gm"] | None = None
    hidden: bool | None = None
    hp: int | None = Field(default=None, ge=0, le=10000)
    hp_max: int | None = Field(default=None, ge=1, le=10000)
    temp_hp: int | None = Field(default=None, ge=0, le=999)
    ac: int | None = Field(default=None, ge=0, le=50)
    conditions: list[str] | None = Field(default=None, max_length=20)
    controllers: list[int] | None = Field(default=None, max_length=10)
    art: str | None = None
    color: str | None = None
    vision: TokenVision | None = None


Point2 = tuple[float, float]


class WallEdit(BaseModel):
    """One change to a scene's walls. `op` is add, move, set or delete for wall segments, and add_light,
    set_light or delete_light for lights. Positions in squares, light radii in feet."""
    model_config = {"extra": "forbid"}
    op: Literal["add", "move", "set", "delete", "add_light", "set_light", "delete_light"]
    id: int | None = None
    kind: Literal["wall", "door", "window"] | None = None
    a: Point2 | None = None
    b: Point2 | None = None
    closed: bool | None = None
    locked: bool | None = None
    secret: bool | None = None
    x: float | None = None
    y: float | None = None
    dim: int | None = Field(default=None, ge=0, le=300)
    bright: int | None = Field(default=None, ge=0, le=300)
    color: str | None = None


class WallEdits(BaseModel):
    model_config = {"extra": "forbid"}
    edits: list[WallEdit] = Field(min_length=1, max_length=200)


class DoorEdit(BaseModel):
    model_config = {"extra": "forbid"}
    closed: bool


class FogEdit(BaseModel):
    model_config = {"extra": "forbid"}
    enabled: bool | None = None
    reveal: tuple[float, float, float, float] | None = None
    hide: tuple[float, float, float, float] | None = None
    all: Literal["reveal", "hide"] | None = None


class Damage(BaseModel):
    """An amount (negative heals), or `card`: the seq of a damage card to apply to its target (T3.11)."""
    model_config = {"extra": "forbid"}
    amount: int | None = Field(None, ge=-10000, le=10000)
    type: str | None = None
    magical: bool = False
    multiplier: float | None = None           # the GM's call: 0, 0.5, 1 or 2
    card: int | None = Field(None, ge=1, le=2**62)
    crit: bool = False                        # a critical hit at 0 HP is two death save failures (T3.15)
    ko: bool = False                          # the attacker knocks the creature out at 0 HP (T6.30)


class MonsterUse(BaseModel):
    """A change to a monster token's state (T6.28): use or give back an action (a recharge action, a counted
    use, a spell as "spell:<name>", a legendary action), or reset them all."""
    model_config = {"extra": "forbid"}
    op: Literal["use", "undo", "reset", "exhaustion", "short_rest", "long_rest"]
    action: str | None = Field(None, min_length=1, max_length=120)
    level: int | None = Field(None, ge=0, le=6)              # for "exhaustion" (review M7)
    slot: int | None = Field(None, ge=1, le=9)               # the slot level a spell is cast with (T6.63)


MAX_TIMER_MINUTES = 3650 * 24 * 60
MAX_TIMERS = 50


class TimerAdd(BaseModel):
    """A timer on the in-game clock (T6.41): a name, or a condition on a token for the timer's length, or both."""
    model_config = {"extra": "forbid"}
    label: str | None = Field(None, max_length=80)
    minutes: int = Field(ge=1, le=MAX_TIMER_MINUTES)
    token: int | None = Field(None, ge=1, le=2**31 - 1)
    condition: str | None = Field(None, max_length=40)
    tell: bool = False


class EffectAdd(BaseModel):
    """A condition with a timer (T3.14, P3-D10). `anchor` is the combatant whose turns count: by default the
    current one, or for a save-ends condition the token's own entry."""
    model_config = {"extra": "forbid"}
    token: int = Field(ge=1, le=2**31 - 1)
    condition: str = Field(max_length=40)
    kind: str = Field(max_length=8)
    anchor: str | None = Field(None, max_length=40)
    turns: int = Field(1, ge=1, le=100)
    ability: str | None = Field(None, max_length=3)
    dc: int | None = Field(None, ge=1, le=40)


class Stabilise(BaseModel):
    """Stabilising a dying character (T6.30): a Medicine check at DC 10 by another character (`healer`), or the
    GM's call for spare the dying (`spell`) or a healer's kit (`kit`)."""
    model_config = {"extra": "forbid"}
    how: Literal["medicine", "spell", "kit"]
    healer: int | None = Field(None, ge=1, le=2**31 - 1)


class Concentrate(BaseModel):
    model_config = {"extra": "forbid"}
    spell: str | None = Field(None, max_length=80)


class NewTemplate(BaseModel):
    """An area template (T3.12); see dmsuite.table.templates."""
    model_config = {"extra": "forbid"}
    shape: str
    origin: list[float] = Field(min_length=2, max_length=2)
    size: float
    angle: float = 0
    width: float = 5
    color: str = "#e0583a"


class TemplateEdit(BaseModel):
    model_config = {"extra": "forbid"}
    origin: list[float] | None = Field(None, min_length=2, max_length=2)
    size: float | None = None
    angle: float | None = None
    width: float | None = None
    color: str | None = None


class SaveDamage(BaseModel):
    """An amount, or dice the server rolls when the save is asked (T6.27)."""
    model_config = {"extra": "forbid"}
    amount: int | None = Field(None, ge=0, le=10000)
    dice: str | None = Field(None, min_length=1, max_length=60)
    type: str | None = None
    magical: bool = False


class SaveSource(BaseModel):
    """The monster action a save comes from (T6.27): asking it spends the action (T6.28), or for a slotted spell
    a slot of its own level or of `slot` (T6.63)."""
    model_config = {"extra": "forbid"}
    token: int = Field(ge=1, le=2**31 - 1)
    action: str = Field(min_length=1, max_length=120)
    slot: int | None = Field(None, ge=1, le=9)


class SaveAsk(BaseModel):
    """A group save (T3.13): the tokens by id, or the ones a template catches."""
    model_config = {"extra": "forbid"}
    ability: str
    dc: int = Field(ge=1, le=40)
    label: str = Field("", max_length=80)
    tokens: list[Annotated[int, Field(ge=1, le=2**31 - 1)]] | None = Field(None, max_length=50)   # MAX_SAVE_TOKENS
    template: str | None = Field(None, max_length=16)
    scene: int | None = Field(None, ge=1, le=2**31 - 1)
    half: bool = True
    damage: SaveDamage | Annotated[list[SaveDamage], Field(min_length=1, max_length=4)] | None = None    # a list: several types
    condition: str | None = Field(None, max_length=40)       # put on a token that fails (T6.27)
    advantage: list[Annotated[int, Field(ge=1, le=2**31 - 1)]] = Field([], max_length=50)   # the GM's ticks
    source: SaveSource | None = None
    cover: dict[int, Literal["half", "three-quarters"]] = Field({}, max_length=50)   # Dex saves (T6.29)


class SaveRoll(BaseModel):
    model_config = {"extra": "forbid"}
    token: int = Field(ge=1, le=2**31 - 1)
    mode: str = "normal"


class NewDrawing(BaseModel):
    points: list[tuple[float, float]] = Field(min_length=2, max_length=2000)
    color: str = "#d03030"
    width: float = Field(default=0.08, ge=0.02, le=2)
    layer: Literal["token", "gm"] = "token"


class InitAdd(BaseModel):
    tokens: list[int] = Field(default=[], max_length=50)
    names: list[str] = Field(default=[], max_length=10)
    lair: list[int] = Field(default=[], max_length=10)        # a lair entry for these tokens, by hand (T6.45)


class InitStart(BaseModel):
    """Start the fight (T6.47): `sneak` names the side trying to surprise the other, and the server rolls its
    Stealth against the other side's passive Perception, as a group or one by one."""
    model_config = {"extra": "forbid"}
    sneak: Literal["monsters", "party"] | None = None
    check: Literal["group", "individual"] = "individual"


class HpUndo(BaseModel):
    """Undo the last change to a token's hit points (T6.48); `id`, when sent, must be that change."""
    model_config = {"extra": "forbid"}
    id: str | None = Field(None, max_length=20)


class InitRoll(BaseModel):
    who: str = Field(max_length=40)          # an entry id, or "monsters"


class InitSet(BaseModel):
    entry: str = Field(max_length=40)
    init: int = Field(ge=-20, le=60)


class InitEntry(BaseModel):
    entry: str = Field(max_length=40)


class InitReaction(BaseModel):
    entry: str = Field(max_length=40)
    used: bool = True


class InitSurprise(BaseModel):
    """Mark a side surprised before combat starts (T6.31): `party` is the PC entries, `monsters` the monster
    tokens' entries (an allied NPC or a row with no token isn't marked; review N9)."""
    model_config = {"extra": "forbid"}
    side: Literal["monsters", "party"]
    on: bool = True


class Spawn(BaseModel):
    """Put a saved encounter on a scene (T6.31) near a point, in squares."""
    model_config = {"extra": "forbid"}
    encounter: str = Field(min_length=1, max_length=64)
    x: float
    y: float
    hp: Literal["average", "rolled"] = "average"
    initiative: bool = True
    group: bool = False                     # monsters of one kind share one initiative roll
    hidden: bool = False


class InitNext(BaseModel):
    from_: str | None = Field(None, alias="from", max_length=40)   # the turn the caller saw (review N10)


MAX_DRAWINGS = 500
MAX_DRAWINGS_EACH = 100
MAX_TEMPLATES = 100
MAX_SAVE_TOKENS = 50
KEEP_SAVES = 20
MAX_TEMPLATES_EACH = 10
MAX_COMBATANTS = 60
KEEP_HP_CHANGES = 5
LAIR_COUNT = 20
MAX_SPAWN = 60
MAX_SEGMENTS = 5000
MAX_LIGHTS = 200
SIZES_OK = (0.5, 1, 2, 3, 4)


def scene_for_gm(sc: Scene) -> dict:
    return {**scene_for_player(sc), "source": sc.source, "walls": W.normalize(sc.walls)}


def scene_for_player(sc: Scene) -> dict:
    return {"id": sc.id, "name": sc.name, "asset": sc.asset, "width": sc.width, "height": sc.height,
            "grid": sc.grid, "cols": sc.cols, "rows": sc.rows, "light": sc.light or "bright",
            "vision": sc.vision or "manual", "offset_x": sc.offset_x or 0, "offset_y": sc.offset_y or 0,
            "show_grid": sc.show_grid is not False}


def scene_dict(sc: Scene) -> dict:
    """What the vision code reads of a scene."""
    return {"id": sc.id, "walls": sc.walls, "fog": sc.fog or {}, "light": sc.light or "bright",
            "vision": sc.vision or "manual", "cols": sc.cols, "rows": sc.rows}


def build(app) -> APIRouter:
    r = APIRouter(prefix="/api/campaigns/{cid}")
    db = app.state.db
    store = AssetStore(app.state.settings.data_dir / "assets")

    def folder(cid: int) -> Path:
        with db.session() as s:
            c = s.get(Campaign, cid)
        if c is None:
            raise HTTPException(404, "no such campaign")
        return Path(c.folder)

    def state(s, cid: int) -> TableState:
        st = s.get(TableState, cid)
        if st is None:
            st = TableState(campaign_id=cid, scene_id=None, overrides={}, initiative={})
            s.add(st)
            s.flush()
        return st

    def scene_of(s, cid: int, sid: int) -> Scene:
        sc = s.get(Scene, sid)
        if sc is None or sc.campaign_id != cid:
            raise HTTPException(404, "no such scene")
        return sc

    def shown_scene_id(s, cid: int, uid: int) -> int | None:
        st = s.get(TableState, cid)
        if st is None:
            return None
        return (st.overrides or {}).get(str(uid), st.scene_id)

    def remember_asset(s, cid: int, h: str, image) -> None:
        if s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h)) is None:
            s.add(Asset(campaign_id=cid, hash=h, mime=image.mime, width=image.width, height=image.height))

    async def emit(cid: int, events: list[tuple]) -> None:
        for ev in events:
            await app.state.hub.broadcast(cid, ev)

    def meta(cid: int) -> dict:
        try:
            m = yaml.safe_load((folder(cid) / "campaign.yaml").read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            m = {}
        return m if isinstance(m, dict) else {}

    class Looks:
        """One rules lookup per request, made on first use (it may read the campaign's packs)."""
        def __init__(self, cid: int):
            self.cid, self.look = cid, None
            self.sheets: dict[tuple, tuple] = {}

        def derived(self, ch: Character) -> tuple:
            """A character's sheet and derived numbers, once per version in this request (review V5, T3.17).
            Every sheet write bumps the version."""
            k = (ch.id, ch.version)
            if k not in self.sheets:
                sheet = Sheet.model_validate(ch.sheet)
                self.sheets[k] = (sheet, derive(sheet, self.get()))
            return self.sheets[k]

        def get(self) -> Lookup:
            if self.look is None:
                app.state.packs.ensure(self.cid, folder(self.cid))
                self.look = Lookup(app.state.compendium, app.state.packs, self.cid)
            return self.look

    def monster_data(cid: int, slug: str | None, looks) -> dict:
        if not slug:
            return {}
        looks.get()
        e = app.state.packs.index.get("monster", slug, campaign_id=cid) or app.state.compendium.get("monster", slug)
        return (e or {}).get("data") or {}

    def base_token(s, tok: Token, looks: Looks) -> dict:
        """A token as GMs see it, without `fogged` (which depends on the players' views)."""
        vis = dict(tok.vision or {})
        out = {"id": tok.id, "scene": tok.scene_id, "kind": tok.kind, "name": tok.name, "x": tok.x, "y": tok.y,
               "size": tok.size, "layer": tok.layer, "hidden": tok.hidden, "hp": tok.hp, "hp_max": tok.hp_max,
               "temp_hp": tok.temp_hp, "ac": tok.ac, "conditions": list(tok.conditions or []),
               "controllers": sorted(set(tok.controllers or [])), "art": tok.art, "color": tok.color,
               "monster": tok.monster, "character": tok.character_id, "vision": vis, "light": vis.get("light"),
               "concentration": tok.concentration}
        senses = {"darkvision": 0, "blindsight": 0}
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            if ch is not None:
                try:
                    sheet, d = looks.derived(ch)
                    out.update(name=sheet.name, hp=sheet.hp.current, hp_max=d["max_hp"], temp_hp=sheet.hp.temp,
                               ac=d["ac"], conditions=sorted(sheet.conditions), concentration=sheet.concentration,
                               death=sheet.death_saves.model_dump())
                    senses["darkvision"] = d.get("darkvision", 0)
                except Exception:
                    pass
                out["controllers"] = sorted(set(out["controllers"]) | {ch.owner_id})
        elif tok.kind == "monster":
            senses = L.senses_of_monster(monster_data(tok.campaign_id, tok.monster, looks))
            out["monster_state"] = dict(tok.monster_state or {})          # GMs only (T6.28)
        if tok.kind != "pc" and tok.hp is not None and tok.hp_max and tok.hp <= 0:
            # a creature at 0 HP is out of the fight (T6.30): unconscious if it was knocked out, dead otherwise
            out["fallen"] = "knocked out" if "unconscious" in out["conditions"] else "dead"
        for k in ("darkvision", "blindsight"):            # the GM's settings win over the defaults
            if isinstance(vis.get(k), int) and not isinstance(vis.get(k), bool):
                senses[k] = vis[k]
        out["senses"] = senses
        return out

    class Views:
        """Each player's view of each scene, worked out once per request or write (DECISIONS P3-D1). Make a
        new one after changing anything a view depends on."""
        def __init__(self, s, looks: Looks):
            self.s, self.looks = s, looks
            self.toks: dict[int, list] = {}
            self.memo: dict[tuple, tuple] = {}
            self.lits: dict[int, object] = {}
            self.scenes: dict[int, Scene | None] = {}
            self.keys: dict[tuple, str] = {}             # (scene, player): the view's cache key (T3.17)
            self.who: dict[tuple, list[int]] = {}

        def watchers(self, cid: int, sid: int) -> list[int]:
            """`watchers`, once per request: the GM's table asked for it once per token (T5.9)."""
            if (cid, sid) not in self.who:
                self.who[(cid, sid)] = watchers(self.s, cid, sid)
            return self.who[(cid, sid)]

        def scene(self, sid: int) -> Scene | None:
            if sid not in self.scenes:
                self.scenes[sid] = self.s.get(Scene, sid)
            return self.scenes[sid]

        def tokens(self, sid: int) -> list[dict]:
            if sid not in self.toks:
                self.toks[sid] = [base_token(self.s, t, self.looks) for t in
                                  self.s.scalars(select(Token).where(Token.scene_id == sid).order_by(Token.id))]
            return self.toks[sid]

        def full(self, sid: int, uid: int) -> tuple:
            if (sid, uid) not in self.memo:
                sc = self.scene(sid)
                if sc is None:
                    self.memo[(sid, uid)] = (PV.View(PV.Polygon(), "none"), PV.Polygon())
                else:
                    d = scene_dict(sc)
                    toks = self.tokens(sid) if d["vision"] == "dynamic" else []
                    view, own, self.keys[(sid, uid)] = PV.cached_view(d, toks, uid)    # kept between requests (T3.17)
                    self.memo[(sid, uid)] = (view, own)
            return self.memo[(sid, uid)]

        def get(self, sid: int, uid: int) -> PV.View:
            return self.full(sid, uid)[0]

        def prefetch(self, sid: int, uids: list[int]) -> None:
            """Work out several players' views of a scene at once, side by side (T5.9)."""
            todo = [u for u in uids if (sid, u) not in self.memo]
            sc = self.scene(sid)
            if len(todo) < 2 or sc is None:
                return
            d = scene_dict(sc)
            if d["vision"] != "dynamic":
                return
            for u, (view, own, key) in PV.cached_views(d, self.tokens(sid), todo).items():
                self.memo[(sid, u)], self.keys[(sid, u)] = (view, own), key

    def watchers(s, cid: int, sid: int) -> list[int]:
        """Players (and spectators) shown this scene."""
        return [u for u in player_ids(s, cid) if shown_scene_id(s, cid, u) == sid]

    def full_token(s, tok: Token, looks: Looks, views: "Views | None" = None) -> dict:
        """A token as GMs get it: `fogged` is true when no player shown its scene can see it."""
        out = base_token(s, tok, looks)
        if tok.kind != "pc":                        # players always see their party; fog hides the rest
            views = views or Views(s, looks)
            out["fogged"] = not any(views.get(tok.scene_id, u).token(out) for u in views.watchers(tok.campaign_id, tok.scene_id)) \
                if (views.scene(tok.scene_id) and views.scene(tok.scene_id).vision == "dynamic") else \
                not F.token_visible(views.scene(tok.scene_id).fog if views.scene(tok.scene_id) else None, tok.x, tok.y, tok.size)
        return out

    def known(s, sc: Scene, uid: int, view: PV.View):
        """What a player knows of a dynamic scene: what they see now and what they have explored."""
        row = s.get(Explored, (sc.id, uid))
        explored = PV.from_json(row.area if row else None)
        geom = view.geom if explored is None else PV.V.areal(PV.unary_union([view.geom, explored]))
        return geom, explored

    def doors_for(sc: Scene, geom) -> list[dict]:
        """The doors a player is told about: not secret, and in sight now (reviews V3, U11). A door they only
        remember isn't listed, so they can't watch it open and close from across the map."""
        if sc.vision != "dynamic":
            return []
        return [d for d in W.player_doors(W.normalize(sc.walls)) if PV.door_seen(geom, d)]

    def seen(full: dict, uid: int, views: "Views") -> dict | None:
        """A token as one player gets it, or None."""
        return project_token(full, False, uid, views.get(full["scene"], uid))

    def snapshot(s, cid: int, sid: int, looks: Looks, views: "Views | None" = None) -> dict:
        """For each player shown the scene: their view and the tokens they get, to compare after a change."""
        views = views or Views(s, looks)
        out = Snapshot()
        who = views.watchers(cid, sid)
        views.prefetch(sid, who)
        for u in who:
            v = views.get(sid, u)
            toks = frozenset(json.dumps(p, sort_keys=True) for t in views.tokens(sid)
                             for p in [project_token(t, False, u, v)] if p is not None)
            sc = views.scene(sid)
            vkey = views.keys.get((sid, u))
            with DOORS_LOCK:
                doors = DOORS.get(vkey) if vkey is not None else None
            if doors is None:
                doors = json.dumps(doors_for(sc, v.geom), sort_keys=True) if sc is not None else ""
                if vkey is not None:          # the key covers the walls' rev and the view's inputs (T5.9)
                    with DOORS_LOCK:
                        DOORS[vkey] = doors
                        while len(DOORS) > 512:
                            DOORS.pop(next(iter(DOORS)))
            out[u] = (v.sig, toks, doors)          # door flags count too (review V4)
            out.keys[u] = views.keys.get((sid, u))
        return out

    def scene_notices(s, cid: int, actor: int | None, sid: int, before: dict, looks: Looks,
                      views: "Views | None" = None) -> list:
        """A bare `table.changed` to each player whose view of the scene changed, and the explored areas
        brought up to date (DECISIONS P3-D3). `views`, if given, must be made after the change."""
        s.flush()
        views = views or Views(s, looks)
        after = snapshot(s, cid, sid, looks, views)
        evs = [as_dict(append(s, cid, actor, "table.changed", {}, f"u:{u}"))
               for u in sorted(set(before) | set(after)) if before.get(u) != after.get(u)]
        # a player whose view inputs didn't change saw nothing new (T3.17)
        same = {u for u in after.keys if after.keys[u] is not None and after.keys[u] == getattr(before, "keys", {}).get(u)}
        remember_explored(s, cid, sid, looks, views, skip=same)
        return evs

    DOORS: dict[str, str] = {}             # a view's doors, by the view's cache key
    DOORS_LOCK = threading.Lock()

    class Snapshot(dict):
        """Each player's view of a scene, to compare; `keys` are their view cache keys."""
        def __init__(self):
            super().__init__()
            self.keys: dict[int, str | None] = {}

    def remember_explored(s, cid: int, sid: int, looks: Looks, views: "Views | None" = None,
                          skip: set[int] = frozenset()) -> None:
        sc = s.get(Scene, sid)
        if sc is None or sc.vision != "dynamic":
            return
        views = views or Views(s, looks)
        for u in watchers(s, cid, sid):
            own = views.full(sid, u)[1]
            if own.is_empty:
                continue
            row = s.get(Explored, (sid, u))
            if u in skip and row is not None and row.area is not None:
                continue
            if row is None:
                row = Explored(scene_id=sid, user_id=u, area=None)
                s.add(row)
            new = PV.remember(row.area, own)
            if new is not row.area:
                row.area = new

    def token_events(s, cid: int, actor: int, tid: int, scene: int, before: dict | None, after: dict | None,
                     snap: dict | None = None, looks: "Looks | None" = None, views: "Views | None" = None) -> list:
        """The GM copy, and for players bare notices if what they could see changed. Players then fetch their
        own projected table, so nothing from a scene they aren't shown reaches them (review K1)."""
        evs = []
        if after is not None:
            evs.append(as_dict(append(s, cid, actor, "token.changed", {"token": after}, "gm")))
        else:
            evs.append(as_dict(append(s, cid, actor, "token.removed", {"id": tid, "scene": scene}, "gm")))
        if snap is not None:
            # the request's own Looks keeps its sheets: a fresh one derived every PC again (T5.9)
            return evs + scene_notices(s, cid, actor, scene, snap, looks or Looks(cid), views)
        viewers = {None, *(before or {}).get("controllers", []), *(after or {}).get("controllers", [])}
        if any((project_token(before, False, v) if before else None) != (project_token(after, False, v) if after else None)
               for v in viewers):
            evs.append(table_notice(s, cid, actor))
        return evs

    def snap_if_dynamic(s, cid: int, sid: int, looks: Looks, views: "Views | None" = None) -> dict | None:
        sc = s.get(Scene, sid)
        return snapshot(s, cid, sid, looks, views) if sc is not None and sc.vision == "dynamic" else None

    def table_notice(s, cid: int, actor: int | None) -> dict:
        return as_dict(append(s, cid, actor, "table.changed", {}, "players"))

    def character_changed(s, cid: int, actor: int, char_id: int, change) -> list:
        """Run `change()` on a character's sheet and tell the table about each of its tokens: the GM copy, and
        players' notices as for any token change (a blinded PC sees nothing under dynamic vision)."""
        looks = Looks(cid)
        toks = list(s.scalars(select(Token).where(Token.character_id == char_id)))
        before = {t.id: full_token(s, t, looks) for t in toks}
        snaps = {sid: snap_if_dynamic(s, cid, sid, looks) for sid in {t.scene_id for t in toks}}
        change()
        s.flush()
        evs = []
        for t in toks:
            after = full_token(s, t, looks)
            forget_timers(s, cid, t.id, set(before[t.id]["conditions"]) - set(after["conditions"]))   # review D3
            if after != before[t.id]:
                evs += token_events(s, cid, actor, t.id, t.scene_id, before[t.id], after, snaps[t.scene_id])
                snaps[t.scene_id] = snap_if_dynamic(s, cid, t.scene_id, looks)
        return evs

    app.state.character_changed = character_changed

    def check_place(sc: Scene, x: float, y: float, size: float, axes: set[str] = frozenset({"x", "y"})) -> None:
        for v, n, what in ((x, sc.cols, "x"), (y, sc.rows, "y")):
            if what not in axes:
                continue
            hi = max(0.0, n - size)
            if not math.isfinite(v) or v < -1e-6 or v > hi + 1e-6:
                raise HTTPException(422, f"{what} must be from 0 to {hi:g} on this map")

    def check_art(s, cid: int, h: str | None) -> None:
        if h is not None and s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h)) is None:
            raise HTTPException(422, "no such image in this campaign")

    def check_controllers(s, cid: int, ids: list[int]) -> list[int]:
        for u in ids:
            if membership(s, u, cid) is None:
                raise HTTPException(422, f"user {u} isn't in this campaign")
        return sorted(set(ids))

    def check_conditions(conds: list[str]) -> list[str]:
        bad = sorted(set(conds) - set(CONDITIONS))
        if bad:
            raise HTTPException(422, f"unknown conditions: {', '.join(bad)}")
        return sorted(set(conds))

    # --- initiative helpers ----------------------------------------------------------------------------
    def tracker_view(s, tr: Tracker, gm: bool, looks, uid: int | None = None, cid: int | None = None,
                     views: "Views | None" = None) -> dict:
        """GMs get everything. A player doesn't see entries for tokens they can't see or that are on a scene
        they aren't shown, the dex and tiebreak, or whose turn it is while such a combatant has it."""
        names = {e["id"]: e["name"] for e in tr.entries}

        def live(ef):                  # a timer whose condition was taken off by hand isn't shown (P3-D10)
            tok = s.get(Token, ef["token"])
            return tok is not None and ef["condition"] in conditions_of(s, tok)
        if gm:
            out = tr.to_dict()
            out.pop("marks", None)
            out["effects"] = [{**ef, "text": IN.describe(ef, names.get(ef["anchor"]))} for ef in tr.effects if live(ef)]
            return out
        scene = shown_scene_id(s, cid, uid) if cid is not None else None
        views = views or Views(s, looks)
        shown = []
        for e in tr.order():
            if e.get("lair") is not None:
                # a lair row (T6.45): "Lair" at 20, while its creature is in sight, and nothing of the creature
                tok = s.get(Token, e["lair"])
                if tok is None or tok.scene_id != scene or seen(base_token(s, tok, looks), uid, views) is None:
                    continue
                shown.append({"id": e["id"], "name": "Lair", "init": e.get("init"), "rolled": True, "pc": False,
                              "token": None, "death_rolled": False})
                continue
            if e.get("token") is not None:
                tok = s.get(Token, e["token"])
                if tok is None or tok.scene_id != scene or seen(base_token(s, tok, looks), uid, views) is None:
                    continue
            pc = e.get("token") is not None and tok is not None and tok.kind == "pc"
            # players see the party's numbers and everyone's place in the order, not monsters' rolls (N4)
            shown.append({"id": e["id"], "name": e["name"], "init": e.get("init") if pc else None,
                          "rolled": e.get("init") is not None, "pc": pc, "token": e.get("token"),
                          "death_rolled": pc and e.get("death_round") == tr.round,
                          "reacted": bool(e.get("reacted"))})          # everyone saw it used (T7.12)
            # surprise marks stay the GM's until the lost turn is announced, when the mark goes (review N3)
        cur = tr.cur if any(e["id"] == tr.cur for e in shown) else None
        shown_ids = {e["id"] for e in shown}
        effects = []
        for ef in tr.effects:
            tok = s.get(Token, ef["token"])
            if tok is None or tok.scene_id != scene or not live(ef) or \
                    seen(base_token(s, tok, looks), uid, views) is None:
                continue
            anchor = names.get(ef["anchor"]) if ef["anchor"] in shown_ids else None
            effects.append({"id": ef["id"], "token": ef["token"], "condition": ef["condition"],
                            "text": IN.describe(ef, anchor, gm=False)})
        return {"active": tr.active, "round": tr.round, "current": cur, "entries": shown, "effects": effects}

    def announce(view: dict, before: dict) -> dict:
        """The state, plus whose turn it now is when the turn or round moved (the log shows it)."""
        turn = next((e["name"] for e in view["entries"] if e["id"] == view["current"]), None)
        moved = (view["current"], view["round"]) != (before.get("current"), before.get("round"))
        return {"state": view, **({"turn": turn, "round": view["round"]} if view["active"] and moved and turn else {})}

    def player_ids(s, cid: int) -> list[int]:
        return sorted(s.scalars(select(Membership.user_id).where(Membership.campaign_id == cid,
                                                                 Membership.role.in_(("player", "spectator")))))

    def player_views(s, cid: int, tr: Tracker, looks) -> dict:
        views = Views(s, looks)
        return {u: tracker_view(s, tr, False, looks, u, cid, views) for u in player_ids(s, cid)}

    def initiative_events(s, cid: int, actor: int, before_players: dict, tr: Tracker, looks,
                          before_gm: dict | None = None) -> list:
        """The GM copy, and for each player whose view changed, their own copy (DECISIONS P2-D6)."""
        evs = [as_dict(append(s, cid, actor, "initiative.changed", announce(tr.to_dict(), before_gm or {}), "gm"))]
        for u, view in player_views(s, cid, tr, looks).items():
            before = before_players.get(u, {})
            if view != before:
                evs.append(as_dict(append(s, cid, actor, "initiative.changed", announce(view, before), f"u:{u}")))
        return evs

    def dex_mod(s, tok: Token, looks) -> int:
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            try:
                return derive(Sheet.model_validate(ch.sheet), looks.get())["mods"]["dex"]
            except Exception:
                return 0
        if tok.kind == "monster" and tok.monster:
            looks.get()
            e = app.state.packs.index.get("monster", tok.monster, campaign_id=tok.campaign_id) or \
                app.state.compendium.get("monster", tok.monster)
            dex = (e or {}).get("data", {}).get("dexterity")
            if isinstance(dex, int) and not isinstance(dex, bool):
                return (dex - 10) // 2
        return 0

    def skipped_notes(s, cid: int, actor: int, tr: Tracker) -> list:
        """A line for each surprised combatant whose first turn was passed over (T6.31), or who keeps it by
        raging first (Feral Instinct, T6.61)."""
        looks, out = Looks(cid), []
        for e in tr.take_skipped():
            if tr.find(e["id"]) is None:                  # not one removed in the same change
                continue
            tok = campaign_token(s, cid, e.get("token"))
            if e.get("rage"):
                why = ", ".join(surprise_rules(s, tok, looks)["rage"]) or "a feature"
                stop = [c for c in (conditions_of(s, tok) if tok else []) if c in INCAPACITATING]
                if stop:                                  # SRD 5.1: only "if you aren't incapacitated" (review Q5)
                    text = (f"{e['name']} is surprised and loses the first turn ({why} needs them not to be "
                            f"{' or '.join(stop)})")
                else:
                    text = (f"{e['name']} is surprised, but has {why}: entering a rage first lets them act normally "
                            "this turn; otherwise the turn is lost")
                    if no_rages_left(s, tok, looks):
                        text += " (no rages left, so only if already raging)"
            else:
                text = f"{e['name']} is surprised and loses the first turn"
            out.append(note(s, cid, actor, text, tok))
        return out

    def no_rages_left(s, tok: Token | None, looks) -> bool:
        try:
            sheet, d = looks.derived(s.get(Character, tok.character_id))
            most = next(r["max"] for r in d["class_resources"] if r["id"] == "rage")
            return most is not None and sheet.class_resources_used.get("rage", 0) >= most
        except Exception:                                 # no such resource, or a sheet that doesn't derive
            return False

    def surprise_rules(s, tok: Token | None, looks) -> dict:
        """What a PC's sheet says about surprise (T6.61): {"immune": [names], "rage": [names]}; empty for others."""
        if tok is None or tok.kind != "pc" or tok.character_id is None:
            return {"immune": [], "rage": []}
        try:
            return looks.derived(s.get(Character, tok.character_id))[1]["surprise"]
        except Exception:
            return {"immune": [], "rage": []}

    def mark_surprised(e: dict, rules: dict) -> bool:
        """Mark an entry surprised as its creature's rules allow; False for one that can't be surprised."""
        if rules["immune"]:
            e.pop("surprised", None)
            return False
        e["surprised"] = "rage" if rules["rage"] else True
        return True

    async def change_initiative(cid: int, user: User, gm: bool, fn) -> dict:
        """Run `fn(s, tracker)` inside one write, then announce the change."""
        looks = Looks(cid)

        def save(s):
            st = state(s, cid)
            tr = Tracker(st.initiative)
            uid = user.id
            before, before_gm = player_views(s, cid, tr, looks), tr.to_dict()
            extra = list(fn(s, tr) or [])
            extra += skipped_notes(s, cid, user.id, tr)
            extra += run_timers(s, cid, user.id, tr, looks)
            st.initiative = tr.to_dict()
            evs = extra + initiative_events(s, cid, user.id, before, tr, looks, before_gm)
            return tracker_view(s, tr, gm, looks, uid, cid), evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def defences(s, tok: Token, looks) -> tuple[DMG.Defences, list[str]]:
        """A token's damage defences (T3.11): a PC's from the sheet, a monster's from its stat block."""
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            try:
                sh, d = looks.derived(ch)                       # with what worn items resist (T7.2)
                return DMG.of_types(d["resistances"], sh.immunities, sh.vulnerabilities), []
            except Exception:
                return DMG.Defences(), []
        if tok.kind == "monster":
            return DMG.of_monster(monster_data(tok.campaign_id, tok.monster, looks))
        return DMG.Defences(), []

    def hurt(s, cid: int, actor: int, tok: Token, before: dict, amount: int, kind: str | None, magical: bool,
             multiplier: float | None, looks, crit: bool = False, ko: bool = False,
             parts: list[tuple[int, str | None, bool]] | None = None) -> tuple[dict, int, float, list[str], list]:
        """Inside a write: damage (or, negative, heal) a token with HP, after its defences. Temporary HP go
        first and healing stops at the maximum; a PC's HP live on its sheet, with its death saves (T3.15,
        P3-D12). Damage to a concentrating token asks for a CON save, or ends it at 0 HP (T3.16, P3-D13).
        `parts` are (amount, type, magical) for one hit of several types (review R18): each meets the defences by
        itself, and what's left is dealt together. Returns the token after, the amount and multiplier used, the GM's notes, and the events."""
        notes: list[str] = []
        mult: float = 1
        if amount > 0:
            d, notes = defences(s, tok, looks)
            if parts and multiplier is not None:                 # the GM's call is on the hit, so it's rounded once
                amount, mult = DMG.adjust(sum(n for n, _, _ in parts if n > 0), None, d, magical, multiplier)
            elif parts:
                amount = sum(DMG.adjust(n, k, d, m, multiplier)[0] for n, k, m in parts if n > 0)
            else:
                amount, mult = DMG.adjust(amount, kind, d, magical, multiplier)
        hp, temp = before["hp"], before["temp_hp"] or 0
        dealt = 0
        if amount >= 0:
            soak = min(temp, amount)
            dealt = amount - soak
            hp, temp = max(0, hp - dealt), temp - soak
        else:
            top = before["hp_max"] if before["hp_max"] is not None else hp - amount
            hp = min(top, hp - amount)
        snap = snap_if_dynamic(s, cid, tok.scene_id, looks)
        name, logs = before["name"], []
        spell = concentration_of(s, tok)
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            sheet = Sheet.model_validate(ch.sheet)
            ds, conds = sheet.death_saves.model_copy(), set(sheet.conditions)
            most = before["hp_max"] or 0
            if dealt > 0 and before["hp"] == 0 and not ds.dead:
                ds.stable = False
                if dealt >= most:                                     # massive damage
                    ds.dead = True
                else:
                    ds.failure = min(3, ds.failure + (2 if crit else 1))
                    ds.dead = ds.failure >= 3
            elif dealt > 0 and before["hp"] > 0 and hp == 0 and ko:
                ds = DeathSaves(stable=True)          # knocked out: unconscious and stable (T6.30)
                conds.add("unconscious")
                logs.append(f"{name} is knocked out (stable)")
            elif dealt > 0 and before["hp"] > 0 and hp == 0:
                ds = DeathSaves(dead=dealt - before["hp"] >= most)
                conds.add("unconscious")
                logs.append(f"{name} falls unconscious")
            elif amount < 0 and before["hp"] == 0 and hp > 0:
                ds = DeathSaves()                                     # healing clears the count (P3-D12)
                conds.discard("unconscious")
            if ds.dead and not sheet.death_saves.dead:
                logs.append(f"{name} is dead")
            forget_timers(s, cid, tok.id, set(sheet.conditions) - conds)
            ch.sheet = sheet.model_copy(update={"hp": HP(current=hp, temp=temp), "death_saves": ds,
                                                "conditions": sorted(conds)}).model_dump()
            ch.version += 1
        else:
            tok.hp, tok.temp_hp = hp, temp
            if dealt > 0 and before["hp"] > 0 and hp == 0 and before["hp_max"]:
                # a monster at 0 dies, unless the attacker knocked it out (T6.30)
                if ko and not immune(s, tok, "unconscious", looks):
                    set_conditions(s, cid, actor, tok, set(conditions_of(s, tok)) | {"unconscious"}, name)
                    logs.append(f"{name} is knocked out")
                else:
                    logs.append(f"{name} is dead")
        evs = []
        if spell and amount > 0:
            if hp == 0 or INCAPACITATING & set(conditions_of(s, tok)):
                set_concentration(s, tok, None)
                logs.append(f"{name} loses concentration on {spell}")
            else:
                _, evs = new_save(s, cid, actor, [tok], "con", max(10, amount // 2), f"{name}: concentration ({spell})",
                                  looks, link={"concentration": tok.id, "spell": spell},
                                  gm_only=tok.kind != "pc")      # nothing of a monster's concentration (D4)
        s.flush()
        after = full_token(s, tok, looks)
        return after, amount, mult, notes, [*(note(s, cid, actor, t, tok) for t in logs),
                                            *token_events(s, cid, actor, tok.id, tok.scene_id, before, after, snap),
                                            *evs]

    # --- conditions, death saves and concentration (T3.14-T3.16) ------------------------------------------
    def note(s, cid: int, actor: int, text: str, tok: Token | None) -> dict:
        """A line in the log: for everyone about a PC, for GMs about anything else."""
        return as_dict(append(s, cid, actor, "note", {"text": text}, "all" if tok is not None and tok.kind == "pc" else "gm"))

    def pc_sheet(s, tok: Token) -> "tuple[Character, Sheet] | None":
        if tok.kind != "pc" or tok.character_id is None:
            return None
        ch = s.get(Character, tok.character_id)
        if ch is None:
            return None
        try:
            return ch, Sheet.model_validate(ch.sheet)
        except Exception:               # a sheet that no longer validates falls back to the token (review D1)
            return None

    def put_sheet(ch: Character, sheet: Sheet, **update) -> None:
        ch.sheet = sheet.model_copy(update=update).model_dump()
        ch.version += 1

    def conditions_of(s, tok: Token) -> list[str]:
        got = pc_sheet(s, tok)
        return list(got[1].conditions) if got else list(tok.conditions or [])

    def concentration_of(s, tok: Token) -> str | None:
        got = pc_sheet(s, tok)
        return got[1].concentration if got else tok.concentration

    def set_concentration(s, tok: Token, spell: str | None) -> None:
        got = pc_sheet(s, tok)
        if got:
            put_sheet(*got, concentration=spell)
        else:
            tok.concentration = spell

    def forget_timers(s, cid: int, tid: int, gone: set[str], tr: Tracker | None = None) -> None:
        """A condition taken off drops its timers (P3-D10), so putting it back later doesn't revive them (review
        D3). `tr` is the tracker in hand, if the caller is changing it; otherwise the stored one changes."""
        if not gone:
            return
        drop_clock_timers(s, cid, lambda x: x.get("token") == tid and x.get("condition") in gone)
        forget_applications(s, cid, tid, gone)
        st = state(s, cid) if tr is None else None
        t = tr or Tracker(st.initiative)
        hit = [ef["id"] for ef in t.effects if ef["token"] == tid and ef["condition"] in gone]
        for fid in hit:
            t.drop_effect(fid)
        if st is not None and hit:
            st.initiative = t.to_dict()

    # --- timers on the in-game clock (T6.41) --------------------------------------------------------------
    # Stored per campaign as [{"id", "label", "ends" (the clock's minute count, P6-D12), "token"?, "condition"?, "tell"}]
    def clock_timers(s, cid: int) -> list[dict]:
        kv = s.get(KeyValue, f"timers:{cid}")
        try:
            got = json.loads(kv.value) if kv else []
        except ValueError:
            got = []
        return got if isinstance(got, list) else []

    def put_clock_timers(s, cid: int, ts: list[dict]) -> None:
        key = f"timers:{cid}"
        kv = s.get(KeyValue, key)
        value = json.dumps(sorted(ts, key=lambda x: (x["ends"], x["id"])))
        if kv is None:
            s.add(KeyValue(key=key, value=value))
        else:
            kv.value = value

    # Which timer put a condition on a token (review G3): {"<token>:<condition>": application id}. A condition
    # timer stores the id of the application it belongs to, or none if the condition was already on when it was
    # made; it takes the condition off only if its application is still the current one and no other live
    # timer shares it. Any change that takes the condition off or puts it on afresh ends the application.
    def applications(s, cid: int) -> dict:
        kv = s.get(KeyValue, f"timer-apps:{cid}")
        try:
            got = json.loads(kv.value) if kv else {}
        except ValueError:
            got = {}
        return got if isinstance(got, dict) else {}

    def put_applications(s, cid: int, apps: dict) -> None:
        key = f"timer-apps:{cid}"
        kv = s.get(KeyValue, key)
        if kv is None:
            if apps:
                s.add(KeyValue(key=key, value=json.dumps(apps)))
        else:
            kv.value = json.dumps(apps)

    def forget_applications(s, cid: int, tid: int, conds: set[str]) -> None:
        apps = applications(s, cid)
        keys = [f"{tid}:{c}" for c in conds if f"{tid}:{c}" in apps]
        if keys:
            put_applications(s, cid, {k: v for k, v in apps.items() if k not in keys})

    def drop_clock_timers(s, cid: int, which) -> None:
        ts = clock_timers(s, cid)
        keep = [x for x in ts if not which(x)]
        if len(keep) != len(ts):
            put_clock_timers(s, cid, keep)

    def clock_now(s, cid: int) -> int:
        """The in-game clock as a count of minutes, read inside the session."""
        from dmsuite.codex.calendar import clock_minutes
        return clock_minutes(s, cid, app.state.calendar_of(cid))

    def clock_tick(s, cid: int, actor: int) -> list:
        """After the clock moves: end the timers it has passed, taking their conditions off (T6.41)."""
        now = clock_now(s, cid)
        ts = clock_timers(s, cid)
        done = [x for x in ts if x["ends"] <= now]
        if not done:
            return []
        live = [x for x in ts if x["ends"] > now]
        put_clock_timers(s, cid, live)
        looks, evs = Looks(cid), []
        for x in sorted(done, key=lambda x: (x["ends"], x["id"])):
            if x.get("condition"):
                tok = campaign_token(s, cid, x.get("token"))
                mine = x.get("app") and applications(s, cid).get(f"{x.get('token')}:{x['condition']}") == x["app"]
                shared = any(y.get("app") == x.get("app") for y in live)       # a later timer extends it
                if tok is not None and mine and not shared and x["condition"] in conditions_of(s, tok):
                    evs += lift(s, cid, actor, tok, x["condition"], looks, "{name} is no longer {condition}")
                continue
            evs.append(as_dict(append(s, cid, actor, "timer.ended", {"id": x["id"], "label": x["label"]},
                                      "all" if x.get("tell") else "gm")))
        return evs

    app.state.clock_tick = clock_tick

    def set_conditions(s, cid: int, actor: int, tok: Token, conds: set[str], name: str,
                       tr: Tracker | None = None, was: set[str] | None = None) -> list:
        """Store a token's conditions; an incapacitating one ends its concentration, and one taken off drops its
        timers. Returns log events."""
        was = set(conditions_of(s, tok)) if was is None else was
        forget_timers(s, cid, tok.id, was - conds, tr)
        forget_applications(s, cid, tok.id, conds - was)       # put on afresh: no old timer owns it (review G3)
        got = pc_sheet(s, tok)
        if got:
            put_sheet(*got, conditions=sorted(conds))
        else:
            tok.conditions = sorted(conds)
        spell = concentration_of(s, tok)
        if spell and conds & INCAPACITATING:
            set_concentration(s, tok, None)
            return [note(s, cid, actor, f"{name} loses concentration on {spell}", tok)]
        return []

    def changing(s, cid: int, actor: int, tok: Token, looks, fn) -> list:
        """Run `fn()` (which returns events) on a token, then announce the change to the token."""
        before = full_token(s, tok, looks)
        snap = snap_if_dynamic(s, cid, tok.scene_id, looks)
        extra = list(fn(before["name"]) or [])
        s.flush()
        after = full_token(s, tok, looks)
        return extra + token_events(s, cid, actor, tok.id, tok.scene_id, before, after, snap)

    def campaign_token(s, cid: int, tid) -> Token | None:
        tok = s.get(Token, tid) if tid is not None else None
        return tok if tok is not None and tok.campaign_id == cid else None

    def lift(s, cid: int, actor: int, tok: Token, condition: str, looks, why: str, tr: Tracker | None = None) -> list:
        """Take a condition off a token, with a log line."""
        def fn(name):
            set_conditions(s, cid, actor, tok, set(conditions_of(s, tok)) - {condition}, name, tr)
            return [note(s, cid, actor, why.format(name=name, condition=condition), tok)]
        return changing(s, cid, actor, tok, looks, fn)

    def run_timers(s, cid: int, actor: int, tr: Tracker, looks) -> list:
        """After the turn moves: take off conditions whose timers ran out, ask for save-ends saves that are
        due, and tell the GM about timers dropped with a combatant or the fight (P3-D10, P3-D11). A monster
        whose turn starts rolls to recharge its spent actions and gets its legendary actions back (T6.28)."""
        evs = monster_turns(s, cid, actor, tr, looks)
        for ef in list(tr.effects):                   # a condition taken off by hand drops its timer
            tok = campaign_token(s, cid, ef["token"])
            if tok is None or ef["condition"] not in conditions_of(s, tok):
                tr.drop_effect(ef["id"])
        expired, due = tr.tick()
        for ef in expired:
            tok = campaign_token(s, cid, ef["token"])
            if tok is not None and ef["condition"] in conditions_of(s, tok):
                evs += lift(s, cid, actor, tok, ef["condition"], looks, "{name} is no longer {condition}", tr)
        saves = (state(s, cid).saves or [])
        for ef in due:
            tok = campaign_token(s, cid, ef["token"])
            if tok is None:
                continue
            waiting = any((sv.get("link") or {}).get("effect") == ef["id"] and sv["entries"][0]["roll"] is None
                          for sv in saves)
            if not waiting:
                name = full_token(s, tok, looks)["name"]
                _, more = new_save(s, cid, actor, [tok], ef["ability"], ef["dc"],
                                   f"{name}: {ef['condition']} (save ends)", looks, link={"effect": ef["id"]}, tr=tr)
                evs += more
        for ef in tr.take_dropped():
            tok = campaign_token(s, cid, ef["token"])
            if tok is not None and ef["condition"] in conditions_of(s, tok):
                name = full_token(s, tok, looks)["name"]
                evs.append(note(s, cid, actor, f"the timer on {name}'s {ef['condition']} condition was dropped; "
                                               "the condition stays", None))
        return evs

    def monster_turns(s, cid: int, actor: int, tr: Tracker, looks) -> list:
        """The start of each monster's turn in the boundaries not yet ticked: recharge rolls and a full legendary
        pool, with a line in the GM's log for each."""
        evs = []
        for kind, eid, _ in list(tr.fired):
            e = tr.find(eid) if kind == "start" else None
            if e is not None and e.get("lair") is not None:
                evs.append(lair_turn(s, cid, actor, e, tr, looks))
                continue
            tok = campaign_token(s, cid, e.get("token")) if e else None
            if tok is None or tok.kind != "monster" or not tok.monster_state:
                continue
            f = MO.features(monster_data(cid, tok.monster, looks))
            new, lines = MO.turn_start(tok.monster_state, f, lambda x: roll_dice(x).total)
            if new == (tok.monster_state or {}) and not lines:
                continue

            def fn(name, tok=tok, new=new, lines=lines):
                tok.monster_state = new
                return [note(s, cid, actor, f"{name}: {line}", tok) for line in lines]
            evs += changing(s, cid, actor, tok, looks, fn)
        return evs

    # --- lair actions (T6.45) -----------------------------------------------------------------------------
    def lair_features(s, cid: int, tok: Token | None, looks) -> dict:
        return MO.features(monster_data(cid, tok.monster, looks)) if tok is not None and tok.monster else {"lair": []}

    def lair_turn(s, cid: int, actor: int, e: dict, tr: Tracker, looks) -> dict:
        """The GM's reminder when the turn comes to a lair: its actions, the rule, and last round's pick."""
        tok = campaign_token(s, cid, e["lair"])
        f = lair_features(s, cid, tok, looks)
        names = [MO.lair_name(f, i + 1) for i in range(len(f["lair"]))]
        text = f"{e['name']}: lair actions on initiative 20" + (f" ({', '.join(names)})" if names else "") + \
            ". The same one can't be used two rounds running"
        last = ((tok.monster_state or {}).get("lair") or {}) if tok is not None else {}
        if last.get("round") == tr.round - 1 and 1 <= int(last.get("n") or 0) <= len(names):
            text += f"; last round: {names[last['n'] - 1]}"
        return note(s, cid, actor, text + ".", None)

    def seats(tr: Tracker) -> int:
        """The entries the combatant cap counts: everything but lairs (review H3)."""
        return sum(1 for e in tr.entries if e.get("lair") is None)

    def add_lair(s, cid: int, tr: Tracker, tok: Token, looks, by_hand: bool = False) -> dict | None:
        """A lair entry at 20 for a creature (T6.45): one for each kind of creature whose data has lair actions,
        or, by hand, one for any monster or NPC token. Returns the entry, or None when there's one already."""
        if any(e.get("lair") == tok.id for e in tr.entries):
            return None
        if not by_hand and (tok.kind != "monster" or not lair_features(s, cid, tok, looks)["lair"] or
                            any(e.get("lair") is not None and e.get("kind") == tok.monster for e in tr.entries)):
            return None
        if by_hand and len(tr.entries) >= MAX_COMBATANTS:    # an automatic lair doesn't take a seat (review H3)
            raise HTTPException(422, f"at most {MAX_COMBATANTS} combatants")
        name = full_token(s, tok, looks)["name"]
        return tr.add({"name": f"Lair ({name})"[:90], "lair": tok.id, "kind": tok.monster, "init": LAIR_COUNT, "dex": 0})

    def settle(s, cid: int, actor: int, sv: dict, looks, tr: Tracker | None = None) -> list:
        """What a linked one-token save does once rolled (P3-D11): a success ends a save-ends condition, a
        failure ends concentration. `tr` is the tracker in hand, if the caller is changing it."""
        link = sv.get("link") or {}
        e = sv["entries"][0]
        if not link or e["roll"] is None or sv.get("settled"):
            return []
        sv["settled"] = True
        tok = campaign_token(s, cid, e["token"])
        if tok is None:
            return []
        evs = []
        if "effect" in link and e["success"]:
            own = tr is None
            st = state(s, cid)
            tr = tr or Tracker(st.initiative)
            p_before, g_before = (player_views(s, cid, tr, looks), tr.to_dict()) if own else (None, None)
            ef = tr.drop_effect(link["effect"])
            if ef is not None and ef["condition"] in conditions_of(s, tok):
                evs += lift(s, cid, actor, tok, ef["condition"], looks, "{name} saves and is no longer {condition}", tr)
            if own:
                st.initiative = tr.to_dict()
                evs += initiative_events(s, cid, actor, p_before, tr, looks, g_before)
        if "concentration" in link and not e["success"] and concentration_of(s, tok) == link.get("spell"):
            def fn(name):
                set_concentration(s, tok, None)
                return [note(s, cid, actor, f"{name} loses concentration on {link['spell']}", tok)]
            evs += changing(s, cid, actor, tok, looks, fn)
        return evs

    def templates_for(sc: Scene, tokens: list[dict], uid: int | None, view: "PV.View | None") -> list[dict]:
        """A scene's templates with their outlines and the tokens they catch (T3.12, P3-D8). `tokens` are the
        ones the viewer gets, so a player's hits name only tokens they see. A player (`uid`) is shown their
        own templates and those reaching ground they know of."""
        block = W.blocking(W.normalize(sc.walls), "move")
        out = []
        for t in sc.templates or []:
            if uid is not None and t.get("by") != uid and view is not None and view.geom is not None \
                    and not TP.polygon(t).intersects(view.geom):
                continue
            out.append({**t, "outline": TP.outline(t), "hits": TP.caught(t, tokens, block)})
        return out

    def token_of(s, cid: int, tid: int) -> Token:
        tok = s.get(Token, tid)
        if tok is None or tok.campaign_id != cid:
            raise HTTPException(404, "no such token")
        return tok

    def visible_here(s, tok: Token, full: dict, uid: int, views: "Views | None" = None) -> None:
        """For players: a token that's hidden, on the GM layer or on a scene they aren't shown answers like a
        missing one, so status codes don't tell them apart (review K2)."""
        if shown_scene_id(s, tok.campaign_id, uid) != tok.scene_id or \
                seen(full, uid, views or Views(s, Looks(tok.campaign_id))) is None:
            raise HTTPException(404, "no such token")

    def target_of(s, cid: int, uid: int, gm: bool, tid: int) -> dict | None:
        """A roll card's target token, if the roller may see it (T3.10): its id, name and AC."""
        tok = s.get(Token, tid)
        if tok is None or tok.campaign_id != cid:
            return None
        looks = Looks(cid)
        full = full_token(s, tok, looks)
        if not gm:
            try:
                visible_here(s, tok, full, uid)
            except HTTPException:
                return None
        ac = full.get("ac")
        return {"id": tok.id, "name": full["name"], "ac": ac if isinstance(ac, int) and not isinstance(ac, bool) else None}

    def target_seers(s, cid: int, tid: int) -> tuple[list[int], set[int]]:
        """The campaign's players and spectators, and those of them who can see token `tid`. One set of views
        serves them all (review C3)."""
        everyone = player_ids(s, cid)
        tok = s.get(Token, tid)
        if tok is None or tok.campaign_id != cid:
            return everyone, set()
        looks = Looks(cid)
        views = Views(s, looks)
        full = full_token(s, tok, looks, views)
        return everyone, {u for u in everyone if shown_scene_id(s, cid, u) == tok.scene_id
                          and project_token(full, False, u, views.get(tok.scene_id, u)) is not None}

    def seen_tokens(s, cid: int, uid: int, views: "Views | None" = None) -> dict[int, dict]:
        """The tokens player `uid` sees now, as they get them, by id: all on their scene, worked out once."""
        sid = shown_scene_id(s, cid, uid)
        if sid is None:
            return {}
        views = views or Views(s, Looks(cid))
        view = views.get(sid, uid)
        return {p["id"]: p for t in views.tokens(sid) for p in [project_token(t, False, uid, view)] if p}

    def attack_context(s, cid: int, uid: int, gm: bool, tid: int, fid) -> dict:
        """What an attack on token `tid` needs from the table (T6.29): the target's conditions, the attacker's
        token (`fid`, or a player's one token on the target's scene), and whether it's within 5 ft of the target,
        edge to edge under the campaign's diagonal rule (None when it can't be told). Raises ValueError for an
        attacker the roller may not use."""
        target = s.get(Token, tid)
        looks = Looks(cid)
        tfull = full_token(s, target, looks)
        att = None
        if fid is not None:
            if not isinstance(fid, int) or isinstance(fid, bool):
                raise ValueError("a card's from is the attacking token's id")
            att = s.get(Token, fid)
            if att is None or att.campaign_id != cid:
                raise ValueError("no such token to attack from")
            if not gm:
                afull = full_token(s, att, looks)
                try:
                    visible_here(s, att, afull, uid)
                except HTTPException:
                    raise ValueError("no such token to attack from") from None
                if uid not in afull["controllers"]:
                    raise ValueError("you attack from a token you control")
        elif not gm:
            mine = [t for t in s.scalars(select(Token).where(Token.scene_id == target.scene_id, Token.kind == "pc"))
                    if uid in base_token(s, t, looks)["controllers"]]
            att = mine[0] if len(mine) == 1 else None
        near = None
        if att is not None and att.scene_id == target.scene_id and att.id != target.id:
            rule = "alternating" if meta(cid).get("diagonals") == "alternating" else "five"
            near = edge_feet((att.x, att.y, att.size), (target.x, target.y, target.size), rule) <= 5
        attacker = None                       # its own conditions count on the roll too (review N4, N5)
        if att is not None:
            afull = base_token(s, att, looks)
            ex = 0
            if att.kind == "pc" and att.character_id is not None:
                ch = s.get(Character, att.character_id)
                if ch is not None:
                    try:
                        ex = Sheet.model_validate(ch.sheet).exhaustion
                    except Exception:
                        ex = 0
            elif att.kind == "monster":
                ex = int((att.monster_state or {}).get("exhaustion") or 0)
            attacker = {"conditions": list(afull.get("conditions") or []), "exhaustion": ex}
        return {"conditions": list(tfull.get("conditions") or []), "near": near,
                "from": att.id if att is not None else None, "attacker": attacker}

    def is_monster(s, cid: int, tid: int) -> bool:
        tok = s.get(Token, tid)
        return tok is not None and tok.campaign_id == cid and tok.kind == "monster"

    app.state.is_monster = is_monster
    app.state.attack_context = attack_context
    app.state.target_of = target_of
    app.state.target_seers = target_seers

    # --- assets -----------------------------------------------------------------------------------------
    @r.get("/assets/{h}")
    def asset(cid: int, h: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ANY)
        with db.session() as s:
            a = s.scalar(select(Asset).where(Asset.campaign_id == cid, Asset.hash == h))
            allowed = a is not None
            if allowed and m.role not in GM:
                sid = shown_scene_id(s, cid, user.id)
                sc = s.get(Scene, sid) if sid is not None else None
                views = Views(s, Looks(cid))
                allowed = sc is not None and (sc.asset == h or any(       # fog counts too (review F6)
                    seen(t, user.id, views) is not None for t in views.tokens(sc.id) if t["art"] == h))
        p = store.path(h) if allowed else None
        if p is None:
            raise HTTPException(404, "no such image")
        return FileResponse(p, media_type=a.mime, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    @r.post("/assets")
    async def upload(cid: int, request: Request, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_IMAGE_BYTES:
                raise HTTPException(413, f"images are limited to {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
        try:
            async with DECODE:
                image = await asyncio.to_thread(clean_image, bytes(body))
        except SceneFileError as e:
            raise HTTPException(422, str(e))
        h = await asyncio.to_thread(store.put, image)
        await db.write(lambda s: remember_asset(s, cid, h, image))
        return {"hash": h, "mime": image.mime, "width": image.width, "height": image.height}

    # --- scenes -------------------------------------------------------------------------------------
    @r.get("/map-library")
    def library(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        paths = map_library(folder(cid))
        with db.session() as s:
            imported = set(s.scalars(select(Scene.source).where(Scene.campaign_id == cid)))
        return [{"path": p, "imported": p in imported} for p in paths]

    @r.get("/scenes")
    def scenes(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        with db.session() as s:
            return [scene_for_gm(sc) for sc in s.scalars(select(Scene).where(Scene.campaign_id == cid).order_by(Scene.id))]

    @r.post("/scenes")
    async def import_scene(cid: int, body: ImportBody, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        try:
            p = resolve_source(folder(cid), body.source)
        except FileNotFoundError:
            raise HTTPException(404, "no such map file under maps/")
        suffix = p.suffix.lower()
        if suffix not in (".dd2vtt", ".uvtt", ".png", ".jpg", ".jpeg", ".webp"):
            raise HTTPException(422, "import a .dd2vtt, .uvtt, PNG, JPEG or WebP file")
        limit = MAX_UVTT_BYTES if suffix in UVTT else MAX_IMAGE_BYTES
        if p.stat().st_size > limit:
            raise HTTPException(422, "the file is too large")
        if suffix not in UVTT and body.grid is None:
            raise HTTPException(422, "an image needs its grid size in pixels")
        try:
            async with DECODE:
                data = await asyncio.to_thread(p.read_bytes)
                sf = await asyncio.to_thread(read_dd2vtt, data) if suffix in UVTT else \
                    await asyncio.to_thread(read_image_scene, data, body.grid)
        except SceneFileError as e:
            raise HTTPException(422, str(e))
        except OSError:
            raise HTTPException(404, "can't read that map file")
        h = await asyncio.to_thread(store.put, sf.image)
        name = (body.name or "").strip() or scene_name(body.source)

        def save(s):
            remember_asset(s, cid, h, sf.image)
            sc = Scene(campaign_id=cid, name=name, asset=h, width=sf.width, height=sf.height, grid=sf.grid,
                       cols=sf.cols, rows=sf.rows, source=body.source, walls=W.normalize(sf.walls),   # parsed once (T3.17)
                       drawings=[], fog={})
            s.add(sc)
            s.flush()
            ev = as_dict(append(s, cid, user.id, "scene.imported", {"scene": sc.id, "name": name}, "gm"))
            return scene_for_gm(sc), ev
        out, ev = await db.write(save)
        await emit(cid, [ev])
        return out

    def sniff(head: bytes) -> str | None:
        """What an uploaded map is, from its first bytes: "image" or "uvtt" (T6.37)."""
        if head.startswith(b"\x89PNG") or head.startswith(b"\xff\xd8\xff") or (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            return "image"
        if head.lstrip()[:1] == b"{":
            return "uvtt"
        return None

    @r.post("/scenes/upload")
    async def upload_scene(cid: int, request: Request, name: str | None = Query(None, max_length=80),
                           grid: int | None = Query(None), user: User = Depends(current_user)):
        """A map sent from the browser (T6.37): a PNG, JPEG or WebP picture with its grid in pixels, or a
        .dd2vtt or .uvtt file with its own. It becomes a scene, as an import from maps/ does."""
        require_role(app, user, cid, GM)
        try:
            declared = int(request.headers.get("content-length") or 0)
        except ValueError:
            declared = 0
        if declared > MAX_UVTT_BYTES:                  # refused before a byte is read (review G13)
            raise HTTPException(413, f"map files are limited to {MAX_UVTT_BYTES // (1024 * 1024)} MB, "
                                     f"and pictures to {MAX_IMAGE_BYTES // (1024 * 1024)} MB")
        body, kind = bytearray(), None
        async for chunk in request.stream():
            body += chunk
            if kind is None and len(body) >= 12:
                kind = sniff(bytes(body[:64]))
                if kind is None:
                    raise HTTPException(422, "upload a PNG, JPEG, WebP, .dd2vtt or .uvtt file")
            limit = MAX_IMAGE_BYTES if kind == "image" else MAX_UVTT_BYTES
            if len(body) > limit:
                raise HTTPException(413, f"{'images' if kind == 'image' else 'map files'} are limited to "
                                         f"{limit // (1024 * 1024)} MB")
        kind = kind or sniff(bytes(body[:64]))
        if kind is None:
            raise HTTPException(422, "upload a PNG, JPEG, WebP, .dd2vtt or .uvtt file")
        if kind == "image" and grid is None:
            raise HTTPException(422, "a picture needs its grid size in pixels")
        try:
            async with DECODE:
                sf = await asyncio.to_thread(read_dd2vtt, bytes(body)) if kind == "uvtt" else \
                    await asyncio.to_thread(read_image_scene, bytes(body), grid)
        except SceneFileError as e:
            raise HTTPException(422, str(e))
        h = await asyncio.to_thread(store.put, sf.image)
        title = (name or "").strip() or "Uploaded map"

        def save(s):
            remember_asset(s, cid, h, sf.image)
            sc = Scene(campaign_id=cid, name=title, asset=h, width=sf.width, height=sf.height, grid=sf.grid,
                       cols=sf.cols, rows=sf.rows, source="upload", walls=W.normalize(sf.walls), drawings=[], fog={})
            s.add(sc)
            s.flush()
            ev = as_dict(append(s, cid, user.id, "scene.imported", {"scene": sc.id, "name": title}, "gm"))
            return scene_for_gm(sc), ev
        out, ev = await db.write(save)
        await emit(cid, [ev])
        return out

    @r.get("/scenes/{sid}/export.dd2vtt")
    async def export_scene(cid: int, sid: int, user: User = Depends(current_user)):
        """The scene as Universal VTT, GM only (T5.3, DECISIONS P5-D2)."""
        require_role(app, user, cid, GM)
        with db.session() as s:
            sc = scene_of(s, cid, sid)
            asset, name = sc.asset, sc.name
            # the file's squares start at the picture's corner and are whole pixels (T6.38)
            grid = max(GR.MIN_GRID, round(sc.grid))
            walls = GR.walls(W.normalize(sc.walls), GR.Frame(sc.grid, sc.offset_x or 0, sc.offset_y or 0),
                             GR.Frame(grid))
        p = store.path(asset)
        if p is None:
            raise HTTPException(404, "the scene's image is missing")
        async with DECODE:
            d = await asyncio.to_thread(lambda: json.dumps(export_uvtt(p.read_bytes(), grid, walls)))
        safe = "".join(ch if (ch.isascii() and ch.isalnum()) or ch in " -_" else "_" for ch in name).strip() or "scene"
        return Response(d, media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{safe}.dd2vtt"'})

    @r.patch("/scenes/{sid}")
    async def edit_scene(cid: int, sid: int, body: SceneEdit, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        fields = body.model_dump(exclude_unset=True)
        if not fields or any(v is None for v in fields.values()):
            raise HTTPException(422, "nothing to change")
        if "name" in fields and not fields["name"].strip():
            raise HTTPException(422, "a scene needs a name")
        looks = Looks(cid)
        framing = {"grid", "offset_x", "offset_y"} & set(fields)

        def save(s):
            sc = scene_of(s, cid, sid)
            snap = snapshot(s, cid, sid, looks)
            if "name" in fields:
                sc.name = fields["name"].strip()
            for k in ("light", "vision", "show_grid"):
                if k in fields:
                    setattr(sc, k, fields[k])
            moved = []
            if framing:
                moved = regrid(s, sc, GR.Frame(fields.get("grid", sc.grid), fields.get("offset_x", sc.offset_x or 0),
                                               fields.get("offset_y", sc.offset_y or 0)))
            names = [full_token(s, t, looks)["name"] for t in moved]
            evs = []
            if names:                                                   # the GMs only: a hidden token stays hidden
                evs.append(as_dict(append(s, cid, user.id, "note", {"text": (
                    f"The new grid left {len(names)} token{'s' if len(names) > 1 else ''} off the map, moved onto "
                    f"the map's nearest squares: {', '.join(names)}")}, "gm")))
            if set(fields) & {"light", "vision", "show_grid"} or framing:
                evs = [as_dict(append(s, cid, user.id, "scene.settings", {"scene": sid, "light": sc.light,
                                                                          "vision": sc.vision}, "gm"))]
                if set(fields) & {"show_grid"} or framing:
                    evs.append(table_notice(s, cid, user.id))          # every player draws the new grid
                evs += scene_notices(s, cid, user.id, sid, snap, looks)
            return {**scene_for_gm(sc), "moved": names}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def regrid(s, sc: Scene, new: "GR.Frame") -> list[Token]:
        """Move the scene to a new grid frame (T6.38): what's drawn on the picture stays over the same pixels.
        Tokens keep their squares, but one the new frame leaves off the map moves onto its nearest square
        inside (review G4). Returns the tokens moved."""
        why = GR.check(*new)
        if why:
            raise HTTPException(422, why)
        old = GR.Frame(sc.grid, sc.offset_x or 0, sc.offset_y or 0)
        if old == new:
            return []
        sc.walls = W.bump(GR.walls(W.normalize(sc.walls), old, new))
        sc.drawings = GR.drawings(list(sc.drawings or []), old, new)
        fog = dict(sc.fog or {})
        if fog.get("revealed"):
            sc.fog = {**fog, "revealed": GR.geometry(fog["revealed"], old, new), "rev": secrets.token_hex(16)}
        for row in s.scalars(select(Explored).where(Explored.scene_id == sc.id)):
            row.area = GR.geometry(row.area, old, new)
        sc.grid, sc.offset_x, sc.offset_y = new
        sc.cols, sc.rows = GR.size_in_squares(sc.width, sc.height, new)
        moved = []
        for tok in s.scalars(select(Token).where(Token.scene_id == sc.id).order_by(Token.id)):
            x = min(max(tok.x, 0.0), max(0.0, sc.cols - tok.size))
            y = min(max(tok.y, 0.0), max(0.0, sc.rows - tok.size))
            x, y = (float(math.floor(v)) if v != t else v for v, t in ((x, tok.x), (y, tok.y)))
            if (x, y) != (tok.x, tok.y):
                tok.x, tok.y = x, y
                moved.append(tok)
        return moved

    @r.delete("/scenes/{sid}/explored")
    async def forget_explored(cid: int, sid: int, user: int | None = None, me: User = Depends(current_user)):
        """Clear what players have explored of a scene: one player's, or everyone's."""
        require_role(app, me, cid, GM)
        looks = Looks(cid)

        def save(s):
            scene_of(s, cid, sid)
            snap = snapshot(s, cid, sid, looks)
            q = select(Explored).where(Explored.scene_id == sid)
            if user is not None:
                q = q.where(Explored.user_id == user)
            for row in s.scalars(q):
                s.delete(row)
            s.flush()
            # nothing in the snapshot covers the memory, so tell everyone shown the scene
            evs = [as_dict(append(s, cid, me.id, "table.changed", {}, f"u:{u}")) for u in watchers(s, cid, sid)
                   if user is None or u == user]
            remember_explored(s, cid, sid, looks)
            return evs
        await emit(cid, await db.write(save))
        return {"ok": True}

    @r.delete("/scenes/{sid}")
    async def delete_scene(cid: int, sid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def remove(s):
            sc = scene_of(s, cid, sid)
            st = state(s, cid)
            events = []
            if st.scene_id == sid:
                st.scene_id = None
                events.append(as_dict(append(s, cid, user.id, "scene.changed", {"scene": None}, "all")))
            moved = [u for u, v in (st.overrides or {}).items() if v == sid]
            if moved:
                st.overrides = {u: v for u, v in st.overrides.items() if v != sid}
                for u in moved:
                    events.append(as_dict(append(s, cid, user.id, "scene.changed",
                                                 {"scene": st.scene_id, "user": int(u)}, f"gm+{u}")))
            gone = set(s.scalars(select(Token.id).where(Token.scene_id == sid)))
            tr = Tracker(st.initiative)
            forget_hp_changes(s, cid, gone)
            if gone and any(e.get("token") in gone or e.get("lair") in gone for e in tr.entries):   # (N9, T6.45)
                looks = Looks(cid)
                before, before_gm = player_views(s, cid, tr, looks), tr.to_dict()
                for e in [e for e in tr.order() if e.get("token") in gone or e.get("lair") in gone]:
                    tr.remove(e["id"])
                events += skipped_notes(s, cid, user.id, tr)               # review N8
                s.delete(sc)
                s.flush()
                events += run_timers(s, cid, user.id, tr, looks)          # review D2
                st.initiative = tr.to_dict()
                return events + initiative_events(s, cid, user.id, before, tr, looks, before_gm)
            s.delete(sc)
            return events
        events = await db.write(remove)
        await emit(cid, events)
        return {"ok": True}

    # --- what each viewer is shown --------------------------------------------------------------------
    @r.post("/table/activate")
    async def activate(cid: int, body: Activate, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            if body.scene is not None:
                scene_of(s, cid, body.scene)
            st = state(s, cid)
            if body.user is None:
                if body.scene is None and st.scene_id is None:
                    return None
                st.scene_id = body.scene
                # players with a scene of their own see no change; the log says so for them (review S12)
                kept = sorted(int(u) for u in (st.overrides or {}))
                return as_dict(append(s, cid, user.id, "scene.changed",
                                      {"scene": body.scene, "unchanged_for": kept}, "all"))
            m = membership(s, body.user, cid)
            if m is None:
                raise HTTPException(404, "no such member")
            ov = dict(st.overrides or {})
            if body.scene is None:
                ov.pop(str(body.user), None)
            else:
                ov[str(body.user)] = body.scene
            st.overrides = ov
            shown = ov.get(str(body.user), st.scene_id)
            return as_dict(append(s, cid, user.id, "scene.changed", {"scene": shown, "user": body.user},
                                  f"gm+{body.user}"))
        ev = await db.write(save)
        if ev:
            await emit(cid, [ev])
        return {"ok": True}

    @r.get("/table")
    def table(cid: int, scene: int | None = None, as_: int | None = Query(None, alias="as"),
              user: User = Depends(current_user)):
        """What this viewer sees. A GM may ask with `as=<user id>` to see exactly what that player gets
        (TASKS T3.7)."""
        m = require_role(app, user, cid, ANY)
        gm = m.role in GM
        uid = user.id
        if as_ is not None:
            if not gm:
                raise HTTPException(403, "only GMs can view the table as someone else")
            with db.session() as s:
                who = membership(s, as_, cid)
            if who is None or who.role in GM:
                raise HTTPException(404, "no such player")
            gm, uid = False, as_
        diagonals = "alternating" if meta(cid).get("diagonals") == "alternating" else "five"
        looks = Looks(cid)
        with db.session() as s:
            st = s.get(TableState, cid)
            if gm:
                sid = scene if scene is not None else (st.scene_id if st else None)
                sc = scene_of(s, cid, sid) if sid is not None else None
                out = {"scene": scene_for_gm(sc) if sc else None, "active": st.scene_id if st else None,
                       "overrides": dict(st.overrides or {}) if st else {}}
            else:
                sid = shown_scene_id(s, cid, uid)
                sc = s.get(Scene, sid) if sid is not None else None
                sc = sc if sc is not None and sc.campaign_id == cid else None
                out = {"scene": scene_for_player(sc) if sc else None}
                if as_ is not None:
                    out["as"] = as_
            tokens, drawings = [], []
            known_view = None
            views = Views(s, looks)
            out["initiative"] = tracker_view(s, Tracker(st.initiative if st else None), gm, looks, uid, cid, views)
            if sc is not None:
                if gm:
                    if sc.vision == "dynamic":
                        views.prefetch(sc.id, views.watchers(cid, sc.id))
                    tokens = [full_token(s, tok, looks, views) for tok in
                              s.scalars(select(Token).where(Token.scene_id == sc.id).order_by(Token.id))]
                    drawings = list(sc.drawings or [])
                    fog = sc.fog or {}
                    out["fog"] = {"enabled": bool(fog.get("enabled")), "revealed": fog.get("revealed")}
                else:
                    view = views.get(sc.id, uid)
                    tokens = [p for t in views.tokens(sc.id) for p in [project_token(t, False, uid, view)] if p]
                    known_view = view
                    if sc.vision == "dynamic":
                        geom, explored = known(s, sc, uid, view)
                        known_view = PV.View(geom)
                        out["vision"] = {"visible": PV.wire_of(view.geom), "explored": PV.wire_of(explored)}
                        out["doors"] = doors_for(sc, view.geom)     # only doors in sight now (review U11)
                        # the client's fog shows what the player knows: what they see and what they've seen
                        out["fog"] = {"enabled": True, "revealed": PV.wire_of(known_view.geom)}
                    else:
                        fog = sc.fog or {}
                        out["fog"] = {"enabled": bool(fog.get("enabled")), "revealed": fog.get("revealed")}
                    # the part of each table drawing the player knows of (review F3)
                    drawings = [{**d, "points": lit} for d in (sc.drawings or []) if d.get("layer") == "token"
                                for lit in [[pt for pt in d.get("points", []) if known_view.point(pt[0], pt[1])]] if lit]
            mine = None if gm else {t["id"]: t for t in tokens}
            out["saves"] = [v for sv in ((st.saves if st else None) or [])
                            for v in [save_view(s, cid, sv, None if gm else uid, mine)] if v is not None]
            out["templates"] = templates_for(sc, tokens, None if gm else uid, known_view if not gm else None) \
                if sc is not None else []
            # plain JSON: FastAPI's encoder walked every point of every wall on each refetch (T5.9)
            return JSONResponse({**out, "tokens": tokens, "drawings": drawings, "diagonals": diagonals})

    # --- tokens ---------------------------------------------------------------------------------------
    @r.post("/tokens")
    async def add_token(cid: int, body: NewToken, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if body.kind not in KINDS:
            raise HTTPException(422, f"kind is one of {', '.join(KINDS)}")
        if body.color is not None and not COLOR.match(body.color):
            raise HTTPException(422, "colours are #rrggbb")
        if body.size is not None and body.size not in SIZES_OK:
            raise HTTPException(422, "size is 0.5, 1, 2, 3 or 4 squares")
        looks = Looks(cid)
        data = None
        if body.kind == "monster":
            if not body.monster:
                raise HTTPException(422, "name the monster")
            looks.get()
            e = app.state.packs.index.get("monster", body.monster, campaign_id=cid) or \
                app.state.compendium.get("monster", body.monster)
            if e is None:
                raise HTTPException(404, "no such monster")
            data = e["data"]
        elif body.kind == "pc" and body.character is None:
            raise HTTPException(422, "a PC token needs its character")
        elif body.kind in ("npc", "marker") and not (body.name or "").strip():
            raise HTTPException(422, "a token needs a name")

        def save(s):
            sc = scene_of(s, cid, body.scene)
            tok = Token(campaign_id=cid, scene_id=sc.id, kind=body.kind, layer=body.layer, hidden=body.hidden,
                        conditions=[], color=body.color or "#8a5a2b", temp_hp=0,
                        controllers=check_controllers(s, cid, body.controllers))
            check_art(s, cid, body.art)
            tok.art = body.art
            if body.kind == "pc":
                ch = s.get(Character, body.character)
                if ch is None or ch.campaign_id != cid:
                    raise HTTPException(404, "no such character")
                tok.character_id, tok.name, tok.size = ch.id, ch.name[:80], body.size or 1
                tok.color = body.color or "#2b6a8a"
            elif body.kind == "monster":
                base = (body.name or "").strip() or str(data.get("name") or body.monster)[:70]
                taken = set(s.scalars(select(Token.name).where(Token.scene_id == sc.id)))
                name, n = base, 1
                while name in taken:
                    n += 1
                    name = f"{base} {n}"
                hp = body.hp_max or hit_points(data)
                tok.monster, tok.name, tok.size = body.monster, name, body.size or size_of(data.get("size"))
                tok.hp, tok.hp_max, tok.ac = hp, hp, body.ac if body.ac is not None else armor_class(data)
                tok.color = body.color or "#8a2b2b"
            else:
                tok.name, tok.size = body.name.strip(), body.size or 1
                tok.hp, tok.hp_max, tok.ac = body.hp_max, body.hp_max, body.ac
            check_place(sc, body.x, body.y, tok.size)
            tok.x, tok.y = body.x, body.y
            snap = snap_if_dynamic(s, cid, sc.id, looks)
            s.add(tok)
            s.flush()
            after = full_token(s, tok, looks)
            return after, token_events(s, cid, user.id, tok.id, sc.id, None, after, snap, looks=looks)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def spawn_hp(data: dict, rolled: bool) -> tuple[int, str | None]:
        """A spawned monster's hit points (T6.31): the stat block's average, or its hit dice rolled (the SRD's
        `hit_points_roll`, or a pack's `hit_dice` with the Constitution bonus per die)."""
        avg = hit_points(data) or 1
        if not rolled:
            return avg, None
        expr = data.get("hit_points_roll")
        if not isinstance(expr, str) or not expr.strip():
            hd, con = data.get("hit_dice"), data.get("constitution")
            if not isinstance(hd, str) or not re.fullmatch(r"\s*(\d+)d\d+\s*", hd):
                return avg, None
            n = int(re.match(r"\s*(\d+)", hd).group(1))
            bonus = ((con - 10) // 2) * n if isinstance(con, int) and not isinstance(con, bool) else 0
            expr = f"{hd.strip()}{bonus:+d}" if bonus else hd.strip()
        try:
            r = roll_dice(expr)
        except DiceError:
            return avg, None
        return max(1, min(10000, r.total)), r.text[:200]

    def free_spot(sc: Scene, taken: set, cx: int, cy: int, size: float) -> tuple[int, int] | None:
        """The free place nearest square (cx, cy) for a token of `size` squares, ring by ring (T6.31)."""
        k = max(1, math.ceil(size))
        cols, rows = int(sc.cols), int(sc.rows)
        for ring in range(max(cols, rows)):
            for dy in range(-ring, ring + 1):
                for dx in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    x, y = cx + dx, cy + dy
                    if x < 0 or y < 0 or x + k > cols or y + k > rows:
                        continue
                    cells = {(x + i, y + j) for i in range(k) for j in range(k)}
                    if not cells & taken:
                        taken |= cells
                        return x, y
        return None

    @r.post("/scenes/{sid}/spawn")
    async def spawn(cid: int, sid: int, body: Spawn, user: User = Depends(current_user)):
        """A saved encounter on a scene (T6.31): numbered tokens near a point, with average or rolled HP (each
        roll in the GM's log), added to the initiative, and sharing one roll per kind when `group` is set."""
        require_role(app, user, cid, GM)
        enc = app.state.encounter(cid, body.encounter)
        if enc is None:
            raise HTTPException(404, "no such encounter")
        if "error" in enc:
            raise HTTPException(409, enc["error"])
        picks = [(m["slug"], m["count"]) for m in enc["monsters"]]
        lost = [slug for slug, _ in picks if not monster_data(cid, slug, Looks(cid))]
        if lost:
            raise HTTPException(422, f"the encounter names monsters that aren't in the compendium: {', '.join(lost)}")
        if sum(n for _, n in picks) > MAX_SPAWN:
            raise HTTPException(422, f"at most {MAX_SPAWN} tokens at once")
        if not picks:
            raise HTTPException(422, "the encounter has no monsters")
        looks = Looks(cid)

        def save(s):
            sc = scene_of(s, cid, sid)
            if not (0 <= body.x <= sc.cols and 0 <= body.y <= sc.rows and math.isfinite(body.x) and math.isfinite(body.y)):
                raise HTTPException(422, "the point must be on the map")
            snap = snap_if_dynamic(s, cid, sc.id, looks)
            existing = list(s.scalars(select(Token).where(Token.scene_id == sc.id)))
            names = {t.name for t in existing}
            taken = {(math.floor(t.x) + i, math.floor(t.y) + j) for t in existing
                     for i in range(max(1, math.ceil(t.size))) for j in range(max(1, math.ceil(t.size)))}
            cx, cy = min(int(sc.cols) - 1, math.floor(body.x)), min(int(sc.rows) - 1, math.floor(body.y))
            made, logs = [], []
            for slug, count in picks:
                data = monster_data(cid, slug, looks)
                base = str(data.get("name") or slug)[:70]
                n = 1
                for _ in range(count):
                    while f"{base} {n}" in names or (n == 1 and base in names):
                        n += 1
                    name = f"{base} {n}"
                    names.add(name)
                    size = size_of(data.get("size"))
                    spot = free_spot(sc, taken, cx, cy, size)
                    if spot is None:
                        raise HTTPException(422, "there's no room left on the map")
                    hp, how = spawn_hp(data, body.hp == "rolled")
                    tok = Token(campaign_id=cid, scene_id=sc.id, kind="monster", monster=slug, name=name, size=size,
                                x=spot[0], y=spot[1], hidden=body.hidden, layer="token", conditions=[], controllers=[],
                                color="#8a2b2b", temp_hp=0, hp=hp, hp_max=hp, ac=armor_class(data))
                    s.add(tok)
                    s.flush()
                    made.append((tok, slug, how))
                    if how:
                        logs.append(note(s, cid, user.id, f"{name}: HP {hp} ({how})", tok))
            evs = []
            for tok, _, _ in made:
                evs.append(as_dict(append(s, cid, user.id, "token.changed", {"token": full_token(s, tok, looks)}, "gm")))
            if snap is not None:
                evs += scene_notices(s, cid, user.id, sc.id, snap, looks)
            elif not body.hidden:
                evs.append(table_notice(s, cid, user.id))
            if body.initiative:
                st = state(s, cid)
                tr = Tracker(st.initiative)
                if seats(tr) + len(made) > MAX_COMBATANTS:
                    raise HTTPException(422, f"at most {MAX_COMBATANTS} combatants")
                before, before_gm = player_views(s, cid, tr, looks), tr.to_dict()
                firsts: dict[str, dict] = {}
                for tok, slug, _ in made:
                    e = tr.add({"name": tok.name, "token": tok.id, "dex": dex_mod(s, tok, looks),
                                **({"group": slug} if body.group else {})})
                    if body.group:               # a group waits for its roll together, in the order it was made
                        first = firsts.setdefault(slug, e)
                        e["tie"], e["sub"] = first["tie"], sum(1 for t, g, _ in made if g == slug and t.id < tok.id)
                for tok, _, _ in made:
                    add_lair(s, cid, tr, tok, looks)
                st.initiative = tr.to_dict()
                evs += initiative_events(s, cid, user.id, before, tr, looks, before_gm)
            out = [{"id": t.id, "name": t.name, "hp": t.hp, **({"roll": how} if how else {})} for t, _, how in made]
            return {"tokens": out}, logs + evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.patch("/tokens/{tid}")
    async def edit_token(cid: int, tid: int, body: TokenEdit, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        fields = body.model_dump(exclude_unset=True)
        if not fields:
            raise HTTPException(422, "nothing to change")
        if "vision" in fields:          # merged into what's stored; an explicit null clears one setting (V10)
            fields["vision"] = body.vision.model_dump(exclude_unset=True) if body.vision is not None else None
        if not gm and set(fields) - {"x", "y"}:
            raise HTTPException(403, "players can only move tokens")
        if "color" in fields and (fields["color"] is None or not COLOR.match(fields["color"])):
            raise HTTPException(422, "colours are #rrggbb")
        if "size" in fields and fields["size"] not in SIZES_OK:
            raise HTTPException(422, "size is 0.5, 1, 2, 3 or 4 squares")
        if any(fields.get(k) is None for k in ("x", "y", "name", "layer", "hidden", "temp_hp", "conditions",
                                               "controllers") if k in fields):
            raise HTTPException(422, "those fields can't be empty")
        looks = Looks(cid)

        def save(s):
            tok = token_of(s, cid, tid)
            pre = Views(s, looks)                  # one set of views before the change, for every check (T5.9)
            before = full_token(s, tok, looks, pre)
            if not gm:
                visible_here(s, tok, before, user.id, pre)
                if user.id not in before["controllers"]:
                    raise HTTPException(403, "you don't control that token")
            if tok.kind == "pc" and set(fields) & {"hp", "hp_max", "temp_hp", "ac", "conditions", "name"}:
                raise HTTPException(422, "change a PC's numbers on their character sheet")
            sc = s.get(Scene, tok.scene_id)
            size = fields.get("size", tok.size)
            # only what the request moves is checked, so a token left off the map can still be healed or hurt
            # (review G4); a new size checks both
            axes = {"x", "y"} if "size" in fields else {"x", "y"} & set(fields)
            if axes:
                check_place(sc, fields.get("x", tok.x), fields.get("y", tok.y), size, axes)
            if not gm and ("x" in fields or "y" in fields):            # walls stop players (P3-D4)
                w = W.normalize(sc.walls)
                if not can_move(W.blocking(w, "move"), (tok.x, tok.y), (fields.get("x", tok.x), fields.get("y", tok.y)),
                                size, sc.cols, sc.rows, key=w["rev"]):
                    raise HTTPException(422, "a wall or a closed door is in the way")
            if "conditions" in fields:
                fields["conditions"] = check_conditions(fields["conditions"])
                for c in sorted(set(fields["conditions"]) - set(tok.conditions or [])):
                    if immune(s, tok, c, looks):            # T6.27
                        raise HTTPException(422, f"{tok.name} is immune to {c}")
            if "controllers" in fields:
                fields["controllers"] = check_controllers(s, cid, fields["controllers"])
            if "art" in fields:
                check_art(s, cid, fields["art"])
            if "name" in fields:
                fields["name"] = fields["name"].strip() or tok.name
            snap = snap_if_dynamic(s, cid, tok.scene_id, looks, pre)
            if "vision" in fields:
                patch = fields["vision"]
                fields["vision"] = {} if patch is None else \
                    {k: v for k, v in {**(tok.vision or {}), **patch}.items() if v is not None}
            was = set(tok.conditions or [])
            for k, v in fields.items():
                setattr(tok, k, v)
            if tok.hp is not None and tok.hp_max is not None and tok.hp > tok.hp_max:
                tok.hp = tok.hp_max
            logs = set_conditions(s, cid, user.id, tok, set(tok.conditions or []), tok.name, was=was) \
                if "conditions" in fields else []
            s.flush()
            post = Views(s, looks)                 # and one after it
            after = full_token(s, tok, looks, post)
            evs = logs + token_events(s, cid, user.id, tok.id, tok.scene_id, before, after, snap, looks=looks,
                                      views=post)
            return (after if gm else seen(after, user.id, post)), evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/tokens/{tid}/damage")
    async def damage(cid: int, tid: int, body: Damage, user: User = Depends(current_user)):
        """Positive amounts are damage (temporary HP first), negative ones healing (up to the maximum). On a PC
        token the change is made on the character's sheet. Typed damage meets the token's resistances,
        immunities and vulnerabilities, from its stat block or sheet; a GM may set the multiplier instead
        (T3.11, P3-D7). With `card`, the amount, type and magic come from that damage card, which must name
        this token and is applied once."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)
        if body.multiplier is not None and not gm:
            raise HTTPException(403, "only GMs set the multiplier")
        if body.ko and not gm:              # the attacker's choice, and the GM runs the attackers (review N1)
            raise HTTPException(403, "only GMs knock a creature out")
        if (body.card is None) == (body.amount is None):
            raise HTTPException(422, "send an amount or a damage card")
        if body.type is not None and body.type not in DMG.TYPES:
            raise HTTPException(422, f"a damage type is one of {', '.join(DMG.TYPES)}")
        if body.multiplier is not None and body.multiplier not in DMG.MULTIPLIERS:
            raise HTTPException(422, "the multiplier is 0, 0.5, 1 or 2")

        def from_card(s) -> tuple[int, str | None, bool, str, list | None]:
            ev = s.scalar(select(Event).where(Event.campaign_id == cid, Event.seq == body.card))
            if ev is None or ev.type != "roll" or not can_see(ev.audience, Viewer(user.id, m.role)):
                raise HTTPException(404, "no such card")
            card = (ev.payload or {}).get("card") or {}
            if card.get("kind") != "damage":
                raise HTTPException(422, "that isn't a damage card")
            if card.get("target_id") != tid:
                raise HTTPException(422, "that card is aimed at another token")
            # every audience's copy of one roll shares the card's id, so it's applied once in all (review C1)
            key = card.get("id") or str(body.card)
            # applied, unless the last word on it is an undo (T6.48)
            done = s.scalar(select(Event.type).where(Event.campaign_id == cid,
                                                     Event.type.in_(("damage.applied", "damage.undone")),
                                                     Event.payload["card_id"].as_string() == key)
                            .order_by(Event.seq.desc()).limit(1))
            if done == "damage.applied":
                raise HTTPException(409, "that card has been applied")
            parts = [(int(p["amount"]), p.get("type"), bool(p.get("magical"))) for p in card.get("parts") or []]
            return int(ev.payload["total"]), card.get("type"), bool(card.get("magical")), key, parts or None

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            if not gm:
                visible_here(s, tok, before, user.id)
                if tok.kind != "pc" or user.id not in before["controllers"]:
                    raise HTTPException(403, "players can only change their own character's HP")
            if before["hp"] is None:
                raise HTTPException(422, "this token has no hit points")
            amount, kind, magical, key, parts = from_card(s) if body.card is not None else \
                (body.amount, body.type, body.magical, None, None)
            if amount < 0 and not gm and (before.get("death") or {}).get("dead"):
                raise HTTPException(409, "that character is dead; bringing them back is the GM's call")
            was, had = hp_state(s, tok), {x.get("id") for x in (state(s, cid).saves or [])}
            after, amount, mult, notes, evs = hurt(s, cid, user.id, tok, before, amount, kind, magical, body.multiplier,
                                                   looks, crit=body.crit, ko=body.ko, parts=parts)
            asked = [x["id"] for x in (state(s, cid).saves or []) if x.get("id") not in had
                     and (x.get("link") or {}).get("concentration") == tok.id]
            now = hp_state(s, tok)
            if now != was or asked:                           # a change that changed nothing isn't kept (review H4)
                remember_hp_change(s, cid, tok, {"by": user.id, "amount": amount, "before": was, "after": now,
                                                 **({"card": key} if key else {}), **({"saves": asked} if asked else {})})
            applied = {"amount": amount, "multiplier": mult, "notes": notes if gm else []}
            if body.card is not None:
                # GMs get the amount; everyone else only that the card is spent, so every log drops its
                # Apply button and nothing about the target's defences leaks
                evs.append(as_dict(append(s, cid, user.id, "damage.applied",
                                          {"card": body.card, "card_id": key, "token": tok.id, "amount": amount,
                                           "multiplier": mult}, "gm")))
                evs.append(as_dict(append(s, cid, user.id, "damage.applied", {"card_id": key}, "players")))
            return {**(after if gm else seen(after, user.id, Views(s, looks))), "applied": applied}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    # --- undoing a change to hit points (T6.48) ------------------------------------------------------------
    # Stored per token, in KeyValue "hp-undo:<campaign>:<token>" (review H11), as [{"id", "by", "amount", "before",
    # "after", "card"?, "saves"?}, ...], oldest first and at most KEEP_HP_CHANGES. "before" and "after" are what
    # the change touched: HP, temporary HP, conditions, concentration and, for a PC, death saves. An empty
    # history has no row.
    def hp_changes(s, cid: int, tid: int) -> list:
        kv = s.get(KeyValue, f"hp-undo:{cid}:{tid}")
        try:
            got = json.loads(kv.value) if kv else []
        except ValueError:
            got = []
        return got if isinstance(got, list) else []

    def put_hp_changes(s, cid: int, tid: int, hist: list) -> None:
        key = f"hp-undo:{cid}:{tid}"
        kv = s.get(KeyValue, key)
        if not hist:
            if kv is not None:
                s.delete(kv)
        elif kv is None:
            s.add(KeyValue(key=key, value=json.dumps(hist)))
        else:
            kv.value = json.dumps(hist)

    def forget_hp_changes(s, cid: int, tids) -> None:
        for tid in tids:
            put_hp_changes(s, cid, tid, [])

    def hp_state(s, tok: Token) -> dict:
        got = pc_sheet(s, tok)
        if got:
            sh = got[1]
            return {"hp": sh.hp.current, "temp": sh.hp.temp, "death": sh.death_saves.model_dump(),
                    "conditions": sorted(sh.conditions), "concentration": sh.concentration}
        return {"hp": tok.hp, "temp": tok.temp_hp or 0, "conditions": sorted(tok.conditions or []),
                "concentration": tok.concentration}

    def remember_hp_change(s, cid: int, tok: Token, change: dict) -> None:
        mine = [*hp_changes(s, cid, tok.id), {"id": secrets.token_hex(4), **change}]
        put_hp_changes(s, cid, tok.id, mine[-KEEP_HP_CHANGES:])

    def own_hp_token(s, cid: int, tid: int, user: User, gm: bool, looks) -> Token:
        """The token whose HP history the caller may read or undo: any for a GM, their own PC for a player."""
        tok = token_of(s, cid, tid)
        if not gm:
            full = full_token(s, tok, looks)
            visible_here(s, tok, full, user.id)
            if tok.kind != "pc" or user.id not in full["controllers"]:
                raise HTTPException(403, "players undo changes to their own character's HP only")
        return tok

    @r.get("/tokens/{tid}/hp-history")
    def hp_history(cid: int, tid: int, user: User = Depends(current_user)):
        """The last changes to a token's HP, newest first: all of them for GMs, a player's own on their PC.
        `undoable` marks the one an undo would take back now."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)
        with db.session() as s:
            tok = own_hp_token(s, cid, tid, user, gm, looks)
            hist = hp_changes(s, cid, tid)
            now = hp_state(s, tok)
            out = []
            for i, x in enumerate(reversed(hist)):
                if not gm and x["by"] != user.id:
                    continue
                out.append({"id": x["id"], "amount": x["amount"], "card": "card" in x,
                            "undoable": i == 0 and x["after"] == now})
            return {"changes": out}

    @r.post("/tokens/{tid}/hp-undo")
    async def hp_undo(cid: int, tid: int, body: HpUndo | None = None, user: User = Depends(current_user)):
        """Undo the last damage or healing applied to a token (T6.48): HP, temporary HP, death saves, and the
        conditions and concentration the change caused come back, and a concentration save it asked that hasn't
        been rolled is dropped. Refused after a newer change to the token. A card it came from can be applied
        again."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def save(s):
            tok = own_hp_token(s, cid, tid, user, gm, looks)
            hist = hp_changes(s, cid, tid)
            if not hist:
                raise HTTPException(409, "there's nothing to undo on this token")
            last = hist[-1]
            if body is not None and body.id is not None and body.id != last["id"]:
                raise HTTPException(409, "only the last change to a token's HP can be undone")
            if not gm and last["by"] != user.id:
                raise HTTPException(403, "you can undo only a change you made")
            if not gm and ((last["after"].get("death") or {}).get("dead")):          # as with healing (review H10)
                raise HTTPException(409, "that character is dead; bringing them back is the GM's call")
            if last["after"] != hp_state(s, tok):
                raise HTTPException(409, "the token has changed since; only an unchanged token's last change can be undone")
            b = last["before"]

            def fn(name):
                set_conditions(s, cid, user.id, tok, set(b["conditions"]), name)
                got = pc_sheet(s, tok)
                if got:
                    put_sheet(*got, hp=HP(current=b["hp"], temp=b["temp"]), death_saves=DeathSaves(**b["death"]),
                              concentration=b["concentration"])
                else:
                    tok.hp, tok.temp_hp, tok.concentration = b["hp"], b["temp"], b["concentration"]
                what = "damage to" if last["amount"] > 0 else "healing of"
                back = f" (HP back to {b['hp']})" if tok.kind != "pc" else ""
                return [note(s, cid, user.id, f"undid the last {what} {name}{back}", tok)]     # the log names who
            evs = changing(s, cid, user.id, tok, looks, fn)
            st = state(s, cid)
            for sid in last.get("saves", []):
                sv = next((x for x in st.saves or [] if x.get("id") == sid), None)
                if sv is not None and all(e["roll"] is None for e in sv["entries"]):
                    st.saves = [x for x in st.saves if x.get("id") != sid]
                    evs += save_events(s, cid, user.id, sv, removed=True)
            if last.get("card"):
                # the card can be applied again; players learn only that, as with damage.applied
                evs.append(as_dict(append(s, cid, user.id, "damage.undone",
                                          {"card_id": last["card"], "token": tok.id, "amount": last["amount"]}, "gm")))
                evs.append(as_dict(append(s, cid, user.id, "damage.undone", {"card_id": last["card"]}, "players")))
            put_hp_changes(s, cid, tid, hist[:-1])
            s.flush()
            after = full_token(s, tok, looks)
            return (after if gm else seen(after, user.id, Views(s, looks))), evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    # --- a monster's stat block and its state (T6.26, T6.28) ------------------------------------------------
    def monster_token(s, cid: int, tid: int, looks) -> tuple[Token, dict, dict]:
        tok = token_of(s, cid, tid)
        if tok.kind != "monster" or not tok.monster:
            raise HTTPException(422, "that token isn't a monster")
        data = monster_data(cid, tok.monster, looks)
        return tok, data, MO.features(data)

    def spend(s, cid: int, actor: int, tok: Token, f: dict, op: str, action: str | None, looks,
              slot: int | None = None) -> list:
        """Change a monster token's state inside a write; returns the token's events."""
        def fn(name):
            if op == "use" and action and action.startswith("legendary:"):
                legendary_allowed(s, cid, tok, name)
            try:
                if op == "reset":
                    tok.monster_state = MO.reset(tok.monster_state)
                elif op == "short_rest":
                    tok.monster_state = MO.short_rest(tok.monster_state, f)
                elif op == "long_rest":
                    tok.monster_state = MO.long_rest(tok.monster_state)
                else:
                    tok.monster_state = (MO.use if op == "use" else MO.undo)(tok.monster_state, f, action, slot)
            except MO.Unknown as e:
                raise HTTPException(422, str(e))
            except MO.Refused as e:
                raise HTTPException(409, str(e))
            if op in ("short_rest", "long_rest"):
                return [note(s, cid, actor, f"{name} finishes a {op.removesuffix('_rest')} rest", None)]
            if op == "use" and action and MO.slotted(f, action):
                level = int(action.removeprefix("slot:")) if action.startswith("slot:") else \
                    (slot or f["spells"][action]["level"])
                left = f["slots"][str(level)] - tok.monster_state.get("slots", {}).get(str(level), 0)
                what = f"{action.removeprefix('spell:')} with a" if action.startswith("spell:") else "spends a"
                return [note(s, cid, actor, f"{name}: {what} {MO.ordinal(level)}-level slot "
                                            f"({left} of {f['slots'][str(level)]} left)", None)]
            return []
        return changing(s, cid, actor, tok, looks, fn)

    def use_lair(s, cid: int, actor: int, tok: Token, f: dict, action: str, looks, undo: bool = False) -> list:
        """A lair action (T6.45): on the lair's own turn, one a round, not last round's again. GM-only note.
        `undo` takes back this round's (review H5)."""
        n = action.removeprefix("lair:")
        if not n.isdecimal():
            raise HTTPException(422, "a lair action is lair:<number>, counted from 1")
        st = s.get(TableState, cid)
        tr = Tracker(st.initiative if st is not None else None)
        cur = tr.current()
        if undo:                          # later in the same round is fine: the GM may only notice then
            cur = next((e for e in tr.entries if e.get("lair") == tok.id), None) if tr.active else None
        elif not tr.active or cur is None or cur.get("lair") != tok.id:
            raise HTTPException(409, "lair actions are taken on initiative 20, on the lair's own turn")

        def fn(_name):
            if undo:
                used = int(((tok.monster_state or {}).get("lair") or {}).get("n") or 0)
                try:
                    tok.monster_state = MO.undo_lair(tok.monster_state, tr.round if tr.active else -1)
                except MO.Refused as e:
                    raise HTTPException(409, str(e))
                what = MO.lair_name(f, used) if 1 <= used <= len(f["lair"]) else "the lair action"
                return [note(s, cid, actor, f"{cur['name'] if cur else 'Lair'}: {what} taken back", None)]
            try:
                tok.monster_state = MO.use_lair(tok.monster_state, f, int(n), tr.round)
            except MO.Unknown as e:
                raise HTTPException(422, str(e))
            except MO.Refused as e:
                raise HTTPException(409, str(e))
            return [note(s, cid, actor, f"{cur['name']}: {MO.lair_name(f, int(n))}", None)]
        return changing(s, cid, actor, tok, looks, fn)

    def legendary_allowed(s, cid: int, tok: Token, name: str) -> None:
        """SRD 5.1, Legendary Actions: one at a time, at the end of another creature's turn, and none while
        incapacitated (review M8). Refused with the rule."""
        if INCAPACITATING & set(conditions_of(s, tok)):
            raise HTTPException(409, f"{name} is incapacitated and can't take legendary actions")
        st = s.get(TableState, cid)
        cur = Tracker(st.initiative).current() if st is not None else None
        if cur is not None and Tracker(st.initiative).active and cur.get("token") == tok.id:
            raise HTTPException(409, f"it's {name}'s own turn: legendary actions are taken at the end of another "
                                     "creature's turn")

    def monsters_rest(s, cid: int, actor: int, fn, ids: set[int] | None = None, by_token: bool = False) -> list:
        """Change every monster token's state in the campaign (or those in `ids`) with `fn(state)`, or
        `fn(state, token)` when `by_token`; returns events."""
        evs = []
        q = select(Token).where(Token.campaign_id == cid, Token.kind == "monster")
        looks = Looks(cid)
        for tok in s.scalars(q):
            if (ids is not None and tok.id not in ids) or not tok.monster_state:
                continue
            new = fn(tok.monster_state, tok) if by_token else fn(tok.monster_state)
            if new != tok.monster_state:
                evs += changing(s, cid, actor, tok, looks, lambda _n, tok=tok, new=new: setattr(tok, "monster_state", new))
        return evs

    async def spend_action(cid: int, actor: int, tid: int, action: str) -> None:
        """A monster's attack from its stat block (T6.46): spend the action it comes from, if it's counted at all
        (a recharge, uses a day or a legendary action); a plain attack changes nothing. Raises HTTPException."""
        looks = Looks(cid)

        def save(s):
            tok, _, f = monster_token(s, cid, tid, looks)
            try:
                a = MO.find(f, action)
            except MO.Unknown as e:
                raise HTTPException(422, str(e))
            if not (a.get("recharge") or a.get("uses") or a.get("section") == "legendary"):
                return []
            return spend(s, cid, actor, tok, f, "use", action, looks)
        await emit(cid, await db.write(save))

    app.state.spend_action = spend_action

    # a long rest gives monsters their day back too (review M9), and a short one their recharge (T6.62)
    app.state.monsters_long_rest = lambda s, cid, actor: monsters_rest(s, cid, actor, MO.long_rest)

    def monsters_short_rest(s, cid: int, actor: int) -> list:
        looks = Looks(cid)
        return monsters_rest(s, cid, actor, lambda st, tok: MO.short_rest(
            st, MO.features(monster_data(cid, tok.monster, looks)) if tok.monster else {"actions": {}}), by_token=True)
    app.state.monsters_short_rest = monsters_short_rest

    @r.get("/tokens/{tid}/monster")
    def monster_block(cid: int, tid: int, user: User = Depends(current_user)):
        """A monster token's stat block for GMs, with what the table can do with it and the token's state."""
        require_role(app, user, cid, GM)
        looks = Looks(cid)
        with db.session() as s:
            tok, data, f = monster_token(s, cid, tid, looks)
            return {"token": full_token(s, tok, looks), "data": data, "features": f, "state": dict(tok.monster_state or {})}

    @r.post("/tokens/{tid}/monster")
    async def monster_use(cid: int, tid: int, body: MonsterUse, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if body.op in ("use", "undo") and not body.action:
            raise HTTPException(422, "name the action")
        if body.op == "exhaustion" and body.level is None:
            raise HTTPException(422, "give the exhaustion level, 0 to 6")
        looks = Looks(cid)

        def save(s):
            tok, _, f = monster_token(s, cid, tid, looks)
            if body.op == "exhaustion":
                level = body.level

                def fn(_n):
                    st_ = {k: v for k, v in (tok.monster_state or {}).items() if k != "exhaustion"}
                    tok.monster_state = {**st_, **({"exhaustion": level} if level else {})}
                evs = changing(s, cid, user.id, tok, looks, fn)
            elif body.op in ("use", "undo") and body.action.startswith("lair:"):
                evs = use_lair(s, cid, user.id, tok, f, body.action, looks, undo=body.op == "undo")
            else:
                evs = spend(s, cid, user.id, tok, f, body.op, body.action, looks, body.slot)
            return {"state": dict(tok.monster_state or {}), "token": full_token(s, tok, looks)}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.delete("/tokens/{tid}")
    async def remove_token(cid: int, tid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            sid = tok.scene_id
            snap = snap_if_dynamic(s, cid, sid, looks)
            st = s.get(TableState, cid)
            tr = Tracker(st.initiative) if st is not None else None
            fighting = tr is not None and any(e.get("token") == tid or e.get("lair") == tid for e in tr.entries)
            if fighting:                       # what players saw of the tracker, while the token was there
                p_before, g_before = player_views(s, cid, tr, looks), tr.to_dict()
            s.delete(tok)
            s.flush()
            drop_clock_timers(s, cid, lambda x: x.get("token") == tid)                # review G11
            forget_hp_changes(s, cid, {tid})                                          # T6.48
            forget_applications(s, cid, tid, {k.split(":", 1)[1] for k in applications(s, cid)
                                               if k.split(":", 1)[0] == str(tid)})
            evs = token_events(s, cid, user.id, tid, sid, before, None, snap, looks=looks)
            if fighting:
                for e in [e for e in tr.entries if e.get("token") == tid or e.get("lair") == tid]:   # and its lair
                    tr.remove(e["id"])
                evs += skipped_notes(s, cid, user.id, tr)                    # review N8
                evs += run_timers(s, cid, user.id, tr, looks)
                st.initiative = tr.to_dict()
                s.flush()
                evs += initiative_events(s, cid, user.id, p_before, tr, looks, g_before)
            return evs
        await emit(cid, await db.write(save))
        return {"ok": True}

    # --- initiative ---------------------------------------------------------------------------------
    def entry_or_404(tr: Tracker, eid: str) -> dict:
        e = tr.find(eid)
        if e is None:
            raise HTTPException(404, "no such combatant")
        return e

    def controls(s, e: dict, uid: int, looks) -> bool:
        if e.get("token") is None:
            return False
        tok = s.get(Token, e["token"])
        if tok is None or tok.kind != "pc":
            return False
        full = base_token(s, tok, looks)
        return uid in full["controllers"] and seen(full, uid, Views(s, looks)) is not None

    @r.post("/initiative/add")
    async def init_add(cid: int, body: InitAdd, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def fn(s, tr: Tracker):
            have = {e.get("token") for e in tr.entries}
            for tid in body.tokens:
                tok = token_of(s, cid, tid)
                if tid in have:
                    continue
                if seats(tr) >= MAX_COMBATANTS:
                    raise HTTPException(422, f"at most {MAX_COMBATANTS} combatants")
                tr.add({"name": full_token(s, tok, looks)["name"], "token": tid, "dex": dex_mod(s, tok, looks)})
                have.add(tid)
            for tid in body.tokens:                       # a creature with lair actions brings its lair (T6.45)
                add_lair(s, cid, tr, token_of(s, cid, tid), looks)
            for tid in body.lair:
                tok = token_of(s, cid, tid)
                if tok.kind == "pc":
                    raise HTTPException(422, "a lair belongs to a monster or an NPC, not a player character")
                add_lair(s, cid, tr, tok, looks, by_hand=True)
            for name in body.names:
                name = name.strip()[:80]
                if name:
                    if seats(tr) >= MAX_COMBATANTS:
                        raise HTTPException(422, f"at most {MAX_COMBATANTS} combatants")
                    tr.add({"name": name})
        return await change_initiative(cid, user, True, fn)

    @r.post("/initiative/roll")
    async def init_roll(cid: int, body: InitRoll, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def fn(s, tr: Tracker):
            if body.who == "monsters":
                if not gm:
                    raise HTTPException(403, "only GMs roll for monsters")
                todo = []
                for e in tr.entries:
                    tok = s.get(Token, e["token"]) if e.get("token") is not None else None
                    if e.get("init") is None and (tok is None or tok.kind != "pc"):
                        todo.append(e)
            else:
                e = entry_or_404(tr, body.who)
                if not gm and not controls(s, e, user.id, looks):
                    raise HTTPException(403, "you roll initiative only for your own character")
                if not gm and e.get("init") is not None:
                    raise HTTPException(409, "you've rolled initiative already; ask the GM to change it")   # N3
                todo = [e]
            evs = []
            groups: dict[str, list[dict]] = {}          # monsters of one kind share one roll (T6.31)
            for e in sorted(todo, key=lambda x: x.get("token") or 0):        # a group in the order it was made
                groups.setdefault(e.get("group") or e["id"], []).append(e)
            for members in groups.values():
                e = members[0]
                bonus, mode = e.get("dex") or 0, None
                tok = s.get(Token, e["token"]) if e.get("token") is not None else None
                if tok is not None and tok.kind == "pc" and tok.character_id is not None and len(members) == 1:
                    # a PC rolls from the sheet: its feats' bonus and its mode, Feral Instinct's advantage (T6.61)
                    try:
                        d = looks.derived(s.get(Character, tok.character_id))[1]
                        bonus, mode = d["initiative"], d["roll_modes"]["initiative"]["mode"]
                    except Exception:
                        pass
                r = roll_dice(with_mode(f"d20{bonus:+d}" if bonus else "d20", mode))
                tr.share([x["id"] for x in members], r.total)
                kept = [x["v"] for x in r.parts[0]["dice"] if x.get("kept", True)]
                card = {"kind": "initiative", "nat": kept[0] if kept else r.parts[0]["dice"][0]["v"]}
                who = e["name"] if len(members) == 1 else f"{e['name']} and {len(members) - 1} more"
                payload = {"expr": r.expr, "label": f"{who}: initiative", "total": r.total, "text": r.text,
                           "secret": gm, "parts": r.parts, "card": card}
                tok = s.get(Token, e["token"]) if e.get("token") is not None else None
                public = not gm or (tok is not None and tok.kind == "pc")    # a GM's roll for anyone else is secret (N1)
                payload["secret"] = not public
                evs.append(as_dict(append(s, cid, user.id, "roll", payload, "all" if public else "gm")))
            return evs
        return await change_initiative(cid, user, gm, fn)

    @r.post("/initiative/set")
    async def init_set(cid: int, body: InitSet, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def fn(s, tr):
            e = entry_or_404(tr, body.entry)
            # a player types the number for their own character once, as they'd roll it (P6-D6, review N3)
            if not gm and (e.get("token") is None or not controls(s, e, user.id, looks)):
                raise HTTPException(403, "you set initiative only for your own character")
            if not gm and e.get("init") is not None:
                raise HTTPException(409, "your initiative is set already; ask the GM to change it")
            e["init"] = body.init
            # a typed number goes in the log, as a rolled one does (review F9); a GM's for a monster stays theirs
            tok = s.get(Token, e["token"]) if e.get("token") is not None else None
            public = not gm or (tok is not None and tok.kind == "pc")
            text = f"{e['name']}: initiative {body.init} (typed)"
            return [as_dict(append(s, cid, user.id, "note", {"text": text}, "all" if public else "gm"))]
        return await change_initiative(cid, user, gm, fn)

    @r.post("/initiative/reaction")
    async def init_reaction(cid: int, body: InitReaction, user: User = Depends(current_user)):
        """Mark a combatant's reaction used or not (T7.12): the GM for anyone, a player for their own character."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def fn(s, tr):
            e = entry_or_404(tr, body.entry)
            if not gm and not controls(s, e, user.id, looks):
                raise HTTPException(403, "you mark only your own character's reaction")
            tr.react(e["id"], body.used)
        return await change_initiative(cid, user, gm, fn)

    @r.post("/initiative/surprise")
    async def init_surprise(cid: int, body: InitSurprise, user: User = Depends(current_user)):
        """Mark a side surprised, or not, before the fight starts (T6.31): each loses its first turn."""
        require_role(app, user, cid, GM)

        looks = Looks(cid)

        def fn(s, tr):
            if tr.active:
                raise HTTPException(409, "combat has started; surprise is settled before the first turn")
            evs = []
            for e in tr.entries:
                tok = campaign_token(s, cid, e.get("token"))
                kind = tok.kind if tok is not None else None
                # the party is the PCs; the other side is the monster tokens, not allies or rows with no token (N9)
                if kind == ("pc" if body.side == "party" else "monster"):
                    if not body.on:
                        e.pop("surprised", None)
                        continue
                    rules = surprise_rules(s, tok, looks)
                    if not mark_surprised(e, rules):              # T6.61: never marked, and the GM is told why
                        evs.append(note(s, cid, user.id, f"{e['name']} can't be surprised ({', '.join(rules['immune'])})", None))
            return evs
        return await change_initiative(cid, user, True, fn)

    @r.post("/initiative/remove")
    async def init_remove(cid: int, body: InitEntry, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        looks = Looks(cid)

        def fn(s, tr):
            e = entry_or_404(tr, body.entry)
            tr.remove(body.entry)
            if e.get("token") is not None:
                return lair_follows(s, cid, user.id, tr, e["token"], looks)
        return await change_initiative(cid, user, True, fn)

    def lair_follows(s, cid: int, actor: int, tr: Tracker, tid: int, looks) -> list:
        """A creature's row has left the tracker (review H2): its lair goes too, unless another creature of its
        kind is still fighting, when the lair, and this round's lair action, move to that one."""
        evs = []
        for le in [x for x in tr.entries if x.get("lair") == tid]:
            heir = next((t for x in tr.order() if x.get("token") is not None and x["token"] != tid
                         and (t := campaign_token(s, cid, x["token"])) is not None and t.kind == "monster"
                         and le.get("kind") and t.monster == le["kind"]
                         and not any(y.get("lair") == t.id for y in tr.entries)), None)
            if heir is None:
                tr.remove(le["id"])
                continue
            le["lair"], le["name"] = heir.id, f"Lair ({full_token(s, heir, looks)['name']})"[:90]
            old = campaign_token(s, cid, tid)
            was = {k: v for k, v in (old.monster_state or {}).items() if k in ("lair", "lair_was")} if old else {}
            if was:
                evs += changing(s, cid, actor, old, looks,
                                lambda _n, old=old: setattr(old, "monster_state", MO.forget_lair(old.monster_state)))
                evs += changing(s, cid, actor, heir, looks, lambda _n, heir=heir, was=was: setattr(
                    heir, "monster_state", {**MO.forget_lair(heir.monster_state), **was}))
        return evs

    def sneak_roll(s, tok: Token, looks) -> tuple[int, str | None]:
        """A creature's Stealth check (T6.47): a PC's from its sheet, with its check mode and its armour's
        disadvantage; a monster's Stealth skill or Dex modifier, with the mode its conditions give."""
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            try:
                sheet, d = looks.derived(ch)
            except Exception:
                return roll_dice("d20").total, None
            modes = [d["roll_modes"]["check"]["mode"]]
            armor = looks.get().get("equipment", sheet.armor) if sheet.armor else None
            if (armor or {}).get("stealth_disadvantage"):
                modes.append("dis")
            bonus, mode = d["skills"]["stealth"], A.net(modes)
        else:
            data = monster_data(tok.campaign_id, tok.monster, looks)
            bonus = MO.stealth(data)
            mode = roll_modes(conditions_of(s, tok), int((tok.monster_state or {}).get("exhaustion") or 0))["check"]["mode"]
        return roll_dice(with_mode(f"d20{bonus:+d}", mode)).total, mode

    def passive_of(s, tok: Token, looks) -> int:
        if tok.kind == "pc" and tok.character_id is not None:
            try:
                return looks.derived(s.get(Character, tok.character_id))[1]["passive_perception"]
            except Exception:
                return 10
        # a monster's conditions move it as a PC's do: 5 off for disadvantage, 5 on for advantage (review H8)
        mode = roll_modes(conditions_of(s, tok), int((tok.monster_state or {}).get("exhaustion") or 0))["check"]["mode"]
        return MO.passive_perception(monster_data(tok.campaign_id, tok.monster, looks)) + \
            {"adv": 5, "dis": -5}.get(mode or "", 0)

    def down_why(s, tok: Token) -> str | None:
        """Why a creature can't try to hide (review H6): dead, at 0 HP, or incapacitated; None when it can."""
        got = pc_sheet(s, tok)
        if got and got[1].death_saves.dead:
            return "dead"
        out = sorted(INCAPACITATING & set(conditions_of(s, tok)))
        if out:
            return out[0]
        hp = got[1].hp.current if got else tok.hp
        return "at 0 HP" if hp is not None and hp <= 0 and (got or tok.hp_max) else None

    def roll_surprise(s, cid: int, actor: int, tr: Tracker, sneak: str, group: bool, looks) -> list:
        """Surprise from Stealth against passive Perception (SRD 5.1, Surprise; T6.47). The rolls replace the
        side toggles. The GM's log gets every roll and score; a surprised PC is told, to the table."""
        sides = {"party": [], "monsters": []}
        for e in tr.order():
            tok = campaign_token(s, cid, e.get("token"))
            if tok is not None and tok.kind in ("pc", "monster"):
                e.pop("surprised", None)
                sides["party" if tok.kind == "pc" else "monsters"].append((e, tok))
        sneakers, observers = sides[sneak], sides["monsters" if sneak == "party" else "party"]
        if not sneakers:
            raise HTTPException(422, f"no one on the {'party' if sneak == 'party' else 'monsters'}' side is in the initiative to sneak")
        # a creature that's down doesn't sneak, and doesn't count in a group check (review H6)
        out = [(e, why) for e, tok in sneakers if (why := down_why(s, tok))]
        sneakers = [(e, tok) for e, tok in sneakers if not down_why(s, tok)]
        if not sneakers:
            raise HTTPException(422, "no one on that side is able to sneak")
        if not observers:
            raise HTTPException(422, "there's no one on the other side in the initiative to surprise")
        rolls = [(e, *sneak_roll(s, tok, looks)) for e, tok in sneakers]
        passives = [(e, tok, passive_of(s, tok, looks)) for e, tok in observers]
        rules = {e["id"]: surprise_rules(s, tok, looks) for e, tok, _ in passives}
        caught = IN.surprised_by([(e["id"], total) for e, total, _ in rolls],
                                 [(e["id"], p) for e, _, p in passives], group)
        immune = {i for i, r in rules.items() if r["immune"]}       # T6.61: never surprised, whatever the rolls

        def fate(e) -> str:
            if e["id"] in immune:
                return f"can't be surprised ({', '.join(rules[e['id']]['immune'])})"
            return "surprised" if e["id"] in caught else "notices them"
        words = {"adv": "advantage", "dis": "disadvantage"}
        who = "the party sneaks" if sneak == "party" else "the monsters sneak"
        text = f"Surprise ({who}, {'a group check' if group else 'individual checks'}): " + \
            ", ".join(f"{e['name']} Stealth {t}{f' ({words[m]})' if m else ''}" for e, t, m in rolls) + ". " + \
            "; ".join(f"{e['name']} (passive Perception {p}): {fate(e)}" for e, _, p in passives) + "." + \
            "".join(f" {e['name']} can't sneak ({why})." for e, why in out) + \
            " A Stealth total equal to a passive score goes unnoticed (ties go to the sneakers)" + \
            (", and with a group check each observer is judged on its own." if group else ".") + \
            " A surprised creature loses its first turn and takes no reactions until that turn ends."
        evs = [note(s, cid, actor, text, None)]
        for e, tok, _ in passives:
            if e["id"] in caught and mark_surprised(e, rules[e["id"]]):
                if tok.kind == "pc":                  # the party learns its own; nothing of the monsters' (N3)
                    evs.append(note(s, cid, actor, f"{e['name']} is caught by surprise", tok))
        return evs

    @r.post("/initiative/start")
    async def init_start(cid: int, body: InitStart | None = None, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def fn(s, tr):
            if not tr.entries:
                raise HTTPException(422, "add combatants first")
            waiting = [e["name"] for e in tr.entries if e.get("init") is None]
            if waiting:
                raise HTTPException(422, f"still to roll initiative: {', '.join(waiting[:6])}")      # N8
            evs = []
            if body is not None and body.sneak is not None:
                if tr.active:
                    raise HTTPException(409, "combat has started; surprise is settled before the first turn")
                evs = roll_surprise(s, cid, user.id, tr, body.sneak, body.check == "group", looks)
            evs += monsters_rest(s, cid, user.id, MO.forget_lair)      # a new fight: no lair action used (H1)
            tr.start()
            return evs
        return await change_initiative(cid, user, True, fn)

    @r.post("/initiative/next")
    async def init_next(cid: int, body: InitNext | None = None, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def fn(s, tr):
            if not tr.active:
                raise HTTPException(422, "combat hasn't started")
            cur = tr.current()
            if not gm and (cur is None or not controls(s, cur, user.id, looks)):
                raise HTTPException(403, "only the GM, or the player whose turn it is, ends a turn")
            if body is not None and body.from_ is not None and body.from_ != tr.cur:
                raise HTTPException(409, "the turn has already moved on")                          # N10
            # a monster at 0 HP leaves when the turn it fell in ends, so it never gets one again (T6.30)
            fallen = [e for e in tr.entries if (t := campaign_token(s, cid, e.get("token"))) is not None
                      and t.kind != "pc" and t.hp is not None and t.hp_max and t.hp <= 0]
            gone = {e["token"] for e in fallen}
            fallen += [e for e in tr.entries if e.get("lair") is not None and e["lair"] in gone]   # its lair too (T6.45)
            was = tr.cur
            for e in fallen:
                if e["id"] != was:
                    tr.remove(e["id"])
            tr.next()
            if any(e["id"] == was for e in fallen):
                tr.remove(was)
            return [note(s, cid, user.id, f"{e['name']} leaves the initiative", campaign_token(s, cid, e["token"]))
                    for e in fallen]
        return await change_initiative(cid, user, gm, fn)

    @r.post("/initiative/prev")
    async def init_prev(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        return await change_initiative(cid, user, True, lambda s, tr: tr.prev())

    @r.post("/initiative/delay")
    async def init_delay(cid: int, body: InitEntry, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def fn(s, tr):
            e = entry_or_404(tr, body.entry)
            if not gm and (tr.cur != e["id"] or not controls(s, e, user.id, looks)):
                raise HTTPException(403, "you can delay only your own character, on its turn")
            among = None if gm else {x["id"] for x in tracker_view(s, tr, False, looks, user.id, cid)["entries"]}
            try:
                tr.delay(e["id"], among)
            except ValueError as err:
                raise HTTPException(409, str(err))
        return await change_initiative(cid, user, gm, fn)

    @r.post("/initiative/effects")
    async def add_effect(cid: int, body: EffectAdd, user: User = Depends(current_user)):
        """Put a condition on a token with a timer (T3.14, P3-D10)."""
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def fn(s, tr: Tracker):
            tok = token_of(s, cid, body.token)
            cond, = check_conditions([body.condition])
            if immune(s, tok, cond, looks):
                raise HTTPException(422, f"{tok.name} is immune to {cond}")
            anchor = body.anchor
            if anchor is None and body.kind == "save":
                anchor = next((e["id"] for e in tr.entries if e.get("token") == tok.id), None)
                if anchor is None:
                    raise HTTPException(422, "a save-ends condition needs the token in the initiative order")
            elif anchor is None:
                anchor = tr.cur
                if anchor is None:
                    raise HTTPException(422, "say whose turns the timer counts, or start combat")
            try:
                tr.add_effect({"token": tok.id, "condition": cond, "kind": body.kind, "anchor": anchor,
                               "turns": body.turns, "ability": body.ability, "dc": body.dc})
            except ValueError as err:
                raise HTTPException(422, str(err))
            if cond in conditions_of(s, tok):
                return []
            return changing(s, cid, user.id, tok, looks,
                            lambda name: set_conditions(s, cid, user.id, tok, set(conditions_of(s, tok)) | {cond}, name, tr))
        return await change_initiative(cid, user, True, fn)

    def timer_view(x: dict, now: int) -> dict:
        return {"id": x["id"], "label": x["label"], "left": x["ends"] - now, "token": x.get("token"),
                "condition": x.get("condition"), "tell": bool(x.get("tell")),
                "lifts": bool(x.get("app")) if x.get("condition") else None}

    @r.get("/timers")
    def list_timers(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        with db.session() as s:
            now = clock_now(s, cid)
            return [timer_view(x, now) for x in clock_timers(s, cid)]

    @r.post("/timers")
    async def add_timer(cid: int, body: TimerAdd, user: User = Depends(current_user)):
        """A timer on the in-game clock (T6.41). With a token and a condition, the condition goes on now and
        comes off when the timer ends."""
        require_role(app, user, cid, GM)
        label = " ".join((body.label or "").split())
        if (body.token is None) != (body.condition is None):
            raise HTTPException(422, "a condition timer needs both the token and the condition")
        if not label and body.condition is None:
            raise HTTPException(422, "a timer needs a name, or a condition on a token")
        looks = Looks(cid)

        def save(s):
            ts = clock_timers(s, cid)
            if len(ts) >= MAX_TIMERS:
                raise HTTPException(422, f"at most {MAX_TIMERS} timers at once")
            from dmsuite.codex.calendar import pin_clock
            now = pin_clock(s, cid, app.state.calendar_of(cid))      # stored, so a later calendar edit can't move it
            x = {"id": secrets.token_hex(5), "label": label, "ends": now + body.minutes, "tell": body.tell}
            evs = []
            if body.condition is not None:
                tok = token_of(s, cid, body.token)
                cond, = check_conditions([body.condition])
                if immune(s, tok, cond, looks):
                    raise HTTPException(422, f"{tok.name} is immune to {cond}")
                name = full_token(s, tok, looks)["name"]
                x.update(token=tok.id, condition=cond, label=label or f"{name}: {cond}", app=None)
                key = f"{tok.id}:{cond}"
                if cond not in conditions_of(s, tok):
                    evs = changing(s, cid, user.id, tok, looks,
                                   lambda n: set_conditions(s, cid, user.id, tok, set(conditions_of(s, tok)) | {cond}, n))
                    x["app"] = secrets.token_hex(5)
                    put_applications(s, cid, {**applications(s, cid), key: x["app"]})
                else:
                    # already on: a live timer that put it on is extended by this one; a condition put on by
                    # hand, or by a timer that is gone, is never taken off by a clock timer (review G3)
                    current = applications(s, cid).get(key)
                    if current and any(y.get("app") == current for y in clock_timers(s, cid)):
                        x["app"] = current
            put_clock_timers(s, cid, clock_timers(s, cid) + [x])
            return timer_view(x, now), evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.delete("/timers/{xid}")
    async def drop_timer(cid: int, xid: str, user: User = Depends(current_user)):
        """Drop a clock timer; a condition it put on stays."""
        require_role(app, user, cid, GM)

        def save(s):
            ts = clock_timers(s, cid)
            if not any(x["id"] == xid for x in ts):
                raise HTTPException(404, "no such timer")
            put_clock_timers(s, cid, [x for x in ts if x["id"] != xid])
        await db.write(save)
        return {"ok": True}

    @r.delete("/initiative/effects/{fid}")
    async def drop_effect(cid: int, fid: str, user: User = Depends(current_user)):
        """Drop a timer; the condition stays."""
        require_role(app, user, cid, GM)

        def fn(s, tr: Tracker):
            if tr.drop_effect(fid) is None:
                raise HTTPException(404, "no such timer")
        return await change_initiative(cid, user, True, fn)

    @r.post("/tokens/{tid}/death-save")
    async def death_save(cid: int, tid: int, user: User = Depends(current_user)):
        """A dying PC's death save (T3.15, P3-D12): a player on their PC's turn, once a round, while combat
        runs; a GM any time. The result goes to the sheet and to everyone's log."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            if not gm:
                visible_here(s, tok, before, user.id)
                if user.id not in before["controllers"]:
                    raise HTTPException(403, "you roll death saves only for your own character")
            got = pc_sheet(s, tok)
            if got is None:
                raise HTTPException(422, "only player characters make death saves")
            ch, sheet = got
            ds = sheet.death_saves.model_copy()
            if before["hp"] != 0 or ds.stable or ds.dead:
                raise HTTPException(409, "only a dying character rolls death saves")
            st = state(s, cid)
            tr = Tracker(st.initiative)
            evs = []
            if not gm:
                cur = tr.current()
                if not tr.active or cur is None or cur.get("token") != tid:
                    raise HTTPException(409, "roll your death save on your turn")
                if cur.get("death_round") == tr.round:
                    raise HTTPException(409, "you've rolled your death save this round")
                p_before, g_before = player_views(s, cid, tr, looks), tr.to_dict()
                cur["death_round"] = tr.round
                st.initiative = tr.to_dict()
            try:
                plus = looks.derived(ch)[1]["death_save"]       # a Cloak of Protection counts here too
            except Exception:                                   # a sheet the rules can't read still gets its save
                plus = 0
            r = roll_dice(f"d20{plus:+d}" if plus else "d20")
            nat = r.parts[0]["dice"][0]["v"]
            conds, hp = set(sheet.conditions), 0
            if nat == 20:
                ds, hp, result = DeathSaves(), 1, "natural 20: back up with 1 HP"
                conds.discard("unconscious")
                forget_timers(s, cid, tok.id, {"unconscious"} & set(sheet.conditions))
            elif nat == 1:
                ds.failure, result = min(3, ds.failure + 2), "two failures"
            elif r.total >= 10:
                ds.success, result = ds.success + 1, "success"
            else:
                ds.failure, result = ds.failure + 1, "failure"
            if ds.success >= 3:
                ds, result = DeathSaves(stable=True), "success: stable"
            if ds.failure >= 3:
                ds.dead, result = True, f"{result}: dead"
            snap = snap_if_dynamic(s, cid, tok.scene_id, looks)
            put_sheet(ch, sheet, death_saves=ds, conditions=sorted(conds), hp=HP(current=hp, temp=sheet.hp.temp))
            s.flush()
            after = full_token(s, tok, looks)
            card = {"kind": "death", "nat": nat, "crit": nat == 20, "fumble": nat == 1, "result": result}
            payload = {"expr": r.expr, "label": f"{before['name']}: death save", "total": r.total, "text": r.text,
                       "secret": False, "parts": r.parts, "card": card}
            evs.append(as_dict(append(s, cid, user.id, "roll", payload, "all")))
            evs += token_events(s, cid, user.id, tok.id, tok.scene_id, before, after, snap, looks=looks)
            if not gm:
                evs += initiative_events(s, cid, user.id, p_before, tr, looks, g_before)
            return {"result": result, "total": r.total, "death": ds.model_dump()}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    STABILISED_BY = {"spell": "spare the dying", "kit": "a healer's kit", "medicine": "a Medicine check"}

    @r.post("/characters/{char}/stabilise")
    async def stabilise(cid: int, char: int, body: Stabilise, user: User = Depends(current_user)):
        """Make a dying character stable (T6.30, SRD 5.1 "Stabilizing a Creature"): it stops making death saves.
        A GM may call it done (spare the dying, a healer's kit); anyone with a character may try a Medicine
        check at DC 10 with it, which everyone sees in the log."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        if body.how != "medicine" and not gm:
            raise HTTPException(403, "the GM calls spare the dying or a healer's kit; try a Medicine check")
        if body.how == "medicine" and body.healer is None:
            raise HTTPException(422, "a Medicine check needs the character making it")
        looks = Looks(cid)

        def save(s):
            ch = s.get(Character, char)
            if ch is None or ch.campaign_id != cid:
                raise HTTPException(404, "no such character")
            sheet = Sheet.model_validate(ch.sheet)
            ds = sheet.death_saves
            if sheet.hp.current != 0 or ds.stable or ds.dead:
                raise HTTPException(409, f"{sheet.name} isn't dying")
            evs, total, ok = [], None, True
            if body.how == "medicine":
                healer = s.get(Character, body.healer)
                if healer is None or healer.campaign_id != cid:
                    raise HTTPException(404, "no such healer")
                if not gm and healer.owner_id != user.id:
                    raise HTTPException(403, "you make the check with a character of your own")
                if healer.id == ch.id:
                    raise HTTPException(422, "a dying character can't stabilise themselves")
                hs, d = looks.derived(healer)
                # it's an action, and a creature that can't act can't take one (SRD 5.1, Incapacitated; review N6)
                down = sorted(set(hs.conditions) & {"incapacitated", "paralyzed", "petrified", "stunned", "unconscious"})
                if (hs.hp.current or 0) <= 0 or hs.death_saves.dead or down:
                    raise HTTPException(409, f"{hs.name} can't act" + (f" ({down[0]})" if down else ""))
                mode = ((d.get("roll_modes") or {}).get("check") or {}).get("mode")
                bonus = int(d["skills"].get("medicine", 0))
                r = roll_dice(with_mode(f"d20{bonus:+d}" if bonus else "d20", mode))
                total, ok = r.total, r.total >= 10
                result = "stable" if ok else "not stable"
                card = {"kind": "check", "id": secrets.token_hex(6), "result": result}
                payload = {"expr": r.expr, "label": f"{hs.name}: Medicine to stabilise {sheet.name}", "total": r.total,
                           "text": r.text, "secret": False, "parts": r.parts, "card": card}
                if mode:
                    payload["mode"] = mode
                evs.append(as_dict(append(s, cid, user.id, "roll", payload, "all")))
                if not ok:              # a failed try doesn't stop another; the GM sees how many (review N6)
                    tries = ds.tries + 1

                    def count():
                        put_sheet(ch, sheet, death_saves=ds.model_copy(update={"tries": tries}))
                    evs += character_changed(s, cid, user.id, ch.id, count)
            if ok:
                def change():
                    put_sheet(ch, sheet, death_saves=DeathSaves(stable=True))
                evs += character_changed(s, cid, user.id, ch.id, change)
                evs.append(as_dict(append(s, cid, user.id, "note",
                                          {"text": f"{sheet.name} is stable ({STABILISED_BY[body.how]})", "char": ch.id}, "all")))
            return {"stable": ok, "total": total, "death": Sheet.model_validate(ch.sheet).death_saves.model_dump()}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/tokens/{tid}/concentration")
    async def concentrate(cid: int, tid: int, body: Concentrate, user: User = Depends(current_user)):
        """Start concentrating on a spell (ending any other), or stop (T3.16, P3-D13)."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        looks = Looks(cid)
        spell = (body.spell or "").strip() or None

        def save(s):
            tok = token_of(s, cid, tid)
            before = full_token(s, tok, looks)
            if not gm:
                visible_here(s, tok, before, user.id)
                if user.id not in before["controllers"] or tok.kind != "pc":
                    raise HTTPException(403, "you can only change your own character's concentration")
            if spell and INCAPACITATING & set(conditions_of(s, tok)):
                raise HTTPException(409, "an incapacitated creature can't concentrate")
            old = concentration_of(s, tok)

            def fn(name):
                set_concentration(s, tok, spell)
                return [note(s, cid, user.id, f"{name} stops concentrating on {old}", tok)] if old and old != spell else []
            evs = changing(s, cid, user.id, tok, looks, fn)
            after = full_token(s, tok, looks)
            return (after if gm else seen(after, user.id, Views(s, looks))), evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/initiative/end")
    async def init_end(cid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        def fn(s, tr):
            # recharge actions ready and legendary pools full for the next fight; uses today stay (review M9)
            evs = monsters_rest(s, cid, user.id, MO.end_of_combat, {e["token"] for e in tr.entries if e.get("token")})
            evs += monsters_rest(s, cid, user.id, MO.forget_lair)      # and those that left the fight early (H1)
            tr.end()
            return evs
        return await change_initiative(cid, user, True, fn)

    def leave_combat(s, cid: int, actor: int, char_ids: set[int]) -> list:
        """Inside a write: take these characters' tokens out of the running tracker, as a rest does (T4.8)."""
        st = s.get(TableState, cid)
        if st is None or not st.initiative:
            return []
        looks = Looks(cid)
        tr = Tracker(st.initiative)
        toks = {t.id for t in s.scalars(select(Token).where(Token.campaign_id == cid,
                                                            Token.character_id.in_(char_ids)))}
        gone = [e["id"] for e in tr.entries if e.get("token") in toks]
        if not gone:
            return []
        before, before_gm = player_views(s, cid, tr, looks), tr.to_dict()
        for eid in gone:
            tr.remove(eid)
        evs = skipped_notes(s, cid, actor, tr) + run_timers(s, cid, actor, tr, looks)      # review N8
        st.initiative = tr.to_dict()
        s.flush()
        return evs + initiative_events(s, cid, actor, before, tr, looks, before_gm)

    app.state.leave_combat = leave_combat

    # --- walls, doors and lights (T3.5) ---------------------------------------------------------------
    def on_map(sc: Scene, *pts) -> None:
        for p in pts:
            if p is None or not all(math.isfinite(v) for v in p) or not (0 <= p[0] <= sc.cols and 0 <= p[1] <= sc.rows):
                raise HTTPException(422, "points must be on the map")

    def apply_wall_edit(sc: Scene, w: dict, e: WallEdit) -> dict:
        segs, lights = list(w["segments"]), list(w["lights"])
        if e.op == "add":
            on_map(sc, e.a, e.b)
            if e.a == e.b:
                raise HTTPException(422, "a wall needs two different ends")
            if len(segs) >= MAX_SEGMENTS:
                raise HTTPException(422, f"a scene holds at most {MAX_SEGMENTS} walls")
            nid = max(max((x["id"] for x in segs), default=0), w.get("next_seg", 0)) + 1     # never reused (U4)
            w = {**w, "next_seg": nid}
            segs.append(W.segment(nid, e.a, e.b, e.kind or "wall", closed=e.closed is not False,
                                  locked=bool(e.locked), secret=bool(e.secret)))
        elif e.op in ("move", "set", "delete"):
            i = next((n for n, x in enumerate(segs) if x["id"] == e.id), None)
            if i is None:
                raise HTTPException(404, f"no wall {e.id}")
            if e.op == "delete":
                segs.pop(i)
            else:
                x = dict(segs[i])
                if e.op == "move":
                    on_map(sc, *(p for p in (e.a, e.b) if p is not None))
                    x["a"], x["b"] = list(e.a or x["a"]), list(e.b or x["b"])
                    if x["a"] == x["b"]:
                        raise HTTPException(422, "a wall needs two different ends")
                for k in ("kind", "closed", "locked", "secret"):
                    if getattr(e, k) is not None:
                        x[k] = getattr(e, k)
                segs[i] = x
        elif e.op == "add_light":
            on_map(sc, (e.x, e.y) if e.x is not None and e.y is not None else None)
            if e.dim is None:
                raise HTTPException(422, "a light needs its dim radius in feet")
            if len(lights) >= MAX_LIGHTS:
                raise HTTPException(422, f"a scene holds at most {MAX_LIGHTS} lights")
            nid = max(max((x["id"] for x in lights), default=0), w.get("next_light", 0)) + 1
            w = {**w, "next_light": nid}
            lights.append(W.light(nid, e.x, e.y, e.dim, e.bright, e.color or "#ffffff"))
        else:
            i = next((n for n, x in enumerate(lights) if x["id"] == e.id), None)
            if i is None:
                raise HTTPException(404, f"no light {e.id}")
            if e.op == "delete_light":
                lights.pop(i)
            else:
                x = dict(lights[i])
                if e.x is not None or e.y is not None:
                    on_map(sc, (e.x if e.x is not None else x["x"], e.y if e.y is not None else x["y"]))
                    x["x"], x["y"] = (e.x if e.x is not None else x["x"]), (e.y if e.y is not None else x["y"])
                dim = e.dim if e.dim is not None else x["dim"]
                lights[i] = W.light(x["id"], x["x"], x["y"], dim,
                                    e.bright if e.bright is not None else min(x["bright"], dim), e.color or x["color"])
        return {**w, "segments": segs, "lights": lights}

    async def change_walls(cid: int, sid: int, user: User, fn, kind: str, payload) -> dict:
        looks = Looks(cid)

        def save(s):
            sc = scene_of(s, cid, sid)
            snap = snapshot(s, cid, sid, looks)
            w, extra = fn(s, sc, W.normalize(sc.walls))
            sc.walls = W.bump(w)
            evs = [as_dict(append(s, cid, user.id, kind, {"scene": sid, **payload(extra)}, "gm"))]
            return sc.walls, evs + scene_notices(s, cid, user.id, sid, snap, looks)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/scenes/{sid}/walls")
    async def edit_walls(cid: int, sid: int, body: WallEdits, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        for e in body.edits:
            if e.color is not None and not COLOR.match(e.color):
                raise HTTPException(422, "colours are #rrggbb")

        def fn(s, sc, w):
            for e in body.edits:
                w = apply_wall_edit(sc, w, e)
            return w, None
        return await change_walls(cid, sid, user, fn, "walls.changed", lambda _: {})

    @r.post("/scenes/{sid}/doors/{did}")
    async def use_door(cid: int, sid: int, did: int, body: DoorEdit, user: User = Depends(current_user)):
        """GMs open and close any door. A player opens or closes a door they can see, standing within 5 ft of
        it, unless it's locked."""
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def fn(s, sc, w):
            i = next((n for n, x in enumerate(w["segments"]) if x["id"] == did and x["kind"] == "door"), None)
            door = w["segments"][i] if i is not None else None
            if not gm:
                if door is None or door["secret"] or shown_scene_id(s, cid, user.id) != sid:
                    raise HTTPException(404, "no such door")
                views = Views(s, Looks(cid))
                view = views.get(sid, user.id)
                line = PV.LineString([door["a"], door["b"]])
                if not PV.door_seen(view.geom, door):
                    raise HTTPException(404, "no such door")
                near = [t for t in PV.eyes(views.tokens(sid), user.id)
                        if line.distance(PV.Point(PV.centre(t))) <= (t["size"] or 1) / 2 + 1 + 1e-6]
                if not near:
                    raise HTTPException(422, "stand next to the door to open or close it")
                if door["locked"]:
                    raise HTTPException(409, "the door is locked")
            elif door is None:
                raise HTTPException(404, "no such door")
            segs = list(w["segments"])
            segs[i] = {**door, "closed": body.closed}
            return {**w, "segments": segs}, door
        await change_walls(cid, sid, user, fn, "door.changed",
                           lambda d: {"id": did, "closed": body.closed})
        return {"id": did, "closed": body.closed}

    # --- fog ------------------------------------------------------------------------------------------
    @r.post("/scenes/{sid}/fog")
    async def edit_fog(cid: int, sid: int, body: FogEdit, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if body.model_dump(exclude_none=True) == {}:
            raise HTTPException(422, "nothing to change")                                         # F8
        for r_ in (body.reveal, body.hide):
            if r_ is not None and not all(math.isfinite(v) and abs(v) < 1e4 for v in r_):
                raise HTTPException(422, "rectangles are four numbers on the map")
            if r_ is not None and (r_[0] == r_[2] or r_[1] == r_[3]):
                raise HTTPException(422, "a rectangle needs some width and height")               # F7

        def save(s):
            sc = scene_of(s, cid, sid)
            f = dict(sc.fog or F.empty())
            if body.enabled is not None:
                f["enabled"] = body.enabled
            if body.all == "reveal":
                f = F.reveal_all(f, sc.cols, sc.rows)
            elif body.all == "hide":
                f = F.hide_all(f)
            try:
                if body.reveal is not None:
                    f = F.reveal(f, body.reveal)
                if body.hide is not None:
                    f = F.hide(f, body.hide)
            except F.FogTooDetailed as e:
                raise HTTPException(422, str(e))
            sc.fog = {"enabled": bool(f.get("enabled")), "revealed": f.get("revealed"), "rev": f.get("rev")}
            evs = [as_dict(append(s, cid, user.id, "fog.changed", {"scene": sid}, "gm")), table_notice(s, cid, user.id)]
            return {"fog": sc.fog}, evs
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    # --- drawings -------------------------------------------------------------------------------------
    @r.post("/scenes/{sid}/drawings")
    async def draw(cid: int, sid: int, body: NewDrawing, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        if body.layer == "gm" and not gm:
            raise HTTPException(403, "only GMs draw on the GM layer")
        if not COLOR.match(body.color):
            raise HTTPException(422, "colours are #rrggbb")

        def save(s):
            sc = scene_of(s, cid, sid)
            if not gm and shown_scene_id(s, cid, user.id) != sid:
                raise HTTPException(404, "no such scene")
            for x, y in body.points:
                if not (math.isfinite(x) and math.isfinite(y)) or not (-1 <= x <= sc.cols + 1 and -1 <= y <= sc.rows + 1):
                    raise HTTPException(422, "points must be on the map")
            if len(sc.drawings or []) >= MAX_DRAWINGS:
                raise HTTPException(422, f"a scene holds at most {MAX_DRAWINGS} drawings; clear some first")
            if not gm and sum(1 for x in (sc.drawings or []) if x.get("by") == user.id) >= MAX_DRAWINGS_EACH:
                raise HTTPException(422, f"you have {MAX_DRAWINGS_EACH} drawings here; erase some first")   # K4
            d = {"id": secrets.token_hex(4), "by": user.id, "layer": body.layer, "color": body.color,
                 "width": body.width, "points": [[round(x, 3), round(y, 3)] for x, y in body.points]}
            sc.drawings = [*(sc.drawings or []), d]
            evs = [as_dict(append(s, cid, user.id, "drawing.added", {"scene": sid, "drawing": d}, "gm"))]
            if body.layer == "token" and F.lit_points(sc.fog, d["points"]):      # nothing to say about fog (F8)
                evs.append(table_notice(s, cid, user.id))
            return d, evs
        d, evs = await db.write(save)
        await emit(cid, evs)
        return d

    @r.delete("/scenes/{sid}/drawings/{did}")
    async def erase(cid: int, sid: int, did: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def save(s):
            sc = scene_of(s, cid, sid)
            d = next((x for x in (sc.drawings or []) if x.get("id") == did), None)
            if d is None or (not gm and (d.get("layer") != "token" or shown_scene_id(s, cid, user.id) != sid)):
                raise HTTPException(404, "no such drawing")
            if not gm and d.get("by") != user.id:
                raise HTTPException(403, "you can erase only your own drawings")
            sc.drawings = [x for x in sc.drawings if x.get("id") != did]
            evs = [as_dict(append(s, cid, user.id, "drawing.removed", {"scene": sid, "id": did}, "gm"))]
            if d.get("layer") == "token" and F.lit_points(sc.fog, d.get("points", [])):
                evs.append(table_notice(s, cid, user.id))
            return evs
        await emit(cid, await db.write(save))
        return {"ok": True}

    @r.delete("/scenes/{sid}/drawings")
    async def erase_all(cid: int, sid: int, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            sc = scene_of(s, cid, sid)
            sc.drawings = []
            return [as_dict(append(s, cid, user.id, "drawings.cleared", {"scene": sid}, "gm")),
                    table_notice(s, cid, user.id)]
        await emit(cid, await db.write(save))
        return {"ok": True}

    # --- templates (T3.12) ----------------------------------------------------------------------------
    def viewer_templates(s, cid: int, sc: Scene, uid: int, gm: bool) -> list[dict]:
        looks = Looks(cid)
        views = Views(s, looks)
        if gm:
            toks = [full_token(s, tok, looks, views) for tok in
                    s.scalars(select(Token).where(Token.scene_id == sc.id).order_by(Token.id))]
            return templates_for(sc, toks, None, None)
        view = views.get(sc.id, uid)
        toks = [p for t in views.tokens(sc.id) for p in [project_token(t, False, uid, view)] if p]
        known_view = PV.View(known(s, sc, uid, view)[0]) if sc.vision == "dynamic" else view
        return templates_for(sc, toks, uid, known_view)

    def template_events(s, cid: int, actor: int, sid: int, t: dict | None, tid: str) -> list:
        ev = ("template.changed", {"scene": sid, "template": t}) if t else ("template.removed", {"scene": sid, "id": tid})
        return [as_dict(append(s, cid, actor, ev[0], ev[1], "gm")), table_notice(s, cid, actor)]

    def checked_template(sc: Scene, t: dict) -> dict:
        try:
            out = TP.clean(t, sc.cols, sc.rows)
        except ValueError as e:
            raise HTTPException(422, str(e)) from None
        if not COLOR.match(t.get("color") or ""):
            raise HTTPException(422, "colours are #rrggbb")
        return {**out, "color": t["color"]}

    @r.post("/scenes/{sid}/templates")
    async def place_template(cid: int, sid: int, body: NewTemplate, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def save(s):
            sc = scene_of(s, cid, sid)
            if not gm and shown_scene_id(s, cid, user.id) != sid:
                raise HTTPException(404, "no such scene")
            t = checked_template(sc, body.model_dump())
            have = list(sc.templates or [])
            if len(have) >= MAX_TEMPLATES:
                raise HTTPException(422, f"a scene holds at most {MAX_TEMPLATES} templates; clear some first")
            if not gm and sum(1 for x in have if x.get("by") == user.id) >= MAX_TEMPLATES_EACH:
                raise HTTPException(422, f"you have {MAX_TEMPLATES_EACH} templates here; remove some first")
            t = {"id": secrets.token_hex(4), "by": user.id, **t}
            sc.templates = [*have, t]
            s.flush()
            mine = next(x for x in viewer_templates(s, cid, sc, user.id, gm) if x["id"] == t["id"])
            return mine, template_events(s, cid, user.id, sid, t, t["id"])
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def own_template(s, cid: int, sid: int, tid: str, uid: int, gm: bool) -> tuple[Scene, dict]:
        sc = scene_of(s, cid, sid)
        t = next((x for x in (sc.templates or []) if x.get("id") == tid), None)
        # another player's template answers like a missing one, so ids don't tell (review C16)
        if t is None or (not gm and (shown_scene_id(s, cid, uid) != sid or t.get("by") != uid)):
            raise HTTPException(404, "no such template")
        return sc, t

    @r.patch("/scenes/{sid}/templates/{tid}")
    async def move_template(cid: int, sid: int, tid: str, body: TemplateEdit, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def save(s):
            sc, t = own_template(s, cid, sid, tid, user.id, gm)
            new = {**t, **body.model_dump(exclude_none=True)}
            new = {"id": t["id"], "by": t["by"], **checked_template(sc, new)}
            sc.templates = [new if x.get("id") == tid else x for x in sc.templates]
            s.flush()
            mine = next(x for x in viewer_templates(s, cid, sc, user.id, gm) if x["id"] == tid)
            return mine, template_events(s, cid, user.id, sid, new, tid)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.delete("/scenes/{sid}/templates/{tid}")
    async def remove_template(cid: int, sid: int, tid: str, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM

        def save(s):
            sc, _ = own_template(s, cid, sid, tid, user.id, gm)
            sc.templates = [x for x in sc.templates if x.get("id") != tid]
            return template_events(s, cid, user.id, sid, None, tid)
        await emit(cid, await db.write(save))
        return {"ok": True}

    # --- group saves (T3.13, P3-D9) ---------------------------------------------------------------------
    def save_bonus(s, tok: Token, ability: str, looks) -> int:
        if tok.kind == "pc" and tok.character_id is not None:
            ch = s.get(Character, tok.character_id)
            try:
                return derive(Sheet.model_validate(ch.sheet), looks.get())["saves"][ability]
            except Exception:
                return 0
        if tok.kind == "monster":
            return SV.monster_bonus(monster_data(tok.campaign_id, tok.monster, looks), ability)
        return 0

    def roll_save(e: dict, dc: int, mode: str = "normal") -> None:
        r = roll_dice(SV.expr(e["bonus"], mode))
        e["roll"] = {"total": r.total, "expr": r.expr, "text": r.text[:200]}
        e["success"] = r.total >= dc

    def pc_controllers(s, tok: Token) -> set[int]:
        ctrl = set(tok.controllers or [])
        if tok.character_id is not None and (ch := s.get(Character, tok.character_id)) is not None:
            ctrl.add(ch.owner_id)
        return ctrl

    def save_view(s, cid: int, sv: dict, uid: int | None, seen_now: dict | None = None) -> dict | None:
        """A save as GMs see it, or as player `uid` does: the tokens they can see, with each one's success
        or failure, and the numbers only for PCs (P3-D9). None when they see none of its tokens, so a save
        on hidden things doesn't show its label, DC or damage (review C4)."""
        if uid is None:                         # GMs: Legendary Resistance uses left, counted now (review M10)
            out = {**sv, "entries": [dict(e) for e in sv["entries"]]}
            for e in out["entries"]:
                if e.get("lr") is not None:
                    tok = s.get(Token, e["token"])
                    left = resistance_left(tok, MO.features(monster_data(cid, tok.monster, Looks(cid)))) \
                        if tok is not None and tok.kind == "monster" else 0
                    if left > 0:
                        e["lr"] = left
                    else:
                        e.pop("lr")
            return out
        if sv.get("gm_only"):
            return None
        seen_now = seen_tokens(s, cid, uid) if seen_now is None else seen_now
        out = {k: v for k, v in sv.items() if k not in ("entries", "link")}
        if out.get("damage"):                   # the amount, not the monster's dice or roll (review M2)
            shown = lambda d: {k: v for k, v in d.items() if k in ("amount", "type", "magical")}
            dmg = out["damage"]
            out["damage"] = {**shown(dmg), **({"parts": [shown(p) for p in dmg["parts"]]} if dmg.get("parts") else {})}
        out["entries"] = []
        for e in sv["entries"]:
            t = seen_now.get(e["token"])
            if t is None:
                continue
            pe = {"token": e["token"], "name": t["name"], "kind": e["kind"], "success": e["success"]}
            if e["kind"] == "pc":
                tok = s.get(Token, e["token"])
                pe.update(roll=e["roll"], applied=e["applied"],
                          can_roll=e["roll"] is None and uid in pc_controllers(s, tok))
                if e.get("advantage"):
                    pe["advantage"] = True
            if e.get("cover"):
                pe["cover"] = e["cover"]
            if e.get("condition") and e["condition"] != "immune":     # an immunity is stat block data (M3)
                pe["condition"] = e["condition"]
            out["entries"].append(pe)
        return out if out["entries"] else None

    def save_events(s, cid: int, actor: int, sv: dict, removed: bool = False) -> list:
        ev = ("save.removed", {"id": sv["id"]}) if removed else ("save.changed", {"save": sv})
        return [as_dict(append(s, cid, actor, ev[0], ev[1], "gm")), table_notice(s, cid, actor)]

    def find_save(st, sid: str) -> dict:
        sv = next((x for x in ((st.saves if st else None) or []) if x.get("id") == sid), None)
        if sv is None:
            raise HTTPException(404, "no such save")
        return sv

    def store_save(st, sv: dict) -> list[dict]:
        """Store a save; returns the oldest ones dropped to stay within KEEP_SAVES (review C12)."""
        have = list(st.saves or [])
        if any(x.get("id") == sv["id"] for x in have):
            st.saves = [sv if x.get("id") == sv["id"] else x for x in have]
            return []
        allx = [*have, sv]
        if len(allx) <= KEEP_SAVES:
            st.saves = allx
            return []

        def keep(x) -> int:
            """What goes first: a save that's done with, then a player's spell, then the GM's own (review R8), and
            an unrolled concentration or save-ends check last (D8)."""
            unrolled = any(e["roll"] is None for e in x["entries"])
            if x.get("link"):
                return 3 if unrolled else 0
            if not unrolled and (not (x.get("damage") or x.get("condition"))
                                 or all(e["applied"] is not None for e in x["entries"])):
                return 0
            return 1 if x.get("cast") else 2
        order = sorted(range(len(allx) - 1), key=lambda i: (keep(allx[i]), i))
        drop = set(order[:len(allx) - KEEP_SAVES])
        st.saves = [x for i, x in enumerate(allx) if i not in drop]
        return [x for i, x in enumerate(allx) if i in drop]

    def resistance_left(tok: Token, f: dict) -> int:
        if not f["resistance"]:
            return 0
        return f["resistance"] - (tok.monster_state or {}).get("used", {}).get(f["resistance_key"], 0)

    def auto_fail(s, tok: Token, ability: str, e: dict) -> bool:
        """A Str or Dex save a creature fails on its own while paralyzed, petrified, stunned or unconscious (SRD 5.1,
        Conditions): the entry is settled as a failure, with the condition that did it."""
        _, auto = MO.save_mode(conditions_of(s, tok), ability)
        if auto:
            e["roll"], e["success"] = {"auto": auto, "text": f"fails automatically ({auto})"}, False
        return bool(auto)

    def roll_save_damage(damage: list[dict]) -> dict | None:
        """A save's damage, its dice rolled here once for everyone in it and never a heal (review M5). One type is
        {amount, type?, dice?, roll?, magical}; several (review R18) are those under `parts`, with their total."""
        out = []
        for d in damage:
            if d.get("dice") is not None:
                r = roll_dice(d["dice"])
                d = {**d, "amount": max(0, r.total), "roll": r.text[:200]}
            out.append(d)
        if len(out) < 2:
            return out[0] if out else None
        return {"amount": sum(d["amount"] for d in out), "magical": all(d.get("magical") for d in out), "parts": out}

    def new_save(s, cid: int, actor: int, toks: list[Token], ability: str, dc: int, label: str, looks,
                 half: bool = False, damage: dict | None = None, link: dict | None = None,
                 gm_only: bool = False, tr: Tracker | None = None, condition: str | None = None,
                 advantage: set[int] = frozenset(), cover: dict | None = None, cast: bool = False) -> tuple[dict, list]:
        """Make and store a save; monsters roll at once (P3-D9) and a linked save settles (P3-D11). A monster
        rolls with the mode its conditions and the GM's advantage tick give it, and fails a Str or Dex save
        on its own while paralyzed, petrified, stunned or unconscious; a failure it could turn into a success
        with Legendary Resistance says how many uses are left, for GMs (T6.27, T6.28)."""
        entries = []
        for tok in toks:
            full = full_token(s, tok, looks)
            e = {"token": tok.id, "name": full["name"], "kind": tok.kind,
                 "bonus": save_bonus(s, tok, ability, looks), "roll": None, "success": None, "applied": None}
            if (cover or {}).get(tok.id):             # half or three-quarters cover on a Dex save (T6.29)
                e["cover"] = cover[tok.id]
                e["bonus"] += A.cover_bonus(e["cover"])
            if tok.kind == "monster":             # monsters roll where their numbers live (P3-D9)
                mode, auto = MO.save_mode(conditions_of(s, tok), ability, tok.id in advantage,
                                          int((tok.monster_state or {}).get("exhaustion") or 0))
                if auto:
                    e["roll"], e["success"] = {"auto": auto, "text": f"fails automatically ({auto})"}, False
                else:
                    roll_save(e, dc, mode)
                if mode != "normal":
                    e["mode"] = mode
                if e["success"] is False and not link:
                    left = resistance_left(tok, MO.features(monster_data(cid, tok.monster, looks)))
                    if left > 0:
                        e["lr"] = left
            else:
                if tok.id in advantage:
                    e["advantage"] = True
                auto_fail(s, tok, ability, e)          # a PC that can't act fails at once too (review M14)
            entries.append(e)
        sv = {"id": secrets.token_hex(4), "by": actor, "ability": ability, "dc": dc, "label": label, "half": half,
              "damage": damage, "entries": entries}
        if condition:
            sv["condition"] = condition
        if link:
            sv["link"] = link
        if gm_only:
            sv["gm_only"] = True
        if cast:
            sv["cast"] = True
        evs = settle(s, cid, actor, sv, looks, tr)
        dropped = store_save(state(s, cid), sv)
        gone = [ev for old in dropped for ev in save_events(s, cid, actor, old, removed=True)]
        return sv, evs + gone + save_events(s, cid, actor, sv)

    @r.post("/saves")
    async def ask_save(cid: int, body: SaveAsk, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)
        if body.ability not in SV.ABILITIES:
            raise HTTPException(422, f"an ability is one of {', '.join(SV.ABILITIES)}")
        damage = body.damage if isinstance(body.damage, list) else [body.damage] if body.damage else []
        if any(d.type is not None and d.type not in DMG.TYPES for d in damage):
            raise HTTPException(422, f"a damage type is one of {', '.join(DMG.TYPES)}")
        if (body.tokens is None) == (body.template is None) or (body.tokens is not None and not body.tokens):
            raise HTTPException(422, "pick the tokens, or a template")
        for d in damage:
            if (d.amount is None) == (d.dice is None):
                raise HTTPException(422, "a save's damage is an amount or dice")
            if d.dice is not None:
                try:
                    parse_dice(d.dice)
                except DiceError as e:
                    raise HTTPException(422, f"the save's damage: {e}")
        if body.condition is not None and body.condition not in MO._SAVE_CONDITIONS:
            raise HTTPException(422, f"a condition is one of {', '.join(MO._SAVE_CONDITIONS)}")
        looks = Looks(cid)

        def save(s):
            if body.template is not None:
                sc = scene_of(s, cid, body.scene) if body.scene is not None else None
                t = next((x for x in ((sc.templates if sc else None) or []) if x.get("id") == body.template), None)
                if t is None:
                    raise HTTPException(404, "no such template")
                toks = [full_token(s, k, looks) for k in
                        s.scalars(select(Token).where(Token.scene_id == sc.id).order_by(Token.id))]
                ids = TP.caught(t, toks, W.blocking(W.normalize(sc.walls), "move"))
                if not ids:
                    raise HTTPException(422, "the template catches no one")
                if len(ids) > MAX_SAVE_TOKENS:
                    raise HTTPException(422, f"the template catches {len(ids)}; a save takes at most {MAX_SAVE_TOKENS}")
            else:
                ids = list(dict.fromkeys(body.tokens))
            toks = [token_of(s, cid, tid) for tid in ids]
            if set(body.advantage) - set(ids):
                raise HTTPException(422, "advantage is ticked for tokens in the save")
            if set(body.cover) - set(ids):
                raise HTTPException(422, "cover is set for tokens in the save")
            if body.cover and body.ability != "dex":
                raise HTTPException(422, "cover helps Dex saves only")
            evs = []
            if body.source is not None:            # the action is spent, or the save is refused (T6.28)
                src, _, f = monster_token(s, cid, body.source.token, looks)
                evs += spend(s, cid, user.id, src, f, "use", body.source.action, looks, body.source.slot)
            dmg = roll_save_damage([d.model_dump(exclude_none=True) for d in damage])
            sv, more = new_save(s, cid, user.id, toks, body.ability, body.dc, body.label, looks, half=body.half,
                                damage=dmg, condition=body.condition, advantage=set(body.advantage), cover=body.cover)
            return sv, evs + more
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def cast_scene(s, cid: int, char_id: int) -> int | None:
        """The scene a character casts on (review R7): where its token is, and with tokens on several, the scene its
        player is shown, else the newest token's. None when it has no token."""
        toks = s.scalars(select(Token).where(Token.campaign_id == cid, Token.character_id == char_id)
                         .order_by(Token.id)).all()
        if not toks:
            return None
        shown = shown_scene_id(s, cid, s.get(Character, char_id).owner_id)
        return shown if shown in {t.scene_id for t in toks} else toks[-1].scene_id

    def cast_tokens(s, cid: int, uid: int, gm: bool, char_id: int) -> list[dict]:
        """The tokens a cast may be aimed at, as this caster sees them (review R7)."""
        sid = cast_scene(s, cid, char_id)
        if not gm:
            return [{"id": t["id"], "name": t["name"], "hidden": False} for t in seen_tokens(s, cid, uid).values()
                    if sid is None or t["scene"] == sid]
        sid = sid if sid is not None else (st.scene_id if (st := s.get(TableState, cid)) else None)
        looks = Looks(cid)
        return [{"id": t.id, "name": full_token(s, t, looks)["name"], "hidden": bool(t.hidden)}
                for t in s.scalars(select(Token).where(Token.scene_id == sid).order_by(Token.id))] if sid is not None else []

    def cast_from(s, cid: int, uid: int, gm: bool, char_id: int, ids: list[int]) -> int | None:
        """Check a cast's targets, each seen by the caster and all on the scene it casts on (one scene, for a caster
        with no token), and give the caster's own token there, so its conditions count on the attack (review R12)."""
        scenes = set()
        for tid in ids:
            if target_of(s, cid, uid, gm, tid) is None:
                raise HTTPException(409, "no such target")
            scenes.add(s.get(Token, tid).scene_id)
        sid = cast_scene(s, cid, char_id)
        if len(scenes) > 1 or (sid is not None and scenes - {sid}):
            raise HTTPException(409, "a spell's targets are on the caster's scene")
        mine = s.scalar(select(Token.id).where(Token.scene_id == sid, Token.character_id == char_id).order_by(Token.id)) \
            if sid is not None else None
        return mine if mine is not None and (gm or mine in seen_tokens(s, cid, uid)) else None
    app.state.cast_tokens, app.state.cast_from = cast_tokens, cast_from

    def spell_save(s, cid: int, actor: int, ids: list[int], spec: dict, gm: bool) -> list:
        """A save a spell cast at tokens asks (T6.70), through the group-save machinery: the spell's damage is
        rolled once here, as the GM's dice would be, and monsters roll their saves at once. The caster has
        already been checked to see every token."""
        looks = Looks(cid)
        toks = [token_of(s, cid, tid) for tid in ids]
        got = spec.get("damage")
        dmg = roll_save_damage(got if isinstance(got, list) else [got] if got else [])
        _, evs = new_save(s, cid, actor, toks, spec["ability"], spec["dc"], spec["label"][:80], looks,
                          half=spec["half"], damage=dmg, cast=not gm)
        return evs
    app.state.spell_save = spell_save

    @r.post("/saves/{sid}/roll")
    async def roll_saving_throw(cid: int, sid: str, body: SaveRoll, user: User = Depends(current_user)):
        m = require_role(app, user, cid, ("dm", "codm", "player"))
        gm = m.role in GM
        if body.mode not in SV.MODES:
            raise HTTPException(422, f"a roll is one of {', '.join(SV.MODES)}")

        def save(s):
            st = state(s, cid)
            sv = json.loads(json.dumps(find_save(st, sid)))
            if not gm:                  # before saying anything about the entry, hidden or not (review C2)
                tok = s.get(Token, body.token)
                if tok is None or tok.campaign_id != cid or tok.kind != "pc" or \
                        user.id not in pc_controllers(s, tok) or body.token not in seen_tokens(s, cid, user.id):
                    raise HTTPException(403, "players roll only their own characters' saves")
            e = next((x for x in sv["entries"] if x["token"] == body.token), None)
            if e is None:
                raise HTTPException(404, "that token isn't in this save")
            if e["roll"] is not None:
                raise HTTPException(409, "that save has been rolled")
            mode = body.mode
            if e.get("advantage"):                  # the GM's tick (T6.27), against the roller's own choice
                mode = {"normal": "advantage", "disadvantage": "normal"}.get(mode, mode)
            tok = s.get(Token, body.token)
            if tok is None or not auto_fail(s, tok, sv["ability"], e):     # stunned since it was asked (M14)
                roll_save(e, sv["dc"], mode)
            more = settle(s, cid, user.id, sv, Looks(cid))
            store_save(st, sv)
            return save_view(s, cid, sv, None if gm else user.id), more + save_events(s, cid, user.id, sv)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.post("/saves/{sid}/apply")
    async def apply_save(cid: int, sid: str, user: User = Depends(current_user)):
        """Damage for every rolled entry not yet applied: in full on a failure, halved (or none) on a
        success, then through each token's defences. A save's condition goes on each token that failed,
        unless it's immune (T6.27)."""
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def save(s):
            st = state(s, cid)
            sv = json.loads(json.dumps(find_save(st, sid)))
            dmg, cond = sv.get("damage"), sv.get("condition")
            if not dmg and not cond:
                raise HTTPException(422, "this save has no damage or condition")
            todo = [e for e in sv["entries"] if e["roll"] is not None and e["applied"] is None]
            if not todo:
                raise HTTPException(409, "nothing to apply: every rolled save has been applied")
            evs = []
            for e in todo:
                tok = s.get(Token, e["token"])
                before = full_token(s, tok, looks) if tok is not None and tok.campaign_id == cid else None
                e["applied"] = 0
                if before is None:
                    continue
                if dmg and before["hp"] is not None:
                    kinds = dmg.get("parts") or [dmg]             # one stored with a single type has no parts
                    took = SV.parts_taken([p["amount"] for p in kinds], e["success"], sv["half"])
                    parts = [(n, p.get("type"), bool(p.get("magical"))) for n, p in zip(took, kinds)]
                    _, e["applied"], _, _, more = hurt(s, cid, user.id, tok, before, sum(took), None, False, None, looks,
                                                       parts=parts)
                    evs += more
                if cond and e["success"] is False:
                    evs += put_condition(s, cid, user.id, tok, cond, looks, e)
            store_save(st, sv)
            return sv, evs + save_events(s, cid, user.id, sv)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    def immune(s, tok: Token, cond: str, looks) -> bool:
        return tok.kind == "monster" and MO.immune_to(monster_data(tok.campaign_id, tok.monster, looks), cond)

    def put_condition(s, cid: int, actor: int, tok: Token, cond: str, looks, e: dict) -> list:
        """A failed save's condition on a token, unless it's immune; `e` (the save entry) notes which."""
        if immune(s, tok, cond, looks):
            e["condition"] = "immune"
            return []
        e["condition"] = cond
        if cond in conditions_of(s, tok):
            return []
        return changing(s, cid, actor, tok, looks,
                        lambda name: set_conditions(s, cid, actor, tok, set(conditions_of(s, tok)) | {cond}, name))

    class Resist(BaseModel):
        model_config = {"extra": "forbid"}
        token: int = Field(ge=1, le=2**31 - 1)

    @r.post("/saves/{sid}/legendary")
    async def legendary_resistance(cid: int, sid: str, body: Resist, user: User = Depends(current_user)):
        """The GM's choice for a monster that failed a save (T6.28): Legendary Resistance makes it a success and
        spends a use."""
        require_role(app, user, cid, GM)
        looks = Looks(cid)

        def save(s):
            st = state(s, cid)
            sv = json.loads(json.dumps(find_save(st, sid)))
            e = next((x for x in sv["entries"] if x["token"] == body.token), None)
            if e is None:
                raise HTTPException(404, "that token isn't in this save")
            tok, _, f = monster_token(s, cid, body.token, looks)
            if not f["resistance"]:
                raise HTTPException(422, f"{e['name']} has no Legendary Resistance")
            if e["success"] is not False:
                raise HTTPException(409, "that save didn't fail")
            if e["applied"] is not None:
                raise HTTPException(409, "that save has been applied")
            if sv.get("link"):
                raise HTTPException(409, "that save has settled already")
            evs = spend(s, cid, user.id, tok, f, "use", f["resistance_key"], looks)
            e.update(success=True, lr_used=True)
            e.pop("lr", None)
            left = resistance_left(tok, f)
            evs.append(note(s, cid, user.id, f"{e['name']} uses Legendary Resistance and succeeds ({left} left)", tok))
            store_save(st, sv)
            return sv, evs + save_events(s, cid, user.id, sv)
        out, evs = await db.write(save)
        await emit(cid, evs)
        return out

    @r.delete("/saves/{sid}")
    async def dismiss_save(cid: int, sid: str, user: User = Depends(current_user)):
        require_role(app, user, cid, GM)

        def save(s):
            st = state(s, cid)
            sv = find_save(st, sid)
            st.saves = [x for x in st.saves if x.get("id") != sid]
            return save_events(s, cid, user.id, sv, removed=True)
        await emit(cid, await db.write(save))
        return {"ok": True}

    return r
