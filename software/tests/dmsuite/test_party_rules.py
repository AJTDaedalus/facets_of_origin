"""T4.8–T4.10 rules: rests (2014), hit dice, the XP table, even splits and loot lines."""
import pytest

from dmsuite.rules5e import advancement as A
from dmsuite.rules5e import rests as RS
from dmsuite.rules5e.sheet import Sheet
from tests.dmsuite.test_rolltables import Fixed

BASE = {
    "name": "Aria", "race": "human", "classes": [{"cls": "fighter", "level": 3}, {"cls": "warlock", "level": 2}],
    "abilities": {"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 14},
}
DERIVED = {"max_hp": 40, "hit_dice_max": {"d10": 3, "d8": 2}, "mods": {"con": 2}}


def sheet(**kw) -> Sheet:
    return Sheet.model_validate({**BASE, **kw})


# --- long rest ---------------------------------------------------------------------------------------------------

def test_long_rest_restores_the_2014_list():
    s = sheet(hp={"current": 5, "temp": 7}, hit_dice_used={"d10": 3, "d8": 2}, slots_used=[2, 1], pact_used=2,
              exhaustion=2, death_saves={"success": 0, "failure": 0},
              resources=[{"name": "Second Wind", "max": 1, "used": 1, "reset": "short"},
                         {"name": "Luck", "max": 3, "used": 3, "reset": "long"},
                         {"name": "Wish", "max": 1, "used": 1, "reset": "none"}])
    out, note = RS.long_rest(s, DERIVED)
    assert out.hp.current == 40 and out.hp.temp == 0
    # 5 hit dice in all, so 2 come back, the largest first
    assert out.hit_dice_used == {"d10": 1, "d8": 2}
    assert out.slots_used == [] and out.pact_used == 0 and out.exhaustion == 1
    assert [r.used for r in out.resources] == [0, 0, 1]
    assert note["benefit"] and note["hit_dice_regained"] == 2 and note["hp_regained"] == 35


def test_long_rest_gives_back_at_least_one_hit_die():
    out, note = RS.long_rest(sheet(classes=[{"cls": "fighter", "level": 1}], hit_dice_used={"d10": 1}, hp={"current": 3}),
                             {**DERIVED, "hit_dice_max": {"d10": 1}})
    assert out.hit_dice_used == {"d10": 0} and note["hit_dice_regained"] == 1


def test_long_rest_needs_one_hit_point():
    s = sheet(hp={"current": 0}, death_saves={"success": 2, "failure": 1}, slots_used=[2])
    out, note = RS.long_rest(s, DERIVED)
    assert out == s and not note["benefit"] and "0 hit points" in note["reason"]


def test_long_rest_clears_death_saves_and_does_not_go_below_zero_exhaustion():
    s = sheet(hp={"current": 1}, exhaustion=0)
    out, note = RS.long_rest(s, DERIVED)
    assert out.exhaustion == 0 and out.death_saves.failure == 0 and note["benefit"]


def test_dead_characters_do_not_rest():
    s = sheet(hp={"current": 0}, death_saves={"success": 0, "failure": 3, "dead": True})
    out, note = RS.long_rest(s, DERIVED)
    assert out == s and "dead" in note["reason"]


# --- short rest --------------------------------------------------------------------------------------------------

def test_short_rest_restores_pact_slots_and_short_resources_only():
    s = sheet(hp={"current": 5}, slots_used=[2], pact_used=2,
              resources=[{"name": "Second Wind", "max": 1, "used": 1, "reset": "short"},
                         {"name": "Luck", "max": 3, "used": 3, "reset": "long"}])
    out, note = RS.short_rest(s, DERIVED)
    assert out.pact_used == 0 and out.slots_used == [2] and [r.used for r in out.resources] == [0, 3]
    assert out.hp.current == 5 and note["benefit"]


def test_spend_hit_die_rolls_with_con_and_heals():
    s = sheet(hp={"current": 10}, hit_dice_used={"d10": 1})
    out, note = RS.spend_hit_die(s, DERIVED, "d10", rng=Fixed(7))
    assert note == {"die": "d10", "roll": 7, "con": 2, "healed": 9, "hp": 19, "left": 1}
    assert out.hit_dice_used == {"d10": 2} and out.hp.current == 19


def test_spend_hit_die_stops_at_max_and_never_below_zero():
    full = sheet(hp={"current": 39})
    out, note = RS.spend_hit_die(full, DERIVED, "d8", rng=Fixed(8))
    assert out.hp.current == 40 and note["healed"] == 1
    weak = {**DERIVED, "mods": {"con": -3}}
    out, note = RS.spend_hit_die(sheet(hp={"current": 4}), weak, "d8", rng=Fixed(1))
    assert note["healed"] == 0 and out.hp.current == 4 and out.hit_dice_used == {"d8": 1}


def test_spend_hit_die_brings_a_pc_up_from_zero():
    s = sheet(hp={"current": 0}, death_saves={"success": 3, "failure": 0, "stable": True})
    out, _ = RS.spend_hit_die(s, DERIVED, "d10", rng=Fixed(4))
    assert out.hp.current == 6 and out.death_saves.stable is False


@pytest.mark.parametrize("used,die,msg", [({"d10": 3}, "d10", "no d10"), ({}, "d12", "no d12"),
                                           ({}, "d7", "no d7")])
def test_spend_hit_die_refusals(used, die, msg):
    with pytest.raises(RS.RestError, match=msg):
        RS.spend_hit_die(sheet(hit_dice_used=used, hp={"current": 5}), DERIVED, die, rng=Fixed(1))


def test_spend_hit_die_refused_when_dead():
    s = sheet(hp={"current": 0}, death_saves={"failure": 3, "dead": True})
    with pytest.raises(RS.RestError, match="dead"):
        RS.spend_hit_die(s, DERIVED, "d10", rng=Fixed(1))


# --- XP --------------------------------------------------------------------------------------------------------

THRESHOLDS = [0, 300, 900, 2700, 6500, 14000, 23000, 34000, 48000, 64000, 85000, 100000, 120000, 140000,
              165000, 195000, 225000, 265000, 305000, 355000]


@pytest.mark.parametrize("level", range(1, 21))
def test_thresholds_at_every_level(level):
    xp = THRESHOLDS[level - 1]
    assert A.level_for_xp(xp) == level
    if level > 1:
        assert A.level_for_xp(xp - 1) == level - 1
    assert A.next_threshold(level) == (THRESHOLDS[level] if level < 20 else None)


def test_level_for_xp_beyond_20_and_bad_input():
    assert A.level_for_xp(10**6) == 20
    with pytest.raises(ValueError):
        A.level_for_xp(-1)
    with pytest.raises(ValueError):
        A.next_threshold(0)


def test_split_with_remainder():
    assert A.split(100, 3) == (33, 1)
    assert A.split(90, 3) == (30, 0)
    assert A.split(2, 5) == (0, 2)
    with pytest.raises(ValueError):
        A.split(10, 0)
    with pytest.raises(ValueError):
        A.split(-5, 2)


def test_split_coins_by_denomination():
    each, rest = A.split_coins({"gp": 100, "sp": 7, "cp": 0}, 3)
    assert each == {"gp": 33, "sp": 2} and rest == {"gp": 1, "sp": 1}


def test_level_ready():
    assert not A.level_ready(3, 900, "xp") and not A.level_ready(3, 2699, "xp") and A.level_ready(3, 2700, "xp")
    assert not A.level_ready(20, 10**6, "xp")
    assert A.level_ready(3, 0, "milestone", granted=1) and not A.level_ready(3, 10**6, "milestone")


# --- loot lines --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text,want", [
    ("35 gp", {"coins": {"gp": 35}}),
    ("1,200sp", {"coins": {"sp": 1200}}),
    ("20 gp and 15 sp", {"coins": {"gp": 20, "sp": 15}}),
    ("12 GP, 3 pp", {"coins": {"gp": 12, "pp": 3}}),
    ("3 torches", {"item": {"name": "torches", "qty": 3}}),
    ("2 x Potion of healing", {"item": {"name": "Potion of healing", "qty": 2}}),
    ("Potion of healing", {"item": {"name": "Potion of healing", "qty": 1}}),
    ("  ", None),
    ("35 gp in a sack", {"item": {"name": "35 gp in a sack", "qty": 1}}),
])
def test_parse_loot_line(text, want):
    assert A.parse_loot_line(text) == want


def test_parse_loot_caps_names_and_quantities():
    assert A.parse_loot_line("99999999 arrows")["item"]["qty"] == 9999
    assert len(A.parse_loot_line("x" * 500)["item"]["name"]) == 100


def test_add_items_merges_by_name():
    inv = [{"name": "Torch", "qty": 2, "weight": 1, "notes": ""}]
    out = A.add_items(inv, [{"name": "torch", "qty": 3}, {"name": "Rope", "qty": 1, "notes": "50 ft"}])
    assert out == [{"name": "Torch", "qty": 5, "weight": 1, "notes": ""},
                   {"name": "Rope", "qty": 1, "weight": 0, "notes": "50 ft"}]
    assert A.add_items([{"name": "Arrow", "qty": 9990, "weight": 0, "notes": ""}],
                       [{"name": "arrow", "qty": 50}])[0]["qty"] == 9999


def test_add_coins():
    assert A.add_coins({"gp": 5}, {"gp": 3, "sp": 2}) == {"gp": 8, "sp": 2}


def test_p3_huge_numbers_in_loot_lines_do_not_crash():
    assert A.parse_loot_line("9" * 5000 + " gp")["item"]["qty"] == 1
    assert A.parse_loot_line("9" * 5000 + " arrows")["item"]["qty"] == 1
    assert A.parse_loot_line("12345678901 gp") == {"coins": {"gp": 10**9}}


def test_p11_merging_keeps_new_notes():
    out = A.add_items([{"name": "Gem", "qty": 1, "weight": 0, "notes": "ruby"}], [{"name": "gem", "qty": 1, "notes": "opal"}])
    assert out[0]["notes"] == "ruby; opal" and out[0]["qty"] == 2
    out = A.add_items([{"name": "Gem", "qty": 1, "weight": 0, "notes": "ruby"}], [{"name": "gem", "qty": 1, "notes": "ruby"}])
    assert out[0]["notes"] == "ruby"
