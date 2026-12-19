"""Tokens on the table (TASKS T2.5-T2.7): sizes, health words, distances, and what players may see.

A token's full form is what GMs get. Players get `project_token(tok, gm=False)`: nothing for hidden or
GM-layer tokens, and for monsters and NPCs a health word instead of numbers (DESIGN D-S4).
"""
import re

KINDS = ("pc", "npc", "monster", "marker")
LAYERS = ("token", "gm")
SIZES = {"tiny": 0.5, "small": 1, "medium": 1, "large": 2, "huge": 3, "gargantuan": 4}
HIDDEN_FROM_PLAYERS = ("hp", "hp_max", "temp_hp", "ac", "monster", "notes", "senses", "vision", "concentration",
                      "monster_state")
COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


def size_of(name) -> float:
    return SIZES.get(str(name or "").strip().lower(), 1)


def health_word(hp, hp_max) -> str | None:
    if hp is None or not hp_max or hp_max <= 0:
        return None
    if hp <= 0:
        return "down"
    if hp * 2 <= hp_max:
        return "bloodied"
    return "hurt" if hp < hp_max else "unhurt"


def project_token(tok: dict, gm: bool, viewer: int | None = None, view=None) -> dict | None:
    """What one viewer gets of a token. `view` (a table.view.View) says what the viewer can see; without one
    the token's own `fogged` flag is used. A fogged token still reaches the players who control it (F5)."""
    if gm:
        return dict(tok)
    unseen = (not view.token(tok)) if view is not None else tok.get("fogged")
    fogged = unseen and viewer not in (tok.get("controllers") or [])
    if tok.get("hidden") or tok.get("layer") != "token" or fogged:
        return None
    out = {k: v for k, v in tok.items() if k not in ("hidden", "layer", "fogged")}
    if tok.get("kind") != "pc":
        for k in HIDDEN_FROM_PLAYERS:
            out.pop(k, None)
        out["health"] = health_word(tok.get("hp"), tok.get("hp_max"))
    else:
        out.pop("notes", None)
        if viewer not in (tok.get("controllers") or []):     # the party sees each other, not their settings (V10)
            out.pop("vision", None)
            out.pop("senses", None)
    return out


def square_distance(dx: int, dy: int, rule: str = "five") -> int:
    """Squares moved between two squares under the 5e diagonal rule: `five` (every diagonal counts 5 ft)
    or `alternating` (5-10-5)."""
    a, b = abs(int(dx)), abs(int(dy))
    long, short = max(a, b), min(a, b)
    return long + short // 2 if rule == "alternating" else long


def armor_class(data: dict) -> int | None:
    ac = data.get("armor_class")
    if isinstance(ac, list) and ac and isinstance(ac[0], dict):
        ac = ac[0].get("value")
    return ac if isinstance(ac, int) and not isinstance(ac, bool) and 0 <= ac <= 50 else None


def hit_points(data: dict) -> int | None:
    hp = data.get("hit_points")
    return hp if isinstance(hp, int) and not isinstance(hp, bool) and 0 < hp <= 10000 else None
