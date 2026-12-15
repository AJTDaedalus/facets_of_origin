"""The event log (DESIGN D-S3) and who may see each event (D-S4).

Audience strings:
  "all"          everyone in the campaign
  "gm"           the DM and co-DMs only
  "gm+<id>"      the DMs plus one user (whispers, a player's own secret roll)
"""
from dataclasses import dataclass

from sqlalchemy import func, select

from dmsuite.storage.models import Event

GM_ROLES = ("dm", "codm")


@dataclass(frozen=True)
class Viewer:
    user_id: int
    role: str

    @property
    def is_gm(self) -> bool:
        return self.role in GM_ROLES


def can_see(audience: str, viewer: Viewer) -> bool:
    if audience == "all" or viewer.is_gm:
        return True
    if audience.startswith("gm+"):
        return audience[3:] == str(viewer.user_id)
    return False


def as_dict(e: Event) -> dict:
    return {"seq": e.seq, "ts": e.ts.isoformat(), "actor": e.actor_id, "type": e.type,
            "audience": e.audience, "payload": e.payload}


def append(s, campaign_id: int, actor_id: int | None, type_: str, payload: dict, audience: str = "all") -> Event:
    """Inside a write: give the event the next sequence number for its campaign and store it."""
    last = s.scalar(select(func.max(Event.seq)).where(Event.campaign_id == campaign_id)) or 0
    e = Event(campaign_id=campaign_id, seq=last + 1, actor_id=actor_id, type=type_, payload=payload,
              audience=audience)
    s.add(e)
    s.flush()
    return e


def visible_since(s, campaign_id: int, since: int, viewer: Viewer, limit: int = 5000) -> list[dict]:
    rows = s.scalars(select(Event).where(Event.campaign_id == campaign_id, Event.seq > since)
                     .order_by(Event.seq).limit(limit))
    return [as_dict(e) for e in rows if can_see(e.audience, viewer)]


def last_seq(s, campaign_id: int) -> int:
    return s.scalar(select(func.max(Event.seq)).where(Event.campaign_id == campaign_id)) or 0
