"""The initiative tracker (TASKS T2.9). Stored as JSON in the campaign's table state:

    {"active": bool, "round": int, "current": entry id or None,
     "entries": [{"id", "name", "token": id or None, "init": int or None, "dex": int, "tie": float}]}

Order is by initiative, then Dexterity modifier, then a tiebreak drawn when the entry was added, so ties
stay put between reloads. Entries without an initiative go last. The turn is held by entry id, so adding
or removing combatants never hands the turn to the wrong one.

Condition timers (T3.14, DECISIONS P3-D10) live here too, in "effects":

    {"id", "token", "condition", "kind": "start" | "end" | "save", "anchor": entry id, "turns": int,
     "ability", "dc" (for "save"), "after": round (an "end" in that round doesn't count)}

Moving the turn records turn boundaries; `tick()` counts them against the timers. A combatant's turn
starts and ends at most once a round ("marks"), so a delay or a step back never counts twice.

An entry may carry "group" (monsters of one kind sharing one initiative roll, T6.31): `share()` gives them one
number, Dexterity and tiebreak, so they sit together under the usual order. An entry marked "surprised" loses
its first turn: when the turn comes to it, the turn passes on (its turn still starts and ends, for timers) and
the mark goes; `take_skipped()` lists who was passed over.

A lair entry (T6.45) is {"name", "lair": the creature's token id, "kind": its monster slug, "init": 20}, with no
"token". It loses ties: "late" sorts it after every other entry on its count, and a combatant that delays to just
after it takes "late" too, so it stays behind it.

An entry marked "reacted" has used its reaction; the mark goes when its turn starts (T7.12).
"""
import random


class Tracker:
    def __init__(self, data: dict | None):
        data = data or {}
        self.entries: list[dict] = [dict(e) for e in data.get("entries", [])]
        self.active: bool = bool(data.get("active"))
        self.round: int = int(data.get("round") or 0)
        self.cur: str | None = data.get("current")
        self.effects: list[dict] = [dict(x) for x in data.get("effects", [])]
        self.marks: dict[str, dict] = {k: dict(v) for k, v in (data.get("marks") or {}).items()}
        self.fired: list[tuple[str, str, int]] = []         # boundaries not yet ticked (not stored)
        self.dropped: list[dict] = []                       # timers dropped since the last take_dropped()
        self.skipped: list[dict] = []                       # surprised entries passed over (not stored)

    def to_dict(self) -> dict:
        return {"active": self.active, "round": self.round, "current": self.cur, "entries": self.order(),
                "effects": self.effects, "marks": self.marks}

    # --- turn boundaries and timers ------------------------------------------------------------------
    def _boundary(self, kind: str, eid: str | None) -> None:
        if eid is None or self.find(eid) is None:
            return
        if kind == "start":
            self.find(eid).pop("reacted", None)      # its reaction is back (T7.12)
        m = self.marks.setdefault(eid, {})
        if m.get(kind) == self.round:
            return
        m[kind] = self.round
        self.fired.append((kind, eid, self.round))

    def add_effect(self, ef: dict) -> dict:
        """Add a timer; raises ValueError for one that can't run."""
        kind = ef.get("kind")
        if kind not in ("start", "end", "save"):
            raise ValueError("a timer runs to the start or end of a turn, or until a save")
        if self.find(ef.get("anchor") or "") is None:
            raise ValueError("no such combatant")
        if kind == "save":
            if ef.get("ability") not in ("str", "dex", "con", "int", "wis", "cha") or \
                    not isinstance(ef.get("dc"), int) or not 1 <= ef["dc"] <= 40:
                raise ValueError("a save-ends timer needs an ability and a DC")
            turns = 1
        else:
            turns = ef.get("turns")
            if not isinstance(turns, int) or not 1 <= turns <= 100:
                raise ValueError("a timer lasts 1 to 100 turns")
        out = {"id": ef.get("id") or f"t{random.getrandbits(40):x}", "token": ef["token"],
               "condition": ef["condition"], "kind": kind, "anchor": ef["anchor"], "turns": turns}
        if kind == "save":
            out.update(ability=ef["ability"], dc=ef["dc"])
        if kind == "end" and self.active and self.cur == ef["anchor"]:
            out["after"] = self.round               # "until the end of its next turn" skips this one
        self.effects.append(out)
        return out

    def drop_effect(self, fid: str) -> dict | None:
        ef = next((x for x in self.effects if x["id"] == fid), None)
        if ef is not None:
            self.effects.remove(ef)
        return ef

    def tick(self) -> tuple[list[dict], list[dict]]:
        """Count the recorded boundaries: returns the timers that ran out (now removed) and the save-ends
        timers whose save is due."""
        expired, due = [], []
        for kind, eid, rnd in self.fired:
            for ef in list(self.effects):
                if ef["anchor"] != eid:
                    continue
                if ef["kind"] == "save":
                    if kind == "end":
                        due.append(ef)
                elif ef["kind"] == kind and not (kind == "end" and ef.get("after") == rnd):
                    ef["turns"] -= 1
                    if ef["turns"] <= 0:
                        self.effects.remove(ef)
                        expired.append(ef)
        self.fired = []
        return expired, due

    def take_skipped(self) -> list[dict]:
        out, self.skipped = self.skipped, []
        return out

    def _skip_surprised(self) -> None:
        """A surprised combatant's first turn passes at once (SRD 5.1, Surprise). One marked "rage" (Feral
        Instinct, T6.61) keeps the turn, since raging first lets it act; it's listed with `rage` for the note."""
        e = self.current()
        if not self.active or e is None:
            return
        mark = e.pop("surprised", None)
        if mark == "rage":
            self.skipped.append({"id": e["id"], "name": e["name"], "token": e.get("token"), "rage": True})
        elif mark:
            self.skipped.append({"id": e["id"], "name": e["name"], "token": e.get("token")})
            self.next()

    def share(self, eids: list[str], init: int) -> None:
        """One initiative for a group (T6.31): the first entry's Dexterity and tiebreak go to all of them, so
        the order keeps them together, in the order given ("sub" breaks the tie inside the group)."""
        group = [self.find(x) for x in eids]
        group = [e for e in group if e is not None]
        if not group:
            return
        first = group[0]
        for k, e in enumerate(group):
            e["init"], e["dex"], e["tie"], e["sub"] = init, first.get("dex", 0), first.get("tie", 0), k

    def take_dropped(self) -> list[dict]:
        out, self.dropped = self.dropped, []
        return out

    @staticmethod
    def key(e: dict):
        late = 1 if e.get("lair") is not None or e.get("late") else 0
        return (e.get("init") is None, -(e.get("init") or 0), late, -(e.get("dex") or 0), -(e.get("tie") or 0),
                e.get("sub") or 0)

    def order(self) -> list[dict]:
        return sorted(self.entries, key=self.key)

    def find(self, eid: str) -> dict | None:
        return next((e for e in self.entries if e["id"] == eid), None)

    def react(self, eid: str, used: bool) -> dict:
        """Mark a combatant's reaction used, or not. The mark goes when its turn starts (T7.12)."""
        e = self.find(eid)
        if e is None:
            raise KeyError(eid)
        e.pop("reacted", None)
        if used:
            e["reacted"] = True
        return e

    def current(self) -> dict | None:
        return self.find(self.cur) if self.cur else None

    def add(self, entry: dict) -> dict:
        e = {"init": None, "dex": 0, "token": None, **entry}
        e.setdefault("tie", random.random())
        e.setdefault("id", f"i{random.getrandbits(40):x}")
        self.entries.append(e)
        return e

    def start(self) -> None:
        order = self.order()
        self.active, self.round = bool(order), 1 if order else 0
        self.cur = order[0]["id"] if order else None
        self.marks = {}
        self._boundary("start", self.cur)
        self._skip_surprised()

    def end(self) -> None:
        self.dropped += self.effects
        self.entries, self.active, self.round, self.cur = [], False, 0, None
        self.effects, self.marks, self.fired = [], {}, []

    def _index(self) -> int:
        order = self.order()
        return next((i for i, e in enumerate(order) if e["id"] == self.cur), -1)

    def next(self) -> None:
        order = self.order()
        if not order:
            return
        i = self._index()
        if i >= 0:
            self._boundary("end", self.cur)
        if i + 1 < len(order) and i >= 0:
            self.cur = order[i + 1]["id"]
        else:
            self.round += 1 if i >= 0 else 0
            self.cur = order[0]["id"]
        self._boundary("start", self.cur)
        self._skip_surprised()

    def prev(self) -> None:
        order = self.order()
        i = self._index()
        if not order or i < 0:
            return
        if i > 0:
            self.cur = order[i - 1]["id"]
        elif self.round > 1:
            self.round -= 1
            self.cur = order[-1]["id"]

    def delay(self, eid: str, among: set[str] | None = None) -> None:
        """The combatant waits: it moves to just after the next combatant (the next one in `among`, when
        given, so a player's delay never takes its place from a combatant they can't see; review N2). If it
        held the turn, the turn passes on. Raises ValueError when there's no one after it."""
        order = self.order()
        i = next((k for k, e in enumerate(order) if e["id"] == eid), -1)
        later = [x for x in order[i + 1:] if among is None or x["id"] in among] if i >= 0 else []
        if not later:
            raise ValueError("no one acts after this combatant")
        e, after = self.find(eid), later[0]
        nxt = order[i + 1]
        # Renumber the tiebreaks to match the current order, then slot in just after `after` (review N7).
        for k, x in enumerate(order):
            self.find(x["id"])["tie"] = float(len(order) - k)
        e["init"], e["dex"], e["tie"] = after.get("init"), after.get("dex", 0), self.find(after["id"])["tie"] - 0.5
        if after.get("lair") is not None or after.get("late"):      # behind a lair, which loses ties (T6.45)
            e["late"] = True
        else:
            e.pop("late", None)
        if self.cur == eid:                         # the turn passes on without ending (P3-D10)
            self.cur = nxt["id"]
            self._boundary("start", self.cur)
            self._skip_surprised()

    def remove(self, eid: str) -> None:
        order = self.order()
        i = next((k for k, e in enumerate(order) if e["id"] == eid), -1)
        if i < 0:
            return
        i_held = self.cur == eid
        if self.cur == eid:
            rest = [e for e in order if e["id"] != eid]
            if i + 1 < len(order):
                self.cur = order[i + 1]["id"]
            elif rest:                              # the last one's turn: the top of the order, a new round (N6)
                self.cur, self.round = rest[0]["id"], self.round + 1
            else:
                self.cur = None
        self.entries = [e for e in self.entries if e["id"] != eid]
        gone = [x for x in self.effects if x["anchor"] == eid]
        self.dropped += gone
        self.effects = [x for x in self.effects if x["anchor"] != eid]
        self.marks.pop(eid, None)
        self.fired = [f for f in self.fired if f[1] != eid]
        if not self.entries:
            self.active, self.round, self.cur = False, 0, None
        elif self.active and self.cur is not None and self.cur != eid and i_held:
            self._boundary("start", self.cur)
            self._skip_surprised()


def surprised_by(sneaks: list[tuple], observers: list[tuple], group: bool) -> set:
    """Who is surprised (SRD 5.1, Surprise; T6.47): `sneaks` are (id, Stealth total) and `observers` (id, passive
    Perception). A creature that notices no threat is surprised. A Stealth total that meets the passive score goes
    unnoticed. With a group check the sneakers hide from an observer when at least half of them do."""
    if not sneaks:
        return set()
    out = set()
    for oid, passive in observers:
        hid = sum(1 for _, total in sneaks if total >= passive)
        if (hid * 2 >= len(sneaks)) if group else hid == len(sneaks):
            out.add(oid)
    return out


def describe(ef: dict, anchor: str | None, gm: bool = True) -> str:
    """A timer in words. `anchor` is the anchoring combatant's name, or None when the viewer can't see it."""
    who = f"{anchor}'s" if anchor else "another combatant's"
    if ef["kind"] == "save":
        what = f"{ef['ability'].upper()} save DC {ef['dc']} ends it" if gm else "a save ends it"
        return f"{what}, at the end of each of {who} turns"
    edge = "start" if ef["kind"] == "start" else "end"
    if ef["turns"] == 1:
        return f"until the {edge} of {who} next turn"
    return f"until the {edge} of {who} turn, {ef['turns']} turns from now"
