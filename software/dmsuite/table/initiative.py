"""The initiative tracker (TASKS T2.9). Stored as JSON in the campaign's table state:

    {"active": bool, "round": int, "current": entry id or None,
     "entries": [{"id", "name", "token": id or None, "init": int or None, "dex": int, "tie": float}]}

Order is by initiative, then Dexterity modifier, then a tiebreak drawn when the entry was added, so ties
stay put between reloads. Entries without an initiative go last. The turn is held by entry id, so adding
or removing combatants never hands the turn to the wrong one.
"""
import random


class Tracker:
    def __init__(self, data: dict | None):
        data = data or {}
        self.entries: list[dict] = [dict(e) for e in data.get("entries", [])]
        self.active: bool = bool(data.get("active"))
        self.round: int = int(data.get("round") or 0)
        self.cur: str | None = data.get("current")

    def to_dict(self) -> dict:
        return {"active": self.active, "round": self.round, "current": self.cur, "entries": self.order()}

    @staticmethod
    def key(e: dict):
        return (e.get("init") is None, -(e.get("init") or 0), -(e.get("dex") or 0), -(e.get("tie") or 0))

    def order(self) -> list[dict]:
        return sorted(self.entries, key=self.key)

    def find(self, eid: str) -> dict | None:
        return next((e for e in self.entries if e["id"] == eid), None)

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

    def end(self) -> None:
        self.entries, self.active, self.round, self.cur = [], False, 0, None

    def _index(self) -> int:
        order = self.order()
        return next((i for i, e in enumerate(order) if e["id"] == self.cur), -1)

    def next(self) -> None:
        order = self.order()
        if not order:
            return
        i = self._index()
        if i + 1 < len(order) and i >= 0:
            self.cur = order[i + 1]["id"]
        else:
            self.round += 1 if i >= 0 else 0
            self.cur = order[0]["id"]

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
        if self.cur == eid:
            self.cur = nxt["id"]

    def remove(self, eid: str) -> None:
        order = self.order()
        i = next((k for k, e in enumerate(order) if e["id"] == eid), -1)
        if i < 0:
            return
        if self.cur == eid:
            rest = [e for e in order if e["id"] != eid]
            if i + 1 < len(order):
                self.cur = order[i + 1]["id"]
            elif rest:                              # the last one's turn: the top of the order, a new round (N6)
                self.cur, self.round = rest[0]["id"], self.round + 1
            else:
                self.cur = None
        self.entries = [e for e in self.entries if e["id"] != eid]
        if not self.entries:
            self.active, self.round, self.cur = False, 0, None
