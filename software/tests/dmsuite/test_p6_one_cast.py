"""The stat block's one Cast (slices 6.10 and 6.11 together): it resolves the spell at the slot level picked and
spends that slot or the counted use, with a save's spent when the save is asked."""
import pytest

from tests.dmsuite.test_p6_monster_tail import caster, h, mop, notes, seen_by  # noqa: F401  (fixture)
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)


def resolved(client, tb, slug, q):
    r = client.get(f"/api/campaigns/{tb['cid']}/compendium/spell/{slug}?{q}", headers=h(tb, "dm"))
    return r.json()["cast"] if r.status_code == 200 else r.status_code


@pytest.mark.parametrize("slug,slot,dice,count", [
    ("fireball", None, "8d6", 1), ("fireball", 5, "10d6", 1), ("fireball", 1, "8d6", 1),        # never below its level
    ("magic-missile", 3, "5d4+5", 5), ("scorching-ray", 4, "2d6", 5), ("fire-bolt", 4, "2d10", 1)])
def test_a_block_cast_is_worked_out_at_the_slot_picked(table, client, slug, slot, dice, count):
    got = resolved(client, table, slug, "caster=9" + (f"&slot={slot}" if slot else ""))
    assert got["dice"].replace(" ", "") == dice
    assert got["count"] == count


def test_a_block_cast_upcasts_the_later_damage_too(table, client):
    assert resolved(client, table, "moonbeam", "caster=9&slot=4")["later"]["expr"] == "4d10"
    assert resolved(client, table, "moonbeam", "caster=9")["later"]["expr"] == "2d10"
    assert resolved(client, table, "moonbeam", "caster=9&slot=10") == 422


def ask(client, tb, m, who, role="dm", action="spell:Fireball", **source):
    return client.post(f"{tb['base']}/saves", headers=h(tb, role), json={
        "tokens": [who], "ability": "dex", "dc": 14, "label": "Mage: Fireball", "damage": {"dice": "9d6", "type": "fire"},
        "source": {"token": m, "action": action, **source}})


def saves(client, tb, role="dm"):
    return client.get(f"{tb['base']}/table", headers=h(tb, role)).json()["saves"]


def test_a_save_asked_with_a_slot_spends_that_slot(table, client, caster):
    m, pc = caster["mage"], caster["pc"]["id"]
    assert ask(client, table, m, pc, slot=4).status_code == 200
    assert mop(client, table, m, op="undo", action="slot:1").json()["state"] == {"slots": {"4": 1}}
    assert "Mage: Fireball with a 4th-level slot (2 of 3 left)" in notes(client, table, "dm")
    assert ask(client, table, m, pc).status_code == 200                       # no slot named: the spell's own level
    assert mop(client, table, m, op="undo", action="slot:1").json()["state"] == {"slots": {"3": 1, "4": 1}}
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "slot" not in seen and "source" not in seen


def test_a_save_asked_with_an_empty_level_is_refused_and_asks_nothing(table, client, caster):
    m, pc = caster["mage"], caster["pc"]["id"]
    assert mop(client, table, m, op="use", action="slot:5").status_code == 200
    r = ask(client, table, m, pc, slot=5)
    assert r.status_code == 409 and "no 5th-level slots left" in r.json()["detail"]
    r = ask(client, table, m, pc, slot=2)
    assert r.status_code == 409 and "3rd-level spell" in r.json()["detail"]
    assert ask(client, table, m, pc, slot=10).status_code == 422
    assert saves(client, table) == [] and mop(client, table, m, op="undo", action="slot:1").json()["state"] == {"slots": {"5": 1}}


def test_a_spell_with_nothing_to_roll_spends_its_slot_and_a_cantrip_none(table, client, caster):
    m = caster["mage"]
    assert resolved(client, table, "mage-armor", "caster=9&slot=1")["now"] == "none"
    assert mop(client, table, m, op="use", action="spell:Mage Armor", slot=1).json()["state"] == {"slots": {"1": 1}}
    assert mop(client, table, m, op="use", action="spell:Fire Bolt").status_code == 409
