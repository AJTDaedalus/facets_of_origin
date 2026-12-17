"""T3.11: applying typed damage to tokens, with resistances from the stat block or the sheet (P3-D7)."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import Fixed, attack, d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)


def hurt(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/damage", json=body, headers=auth(tb["tokens"][role]))


@pytest.fixture
def pc(table, client):
    sheet = {**FIGHTER, "resistances": ["fire"], "vulnerabilities": ["cold"], "immunities": ["poison"]}
    ch = create(client, table["tokens"], table["cid"], sheet)
    return add(client, table, kind="pc", character=ch["id"], x=5, y=5).json()


def test_untyped_and_typed_damage_on_a_plain_monster(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    r = hurt(client, table, gob["id"], amount=3, type="fire")
    assert r.status_code == 200 and r.json()["hp"] == 4
    assert r.json()["applied"] == {"amount": 3, "multiplier": 1, "notes": []}
    assert hurt(client, table, gob["id"], amount=1).json()["hp"] == 3


def test_monster_defences_come_from_the_stat_block(table, client):
    sk = add(client, table, kind="monster", monster="skeleton").json()
    hp = sk["hp"]
    r = hurt(client, table, sk["id"], amount=2, type="bludgeoning").json()        # vulnerable
    assert (r["hp"], r["applied"]["multiplier"]) == (hp - 4, 2)
    r = hurt(client, table, sk["id"], amount=5, type="poison").json()             # immune
    assert (r["hp"], r["applied"]["amount"]) == (hp - 4, 0)


def test_pc_defences_come_from_the_sheet_and_temp_hp_goes_first(table, client, pc):
    url = f"/api/campaigns/{table['cid']}/characters/{pc['character']}"
    ch = client.get(url, headers=auth(table["tokens"]["player"])).json()
    sheet = {**ch["sheet"], "hp": {"current": 20, "temp": 3}}
    assert client.put(url, json={"version": ch["version"], "sheet": sheet},
                      headers=auth(table["tokens"]["player"])).status_code == 200
    r = hurt(client, table, pc["id"], "player", amount=9, type="fire").json()     # 4 after resistance
    assert (r["hp"], r["temp_hp"], r["applied"]["amount"]) == (19, 0, 4)
    r = hurt(client, table, pc["id"], "player", amount=3, type="cold").json()     # 6
    assert r["hp"] == 13
    r = hurt(client, table, pc["id"], "player", amount=50, type="poison").json()  # 0
    assert r["hp"] == 13


def test_sheets_refuse_unknown_damage_types(table, client):
    r = client.post(f"/api/campaigns/{table['cid']}/characters", json={**FIGHTER, "resistances": ["sonic"]},
                    headers=auth(table["tokens"]["player"]))
    assert r.status_code == 422


def test_gms_may_override_the_multiplier_and_players_may_not(table, client, pc):
    gob = add(client, table, kind="monster", monster="goblin").json()
    assert hurt(client, table, gob["id"], amount=3, type="fire", multiplier=0).json()["hp"] == 7
    assert hurt(client, table, gob["id"], amount=3, type="fire", multiplier=2).json()["hp"] == 1
    assert hurt(client, table, gob["id"], amount=3, multiplier=3).status_code == 422
    assert hurt(client, table, pc["id"], "player", amount=3, type="fire", multiplier=1).status_code == 403


def test_bad_types_and_healing(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    assert hurt(client, table, gob["id"], amount=3, type="sonic").status_code == 422
    hurt(client, table, gob["id"], amount=5)
    r = hurt(client, table, gob["id"], amount=-3, type="fire").json()             # healing ignores the type
    assert r["hp"] == 5
    assert hurt(client, table, gob["id"]).status_code == 422                     # nothing to apply


def test_applying_a_damage_card_to_its_target(table, client, d20):
    gob = add(client, table, kind="monster", monster="goblin").json()
    d20(2)
    attack(client, table, "player", gob["id"], "2d6+1", kind="damage", extra={"type": "slashing"})
    card, = rolls(client, table, "dm")
    assert card["payload"]["card"]["type"] == "slashing" and card["payload"]["total"] == 5
    assert hurt(client, table, gob["id"], "player", card=card["seq"]).status_code == 403   # not their PC
    r = hurt(client, table, gob["id"], card=card["seq"])
    assert r.status_code == 200 and r.json()["hp"] == 2
    assert hurt(client, table, gob["id"], card=card["seq"]).status_code == 409             # applied already
    applied = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
               if e["type"] == "damage.applied"]
    assert applied[0]["payload"]["card"] == card["seq"] and applied[0]["payload"]["amount"] == 5


def test_a_card_applies_only_to_its_own_target(table, client, d20):
    gob = add(client, table, kind="monster", monster="goblin").json()
    other = add(client, table, kind="monster", monster="goblin", x=4).json()
    attack(client, table, "player", gob["id"], "2d6", kind="damage")
    attack(client, table, "player", gob["id"], "d20+5")
    dmg, atk = rolls(client, table, "dm")
    assert hurt(client, table, other["id"], card=dmg["seq"]).status_code == 422
    assert hurt(client, table, gob["id"], card=atk["seq"]).status_code == 422            # not a damage card
    assert hurt(client, table, gob["id"], card=99999).status_code == 404
    assert hurt(client, table, gob["id"], card=dmg["seq"], amount=4).status_code == 422  # one or the other


def test_players_apply_a_trap_card_to_their_own_pc(table, client, pc, d20):
    d20(3)
    attack(client, table, "dm", pc["id"], "2d6", kind="damage", extra={"type": "fire"})
    card, = rolls(client, table, "player")
    r = hurt(client, table, pc["id"], "player", card=card["seq"])
    assert r.status_code == 200 and r.json()["applied"]["amount"] == 3                # 6 fire, resisted


def test_a_card_the_applier_cant_see_is_missing(table, client, pc, d20):
    attack(client, table, "dm", pc["id"], "2d6", kind="damage", secret=True)
    card, = rolls(client, table, "dm")
    assert hurt(client, table, pc["id"], "player", card=card["seq"]).status_code == 404


def test_damage_cards_check_their_type(table, client):
    r = attack(client, table, "player", "Goblin", "2d6", kind="damage", extra={"type": "sonic"})
    assert r["type"] == "error"
    r = attack(client, table, "player", "Goblin", "2d6", kind="damage", extra={"magical": "yes"})
    assert r["type"] == "error"


def test_a_card_is_applied_once_across_its_copies(table, client, pc, d20):
    """Review C1: a GM's open roll at a PC is stored as a GM copy and a players' copy; applying either
    spends both."""
    attack(client, table, "dm", pc["id"], "2d6", kind="damage")
    gm, = rolls(client, table, "dm")
    mine, = rolls(client, table, "player")
    assert gm["seq"] != mine["seq"] and gm["payload"]["card"]["id"] == mine["payload"]["card"]["id"]
    assert hurt(client, table, pc["id"], card=gm["seq"]).status_code == 200
    assert hurt(client, table, pc["id"], "player", card=mine["seq"]).status_code == 409
    spent = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
             if e["type"] == "damage.applied"]
    assert spent and all(set(e["payload"]) == {"card_id"} for e in spent)      # no amount for players


def test_huge_ids_are_refused_not_crashes(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    assert hurt(client, table, gob["id"], card=10 ** 30).status_code == 422     # review C11
