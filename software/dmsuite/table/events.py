"""The event log (DESIGN D-S3) and who may see each event (D-S4).

Audience strings:
  "all"          everyone in the campaign
  "gm"           the DM and co-DMs only
  "gm+<id>"      the DMs plus one user (whispers, a player's own secret roll)
  "players"      everyone except the DMs: the cut-down copy of an event whose full copy went to "gm"
                 (DECISIONS P2-D3)
  "u:<id>"       one user only, not the DMs: a copy cut to what that player is shown (P2-D6)
"""
from dataclasses import dataclass

from sqlalchemy import func, not_, or_, select

from dmsuite.storage.models import Event, GameSession

GM_ROLES = ("dm", "codm")


@dataclass(frozen=True)
class Viewer:
    user_id: int
    role: str

    @property
    def is_gm(self) -> bool:
        return self.role in GM_ROLES


def can_see(audience: str, viewer: Viewer) -> bool:
    if audience.startswith("u:"):
        return audience[2:] == str(viewer.user_id)
    if audience == "players":
        return not viewer.is_gm
    if audience == "all" or viewer.is_gm:
        return True
    if audience.startswith("gm+"):
        return audience[3:] == str(viewer.user_id)
    return False


def as_dict(e: Event) -> dict:
    return {"seq": e.seq, "ts": e.ts.isoformat(), "actor": e.actor_id, "type": e.type,
            "audience": e.audience, "payload": e.payload, "session": e.session}


def append(s, campaign_id: int, actor_id: int | None, type_: str, payload: dict, audience: str = "all") -> Event:
    """Inside a write: give the event the next sequence number for its campaign and store it."""
    last = s.scalar(select(func.max(Event.seq)).where(Event.campaign_id == campaign_id)) or 0
    running = s.scalar(select(GameSession.number).where(GameSession.campaign_id == campaign_id,
                                                        GameSession.status == "running"))
    e = Event(campaign_id=campaign_id, seq=last + 1, actor_id=actor_id, type=type_, payload=payload,
              audience=audience, session=running)
    s.add(e)
    s.flush()
    return e


MAX_SEQ = 2 ** 62
PAGE = 500


def clamp_seq(n: int) -> int:
    return max(0, min(int(n), MAX_SEQ))


def _visible(stmt, viewer: Viewer):
    """Filter by audience in SQL, so paging never cuts away events a viewer could see."""
    mine = f"u:{viewer.user_id}"
    if viewer.is_gm:
        return stmt.where(Event.audience != "players",
                          or_(not_(Event.audience.like("u:%")), Event.audience == mine))
    return stmt.where(Event.audience.in_(("all", "players", f"gm+{viewer.user_id}", mine)))


def visible_since(s, campaign_id: int, since: int, viewer: Viewer, limit: int = PAGE) -> list[dict]:
    stmt = select(Event).where(Event.campaign_id == campaign_id, Event.seq > clamp_seq(since))
    rows = s.scalars(_visible(stmt, viewer).order_by(Event.seq).limit(limit))
    return [as_dict(e) for e in rows]


def backlog(s, campaign_id: int, since: int, viewer: Viewer, page: int = PAGE) -> tuple[list[list[dict]], int]:
    """Every event after `since` this viewer may see, in pages, plus the last sequence number, read in one
    session so the two agree."""
    last = last_seq(s, campaign_id)
    pages, cursor = [], clamp_seq(since)
    while True:
        chunk = visible_since(s, campaign_id, cursor, viewer, page)
        chunk = [e for e in chunk if e["seq"] <= last]
        if not chunk:
            break
        pages.append(chunk)
        cursor = chunk[-1]["seq"]
        if len(chunk) < page:
            break
    return pages, last


def last_seq(s, campaign_id: int) -> int:
    return s.scalar(select(func.max(Event.seq)).where(Event.campaign_id == campaign_id)) or 0


def session_events(s, campaign_id: int, number: int, viewer: Viewer) -> list[dict]:
    """Every event of one session this viewer may see, by the live feed's rule (P4-D8)."""
    stmt = select(Event).where(Event.campaign_id == campaign_id, Event.session == number)
    return [as_dict(e) for e in s.scalars(_visible(stmt, viewer).order_by(Event.seq))]
