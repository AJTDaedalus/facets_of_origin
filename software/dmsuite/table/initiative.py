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

    def delay(self, eid: str) -> None:
        """The combatant waits: it moves to just after the one that follows it, and if it held the turn, the
        turn passes on."""
        order = self.order()
        i = next((k for k, e in enumerate(order) if e["id"] == eid), -1)
        if i < 0 or i + 1 >= len(order):
            return
        e, after = self.find(eid), order[i + 1]
        e["init"], e["dex"], e["tie"] = after.get("init"), after.get("dex", 0), (after.get("tie") or 0) - 1e-9
        if self.cur == eid:
            self.cur = after["id"]

    def remove(self, eid: str) -> None:
        order = self.order()
        i = next((k for k, e in enumerate(order) if e["id"] == eid), -1)
        if i < 0:
            return
        if self.cur == eid:
            rest = [e for e in order if e["id"] != eid]
            self.cur = (order[i + 1]["id"] if i + 1 < len(order) else rest[0]["id"]) if rest else None
        self.entries = [e for e in self.entries if e["id"] != eid]
        if not self.entries:
            self.active, self.round, self.cur = False, 0, None
