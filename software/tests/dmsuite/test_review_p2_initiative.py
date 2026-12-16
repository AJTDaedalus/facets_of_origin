"""Regression tests for docs/REVIEW_dmsuite_p2_initiative.md (N1-N12)."""
import pytest

from dmsuite.server.ws import roll_card
from dmsuite.table.initiative import Tracker
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import create
from tests.dmsuite.test_initiative import entries, ini
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def setup(client, tb, pc_init=15, hid_init=7):
    ch = create(client, tb["tokens"], tb["cid"])
    pc = add(client, tb, kind="pc", character=ch["id"]).json()
    hid = add(client, tb, kind="monster", monster="goblin", x=6, hidden=True).json()
    st = ini(client, tb, "dm", "add", {"tokens": [pc["id"], hid["id"]]}).json()
    ids = {e["token"]: e["id"] for e in st["entries"]}
    ini(client, tb, "dm", "set", {"entry": ids[pc["id"]], "init": pc_init})
    ini(client, tb, "dm", "set", {"entry": ids[hid["id"]], "init": hid_init})
    return pc, hid, ids


def player_events(client, tb):
    return client.get(f"{tb['base']}/events?limit=500", headers=auth(tb["tokens"]["player"])).json()


def test_n1_gm_roll_for_a_monster_entry_stays_with_gms(table, client):
    pc, hid, ids = setup(client, table)
    ini(client, table, "dm", "roll", {"who": ids[hid["id"]]})
    assert not [e for e in player_events(client, table) if e["type"] == "roll"]


def test_n2_delay_takes_nothing_from_a_hidden_combatant(table, client):
    pc, hid, ids = setup(client, table)
    vis = add(client, table, kind="monster", monster="goblin", x=4).json()
    ids[vis["id"]] = ini(client, table, "dm", "add", {"tokens": [vis["id"]]}).json()["entries"][-1]["id"]
    ini(client, table, "dm", "set", {"entry": ids[vis["id"]], "init": 3})
    ini(client, table, "dm", "start")
    assert ini(client, table, "player", "delay", {"entry": ids[pc["id"]]}).status_code == 200
    text = str(player_events(client, table)) + str(view(client, table, "player"))
    assert "'init': 7" not in text
    order = [e["token"] for e in view(client, table, "dm")["initiative"]["entries"]]
    assert order == [hid["id"], vis["id"], pc["id"]]                     # after the next one the player sees


def test_n3_players_roll_once(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    ids = {e["token"]: e["id"] for e in ini(client, table, "dm", "add", {"tokens": [pc["id"]]}).json()["entries"]}
    assert ini(client, table, "player", "roll", {"who": ids[pc["id"]]}).status_code == 200
    assert ini(client, table, "player", "roll", {"who": ids[pc["id"]]}).status_code == 409
    assert ini(client, table, "dm", "roll", {"who": ids[pc["id"]]}).status_code == 200


def test_n4_players_see_monster_order_but_not_their_numbers(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"]]})
    ini(client, table, "dm", "roll", {"who": "monsters"})
    p = {e["token"]: e for e in view(client, table, "player")["initiative"]["entries"]}
    assert p[gob["id"]]["init"] is None and p[gob["id"]]["rolled"] is True and p[pc["id"]]["rolled"] is False
    sent = [x for e in player_events(client, table) if e["type"] == "initiative.changed"
            for x in e["payload"]["state"]["entries"] if x["token"] == gob["id"]]
    assert sent and all(x["init"] is None for x in sent)


def test_n6_removing_the_last_combatants_turn_starts_a_round():
    tr = Tracker({"entries": entries(("a", 20, 0, 0), ("b", 10, 0, 0))})
    tr.start(); tr.next(); tr.remove("e1")
    assert (tr.round, tr.current()["name"]) == (2, "a")


def test_n7_delay_lands_right_after_the_next_even_on_ties():
    tr = Tracker({"entries": entries(("a", 20, 0, 0.5), ("b", 10, 0, 0.5), ("c", 10, 0, 0.5))})
    tr.start()
    first_tied = tr.order()[1]["name"]
    tr.delay("e0")
    assert [e["name"] for e in tr.order()][1] == "a" and tr.order()[0]["name"] == first_tied
    with pytest.raises(ValueError):
        tr.delay(tr.order()[-1]["id"])


def test_n8_start_needs_everyone_rolled(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    ini(client, table, "dm", "add", {"tokens": [gob["id"]]})
    assert ini(client, table, "dm", "start").status_code == 422


def test_n9_deleting_a_scene_drops_its_combatants(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    ini(client, table, "dm", "add", {"tokens": [gob["id"]], "names": ["Lair action"]})
    client.delete(f"{table['base']}/scenes/{table['sid']}", headers=auth(table["tokens"]["dm"]))
    tr = client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).json()["initiative"]
    assert [e["name"] for e in tr["entries"]] == ["Lair action"]


def test_n10_next_from_a_stale_turn_is_refused(table, client):
    pc, hid, ids = setup(client, table)
    st = ini(client, table, "dm", "start").json()
    first = st["current"]
    assert ini(client, table, "dm", "next", {"from": first}).status_code == 200
    assert ini(client, table, "dm", "next", {"from": first}).status_code == 409
    assert ini(client, table, "dm", "next").status_code == 200              # no "from": as before


def die(v, kept=True):
    return {"v": v, "kept": kept}


@pytest.mark.parametrize("parts,nat", [
    ([{"expr": "1d20", "dice": [die(20)]}], 20),
    ([{"expr": "2d20kh1", "dice": [die(3, False), die(20)]}], 20),
    ([{"expr": "2d20kl1", "dice": [die(1), die(19, False)]}], 1),
    ([{"expr": "2d20", "dice": [die(20), die(4)]}], None),                  # both count: no single natural
    ([{"expr": "1d20", "dice": [die(20)]}, {"expr": "1d20", "dice": [die(1)]}], None),
    ([{"expr": "1d20r1", "dice": [die(1, False), die(20)]}], 20),
    ([{"expr": "2d6", "dice": [die(6), die(6)]}], None),
])
def test_n11_natural_only_from_one_kept_d20(parts, nat):
    c = roll_card({"kind": "attack"}, parts)
    assert c.get("nat") == nat and c.get("crit", False) == (nat == 20)
