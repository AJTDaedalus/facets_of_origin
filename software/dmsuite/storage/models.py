"""SQLAlchemy models. Live state only: authored campaign content stays in files (DESIGN D-S2)."""
from datetime import datetime, timezone

from sqlalchemy import JSON, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class KeyValue(Base):
    """Small server-wide values, such as the JWT signing secret."""
    __tablename__ = "kv"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


# KeyValue rows that belong to one campaign are keyed "<prefix>:<campaign id>" or "<prefix>:<campaign id>:<more>"
# (T6.64). Deleting a campaign deletes them by these prefixes, so a new prefix must be listed here; a test scans
# the code for campaign keys that aren't.
CAMPAIGN_KEYS = ("audio", "calendar", "clock-minutes", "dawn", "hp-undo", "journal", "macros", "plan-ticks",
                 "quests", "recap-published", "rest", "timer-apps", "timers", "travel", "weather")
CAMPAIGN_KEYS_WITH_TAIL = ("hp-undo", "journal", "macros", "plan-ticks", "recap-published")


def campaign_of_key(key: str) -> int | None:
    """The campaign a KeyValue row belongs to, by its key, or None for a server-wide one."""
    prefix, _, rest = str(key).partition(":")
    n = rest.split(":", 1)[0]
    return int(n) if prefix in CAMPAIGN_KEYS and n.isdecimal() else None


class User(Base):
    __tablename__ = "user"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(100))
    is_admin: Mapped[bool] = mapped_column(default=False)
    token_epoch: Mapped[int] = mapped_column(Integer, default=0)
    """Bumped on logout; tokens carry the epoch they were issued in, so logout ends every session."""
    created: Mapped[datetime] = mapped_column(default=now)


class Campaign(Base):
    __tablename__ = "campaign"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    folder: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(default=now)


ROLES = ("dm", "codm", "player", "spectator")


class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (UniqueConstraint("user_id", "campaign_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))


class Invite(Base):
    __tablename__ = "invite"
    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(16))
    created_by: Mapped[int] = mapped_column(ForeignKey("user.id"))
    expires: Mapped[datetime] = mapped_column()
    used_by: Mapped[int | None] = mapped_column(ForeignKey("user.id"), default=None)


class Event(Base):
    """One change at the table, in order. `audience` is "all", "gm", or "gm+<user id>" (DESIGN D-S3, D-S4)."""
    __tablename__ = "event"
    __table_args__ = (UniqueConstraint("campaign_id", "seq"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    seq: Mapped[int] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(default=now)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("user.id"), default=None)
    type: Mapped[str] = mapped_column(String(40))
    audience: Mapped[str] = mapped_column(String(40), default="all")
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    # the number of the session running when it was written, if any (T4.1, P4-D1). A session's number never
    # changes, and only a planned session (which has no events) can be deleted.
    session: Mapped[int | None] = mapped_column(Integer, default=None)


class GameSession(Base):
    """One game night (T4.1, P4-D1). At most one per campaign is `running`, enforced by a partial unique index.
    `date_start` and `date_end` are the in-world dates, written year-month-day."""
    __tablename__ = "game_session"
    __table_args__ = (UniqueConstraint("campaign_id", "number"),
                      Index("one_running_session", "campaign_id", unique=True,
                            sqlite_where=text("status = 'running'")))
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(10), default="planned")
    started: Mapped[datetime | None] = mapped_column(default=None)
    ended: Mapped[datetime | None] = mapped_column(default=None)
    date_start: Mapped[str | None] = mapped_column(String(20), default=None)
    date_end: Mapped[str | None] = mapped_column(String(20), default=None)


class Character(Base):
    """A player character. `sheet` holds what the player decides; everything derived is recomputed by the
    server on every read (DESIGN D-S7). `version` guards against two edits overwriting each other."""
    __tablename__ = "character"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    owner_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    sheet: Mapped[dict] = mapped_column(JSON, default=dict)
    version: Mapped[int] = mapped_column(Integer, default=1)
    updated: Mapped[datetime] = mapped_column(default=now)


class Reveal(Base):
    """A codex entry (secret is None) or one of its secret blocks, revealed to the table."""
    __tablename__ = "reveal"
    __table_args__ = (UniqueConstraint("campaign_id", "path", "secret"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(300))
    secret: Mapped[str | None] = mapped_column(String(60), default=None)
    by: Mapped[int | None] = mapped_column(ForeignKey("user.id"), default=None)
    ts: Mapped[datetime] = mapped_column(default=now)


class Asset(Base):
    """An image stored by hash under the data folder (DECISIONS P2-D5), and the campaign it belongs to."""
    __tablename__ = "asset"
    __table_args__ = (UniqueConstraint("campaign_id", "hash"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    hash: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(20))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    created: Mapped[datetime] = mapped_column(default=now)


class Scene(Base):
    """A map on the table. Sizes in pixels; `cols` and `rows` in squares. `walls` keeps the .dd2vtt's line of
    sight, portals and lights for Phase 3; `drawings` and `fog` are live table state."""
    __tablename__ = "scene"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(80))
    asset: Mapped[str] = mapped_column(String(64))
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    grid: Mapped[float] = mapped_column()                                # pixels a square; fractions allowed (T6.38)
    cols: Mapped[float] = mapped_column()
    rows: Mapped[float] = mapped_column()
    source: Mapped[str] = mapped_column(String(300), default="")
    walls: Mapped[dict] = mapped_column(JSON, default=dict)
    drawings: Mapped[list] = mapped_column(JSON, default=list)
    templates: Mapped[list] = mapped_column(JSON, default=list)          # area templates (T3.12)
    playlist: Mapped[list] = mapped_column(JSON, default=list)           # audio tracks (T5.5)
    fog: Mapped[dict] = mapped_column(JSON, default=dict)
    light: Mapped[str] = mapped_column(String(8), default="bright")       # ambient: bright, dim or dark
    vision: Mapped[str] = mapped_column(String(8), default="manual")      # manual fog, or dynamic vision
    # T6.38: where square (0, 0) starts on the picture, in its pixels, and whether grid lines are drawn
    offset_x: Mapped[float] = mapped_column(default=0)
    offset_y: Mapped[float] = mapped_column(default=0)
    show_grid: Mapped[bool] = mapped_column(default=True)
    created: Mapped[datetime] = mapped_column(default=now)


class TableState(Base):
    """Per campaign: the scene shown to everyone, and per-player overrides ({user id: scene id})."""
    __tablename__ = "table_state"
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"), primary_key=True)
    scene_id: Mapped[int | None] = mapped_column(ForeignKey("scene.id", ondelete="SET NULL"), default=None)
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    initiative: Mapped[dict] = mapped_column(JSON, default=dict)
    saves: Mapped[list] = mapped_column(JSON, default=list)              # group saves (T3.13)


class Token(Base):
    """A token on a scene. Position and size are in squares. A PC token reads its name, HP, AC and conditions
    from its character's sheet; other tokens keep their own."""
    __tablename__ = "token"
    __table_args__ = (Index("ix_token_scene", "scene_id"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    scene_id: Mapped[int] = mapped_column(ForeignKey("scene.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(10))
    name: Mapped[str] = mapped_column(String(80))
    character_id: Mapped[int | None] = mapped_column(ForeignKey("character.id", ondelete="CASCADE"), default=None)
    monster: Mapped[str | None] = mapped_column(String(80), default=None)
    x: Mapped[float] = mapped_column(default=0)
    y: Mapped[float] = mapped_column(default=0)
    size: Mapped[float] = mapped_column(default=1)
    layer: Mapped[str] = mapped_column(String(8), default="token")
    hidden: Mapped[bool] = mapped_column(default=False)
    hp: Mapped[int | None] = mapped_column(Integer, default=None)
    hp_max: Mapped[int | None] = mapped_column(Integer, default=None)
    temp_hp: Mapped[int] = mapped_column(Integer, default=0)
    ac: Mapped[int | None] = mapped_column(Integer, default=None)
    conditions: Mapped[list] = mapped_column(JSON, default=list)
    controllers: Mapped[list] = mapped_column(JSON, default=list)
    art: Mapped[str | None] = mapped_column(String(64), default=None)
    color: Mapped[str] = mapped_column(String(7), default="#8a5a2b")
    vision: Mapped[dict] = mapped_column(JSON, default=dict)               # darkvision, blindsight, light
    concentration: Mapped[str | None] = mapped_column(String(80), default=None)   # a PC's is on its sheet
    # a monster's spent recharge actions, uses today and legendary actions this round (T6.28)
    monster_state: Mapped[dict] = mapped_column(JSON, default=dict)


class Explored(Base):
    """What a player has seen of a scene under dynamic vision (DECISIONS P3-D3), as GeoJSON in squares."""
    __tablename__ = "explored"
    scene_id: Mapped[int] = mapped_column(ForeignKey("scene.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"), primary_key=True)
    area: Mapped[dict | None] = mapped_column(JSON, default=None)


class PasswordReset(Base):
    """A one-time password reset link a DM made for a member (T6.40). Only the SHA-256 of the link's code is
    stored; the DM is shown the link once and never the password."""
    __tablename__ = "password_reset"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("user.id", ondelete="SET NULL"), default=None)
    created: Mapped[datetime] = mapped_column(default=now)
    expires: Mapped[datetime] = mapped_column()
    used: Mapped[datetime | None] = mapped_column(default=None)


class PlayerReveal(Base):
    """A codex entry (secret "") or one of its secrets, revealed to one player only (T6.42)."""
    __tablename__ = "player_reveal"
    __table_args__ = (UniqueConstraint("campaign_id", "user_id", "path", "secret"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaign.id", ondelete="CASCADE"))
    user_id: Mapped[int] = mapped_column(ForeignKey("user.id", ondelete="CASCADE"))
    path: Mapped[str] = mapped_column(String(300))
    secret: Mapped[str] = mapped_column(String(60), default="")
    by: Mapped[int | None] = mapped_column(ForeignKey("user.id", ondelete="SET NULL"), default=None)
    ts: Mapped[datetime] = mapped_column(default=now)
