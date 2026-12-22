"""Phase 6.5a (T6.16-T6.20): a live sheet that derives from the player's choices (P6-D8).

Class resources come from SRD 5.1 class data, spells known and prepared are counted against the class rule,
casting spends the right slot on the server, and attunement, inspiration and condition-driven roll modes
are kept by the server. Numbers a player could get wrong are never taken from the client (DESIGN D-S7).
"""
import pytest

from dmsuite.rules5e import play as P
from dmsuite.rules5e import rests as RS
from dmsuite.rules5e.sheet import Lookup, Sheet, derive
from tests.dmsuite.conftest import auth, register
from tests.dmsuite.test_attacks import d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_events_ws import connect, send

ABIL = {"str": 10, "dex": 14, "con": 14, "int": 16, "wis": 14, "cha": 16}


def caster(cls, level, name="Bram", **extra):
    return {**FIGHTER, "name": name, "classes": [{"cls": cls, "level": level}], "armor": None, "shield": False,
            "abilities": dict(ABIL), "saves": [], "weapons": [], **extra}


def res(classes, abilities=ABIL):
    return {r["id"]: r for r in P.class_resources(classes, abilities)}


def url(cid, char_id, tail=""):
    return f"/api/campaigns/{cid}/characters/{char_id}{tail}"


def put(client, t, cid, c, role="player", **change):
    cur = client.get(url(cid, c["id"]), headers=auth(t[role])).json()
    return client.put(url(cid, c["id"]), json={"version": cur["version"], "sheet": {**cur["sheet"], **change}},
                      headers=auth(t[role]))


def events(client, t, cid, role="dm"):
    return client.get(f"/api/campaigns/{cid}/events", headers=auth(t[role])).json()


def notes(client, t, cid):
    return [e["payload"]["text"] for e in events(client, t, cid) if e["type"] == "note"]


# --- T6.18: class resources from SRD data, at levels 1, 5, 11 and 20 ------------------------------------
# (class, level) -> {resource id: (max, refill)}; None as a maximum is "unlimited"
TABLE = {
    ("barbarian", 1): {"rage": (2, "long")}, ("barbarian", 5): {"rage": (3, "long")},
    ("barbarian", 11): {"rage": (4, "long")}, ("barbarian", 20): {"rage": (None, "long")},
    ("bard", 1): {"bardic-inspiration": (3, "long")}, ("bard", 5): {"bardic-inspiration": (3, "short")},
    ("bard", 11): {"bardic-inspiration": (3, "short")}, ("bard", 20): {"bardic-inspiration": (3, "short")},
    ("cleric", 1): {}, ("cleric", 5): {"channel-divinity": (1, "short")},
    ("cleric", 11): {"channel-divinity": (2, "short")}, ("cleric", 20): {"channel-divinity": (3, "short")},
    ("druid", 1): {}, ("druid", 5): {"wild-shape": (2, "short")}, ("druid", 11): {"wild-shape": (2, "short")},
    ("druid", 20): {"wild-shape": (None, "short")},
    ("fighter", 1): {"second-wind": (1, "short")},
    ("fighter", 5): {"second-wind": (1, "short"), "action-surge": (1, "short")},
    ("fighter", 11): {"second-wind": (1, "short"), "action-surge": (1, "short"), "indomitable": (1, "long")},
    ("fighter", 20): {"second-wind": (1, "short"), "action-surge": (2, "short"), "indomitable": (3, "long")},
    ("monk", 1): {}, ("monk", 5): {"ki": (5, "short")}, ("monk", 11): {"ki": (11, "short")},
    ("monk", 20): {"ki": (20, "short")},
    ("paladin", 1): {"divine-sense": (4, "long"), "lay-on-hands": (5, "long")},
    ("paladin", 5): {"divine-sense": (4, "long"), "lay-on-hands": (25, "long"), "channel-divinity": (1, "short")},
    ("paladin", 11): {"divine-sense": (4, "long"), "lay-on-hands": (55, "long"), "channel-divinity": (1, "short")},
    ("paladin", 20): {"divine-sense": (4, "long"), "lay-on-hands": (100, "long"), "channel-divinity": (1, "short")},
    ("ranger", 1): {}, ("ranger", 5): {}, ("ranger", 11): {}, ("ranger", 20): {},
    ("rogue", 1): {}, ("rogue", 5): {}, ("rogue", 11): {}, ("rogue", 20): {},
    ("sorcerer", 1): {}, ("sorcerer", 5): {"sorcery-points": (5, "long")},
    ("sorcerer", 11): {"sorcery-points": (11, "long")}, ("sorcerer", 20): {"sorcery-points": (20, "long_part_short")},
    ("warlock", 1): {}, ("warlock", 5): {}, ("warlock", 11): {}, ("warlock", 20): {},
    ("wizard", 1): {"arcane-recovery": (1, "long")}, ("wizard", 5): {"arcane-recovery": (1, "long")},
    ("wizard", 11): {"arcane-recovery": (1, "long")}, ("wizard", 20): {"arcane-recovery": (1, "long")},
}


@pytest.mark.parametrize("cls,level", sorted(TABLE))
def test_t618_class_resources_by_level(cls, level):
    got = {k: (v["max"], v["refill"]) for k, v in res({cls: level}).items()}
    assert got == TABLE[(cls, level)]


def test_t618_details_from_the_data():
    assert res({"bard": 1})["bardic-inspiration"]["die"] == "d6"
    assert res({"bard": 11})["bardic-inspiration"]["die"] == "d10"
    assert res({"bard": 1}, {**ABIL, "cha": 8})["bardic-inspiration"]["max"] == 1      # at least once
    assert res({"paladin": 1}, {**ABIL, "cha": 8})["divine-sense"]["max"] == 1
    assert "6 slot levels" in res({"wizard": 11})["arcane-recovery"]["detail"]
    assert res({"sorcerer": 20})["sorcery-points"]["short_regain"] == 4


def test_t618_cleric_and_paladin_share_one_channel_divinity():
    got = res({"cleric": 6, "paladin": 3})
    assert got["channel-divinity"]["max"] == 2


def test_t618_rests_refill_by_rule():
    sheet = Sheet.model_validate({**caster("fighter", 11), "class_resources_used": {
        "second-wind": 1, "action-surge": 1, "indomitable": 1}})
    look = _look()
    d = derive(sheet, look)
    short, _ = RS.short_rest(sheet, d)
    assert short.class_resources_used == {"indomitable": 1}
    long_, _ = RS.long_rest(sheet, d)
    assert long_.class_resources_used == {}


def test_t618_part_on_a_short_rest():
    sheet = Sheet.model_validate({**caster("sorcerer", 20), "class_resources_used": {"sorcery-points": 15}})
    short, _ = RS.short_rest(sheet, derive(sheet, _look()))
    assert short.class_resources_used == {"sorcery-points": 11}                       # Sorcerous Restoration: 4


def test_t618_spend_and_restore_through_the_route(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)                                                        # a fighter 3
    rows = {r["id"]: r for r in c["derived"]["class_resources"]}
    assert rows["second-wind"]["left"] == 1 and rows["action-surge"]["left"] == 1
    r = client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"}, headers=auth(t["player"]))
    assert r.status_code == 200, r.text
    assert {x["id"]: x["left"] for x in r.json()["derived"]["class_resources"]}["second-wind"] == 0
    again = client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"}, headers=auth(t["player"]))
    assert again.status_code == 409 and "none of Second Wind left" in again.json()["detail"]
    assert any("Second Wind" in n for n in notes(client, t, cid))
    back = client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "restore"}, headers=auth(t["player"]))
    assert back.status_code == 200
    over = client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "restore"}, headers=auth(t["player"]))
    assert over.status_code == 409
    nope = client.post(url(cid, c["id"], "/resources/ki"), json={"action": "spend"}, headers=auth(t["player"]))
    assert nope.status_code == 404


def test_t618_lay_on_hands_spends_points(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("paladin", 2))
    r = client.post(url(cid, c["id"], "/resources/lay-on-hands"), json={"action": "spend", "amount": 7},
                    headers=auth(t["player"]))
    assert {x["id"]: x["left"] for x in r.json()["derived"]["class_resources"]}["lay-on-hands"] == 3
    r = client.post(url(cid, c["id"], "/resources/lay-on-hands"), json={"action": "spend", "amount": 4},
                    headers=auth(t["player"]))
    assert r.status_code == 409


def test_t618_others_cant_spend_and_the_gm_can(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    other = second_player(client, world)
    assert client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"},
                       headers=auth(other)).status_code == 403
    assert client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"},
                       headers=auth(t["spectator"])).status_code == 403
    assert client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"},
                       headers=auth(t["dm"])).status_code == 200


def test_t618_a_put_cant_change_spends_and_a_level_keeps_custom_resources(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "fighter", "level": 1}],
                                "resources": [{"name": "Lucky charm", "max": 1, "used": 0, "reset": "long"}]})
    client.post(url(cid, c["id"], "/resources/second-wind"), json={"action": "spend"}, headers=auth(t["player"]))
    r = put(client, t, cid, c, class_resources_used={})
    assert r.status_code == 200 and r.json()["sheet"]["class_resources_used"] == {"second-wind": 1}
    r = put(client, t, cid, c, role="dm", classes=[{"cls": "fighter", "level": 2}])
    got = r.json()
    assert {x["id"] for x in got["derived"]["class_resources"]} == {"second-wind", "action-surge"}
    assert got["sheet"]["resources"][0]["name"] == "Lucky charm"
    assert got["sheet"]["class_resources_used"] == {"second-wind": 1}


def test_t618_rest_route_refills(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    client.post(url(cid, c["id"], "/resources/action-surge"), json={"action": "spend"}, headers=auth(t["player"]))
    client.post(f"/api/campaigns/{cid}/rest", json={"kind": "short", "chars": [c["id"]]}, headers=auth(t["dm"]))
    got = client.get(url(cid, c["id"]), headers=auth(t["player"])).json()
    assert got["sheet"]["class_resources_used"] == {}


# --- T6.16: spells known and prepared --------------------------------------------------------------------
def spells(*slugs, prepared=True):
    return [{"slug": s, "prepared": prepared} for s in slugs]


def test_t616_prepared_limit_is_level_plus_modifier(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("magic-missile", "shield", "sleep", "mage-armor")))
    lim = c["derived"]["spell_limits"]["wizard"]
    assert (lim["kind"], lim["count"], lim["max"]) == ("prepared", 4, 4) and "INT" in lim["why"]
    r = put(client, t, cid, c, spells=spells("magic-missile", "shield", "sleep", "mage-armor", "burning-hands"))
    assert r.status_code == 422 and "can prepare 4" in r.json()["detail"]
    # an unprepared spell in the spellbook is fine
    r = put(client, t, cid, c, spells=spells("magic-missile", "shield", "sleep", "mage-armor") +
            spells("burning-hands", prepared=False))
    assert r.status_code == 200, r.text
    assert len(r.json()["derived"]["spells"]) == 5


def test_t616_cantrips_count_separately(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("fire-bolt", "light", "mage-hand", "magic-missile")))
    lim = c["derived"]["spell_limits"]["wizard"]
    assert (lim["cantrips"], lim["cantrips_max"], lim["count"]) == (3, 3, 1)
    r = put(client, t, cid, c, spells=spells("fire-bolt", "light", "mage-hand", "ray-of-frost", "magic-missile"))
    assert r.status_code == 422 and "cantrip" in r.json()["detail"]


def test_t616_known_casters_count_against_the_table(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("sorcerer", 1, spells=spells("magic-missile", "shield", prepared=False)))
    lim = c["derived"]["spell_limits"]["sorcerer"]
    assert (lim["kind"], lim["count"], lim["max"]) == ("known", 2, 2)
    r = put(client, t, cid, c, spells=spells("magic-missile", "shield", "sleep", prepared=False))
    assert r.status_code == 422 and "knows 2" in r.json()["detail"]


def test_t616_paladin_prepares_half_level_plus_cha():
    lim = P.spell_limits({"paladin": 5}, ABIL)["paladin"]
    assert lim["max"] == 2 + 3
    assert P.spell_limits({"paladin": 1}, ABIL)["paladin"]["max"] == 0
    assert P.spell_limits({"cleric": 3}, {**ABIL, "wis": 8})["cleric"]["max"] == 2
    assert P.spell_limits({"cleric": 1}, {**ABIL, "wis": 6})["cleric"]["max"] == 1     # at least one


def test_t616_the_class_list_and_the_spell_level_are_checked(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1))
    r = put(client, t, cid, c, spells=spells("cure-wounds"))
    assert r.status_code == 422 and "wizard" in r.json()["detail"]
    r = put(client, t, cid, c, spells=spells("fireball", prepared=False))
    assert r.status_code == 422 and "level 3" in r.json()["detail"]
    r = put(client, t, cid, c, spells=spells("no-such-spell"))
    assert r.status_code == 422 and "unknown spell" in r.json()["detail"]
    r = put(client, t, cid, c, spells=[{"slug": "magic-missile", "prepared": True, "cls": "cleric"}])
    assert r.status_code == 422


def test_t616_a_lower_limit_doesnt_trap_an_old_list(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("magic-missile", "shield", "sleep", "mage-armor")))
    r = put(client, t, cid, c, abilities={**ABIL, "int": 10})               # the limit drops to 1
    assert r.status_code == 200
    r = put(client, t, cid, c, notes="still fine")
    assert r.status_code == 200
    r = put(client, t, cid, c, spells=spells("magic-missile", "shield", "sleep"))       # fewer is allowed
    assert r.status_code == 200


def test_t616_a_multiclass_names_the_class_of_each_spell(world, client):
    t, cid = world["tokens"], world["cid"]
    sheet = {**caster("wizard", 3), "classes": [{"cls": "wizard", "level": 3}, {"cls": "cleric", "level": 1}],
             "spells": [{"slug": "bless", "prepared": True}, {"slug": "magic-missile", "prepared": True}]}
    c = create(client, t, cid, sheet, role="dm")
    rows = {s["slug"]: s for s in c["derived"]["spells"]}
    assert rows["bless"]["cls"] == "cleric" and rows["magic-missile"]["cls"] == "wizard"
    assert c["derived"]["spell_limits"]["cleric"]["count"] == 1


# --- T6.17: casting from the sheet -----------------------------------------------------------------------
def cast(client, t, cid, role, **body):
    ws, sock, _ = connect(client, t[role], cid)
    try:
        return send(sock, {"type": "cast", "cid": "c", **body})
    finally:
        ws.__exit__(None, None, None)


def sheet_of(client, t, cid, c):
    return client.get(url(cid, c["id"]), headers=auth(t["dm"])).json()


def test_t617_upcasting_spends_the_higher_slot_and_rolls_its_dice(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile")))
    assert c["derived"]["slots"] == [4, 2]
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=2)
    assert got["type"] == "ack", got
    assert sheet_of(client, t, cid, c)["sheet"]["slots_used"] == [0, 1]
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "4d4+4" and roll["card"]["kind"] == "damage" and roll["card"]["type"] == "force"
    assert roll["card"]["spell"]["slot"] == 2 and "Magic Missile" in roll["label"]
    assert roll["card"]["magical"] is True


def test_t617_no_free_slot_refuses_with_the_reason(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("magic-missile"), slots_used=[2]))
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=1)
    assert got["type"] == "error" and "no level 1 slot" in got["message"]
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=2)
    assert got["type"] == "error"


def test_t617_a_cantrip_is_an_attack_with_damage_by_character_level(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    d20(15)
    c = create(client, t, cid, caster("wizard", 5, spells=spells("fire-bolt")))
    got = cast(client, t, cid, "player", char=c["id"], spell="fire-bolt", mode="dis")
    assert got["type"] == "ack", got
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "d20dis+6" and roll["card"]["kind"] == "attack" and roll["mode"] == "dis"
    assert roll["card"]["damage"] == [{"expr": "2d10", "type": "fire", "magical": True}]
    assert sheet_of(client, t, cid, c)["sheet"]["slots_used"] == []


def test_t617_a_mode_only_goes_on_an_attack(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile")))
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=1, mode="adv")
    assert got["type"] == "error" and "attack" in got["message"]
    assert sheet_of(client, t, cid, c)["sheet"]["slots_used"] == []             # nothing spent


def test_t617_a_save_spell_shows_its_dc(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 5, spells=spells("fireball")))
    assert cast(client, t, cid, "player", char=c["id"], spell="fireball", level=3)["type"] == "ack"
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "8d6" and roll["card"]["dc"] == 14 and roll["card"]["dc_type"] == "dex"


def test_t617_pact_slots(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("warlock", 3, spells=spells("hellish-rebuke", "charm-person", prepared=False)))
    assert c["derived"]["pact"] == {"slots": 2, "level": 2}
    assert cast(client, t, cid, "player", char=c["id"], spell="hellish-rebuke", pact=True)["type"] == "ack"
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "3d10" and roll["card"]["spell"]["slot"] == "pact 2"           # cast at the pact level
    assert cast(client, t, cid, "player", char=c["id"], spell="charm-person", pact=True)["type"] == "ack"
    assert sheet_of(client, t, cid, c)["sheet"]["pact_used"] == 2
    got = cast(client, t, cid, "player", char=c["id"], spell="charm-person", pact=True)
    assert got["type"] == "error" and "pact" in got["message"]
    assert "Charm Person" in notes(client, t, cid)[-1] and "DC 13" in notes(client, t, cid)[-1]


def test_t617_a_ritual_needs_no_slot(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("detect-magic", prepared=False)))
    got = cast(client, t, cid, "player", char=c["id"], spell="detect-magic", level=1)
    assert got["type"] == "error" and "prepared" in got["message"]
    assert cast(client, t, cid, "player", char=c["id"], spell="detect-magic", ritual=True)["type"] == "ack"
    after = sheet_of(client, t, cid, c)["sheet"]
    assert after["slots_used"] == [] and after["concentration"] == "Detect Magic"
    assert "as a ritual" in notes(client, t, cid)[-1]
    s = create(client, t, cid, caster("sorcerer", 1, name="Sel", spells=spells("detect-magic", prepared=False)))
    got = cast(client, t, cid, "player", char=s["id"], spell="detect-magic", ritual=True)
    assert got["type"] == "error" and "ritual" in got["message"]
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", ritual=True)
    assert got["type"] == "error"


def test_t617_concentration_replaces_the_old_spell(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("cleric", 3, spells=spells("bless", "shield-of-faith")))
    assert cast(client, t, cid, "player", char=c["id"], spell="bless", level=1)["type"] == "ack"
    assert sheet_of(client, t, cid, c)["sheet"]["concentration"] == "Bless"
    assert cast(client, t, cid, "player", char=c["id"], spell="shield-of-faith", level=2)["type"] == "ack"
    got = sheet_of(client, t, cid, c)["sheet"]
    assert got["concentration"] == "Shield of Faith" and got["slots_used"] == [1, 1]
    assert "stops concentrating on Bless" in notes(client, t, cid)[-1]


def test_t617_heal_spells_add_the_modifier(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("cleric", 1, spells=spells("cure-wounds")))
    assert cast(client, t, cid, "player", char=c["id"], spell="cure-wounds", level=1)["type"] == "ack"
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "1d8+2" and roll["card"]["kind"] == "spell"


def test_t617_who_can_cast(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile")))
    other = second_player(client, world)
    got = cast(client, {"other": other}, cid, "other", char=c["id"], spell="magic-missile", level=1)
    assert got["type"] == "error" and "player" in got["message"]
    assert cast(client, t, cid, "spectator", char=c["id"], spell="magic-missile", level=1)["type"] == "error"
    assert cast(client, t, cid, "dm", char=c["id"], spell="magic-missile", level=1)["type"] == "ack"
    for bad in ({"char": c["id"], "spell": "shield", "level": 1},          # not on the sheet
                {"char": c["id"], "spell": "magic-missile", "level": "one"},
                {"char": "x", "spell": "magic-missile", "level": 1},
                {"char": 99999, "spell": "magic-missile", "level": 1}):
        assert cast(client, t, cid, "player", **bad)["type"] == "error"


def test_t617_an_unprepared_spell_cant_be_cast(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile", prepared=False)))
    rows = {s["slug"]: s for s in c["derived"]["spells"]}
    assert rows["magic-missile"]["castable"] is False and "prepare" in rows["magic-missile"]["why"]
    got = cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=1)
    assert got["type"] == "error" and "prepared" in got["message"]


def test_t617_the_derived_rows_say_why_a_spell_cant_be_cast():
    sheet = Sheet.model_validate(caster("wizard", 1, spells=spells("magic-missile", "fire-bolt"), slots_used=[2]))
    rows = {s["slug"]: s for s in derive(sheet, _look())["spells"]}
    assert rows["magic-missile"]["castable"] is False and "no free slot" in rows["magic-missile"]["why"]
    assert rows["fire-bolt"]["castable"] is True


# --- T6.19: features, attacks and equipment --------------------------------------------------------------
def test_t619_a_builder_fighter_without_weapons_has_attacks(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "weapons": []})
    assert [a["name"] for a in c["derived"]["attacks"]] == ["Unarmed strike"]
    assert c["derived"]["attacks"][0]["to_hit"] == 5 and c["derived"]["attacks"][0]["damage"] == "4"


def test_t619_versatile_damage(world, client):
    t, cid = world["tokens"], world["cid"]
    d = create(client, t, cid)["derived"]
    assert d["versatile"] == {"longsword": "1d10+3"}
    assert [a["slug"] for a in d["attacks"]] == ["longsword", "longbow", "unarmed-strike"]


def test_t619_features_up_to_level_with_subclass():
    sheet = Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 3, "subclass": "champion"}]})
    feats = derive(sheet, _look())["features"]
    names = [f["name"] for f in feats]
    assert "Second Wind" in names and "Action Surge (1 use)" in names and "Improved Critical" in names
    assert "Extra Attack" not in names
    crit = next(f for f in feats if f["name"] == "Improved Critical")
    assert crit["level"] == 3 and crit["source"] == "Champion" and crit["desc"]


def test_t619_weight_carried_against_capacity():
    sheet = Sheet.model_validate({**FIGHTER, "inventory": [{"name": "Rope", "qty": 2, "weight": 10}]})
    got = derive(sheet, _look())["carried"]
    # chain mail 55, shield 6, longsword 3, longbow 2, two ropes 20
    assert got == {"weight": 86, "capacity": 16 * 15}


# --- T6.20: inspiration, attunement, conditions on rolls -------------------------------------------------
def test_t620_inspiration_is_granted_by_the_gm_and_spent_by_the_player(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "inspiration": True})
    assert c["sheet"]["inspiration"] is False                         # a player can't give it to themselves
    insp = url(cid, c["id"], "/inspiration")
    assert client.post(insp, json={"action": "grant"}, headers=auth(t["player"])).status_code == 403
    assert put(client, t, cid, c, inspiration=True).json()["sheet"]["inspiration"] is False
    assert client.post(insp, json={"action": "spend"}, headers=auth(t["player"])).status_code == 409
    r = client.post(insp, json={"action": "grant"}, headers=auth(t["dm"]))
    assert r.status_code == 200 and r.json()["sheet"]["inspiration"] is True
    assert client.post(insp, json={"action": "grant"}, headers=auth(t["dm"])).status_code == 409
    r = client.post(insp, json={"action": "spend"}, headers=auth(t["player"]))
    assert r.status_code == 200 and r.json()["sheet"]["inspiration"] is False
    texts = notes(client, t, cid)
    assert "Aria gains inspiration" in texts and "Aria spends inspiration" in texts


def test_t620_at_most_three_attuned_items(world, client):
    t, cid = world["tokens"], world["cid"]
    items = [{"name": f"Ring {i}", "attuned": True} for i in range(3)]
    c = create(client, t, cid, {**FIGHTER, "inventory": items})
    assert c["derived"]["attuned"] == 3
    r = put(client, t, cid, c, inventory=items + [{"name": "Cloak", "attuned": True}])
    assert r.status_code == 422 and "three" in r.json()["detail"]
    r = put(client, t, cid, c, inventory=items + [{"name": "Cloak", "attuned": False}])
    assert r.status_code == 200
    with pytest.raises(Exception):
        create(client, t, cid, {**FIGHTER, "name": "Four", "inventory": items + [{"name": "Cloak", "attuned": True}]})


@pytest.mark.parametrize("conds,exh,attack,check", [
    ([], 0, (None, ""), (None, "")),
    (["poisoned"], 0, ("dis", "poisoned"), ("dis", "poisoned")),
    (["frightened"], 0, ("dis", "frightened"), ("dis", "frightened")),
    (["prone"], 0, ("dis", "prone"), (None, "")),
    (["invisible"], 0, ("adv", "invisible"), (None, "")),
    (["invisible", "poisoned"], 0, (None, "invisible and poisoned cancel"), ("dis", "poisoned")),
    ([], 1, (None, ""), ("dis", "exhaustion 1")),
    ([], 3, ("dis", "exhaustion 3"), ("dis", "exhaustion 3")),
])
def test_t620_conditions_set_the_roll_mode(conds, exh, attack, check):
    got = P.roll_modes(conds, exh)
    assert (got["attack"]["mode"], got["attack"]["why"]) == attack
    assert (got["check"]["mode"], got["check"]["why"]) == check


def test_t620_saves_by_ability():
    got = P.roll_modes(["restrained"], 0)["saves"]
    assert got["dex"] == {"mode": "dis", "why": "restrained"} and got["str"]["mode"] is None
    assert P.roll_modes([], 3)["saves"]["wis"] == {"mode": "dis", "why": "exhaustion 3"}
    got = P.roll_modes(["stunned"], 0)["saves"]["str"]
    assert got["why"] == "stunned" and got["auto"] == "fail" and got["mode"] is None


def test_t620_derived_has_the_roll_modes(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "conditions": ["poisoned"]})
    assert c["derived"]["roll_modes"]["attack"] == {"mode": "dis", "why": "poisoned"}


# --- backward compatibility --------------------------------------------------------------------------
def test_an_old_stored_sheet_loads_and_derives():
    old = {k: v for k, v in caster("wizard", 3).items()}
    old["spells"] = [{"slug": "magic-missile", "prepared": True}]
    old["inventory"] = [{"name": "Rope", "qty": 1, "weight": 10, "notes": ""}]
    sheet = Sheet.model_validate(old)
    assert sheet.inspiration is False and sheet.class_resources_used == {} and sheet.spells[0].cls is None
    d = derive(sheet, _look())
    assert d["spells"][0]["cls"] == "wizard" and d["class_resources"][0]["id"] == "arcane-recovery"


def test_old_sheet_with_an_unknown_spell_still_derives():
    sheet = Sheet.model_validate({**caster("wizard", 3), "spells": [{"slug": "gone-spell", "prepared": True}]})
    d = derive(sheet, _look())
    assert d["spells"][0]["name"] == "gone-spell" and d["spells"][0]["castable"] is False


# --- helpers ------------------------------------------------------------------------------------------
def _look():
    from dmsuite.server.main import _srd_compendium
    return Lookup(_srd_compendium())


def second_player(client, world):
    t, cid = world["tokens"], world["cid"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    return register(client, code, "second_player")


# --- review S1-S15 (docs/REVIEW_dmsuite_p6_sheet.md) -----------------------------------------------------
def test_s1_subclass_spells_are_always_prepared_and_dont_count(world, client):
    t, cid = world["tokens"], world["cid"]
    mine = spells("shield-of-faith", "command", "sanctuary")                          # 3 chosen: the limit
    domain = [{"slug": "bless", "source": "subclass"}, {"slug": "cure-wounds", "source": "subclass"}]
    c = create(client, t, cid, caster("cleric", 1, spells=mine + domain))
    lim = c["derived"]["spell_limits"]["cleric"]
    assert (lim["count"], lim["max"]) == (3, 3)
    rows = {s["slug"]: s for s in c["derived"]["spells"]}
    assert rows["bless"]["source"] == "subclass" and rows["bless"]["castable"] is True
    assert cast(client, t, cid, "player", char=c["id"], spell="bless", level=1)["type"] == "ack"


def test_s1_racial_cantrips_dont_count_and_use_their_own_ability(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("fire-bolt", "light", "mage-hand")
                                      + [{"slug": "ray-of-frost", "source": "race", "ability": "int"}]))
    assert c["derived"]["spell_limits"]["wizard"]["cantrips"] == 3
    # a tiefling fighter: no casting class, thaumaturgy and hellish rebuke by Cha without a slot
    f = create(client, t, cid, {**FIGHTER, "name": "Tess", "abilities": {**FIGHTER["abilities"], "cha": 14},
                                "spells": [{"slug": "thaumaturgy", "source": "race"},
                                           {"slug": "hellish-rebuke", "source": "race", "ability": "cha"}]})
    rows = {s["slug"]: s for s in f["derived"]["spells"]}
    assert rows["hellish-rebuke"]["castable"] is True and rows["hellish-rebuke"]["dc_value"] == 12
    assert cast(client, t, cid, "player", char=f["id"], spell="hellish-rebuke")["type"] == "ack"
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["expr"] == "2d10" and roll["card"]["dc"] == 12 and "(race)" in roll["label"]


def test_s1_a_class_spell_still_needs_its_list(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1))
    assert put(client, t, cid, c, spells=[{"slug": "cure-wounds", "source": "class"}]).status_code == 422
    assert put(client, t, cid, c, spells=[{"slug": "cure-wounds", "source": "item"}]).status_code == 200
    assert put(client, t, cid, c, spells=[{"slug": "x", "source": "nonsense"}]).status_code == 422


def test_s2_eldritch_blast_rolls_a_card_per_beam(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("warlock", 11, spells=spells("eldritch-blast", prepared=False)))
    assert cast(client, t, cid, "player", char=c["id"], spell="eldritch-blast")["type"] == "ack"
    cards = [e["payload"] for e in events(client, t, cid) if e["type"] == "roll"]
    assert len(cards) == 3 and all(r["card"]["kind"] == "attack" for r in cards)
    assert "beam 3 of 3" in cards[-1]["label"] and cards[0]["card"]["damage"][0]["expr"] == "1d10"


def test_s2_scorching_ray_is_an_attack_per_ray_by_slot(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 7, spells=spells("scorching-ray")))
    assert cast(client, t, cid, "player", char=c["id"], spell="scorching-ray", level=4)["type"] == "ack"
    cards = [e["payload"] for e in events(client, t, cid) if e["type"] == "roll"]
    assert len(cards) == 5 and cards[0]["expr"].startswith("d20")
    assert cards[0]["card"]["damage"] == [{"expr": "2d6", "type": "fire", "magical": True}]


def test_s2_magic_missile_names_its_darts(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile")))
    cast(client, t, cid, "player", char=c["id"], spell="magic-missile", level=2)
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["card"]["darts"] == 4 and "4 darts" in roll["label"]


def test_s3_monk_martial_arts():
    look = _look()
    monk = Sheet.model_validate({**caster("monk", 5), "abilities": {**ABIL, "str": 10, "dex": 16},
                                 "weapons": [{"slug": "shortsword"}, {"slug": "quarterstaff"}]})
    atk = {a["slug"]: a for a in derive(monk, look)["attacks"]}
    assert atk["unarmed-strike"]["to_hit"] == 6 and atk["unarmed-strike"]["damage"] == "1d6+3"
    assert atk["shortsword"]["ability"] == "dex" and atk["shortsword"]["damage"] == "1d6+3"
    assert atk["quarterstaff"]["ability"] == "dex" and atk["quarterstaff"]["damage"] == "1d6+3"
    weak = Sheet.model_validate({**FIGHTER, "abilities": {**FIGHTER["abilities"], "str": 8}, "weapons": []})
    assert derive(weak, look)["attacks"][-1]["damage"] == "0"                     # 1 + Str, not floored at 1


def test_s5_paralyzed_saves_auto_fail():
    got = P.roll_modes(["paralyzed"], 0)["saves"]
    assert got["str"]["auto"] == "fail" and got["dex"]["auto"] == "fail" and "auto" not in got["con"]


def test_s7_restore_says_how_many_are_used(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("paladin", 2))
    client.post(url(cid, c["id"], "/resources/lay-on-hands"), json={"action": "spend", "amount": 1}, headers=auth(t["player"]))
    r = client.post(url(cid, c["id"], "/resources/lay-on-hands"), json={"action": "restore", "amount": 2},
                    headers=auth(t["player"]))
    assert r.status_code == 409 and r.json()["detail"] == "only 1 of Lay on Hands is used"


@pytest.mark.parametrize("change,why", [({"conditions": ["stunned"]}, "stunned"),
                                        ({"conditions": ["unconscious"]}, "unconscious"),
                                        ({"hp": {"current": 0, "temp": 0}}, "0 hit points"),
                                        ({"death_saves": {"failure": 3, "dead": True}, "hp": {"current": 0, "temp": 0}}, "dead")])
def test_s8_no_casting_when_down(world, client, change, why):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 3, spells=spells("magic-missile", "fire-bolt")))
    assert put(client, t, cid, c, role="dm", **change).status_code == 200
    got = cast(client, t, cid, "player", char=c["id"], spell="fire-bolt")
    assert got["type"] == "error" and why in got["message"]
    assert sheet_of(client, t, cid, c)["sheet"]["slots_used"] == []


def test_s13_the_compendium_filters_by_top_level_before_the_limit(world, client):
    t, cid = world["tokens"], world["cid"]
    got = client.get(f"/api/campaigns/{cid}/compendium?kind=spell&class=wizard&level_max=1&limit=40",
                     headers=auth(t["player"])).json()
    assert len(got) == 40 and all(h["level"] <= 1 for h in got)


def test_s14_a_pack_pact_class_learns_spells_at_its_pact_level():
    assert P.max_spell_level("hexer", 5, "pact") == 3


def test_s9_a_cast_card_names_its_character(world, client, d20):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, caster("wizard", 1, spells=spells("fire-bolt")))
    cast(client, t, cid, "player", char=c["id"], spell="fire-bolt")
    roll = [e for e in events(client, t, cid) if e["type"] == "roll"][-1]["payload"]
    assert roll["card"]["spell"]["char"] == c["id"]


def test_s11_dialog_backdrops_use_the_scrim_token():
    from pathlib import Path
    web = Path(__file__).resolve().parents[2] / "dmsuite" / "web" / "src"
    assert "--scrim:" in (web / "app.css").read_text(encoding="utf-8")
    for name in ("CharacterSheet.svelte", "ConfirmHost.svelte"):
        style = (web / "components" / name).read_text(encoding="utf-8").split("<style")[-1]
        assert "rgba(" not in style and "var(--scrim)" in style, name
