"""The campaign calendar (TASKS T1.12). `campaign.yaml` may define one:

    calendar:
      months: [{name: Thaw, days: 30}, ...]
      weekdays: [Moonday, ...]
      start: 1203-3-12          # the date play starts on (year-month-day)
      start_time: "08:00"       # the hour it starts at (T4.7); 08:00 if left out

Without one, a plain 365-day year of twelve months is used. Dates are written year-month-day with numbers.
"""
import re
from dataclasses import dataclass

DEFAULT_MONTHS = [("January", 31), ("February", 28), ("March", 31), ("April", 30), ("May", 31), ("June", 30),
                  ("July", 31), ("August", 31), ("September", 30), ("October", 31), ("November", 30),
                  ("December", 31)]
DEFAULT_WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DATE = re.compile(r"^\s*(\d{1,6})-(\d{1,2})-(\d{1,3})\s*$")
CLOCK = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*$")
DAY = 24 * 60
DEFAULT_TIME = 8 * 60


@dataclass(frozen=True)
class Calendar:
    months: tuple
    weekdays: tuple
    start: tuple
    start_time: int = DEFAULT_TIME          # minutes after midnight

    @classmethod
    def from_config(cls, cfg) -> "Calendar":
        return cls.from_config_checked(cfg)[0]

    @classmethod
    def from_config_checked(cls, cfg) -> tuple["Calendar", list[str]]:
        """The calendar, and what in the config was ignored (shown to the DM instead of failing silently)."""
        months, weekdays, problems = DEFAULT_MONTHS, DEFAULT_WEEKDAYS, []
        if cfg is not None and not isinstance(cfg, dict):
            problems.append("calendar must be a mapping; using the default calendar")
        if isinstance(cfg, dict):
            raw = cfg.get("months")
            if raw is not None:
                if isinstance(raw, list) and raw and len(raw) <= 40 and all(
                        isinstance(m, dict) and str(m.get("name", "")).strip() and isinstance(m.get("days"), int)
                        and not isinstance(m.get("days"), bool) and 1 <= m["days"] <= 400 for m in raw):
                    months = [(str(m["name"]).strip()[:40], m["days"]) for m in raw]
                else:
                    problems.append("calendar months must be a list of {name, days (1-400)}; using the default months")
            wd = cfg.get("weekdays")
            if wd is not None:
                if isinstance(wd, list) and 1 <= len(wd) <= 20 and all(isinstance(w, str) and w.strip() for w in wd):
                    weekdays = [w.strip()[:30] for w in wd]
                else:
                    problems.append("calendar weekdays must be a list of names; using the default weekdays")
        cal = cls(tuple(months), tuple(weekdays), (1, 1, 1))
        start = None
        if isinstance(cfg, dict) and cfg.get("start") is not None:
            start = cal.parse(str(cfg.get("start")))
            if start is None:
                problems.append(f"calendar start {cfg.get('start')!r} isn't a date in this calendar; using 1-1-1")
        start_time = DEFAULT_TIME
        if isinstance(cfg, dict) and cfg.get("start_time") is not None:
            t = parse_clock(str(cfg.get("start_time")))
            if t is None:
                problems.append(f"calendar start_time {cfg.get('start_time')!r} isn't a time such as 08:00; using 08:00")
            else:
                start_time = t
        return cls(cal.months, cal.weekdays, start or (1, 1, 1), start_time), problems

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

    def describe(self, date, minute: int | None = None) -> dict:
        y, mo, d = date
        out = {"year": y, "month": mo, "day": d, "label": self.label(date),
               "weekday": self.weekdays[self.ordinal(date) % len(self.weekdays)]}
        if minute is not None:
            out["time"] = clock(minute)
        return out

    def parse_moment(self, text: str):
        """`year-month-day` or `year-month-day hh:mm` (T4.7); a stored date from before T4.7 has no time and
        takes the calendar's start time. None if it doesn't parse."""
        parts = (text or "").split()
        if not parts or len(parts) > 2:
            return None
        date = self.parse(parts[0])
        minute = parse_clock(parts[1]) if len(parts) == 2 else self.start_time
        if date is None or minute is None:
            return None
        return date, minute

    def nearest(self, y: int, mo: int, d: int):
        """The date itself if this calendar has it, else the nearest one it has: the last month for a month
        number past the end (its last day), the month's last day for a day past it (DECISIONS P6-D12)."""
        if mo > len(self.months):                   # the month is gone: the year's last day is nearest
            return (y, len(self.months), self.months[-1][1])
        mo = max(1, mo)
        return (y, mo, min(max(1, d), self.months[mo - 1][1]))

    def read_clock(self, text: str):
        """The stored clock (`year-month-day hh:mm`) read in this calendar, keeping its year, month number and
        day where the calendar still has them (P6-D12). (moment, moved): `moved` is True when the calendar was
        edited under it and the date read as the nearest one it has. None if it isn't a moment at all."""
        parts = (text or "").split()
        if not parts or len(parts) > 2:
            return None
        m = DATE.match(parts[0])
        minute = parse_clock(parts[1]) if len(parts) == 2 else self.start_time
        if not m or minute is None:
            return None
        y, mo, d = (int(x) for x in m.groups())
        date = self.nearest(y, mo, d)
        return (date, minute), date != (y, mo, d)

    def add_minutes(self, date, minute: int, delta: int):
        """Move a moment by `delta` minutes, across midnight and year ends; never before year 0."""
        total = max(0, self.ordinal(date) * DAY + minute + delta)
        days, minute = divmod(total, DAY)
        return self.from_ordinal(days), minute

    def format_moment(self, date, minute: int) -> str:
        return "-".join(map(str, date)) + " " + clock(minute)


def parse_clock(text: str) -> int | None:
    m = CLOCK.match(text or "")
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2))
    return h * 60 + mi if h < 24 and mi < 60 else None


def clock(minute: int) -> str:
    return f"{minute // 60:02d}:{minute % 60:02d}"


def now_of(s, campaign_id: int, cal: Calendar):
    """The campaign's in-world date and minute of the day, read inside a database session (where play starts
    until the DM advances it). A date an edited calendar no longer has reads as the nearest one (P6-D12)."""
    from dmsuite.storage.models import KeyValue
    kv = s.get(KeyValue, f"calendar:{campaign_id}")
    got = cal.read_clock(kv.value) if kv else None
    return got[0] if got else (cal.start, cal.start_time)


def clock_moved(s, campaign_id: int, cal: Calendar) -> str | None:
    """A line for the GM when the stored date isn't in the calendar any more (it was edited) and reads as
    another day; None when it reads as itself."""
    from dmsuite.storage.models import KeyValue
    kv = s.get(KeyValue, f"calendar:{campaign_id}")
    got = cal.read_clock(kv.value) if kv else None
    if not got or not got[1]:
        return None
    return (f"the clock's date {kv.value.split()[0]} isn't in the edited calendar; it reads as "
            f"{cal.label(got[0][0])} until the clock moves on")


# The clock as a count of minutes played (P6-D12). Timers end on this count, not on calendar positions, so an
# edit to the months or weekdays never moves them. A campaign from before 6.9 has no count yet: it reads as
# the calendar's own minute count, which is what its timers were stored in, and the first read through the
# server's `calendar_of` stores it, inside a write (review J1).
def _count_key(campaign_id: int) -> str:
    return f"clock-minutes:{campaign_id}"


def clock_minutes(s, campaign_id: int, cal: Calendar) -> int:
    """The clock's minute count, read inside a database session."""
    from dmsuite.storage.models import KeyValue
    kv = s.get(KeyValue, _count_key(campaign_id))
    if kv is not None:
        try:
            return int(kv.value)
        except (TypeError, ValueError):
            pass
    date, minute = now_of(s, campaign_id, cal)
    return cal.ordinal(date) * DAY + minute


def set_clock_minutes(s, campaign_id: int, n: int) -> None:
    from dmsuite.storage.models import KeyValue
    kv = s.get(KeyValue, _count_key(campaign_id))
    if kv is None:
        s.add(KeyValue(key=_count_key(campaign_id), value=str(int(n))))
    else:
        kv.value = str(int(n))


def pin_clock(s, campaign_id: int, cal: Calendar) -> int:
    """The clock's minute count, stored if it wasn't yet (inside a write)."""
    n = clock_minutes(s, campaign_id, cal)
    set_clock_minutes(s, campaign_id, n)
    return n


def today_of(s, campaign_id: int, cal: Calendar):
    """The campaign's current in-world date."""
    return now_of(s, campaign_id, cal)[0]
