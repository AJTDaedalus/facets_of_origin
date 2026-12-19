"""A test helper: bundled SRD 5.1 entries (CC BY 4.0) set as 2014-style book text, for the importer's
differential tests (TASKS T6.33, T6.34). Nothing here comes from a book; the layout is the generic one any
2014 stat block or spell entry uses, and every word and number is the bundled SRD data's own.

`monster_text` and `spell_text` render one entry as a single column of wrapped lines. `two_column_pages`
pours lines into pages of two columns, the way pdftotext -layout lays out a book page, with a page number at
the foot of each page, so blocks run across columns and pages.
"""
import textwrap
from fractions import Fraction

WIDTH = 52
ABILS = ("strength", "dexterity", "constitution", "intelligence", "wisdom", "charisma")


def _wrap(text: str, width: int = WIDTH) -> list[str]:
    out = []
    for para in str(text).split("\n"):
        para = para.strip()
        if para.startswith("- "):
            para = para[2:]
        if para:
            out += textwrap.wrap(para, width) or [""]
    return out


def _mod(score: int) -> str:
    m = (score - 10) // 2
    return f"+{m}" if m >= 0 else f"- {-m}" if score % 3 == 0 else f"-{-m}"


def _cr(cr) -> str:
    return str(Fraction(cr).limit_denominator(8)) if cr else "0"


def _ac(acs: list[dict]) -> str:
    first, rest = acs[0], acs[1:]
    t = first["type"]
    note = ""
    if t == "natural":
        note = "natural armor"
    elif t == "armor":
        note = ", ".join(a["name"].lower() for a in first.get("armor", [])) or "armor"
    parts = [note] if note else []
    for a in rest:
        if a["type"] == "spell":
            parts.append(f"{a['value']} with {a['spell']['name'].lower()}")
        elif a["type"] == "condition":
            parts.append(f"{a['value']} while {a['condition']['name'].lower()}")
        elif a["type"] == "armor":
            parts.append(f"{a['value']} with " + ", ".join(x["name"].lower() for x in a.get("armor", [])))
        elif a["type"] == "natural":
            parts.append(f"{a['value']} natural armor")
    return f"{first['value']}" + (f" ({'; '.join(parts)})" if parts else "")


def _speed(sp: dict) -> str:
    out = []
    for k, v in sp.items():
        if k == "hover":
            continue
        s = v if k == "walk" else f"{k} {v}"
        if k == "fly" and sp.get("hover"):
            s += " (hover)"
        out.append(s)
    return ", ".join(out)


def _hp(m: dict) -> str:
    roll = m["hit_points_roll"].replace("+", " + ").replace("-", " - ")
    return f"{m['hit_points']} ({roll})"


def _usage_suffix(a: dict) -> str:
    u = a.get("usage") or {}
    if u.get("type") == "recharge on roll":
        v = u.get("min_value")
        return f" (Recharge {v}–6)" if v != 6 else " (Recharge 6)"
    if u.get("type") == "per day":
        return f" ({u['times']}/Day)"
    if u.get("type") == "recharge after rest":
        rests = u.get("rest_types") or []
        return " (Recharges after a Short or Long Rest)" if "short" in rests else " (Recharges after a Long Rest)"
    return ""


def _entry(a: dict) -> list[str]:
    suffix = _usage_suffix(a)
    spells = (a.get("spellcasting") or {}).get("spells") or []
    if not suffix and len(spells) == 1 and (spells[0].get("usage") or {}).get("type") == "per day":
        suffix = f" ({spells[0]['usage']['times']}/Day)"       # the SRD data keeps this on the spell
    head = f"{a['name']}{suffix}."
    return _wrap(f"{head} {a.get('desc', '')}")


def monster_text(m: dict) -> list[str]:
    """One SRD monster as a 2014-style stat block, a column of lines."""
    lines = [m["name"].upper()]
    sub = f" ({m['subtype']})" if m.get("subtype") else ""
    lines.append(f"{m['size']} {m['type']}{sub}, {m['alignment']}")
    lines.append(f"Armor Class {_ac(m['armor_class'])}")
    lines.append(f"Hit Points {_hp(m)}")
    lines.append(f"Speed {_speed(m['speed'])}")
    lines.append("")
    lines.append("  STR     DEX     CON     INT     WIS     CHA")
    lines.append("  ".join(f"{m[a]} ({_mod(m[a])})" for a in ABILS))
    lines.append("")
    saves = [p for p in m["proficiencies"] if p["proficiency"]["index"].startswith("saving-throw-")]
    skills = [p for p in m["proficiencies"] if p["proficiency"]["index"].startswith("skill-")]
    if saves:
        lines += _wrap("Saving Throws " + ", ".join(
            f"{p['proficiency']['index'][-3:].title()} +{p['value']}" for p in saves))
    if skills:
        lines += _wrap("Skills " + ", ".join(
            f"{p['proficiency']['name'].split(': ', 1)[1]} +{p['value']}" for p in skills))
    for key, label in (("damage_vulnerabilities", "Damage Vulnerabilities"),
                       ("damage_resistances", "Damage Resistances"), ("damage_immunities", "Damage Immunities")):
        if m[key]:
            lines += _wrap(f"{label} " + "; ".join(m[key]))
    if m["condition_immunities"]:
        lines += _wrap("Condition Immunities " + ", ".join(c["name"].lower() for c in m["condition_immunities"]))
    senses = [f"{k} {v}" for k, v in m["senses"].items() if k != "passive_perception"]
    senses.append(f"passive Perception {m['senses']['passive_perception']}")
    lines += _wrap("Senses " + ", ".join(senses))
    lines += _wrap("Languages " + (m["languages"] or "—"))
    lines.append(f"Challenge {_cr(m['challenge_rating'])} ({m['xp']:,} XP)")
    lines.append("")
    for a in m.get("special_abilities") or []:
        lines += _entry(a) + [""]
    for key, title in (("actions", "ACTIONS"), ("reactions", "REACTIONS"), ("legendary_actions", "LEGENDARY ACTIONS")):
        if m.get(key):
            lines += [title]
            if key == "legendary_actions":
                lines += _wrap(f"The {m['name'].lower()} can take 3 legendary actions, choosing from the options "
                               "below. Only one legendary action option can be used at a time and only at the end "
                               "of another creature's turn. Spent legendary actions are regained at the start of "
                               "its turn.") + [""]
            for a in m[key]:
                lines += _entry(a)
            lines.append("")
    return lines


ORD = {1: "1st", 2: "2nd", 3: "3rd"}


def _level(lv: int) -> str:
    return ORD.get(lv, f"{lv}th")


def spell_text(s: dict) -> list[str]:
    """One SRD spell as a 2014-style entry, a column of lines."""
    school = s["school"]["name"].lower()
    lines = [s["name"].upper()]
    if s["level"] == 0:
        lines.append(f"{school.title()} cantrip")
    else:
        lines.append(f"{_level(s['level'])}-level {school}" + (" (ritual)" if s["ritual"] else ""))
    lines.append(f"Casting Time: {s['casting_time']}")
    lines.append(f"Range: {s['range']}")
    comps = ", ".join(s["components"])
    if s.get("material"):
        comps += f" ({s['material'].rstrip('.')[0].lower()}{s['material'].rstrip('.')[1:]})"
    lines += _wrap(f"Components: {comps}")
    dur = s["duration"]
    if s["concentration"] and not dur.lower().startswith("concentration"):
        dur = f"Concentration, {dur[0].lower()}{dur[1:]}"
    lines.append(f"Duration: {dur}")
    for i, p in enumerate(s["desc"]):
        w = _wrap(p)
        if i and w:
            w[0] = "   " + w[0]
        lines += w
    for p in s.get("higher_level") or []:
        lines += _wrap(f"At Higher Levels. {p}")
    lines.append("")
    return lines


def two_column_pages(lines: list[str], rows: int = 60, gap: int = 8, start_page: int = 1) -> str:
    """Pour lines into pages of two columns (left, then right), each page ending in its number, and join the
    pages with form feeds as pdftotext does."""
    col = WIDTH + gap
    pages, i, n = [], 0, start_page
    while i < len(lines):
        left, right = lines[i:i + rows], lines[i + rows:i + 2 * rows]
        i += 2 * rows
        page = []
        for r in range(max(len(left), len(right))):
            a = left[r] if r < len(left) else ""
            b = right[r] if r < len(right) else ""
            page.append((a.ljust(col) + b).rstrip() if b else a)
        page += ["", " " * 100 + str(n)]
        pages.append("\n".join(page))
        n += 1
    return "\f".join(pages) + "\f"
