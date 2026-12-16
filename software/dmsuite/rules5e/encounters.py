"""Encounter difficulty (TASKS T1.13).

The SRD 5.1 has no encounter-building table, and the 2014 DMG's thresholds aren't openly licensed, so this
uses the XP Budget per Character table of the 2024 rules (SRD 5.2.1, CC BY 4.0). Values were checked against
the free 2024 basic rules on roll20.net (Rules: Combat Encounters) on 2026-12-15; that check read a summary
of the page, not its verbatim text. The method: add up the monsters' XP, and compare it with the sum of each
character's budget. There are no group multipliers in this method.
"""
XP_BUDGET = {
    1: (50, 75, 100), 2: (100, 150, 200), 3: (150, 225, 400), 4: (250, 375, 500), 5: (500, 750, 1100),
    6: (600, 1000, 1400), 7: (750, 1300, 1700), 8: (1000, 1700, 2100), 9: (1300, 2000, 2600),
    10: (1600, 2300, 3100), 11: (1900, 2900, 4100), 12: (2200, 3700, 4700), 13: (2600, 4200, 5400),
    14: (2900, 4900, 6200), 15: (3300, 5400, 7800), 16: (3800, 6100, 9800), 17: (4500, 7200, 11700),
    18: (5000, 8700, 14200), 19: (5500, 10700, 17200), 20: (6400, 13200, 22000),
}


def budget(levels: list[int]) -> dict[str, int]:
    out = [0, 0, 0]
    for lvl in levels:
        if lvl not in XP_BUDGET:
            raise ValueError("character levels are 1 to 20")
        out = [a + b for a, b in zip(out, XP_BUDGET[lvl])]
    return {"low": out[0], "moderate": out[1], "high": out[2]}


def rating(total_xp: int, b: dict[str, int]) -> str:
    if total_xp < b["low"]:
        return "trivial"
    if total_xp < b["moderate"]:
        return "low"
    if total_xp < b["high"]:
        return "moderate"
    if total_xp == b["high"]:
        return "high"
    return "beyond high"
