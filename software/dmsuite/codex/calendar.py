"""The campaign calendar (TASKS T1.12). `campaign.yaml` may define one:

    calendar:
      months: [{name: Thaw, days: 30}, ...]
      weekdays: [Moonday, ...]
      start: 1203-3-12          # the date play starts on (year-month-day)

Without one, a plain 365-day year of twelve months is used. Dates are written year-month-day with numbers.
"""
import re
from dataclasses import dataclass

DEFAULT_MONTHS = [("January", 31), ("February", 28), ("March", 31), ("April", 30), ("May", 31), ("June", 30),
                  ("July", 31), ("August", 31), ("September", 30), ("October", 31), ("November", 30),
                  ("December", 31)]
DEFAULT_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DATE = re.compile(r"^\s*(\d{1,6})-(\d{1,2})-(\d{1,3})\s*$")


@dataclass(frozen=True)
class Calendar:
    months: tuple
    weekdays: tuple
    start: tuple

    @classmethod
    def from_config(cls, cfg) -> "Calendar":
        months, weekdays = DEFAULT_MONTHS, DEFAULT_WEEKDAYS
        if isinstance(cfg, dict):
            raw = cfg.get("months")
            if isinstance(raw, list) and raw and all(isinstance(m, dict) and str(m.get("name", "")).strip()
                                                     and isinstance(m.get("days"), int) and 1 <= m["days"] <= 400
                                                     for m in raw) and len(raw) <= 40:
                months = [(str(m["name"]).strip()[:40], m["days"]) for m in raw]
            wd = cfg.get("weekdays")
            if isinstance(wd, list) and 1 <= len(wd) <= 20 and all(isinstance(w, str) and w.strip() for w in wd):
                weekdays = [w.strip()[:30] for w in wd]
        cal = cls(tuple(months), tuple(weekdays), (1, 1, 1))
        start = cal.parse(str(cfg.get("start", ""))) if isinstance(cfg, dict) else None
        return cls(cal.months, cal.weekdays, start or (1, 1, 1))

    @property
    def days_in_year(self) -> int:
        return sum(d for _, d in self.months)

    def parse(self, text: str):
        m = DATE.match(text or "")
        if not m:
            return None
        y, mo, d = (int(x) for x in m.groups())
        if not 1 <= mo <= len(self.months) or not 1 <= d <= self.months[mo - 1][1]:
            return None
        return (y, mo, d)

    def ordinal(self, date) -> int:
        y, mo, d = date
        return y * self.days_in_year + sum(n for _, n in self.months[:mo - 1]) + d - 1

    def from_ordinal(self, n: int):
        y, rest = divmod(n, self.days_in_year)
        for i, (_, days) in enumerate(self.months, 1):
            if rest < days:
                return (y, i, rest + 1)
            rest -= days
        raise ValueError("bad ordinal")

    def add(self, date, days: int):
        return self.from_ordinal(max(0, self.ordinal(date) + days))

    def label(self, date) -> str:
        y, mo, d = date
        return f"{d} {self.months[mo - 1][0]} {y}"

    def describe(self, date) -> dict:
        y, mo, d = date
        return {"year": y, "month": mo, "day": d, "label": self.label(date),
                "weekday": self.weekdays[self.ordinal(date) % len(self.weekdays)]}
