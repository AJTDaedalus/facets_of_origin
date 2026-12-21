"""Spells that deal more than one type of damage (review R18): every part is dealt, each through the target's own
defences, a save halves the whole, and a higher slot raises the part the SRD 5.1 says. The packs' spells and
characters here are invented fixtures."""
import json
import re

import pytest

from dmsuite.rules5e import monsters as MO
from dmsuite.rules5e import play as P
from dmsuite.rules5e import saves as SV
from dmsuite.rules5e import spell_rules as SR
from dmsuite.rules5e.sheet import Sheet, derive
from tests.dmsuite.test_p6_monster_tail import h
from tests.dmsuite.test_p6_packs import write_pack
from tests.dmsuite.test_p6_sheet import caster, spells
from tests.dmsuite.test_p6_spell_tail import _srd_lookup, cast, goblins, sheet_of, spell  # noqa: F401
from tests.dmsuite.test_p6_spell_tail_review import every, mk, rolls, saves, words
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)

FIRE, RADIANT, COLD, BLUDGEONING = "fire", "radiant", "cold", "bludgeoning"


# --- the table ----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("slug,level,grows,want", [
    ("flame-strike", 5, None, [("4d6", FIRE), ("4d6", RADIANT)]),
    ("flame-strike", 7, None, [("6d6", FIRE), ("4d6", RADIANT)]),              # the caster's choice, fire unless told
    ("flame-strike", 7, RADIANT, [("4d6", FIRE), ("6d6", RADIANT)]),
    ("ice-storm", 4, None, [("2d8", BLUDGEONING), ("4d6", COLD)]),
    ("ice-storm", 6, None, [("4d8", BLUDGEONING), ("4d6", COLD)]),             # only the hail grows
    ("meteor-swarm", 9, None, [("20d6", FIRE), ("20d6", BLUDGEONING)]),
    ("fireball", 4, None, [("9d6", FIRE)]), ("mage-armor", 1, None, []), ("cure-wounds", 2, None, [("2d8+MOD", None)])])
def test_r18_every_part_of_the_damage_at_its_slot(slug, level, grows, want):
    got = SR.parts(slug, spell(slug), level, 9, grows=grows)
    assert [(e.replace(" ", ""), k) for e, k in got] == want


def test_r18_the_srds_multi_type_spells_are_these():
    both = {k for k, s in every().items() if len(s.get("damage") or []) > 1}
    assert both == {"flame-strike", "ice-storm", "meteor-swarm"}
    # the text agrees: these are the only ones that say "XdY one damage and XdY another"
    kind = r"\d+d\d+ (?:acid|bludgeoning|cold|fire|force|lightning|necrotic|piercing|poison|psychic|radiant|slashing|thunder)"
    assert {k for k, s in every().items() if re.search(rf"{kind} damage and {kind}", words(s))} == both
    assert {k for k in every() if SR.rules(k).get("grows")} == {"flame-strike"}      # the one upcast with a choice


@pytest.mark.parametrize("amounts,success,half,want", [
    ([13, 13], True, True, 13), ([13, 12], True, True, 12), ([1, 1], True, True, 1), ([7], True, True, 3),
    ([13, 12], False, True, 25), ([13, 12], True, False, 0)])
def test_r18_a_save_halves_the_whole_once(amounts, success, half, want):
    got = SV.parts_taken(amounts, success, half)
    assert sum(got) == want == SV.damage_taken(sum(amounts), success, half) and len(got) == len(amounts)
    assert all(0 <= g <= a for g, a in zip(got, amounts))


# --- a cast at targets: the group save -----------------------------------------------------------------------
def apply(client, tb, sid):
    r = client.post(f"{tb['base']}/saves/{sid}/apply", headers=h(tb, "dm"))
    assert r.status_code == 200, r.text
    return r.json()


def hp(client, tb, tid):
    return next(t["hp"] for t in client.get(f"{tb['base']}/table", headers=h(tb, "dm")).json()["tokens"] if t["id"] == tid)


def big(client, tb, monster, x, n=200):
    t = add(client, tb, kind="monster", monster=monster, x=x, y=5).json()
    assert client.patch(f"{tb['base']}/tokens/{t['id']}", json={"hp_max": n, "hp": n}, headers=h(tb, "dm")).status_code == 200
    return t["id"]


def set_state(client, tb, change):
    """Edit the stored table state, as an older version would have left it."""
    from dmsuite.storage.models import TableState
    with client.app.state.db.session() as s:
        st = s.get(TableState, tb["cid"])
        rows = json.loads(json.dumps(st.saves))
        change(rows)
        st.saves = rows
        s.commit()


def pin(client, tb, amounts, success):
    """Fix what the last save rolled: its parts' amounts, and every entry's result."""
    def change(rows):
        sv = rows[-1]
        sv["damage"] = {**sv["damage"], "amount": sum(amounts),
                        "parts": [{**p, "amount": n} for p, n in zip(sv["damage"]["parts"], amounts)]}
        sv["entries"] = [{**e, "success": success} for e in sv["entries"]]
    set_state(client, tb, change)


def test_r18_a_group_save_keeps_each_part_for_the_targets_defences(table, client, goblins):
    c = mk(client, table, "cleric", 9, "flame-strike")
    red, plain = big(client, table, "adult-red-dragon", 6), big(client, table, "ogre", 7)     # immune to fire, and not
    got = cast(client, table, "player", char=c["id"], spell="flame-strike", level=5, targets=[red, plain])
    assert got["type"] == "ack", got
    sv = saves(client, table)[-1]
    dmg = sv["damage"]
    assert [(p["dice"], p["type"]) for p in dmg["parts"]] == [("4d6", FIRE), ("4d6", RADIANT)]
    assert dmg["amount"] == sum(p["amount"] for p in dmg["parts"]) >= 8 and dmg["magical"] is True
    seen = saves(client, table, "player")[-1]["damage"]                        # the amounts, and nothing of the dice
    assert seen == {"amount": dmg["amount"], "magical": True,
                    "parts": [{k: p[k] for k in ("amount", "type", "magical")} for p in dmg["parts"]]}
    pin(client, table, [13, 12], False)
    done = {e["token"]: e["applied"] for e in apply(client, table, sv["id"])["entries"]}
    assert done == {red: 12, plain: 25} and (hp(client, table, red), hp(client, table, plain)) == (188, 175)


def test_r18_a_success_halves_the_whole_and_then_the_defences(table, client):
    c = mk(client, table, "cleric", 9, "flame-strike")
    ogre, red = big(client, table, "ogre", 6), big(client, table, "adult-red-dragon", 7)
    cast(client, table, "player", char=c["id"], spell="flame-strike", level=5, targets=[ogre, red])
    pin(client, table, [13, 13], True)
    done = {e["token"]: e["applied"] for e in apply(client, table, saves(client, table)[-1]["id"])["entries"]}
    assert done[ogre] == 13 and done[red] in (6, 7)                             # 26 halved is 13, not 6 and 6


def test_r18_all_the_parts_are_one_hit(table, client):
    """One concentration save for the whole, not one a part."""
    c = mk(client, table, "cleric", 9, "flame-strike")
    victim = mk(client, table, "wizard", 9, "fly", x=5)
    assert cast(client, table, "player", char=victim["id"], spell="fly", level=3)["type"] == "ack"
    cast(client, table, "player", char=c["id"], spell="flame-strike", level=5, targets=[victim["token"]])
    pin(client, table, [15, 15], False)
    set_state(client, table, lambda rows: rows[-1]["entries"].__setitem__(0, {**rows[-1]["entries"][0], "roll": {"total": 1, "text": "1"}}))
    apply(client, table, next(s["id"] for s in saves(client, table) if "Flame Strike" in s["label"]))
    con = [s for s in saves(client, table) if "concentration" in s["label"]]
    assert len(con) == 1 and con[0]["dc"] == 15


def test_r18_a_save_stored_in_the_old_shape_still_works(table, client):
    ogre = big(client, table, "ogre", 6)
    r = client.post(f"{table['base']}/saves", headers=h(table, "dm"), json={
        "tokens": [ogre], "ability": "dex", "dc": 30, "damage": {"dice": "8d6", "type": "fire"}})
    assert r.status_code == 200 and "parts" not in r.json()["damage"]            # one type keeps the old shape
    set_state(client, table, lambda rows: rows[-1].update(damage={"type": "fire", "magical": True, "amount": 28, "roll": "28"}))
    assert saves(client, table, "player")[-1]["damage"] == {"type": "fire", "magical": True, "amount": 28}
    assert apply(client, table, r.json()["id"])["entries"][0]["applied"] == 28


# --- a save the GM asks (the stat block's Cast fills it) --------------------------------------------------------
def test_r18_the_gm_asks_a_save_with_two_types(table, client):
    ogre = big(client, table, "ogre", 6)
    ask = lambda dmg: client.post(f"{table['base']}/saves", headers=h(table, "dm"), json={
        "tokens": [ogre], "ability": "dex", "dc": 14, "damage": dmg})
    got = ask([{"dice": "3d8", "type": "bludgeoning", "magical": True}, {"amount": 9, "type": "cold", "magical": True}])
    assert got.status_code == 200, got.text
    parts = got.json()["damage"]["parts"]
    assert [p["type"] for p in parts] == ["bludgeoning", "cold"] and parts[1]["amount"] == 9 and 3 <= parts[0]["amount"] <= 24
    assert "parts" not in ask([{"amount": 9, "type": "cold"}]).json()["damage"]
    for bad in ([], [{"amount": 1}] * 5, [{"amount": 1}, {"type": "cold"}], [{"amount": 1}, {"dice": "2x6"}],
                [{"amount": 1}, {"amount": 1, "type": "sorrow"}]):
        assert ask(bad).status_code == 422, bad


def test_r18_a_block_cast_gives_every_part(table, client):
    get = lambda slug, q: client.get(f"/api/campaigns/{table['cid']}/compendium/spell/{slug}?caster=9{q}",
                                     headers=h(table, "dm")).json()["cast"]["parts"]
    assert get("ice-storm", "&slot=5") == [{"expr": "3d8", "type": BLUDGEONING}, {"expr": "4d6", "type": COLD}]
    assert get("fireball", "") == [{"expr": "8d6", "type": FIRE}] and get("misty-step", "") == []


def test_r18_a_monsters_own_save_with_two_types_offers_both():
    from dmsuite.rules5e import core as R
    solar = next(m for m in R._srd("Monsters") if m["index"] == "solar")
    burst = next(a for k, a in MO.features(solar)["actions"].items() if "Searing Burst" in k)["save"]
    assert (burst["dice"], burst["type"]) == ("4d6", FIRE) and burst["more"] == [{"dice": "4d6", "type": RADIANT}]


# --- no targets, attacks, later damage, the choice ---------------------------------------------------------------
def test_r18_a_cast_at_no_one_rolls_a_card_a_type(table, client):
    c = mk(client, table, "wizard", 9, "ice-storm")
    assert cast(client, table, "player", char=c["id"], spell="ice-storm", level=5)["type"] == "ack"
    got = [(r["expr"], r["card"]["kind"], r["card"]["type"]) for r in rolls(client, table)]
    assert got == [("3d8", "damage", BLUDGEONING), ("4d6", "damage", COLD)]


def pack_spell(root, **data):
    write_pack(root / "vale", [{"kind": "spell", "slug": "frostfire-lance", "name": "Frostfire Lance", "data": {
        "level": 1, "school": {"index": "evocation", "name": "Evocation"}, "classes": [{"index": "wizard", "name": "Wizard"}],
        "damage": [{"damage_type": {"index": "cold"}, "damage_at_slot_level": {"1": "2d6", "2": "3d6"}},
                   {"damage_type": {"index": "fire"}, "damage_at_slot_level": {"1": "1d6"}}], **data}}], name="lances")


def test_r18_an_attack_card_carries_every_type(table, client, goblins, campaigns_root):
    pack_spell(campaigns_root, attack_type="ranged")
    c = mk(client, table, "wizard", 5, "frostfire-lance")
    assert cast(client, table, "player", char=c["id"], spell="frostfire-lance", level=2, targets=[goblins[0]["id"]])["type"] == "ack"
    assert rolls(client, table)[-1]["card"]["damage"] == [{"expr": "3d6", "type": "cold", "magical": True},
                                                         {"expr": "1d6", "type": "fire", "magical": True}]


def test_r18_damage_without_a_save_shares_each_part_between_the_targets(table, client, goblins, campaigns_root):
    pack_spell(campaigns_root)
    c = mk(client, table, "wizard", 5, "frostfire-lance")
    ids = [g["id"] for g in goblins[:2]]
    assert cast(client, table, "player", char=c["id"], spell="frostfire-lance", level=1, targets=ids)["type"] == "ack"
    got = [(r["card"]["target_id"], r["card"]["type"], r["expr"], r["total"]) for r in rolls(client, table)]
    assert [x[:3] for x in got] == [(ids[0], "cold", "2d6"), (ids[0], "fire", "1d6"), (ids[1], "cold", "2d6"), (ids[1], "fire", "1d6")]
    assert got[0][3] == got[2][3] and got[1][3] == got[3][3]


def test_r18_later_damage_keeps_every_type(monkeypatch):
    monkeypatch.setitem(SR.SPELLS, "ice-storm", SR._row("none", SR.ANY, SR._then("the storm breaks", "dex", True)))
    got = SR.later("ice-storm", spell("ice-storm"), 5, 9)
    assert (got["expr"], got["type"]) == ("3d8", BLUDGEONING)
    assert got["also"] == [{"expr": "4d6", "type": COLD, "when": "the storm breaks", "save": "dex", "half": True}]


def test_r18_the_caster_picks_which_part_of_flame_strike_grows(table, client, goblins):
    c = mk(client, table, "cleric", 13, "flame-strike", "sacred-flame")
    rows = {r["slug"]: r for r in sheet_of(client, table, c)["derived"]["spells"]}
    assert rows["flame-strike"]["grows"] == [FIRE, RADIANT] and "grows" not in rows["sacred-flame"]
    go = lambda **kw: cast(client, table, "player", char=c["id"], spell="flame-strike", targets=[goblins[0]["id"]], **kw)
    for level, kw, want in ((7, {}, ["6d6", "4d6"]), (6, {"grows": RADIANT}, ["4d6", "5d6"])):
        assert go(level=level, **kw)["type"] == "ack"
        assert [p["dice"] for p in saves(client, table)[-1]["damage"]["parts"]] == want
    used = sheet_of(client, table, c)["sheet"]["slots_used"]
    for bad in (COLD, 3, [FIRE]):                                                # refused with the slot kept
        got = go(level=5, grows=bad)
        assert got["type"] == "error" and "grows" in got["message"]
    assert sheet_of(client, table, c)["sheet"]["slots_used"] == used


def test_r18_the_plan_keeps_one_type_in_one_dict():
    look = _srd_lookup()
    s = Sheet.model_validate(caster("wizard", 9, spells=spells("fireball", "ice-storm")))
    plan = lambda slug, lvl: P.plan_cast(s, derive(s, look), look, slug, lvl, targets=[1])[4]["save"]["damage"]
    assert plan("fireball", 3) == {"dice": "8d6", "type": FIRE, "magical": True}
    assert plan("ice-storm", 4) == [{"dice": "2d8", "type": BLUDGEONING, "magical": True}, {"dice": "4d6", "type": COLD, "magical": True}]
