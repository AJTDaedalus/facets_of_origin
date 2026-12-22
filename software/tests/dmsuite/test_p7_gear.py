"""Phase 7.1 (T7.1-T7.5, P7-D3): items and features that move the sheet's numbers, Mage Armor, and charges.

Item tables are checked against the bundled SRD 5.1 text here, so nothing reads it at runtime (P6-D8). Pack
content in these tests is invented.
"""
import json
import random
import re

import pytest
import yaml
from hypothesis import given, settings as hyp, strategies as st

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.index import Compendium
from dmsuite.compendium.packs import PackStore
from dmsuite.rules5e import effects as E
from dmsuite.rules5e import item_rules as I
from dmsuite.rules5e import packschema as PS
from dmsuite.rules5e import play as P
from dmsuite.rules5e import rests as RS
from dmsuite.rules5e.sheet import Lookup, Sheet, SheetError, check_choices, check_references, derive, settle
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_p6_sheet import events, notes, put, url

ABIL = {"str": 14, "dex": 14, "con": 14, "int": 14, "wis": 14, "cha": 16}
SRD_ITEMS = {m["index"]: m for m in json.loads((DATA_DIR / "5e-SRD-Magic-Items.json").read_text(encoding="utf-8"))}
TEXT = {k: " ".join(m["desc"]) for k, m in SRD_ITEMS.items()}

PACK = [
    {"kind": "magic-item", "slug": "moss-ring", "name": "Moss Ring", "data": {
        "effects": {"checks": 2, "speed": 5}, "attunement": True, "charges": 4, "recharge": "1d4 daily at dawn"}},
    {"kind": "magic-item", "slug": "tin-crown", "name": "Tin Crown", "data": {
        "effects": {"ability_add": {"wis": 2}, "initiative": 3, "unarmored_ac": {"base": 12, "add": ["dex", "wis"]}}}},
    {"kind": "magic-item", "slug": "oak-shield", "name": "Oak Shield", "data": {"effects": {"ac": 1, "when": "shield"}}},
    {"kind": "subclass", "slug": "stilt-walker", "name": "Stilt Walker", "data": {"class": "fighter", "features": [
        {"level": 3, "name": "Long Legs", "effects": {"speed": {"3": 5, "7": 10}, "hp_per_level": 1}},
        {"level": 7, "name": "Steady", "effects": {"saves": {"ability": "wis", "min": 1}}}]}},
    {"kind": "feat", "slug": "road-worn", "name": "Road Worn", "data": {"speed": 10}},
]


@pytest.fixture(scope="module")
def srd():
    return Compendium.from_srd()


@pytest.fixture
def look(srd, tmp_path):
    (tmp_path / "packs").mkdir()
    (tmp_path / "packs" / "gear.yaml").write_text(yaml.safe_dump({"pack": "gear", "audience": "all", "entries": PACK}),
                                                  encoding="utf-8", newline="\n")
    packs = PackStore()
    packs.ensure(1, tmp_path)
    assert all(not s["errors"] for s in packs.status[1]), packs.status[1]
    return Lookup(srd, packs, 1)


@pytest.fixture(scope="module")
def plain(srd):
    return Lookup(srd)


def sheet(classes=(("fighter", 5),), items=(), **extra):
    return Sheet.model_validate({"name": "Bram", "race": "human", "abilities": dict(ABIL), "classes": [
        {"cls": c[0], "level": c[1], **({"subclass": c[2]} if len(c) > 2 else {})} for c in classes],
        "inventory": list(items), **extra})


def worn(slug, attuned=True, **kw):
    return {"name": slug, "slug": slug, "worn": True, "attuned": attuned, **kw}


def d(look, *items, **kw):
    return derive(sheet(items=items, **kw), look)


# --- T7.1: items know what they are ---------------------------------------------------------------------------
def test_t71_old_items_are_stored_as_they_were():
    old = {"name": "Rope", "qty": 1, "weight": 10.0, "notes": ""}
    assert sheet(items=[old]).model_dump()["inventory"] == [old]
    new = {**old, "slug": "cloak-of-protection", "worn": True, "charges_used": 2}
    assert sheet(items=[new]).model_dump()["inventory"] == [new]


def test_t71_unknown_items_are_refused_unless_already_there(plain):
    bad = sheet(items=[worn("sword-of-nowhere")])
    with pytest.raises(SheetError, match="sword-of-nowhere"):
        check_references(bad, plain)
    check_references(bad, plain, old=bad)                # one a pack no longer has doesn't lock the sheet
    check_references(sheet(items=[worn("cloak-of-protection"), {"name": "R", "slug": "rope-hempen-50-feet"}]), plain)


def test_t71_the_attunement_table_matches_the_srd_text():
    want = {k for k, m in SRD_ITEMS.items() if "requires attunement" in m["desc"][0].lower()} | {
        "hammer-of-thunderbolts"}                                    # its header leaves it out, and its text asks for it
    assert set(I.ATTUNEMENT) == want


def test_t71_an_unattuned_item_does_nothing_and_says_so(plain):
    base, got = d(plain), d(plain, worn("cloak-of-protection", attuned=False))
    assert got["ac"] == base["ac"] and got["saves"] == base["saves"]
    row = got["items"][0]
    assert row["needs_attunement"] and not row["active"] and "attune" in row["why"]
    on = d(plain, worn("cloak-of-protection"))["items"][0]
    assert on["active"] and on["why"] == "" and on["effects"] == ["+1 AC", "+1 to saves"]


def test_t71_a_gm_only_item_is_named_but_not_read(plain):
    row = d(plain, worn("hidden-thing"))["items"][0]
    assert row["known"] is False and not row["active"]


def test_t71_awarding_a_found_item_links_it(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    r = client.post(f"/api/campaigns/{cid}/loot/award", headers=auth(t["dm"]), json={"items": [
        {"name": "Cloak of Protection", "slug": "cloak-of-protection", "to": c["id"]}, {"name": "Rope", "to": c["id"]}]})
    assert r.status_code == 200, r.text
    inv = client.get(url(cid, c["id"]), headers=auth(t["player"])).json()["sheet"]["inventory"]
    assert inv[0]["slug"] == "cloak-of-protection" and "slug" not in inv[1] and "worn" not in inv[0]
    # a second one with the same name joins it, and an unlinked line of that name learns what it is
    client.post(f"/api/campaigns/{cid}/loot/award", headers=auth(t["dm"]), json={"items": [
        {"name": "rope", "slug": "rope-hempen-50-feet", "to": c["id"]}]})
    inv = client.get(url(cid, c["id"]), headers=auth(t["player"])).json()["sheet"]["inventory"]
    assert inv[1]["qty"] == 2 and inv[1]["slug"] == "rope-hempen-50-feet"


def test_t71_items_of_one_name_and_different_slugs_stay_apart():
    from dmsuite.rules5e.advancement import add_items
    out = add_items([{"name": "Ring", "qty": 1, "weight": 0, "notes": "", "slug": "ring-of-warmth"}],
                    [{"name": "Ring", "qty": 1, "slug": "ring-of-protection"}])
    assert [x["slug"] for x in out] == ["ring-of-warmth", "ring-of-protection"]


# --- T7.2: items that change numbers -----------------------------------------------------------------------------
def test_t72_every_srd_row_is_a_real_item_and_valid():
    assert set(I.EFFECTS) | set(I.CHARGES) | set(I.ATTUNEMENT) <= set(SRD_ITEMS)
    for slug, e in I.EFFECTS.items():
        assert not PS.effects_problems("effects", e), slug


def test_t72_srd_rows_agree_with_the_text():
    for slug, e in I.EFFECTS.items():
        text = TEXT[slug].lower()
        for k, words in (("ac", ("ac", "armor class")), ("saves", ("saving throws",)), ("checks", ("ability checks",)),
                         ("spell_attack", ("spell attack",)), ("pb", ("proficiency bonus",))):
            if k in e:
                assert any(w in text for w in words) and str(e[k]) in text, (slug, k)
        for a, n in e.get("ability_set", {}).items():
            assert str(n) in text, (slug, a)
        for r in e.get("resist", []):
            assert re.search(rf"resistance to {r}|{r} damage|{r}", text), (slug, r)


def test_t72_flat_bonuses(plain):
    base = d(plain)
    got = d(plain, worn("cloak-of-protection"), worn("ring-of-protection"), worn("stone-of-good-luck-luckstone"))
    assert got["ac"] == base["ac"] + 2
    assert all(got["saves"][a] == base["saves"][a] + 3 for a in base["saves"])
    assert all(got["checks"][a] == base["checks"][a] + 1 for a in base["checks"])
    assert all(got["skills"][k] == base["skills"][k] + 1 for k in base["skills"])
    assert got["initiative"] == base["initiative"] + 1            # initiative is a Dexterity check
    assert got["passive_perception"] == base["passive_perception"] + 1


def test_t72_put_away_or_none_left_does_nothing(plain):
    base = d(plain)
    for it in ({**worn("cloak-of-protection"), "worn": False}, {**worn("cloak-of-protection"), "qty": 0}):
        assert d(plain, it)["ac"] == base["ac"]


def test_t72_two_copies_count_once(plain):
    assert d(plain, worn("cloak-of-protection"), worn("cloak-of-protection"))["ac"] == d(plain)["ac"] + 1


def test_t72_ability_set_never_lowers(plain):
    assert d(plain, worn("gauntlets-of-ogre-power"))["abilities"]["str"] == 19
    strong = {**ABIL, "str": 20}
    assert d(plain, worn("gauntlets-of-ogre-power"), abilities=strong)["abilities"]["str"] == 20
    assert d(plain, worn("belt-of-giant-strength-storm"), abilities=strong)["abilities"]["str"] == 29


def test_t72_ability_add_stops_at_20_then_a_set_applies(plain):
    assert d(plain, worn("ioun-stone-of-strength"), abilities={**ABIL, "str": 19})["abilities"]["str"] == 20
    got = d(plain, worn("ioun-stone-of-strength"), worn("gauntlets-of-ogre-power"))
    assert got["abilities"]["str"] == 19


def test_t72_a_con_item_moves_hit_points_and_putting_it_away_takes_them_back(plain):
    on = sheet(items=[worn("amulet-of-health")])
    got, base = derive(on, plain), d(plain)
    assert got["max_hp"] == base["max_hp"] + 5 * 2                   # +2 to the modifier, five levels
    full = settle(on, got, new=True)
    off = full.model_copy(update={"inventory": []})
    assert settle(off, derive(off, plain), new=False).hp.current == base["max_hp"]


@pytest.mark.parametrize("slug,extra,plus", [
    ("bracers-of-defense", {}, 2), ("bracers-of-defense", {"shield": True}, 0),
    ("bracers-of-defense", {"armor": "leather-armor"}, 0), ("armor-2", {"armor": "leather-armor"}, 2), ("armor-2", {}, 0),
    ("oak-shield", {"shield": True}, 1), ("oak-shield", {}, 0)])
def test_t72_ac_conditions(look, slug, extra, plus):
    assert d(look, worn(slug), **extra)["ac"] == d(look, **extra)["ac"] + plus


def test_t72_robe_of_the_archmagi(plain):
    base = d(plain, classes=(("wizard", 5),))
    got = d(plain, worn("robe-of-the-archmagi"), classes=(("wizard", 5),))
    assert got["ac"] == 17                                        # 15 + Dex 2
    assert got["spellcasting"]["wizard"]["save_dc"] == base["spellcasting"]["wizard"]["save_dc"] + 2
    assert got["spellcasting"]["wizard"]["attack"] == base["spellcasting"]["wizard"]["attack"] + 2
    assert d(plain, worn("robe-of-the-archmagi"), classes=(("wizard", 5),), armor="plate-armor")["ac"] == 18


def test_t72_speed_and_resistance(plain):
    assert d(plain, worn("boots-of-striding-and-springing"), race="dwarf")["speed"] == 30
    got = d(plain, worn("ring-of-warmth"), resistances=["fire"])
    assert got["resistances"] == ["cold", "fire"]
    row = next(x for x in got["changes"] if x["what"] == "resistance")
    assert row == {"what": "resistance", "text": "resistance to cold", "from": "Ring of Warmth"}


def test_t72_proficiency_bonus(plain):
    got = d(plain, worn("ioun-stone-of-mastery"), saves=["str"])
    assert got["pb"] == 4 and got["saves"]["str"] == 2 + 4 and got["saves"]["dex"] == 2


def test_t72_the_sheet_says_where_changes_came_from(plain):
    got = d(plain, worn("cloak-of-protection"), worn("gauntlets-of-ogre-power"))
    assert {(x["text"], x["from"]) for x in got["changes"]} >= {
        ("+1 AC", "Cloak of Protection"), ("+1 to saves", "Cloak of Protection"), ("STR 19", "Gauntlets of Ogre Power")}
    assert {"ability": "str", "amount": 5, "from": "Gauntlets of Ogre Power"} in got["ability_sources"]
    assert got["own_abilities"]["str"] == 14


def test_t72_pack_items(look):
    base = d(look)
    got = d(look, worn("moss-ring"), worn("tin-crown", attuned=False))
    assert got["speed"] == base["speed"] + 5 and got["checks"]["str"] == base["checks"]["str"] + 2
    assert got["abilities"]["wis"] == 16 and got["ac"] == 12 + 2 + 3
    assert got["initiative"] == base["initiative"] + 3 + 2


@pytest.mark.parametrize("effects,words", [
    ({"ac": "two"}, "effects.ac"), ({"ability_set": {"luck": 3}}, "effects.ability_set"),
    ({"resist": ["cheese"]}, "effects.resist"), ({"speed": True}, "effects.speed"),
    ({"unarmored_ac": 13}, "effects.unarmored_ac"), ({"when": "tuesday"}, "effects.when"), ([1], "effects"),
    ({"hp_per_level": 1}, "effects.hp_per_level")])
def test_t72_bad_pack_effects_are_refused(effects, words):
    got = PS.problems("magic-item", {"effects": effects})
    assert got and words in got[0], got


def test_t72_misspelt_effect_keys_are_warned():
    assert any("did you mean saves" in w for w in PS.unknown_keys("magic-item", {"effects": {"savs": 1}}))
    f = {"features": [{"level": 1, "name": "X", "effects": {"sped": 5}}]}
    assert any("did you mean speed" in w for w in PS.unknown_keys("class", f))
    assert not PS.unknown_keys("magic-item", {"effects": {"saves": 1, "when": "armored"}})


def test_t72_items_dont_open_feats_or_block_increases(plain):
    """An increase is measured on the character's own score, not one an item lends (a level-up lasts longer)."""
    s = sheet((("fighter", 4),), items=[worn("belt-of-giant-strength-hill")],
              advances=[{"cls": "fighter", "level": 4, "abilities": {"str": 2}}])
    check_choices(s, plain, sheet((("fighter", 4),), items=[worn("belt-of-giant-strength-hill")]))


def test_t72_an_int_item_raises_prepared_spells(plain):
    base = d(plain, classes=(("wizard", 5),))["spell_limits"]["wizard"]["max"]
    s = sheet((("wizard", 5),), items=[worn("headband-of-intellect")])
    assert derive(s, plain)["spell_limits"]["wizard"]["max"] == base + 2


NUMBERS = ("abilities", "mods", "pb", "saves", "checks", "skills", "passives", "initiative", "ac", "attacks", "speed",
           "max_hp", "spellcasting", "spell_limits", "resistances", "changes", "ability_sources", "slots")


@hyp(max_examples=60, deadline=None)
@given(slugs=st.lists(st.sampled_from(sorted(I.EFFECTS)), max_size=5), armor=st.sampled_from([None, "leather-armor", "plate-armor"]),
       shield=st.booleans(), cls=st.sampled_from(["monk", "paladin", "barbarian", "wizard"]), level=st.integers(1, 20))
def test_t72_property_putting_items_away_restores_every_number(srd, slugs, armor, shield, cls, level):
    look = Lookup(srd)
    kw = {"classes": ((cls, level),), "armor": armor, "shield": shield}
    base = d(look, **kw)
    on = d(look, *[worn(s) for s in slugs], **kw)
    off = d(look, *[{**worn(s), "worn": False} for s in slugs], **kw)
    assert {k: off[k] for k in NUMBERS} == {k: base[k] for k in NUMBERS}
    assert all(on["abilities"][a] >= base["abilities"][a] for a in base["abilities"])          # no SRD item lowers a number
    assert on["ac"] >= base["ac"] and on["speed"] >= base["speed"]
    twice = d(look, *[worn(s) for s in slugs + slugs], **kw)
    assert {k: twice[k] for k in NUMBERS} == {k: on[k] for k in NUMBERS}


# --- T7.3: features that change numbers ---------------------------------------------------------------------------
@pytest.mark.parametrize("cls,level,extra,speed", [
    ("barbarian", 4, {}, 30), ("barbarian", 5, {}, 40), ("barbarian", 5, {"armor": "half-plate-armor"}, 40),
    ("barbarian", 5, {"armor": "plate-armor"}, 30), ("monk", 1, {}, 30), ("monk", 2, {}, 40), ("monk", 6, {}, 45),
    ("monk", 10, {}, 50), ("monk", 14, {}, 55), ("monk", 18, {}, 60), ("monk", 18, {"shield": True}, 30),
    ("monk", 18, {"armor": "leather-armor"}, 30)])
def test_t73_speed_features(plain, cls, level, extra, speed):
    assert d(plain, classes=((cls, level),), **extra)["speed"] == speed


def test_t73_monk_speed_matches_the_srd_table(plain):
    from dmsuite.rules5e import core as R
    for lv in R._srd("Levels"):
        if lv["class"]["index"] == "monk" and "subclass" not in lv:
            assert d(plain, classes=(("monk", lv["level"]),))["speed"] == 30 + lv["class_specific"]["unarmored_movement"]


def test_t73_speed_is_still_halved_and_stopped(plain):
    assert d(plain, classes=(("monk", 2),), exhaustion=2)["speed"] == 20
    assert d(plain, classes=(("monk", 2),), conditions=["grappled"])["speed"] == 0


def test_t73_draconic_resilience(plain):
    base, got = d(plain, classes=(("sorcerer", 3),)), d(plain, classes=(("sorcerer", 3, "draconic"),))
    assert got["max_hp"] == base["max_hp"] + 3 and got["ac"] == base["ac"] + 3 == 15
    multi = d(plain, classes=(("fighter", 5), ("sorcerer", 3, "draconic")))
    assert multi["max_hp"] == d(plain, classes=(("fighter", 5), ("sorcerer", 3)))["max_hp"] + 3    # sorcerer levels only
    assert d(plain, classes=(("sorcerer", 3, "draconic"),), armor="leather-armor")["ac"] == 13


def test_t73_aura_of_protection(plain):
    at = lambda lv, **kw: d(plain, classes=(("paladin", lv),), **kw)["saves"]["dex"]
    assert (at(5), at(6), at(6, abilities={**ABIL, "cha": 8})) == (2, 5, 3)
    assert at(6, conditions=["unconscious"]) == 2
    assert at(6, hp={"current": 0}) == 2


def test_t73_remarkable_athlete(plain):
    got = d(plain, classes=(("fighter", 9, "champion"),), skills={"athletics": "proficient"})
    assert got["pb"] == 4
    assert got["checks"]["str"] == 4 and got["checks"]["int"] == 2 and got["initiative"] == 4
    assert got["skills"]["athletics"] == 6 and got["skills"]["stealth"] == 4 and got["skills"]["arcana"] == 2
    odd = d(plain, classes=(("fighter", 7, "champion"), ("bard", 2)))      # +4 at 9; the better of the two halves
    assert odd["checks"]["dex"] == 4 and odd["checks"]["int"] == 4
    odd = d(plain, classes=(("fighter", 7, "champion"),))                  # half of 3, rounded up
    assert odd["checks"]["dex"] == 4


def test_t73_save_and_score_features(plain):
    assert all(v == 2 + 5 for a, v in d(plain, classes=(("monk", 14),))["saves"].items() if a != "cha")
    assert d(plain, classes=(("rogue", 15),))["saves"]["wis"] == 2 + 5
    b = d(plain, classes=(("barbarian", 20),), abilities={**ABIL, "str": 20, "con": 22})
    assert b["abilities"]["str"] == 24 and b["abilities"]["con"] == 24


def test_t73_pack_features_and_feat_speed(look):
    base = d(look, classes=(("fighter", 7),))
    got = d(look, classes=(("fighter", 7, "stilt-walker"),))
    assert got["speed"] == base["speed"] + 10 and got["max_hp"] == base["max_hp"] + 7
    assert got["saves"]["int"] == base["saves"]["int"] + 2
    feat = d(look, classes=(("fighter", 4),), advances=[{"cls": "fighter", "level": 4, "feat": "road-worn"}])
    assert feat["speed"] == 40 and any(x["from"] == "Road Worn" for x in feat["changes"])


# --- T7.4: Mage Armor ---------------------------------------------------------------------------------------------
def mage(**kw):
    return sheet((("wizard", 3),), spells=[{"slug": "mage-armor", "prepared": True, "cls": "wizard"}], **kw)


def test_t74_casting_it_sets_the_base(plain):
    s = mage()
    before = derive(s, plain)
    after, *_ = P.plan_cast(s, before, plain, "mage-armor", level=1)
    assert before["ac"] == 12 and after.mage_armor and derive(after, plain)["ac"] == 15
    assert any(x["from"] == "Mage Armor" for x in derive(after, plain)["changes"])


def test_t74_armour_ends_it_and_a_shield_doesnt(plain):
    assert derive(mage(mage_armor=True, shield=True), plain)["ac"] == 17
    assert mage(mage_armor=True, armor="leather-armor").mage_armor is False
    s = mage(armor="leather-armor")                            # cast on someone else, in armour yourself
    assert P.plan_cast(s, derive(s, plain), plain, "mage-armor", level=1)[0].mage_armor is False


def test_t74_a_long_rest_ends_it_and_a_short_one_doesnt(plain):
    s = settle(mage(mage_armor=True), derive(mage(mage_armor=True), plain), new=True)
    dd = derive(s, plain)
    assert RS.short_rest(s, dd)[0].mage_armor and not RS.long_rest(s, dd)[0].mage_armor


def test_t74_old_sheets_dont_get_the_key():
    assert "mage_armor" not in sheet().model_dump() and mage(mage_armor=True).model_dump()["mage_armor"] is True


# --- T7.5: charges ------------------------------------------------------------------------------------------------
def test_t75_the_charges_table_matches_the_srd_text():
    said = {k: int(m.group(1)) for k, t in TEXT.items() if (m := re.search(r"\b(\d+) charges", t))}
    skip = {"figurine-of-wondrous-power", "figurine-of-wondrous-power-ivory-goats", "luck-blade", "nine-lives-stealer"}
    assert {k: v[0] for k, v in I.CHARGES.items()} == {k: n for k, n in said.items() if k not in skip}
    for k, (n, dice) in I.CHARGES.items():
        m = re.search(r"regains? (all|\d+d\d+(?: ?\+ ?\d+)?) expended charges", TEXT[k])
        assert dice == (re.sub(" ", "", m.group(1)) if m else None), k


@pytest.mark.parametrize("text,dice", [("1d6 + 4 daily at dawn", "1d6+4"), ("1d3 daily at da", "1d3"),
                                       ("all daily at dawn", "all"), ("2 each dawn", "2"), ("when the moon says", None),
                                       (None, None), ({"odd": 1}, None)])
def test_t75_a_packs_recharge_reads(text, dice):
    assert I.recharge_dice(text) == dice


def test_t75_rows(look):
    row = d(look, worn("moss-ring", charges_used=1))["items"][0]
    assert row["charges"] == {"max": 4, "used": 1, "left": 3, "recharge": "1d4"}
    assert "charges" not in d(look, worn("tin-crown"))["items"][0]


@hyp(max_examples=100, deadline=None)
@given(used=st.integers(0, 60), dawns=st.integers(0, 5000), slug=st.sampled_from(sorted(I.CHARGES)), seed=st.integers())
def test_t75_property_dawns_never_overfill(used, dawns, slug, seed):
    mx, dice = I.CHARGES[slug]
    used = min(used, mx)
    left = I.after_dawns(used, dice, dawns, random.Random(seed))
    assert 0 <= left <= used
    if dawns == 0 or dice is None:
        assert left == used
    elif dawns >= mx:
        assert left == 0


@pytest.mark.parametrize("a,b,n", [(0, 359, 0), (0, 360, 1), (359, 360, 1), (360, 361, 0), (360, 360 + 1440, 1),
                                   (0, 1440 * 3, 3), (2000, 1000, 0), (-1440, 360, 2)])
def test_t75_dawns_passed(a, b, n):
    assert I.dawns_between(a, b) == n


def charge(client, t, cid, c, n, role="player", index=0, slug="wand-of-fireballs"):
    return client.post(url(cid, c["id"], "/charges"), json={"index": index, "slug": slug, "use": n}, headers=auth(t[role]))


def wand(client, t, cid, used=0, **kw):
    return create(client, t, cid, {**FIGHTER, "inventory": [
        {"name": "Wand of Fireballs", "slug": "wand-of-fireballs", "attuned": True, "charges_used": used}], **kw})


def test_t75_use_and_give_back(world, client):
    t, cid = world["tokens"], world["cid"]
    c = wand(client, t, cid)
    r = charge(client, t, cid, c, 3)
    assert r.status_code == 200 and r.json()["derived"]["items"][0]["charges"]["left"] == 4
    assert any("3 charges of Wand of Fireballs (4 of 7 left)" in x for x in notes(client, t, cid))
    assert charge(client, t, cid, c, 5).status_code == 409
    assert charge(client, t, cid, c, -4).status_code == 409
    assert charge(client, t, cid, c, -3).json()["derived"]["items"][0]["charges"]["left"] == 7
    assert charge(client, t, cid, c, 0).status_code == 422
    assert charge(client, t, cid, c, 1, index=4).status_code == 409
    assert charge(client, t, cid, c, 1, slug="wand-of-web").status_code == 409     # the list moved under the page
    assert charge(client, t, cid, c, 1, role="spectator").status_code == 403


def advance(client, t, cid, minutes):
    r = client.post(f"/api/campaigns/{cid}/calendar/advance", json={"minutes": minutes}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    return r


def left(client, t, cid, c):
    return client.get(url(cid, c["id"]), headers=auth(t["player"])).json()["derived"]["items"][0]["charges"]["left"]


def test_t75_charges_come_back_at_dawn(world, client, app):
    t, cid = world["tokens"], world["cid"]
    app.state.party_rng = random.Random(4)
    c = wand(client, t, cid, used=7)
    clock = client.get(f"/api/campaigns/{cid}/calendar", headers=auth(t["dm"])).json()
    h, m = map(int, re.search(r"(\d+):(\d+)", json.dumps(clock)).groups())
    to_dawn = (360 - (h * 60 + m)) % 1440 or 1440
    if to_dawn > 1:
        advance(client, t, cid, to_dawn - 1)
        assert left(client, t, cid, c) == 0
    advance(client, t, cid, 1)
    one = left(client, t, cid, c)
    assert 2 <= one <= 7                                                     # 1d6+1
    assert any("Wand of Fireballs regains" in x for x in notes(client, t, cid))
    advance(client, t, cid, 1440 * 7)
    assert left(client, t, cid, c) == 7


def test_t75_a_rest_past_dawn_counts(world, client, app):
    t, cid = world["tokens"], world["cid"]
    app.state.party_rng = random.Random(1)
    c = wand(client, t, cid, used=7)
    for _ in range(3):                                                     # 24 hours of rests pass one dawn
        r = client.post(f"/api/campaigns/{cid}/rest", json={"kind": "long", "chars": [c["id"]]}, headers=auth(t["dm"]))
        assert r.status_code == 200, r.text
    assert 2 <= left(client, t, cid, c) <= 7


# --- at the table --------------------------------------------------------------------------------------------------
def test_t72_wearing_through_the_sheet(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    r = put(client, t, cid, c, inventory=[worn("cloak-of-protection")])
    assert r.status_code == 200 and r.json()["derived"]["ac"] == 19
    assert put(client, t, cid, c, inventory=[worn("not-a-thing")]).status_code == 422
