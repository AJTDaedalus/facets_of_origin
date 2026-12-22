"""XP, milestones and loot bookkeeping (TASKS T4.9, T4.10; P4-D6, P4-D7).

XP thresholds are the Character Advancement table of SRD 5.1 (CC BY 4.0), the 2014 rules the owner's table
plays. Splits are even, and what doesn't divide is left for the GM to place.
"""
import re

THRESHOLDS = (0, 300, 900, 2700, 6500, 14000, 23000, 34000, 48000, 64000, 85000, 100000, 120000, 140000,
              165000, 195000, 225000, 265000, 305000, 355000)
MODES = ("milestone", "xp")
COINS = ("cp", "sp", "ep", "gp", "pp")
MAX_QTY = 9999
MAX_NAME = 100


def level_for_xp(xp: int) -> int:
    if xp < 0:
        raise ValueError("XP can't be negative")
    return max(i + 1 for i, t in enumerate(THRESHOLDS) if xp >= t)


def next_threshold(level: int) -> int | None:
    """The XP needed for the level after `level`, or None at 20."""
    if not 1 <= level <= 20:
        raise ValueError("levels are 1 to 20")
    return THRESHOLDS[level] if level < 20 else None


def level_ready(level: int, xp: int, mode: str, granted: int = 0) -> bool:
    """Whether a character is due a level: by XP, the threshold reached; by milestones, a level granted."""
    if level >= 20:
        return False
    if mode == "xp":
        return level_for_xp(xp) > level
    return granted > 0


def split(total: int, n: int) -> tuple[int, int]:
    if n <= 0:
        raise ValueError("split among at least one")
    if total < 0:
        raise ValueError("can't split a negative amount")
    return total // n, total % n


def split_coins(coins: dict[str, int], n: int) -> tuple[dict[str, int], dict[str, int]]:
    """Each denomination splits on its own; nothing is changed into other coins."""
    each, rest = {}, {}
    for k in COINS:
        a, b = split(int(coins.get(k, 0)), n)
        if a:
            each[k] = a
        if b:
            rest[k] = b
    return each, rest


def add_coins(purse: dict[str, int], more: dict[str, int]) -> dict[str, int]:
    out = dict(purse)
    for k, v in more.items():
        if v:
            out[k] = min(10**9, out.get(k, 0) + v)
    return out


_COIN = re.compile(r"(\d[\d,]{0,15})\s*(cp|sp|ep|gp|pp)\b", re.I)       # 16 characters at most (review P3)
_JOIN = re.compile(r"\s*(?:,|and|&|\+)?\s*", re.I)
_QTY = re.compile(r"(\d[\d,]{0,7})\s*(?:[x×]\s+)?(\D.*)", re.I)


def parse_loot_line(text: str) -> dict | None:
    """A line of loot: all coins ("20 gp and 15 sp") or one item with an optional leading count
    ("3 torches", "2 x Potion of healing"). Anything else is one item with the whole text as its name."""
    text = " ".join(str(text).split())
    if not text:
        return None
    coins, pos = {}, 0
    while pos < len(text):
        m = _COIN.match(text, pos)
        if not m:
            break
        k = m.group(2).lower()
        coins[k] = min(10**9, coins.get(k, 0) + int(m.group(1).replace(",", "")))
        pos = _JOIN.match(text, m.end()).end()
    if coins and pos == len(text):
        return {"coins": coins}
    m = _QTY.fullmatch(text)
    if m and not _COIN.match(text):
        return {"item": {"name": m.group(2).strip()[:MAX_NAME], "qty": min(MAX_QTY, int(m.group(1).replace(",", "")))}}
    return {"item": {"name": text[:MAX_NAME], "qty": 1}}


def add_items(inventory: list[dict], items: list[dict]) -> list[dict]:
    """Add items to an inventory, merging with an item of the same name (case ignored) unless the two are linked to
    different entries. A linked item tells an unlinked one of its name what it is (T7.1)."""
    out = [dict(x) for x in inventory]
    for it in items:
        name = str(it["name"]).strip()[:MAX_NAME]
        qty = int(it.get("qty", 1))
        have = next((x for x in out if x["name"].strip().lower() == name.lower()
                     and (not x.get("slug") or not it.get("slug") or x["slug"] == it["slug"])), None)
        if have is not None:
            have["qty"] = min(MAX_QTY, have["qty"] + qty)
            if it.get("slug"):
                have["slug"] = it["slug"]
            note = str(it.get("notes", "")).strip()
            if note and note not in have["notes"]:                     # keep both notes (review P11)
                have["notes"] = "; ".join(x for x in (have["notes"], note) if x)[:500]
        else:
            out.append({"name": name, "qty": min(MAX_QTY, qty), "weight": float(it.get("weight", 0)) or 0,
                        "notes": str(it.get("notes", ""))[:500], **({"slug": it["slug"]} if it.get("slug") else {})})
    return out


def mode_of(meta: dict) -> tuple[str, str | None]:
    """campaign.yaml's `advancement:` (milestone by default, P4-D7), and a problem to show the GM if unreadable."""
    raw = meta.get("advancement", "milestone")
    mode = str(raw).strip().lower() if isinstance(raw, str) else None
    if mode in MODES:
        return mode, None
    return "milestone", f"advancement in campaign.yaml is {raw!r}; use milestone or xp (milestone used for now)"


def readiness(level: int, xp: int, granted: int, mode: str) -> dict:
    return {"mode": mode, "xp": xp, "next_xp": next_threshold(level) if mode == "xp" else None,
            "levels_granted": granted, "ready": level_ready(level, xp, mode, granted)}
