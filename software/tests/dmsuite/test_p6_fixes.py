"""Phase 6.1 fixes (T6.1-T6.7): loot kept, readable errors, typed initiative, roll modes and critical damage."""
import re

import pytest
import yaml
from hypothesis import given, strategies as st

from dmsuite.rules5e import dice
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import attack, d20, goblin, rolls  # noqa: F401  (fixtures)
from tests.dmsuite.test_characters import create
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)


# --- T6.1: loot survives the editor ------------------------------------------------------------------
def test_t61_a_put_without_loot_keeps_the_saved_loot(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/encounters/ford"
    body = {"name": "Ford", "monsters": [{"slug": "goblin", "count": 2}], "loot": ["12 gp", "a silver locket"]}
    assert client.put(url, json=body, headers=auth(t["dm"])).status_code == 200
    body.pop("loot")
    body["notes"] = "edited in the browser"
    assert client.put(url, json=body, headers=auth(t["dm"])).status_code == 200
    saved = yaml.safe_load((campaigns_root / "vale" / "encounters" / "ford.yaml").read_text(encoding="utf-8"))
    assert saved["loot"] == ["12 gp", "a silver locket"] and saved["notes"] == "edited in the browser"


def test_t61_an_explicit_empty_loot_clears_it(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/encounters/ford"
    client.put(url, json={"name": "Ford", "monsters": [], "loot": ["12 gp"]}, headers=auth(t["dm"]))
    client.put(url, json={"name": "Ford", "monsters": [], "loot": []}, headers=auth(t["dm"]))
    assert yaml.safe_load((campaigns_root / "vale" / "encounters" / "ford.yaml").read_text(encoding="utf-8")).get("loot", []) == []


def test_t61_a_new_encounter_without_loot_has_none(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/encounters/new-one?create=true", json={"name": "New", "monsters": []},
                   headers=auth(t["dm"]))
    assert r.status_code == 200
    assert yaml.safe_load((campaigns_root / "vale" / "encounters" / "new-one.yaml").read_text(encoding="utf-8")).get("loot", []) == []


# --- T6.2: readable errors ---------------------------------------------------------------------------
def test_t62_a_missing_field_is_named(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/encounters/x", json={"monsters": []}, headers=auth(t["dm"]))
    assert r.status_code == 422
    d = r.json()["detail"]
    assert isinstance(d, str) and "name" in d and "required" in d.lower()


def test_t62_a_wrong_type_is_named(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/encounters/x", json={"name": "X", "monsters": "goblins"}, headers=auth(t["dm"]))
    d = r.json()["detail"]
    assert r.status_code == 422 and isinstance(d, str) and "monsters" in d


def test_t62_a_nested_field_names_its_path(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/encounters/x", json={"name": "X", "monsters": [{"slug": "goblin", "count": "many"}]},
                   headers=auth(t["dm"]))
    d = r.json()["detail"]
    assert r.status_code == 422 and isinstance(d, str) and "monsters 1 count" in d
    assert "errors" in r.json()                     # the raw list stays available to tools


# --- T6.5: typing an initiative number ----------------------------------------------------------------
def test_t65_a_player_sets_their_own_tokens_number(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    st_ = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"]]}).json()
    mine = [e for e in st_["entries"] if e["token"] == pc["id"]][0]["id"]
    theirs = [e for e in st_["entries"] if e["token"] == gob["id"]][0]["id"]
    r = ini(client, table, "player", "set", {"entry": mine, "init": 17})
    assert r.status_code == 200, r.text
    assert [e["init"] for e in r.json()["entries"] if e["id"] == mine] == [17]
    assert ini(client, table, "player", "set", {"entry": mine, "init": 20}).status_code == 409   # once, as a roll (N3)
    assert ini(client, table, "dm", "set", {"entry": mine, "init": 20}).status_code == 200
    assert ini(client, table, "player", "set", {"entry": theirs, "init": 30}).status_code == 403
    assert ini(client, table, "spectator", "set", {"entry": mine, "init": 2}).status_code == 403


def test_t65_the_gm_sets_any_number_and_bounds_hold(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    e = ini(client, table, "dm", "add", {"tokens": [gob["id"]]}).json()["entries"][0]["id"]
    assert ini(client, table, "dm", "set", {"entry": e, "init": 25}).status_code == 200
    assert ini(client, table, "dm", "set", {"entry": e, "init": 99}).status_code == 422


def test_t65_a_player_cant_set_an_entry_with_no_token(table, client):
    st_ = ini(client, table, "dm", "add", {"tokens": [], "names": ["Lair action"]}).json()
    lair = st_["entries"][0]["id"]
    assert ini(client, table, "player", "set", {"entry": lair, "init": 20}).status_code == 403


# --- T6.6: roll modes --------------------------------------------------------------------------------
@pytest.mark.parametrize("expr,mode,want", [
    ("d20+5", "adv", "d20adv+5"), ("1d20 + 3", "dis", "1d20dis + 3"), ("d20", "adv", "d20adv"),
    ("d20adv+2", "dis", "d20+2"), ("d20dis-1", "adv", "d20-1"), ("d20adv", "adv", "d20adv"),
    ("d20+5", None, "d20+5"), ("d20+5", "", "d20+5"),
])
def test_t66_with_mode(expr, mode, want):
    assert dice.with_mode(expr, mode) == want


@pytest.mark.parametrize("expr", ["2d20+1", "d20+d20", "2d6+3", "d20kh1+2", "4"])
def test_t66_a_mode_needs_one_plain_d20(expr):
    with pytest.raises(dice.DiceError):
        dice.with_mode(expr, "adv")


def test_t66_an_unknown_mode_is_refused():
    with pytest.raises(dice.DiceError):
        dice.with_mode("d20+1", "lucky")


def test_t66_the_roll_command_applies_the_mode(table, client, goblin, d20):
    d20(7)
    ws, sock, _ = connect(client, table["tokens"]["player"], table["cid"])
    try:
        send(sock, {"type": "roll", "expr": "d20+5", "label": "Athletics", "cid": "a", "mode": "adv",
                    "card": {"kind": "check"}})
        bad = send(sock, {"type": "roll", "expr": "2d6+3", "label": "Hammer", "cid": "b", "mode": "dis"})
    finally:
        ws.__exit__(None, None, None)
    got = [r for r in rolls(client, table, "dm") if r["payload"]["label"] == "Athletics"][0]["payload"]
    assert got["expr"] == "d20adv+5" and len(got["parts"][0]["dice"]) == 2 and got["mode"] == "adv"
    assert bad["type"] == "error" and "d20" in bad["message"]


# --- T6.7: critical damage ----------------------------------------------------------------------------
@pytest.mark.parametrize("expr,want", [
    ("1d8+3", "2d8+3"), ("2d6+1d4+2", "4d6+2d4+2"), ("d6", "2d6"), ("5", "5"), ("3d6 - 1", "6d6 - 1"),
    ("1d10+1d6+4", "2d10+2d6+4"),
])
def test_t67_crit_doubles_the_dice(expr, want):
    assert dice.crit(expr) == want


@given(n=st.integers(1, 6), sides=st.sampled_from([4, 6, 8, 10, 12]), mod=st.integers(0, 10))
def test_t67_property_a_crit_rolls_twice_the_dice(n, sides, mod):
    r = dice.roll(dice.crit(f"{n}d{sides}+{mod}"))
    assert len(r.parts[0]["dice"]) == 2 * n
    assert 2 * n + mod <= r.total <= 2 * n * sides + mod


def test_t67_a_crit_damage_card_rolls_double(table, client, goblin, d20):
    d20(3)
    ws, sock, _ = connect(client, table["tokens"]["dm"], table["cid"])
    try:
        send(sock, {"type": "roll", "expr": "1d6+2", "label": "Scimitar damage", "cid": "a",
                    "card": {"kind": "damage", "target": goblin["id"], "type": "slashing", "crit": True}})
    finally:
        ws.__exit__(None, None, None)
    got = [r for r in rolls(client, table, "dm") if r["payload"]["label"] == "Scimitar damage"][0]["payload"]
    assert got["expr"] == "2d6+2" and got["total"] == 3 + 3 + 2 and got["card"]["crit"] is True


def test_t67_an_attack_card_carries_its_damage(table, client, goblin, d20):
    d20(20)
    dmg = [{"expr": "1d6+2", "type": "piercing", "magical": False}, {"expr": "2d6", "type": "poison"}]
    attack(client, table, "dm", goblin["id"], extra={"damage": dmg})
    card = rolls(client, table, "dm")[-1]["payload"]["card"]
    assert card["crit"] is True and card["damage"] == dmg


@pytest.mark.parametrize("damage", [[{"expr": "1d6+"}], [{"expr": "1d6", "type": "sparkly"}], [{"expr": "x" * 101}],
                                    "1d6", [{"expr": "1d6", "magical": "yes"}], {"expr": "1d6"}, [],
                                    [{"expr": "1d4"}] * 5, ["1d6"]])
def test_t67_bad_attack_damage_is_refused(table, client, goblin, d20, damage):
    r = attack(client, table, "dm", goblin["id"], extra={"damage": damage})
    assert r["type"] == "error"


def test_t67_crit_only_on_damage_cards(table, client, goblin, d20):
    r = attack(client, table, "dm", goblin["id"], extra={"crit": True})
    assert r["type"] == "error" and "damage" in r["message"]
    r = attack(client, table, "dm", goblin["id"], kind="damage", expr="1d6", extra={"crit": "yes"})
    assert r["type"] == "error"


# --- review F1-F12 (docs/REVIEW_dmsuite_p6_fixes.md) -------------------------------------------------
def test_f3_players_dont_get_a_gm_attacks_damage(table, client, goblin, d20):
    """A GM's monster attack doesn't tell players what its damage dice are, targeted or not."""
    d20(12)
    dmg = [{"expr": "2d6+3", "type": "piercing"}]
    attack(client, table, "dm", goblin["id"], extra={"damage": dmg})
    ws, sock, _ = connect(client, table["tokens"]["dm"], table["cid"])
    try:
        send(sock, {"type": "roll", "expr": "d20+4", "label": "Bite attack", "cid": "u",
                    "card": {"kind": "attack", "damage": dmg}})
    finally:
        ws.__exit__(None, None, None)
    gm = [r["payload"]["card"] for r in rolls(client, table, "dm")]
    seen = [r["payload"]["card"] for r in rolls(client, table, "player")]
    assert all(c.get("damage") == dmg for c in gm) and len(gm) == 2
    assert len(seen) == 2 and all("damage" not in c for c in seen)


def test_f3_a_players_own_attack_keeps_its_damage_for_everyone(table, client, goblin, d20):
    d20(12)
    dmg = [{"expr": "1d8+3", "type": "slashing"}]
    attack(client, table, "player", goblin["id"], extra={"damage": dmg})
    assert rolls(client, table, "player")[-1]["payload"]["card"]["damage"] == dmg
    assert rolls(client, table, "dm")[-1]["payload"]["card"]["damage"] == dmg


@pytest.mark.parametrize("expr,mode,want", [
    ("d20 adv + 2", "dis", "d20 + 2"), ("1 d20 + 3", "adv", "1 d20adv + 3"), ("D20+1", "adv", "D20adv+1")])
def test_f4_modes_with_spaces_and_case(expr, mode, want):
    assert dice.roll(dice.with_mode(expr, mode)).expr == dice.roll(want).expr


@pytest.mark.parametrize("expr,want", [("2 d6 + 1", "4d6 + 1"), ("4d6kh3", "8d6kh6"), ("2d20kl1", "4d20kl2"),
                                       ("3d6dl1+2", "6d6dl2+2"), ("1d8!+1", "2d8!+1")])
def test_f4_f5_crit_with_spaces_and_keeps(expr, want):
    assert dice.crit(expr).replace(" ", "") == want.replace(" ", "")
    dice.roll(dice.crit(expr))                                             # and it still parses


def test_f9_a_typed_initiative_is_in_the_log(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    e = ini(client, table, "dm", "add", {"tokens": [pc["id"]]}).json()["entries"][0]["id"]
    ini(client, table, "player", "set", {"entry": e, "init": 17})
    lines = [x for x in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
             if x["type"] == "note" and "17" in x["payload"]["text"]]
    assert lines and "typed" in lines[-1]["payload"]["text"] and lines[-1]["audience"] == "all"


def test_f12_a_player_cant_type_for_a_pc_they_dont_control(table, client):
    ch = create(client, table["tokens"], table["cid"], role="dm")              # the DM's own character
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    e = ini(client, table, "dm", "add", {"tokens": [pc["id"]]}).json()["entries"][0]["id"]
    assert ini(client, table, "player", "set", {"entry": e, "init": 12}).status_code == 403


def test_f12_an_attack_with_advantage_keeps_its_natural_and_verdict(table, client, goblin, d20):
    d20(20)
    ws, sock, _ = connect(client, table["tokens"]["dm"], table["cid"])
    try:
        send(sock, {"type": "roll", "expr": "d20+4", "label": "Scimitar attack", "cid": "a", "mode": "adv",
                    "card": {"kind": "attack", "target": goblin["id"]}})
    finally:
        ws.__exit__(None, None, None)
    c = rolls(client, table, "dm")[-1]["payload"]["card"]
    assert c["nat"] == 20 and c["crit"] is True and c["hit"] is True


def test_f10_bad_saved_loot_isnt_carried_over(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/encounters/ford"
    client.put(url, json={"name": "Ford", "monsters": []}, headers=auth(t["dm"]))
    p = campaigns_root / "vale" / "encounters" / "ford.yaml"
    p.write_text(p.read_text(encoding="utf-8") + "loot:\n- " + "x" * 300 + "\n", encoding="utf-8", newline="\n")
    client.put(url, json={"name": "Ford", "monsters": [], "notes": "n"}, headers=auth(t["dm"]))
    assert yaml.safe_load(p.read_text(encoding="utf-8")).get("loot", []) == []


def test_f11_a_nan_in_the_body_is_a_422(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/encounters/x", content='{"name": "X", "party_levels": [NaN]}',
                   headers={**auth(t["dm"]), "Content-Type": "application/json"})
    assert r.status_code == 422 and "party_levels" in r.json()["detail"]
    assert all("input" not in e for e in r.json()["errors"])           # rejected values aren't echoed back
