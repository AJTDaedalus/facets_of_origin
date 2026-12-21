"""Regressions from the slice 6.11 review (docs/REVIEW_dmsuite_p6_spell_tail.md, R1-R17). The SRD 5.1 text is the
authority for every spell's row: the pinned tables below were read from it, and the checks after them compare
the rows with the text, which only a test may parse. Packs here are invented fixtures."""
import json
import re

import pytest

from dmsuite.rules5e import classes as C
from dmsuite.rules5e import packschema as PS
from dmsuite.rules5e import play as P
from dmsuite.rules5e import spell_rules as SR
from dmsuite.rules5e.sheet import Sheet, SheetError, check_choices, derive
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import d20  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_p6_packs import write_pack
from tests.dmsuite.test_p6_sheet import caster, spells
from tests.dmsuite.test_p6_spell_tail import (MANEUVER_CLASS, _srd_lookup, cast, evs, goblins, row,  # noqa: F401
                                              sheet_of, spell, tactician)
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)

# --- R2-R5: what every SRD spell does, pinned ----------------------------------------------------------------
# what the cast does now, for every spell with damage, a save, an attack, healing or several targets
NOW = {
    "attack": """
        acid-arrow arcane-sword chill-touch contagion eldritch-blast fire-bolt guiding-bolt inflict-wounds
        plane-shift produce-flame ray-of-enfeeblement ray-of-frost scorching-ray shocking-grasp spiritual-weapon
        vampiric-touch
""",
    "negates": """
        acid-splash disintegrate poison-spray sacred-flame storm-of-vengeance vicious-mockery
""",
    "heal": """
        aid cure-wounds heal healing-word mass-cure-wounds mass-healing-word prayer-of-healing regenerate
""",
    "none": """
        alarm animal-shapes animate-objects antilife-shell antimagic-field antipathy-sympathy arcane-hand
        astral-projection beacon-of-hope black-tentacles blade-barrier bless branding-smite cloudkill
        contact-other-plane control-water darkness daylight delayed-blast-fireball detect-evil-and-good
        detect-magic detect-poison-and-disease dimension-door divine-favor enhance-ability etherealness
        faithful-hound feather-fall fire-shield flame-blade flaming-sphere fly fog-cloud forbiddance forcecage
        giant-insect globe-of-invulnerability glyph-of-warding guardian-of-faith guards-and-wards gust-of-wind
        hallow hallucinatory-terrain heroes-feast holy-aura hunters-mark invisibility longstrider magic-circle
        magnificent-mansion meld-into-stone mirage-arcane moonbeam move-earth pass-without-trace prismatic-wall
        private-sanctum programmed-illusion silence silent-image sleet-storm speak-with-plants spike-growth
        spirit-guardians stinking-cloud symbol telepathic-bond teleport teleportation-circle tiny-hut
        water-breathing water-walk web wind-walk wish word-of-recall zone-of-truth
""",
    "save": """
        animal-friendship bane banishment bestow-curse blindness-deafness calm-emotions charm-person command
        compulsion confusion divine-word dominate-beast dominate-monster dominate-person dream earthquake
        enlarge-reduce entangle enthrall eyebite faerie-fire fear flesh-to-stone geas grease hideous-laughter
        hold-monster hold-person hypnotic-pattern imprisonment levitate light mass-suggestion modify-memory
        phantasmal-killer planar-binding polymorph prismatic-spray resilient-sphere reverse-gravity scrying
        seeming slow suggestion true-polymorph wall-of-stone weird
""",
    "half": """
        blight burning-hands call-lightning chain-lightning circle-of-death cone-of-cold finger-of-death
        fire-storm fireball flame-strike freezing-sphere harm hellish-rebuke ice-storm incendiary-cloud
        insect-plague lightning-bolt meteor-swarm shatter sunbeam sunburst thunderwave wall-of-fire wall-of-ice
        wall-of-thorns wind-wall
""",
    "pool": """
        color-spray mass-heal sleep
""",
    "temp": """
        false-life
""",
    "apart": """
        feeblemind heat-metal
""",
    "damage": """
        magic-missile
""",
}
ANY = SR.ANY
# how many targets at each slot level from the spell's own up (one number when it doesn't grow); one for the rest
COUNTS = {
    "acid-splash": 2, "aid": 3, "animate-objects": [10, 12, 14, 16, 18], "astral-projection": 8,
    "bane": range(3, 12), "banishment": range(1, 7), "bless": range(3, 12), "blindness-deafness": range(1, 9),
    "chain-lightning": range(4, 8), "charm-person": range(1, 10), "command": range(1, 10),
    "enhance-ability": range(1, 9), "etherealness": [1, 3, 6], "feather-fall": 5, "fly": range(1, 8),
    "giant-insect": 10, "heroes-feast": 12, "hold-monster": range(1, 6), "hold-person": range(1, 9),
    "invisibility": range(1, 9), "longstrider": range(1, 10), "magic-missile": range(3, 12), "mass-cure-wounds": 6,
    "mass-healing-word": 6, "mass-suggestion": 12, "prayer-of-healing": 6, "scorching-ray": range(3, 11), "slow": 6,
    "telepathic-bond": 8, "teleport": 8, "water-breathing": 10, "water-walk": 10, "wind-walk": 10, "wish": 20,
    "word-of-recall": 5,
}
# spells that catch anyone in an area, or name any number of creatures
MANY = set("""
    alarm animal-shapes antilife-shell antimagic-field antipathy-sympathy beacon-of-hope black-tentacles
    blade-barrier burning-hands call-lightning calm-emotions circle-of-death cloudkill color-spray compulsion
    cone-of-cold confusion control-water darkness daylight delayed-blast-fireball detect-evil-and-good
    detect-magic detect-poison-and-disease divine-word earthquake entangle enthrall faerie-fire fear fire-storm
    fireball flame-strike flaming-sphere fog-cloud forbiddance forcecage freezing-sphere
    globe-of-invulnerability glyph-of-warding grease guardian-of-faith guards-and-wards gust-of-wind hallow
    hallucinatory-terrain holy-aura hypnotic-pattern ice-storm incendiary-cloud insect-plague lightning-bolt
    magic-circle magnificent-mansion mass-heal meteor-swarm mirage-arcane moonbeam move-earth pass-without-trace
    prismatic-spray prismatic-wall private-sanctum programmed-illusion reverse-gravity seeming shatter silence
    silent-image sleep sleet-storm speak-with-plants spike-growth spirit-guardians stinking-cloud
    storm-of-vengeance sunbeam sunburst symbol teleportation-circle thunderwave tiny-hut wall-of-fire
    wall-of-ice wall-of-stone wall-of-thorns web weird wind-wall zone-of-truth
""".split())
# the damage that comes later: (dice at the spell's own level, at level 9, type, save, half, needs an attack)
LATER = {
    "acid-arrow": [("2d4", "9d4", "acid", None, False, False)],
    "arcane-hand": [("4d8", "12d8", "force", None, False, True), ("2d6+MOD", "10d6+MOD", "bludgeoning", None, False,
        False)],
    "arcane-sword": [("3d10", "3d10", "force", None, False, True)],
    "bestow-curse": [("1d8", "1d8", "necrotic", None, False, False)],
    "black-tentacles": [("3d6", "3d6", "bludgeoning", "dex", False, False)],
    "blade-barrier": [("6d10", "6d10", "slashing", "dex", True, False)],
    "branding-smite": [("2d6", "9d6", "radiant", None, False, False)],
    "call-lightning": [("3d10", "9d10", "lightning", "dex", True, False)],
    "cloudkill": [("5d8", "9d8", "poison", "con", True, False)],
    "contact-other-plane": [("6d6", "6d6", "psychic", "int", False, False)],
    "control-water": [("2d8", "2d8", "bludgeoning", "str", True, False)],
    "delayed-blast-fireball": [("12d6", "14d6", "fire", "dex", True, False)],
    "dimension-door": [("4d6", "4d6", "force", None, False, False)],
    "divine-favor": [("1d4", "1d4", "radiant", None, False, False)],
    "dream": [("3d6", "3d6", "psychic", None, False, False)],
    "earthquake": [("5d6", "5d6", "bludgeoning", "dex", True, False)],
    "enlarge-reduce": [("1d4", "1d4", None, None, False, False)],
    "faithful-hound": [("4d8", "4d8", "piercing", None, False, True)],
    "fire-shield": [("2d8", "2d8", "fire", None, False, False)],
    "flame-blade": [("3d6", "6d6", "fire", None, False, True)],
    "flaming-sphere": [("2d6", "9d6", "fire", "dex", True, False)],
    "forbiddance": [("5d10", "5d10", None, None, False, False)],
    "geas": [("5d10", "5d10", "psychic", None, False, False)],
    "glyph-of-warding": [("5d8", "11d8", None, "dex", True, False)],
    "guardian-of-faith": [("20", "20", "radiant", "dex", True, False)],
    "heat-metal": [("2d8", "9d8", "fire", None, False, False)],
    "hunters-mark": [("1d6", "1d6", None, None, False, False)],
    "incendiary-cloud": [("10d8", "10d8", "fire", "dex", True, False)],
    "insect-plague": [("4d10", "8d10", "piercing", "con", True, False)],
    "meld-into-stone": [("6d6", "6d6", "bludgeoning", None, False, False)],
    "moonbeam": [("2d10", "9d10", "radiant", "con", True, False)],
    "phantasmal-killer": [("4d10", "9d10", "psychic", "wis", False, False)],
    "prismatic-spray": [("10d6", "10d6", None, None, False, False)],
    "prismatic-wall": [("10d6", "10d6", None, "dex", True, False)],
    "produce-flame": [("1d8", "1d8", "fire", None, False, True)],
    "spike-growth": [("2d4", "2d4", "piercing", None, False, False)],
    "spirit-guardians": [("3d8", "9d8", "radiant", "wis", True, False)],
    "spiritual-weapon": [("1d8+MOD", "4d8+MOD", "force", None, False, True)],
    "storm-of-vengeance": [("1d6", "1d6", "acid", None, False, False), ("10d6", "10d6", "lightning", "dex", True,
        False), ("2d6", "2d6", "bludgeoning", None, False, False), ("1d6", "1d6", "cold", None, False, False)],
    "sunbeam": [("6d8", "6d8", "radiant", "con", True, False)],
    "symbol": [("10d10", "10d10", "necrotic", "con", True, False)],
    "teleport": [("3d10", "3d10", "force", None, False, False)],
    "vampiric-touch": [("3d6", "9d6", "necrotic", None, False, True)],
    "wall-of-fire": [("5d8", "10d8", "fire", None, False, False)],
    "wall-of-ice": [("5d6", "8d6", "cold", "con", True, False)],
    "wall-of-thorns": [("7d8", "10d8", "slashing", "dex", True, False)],
    "web": [("2d4", "2d4", "fire", None, False, False)],
    "weird": [("4d10", "4d10", "psychic", "wis", False, False)],
}


def every():
    from dmsuite.rules5e import core as R
    return {s["index"]: s for s in R._srd("Spells")}


def words(s):
    return " ".join(s["desc"] + s.get("higher_level", []))


def test_r5_every_srd_spell_is_classified_and_nothing_else_is():
    have = set(every())
    assert set(SR.SPELLS) | SR.PLAIN == have and not set(SR.SPELLS) & SR.PLAIN
    pinned = {k: now for now, ks in NOW.items() for k in ks.split()}
    assert {k: v["now"] for k, v in SR.SPELLS.items()} == pinned
    assert set(COUNTS) | MANY | set(LATER) <= set(pinned) and set(NOW) == set(SR.NOW)


def test_r5_every_target_count_is_pinned():
    for k, s in every().items():
        lvl = s["level"]
        got = [SR.target_count(k, s, n, 1) for n in (range(lvl, 10) if lvl else (0,))]
        want = COUNTS.get(k, ANY if k in MANY else 1)
        assert got == (list(want) if not isinstance(want, int) else [want] * len(got)), k


def flat(k, s, level):
    got = SR.later(k, s, level, 1)
    parts = [got, *got.pop("also", [])] if got else []
    assert all(p["when"] for p in parts), k
    return [(p["expr"].replace(" ", ""), p["type"], p.get("save"), p.get("half", False), p.get("attack", False)) for p in parts]


def test_r3_every_later_damage_is_pinned_with_its_upcasting():
    got = {}
    for k, s in every().items():
        rows = [(a[0], b[0], *a[1:]) for a, b in zip(flat(k, s, s["level"]), flat(k, s, 9))]
        if rows:
            got[k] = rows
    assert got == LATER


# spells left out of SPELLS whose text still has a save, a spell attack or damage dice, with why they roll nothing
PLAIN_WITH_SAVES = {
    "alter-self", "shapechange",                                    # the caster's own body
    "foresight", "gaseous-form", "haste", "protection-from-evil-and-good", "protection-from-poison", "raise-dead",
    "resistance", "resurrection", "warding-bond",                   # a bonus or penalty to saves
    "detect-thoughts", "dispel-evil-and-good", "magic-jar",         # a later action asks the save
    "irresistible-dance", "power-word-stun", "sanctuary",           # a save to end it, or by an attacker later
}


def test_r5_the_rows_agree_with_the_srd_text():
    num = dict(zip("two three four five six seven eight nine ten eleven twelve twenty".split(), [*range(2, 13), 20]))
    # Animate Dead, Create Undead, Plane Shift: the count is of undead controlled, or travellers, not the one attacked;
    # Etherealness's is for higher slots
    other = {"animate-dead", "create-undead", "plane-shift", "etherealness"}
    for k, s in every().items():
        t, r = words(s), SR.rules(k, s)
        if re.search(r"saving throw|spell attack|\d+d\d+[^.]*damage|damage[^.]*\d+d\d+", t, re.I):
            assert k in SR.SPELLS or k in PLAIN_WITH_SAVES, k
        if s.get("damage") or s.get("heal_at_slot_level"):
            assert k in SR.SPELLS and (r["now"] not in ("none", "save") or r["later"]), k
        halves = r["now"] == "half" or any(x["half"] for x in r["later"])
        # an arrow's splash, weapon damage, and a ray whose half goes with its colour
        if k not in ("acid-arrow", "ray-of-enfeeblement", "prismatic-spray"):
            assert halves == bool(re.search(r"half as much|half damage", t)), k
        if re.search(r"any number of (\w+ )?creatures", t):
            assert SR.target_count(k, s, s["level"], 1) == ANY, k
        m = re.search(r"(?:up to|maximum of) (\w+)(?: \w+)? creatures", t, re.I)
        if m and m.group(1).lower() in num and k not in other:
            assert SR.target_count(k, s, s["level"], 1) == num[m.group(1).lower()], k
        if re.search(r"one additional (creature|humanoid|bolt)|an additional creature", t):
            assert SR.target_count(k, s, 9, 1) == SR.target_count(k, s, s["level"], 1) + 9 - s["level"], k


def test_r5_damage_grows_as_the_text_says_where_the_data_has_no_higher_slots():
    want = {"disintegrate": ("10d6+40", "19d6+40"), "freezing-sphere": ("10d6", "13d6"), "flame-strike": ("4d6", "8d6"),
            "wall-of-fire": ("5d8", "10d8"), "sleep": ("5d8", "21d8"), "color-spray": ("6d10", "22d10"),
            "fireball": ("8d6", "14d6")}
    for k, (own, top) in want.items():
        s = spell(k)
        assert (SR.dice(k, s, s["level"], 5)[0], SR.dice(k, s, 9, 5)[0]) == (own, top), k
        assert P._dice(top, 3), k


def test_an_unknown_spell_takes_several_targets_and_follows_its_fields():
    data = {"name": "Hearthspark", "level": 1, "damage": [{"damage_type": {"index": "fire"}, "damage_at_slot_level": {"1": "2d4"}}]}
    assert SR.target_count("hearthspark", data, 1, 1) == ANY and SR.rules("hearthspark", data)["now"] == "damage"
    dc = lambda ok: {**data, "dc": {"dc_type": {"index": "dex"}, "dc_success": ok}}
    assert [SR.rules("hearthspark", dc(x))["now"] for x in ("half", "none", "other")] == ["half", "negates", "apart"]
    assert SR.rules("hearthspark", dc("half"))["save"] == "dex"
    assert SR.rules("hearthspark", {**data, "attack_type": "ranged"})["now"] == "attack"
    assert SR.rules("hearthspark", {"level": 1})["now"] == "none" and SR.rules("hearthspark")["save"] is None
    assert SR.later("hearthspark", data, 1, 1) is None


# --- R2-R5 at the table ---------------------------------------------------------------------------------------
def mk(client, tb, cls, lvl, *sp, x=1, **kw):
    c = create(client, tb["tokens"], tb["cid"], caster(cls, lvl, spells=spells(*sp), **kw))
    return {**c, "token": add(client, tb, kind="pc", character=c["id"], x=x, y=1).json()["id"]}


def saves(client, tb, role="dm"):
    return client.get(f"{tb['base']}/table", headers=auth(tb["tokens"][role])).json().get("saves") or []


def rolls(client, tb, role="dm"):
    return [e["payload"] for e in evs(client, tb, role, "roll")]


def test_r2_heat_metal_burns_whatever_the_save_says(table, client, goblins):
    c = mk(client, table, "druid", 5, "heat-metal")
    assert cast(client, table, "player", char=c["id"], spell="heat-metal", level=2, targets=[goblins[0]["id"]])["type"] == "ack"
    r = rolls(client, table)[-1]
    assert r["expr"] == "2d8" and r["card"]["kind"] == "damage" and r["card"]["type"] == "fire"
    assert r["card"]["target_id"] == goblins[0]["id"]
    sv = saves(client, table)[-1]
    assert sv["ability"] == "con" and sv["damage"] is None             # it only decides whether the object is dropped
    later = r["card"]["spell"]["later"]
    assert later["expr"] == "2d8" and "save" not in later and "half" not in later


@pytest.mark.parametrize("cls,lvl,slug,slot,later", [
    ("wizard", 15, "delayed-blast-fireball", 8, "13d6"), ("druid", 5, "flame-blade", 2, "3d6"),
    ("wizard", 7, "fire-shield", 4, "2d8"), ("paladin", 5, "divine-favor", 1, "1d4"),
    ("wizard", 7, "faithful-hound", 4, "4d8")])
def test_r3_nothing_is_rolled_or_saved_before_it_happens(table, client, goblins, cls, lvl, slug, slot, later):
    c = mk(client, table, cls, lvl, slug)
    got = cast(client, table, "player", char=c["id"], spell=slug, level=slot, targets=[goblins[0]["id"]])
    assert got["type"] == "ack", got
    assert not rolls(client, table) and not saves(client, table)
    note = evs(client, table, "player", "note")[-1]["payload"]["spell"]["later"]
    assert note["expr"] == later
    assert ("to_hit" in note) == (slug in ("flame-blade", "faithful-hound"))
    line = next(r for r in sheet_of(client, table, c)["derived"]["spells"] if r["slug"] == slug)
    assert line["aims"] is False and line["attack"] is None               # R14: the dialog offers no picks


def test_r3_sleep_and_mass_heal_roll_one_pool_and_no_damage(table, client, goblins):
    c = mk(client, table, "wizard", 5, "sleep")
    assert cast(client, table, "player", char=c["id"], spell="sleep", level=2, targets=[g["id"] for g in goblins])["type"] == "ack"
    r = rolls(client, table)
    assert len(r) == 1 and r[0]["expr"] == "7d8" and r[0]["card"]["kind"] == "spell" and "target" not in r[0]["card"]
    assert "hit points" in r[0]["label"]


def test_r4_call_lightning_asks_one_save_for_half(table, client, goblins):
    c = mk(client, table, "druid", 5, "call-lightning")
    assert cast(client, table, "player", char=c["id"], spell="call-lightning", level=3,
                targets=[g["id"] for g in goblins])["type"] == "ack"
    sv = saves(client, table)[-1]
    assert sv["ability"] == "dex" and sv["half"] is True and sv["damage"]["type"] == "lightning" and len(sv["entries"]) == 3
    assert not rolls(client, table)
    later = evs(client, table, "player", "note")[-1]["payload"]["spell"]["later"]
    assert later["save"] == "dex" and later["half"] is True and later["expr"] == "3d10"


def test_r5_prayer_of_healing_takes_six_and_r15_rolls_one_amount(table, client, goblins):
    c = mk(client, table, "cleric", 5, "prayer-of-healing")
    ids = [g["id"] for g in goblins]
    assert cast(client, table, "player", char=c["id"], spell="prayer-of-healing", level=2, targets=ids)["type"] == "ack"
    r = rolls(client, table)
    assert [x["card"]["target_id"] for x in r] == ids and len({x["text"] for x in r}) == 1


def test_r5_slow_takes_six_and_not_seven(table, client, goblins):
    c = mk(client, table, "wizard", 5, "slow")
    more = [add(client, table, kind="monster", monster="goblin", x=2 + i, y=5).json()["id"] for i in range(4)]
    ids = [g["id"] for g in goblins] + more
    got = cast(client, table, "player", char=c["id"], spell="slow", level=3, targets=ids)
    assert got["type"] == "error" and "6 targets" in got["message"]
    assert cast(client, table, "player", char=c["id"], spell="slow", level=3, targets=ids[:6])["type"] == "ack"


# --- R1: a fighting style counts once -------------------------------------------------------------------------
def two(style, second="paladin", **kw):
    other = f"{'ranger-' if second == 'ranger' else ''}fighting-style-{style}"
    return Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 2}, {"cls": second, "level": 2}],
                                 "choices": [{"cls": "fighter", "level": 1, "feature": "fighter-fighting-style",
                                              "choice": f"fighter-fighting-style-{style}"},
                                             {"cls": second, "level": 2, "feature": f"{second}-fighting-style", "choice": other}],
                                 "weapons": [{"slug": "longsword"}, {"slug": "longbow"}], **kw})


@pytest.mark.parametrize("style,second", [("defense", "paladin"), ("dueling", "paladin"), ("archery", "ranger"),
                                          ("protection", "paladin")])
def test_r1_one_style_in_two_classes_counts_once_and_is_refused(style, second):
    look, both = _srd_lookup(), two(style, second)
    one = both.model_copy(update={"choices": both.choices[:1]})
    a, b = derive(one, look), derive(both, look)
    assert a["ac"] == b["ac"] and a["reactions"] == b["reactions"]
    for w in ("longsword", "longbow"):
        assert (row(a, w)["to_hit"], row(a, w)["damage"]) == (row(b, w)["to_hit"], row(b, w)["damage"])
    with pytest.raises(SheetError, match="taken twice"):
        check_choices(both, look, one)
    check_choices(both, look, both)                       # a sheet that has it already can still be saved
    offered = next(c for c in C.open_choices(one.classes[1], 2, one.choices, look, one) if "style" in c["feature"])
    assert both.choices[1].choice not in [o["slug"] for o in offered["options"]] and offered["options"]


def test_r1_two_different_styles_still_add_up():
    s = two("defense")
    s = s.model_copy(update={"choices": [s.choices[0], s.choices[1].model_copy(update={"choice": "fighting-style-dueling"})]})
    look = _srd_lookup()
    check_choices(s, look, s.model_copy(update={"choices": s.choices[:1]}))
    d = derive(s, look)
    assert d["ac"] == derive(s.model_copy(update={"choices": []}), look)["ac"] + 1 and row(d, "longsword")["damage"] == "1d8+5"


def test_r1_a_packs_copy_of_a_style_counts_once_and_a_maneuver_isnt_a_style():
    defense = {"choice": "fighter-fighting-style-defense", "text": "Fighting Style: Defense", "effect": {"armored_ac": 1}}
    pack = {"choice": "test-guard-defense", "text": "Guard's Way: Defense", "effect": {"armored_ac": 1}}
    own = {"choice": "test-stonefoot", "text": "Guard's Way: Stonefoot", "effect": {"armored_ac": 1}}
    assert C.style_bonuses([defense, pack])["armored_ac"] == 1 and C.style_bonuses([defense, own, own])["armored_ac"] == 2
    assert C.style_key("shove-strike", "Shove Strike", {"spends": "tactic-dice"}) is None


# --- R6: one use of a maneuver spends one die -----------------------------------------------------------------
def test_r6_the_same_use_sent_twice_spends_one_die(world, client, tactician):
    t, cid = world["tokens"], world["cid"]
    u = f"/api/campaigns/{cid}/characters/{tactician['id']}/maneuvers/sure-aim"
    left = lambda r: next(x for x in r.json()["derived"]["maneuvers"] if x["slug"] == "sure-aim")["left"]
    a = client.post(u, json={"key": "first-tap-1"}, headers=auth(t["player"]))
    b = client.post(u, json={"key": "first-tap-1"}, headers=auth(t["player"]))
    assert a.status_code == b.status_code == 200 and left(a) == left(b) == 3
    assert a.json()["version"] == b.json()["version"]
    assert left(client.post(u, json={"key": "second-tap"}, headers=auth(t["player"]))) == 2
    notes = [e for e in client.get(f"/api/campaigns/{cid}/events", headers=auth(t["dm"])).json()
             if e["type"] == "note" and "Sure Aim" in e["payload"]["text"]]
    assert len(notes) == 2
    assert client.post(u, json={"key": "x"}, headers=auth(t["player"])).status_code == 422


def test_r6_a_maneuver_picked_twice_lists_once():
    c = {"feature": "a", "choice": "shove-strike", "cls": "fighter", "text": "Tactics: Shove Strike", "effect": {"spends": "tactic-dice"}}
    assert len(C.maneuver_rows([c, {**c, "feature": "b"}], [{"id": "tactic-dice", "name": "Tactic Dice", "left": 2}])) == 1


# --- the nits -------------------------------------------------------------------------------------------------
def test_r7_targets_are_on_the_casters_scene(table, client, goblins):
    c = mk(client, table, "wizard", 5, "fireball")
    base, dm = table["base"], auth(table["tokens"]["dm"])
    there = client.post(f"{base}/scenes", json={"source": "maps/camp.dd2vtt"}, headers=dm).json()["id"]
    far = client.post(f"{base}/tokens", json={"scene": there, "kind": "monster", "monster": "goblin", "x": 2, "y": 2}, headers=dm).json()
    for ids in ([goblins[0]["id"], far["id"]], [far["id"]]):
        got = cast(client, table, "dm", char=c["id"], spell="fireball", level=3, targets=ids)
        assert got["type"] == "error" and "scene" in got["message"]
    assert not any(sheet_of(client, table, c)["sheet"]["slots_used"]) and not saves(client, table)
    offered = client.get(f"{base}/characters/{c['id']}/targets", headers=dm).json()
    assert {t["id"] for t in offered} == {c["token"], *(g["id"] for g in goblins)}


def test_r7_the_offered_targets_are_what_the_caster_sees(table, client, goblins):
    c = mk(client, table, "wizard", 5, "fireball")
    hidden = add(client, table, kind="monster", monster="goblin", x=6, y=6, hidden=True).json()
    get = lambda role: client.get(f"{table['base']}/characters/{c['id']}/targets", headers=auth(table["tokens"][role]))
    assert hidden["id"] in {t["id"] for t in get("dm").json() if t["hidden"]}
    mine = get("player").json()
    assert {t["id"] for t in mine} == {c["token"], *(g["id"] for g in goblins)} and not any(t["hidden"] for t in mine)
    assert get("spectator").status_code == 403


def test_r8_a_players_cantrips_dont_push_out_the_gms_save(table, client, goblins):
    c = mk(client, table, "cleric", 5, "sacred-flame")
    ids = [g["id"] for g in goblins]
    assert client.post(f"{table['base']}/saves", json={"tokens": ids, "ability": "dex", "dc": 30, "label": "Falling rubble",
                       "damage": {"amount": 5}}, headers=auth(table["tokens"]["dm"])).status_code == 200
    from dmsuite.server.routes import table as TB
    for _ in range(TB.KEEP_SAVES + 1):
        assert cast(client, table, "player", char=c["id"], spell="sacred-flame", targets=ids[:1])["type"] == "ack"
    kept = saves(client, table)
    assert len(kept) == TB.KEEP_SAVES and "Falling rubble" in [s["label"] for s in kept]


def test_r12_a_gms_cast_counts_the_casters_conditions(table, client, goblins, d20):
    c = mk(client, table, "wizard", 5, "fire-bolt")
    sheet = sheet_of(client, table, c)
    assert client.put(f"{table['base']}/characters/{c['id']}", headers=auth(table["tokens"]["dm"]),
                      json={"version": sheet["version"], "sheet": {**sheet["sheet"], "conditions": ["poisoned"]}}).status_code == 200
    d20(10)
    for role in ("dm", "player"):
        assert cast(client, table, role, char=c["id"], spell="fire-bolt", targets=[goblins[0]["id"]], own="dis")["type"] == "ack"
        r = rolls(client, table)[-1]
        assert r["mode"] == "dis" and r["card"]["from"] == c["token"]
        assert any("poisoned" in e["why"] for e in r["card"]["effects"])
    # the player's own advantage cancels it, once
    cast(client, table, "player", char=c["id"], spell="fire-bolt", targets=[goblins[0]["id"]], own="dis", mode="adv")
    assert "mode" not in rolls(client, table)[-1]
    assert "from" not in rolls(client, table, "player")[-1]["card"]
    assert cast(client, table, "player", char=c["id"], spell="fire-bolt", targets=[goblins[0]["id"]], own="x")["type"] == "error"


def test_r13_the_compendium_says_what_a_monsters_cast_does(table, client):
    get = lambda slug, q="?caster=9": client.get(f"/api/campaigns/{table['cid']}/compendium/spell/{slug}{q}",
                                                 headers=auth(table["tokens"]["dm"])).json()
    ray = get("scorching-ray")["cast"]
    assert ray["now"] == "attack" and ray["count"] == 3 and ray["dice"] == "2d6"
    assert get("magic-missile")["cast"]["now"] == "damage"
    beam = get("moonbeam")["cast"]
    assert beam["now"] == "none" and beam["dice"] is None and beam["later"]["expr"] == "2d10"
    assert get("fire-bolt")["cast"]["dice"] == "2d10" and get("call-lightning")["cast"]["save"] == "dex"
    assert "cast" not in get("moonbeam", "")


def test_r14_only_spells_that_act_now_offer_targets(table, client):
    c = create(client, table["tokens"], table["cid"], caster("druid", 5, spells=[
        {"slug": x, "source": "other"} for x in ("moonbeam", "heat-metal", "call-lightning", "cure-wounds", "sleep", "fire-bolt")]))
    rows = {r["slug"]: r for r in sheet_of(client, table, c)["derived"]["spells"]}
    assert {k for k, r in rows.items() if r["aims"]} == {"heat-metal", "call-lightning", "cure-wounds", "fire-bolt"}
    assert {k for k, r in rows.items() if r["asks"]} == {"heat-metal", "call-lightning"}


def test_an_unknown_spells_extra_targets_share_one_damage_roll(table, client, goblins, campaigns_root):
    write_pack(campaigns_root / "vale", [{"kind": "spell", "slug": "hearthspark", "name": "Hearthspark", "data": {
        "level": 1, "school": {"index": "evocation", "name": "Evocation"}, "classes": [{"index": "wizard", "name": "Wizard"}],
        "damage": [{"damage_type": {"index": "fire"}, "damage_at_slot_level": {"1": "6d6"}}]}}], name="sparks")
    c = mk(client, table, "wizard", 5, "hearthspark")
    ids = [g["id"] for g in goblins]
    got = cast(client, table, "player", char=c["id"], spell="hearthspark", level=1, targets=ids)
    assert got["type"] == "ack", got
    r = rolls(client, table)
    assert [x["card"]["target_id"] for x in r] == ids and len({x["text"] for x in r}) == 1
    assert all(x["card"]["kind"] == "damage" for x in r)


def test_r16_the_schemas_example_names_no_book_resource():
    bad = json.loads(json.dumps(MANEUVER_CLASS["data"]))
    bad["features"][0]["choose"]["options"][0]["effect"] = "strong"
    assert any("tactic-dice" in p for p in PS.problems("subclass", bad))
