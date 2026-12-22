"""Phase 6.3a (T6.26-T6.28): monsters in combat. Stat blocks from tokens, aimed monster attacks, saves from
actions with conditions, recharge, uses, legendary actions and Legendary Resistance.

Monster content here is SRD 5.1 (CC BY 4.0) only. Pack-only features (lair actions) use invented fixture
monsters named for their shape."""
import pytest

import json
from functools import cache
from pathlib import Path

import dmsuite
from dmsuite.rules5e import monsters as MO


@cache
def _srd() -> dict:
    path = Path(dmsuite.__file__).parent / "compendium" / "srd51" / "5e-SRD-Monsters.json"
    return {m["index"]: m for m in json.loads(path.read_text(encoding="utf-8"))}


def srd_monster(slug):
    return _srd()[slug]


# --- T6.26 / T6.28: what a stat block offers, read from the data ---------------------------------------
def test_recharge_from_usage_and_from_a_pack_name():
    assert MO.recharge({"usage": {"type": "recharge on roll", "dice": "1d6", "min_value": 5}}) == 5
    assert MO.recharge({"name": "Gust (Recharge 4-6)"}) == 4
    assert MO.recharge({"name": "Gust (Recharge 6)"}) == 6
    assert MO.recharge({"name": "Bite"}) is None
    assert MO.recharge({"usage": {"type": "recharge on roll", "min_value": "x"}}) is None


def test_uses_per_day_from_usage_and_name():
    assert MO.per_day({"usage": {"type": "per day", "times": 3}}) == 3
    assert MO.per_day({"name": "Gaze (1/Day)"}) == 1
    assert MO.per_day({"usage": {"type": "recharge after rest", "rest_types": ["short", "long"]}}) == 1
    assert MO.per_day({"name": "Bite"}) is None
    assert MO.per_day({"usage": {"type": "per day", "times": 0}}) is None


def test_legendary_cost_and_pool():
    assert MO.legendary_cost({"name": "Wing Attack (Costs 2 Actions)"}) == 2
    assert MO.legendary_cost({"name": "Detect"}) == 1
    assert MO.legendary_cost({"name": "Blast", "cost": 3}) == 3            # a pack can say it directly
    dragon = srd_monster("adult-red-dragon")
    assert MO.legendary_pool(dragon) == 3
    assert MO.legendary_pool(srd_monster("goblin")) == 0
    assert MO.legendary_pool({"legendary_actions": [{"name": "A"}], "legendary_actions_per_round": 2}) == 2


def test_legendary_resistance_uses():
    assert MO.legendary_resistance(srd_monster("adult-red-dragon")) == 3
    assert MO.legendary_resistance(srd_monster("lich")) == 3
    assert MO.legendary_resistance(srd_monster("goblin")) == 0


def test_save_prefill_from_an_actions_dc():
    dragon = srd_monster("adult-red-dragon")
    breath = next(a for a in dragon["actions"] if a["name"] == "Fire Breath")
    s = MO.save_of(breath)
    # the SRD data says success_type "none" for the breath, but the text says half: the text wins
    assert s == {"ability": "dex", "dc": 21, "dice": "18d6", "type": "fire", "half": True, "condition": None}
    wing = next(a for a in dragon["legendary_actions"] if a["name"].startswith("Wing Attack"))
    assert MO.save_of(wing) == {"ability": "dex", "dc": 22, "dice": "2d6+8", "type": "bludgeoning", "half": False,
                                "condition": "prone"}
    fright = next(a for a in dragon["actions"] if a["name"] == "Frightful Presence")
    assert MO.save_of(fright) == {"ability": "wis", "dc": 19, "dice": None, "type": None, "half": False,
                                  "condition": "frightened"}
    assert MO.save_of({"name": "Bite", "attack_bonus": 4}) is None


@pytest.mark.parametrize("desc, want", [
    ("must succeed on a DC 13 Constitution saving throw or be paralyzed for 1 minute", "paralyzed"),
    ("or be knocked prone", "prone"),
    ("or become poisoned until the end of its next turn", "poisoned"),
    ("taking 10 (3d6) fire damage on a failed save", None),
    ("or be restrained, and then petrified", "restrained"),
])
def test_condition_named_in_an_actions_text(desc, want):
    assert MO.condition_in(desc) == want


def test_multiattack_expands_to_attacks_in_order():
    dragon = srd_monster("adult-red-dragon")
    assert MO.multiattack(dragon) == ["Bite", "Claw", "Claw"]             # Frightful Presence isn't an attack
    assert MO.multiattack(srd_monster("goblin")) == []
    odd = {"actions": [{"name": "Multiattack", "multiattack_type": "actions",
                        "actions": [{"action_name": "Peck", "count": "1d4", "type": "melee"}]},
                       {"name": "Peck", "attack_bonus": 3, "damage": []}]}
    assert MO.multiattack(odd) == ["Peck"]                                 # an odd count is one


def test_magical_weapons_trait():
    assert MO.magical(srd_monster("goblin")) is False
    assert MO.magical({"special_abilities": [{"name": "Magic Weapons", "desc": "The creature's weapon attacks are magical."}]})
    assert MO.magical({"magical_attacks": True})


def test_features_of_a_legendary_dragon():
    f = MO.features(srd_monster("adult-red-dragon"))
    assert f["legendary"] == 3 and f["resistance"] == 3 and f["multiattack"] == ["Bite", "Claw", "Claw"]
    acts = f["actions"]
    assert acts["Fire Breath"]["recharge"] == 5 and acts["Fire Breath"]["save"]["dc"] == 21
    assert acts["legendary:Wing Attack (Costs 2 Actions)"]["cost"] == 2
    assert acts["Legendary Resistance"]["uses"] == 3
    assert acts["Bite"]["damage"] == [{"expr": "2d10+8", "type": "piercing"}, {"expr": "2d6", "type": "fire"}]
    assert f["lair"] == []


def test_features_of_innate_and_prepared_spellcasting():
    giant = MO.features(srd_monster("cloud-giant"))
    assert giant["spells"]["spell:Feather Fall"] == {"name": "Feather Fall", "slug": "feather-fall", "uses": 3}
    assert giant["spells"]["spell:Detect Magic"]["uses"] is None
    lich = MO.features(srd_monster("lich"))
    assert lich["spells"]["spell:Power Word Kill"]["slug"] == "power-word-kill"


def test_lair_actions_from_pack_data():
    beast = {"name": "Fixture Lair Beast", "lair_actions": [{"name": "Rumble", "desc": "The ground shakes."}]}
    assert MO.features(beast)["lair"] == [{"name": "Rumble", "desc": "The ground shakes."}]
    assert MO.features({"lair_actions": "On initiative 20 the cave shakes."})["lair"] == \
        [{"name": "", "desc": "On initiative 20 the cave shakes."}]


# --- T6.27: a monster's save mode from its conditions -------------------------------------------------
@pytest.mark.parametrize("conds, ability, adv, mode, auto", [
    ([], "dex", False, "normal", None),
    ([], "wis", True, "advantage", None),
    (["restrained"], "dex", False, "disadvantage", None),
    (["restrained"], "dex", True, "normal", None),           # advantage and disadvantage cancel
    (["restrained"], "str", False, "normal", None),
    (["paralyzed"], "dex", False, "normal", "paralyzed"),
    (["stunned"], "str", True, "normal", "stunned"),
    (["unconscious"], "con", False, "normal", None),
    (["petrified", "prone"], "dex", False, "normal", "petrified"),
])
def test_save_mode_from_conditions(conds, ability, adv, mode, auto):
    assert MO.save_mode(conds, ability, adv) == (mode, auto)


def test_condition_immunity():
    golem = {"condition_immunities": [{"index": "poisoned", "name": "Poisoned"}, {"index": "charmed"}]}
    assert MO.immune_to(golem, "poisoned") and MO.immune_to(golem, "charmed")
    assert not MO.immune_to(golem, "prone")
    assert MO.immune_to({"condition_immunities": "poisoned, frightened"}, "frightened")
    assert not MO.immune_to({}, "prone")


# --- T6.28: state changes ------------------------------------------------------------------------------
def test_use_and_recharge_state():
    f = MO.features(srd_monster("adult-red-dragon"))
    st = MO.use({}, f, "Fire Breath")
    assert st["spent"] == ["Fire Breath"]
    with pytest.raises(MO.Refused, match="spent"):
        MO.use(st, f, "Fire Breath")
    st = MO.use(st, f, "Legendary Resistance")
    st = MO.use(st, f, "Legendary Resistance")
    assert st["used"]["Legendary Resistance"] == 2
    st = MO.use(st, f, "legendary:Wing Attack (Costs 2 Actions)")
    assert st["legendary"] == 2
    with pytest.raises(MO.Refused, match="legendary"):
        MO.use(st, f, "legendary:Wing Attack (Costs 2 Actions)")
    st = MO.undo(st, f, "Legendary Resistance")
    assert st["used"]["Legendary Resistance"] == 1
    st = MO.undo(st, f, "Fire Breath")
    assert st.get("spent", []) == []
    with pytest.raises(MO.Refused):
        MO.use({}, f, "Nonexistent")
    with pytest.raises(MO.Refused, match="no uses"):
        MO.use({}, f, "Bite")


def test_uses_run_out():
    f = MO.features(srd_monster("cloud-giant"))
    st = {}
    for _ in range(3):
        st = MO.use(st, f, "spell:Feather Fall")
    with pytest.raises(MO.Refused, match="Feather Fall"):
        MO.use(st, f, "spell:Feather Fall")


def test_turn_start_refills_legendary_and_rolls_recharge():
    f = MO.features(srd_monster("adult-red-dragon"))
    st = {"spent": ["Fire Breath"], "legendary": 3, "used": {"Legendary Resistance": 1}}
    out, lines = MO.turn_start(st, f, lambda expr: 5)
    assert out.get("spent", []) == [] and not out.get("legendary") and out["used"] == {"Legendary Resistance": 1}
    assert any("Fire Breath" in x and "5" in x and "recharged" in x for x in lines)
    assert any("legendary" in x.lower() for x in lines)
    out, lines = MO.turn_start(st, f, lambda expr: 4)
    assert out["spent"] == ["Fire Breath"] and any("still spent" in x for x in lines)
    out, lines = MO.turn_start({}, f, lambda expr: 6)
    assert out == {} and lines == []


# === the API ============================================================================================
from tests.dmsuite.conftest import auth  # noqa: E402
from tests.dmsuite.test_attacks import d20, rolls  # noqa: E402,F401  (fixtures)
from tests.dmsuite.test_characters import FIGHTER, create  # noqa: E402
from tests.dmsuite.test_events_ws import connect, send  # noqa: E402
from tests.dmsuite.test_initiative import ini  # noqa: E402
from tests.dmsuite.test_saves import apply, ask, entry, face  # noqa: E402,F401  (fixture)
from tests.dmsuite.test_tokens import add, table, view  # noqa: E402,F401  (fixture)


@pytest.fixture
def fight(table, client):
    """A fighter with slashing resistance (AC 18), a goblin and an adult red dragon."""
    ch = create(client, table["tokens"], table["cid"], {**FIGHTER, "resistances": ["slashing"]})
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    gob = add(client, table, kind="monster", monster="goblin", x=2, y=1).json()
    dragon = add(client, table, kind="monster", monster="adult-red-dragon", x=5, y=4).json()
    return {"pc": pc, "gob": gob, "dragon": dragon, "char": ch}


def monster(client, tb, tid, role="dm"):
    return client.get(f"{tb['base']}/tokens/{tid}/monster", headers=auth(tb["tokens"][role]))


def mop(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/monster", json=body, headers=auth(tb["tokens"][role]))


def tok(client, tb, tid, role="dm"):
    return next(t for t in view(client, tb, role)["tokens"] if t["id"] == tid)


def gm_roll(client, tb, card, expr="d20+4", label="Goblin: Scimitar attack", role="dm", secret=False):
    ws, sock, _ = connect(client, tb["tokens"][role], tb["cid"])
    try:
        return send(sock, {"type": "roll", "expr": expr, "label": label, "cid": "m", "secret": secret, "card": card})
    finally:
        ws.__exit__(None, None, None)


# --- T6.26: the stat block from the token ---------------------------------------------------------------
def test_t626_the_gm_opens_a_tokens_stat_block_with_its_state(table, client, fight):
    r = monster(client, table, fight["gob"]["id"])
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["data"]["name"] == "Goblin" and out["features"]["actions"]["Scimitar"]["attack"] == 4
    assert out["state"] == {} and out["token"]["hp"] == 7 and out["token"]["conditions"] == []
    assert monster(client, table, fight["gob"]["id"], "player").status_code == 403
    assert monster(client, table, fight["pc"]["id"]).status_code == 422          # not a monster
    assert monster(client, table, 99999).status_code == 404


def test_t626_a_tokens_monster_state_never_reaches_players(table, client, fight):
    assert mop(client, table, fight["dragon"]["id"], op="use", action="Fire Breath").status_code == 200
    assert tok(client, table, fight["dragon"]["id"])["monster_state"] == {"spent": ["Fire Breath"]}
    seen = tok(client, table, fight["dragon"]["id"], "player")
    assert "monster_state" not in seen and "monster" not in seen
    evs = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    assert "Fire Breath" not in str(evs)


def test_t626_a_monster_attack_is_judged_against_the_pcs_ac_and_players_see_no_bonus(table, client, fight, d20):
    d20(14)                                                       # 14 + 4 = 18 hits AC 18
    card = {"kind": "attack", "target": fight["pc"]["id"], "by": fight["gob"]["id"],
            "damage": [{"expr": "1d6+2", "type": "slashing"}]}
    assert gm_roll(client, table, card)["type"] == "ack"
    d20(13)
    gm_roll(client, table, card)
    gm = [e["payload"] for e in rolls(client, table, "dm")]
    assert [p["card"]["hit"] for p in gm] == [True, False] and gm[0]["card"]["ac"] == 18
    assert gm[0]["card"]["damage"] == [{"expr": "1d6+2", "type": "slashing"}] and gm[0]["expr"] == "d20+4"
    for role in ("player", "spectator"):
        seen = [e["payload"] for e in rolls(client, table, role)]
        assert [p["card"]["hit"] for p in seen] == [True, False]
        for p in seen:
            assert not {"expr", "text", "parts", "total"} & set(p), p
            assert not {"ac", "damage", "by"} & set(p["card"])
            assert p["label"] == "Goblin: Scimitar attack" and p["card"]["target"] == fight["pc"]["name"]


def test_t626_only_a_gm_attacks_for_a_monster_token(table, client, fight):
    card = {"kind": "attack", "target": fight["gob"]["id"], "by": fight["gob"]["id"]}
    assert gm_roll(client, table, card, role="player")["type"] == "error"
    assert gm_roll(client, table, {**card, "by": fight["pc"]["id"]})["type"] == "error"    # not a monster
    assert gm_roll(client, table, {**card, "by": 99999})["type"] == "error"
    assert gm_roll(client, table, {**card, "by": True})["type"] == "error"


def test_t626_monster_damage_applies_with_the_pcs_resistance(table, client, fight, d20):
    d20(4)                                                        # 1d6+2 with every die a 4: 6
    card = {"kind": "damage", "target": fight["pc"]["id"], "by": fight["gob"]["id"], "type": "slashing"}
    gm_roll(client, table, card, expr="1d6+2", label="Goblin: Scimitar damage")
    seen, = rolls(client, table, "player")
    assert seen["payload"]["total"] == 6 and "expr" not in seen["payload"] and "text" not in seen["payload"]
    hp = tok(client, table, fight["pc"]["id"])["hp"]
    # the PC's player applies their own copy of the card: half, for the resistance
    r = client.post(f"{table['base']}/tokens/{fight['pc']['id']}/damage", json={"card": seen["seq"]},
                    headers=auth(table["tokens"]["player"]))
    assert r.status_code == 200, r.text
    assert tok(client, table, fight["pc"]["id"])["hp"] == hp - 3


def test_t626_features_say_which_attacks_are_magical(table, client, campaigns_root):
    assert MO.features(srd_monster("lich"))["magical"] is False
    assert MO.features({"special_abilities": [{"name": "Magic Weapons",
                                              "desc": "Its weapon attacks are magical."}]})["magical"] is True


# --- T6.27: saves from actions --------------------------------------------------------------------------
def test_t627_a_save_rolls_its_damage_dice_on_the_server(table, client, fight, face):
    face(3)                                                       # 2d6+8 with threes: 14; goblin 3+2 fails
    r = ask(client, table, tokens=[fight["gob"]["id"]], dc=22, label="Wing Attack",
            damage={"dice": "2d6+8", "type": "bludgeoning"}, half=False)
    assert r.status_code == 200, r.text
    sv = r.json()
    assert sv["damage"]["amount"] == 14 and sv["damage"]["dice"] == "2d6+8"
    assert ask(client, table, tokens=[fight["gob"]["id"]], damage={"dice": "2d6+"}).status_code == 422
    assert ask(client, table, tokens=[fight["gob"]["id"]], damage={}).status_code == 422


def test_t627_a_failed_save_applies_its_condition(table, client, fight, face):
    face(3)
    sv = ask(client, table, tokens=[fight["gob"]["id"], fight["pc"]["id"]], dc=15, condition="prone",
             damage={"amount": 4, "type": "bludgeoning"}, half=False).json()
    client.post(f"{table['base']}/saves/{sv['id']}/roll", json={"token": fight["pc"]["id"]},
                headers=auth(table["tokens"]["player"]))
    out = apply(client, table, sv["id"]).json()
    assert entry(out, fight["gob"]["id"])["condition"] == "prone"
    assert "prone" in tok(client, table, fight["gob"]["id"])["conditions"]
    assert "prone" in tok(client, table, fight["pc"]["id"])["conditions"]          # on the sheet
    assert ask(client, table, tokens=[fight["gob"]["id"]], condition="sleepy").status_code == 422


def test_t627_a_condition_only_save_applies_without_damage(table, client, fight, face):
    face(2)
    sv = ask(client, table, tokens=[fight["gob"]["id"]], dc=19, ability="wis", condition="frightened").json()
    r = apply(client, table, sv["id"])
    assert r.status_code == 200, r.text
    assert "frightened" in tok(client, table, fight["gob"]["id"])["conditions"]
    assert apply(client, table, sv["id"]).status_code == 409


def test_t627_a_success_takes_no_condition(table, client, fight, face):
    face(20)
    sv = ask(client, table, tokens=[fight["gob"]["id"]], dc=10, condition="prone").json()
    out = apply(client, table, sv["id"]).json()
    assert entry(out, fight["gob"]["id"]).get("condition") is None
    assert "prone" not in tok(client, table, fight["gob"]["id"])["conditions"]


def test_t627_condition_immunity_on_a_save(table, client, fight, face, campaigns_root):
    skel = add(client, table, kind="monster", monster="skeleton", x=7, y=1).json()     # immune to poisoned
    face(1)
    sv = ask(client, table, tokens=[skel["id"]], ability="con", dc=15, condition="poisoned").json()
    out = apply(client, table, sv["id"]).json()
    assert entry(out, skel["id"])["condition"] == "immune"
    assert "poisoned" not in tok(client, table, skel["id"])["conditions"]


def test_t627_condition_immunities_refuse_a_condition_on_any_token(table, client, fight):
    skel = add(client, table, kind="monster", monster="skeleton", x=7, y=1).json()
    r = client.patch(f"{table['base']}/tokens/{skel['id']}", json={"conditions": ["poisoned"]},
                     headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 422 and "immune to poisoned" in r.json()["detail"]
    assert client.patch(f"{table['base']}/tokens/{skel['id']}", json={"conditions": ["prone"]},
                        headers=auth(table["tokens"]["dm"])).status_code == 200
    ini(client, table, "dm", "add", {"tokens": [skel["id"]]})
    r = client.post(f"{table['base']}/initiative/effects", headers=auth(table["tokens"]["dm"]),
                    json={"token": skel["id"], "condition": "poisoned", "kind": "end", "turns": 1,
                          "anchor": ini(client, table, "dm", "add", {"tokens": []}).json()["entries"][0]["id"]})
    assert r.status_code == 422 and "immune" in r.json()["detail"]


def test_t627_monsters_save_with_modes_from_their_conditions(table, client, fight, face):
    gob = fight["gob"]["id"]
    face(10)
    client.patch(f"{table['base']}/tokens/{gob}", json={"conditions": ["restrained"]}, headers=auth(table["tokens"]["dm"]))
    e = entry(ask(client, table, tokens=[gob]).json(), gob)
    assert e["roll"]["expr"] == "2d20kl1+2" and e["mode"] == "disadvantage"
    e = entry(ask(client, table, tokens=[gob], advantage=[gob]).json(), gob)        # the GM's tick cancels it
    assert e["roll"]["expr"] == "d20+2"
    e = entry(ask(client, table, tokens=[gob], ability="wis", advantage=[gob]).json(), gob)
    assert e["roll"]["expr"] == "2d20kh1-1" and e["mode"] == "advantage"
    client.patch(f"{table['base']}/tokens/{gob}", json={"conditions": ["paralyzed"]}, headers=auth(table["tokens"]["dm"]))
    face(20)
    e = entry(ask(client, table, tokens=[gob], ability="str").json(), gob)
    assert e["success"] is False and e["roll"]["auto"] == "paralyzed" and "paralyzed" in e["roll"]["text"]
    e = entry(ask(client, table, tokens=[gob], ability="con", dc=5).json(), gob)
    assert e["success"] is True                                               # Con isn't an auto-fail
    assert ask(client, table, tokens=[gob], advantage=[fight["pc"]["id"]]).status_code == 422  # not in the save


def test_t627_a_pcs_advantage_tick_is_their_default(table, client, fight, face):
    pc = fight["pc"]["id"]
    sv = ask(client, table, tokens=[pc], advantage=[pc]).json()
    face(10)
    r = client.post(f"{table['base']}/saves/{sv['id']}/roll", json={"token": pc}, headers=auth(table["tokens"]["player"]))
    assert entry(r.json(), pc)["roll"]["expr"] == "2d20kh1+2"
    mine, = [s for s in view(client, table, "player")["saves"] if s["id"] == sv["id"]]
    assert entry(mine, pc)["advantage"] is True


def test_t627_a_save_from_an_action_spends_it(table, client, fight, face):
    d = fight["dragon"]["id"]
    src = {"token": d, "action": "Fire Breath"}
    r = ask(client, table, tokens=[fight["gob"]["id"]], dc=21, damage={"dice": "18d6", "type": "fire"}, source=src)
    assert r.status_code == 200, r.text
    assert tok(client, table, d)["monster_state"]["spent"] == ["Fire Breath"]
    r = ask(client, table, tokens=[fight["gob"]["id"]], dc=21, source=src)
    assert r.status_code == 409 and "recharges on a 5–6" in r.json()["detail"]
    r = ask(client, table, tokens=[fight["gob"]["id"]], dc=22, source={"token": d, "action": "legendary:Wing Attack (Costs 2 Actions)"})
    assert r.status_code == 200 and tok(client, table, d)["monster_state"]["legendary"] == 2
    assert ask(client, table, tokens=[fight["gob"]["id"]], source={"token": d, "action": "Nope"}).status_code == 422
    assert ask(client, table, tokens=[fight["gob"]["id"]], source={"token": fight["pc"]["id"], "action": "X"}).status_code == 422


# --- T6.28: recharge, uses, legendary actions and resistance ---------------------------------------------
def test_t628_uses_are_counted_and_given_back(table, client, fight):
    d = fight["dragon"]["id"]
    for _ in range(3):
        assert mop(client, table, d, op="use", action="Legendary Resistance").status_code == 200
    r = mop(client, table, d, op="use", action="Legendary Resistance")
    assert r.status_code == 409 and "no uses left" in r.json()["detail"]
    assert mop(client, table, d, op="undo", action="Legendary Resistance").json()["state"]["used"] == {"Legendary Resistance": 2}
    assert mop(client, table, d, op="use", action="Bite").status_code == 409
    assert mop(client, table, d, op="use", action="legendary:Tail Attack").json()["state"]["legendary"] == 1
    assert mop(client, table, d, op="reset").json()["state"] == {}
    assert mop(client, table, d, "player", op="reset").status_code == 403
    assert mop(client, table, d, op="sideways").status_code == 422
    assert mop(client, table, d, op="use").status_code == 422                        # which action?


def test_t628_a_monsters_turn_rolls_recharge_and_refills_legendary_actions(table, client, fight, face):
    d, g = fight["dragon"]["id"], fight["gob"]["id"]
    mop(client, table, d, op="use", action="Fire Breath")
    mop(client, table, d, op="use", action="legendary:Tail Attack")
    st_ = ini(client, table, "dm", "add", {"tokens": [g, d]}).json()
    ids = {e["token"]: e["id"] for e in st_["entries"]}
    ini(client, table, "dm", "set", {"entry": ids[g], "init": 20})
    ini(client, table, "dm", "set", {"entry": ids[d], "init": 10})
    face(4)                                                                         # a 4 doesn't recharge 5-6
    ini(client, table, "dm", "start")
    assert tok(client, table, d)["monster_state"]["spent"] == ["Fire Breath"]       # the goblin's turn
    ini(client, table, "dm", "next")                                                # the dragon's
    st = tok(client, table, d)["monster_state"]
    assert st["spent"] == ["Fire Breath"] and "legendary" not in st
    notes = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
             if e["type"] == "note"]
    assert any("Fire Breath: recharge roll 4, still spent" in e["payload"]["text"] for e in notes)
    assert all(e["audience"] == "gm" for e in notes if "recharge" in e["payload"]["text"])
    face(5)
    ini(client, table, "dm", "next")
    ini(client, table, "dm", "next")                                                # the dragon's again
    assert "spent" not in tok(client, table, d)["monster_state"]
    pnotes = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
              if e["type"] == "note"]
    assert not any("recharge" in e["payload"]["text"] for e in pnotes)


def test_t628_legendary_resistance_turns_a_failed_save_into_a_success(table, client, fight, face):
    d = fight["dragon"]["id"]
    face(20)
    sv = ask(client, table, tokens=[d, fight["gob"]["id"]], dc=30, damage={"amount": 10}).json()
    e = entry(sv, d)
    assert e["success"] is False and e["lr"] == 3                                   # 20 + 6 fails DC 30
    assert "lr" not in entry(sv, fight["gob"]["id"])
    mine, = [s for s in view(client, table, "player")["saves"] if s["id"] == sv["id"]]
    assert "lr" not in entry(mine, d)
    url = f"{table['base']}/saves/{sv['id']}/legendary"
    assert client.post(url, json={"token": d}, headers=auth(table["tokens"]["player"])).status_code == 403
    assert client.post(url, json={"token": fight["gob"]["id"]}, headers=auth(table["tokens"]["dm"])).status_code == 422
    r = client.post(url, json={"token": d}, headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200, r.text
    e = entry(r.json(), d)
    assert e["success"] is True and e["lr_used"] is True and "lr" not in e
    assert tok(client, table, d)["monster_state"]["used"] == {"Legendary Resistance": 1}
    assert client.post(url, json={"token": d}, headers=auth(table["tokens"]["dm"])).status_code == 409
    assert entry(apply(client, table, sv["id"]).json(), d)["applied"] == 5          # half, as a success
    notes = [e["payload"]["text"] for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
             if e["type"] == "note"]
    assert any("Legendary Resistance" in n and "2 left" in n for n in notes)


def test_t628_no_resistance_offered_when_uses_are_gone_or_damage_applied(table, client, fight, face):
    d = fight["dragon"]["id"]
    face(20)
    sv = ask(client, table, tokens=[d], dc=30, damage={"amount": 10}).json()
    apply(client, table, sv["id"])
    r = client.post(f"{table['base']}/saves/{sv['id']}/legendary", json={"token": d}, headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 409
    for _ in range(3):
        mop(client, table, d, op="use", action="Legendary Resistance")
    sv = ask(client, table, tokens=[d], dc=30).json()
    assert "lr" not in entry(sv, d)


def test_t628_lair_actions_from_a_pack_monster(table, client, campaigns_root):
    packs = campaigns_root / "vale" / "packs"
    packs.mkdir(exist_ok=True)
    import yaml
    (packs / "fixture.yaml").write_text(yaml.safe_dump({"pack": "fixture", "audience": "all", "entries": [
        {"kind": "monster", "slug": "fixture-lair-beast", "name": "Fixture Lair Beast", "data": {
            "name": "Fixture Lair Beast", "size": "Large", "armor_class": 14, "hit_points": 30,
            "lair_actions": [{"name": "Rumble", "desc": "The ground shakes."}],
            "legendary_actions": [{"name": "Swipe", "desc": "It swipes."}], "legendary_actions_per_round": 2}}]}), encoding="utf-8", newline="\n")
    beast = add(client, table, kind="monster", monster="fixture-lair-beast", x=4, y=4)
    assert beast.status_code == 200, beast.text
    f = monster(client, table, beast.json()["id"]).json()["features"]
    assert f["lair"] == [{"name": "Rumble", "desc": "The ground shakes."}] and f["legendary"] == 2


# === review M1-M12 ======================================================================================
def socket_events(client, tb, role):
    """What a viewer's socket gets on joining: the welcome page and every backlog page."""
    ws, sock, welcome = connect(client, tb["tokens"][role], tb["cid"])
    try:
        evs, more = list(welcome["events"]), welcome["more"]
        while more:
            page = sock.receive_json()
            evs += page["events"]
            more = page["more"]
        return evs
    finally:
        ws.__exit__(None, None, None)


def test_m1_players_get_the_verdict_and_never_the_natural_d20(table, client, fight, d20):
    card = {"kind": "attack", "target": fight["pc"]["id"], "by": fight["gob"]["id"]}
    ws, live, _ = connect(client, table["tokens"]["player"], table["cid"])
    try:
        for face in (14, 20, 1):
            d20(face)
            gm_roll(client, table, card)
        got = []
        while len(got) < 3:
            m = live.receive_json()
            if m["type"] == "event" and m["event"]["type"] == "roll":
                got.append(m["event"]["payload"])
    finally:
        ws.__exit__(None, None, None)
    for role in ("player", "spectator"):
        for copies in ([e["payload"] for e in rolls(client, table, role)],
                       [e["payload"] for e in socket_events(client, table, role) if e["type"] == "roll"], got):
            assert [(p["card"]["hit"], p["card"].get("crit"), p["card"].get("fumble")) for p in copies] == \
                [(True, False, False), (True, True, False), (False, False, True)]
            for p in copies:
                assert "nat" not in p["card"] and not {"expr", "text", "parts", "total"} & set(p)
    assert [e["payload"]["card"]["nat"] for e in rolls(client, table, "dm")] == [14, 20, 1]


def test_m2_players_never_get_a_saves_damage_dice_or_roll_text(table, client, fight, face):
    face(3)
    sv = ask(client, table, tokens=[fight["pc"]["id"], fight["gob"]["id"]], dc=21,
             damage={"dice": "18d6", "type": "fire"}).json()
    assert sv["damage"]["dice"] == "18d6" and "roll" in sv["damage"]
    for role in ("player", "spectator"):
        mine = [x for x in view(client, table, role)["saves"] if x["id"] == sv["id"]]
        assert mine and mine[0]["damage"] == {"amount": 54, "type": "fire", "magical": False}
        assert "18d6" not in str(socket_events(client, table, role))
        assert "18d6" not in str(client.get(f"{table['base']}/events", headers=auth(table["tokens"][role])).json())
    gm, = [x for x in view(client, table, "dm")["saves"] if x["id"] == sv["id"]]
    assert gm["damage"]["dice"] == "18d6"


def test_m3_an_immunity_refusal_is_the_gms_alone(table, client, fight, face):
    skel = add(client, table, kind="monster", monster="skeleton", x=7, y=1).json()
    face(1)
    sv = ask(client, table, tokens=[skel["id"]], ability="con", dc=15, condition="poisoned").json()
    apply(client, table, sv["id"])
    for role in ("player", "spectator"):
        mine, = [x for x in view(client, table, role)["saves"] if x["id"] == sv["id"]]
        assert "condition" not in entry(mine, skel["id"])
        assert "immune" not in str(socket_events(client, table, role))
    gm, = [x for x in view(client, table, "dm")["saves"] if x["id"] == sv["id"]]
    assert entry(gm, skel["id"])["condition"] == "immune"


def _action(slug, name):
    m = srd_monster(slug)
    return next(a for k in ("special_abilities", "actions", "legendary_actions") for a in m.get(k) or []
                if a["name"].startswith(name))


@pytest.mark.parametrize("slug, name, want", [
    ("basilisk", "Petrifying Gaze", "restrained"),          # not "isn't incapacitated"
    ("medusa", "Petrifying Gaze", "restrained"),            # nor the fail-by-5 petrification first
    ("pit-fiend", "Fear Aura", "frightened"),               # not "unless the pit fiend is incapacitated"
    ("chuul", "Tentacles", "poisoned"),
    ("adult-red-dragon", "Wing Attack", "prone"),
    ("lich", "Frightening Gaze", "frightened"),
    ("vrock", "Stunning Screech", "stunned"),
    ("ghost", "Horrifying Visage", "frightened"),
])
def test_m4_the_prefill_is_the_condition_a_failure_imposes(slug, name, want):
    assert MO.save_of(_action(slug, name))["condition"] == want


@pytest.mark.parametrize("desc, want", [
    ("must make a DC 10 Wisdom saving throw if it isn't incapacitated. On a failed save it is charmed.", "charmed"),
    ("a DC 12 Dexterity saving throw; a creature that can't be blinded is unaffected", None),
    ("a DC 12 Constitution saving throw or be poisoned; it is not paralyzed", "poisoned"),
])
def test_m4_negated_mentions_are_skipped(desc, want):
    assert MO.condition_in(desc) == want


def test_m5_dice_damage_on_a_save_never_heals(table, client, fight, face):
    face(1)
    sv = ask(client, table, tokens=[fight["gob"]["id"]], dc=30, damage={"dice": "1d4-10"}).json()
    assert sv["damage"]["amount"] == 0
    apply(client, table, sv["id"])
    assert tok(client, table, fight["gob"]["id"])["hp"] == 7


def test_m6_a_legendary_action_named_like_an_action_has_its_own_cost():
    f = MO.features(srd_monster("unicorn"))
    assert f["actions"]["Hooves"]["section"] == "action" and f["actions"]["Hooves"]["cost"] is None
    assert f["actions"]["legendary:Hooves"]["cost"] == 1
    assert MO.use({}, f, "legendary:Hooves") == {"legendary": 1}


def test_m7_exhaustion_three_gives_a_monster_save_disadvantage(table, client, fight, face):
    assert MO.save_mode([], "wis", exhaustion=3) == ("disadvantage", None)
    assert MO.save_mode([], "wis", True, exhaustion=3) == ("normal", None)
    assert MO.save_mode([], "wis", exhaustion=2) == ("normal", None)
    gob = fight["gob"]["id"]
    r = mop(client, table, gob, op="exhaustion", level=3)
    assert r.status_code == 200 and r.json()["state"]["exhaustion"] == 3
    assert mop(client, table, gob, op="exhaustion", level=7).status_code == 422
    assert mop(client, table, gob, op="reset").json()["state"] == {"exhaustion": 3}   # a new day doesn't lift it
    e = entry(ask(client, table, tokens=[gob], ability="wis").json(), gob)
    assert e["mode"] == "disadvantage"
    assert "monster_state" not in tok(client, table, gob, "player")


def test_m8_legendary_actions_are_refused_on_the_monsters_own_turn_or_while_incapacitated(table, client, fight):
    d, g = fight["dragon"]["id"], fight["gob"]["id"]
    ids = {e["token"]: e["id"] for e in ini(client, table, "dm", "add", {"tokens": [d, g]}).json()["entries"]}
    ini(client, table, "dm", "set", {"entry": ids[d], "init": 20})
    ini(client, table, "dm", "set", {"entry": ids[g], "init": 5})
    ini(client, table, "dm", "start")                                   # the dragon's turn
    r = mop(client, table, d, op="use", action="legendary:Tail Attack")
    assert r.status_code == 409 and "end of another creature's turn" in r.json()["detail"]
    r = ask(client, table, tokens=[g], dc=22, source={"token": d, "action": "legendary:Wing Attack (Costs 2 Actions)"})
    assert r.status_code == 409
    assert mop(client, table, d, op="use", action="Fire Breath").status_code == 200       # not legendary: fine
    ini(client, table, "dm", "next")                                    # the goblin's
    assert mop(client, table, d, op="use", action="legendary:Tail Attack").status_code == 200
    client.patch(f"{table['base']}/tokens/{d}", json={"conditions": ["stunned"]}, headers=auth(table["tokens"]["dm"]))
    r = mop(client, table, d, op="use", action="legendary:Tail Attack")
    assert r.status_code == 409 and "incapacitated" in r.json()["detail"]


def test_m9_ending_combat_clears_recharge_and_legendary_and_a_long_rest_the_day(table, client, fight):
    d = fight["dragon"]["id"]
    for a in ("Fire Breath", "legendary:Tail Attack", "Legendary Resistance"):
        mop(client, table, d, op="use", action=a)
    ini(client, table, "dm", "add", {"tokens": [d]})
    ini(client, table, "dm", "end")
    assert tok(client, table, d)["monster_state"] == {"used": {"Legendary Resistance": 1}}
    r = client.post(f"{table['base']}/rest", json={"kind": "short", "chars": [fight["char"]["id"]]},
                    headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200 and tok(client, table, d)["monster_state"] == {"used": {"Legendary Resistance": 1}}
    r = client.post(f"{table['base']}/rest", json={"kind": "long", "chars": [fight["char"]["id"]]},
                    headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200, r.text
    assert tok(client, table, d)["monster_state"] == {}


def test_m10_the_gm_sees_a_fresh_resistance_count(table, client, fight, face):
    d = fight["dragon"]["id"]
    face(1)
    first = ask(client, table, tokens=[d], dc=30).json()
    second = ask(client, table, tokens=[d], dc=30).json()
    client.post(f"{table['base']}/saves/{second['id']}/legendary", json={"token": d}, headers=auth(table["tokens"]["dm"]))
    gm, = [x for x in view(client, table, "dm")["saves"] if x["id"] == first["id"]]
    assert entry(gm, d)["lr"] == 2
