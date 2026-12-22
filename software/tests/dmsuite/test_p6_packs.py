"""Phase 6.6 (T6.21-T6.25): pack mechanics, read through the same path as the bundled SRD data (P6-D8, P6-D2).

Every pack entry here is invented and named for its shape ("test warden", "round-up caster", "fixture feat"),
so no book content enters the repo. SRD 5.1 entries (CC BY 4.0) are used where the SRD has the case.
"""
import pytest
import yaml

from dmsuite.compendium.index import Compendium
from dmsuite.compendium.packs import PackStore, read_pack
from dmsuite.rules5e import classes as C
from dmsuite.rules5e import core as R
from dmsuite.rules5e import levelup as LU
from dmsuite.rules5e import play as P
from dmsuite.rules5e.sheet import Lookup, Sheet, SheetError, check_choices, check_references, derive
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create

ABIL = {"str": 10, "dex": 14, "con": 14, "int": 16, "wis": 14, "cha": 10}

WARDEN = {"kind": "class", "slug": "test-warden", "name": "Test Warden", "data": {
    "hit_die": 10, "saves": ["con", "wis"], "subclass_level": 2, "asi_levels": [3, 5],
    "multiclass": {"wis": 13},
    "features": [
        {"level": 1, "name": "Watchful Start", "desc": "A first-level fixture feature."},
        {"level": 2, "name": "Warden Style", "slug": "warden-style", "desc": "Pick one fixture style.",
         "choose": {"count": 1, "options": [{"slug": "style-a", "name": "Style A"},
                                            {"slug": "style-b", "name": "Style B"}]}},
        {"level": 3, "name": "Steady Hand", "desc": ["Two", "paragraphs."]},
    ],
    "resources": [
        {"id": "vigil", "name": "Vigil", "max": {1: 2, 3: 3}, "refill": "short"},
        {"id": "focus", "name": "Focus", "max": {"ability": "wis", "min": 1}, "refill": "long", "level": 2,
         "die": {1: "d6", 3: "d8"}},
    ],
}}
WARDEN_PATH = {"kind": "subclass", "slug": "test-warden-path", "name": "Test Warden Path", "data": {
    "class": "test-warden",
    "features": [{"level": 2, "name": "Path Gift", "desc": "A subclass fixture feature."}],
    "resources": [{"id": "path-dice", "name": "Path dice", "max": {2: 4, 5: 5}, "die": "d8", "refill": "short"}],
}}
THIRD = {"kind": "subclass", "slug": "third-caster-path", "name": "Third-Caster Path", "data": {
    "class": {"index": "fighter"}, "spellcasting_type": "third", "spellcasting_ability": "int",
    "features": [{"level": 3, "name": "Fixture Spellcasting", "desc": "Casts from the subclass."}],
}}
ROUND_UP = {"kind": "class", "slug": "round-up-caster", "name": "Round-Up Caster", "data": {
    "hit_die": 8, "saves": ["con", "int"], "spellcasting_type": "half_round_up", "spellcasting_ability": "int",
    "subclass_level": 3, "asi_levels": [4, 8], "cantrips_known": {1: 2, 10: 3},
    "prepares": {"ability": "int", "divisor": 2},
}}
STURDY = {"kind": "feat", "slug": "fixture-sturdy", "name": "Fixture Sturdy", "data": {
    "desc": ["Fixture feat: +2 HP per level."], "hp_per_level": 2}}
QUICK = {"kind": "feat", "slug": "fixture-quick", "name": "Fixture Quick", "data": {
    "desc": ["Fixture feat: +5 initiative."], "initiative": 5}}
WATCHFUL = {"kind": "feat", "slug": "fixture-watchful", "name": "Fixture Watchful", "data": {
    "desc": ["Fixture feat: +1 Int or Wis, +5 passive Perception."],
    "ability_increase": {"from": ["int", "wis"], "amount": 1}, "passive": {"perception": 5}}}
MIGHTY = {"kind": "feat", "slug": "fixture-mighty", "name": "Fixture Mighty", "data": {
    "desc": ["Fixture feat: +1 Str, needs Str 13."], "ability_increase": {"str": 1},
    "prerequisites": {"str": 13}}}
LINEAGE = {"kind": "race", "slug": "test-lineage", "name": "Test Lineage", "data": {
    "ability_bonuses": {"dex": 2, "wis": 1}, "size": "Small", "speed": 25, "darkvision": 60,
    "languages": ["common", "Test Tongue"], "traits": ["Quiet Step"], "skills": ["stealth"]}}
DEEP = {"kind": "subrace", "slug": "test-lineage-deep", "name": "Deep Test Lineage", "data": {
    "race": "test-lineage", "ability_bonuses": [{"ability_score": {"index": "con"}, "bonus": 1}],
    "darkvision": 120, "traits": ["Deep Sight"]}}
BACKGROUND = {"kind": "background", "slug": "test-background", "name": "Test Background", "data": {
    "skills": ["history", "survival"], "tools": ["cartographer's tools"], "languages": ["Old Script"]}}

ENTRIES = [WARDEN, WARDEN_PATH, THIRD, ROUND_UP, STURDY, QUICK, WATCHFUL, MIGHTY, LINEAGE, DEEP, BACKGROUND]


def write_pack(folder, entries=ENTRIES, name="fixture"):
    (folder / "packs").mkdir(exist_ok=True)
    (folder / "packs" / f"{name}.yaml").write_text(yaml.safe_dump({"pack": name, "audience": "all",
                                                                   "entries": entries}), encoding="utf-8", newline="\n")


@pytest.fixture(scope="module")
def srd():
    return Compendium.from_srd()


@pytest.fixture
def look(srd, tmp_path):
    write_pack(tmp_path)
    store = PackStore()
    store.ensure(1, tmp_path)
    assert all(not s["errors"] for s in store.status[1]), store.status[1]
    return Lookup(srd, store, 1)


def sheet(classes, race="human", **extra):
    return Sheet.model_validate({**FIGHTER, "name": "Tess", "race": race, "classes": classes, "armor": None,
                                 "shield": False, "weapons": [], "abilities": dict(ABIL), "saves": [], **extra})


def one(cls, level, subclass=None):
    return [{"cls": cls, "level": level, **({"subclass": subclass} if subclass else {})}]


# --- T6.21: the schema, checked when the pack loads ------------------------------------------------------
def errors_for(tmp_path, entry):
    write_pack(tmp_path, [entry], name="broken")
    _, _, entries, errors = read_pack(tmp_path / "packs" / "broken.yaml")
    return entries, errors


@pytest.mark.parametrize("entry,words", [
    ({**WARDEN, "data": {**WARDEN["data"], "features": [{"level": 0, "name": "Too Soon"}]}}, "features[1].level"),
    ({**WARDEN, "data": {**WARDEN["data"], "features": [{"level": 2}]}}, "features[1] needs a name"),
    ({**WARDEN, "data": {**WARDEN["data"], "spellcasting_type": "quarter"}}, "spellcasting_type"),
    ({**WARDEN, "data": {**WARDEN["data"], "asi_levels": ["four"]}}, "asi_levels"),
    ({**WARDEN, "data": {**WARDEN["data"], "subclass_level": 25}}, "subclass_level"),
    ({**WARDEN, "data": {**WARDEN["data"], "saves": ["luck"]}}, "saves"),
    ({**WARDEN, "data": {**WARDEN["data"], "multiclass": {"wis": "high"}}}, "multiclass"),
    ({**WARDEN, "data": {**WARDEN["data"], "resources": [{"id": "x", "name": "X", "max": "lots", "refill": "short"}]}},
     "resources[1].max"),
    ({**WARDEN, "data": {**WARDEN["data"], "resources": [{"id": "x", "name": "X", "max": 2, "refill": "dawn"}]}},
     "resources[1].refill"),
    ({**WARDEN, "data": {**WARDEN["data"], "resources": [{"name": "X", "max": 2, "refill": "long"}]}}, "resources[1].id"),
    ({**WARDEN, "data": {**WARDEN["data"], "features": [{"level": 2, "name": "C", "choose": {"count": 1}}]}},
     "choose.options"),
    ({**WARDEN, "data": {**WARDEN["data"], "hit_die": 7}}, "hit_die"),
    ({**THIRD, "data": {**THIRD["data"], "class": None}}, "class"),
    ({**STURDY, "data": {"hp_per_level": "lots"}}, "hp_per_level"),
    ({**WATCHFUL, "data": {"ability_increase": {"from": ["luck"], "amount": 1}}}, "ability_increase"),
    ({**MIGHTY, "data": {"prerequisites": {"str": "big"}}}, "prerequisites"),
    ({**LINEAGE, "data": {**LINEAGE["data"], "size": "Enormous"}}, "size"),
    ({**LINEAGE, "data": {**LINEAGE["data"], "ability_bonuses": {"luck": 2}}}, "ability_bonuses"),
    ({**LINEAGE, "data": {**LINEAGE["data"], "languages": "common"}}, "languages"),
    ({**BACKGROUND, "data": {"skills": ["juggling"]}}, "skills"),
])
def test_t621_schema_errors_are_readable(tmp_path, entry, words):
    entries, errors = errors_for(tmp_path, entry)
    assert entries == [] and len(errors) == 1
    assert words in errors[0] and entry["slug"] in errors[0] and "broken.yaml entry 1" in errors[0], errors


def test_t621_the_fixture_pack_loads_clean(look):
    assert look.get("class", "test-warden")["hit_die"] == 10


def test_t621_srd_shaped_pack_entries_still_load(tmp_path, srd):
    """A pack entry copied in the SRD's own shape (lists of references) passes the schema."""
    dwarf = srd.get("race", "dwarf")["data"]
    fighter = srd.get("class", "fighter")["data"]
    entries, errors = errors_for(tmp_path, {"kind": "race", "slug": "stout-folk", "name": "Stout Folk",
                                            "data": {k: v for k, v in dwarf.items() if k not in ("index", "name")}})
    assert errors == [] and entries
    entries, errors = errors_for(tmp_path, {"kind": "class", "slug": "old-soldier", "name": "Old Soldier",
                                            "data": {k: v for k, v in fighter.items() if k not in ("index", "name")}})
    assert errors == [] and entries


# --- T6.21: one path for SRD and pack classes --------------------------------------------------------------
def test_t621_srd_class_rules_come_through_the_same_function(look):
    f = C.class_rules("fighter", look)
    assert f["subclass_level"] == 3 and f["asi_levels"] == [4, 6, 8, 12, 14, 16, 19] and f["hit_die"] == 10
    assert f["saves"] == ["str", "con"] and f["caster"] is None
    assert ("fighter-fighting-style" in [x["slug"] for x in f["features"]])
    w = C.class_rules("wizard", look)
    assert w["caster"] == "full" and w["ability"] == "int" and w["subclass_level"] == 2


def test_t621_pack_class_rules(look):
    w = C.class_rules("test-warden", look)
    assert w["subclass_level"] == 2 and w["asi_levels"] == [3, 5] and w["saves"] == ["con", "wis"]
    assert [x["name"] for x in w["features"]] == ["Watchful Start", "Warden Style", "Steady Hand"]
    assert w["features"][0]["slug"] == "watchful-start"                 # a slug from the name when none is given
    assert w["features"][2]["desc"] == ["Two", "paragraphs."]


def test_t621_pack_class_levels_up_with_features_and_asi(look):
    assert [f["name"] for f in LU.features_at("test-warden", 2, "test-warden-path", look=look)] == \
        ["Warden Style", "Path Gift"]
    assert LU.subclass_level("test-warden", look=look) == 2
    assert LU.asi_at("test-warden", 3, look=look) and not LU.asi_at("test-warden", 4, look=look)
    assert LU.subclass_options("test-warden", look=look) == [{"slug": "test-warden-path", "name": "Test Warden Path"}]
    # the SRD calls stay as they were
    assert LU.subclass_level("fighter") == 3 and LU.asi_at("fighter", 4)


def test_t621_pack_multiclass_prerequisite(look):
    assert LU.multiclass_problems({**ABIL, "wis": 12}, ["fighter"], "test-warden", look=look) == \
        ["Test Warden needs WIS 13"]
    assert LU.multiclass_problems({**ABIL, "str": 13}, ["fighter"], "test-warden", look=look) == []


def test_t621_pack_features_on_the_sheet(look):
    d = derive(sheet(one("test-warden", 3, "test-warden-path")), look)
    names = [(f["name"], f["source"]) for f in d["features"]]
    assert ("Watchful Start", "Test Warden") in names and ("Path Gift", "Test Warden Path") in names
    assert ("Steady Hand", "Test Warden") in names


def test_t621_pack_resources_derive_and_refill(look):
    d = derive(sheet(one("test-warden", 1)), look)
    rows = {r["id"]: r for r in d["class_resources"]}
    assert rows["vigil"]["max"] == 2 and "focus" not in rows and "path-dice" not in rows
    d = derive(sheet(one("test-warden", 3, "test-warden-path")), look)
    rows = {r["id"]: r for r in d["class_resources"]}
    assert rows["vigil"]["max"] == 3 and rows["vigil"]["refill"] == "short"
    assert rows["focus"]["max"] == 2 and rows["focus"]["die"] == "d8" and rows["focus"]["refill"] == "long"
    assert rows["path-dice"]["max"] == 4 and rows["path-dice"]["die"] == "d8"
    assert P.refill(d["class_resources"], {"vigil": 2, "focus": 1, "path-dice": 3}, "short") == {"focus": 1}


def test_t621_pack_resource_spend_route(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write_pack(campaigns_root / "vale")
    c = create(client, t, cid, {**FIGHTER, "classes": one("test-warden", 3, "test-warden-path")})
    r = client.post(f"/api/campaigns/{cid}/characters/{c['id']}/resources/path-dice", json={"action": "spend"},
                    headers=auth(t["player"]))
    assert r.status_code == 200
    assert {x["id"]: x["left"] for x in r.json()["derived"]["class_resources"]}["path-dice"] == 3


def test_s6_srd_use_counted_features():
    """Review S6: the simple SRD features with a use count join the class resources through the same specs."""
    def rows(classes, ab=ABIL):
        return {r["id"]: r for r in C.spec_resources([type("CL", (), {"cls": k, "level": v, "subclass": None})()
                                                       for k, v in classes.items()], None, ab)}
    assert rows({"cleric": 10})["divine-intervention"]["max"] == 1 and "divine-intervention" not in rows({"cleric": 9})
    assert rows({"paladin": 14}, {**ABIL, "cha": 16})["cleansing-touch"]["max"] == 3
    assert rows({"paladin": 14}, {**ABIL, "cha": 8})["cleansing-touch"]["max"] == 1
    w = rows({"warlock": 17})
    assert [k for k in w if k.startswith("mystic-arcanum")] == ["mystic-arcanum-6", "mystic-arcanum-7",
                                                                 "mystic-arcanum-8", "mystic-arcanum-9"]
    assert "mystic-arcanum-7" not in rows({"warlock": 12})
    assert rows({"rogue": 20})["stroke-of-luck"]["refill"] == "short"
    assert rows({"wizard": 20})["signature-spells"]["max"] == 2
    assert rows({"warlock": 20})["eldritch-master"]["refill"] == "long"


def test_s6_the_srd_resources_reach_the_derived_sheet(look):
    d = derive(sheet(one("cleric", 10)), look)
    ids = [r["id"] for r in d["class_resources"]]
    assert ids[0] == "channel-divinity" and "divine-intervention" in ids


# --- T6.22: caster types from subclasses, and round-up half casters ----------------------------------------
def test_t622_third_caster_subclass_gets_slots_from_its_subclass_level(look):
    assert derive(sheet(one("fighter", 3)), look)["slots"] == []
    d = derive(sheet(one("fighter", 3, "third-caster-path")), look)
    assert d["slots"] == [2] and d["spellcasting"]["fighter"]["ability"] == "int"
    assert derive(sheet(one("fighter", 7, "third-caster-path")), look)["slots"] == [4, 2]
    # in a multiclass it adds a third of its levels
    mc = derive(sheet([{"cls": "fighter", "level": 6, "subclass": "third-caster-path"}, {"cls": "wizard", "level": 1}]),
                look)
    assert mc["slots"] == [4, 2]                                         # caster level 2 + 1 = 3


def test_t622_round_up_half_caster_alone(look):
    assert derive(sheet(one("round-up-caster", 1)), look)["slots"] == [2]
    assert derive(sheet(one("round-up-caster", 2)), look)["slots"] == [2]
    assert derive(sheet(one("round-up-caster", 3)), look)["slots"] == [3]
    assert derive(sheet(one("round-up-caster", 5)), look)["slots"] == [4, 2]
    assert R.spell_slots({"x": 1}, round_up_casters={"x"}) == [2]


def test_t622_round_up_half_caster_in_a_multiclass(look):
    mc = derive(sheet([{"cls": "round-up-caster", "level": 1}, {"cls": "fighter", "level": 1}]), look)
    assert mc["slots"] == [2]                                            # still the only caster: its own table
    mc = derive(sheet([{"cls": "round-up-caster", "level": 1}, {"cls": "wizard", "level": 1}]), look)
    assert mc["slots"] == [3]                                            # 1 + 1 (rounded up)
    mc = derive(sheet([{"cls": "round-up-caster", "level": 3}, {"cls": "paladin", "level": 3}]), look)
    assert mc["slots"] == [4, 2]                                         # 2 + 1 = 3


def test_t622_pack_caster_prepares_and_knows_cantrips(look):
    d = derive(sheet(one("round-up-caster", 3)), look)
    lim = d["spell_limits"]["round-up-caster"]
    assert lim["kind"] == "prepared" and lim["max"] == 1 + 3 and lim["cantrips_max"] == 2 and lim["max_level"] == 1
    assert P.max_spell_level("round-up-caster", 5, "half_round_up") == 2


# --- T6.23: feats and ability increases -------------------------------------------------------------------
def test_t623_increases_apply_with_a_cap_of_20(look):
    s = sheet(one("fighter", 8), abilities={**ABIL, "str": 19},
              advances=[{"cls": "fighter", "level": 4, "abilities": {"str": 2}},
                        {"cls": "fighter", "level": 6, "abilities": {"con": 1, "dex": 1}}])
    d = derive(s, look)
    assert d["abilities"]["str"] == 20 and d["abilities"]["con"] == 15 and d["abilities"]["dex"] == 15
    assert d["mods"]["con"] == 2 and d["saves"]["str"] == 5
    assert s.abilities["str"] == 19                                      # the stored base is untouched


def test_t623_feat_mechanics(look):
    base = derive(sheet(one("fighter", 5)), look)
    d = derive(sheet(one("fighter", 5), advances=[{"cls": "fighter", "level": 4, "feat": "fixture-sturdy"}]), look)
    assert d["max_hp"] == base["max_hp"] + 10                            # +2 per level at level 5
    assert d["feats"][0]["name"] == "Fixture Sturdy"
    d = derive(sheet(one("fighter", 5), advances=[{"cls": "fighter", "level": 4, "feat": "fixture-quick"}]), look)
    assert d["initiative"] == base["initiative"] + 5
    d = derive(sheet(one("fighter", 5), advances=[{"cls": "fighter", "level": 4, "feat": "fixture-watchful",
                                                  "abilities": {"wis": 1}}]), look)
    assert d["abilities"]["wis"] == 15 and d["passive_perception"] == base["passive_perception"] + 5
    d = derive(sheet(one("fighter", 5), abilities={**ABIL, "str": 13},
                     advances=[{"cls": "fighter", "level": 4, "feat": "fixture-mighty"}]), look)
    assert d["abilities"]["str"] == 14


def test_t623_bad_advances_are_refused(look):
    def refused(advances, abilities=ABIL):
        with pytest.raises(SheetError) as e:
            check_choices(sheet(one("fighter", 8), abilities=abilities, advances=advances), look)
        return str(e.value)
    assert "+2, or +1 and +1" in refused([{"cls": "fighter", "level": 4, "abilities": {"str": 3}}])
    assert "+2, or +1 and +1" in refused([{"cls": "fighter", "level": 4, "abilities": {"str": 1}}])
    assert "isn't an ability score improvement level" in refused([{"cls": "fighter", "level": 5, "abilities": {"str": 2}}])
    assert "level 8" in refused([{"cls": "fighter", "level": 12, "abilities": {"str": 2}}])
    assert "unknown feat" in refused([{"cls": "fighter", "level": 4, "feat": "no-such-feat"}])
    assert "Int or Wis" in refused([{"cls": "fighter", "level": 4, "feat": "fixture-watchful", "abilities": {"str": 1}}])
    assert "STR 13" in refused([{"cls": "fighter", "level": 4, "feat": "fixture-mighty"}])
    assert "twice" in refused([{"cls": "fighter", "level": 4, "abilities": {"str": 2}},
                               {"cls": "fighter", "level": 4, "abilities": {"dex": 2}}])
    check_choices(sheet(one("fighter", 8), advances=[{"cls": "fighter", "level": 4, "feat": "grappler"}],
                        abilities={**ABIL, "str": 13}), look)                         # the SRD feat


def test_t623_level_up_offers_increase_or_feat(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write_pack(campaigns_root / "vale")
    c = create(client, t, cid)                                                   # fighter 3
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=fighter", headers=auth(t["player"])).json()
    assert p["asi"] is True
    feats = {f["slug"]: f for f in p["feats"]}
    assert {"grappler", "fixture-sturdy", "fixture-quick", "fixture-watchful", "fixture-mighty"} <= set(feats)
    assert feats["grappler"]["ok"] and feats["fixture-watchful"]["increase"] == {"from": ["int", "wis"], "amount": 1}
    r = client.post(url, json={"cls": "fighter", "version": c["version"], "advance": {"abilities": {"str": 2}}},
                    headers=auth(t["player"]))
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["sheet"]["advances"] == [{"cls": "fighter", "level": 4, "abilities": {"str": 2}}]
    assert got["derived"]["abilities"]["str"] == 18 and got["sheet"]["abilities"]["str"] == 16


def test_t623_level_up_feat_and_refusals(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write_pack(campaigns_root / "vale")
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    bad = client.post(url, json={"cls": "fighter", "version": c["version"], "advance": {"abilities": {"str": 3}}},
                      headers=auth(t["player"]))
    assert bad.status_code == 422 and "+2, or +1 and +1" in bad.json()["detail"]
    r = client.post(url, json={"cls": "fighter", "version": c["version"], "advance": {"feat": "fixture-sturdy"}},
                    headers=auth(t["player"])).json()
    assert r["derived"]["max_hp"] == c["derived"]["max_hp"] + 8 + 8 and r["derived"]["feats"][0]["slug"] == "fixture-sturdy"
    url5 = url
    no = client.post(url5, json={"cls": "fighter", "version": r["version"], "advance": {"abilities": {"str": 2}}},
                     headers=auth(t["player"]))
    assert no.status_code == 422 and "no ability score improvement" in no.json()["detail"]


def test_t623_players_cant_type_advances_in(world, client):
    """Advances and choices move only through Level up for players (P6-D8); a GM may correct them."""
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": one("fighter", 4)})
    u = f"/api/campaigns/{cid}/characters/{c['id']}"
    body = {"version": c["version"], "sheet": {**c["sheet"], "advances": [{"cls": "fighter", "level": 4,
                                                                         "abilities": {"str": 2}}]}}
    assert client.put(u, json=body, headers=auth(t["player"])).status_code == 403
    assert client.put(u, json=body, headers=auth(t["dm"])).status_code == 200


# --- T6.24: race and background mechanics -----------------------------------------------------------------
def test_t624_old_sheets_keep_their_scores(look):
    """A sheet stored before this change has no `base_abilities`, so racial bonuses aren't added again."""
    old = sheet(one("fighter", 3), race="hill-dwarf")
    assert old.base_abilities is False and "base_abilities" not in old.model_dump()
    d = derive(old, look)
    assert d["abilities"] == ABIL and d["skills"]["history"] == R.check_bonus(ABIL["int"], "none", 2)
    # FIGHTER is an acolyte: an old sheet doesn't gain the background's skills on top of its own
    assert derive(Sheet.model_validate(FIGHTER), look)["skills"]["insight"] == 1


def test_t624_srd_race_bonuses_apply_to_new_sheets(look):
    d = derive(sheet(one("fighter", 3), race="hill-dwarf", base_abilities=True), look)
    assert d["abilities"]["con"] == 16 and d["abilities"]["wis"] == 15 and d["speed"] == 25
    assert d["size"] == "Medium" and "Common" in d["languages"] and "Dwarvish" in d["languages"]
    assert "Dwarven Toughness" in d["traits"] and d["darkvision"] == 60


def test_t624_pack_race_and_subrace(look):
    d = derive(sheet(one("fighter", 3), race="test-lineage", base_abilities=True), look)
    assert d["abilities"]["dex"] == 16 and d["abilities"]["wis"] == 15 and d["size"] == "Small"
    assert d["speed"] == 25 and d["darkvision"] == 60 and d["languages"] == ["Common", "Test Tongue"]
    assert d["traits"] == ["Quiet Step"] and d["skills"]["stealth"] == 3 + 2
    d = derive(sheet(one("fighter", 3), race="test-lineage-deep", base_abilities=True), look)
    assert d["abilities"]["dex"] == 16 and d["abilities"]["con"] == 15 and d["darkvision"] == 120
    assert d["traits"] == ["Quiet Step", "Deep Sight"] and d["speed"] == 25


def test_t624_race_bonus_choices(look):
    s = sheet(one("fighter", 3), race="half-elf", base_abilities=True, bonus_choices={"str": 1, "con": 1})
    check_references(s, look)
    d = derive(s, look)
    assert d["abilities"]["cha"] == 12 and d["abilities"]["str"] == 11 and d["abilities"]["con"] == 15
    with pytest.raises(SheetError, match="two"):
        check_references(sheet(one("fighter", 3), race="half-elf", base_abilities=True,
                               bonus_choices={"str": 1}), look)
    with pytest.raises(SheetError, match="CHA"):
        check_references(sheet(one("fighter", 3), race="half-elf", base_abilities=True,
                               bonus_choices={"cha": 1, "str": 1}), look)
    with pytest.raises(SheetError, match="no ability choices"):
        check_references(sheet(one("fighter", 3), race="human", base_abilities=True,
                               bonus_choices={"str": 1}), look)


def test_t624_background_skills_tools_languages(look):
    s = sheet(one("fighter", 3), background="test-background", base_abilities=True,
              tools=["dice set"], languages=["Elvish"])
    d = derive(s, look)
    assert d["skills"]["history"] == R.check_bonus(16, "proficient", 2) and d["skills"]["survival"] == 2 + 2
    assert d["tools"] == ["cartographer's tools", "dice set"]
    assert d["languages"] == ["Common", "Elvish", "Old Script"]
    d = derive(sheet(one("fighter", 3), background="acolyte", base_abilities=True), look)
    assert d["skills"]["insight"] == 2 + 2 and d["skills"]["religion"] == 3 + 2       # SRD background


def test_t624_the_builder_flag_survives_an_edit(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "race": "hill-dwarf", "base_abilities": True})
    assert c["derived"]["abilities"]["con"] == 16 and c["sheet"]["base_abilities"] is True
    u = f"/api/campaigns/{cid}/characters/{c['id']}"
    body = {"version": c["version"], "sheet": {**c["sheet"], "notes": "hi"}}
    assert client.put(u, json=body, headers=auth(t["player"])).json()["derived"]["abilities"]["con"] == 16


# --- T6.25: level-up choices ------------------------------------------------------------------------------
def test_t625_srd_named_choices_in_the_plan(look):
    got = {c["feature"]: c for c in C.open_choices(sheet(one("fighter", 1)).classes[0], 2, [], look)}
    style = got["fighter-fighting-style"]
    assert style["count"] == 1 and style["name"] == "Fighting Style"
    assert "fighter-fighting-style-defense" in [o["slug"] for o in style["options"]]
    rogue = {c["feature"]: c for c in C.open_choices(sheet(one("rogue", 1)).classes[0], 1, [], look)}
    assert rogue["rogue-expertise-1"]["count"] == 2 and "skill-stealth" in [o["slug"] for o in rogue["rogue-expertise-1"]["options"]]
    lock = {c["feature"]: c for c in C.open_choices(sheet(one("warlock", 1)).classes[0], 5, [], look)}
    assert lock["eldritch-invocations"]["count"] == 3                   # invocations known at warlock 5
    assert {c["feature"] for c in C.open_choices(sheet(one("fighter", 1)).classes[0], 2,
                                                 [{"cls": "fighter", "level": 2, "feature": "fighter-fighting-style",
                                                   "choice": "fighter-fighting-style-defense"}], look)} == set()


def test_t625_pack_named_choice(look):
    got = C.open_choices(sheet(one("test-warden", 1)).classes[0], 2, [], look)
    assert [(c["feature"], c["count"], [o["slug"] for o in c["options"]]) for c in got] == \
        [("warden-style", 1, ["style-a", "style-b"])]


def test_t625_fighter_levels_1_to_4_with_choices(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": one("fighter", 1)})
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=fighter", headers=auth(t["player"])).json()
    assert [x["feature"] for x in p["choices"]] == ["fighter-fighting-style"]
    bad = client.post(url, json={"cls": "fighter", "version": c["version"],
                                 "choices": [{"feature": "fighter-fighting-style", "choice": "fireball"}]},
                      headers=auth(t["player"]))
    assert bad.status_code == 422 and "isn't an option" in bad.json()["detail"]
    c = client.post(url, json={"cls": "fighter", "version": c["version"],
                               "choices": [{"feature": "fighter-fighting-style",
                                            "choice": "fighter-fighting-style-defense"}]},
                    headers=auth(t["player"])).json()
    assert c["sheet"]["choices"] == [{"cls": "fighter", "level": 2, "feature": "fighter-fighting-style",
                                      "choice": "fighter-fighting-style-defense"}]
    assert c["derived"]["choices"][0]["text"] == "Fighting Style: Defense"
    p = client.get(f"{url}?cls=fighter", headers=auth(t["player"])).json()
    assert p["choices"] == [] and p["needs_subclass"]
    c = client.post(url, json={"cls": "fighter", "version": c["version"], "subclass": "champion"},
                    headers=auth(t["player"])).json()
    c = client.post(url, json={"cls": "fighter", "version": c["version"], "advance": {"abilities": {"con": 2}}},
                    headers=auth(t["player"])).json()
    assert c["derived"]["level"] == 4 and c["derived"]["abilities"]["con"] == 16
    assert c["sheet"]["classes"][0]["subclass"] == "champion"


def test_t625_expertise_choices_raise_skills(look):
    s = sheet(one("rogue", 1), skills={"stealth": "proficient", "perception": "proficient"},
              choices=[{"cls": "rogue", "level": 1, "feature": "rogue-expertise-1", "choice": "skill-stealth"},
                       {"cls": "rogue", "level": 1, "feature": "rogue-expertise-1", "choice": "thieves-tools"}])
    d = derive(s, look)
    assert d["skills"]["stealth"] == 2 + 4 and d["skills"]["perception"] == 2 + 2


def test_t625_level_up_learns_spells(world, client):
    t, cid = world["tokens"], world["cid"]
    bard = {**FIGHTER, "name": "Lute", "classes": one("bard", 1), "armor": None, "shield": False, "weapons": [],
            "abilities": {**FIGHTER["abilities"], "cha": 16},
            "spells": [{"slug": "vicious-mockery"}, {"slug": "light"}, {"slug": "charm-person"},
                       {"slug": "cure-wounds"}, {"slug": "healing-word"}, {"slug": "sleep"}]}
    c = create(client, t, cid, bard)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=bard", headers=auth(t["player"])).json()
    assert p["spells"] == {"cls": "bard", "kind": "known", "new_spells": 1, "new_cantrips": 0, "max_level": 1}
    r = client.post(url, json={"cls": "bard", "version": c["version"], "spells": ["thunderwave"]},
                    headers=auth(t["player"]))
    assert r.status_code == 200, r.text
    assert any(s["slug"] == "thunderwave" and s.get("cls") == "bard" for s in r.json()["sheet"]["spells"])
    too = client.post(url, json={"cls": "bard", "version": r.json()["version"], "spells": ["dispel-magic"]},
                      headers=auth(t["player"]))
    assert too.status_code == 422 and "level 3" in too.json()["detail"]


def test_t625_old_level_up_without_choices_still_works(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    r = client.post(url, json={"cls": "fighter", "version": c["version"]}, headers=auth(t["player"]))
    # review K1: the level's improvement isn't dropped; it's owed until the player picks it
    assert r.status_code == 200 and r.json()["sheet"]["advances"] == [{"cls": "fighter", "level": 4, "pending": True}]


def test_t625_pack_class_level_up_through_the_route(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write_pack(campaigns_root / "vale")
    c = create(client, t, cid, {**FIGHTER, "classes": one("test-warden", 1), "saves": ["con", "wis"]})
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=test-warden", headers=auth(t["player"])).json()
    assert p["needs_subclass"] and p["subclass_options"] == [{"slug": "test-warden-path", "name": "Test Warden Path"}]
    assert [f["name"] for f in p["features"]] == ["Warden Style"] and p["choices"][0]["feature"] == "warden-style"
    assert p["hp_gain"] == 6 + 2
    r = client.post(url, json={"cls": "test-warden", "version": c["version"], "subclass": "test-warden-path",
                               "choices": [{"feature": "warden-style", "choice": "style-b"}]},
                    headers=auth(t["player"])).json()
    assert {x["id"] for x in r["derived"]["class_resources"]} >= {"vigil", "focus", "path-dice"}
    assert r["derived"]["choices"][0]["text"] == "Warden Style: Style B"
    p = client.get(f"{url}?cls=test-warden", headers=auth(t["player"])).json()
    assert p["asi"] is True


# --- looked at in the screenshots: numbers the recorded choices and race should move ----------------------
def test_t624_hill_dwarf_toughness_and_pack_race_hp(look):
    old = derive(sheet(one("fighter", 3), race="hill-dwarf"), look)
    new = derive(sheet(one("fighter", 3), race="hill-dwarf", base_abilities=True,
                       abilities={**ABIL, "con": 12}), look)          # Con 12 + 2 = 14, the same modifier as old
    assert new["max_hp"] == old["max_hp"] + 3                          # +1 per level (SRD Dwarven Toughness)
    assert new["race_name"] == "Hill Dwarf" and old["race_name"] == "Hill Dwarf"


def test_t625_fighting_style_numbers(look):
    def d(choice, **kw):
        return derive(sheet(one("fighter", 2), choices=[{"cls": "fighter", "level": 2, "feature": "fighter-fighting-style",
                                                         "choice": choice}], **kw), look)
    plain = derive(sheet(one("fighter", 2), armor="chain-mail", weapons=[{"slug": "longbow"}]), look)
    armed = d("fighter-fighting-style-defense", armor="chain-mail", weapons=[{"slug": "longbow"}])
    assert armed["ac"] == plain["ac"] + 1
    assert d("fighter-fighting-style-defense")["ac"] == derive(sheet(one("fighter", 2)), look)["ac"]   # no armour
    archer = d("fighter-fighting-style-archery", armor="chain-mail", weapons=[{"slug": "longbow"}, {"slug": "longsword"}])
    plain = derive(sheet(one("fighter", 2), armor="chain-mail", weapons=[{"slug": "longbow"}, {"slug": "longsword"}]), look)
    assert archer["attacks"][0]["to_hit"] == plain["attacks"][0]["to_hit"] + 2
    assert archer["attacks"][1]["to_hit"] == plain["attacks"][1]["to_hit"]


def test_t624_skill_proficiency_marks_include_grants(look):
    d = derive(sheet(one("fighter", 3), background="acolyte", base_abilities=True), look)
    assert d["skill_prof"]["insight"] == "proficient" and d["skill_prof"]["athletics"] == "proficient"
    assert "arcana" not in d["skill_prof"]


# --- review K1-K12 (docs/REVIEW_dmsuite_p6_packs.md) ------------------------------------------------------
def lvl_url(cid, c):
    return f"/api/campaigns/{cid}/characters/{c['id']}"


def test_k1_an_asi_level_without_a_pick_leaves_an_owed_advance(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write_pack(campaigns_root / "vale")
    c = create(client, t, cid)                                                   # fighter 3
    r = client.post(lvl_url(cid, c) + "/level-up", json={"cls": "fighter", "version": c["version"]},
                    headers=auth(t["player"])).json()
    assert r["sheet"]["advances"] == [{"cls": "fighter", "level": 4, "pending": True}]
    assert r["derived"]["owed"] == [{"cls": "fighter", "level": 4, "text": "Ability increase or feat to choose"}]
    assert r["derived"]["abilities"] == c["derived"]["abilities"]
    # a half-made pick is owed too, not dropped
    c2 = create(client, t, cid)
    r2 = client.post(lvl_url(cid, c2) + "/level-up", json={"cls": "fighter", "version": c2["version"],
                                                           "advance": {"abilities": {}}}, headers=auth(t["player"]))
    assert r2.status_code == 200 and r2.json()["sheet"]["advances"][0]["pending"] is True
    # the player fills it later, checked as at level-up
    bad = client.post(lvl_url(cid, c) + "/advances", json={"cls": "fighter", "level": 4, "abilities": {"str": 3}},
                      headers=auth(t["player"]))
    assert bad.status_code == 422 and "+2, or +1 and +1" in bad.json()["detail"]
    ok = client.post(lvl_url(cid, c) + "/advances", json={"cls": "fighter", "level": 4, "feat": "fixture-sturdy"},
                     headers=auth(t["player"])).json()
    assert ok["sheet"]["advances"] == [{"cls": "fighter", "level": 4, "feat": "fixture-sturdy"}]
    assert ok["derived"]["owed"] == [] and ok["derived"]["feats"][0]["slug"] == "fixture-sturdy"
    # only an owed one can be filled: not a second time, not a level that isn't owed
    again = client.post(lvl_url(cid, c) + "/advances", json={"cls": "fighter", "level": 4, "abilities": {"str": 2}},
                        headers=auth(t["player"]))
    assert again.status_code == 409 and "no improvement owed" in again.json()["detail"]
    assert client.post(lvl_url(cid, c) + "/advances", json={"cls": "fighter", "level": 4, "abilities": {"str": 2}},
                       headers=auth(t["spectator"])).status_code == 403


def test_k1_a_pending_advance_carries_no_pick(look):
    with pytest.raises(SheetError, match="owed"):
        check_choices(sheet(one("fighter", 4), advances=[{"cls": "fighter", "level": 4, "pending": True,
                                                          "abilities": {"str": 2}}]), look)


BAD_VALUES = [5, "x", {"a": 1}, [1], [{"a": 1}], None, True, -3]
KEYS = {
    "class": ["hit_die", "saves", "subclass_level", "asi_levels", "features", "resources", "multiclass",
              "spellcasting_type", "spellcasting_ability", "cantrips_known", "spells_known", "prepares", "desc"],
    "subclass": ["features", "resources", "spellcasting_type", "spellcasting_ability", "spell_list",
                 "cantrips_known", "spells_known", "prepares", "desc"],
    "feat": ["desc", "prerequisites", "ability_increase", "hp_per_level", "initiative", "passive", "speed"],
    "race": ["ability_bonuses", "ability_bonus_options", "size", "speed", "darkvision", "languages", "traits",
             "skills", "tools", "hp_per_level", "desc", "starting_proficiencies"],
    "background": ["skills", "tools", "languages", "starting_proficiencies", "desc"],
}


@pytest.mark.parametrize("kind", sorted(KEYS))
def test_k2_no_bad_value_reaches_the_engine(kind, srd, tmp_path, world, client, campaigns_root):
    """Each key the engine reads, set to odd values: the schema refuses it, or the engine reads it without
    a 500, on the sheet and on a level-up preview."""
    t, cid = world["tokens"], world["cid"]
    base = {"class": WARDEN, "subclass": WARDEN_PATH, "feat": STURDY, "race": LINEAGE, "background": BACKGROUND}[kind]
    for key in KEYS[kind]:
        for value in BAD_VALUES:
            entry = {**base, "data": {**base["data"], key: value}}
            write_pack(campaigns_root / "vale", [WARDEN, WARDEN_PATH, STURDY, LINEAGE, BACKGROUND, entry]
                       if kind not in ("class", "subclass") else
                       [e for e in (WARDEN, WARDEN_PATH) if e["kind"] != kind] + [entry, STURDY, LINEAGE, BACKGROUND],
                       name="fuzz")
            sheet_in = {**FIGHTER, "race": "test-lineage", "background": "test-background", "base_abilities": True,
                        "classes": [{"cls": "test-warden", "level": 3, "subclass": "test-warden-path"}],
                        "advances": [{"cls": "test-warden", "level": 3, "feat": "fixture-sturdy"}]}
            r = client.post(f"/api/campaigns/{cid}/characters", json=sheet_in, headers=auth(t["dm"]))
            assert r.status_code in (200, 422), (key, value, r.status_code, r.text)
            if r.status_code == 200:
                ch = r.json()
                for path in ("", "/level-up?cls=test-warden", "/level-up?cls=fighter"):
                    got = client.get(lvl_url(cid, ch) + path, headers=auth(t["dm"]))
                    assert got.status_code in (200, 422), (key, value, path, got.status_code, got.text)
                client.delete(lvl_url(cid, ch), headers=auth(t["dm"]))


def test_k2_feat_desc_is_checked(tmp_path):
    entries, errors = errors_for(tmp_path, {**STURDY, "data": {"desc": 5}})
    assert entries == [] and "desc" in errors[0]


def test_k3_invocation_prerequisites_on_offer_and_apply(look):
    lock = sheet(one("warlock", 2), spells=[])
    got = {c["feature"]: c for c in C.open_choices(lock.classes[0], 2, [], look, lock)}
    offered = [o["slug"] for o in got["eldritch-invocations"]["options"]]
    assert "eldritch-invocation-lifedrinker" not in offered and "eldritch-invocation-thirsting-blade" not in offered
    assert "eldritch-invocation-agonizing-blast" not in offered                    # needs Eldritch Blast
    assert "eldritch-invocation-armor-of-shadows" in offered
    with_blast = sheet(one("warlock", 2), spells=[{"slug": "eldritch-blast"}])
    got = {c["feature"]: c for c in C.open_choices(with_blast.classes[0], 2, [], look, with_blast)}
    assert "eldritch-invocation-agonizing-blast" in [o["slug"] for o in got["eldritch-invocations"]["options"]]
    blade5 = sheet(one("warlock", 5), choices=[{"cls": "warlock", "level": 3, "feature": "pact-boon",
                                                "choice": "pact-of-the-blade"}])
    got = {c["feature"]: c for c in C.open_choices(blade5.classes[0], 5, blade5.choices, look, blade5)}
    assert "eldritch-invocation-thirsting-blade" in [o["slug"] for o in got["eldritch-invocations"]["options"]]
    with pytest.raises(SheetError, match="Lifedrinker needs warlock level 12 and Pact of the Blade"):
        check_choices(sheet(one("warlock", 2), choices=[{"cls": "warlock", "level": 2, "feature": "eldritch-invocations",
                                                          "choice": "eldritch-invocation-lifedrinker"}]), look)


def test_k3_refused_through_the_route(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": one("warlock", 1), "abilities": {**FIGHTER["abilities"], "cha": 14}})
    r = client.post(lvl_url(cid, c) + "/level-up", json={"cls": "warlock", "version": c["version"], "choices": [
        {"feature": "eldritch-invocations", "choice": "eldritch-invocation-thirsting-blade"}]}, headers=auth(t["player"]))
    assert r.status_code == 422 and "needs warlock level 5" in r.json()["detail"]


LISTED = {"kind": "subclass", "slug": "listed-third-path", "name": "Listed Third Path", "data": {
    "class": "fighter", "spellcasting_type": "third", "spellcasting_ability": "int", "spell_list": "wizard",
    "cantrips_known": {3: 2, 10: 3}, "spells_known": {3: 3, 4: 4, 7: 5}}}


def test_k4_a_caster_subclass_carries_its_list_and_tables(srd, tmp_path):
    write_pack(tmp_path, ENTRIES + [LISTED])
    store = PackStore()
    store.ensure(1, tmp_path)
    look = Lookup(srd, store, 1)
    s = sheet(one("fighter", 7, "listed-third-path"), spells=[{"slug": "fire-bolt"}, {"slug": "magic-missile"},
                                                               {"slug": "shield"}])
    check_choices(s, look)
    lim = derive(s, look)["spell_limits"]["fighter"]
    assert (lim["cantrips_max"], lim["max"], lim["max_level"], lim["kind"]) == (2, 5, 2, "known")
    with pytest.raises(SheetError, match="isn't on the wizard spell list"):
        check_choices(sheet(one("fighter", 7, "listed-third-path"), spells=[{"slug": "cure-wounds"}]), look)
    with pytest.raises(SheetError, match="knows 2 fighter cantrips"):
        check_choices(sheet(one("fighter", 7, "listed-third-path"),
                            spells=[{"slug": "fire-bolt"}, {"slug": "light"}, {"slug": "ray-of-frost"}]), look)


def test_k4_without_a_list_any_list_with_a_note(look):
    s = sheet(one("fighter", 7, "third-caster-path"), spells=[{"slug": "magic-missile"}, {"slug": "cure-wounds"}])
    check_choices(s, look)
    lim = derive(s, look)["spell_limits"]["fighter"]
    assert lim["any_list"] is True and "any class's list" in lim["note"]


def test_k5_turning_base_abilities_on_keeps_the_numbers(world, client):
    t, cid = world["tokens"], world["cid"]
    old = {**FIGHTER, "race": "hill-dwarf", "classes": one("fighter", 4),         # an acolyte with its skills marked
           "skills": {**FIGHTER["skills"], "insight": "proficient", "religion": "proficient"},
           "abilities": {**FIGHTER["abilities"], "con": 16, "wis": 13}}
    c = create(client, t, cid, old)
    before = c["derived"]
    r = client.put(lvl_url(cid, c), json={"version": c["version"], "sheet": {**c["sheet"], "base_abilities": True}},
                   headers=auth(t["dm"])).json()
    assert r["sheet"]["base_abilities"] is True
    assert r["sheet"]["abilities"]["con"] == 14 and r["sheet"]["abilities"]["wis"] == 12
    keep = ("abilities", "mods", "saves", "skills", "max_hp", "ac", "attacks", "initiative", "passives", "speed")
    assert {k: r["derived"][k] for k in keep} == {k: before[k] for k in keep}
    # and back off again
    back = client.put(lvl_url(cid, c), json={"version": r["version"], "sheet": {**r["sheet"], "base_abilities": False}},
                      headers=auth(t["dm"])).json()
    assert back["sheet"]["abilities"] == old["abilities"] and back["derived"]["max_hp"] == before["max_hp"]


def test_k6_racial_bonuses_cap_at_20(look):
    d = derive(sheet(one("fighter", 3), race="hill-dwarf", base_abilities=True, abilities={**ABIL, "con": 19}), look)
    assert d["abilities"]["con"] == 20


def test_k7_expertise_only_in_proficient_skills(look):
    rogue = sheet(one("rogue", 2), skills={"stealth": "proficient"})
    got = {c["feature"]: c for c in C.open_choices(rogue.classes[0], 2, [], look, rogue)}
    slugs = [o["slug"] for o in got["rogue-expertise-1"]["options"]]
    assert "skill-stealth" in slugs and "skill-arcana" not in slugs and "thieves-tools" in slugs
    with pytest.raises(SheetError, match="proficient"):
        check_choices(sheet(one("rogue", 2), skills={"stealth": "proficient"}, choices=[
            {"cls": "rogue", "level": 1, "feature": "rogue-expertise-1", "choice": "skill-arcana"}]), look)


def test_k8_multiclass_any_in_the_srd_list_shape(tmp_path, srd):
    srd_shape = {**WARDEN, "data": {**WARDEN["data"], "multiclass": {"any": [
        {"ability_score": {"index": "str"}, "minimum_score": 13}, {"ability_score": {"index": "dex"}, "minimum_score": 13}]}}}
    write_pack(tmp_path, [srd_shape])
    store = PackStore()
    store.ensure(1, tmp_path)
    assert not store.status[1][0]["errors"]
    look = Lookup(srd, store, 1)
    assert LU.multiclass_problems({**ABIL, "str": 10, "dex": 10}, ["wizard"], "test-warden", look=look) == \
        ["Test Warden needs STR 13 or DEX 13"]
    _, errors = errors_for(tmp_path, {**LINEAGE, "data": {**LINEAGE["data"], "speed": "quick"}})
    assert "speed" in errors[0]


def test_k9_dwarven_toughness_follows_the_trait(srd, tmp_path):
    plain = {"kind": "subrace", "slug": "hill-dwarf", "name": "Hill Dwarf", "data": {
        "race": {"index": "dwarf"}, "ability_bonuses": [{"ability_score": {"index": "wis"}, "bonus": 1}]}}
    write_pack(tmp_path, [plain])
    store = PackStore()
    store.ensure(1, tmp_path)
    replaced = derive(sheet(one("fighter", 3), race="hill-dwarf", base_abilities=True), Lookup(srd, store, 1))
    srd_only = derive(sheet(one("fighter", 3), race="hill-dwarf", base_abilities=True), Lookup(srd))
    assert srd_only["max_hp"] == replaced["max_hp"] + 3


def test_k11_lookup_all_sees_past_200(srd, tmp_path):
    feats = [{"kind": "feat", "slug": f"fixture-feat-{i:03d}", "name": f"Fixture Feat {i:03d}", "data": {"desc": "x"}}
             for i in range(230)]
    write_pack(tmp_path, feats)
    store = PackStore()
    store.ensure(1, tmp_path)
    assert len(Lookup(srd, store, 1).all("feat")) == 231                             # and the SRD's Grappler
