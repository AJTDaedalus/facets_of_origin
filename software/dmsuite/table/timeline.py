"""The session timeline (TASKS T4.11, P4-D8): stored events turned into readable lines.

The caller passes only events the viewer may see (the live feed's audience rule), so this module never
decides who sees what. Events that only drive the map (fog, walls, drawings, bare table notices) have
no line. A run of changes to one token with nothing else between collapses into one line with its last
position.
"""
COINS = ("cp", "sp", "ep", "gp", "pp")


def duration(minutes: int) -> str:
    back = minutes < 0
    m = abs(int(minutes))
    parts = []
    for size, word in ((1440, "day"), (60, "hour"), (1, "minute")):
        n, m = divmod(m, size)
        if n:
            parts.append(f"{n} {word}{'' if n == 1 else 's'}")
    text = " ".join(parts) or "no time"
    return f"{text} back" if back else text


def _coins(c: dict) -> list[str]:
    return [f"{c[k]} {k}" for k in COINS if c.get(k)]


def _item(i: dict) -> str:
    return f"{i['qty']} × {i['name']}" if i.get("qty", 1) > 1 else str(i["name"])


def _token_line(t: dict) -> str:
    hp = f", {t['hp']}/{t['hp_max']} HP" if t.get("hp") is not None and t.get("hp_max") else ""
    return f"{t['name']}: at {t['x']:g}, {t['y']:g}{hp}"                          # review Q6


def describe(e: dict, names: dict[int, str], viewer: int | None = None) -> tuple[str, str] | None:
    """(kind, text) for one event, or None if it has no line. Raises on a malformed payload."""
    p, t = e["payload"], e["type"]
    who = names.get(e["actor"], f"user {e['actor']}") if e["actor"] else "the server"
    if t == "chat":
        if p.get("to") == "user":                          # a whisper (T6.42, review G5)
            to = "you" if viewer is not None and p.get("to_user") == viewer else \
                p.get("to_name") or names.get(p.get("to_user"), "someone")
            return "chat", f"{who} (whisper to {to}): {p['text']}"
        return "chat", f"{who}{' (to the GM)' if p.get('to') == 'gm' else ''}: {p['text']}"
    if t == "roll":
        card = p.get("card")
        if card:                       # the label names the roller already, as the live log shows it (review Q2)
            verdict = "" if card.get("hit") is None else (", a hit" if card["hit"] else ", a miss")
            result = f", {card['result']}" if card.get("result") else ""
            target = f" vs {card['target']}" if card.get("target") else ""
            label = p.get("label") or f"{who}'s {card['kind']} roll"
            return "roll", f"{label}{target}: {p['total']}{verdict}{result}"
        label = " ".join(x for x in (p.get("label"), "in secret" if p.get("secret") else "") if x)
        return "roll", f"{who} rolls{' ' + label if label else ''}: {p['total']} ({p['text']})"
    if t == "rolltable.rolled":
        roll = f" ({p['roll']})" if p.get("roll") is not None else ""
        shown = "Shown to the table: " if p.get("of") is not None else ""        # review Q5
        return "table", f"{shown}{p['table']}{roll}: {p['text']}"
    if t == "codex.revealed":
        return "reveal", (f"Revealed a secret in “{p['title']}”" if p.get("secret") else f"Revealed “{p['title']}” in the codex")
    if t == "codex.hidden":
        return "reveal", (f"Hid a secret in “{p['title']}” again" if p.get("secret") else f"Hid “{p['title']}” again")
    if t == "handout.shown":
        return "reveal", f"Handout shown: “{p['title']}”"
    if t == "time.advanced":
        when = ", ".join(x for x in (p.get("weekday"), p.get("label"), p.get("time")) if x)
        return "time", f"Time passes ({duration(p['minutes'])}): {when}"
    if t == "weather.changed":
        return "weather", f"The weather: {p['text']}" if p.get("text") else "The weather is cleared"
    if t == "rest.taken":
        chars = ", ".join(c["name"] + ("" if c.get("benefit", True) else " (no benefit)") for c in p["chars"])
        return "rest", f"{p['kind'].capitalize()} rest: {chars}"
    if t == "rest.hit_die":
        sign = "+" if p["con"] >= 0 else "−"
        return "rest", f"{p['name']} spends a {p['die']}: {p['roll']} {sign} {abs(p['con'])}, regains {p['healed']} HP"
    if t == "rest.finished":
        return "rest", "The short rest ends"
    if t == "loot.awarded":
        shares = "; ".join(f"{s['name']} gets " + ", ".join(_coins(s.get("coins", {})) + [_item(i) for i in s.get("items", [])])
                           for s in p["shares"])
        return "loot", f"Loot: {shares}"
    if t == "xp.awarded":
        why = f" for {p['encounter']}" if p.get("encounter") else ""
        chars = ", ".join(c["name"] + (" (level ready)" if c.get("ready") else "") for c in p["chars"])
        return "xp", f"{p['each']} XP each{why}: {chars}"
    if t == "level.granted":
        return "level", "A new level for " + ", ".join(c["name"] for c in p["chars"])
    if t == "initiative.changed":
        return ("combat", f"Round {p['round']}: {p['turn']}'s turn") if p.get("turn") else None
    if t == "scene.changed":
        if viewer is not None and viewer in (p.get("unchanged_for") or []):       # their view stayed (review Q7)
            return None
        return "scene", "The table moves to a new scene" if p.get("scene") else "The map is cleared"
    if t == "note":
        return "note", str(p["text"])
    if t in ("session.started", "session.ended"):
        return "session", f"Session {p['number']}, “{p['title']}”, {'begins' if t == 'session.started' else 'ends'}"
    if t == "token.changed":
        return "move", _token_line(p["token"])          # any change to the token, with where it ends up
    return None


def build(events: list[dict], names: dict[int, str], viewer: int | None = None) -> list[dict]:
    out: list[dict] = []
    for e in events:
        try:
            got = describe(e, names, viewer)
        except (KeyError, TypeError, ValueError, AttributeError):
            continue                                      # an old or odd payload: leave it out of the record
        if got is None:
            continue
        kind, text = got
        tid = e["payload"]["token"].get("id") if kind == "move" else None
        last = out[-1] if out else None
        if kind == "move" and last is not None and last["kind"] == "move" and last.get("token") == tid:
            last.update(text=text, last_seq=e["seq"])
            continue
        line = {"seq": e["seq"], "last_seq": e["seq"], "ts": e["ts"], "kind": kind, "text": text,
                "private": e["audience"].startswith("gm")}                    # review Q8
        if tid is not None:
            line["token"] = tid
        out.append(line)
    return out
