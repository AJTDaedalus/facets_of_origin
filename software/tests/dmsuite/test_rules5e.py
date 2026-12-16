"""T1.5: the 2014 rules core."""
import pytest
from hypothesis import given, strategies as st

from dmsuite.rules5e import core as R


@given(st.integers(1, 30))
def test_modifier_formula_and_monotone(score):
    assert R.ability_mod(score) == (score - 10) // 2
    assert R.ability_mod(score + 1) >= R.ability_mod(score)


@pytest.mark.parametrize("level,pb", [(1, 2), (4, 2), (5, 3), (8, 3), (9, 4), (13, 5), (17, 6), (20, 6)])
def test_proficiency_bonus(level, pb):
    assert R.proficiency_bonus(level) == pb


def test_proficiency_bonus_bounds():
    with pytest.raises(ValueError):
        R.proficiency_bonus(0)
    with pytest.raises(ValueError):
        R.proficiency_bonus(21)


def test_skill_and_save_bonuses():
    assert R.SKILLS["stealth"] == "dex" and len(R.SKILLS) == 18
    assert R.check_bonus(16, "none", 3) == 3
    assert R.check_bonus(16, "half", 3) == 4 and R.check_bonus(16, "proficient", 3) == 6
    assert R.check_bonus(16, "expertise", 3) == 9
    assert R.passive(14, "proficient", 2) == 14 and R.passive(14, "proficient", 2, advantage=True) == 19


def test_armor_class():
    scores = {"str": 10, "dex": 16, "con": 14, "int": 10, "wis": 12, "cha": 8}
    assert R.armor_class(scores) == 13                                            # unarmoured
    assert R.armor_class(scores, armor="leather-armor") == 14                     # 11 + 3
    assert R.armor_class(scores, armor="scale-mail") == 16                        # 14 + max 2
    assert R.armor_class(scores, armor="chain-mail", shield=True) == 18          # 16, no dex, +2
    assert R.armor_class(scores, unarmored="barbarian") == 15                     # 10 + 3 + 2
    assert R.armor_class(scores, unarmored="monk") == 14                          # 10 + 3 + 1
    assert R.armor_class(scores, armor="chain-mail", unarmored="barbarian") == 16  # armour wins when worn
    assert R.armor_class(scores, armor="plate-armor", bonus=1) == 19
    with pytest.raises(ValueError):
        R.armor_class(scores, armor="longsword")


def test_weapon_attacks():
    scores = {"str": 16, "dex": 14, "con": 10, "int": 10, "wis": 10, "cha": 10}
    long = R.weapon_attack(scores, "longsword", pb=2, proficient=True)
    assert long == {"to_hit": 5, "damage": "1d8+3", "damage_type": "slashing", "ability": "str"}
    rapier = R.weapon_attack({**scores, "dex": 18}, "rapier", pb=2, proficient=True)
    assert rapier["ability"] == "dex" and rapier["to_hit"] == 6                   # finesse picks the better
    bow = R.weapon_attack(scores, "longbow", pb=2, proficient=False, magic=1)
    assert bow == {"to_hit": 3, "damage": "1d8+3", "damage_type": "piercing", "ability": "dex"}


def test_spellcasting_numbers():
    assert R.spell_stats(16, pb=3) == {"save_dc": 14, "attack": 6}
    assert R.SPELL_ABILITY["wizard"] == "int" and R.SPELL_ABILITY["cleric"] == "wis"


@pytest.mark.parametrize("classes,slots", [
    ({"wizard": 5}, [4, 3, 2]),
    ({"paladin": 5}, [4, 2]),
    ({"paladin": 1}, []),
    ({"ranger": 2}, [2]),
    ({"fighter": 5}, []),
    ({"wizard": 3, "cleric": 2}, [4, 3, 2]),                    # caster level 5
    ({"paladin": 2, "ranger": 2}, [3]),                          # 1 + 1 = caster level 2
    ({"wizard": 20}, [4, 3, 3, 3, 3, 2, 2, 1, 1]),
])
def test_spell_slots(classes, slots):
    assert R.spell_slots(classes) == slots


def test_warlock_pact_magic_is_separate():
    assert R.pact_slots(5) == (2, 3) and R.pact_slots(11) == (3, 5)
    assert R.spell_slots({"warlock": 5}) == []
    assert R.spell_slots({"warlock": 5, "wizard": 3}) == [4, 2]


def test_hit_points():
    assert R.hit_die("fighter") == 10 and R.hit_die("wizard") == 6
    assert R.max_hp({"fighter": 1}, con=14) == 12
    assert R.max_hp({"fighter": 3}, con=14) == 12 + 2 * (6 + 2)                   # average after first level
    assert R.max_hp({"fighter": 2, "wizard": 1}, con=12, first="fighter") == 11 + 7 + 5
    assert R.max_hp({"wizard": 1}, con=1) == 1                                     # at least 1 per level


@given(st.dictionaries(st.sampled_from(["barbarian", "bard", "cleric", "fighter", "paladin", "wizard"]),
                       st.integers(1, 5), min_size=1, max_size=3), st.integers(3, 20))
def test_max_hp_at_least_levels(classes, con):
    assert R.max_hp(classes, con=con) >= sum(classes.values())


def test_rests():
    pool = {"d10": 3}
    after = R.long_rest(hp=5, max_hp=30, hit_dice=pool, hit_dice_max={"d10": 5}, exhaustion=2)
    assert after == {"hp": 30, "hit_dice": {"d10": 5}, "exhaustion": 1}
    after = R.long_rest(hp=5, max_hp=30, hit_dice={"d10": 0}, hit_dice_max={"d10": 5}, exhaustion=0)
    assert after["hit_dice"] == {"d10": 2}                                         # half the max, rounded down
    after = R.long_rest(hp=5, max_hp=30, hit_dice={"d10": 0}, hit_dice_max={"d10": 1}, exhaustion=0)
    assert after["hit_dice"] == {"d10": 1}                                         # at least one


def test_condition_effects():
    e = R.condition_effects(["poisoned"])
    assert e["attack_disadvantage"] and e["check_disadvantage"]
    e = R.condition_effects(["restrained"])
    assert e["speed_zero"] and e["attacked_with_advantage"] and "dex" in e["save_disadvantage"]
    e = R.condition_effects(["paralyzed"])
    assert e["incapacitated"] and set(e["auto_fail_saves"]) == {"str", "dex"} and e["melee_crit_against"]
    e = R.condition_effects([], exhaustion=3)
    assert e["check_disadvantage"] and e["speed_half"] and e["attack_disadvantage"] and e["save_disadvantage"] == ["all"]
    assert R.condition_effects([], exhaustion=4)["hp_max_halved"]
    assert R.condition_effects([], exhaustion=6)["dead"]
    with pytest.raises(ValueError):
        R.condition_effects(["sleepy"])
    assert set(R.CONDITIONS) == {"blinded", "charmed", "deafened", "frightened", "grappled", "incapacitated",
                                 "invisible", "paralyzed", "petrified", "poisoned", "prone", "restrained",
                                 "stunned", "unconscious", "exhaustion"}
