"""Phase 6.3b review fixes (docs/REVIEW_dmsuite_p6_monsters_b.md, N1 to N11): GM-only damage options, what a
viewer who can't see the target learns from an attack, surprise marks, netting every source of advantage and
disadvantage once, a monster attacker's own conditions, who may try to stabilise, and the small nits.

Monster content here is SRD 5.1 (CC BY 4.0) only; characters are invented fixtures."""
import pytest

from dmsuite.rules5e import attacks as A

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_saves import face  # noqa: F401  (fixture)
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)
from tests.dmsuite.test_p6_monsters_b import (HEALER, dying, entries, fight, hurt, last, notes, patch, roll,  # noqa: F401
                                              set_conditions, stabilise, start_fight, tok)


def events(client, tb, role):
    return client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()


# === N1: knocking out is the GM's call ===================================================================
def test_n1_a_player_cant_knock_their_own_pc_out(table, client, fight):
    r = hurt(client, table, fight["pc"]["id"], role="player", amount=30, ko=True)
    assert r.status_code == 403
    pc = tok(client, table, fight["pc"]["id"])
    assert pc["hp"] > 0 and pc["death"]["stable"] is False
    assert hurt(client, table, fight["pc"]["id"], role="player", amount=30).status_code == 200   # plain damage still works


def test_n1_a_player_cant_knock_out_from_a_damage_card(table, client, fight, d20):
    out = roll(client, table, {"kind": "damage", "target": fight["pc"]["id"]}, expr="1d8+40", role="dm",
               label="Club damage")
    assert out["type"] == "ack"
    seq = rolls(client, table, "player")[-1]["seq"]
    assert hurt(client, table, fight["pc"]["id"], role="player", card=seq, ko=True).status_code == 403
    assert tok(client, table, fight["pc"]["id"])["death"]["stable"] is False


# === N2: a viewer who can't see the target learns nothing of it =========================================
def blind_copies(client, tb, role):
    return [e["payload"] for e in events(client, tb, role) if e["type"] == "roll"]


@pytest.mark.parametrize("by", [False, True])
def test_n2_a_blind_copy_of_a_conditioned_target_matches_one_with_none(table, client, fight, d20, by):
    patch(client, table, fight["far"]["id"], conditions=["restrained"], hidden=True)
    plain = add(client, table, kind="monster", monster="goblin", x=8, y=1, hidden=True).json()
    d20(10)
    card = lambda t: {"kind": "attack", "target": t, **({"by": fight["gob"]["id"]} if by else {})}  # noqa: E731
    assert roll(client, table, card(fight["far"]["id"]), role="dm")["type"] == "ack"
    assert last(client, table, "dm")["mode"] == "adv"
    assert roll(client, table, card(plain["id"]), role="dm")["type"] == "ack"
    for role in ("player", "spectator"):
        a, b = blind_copies(client, table, role)[-2:]
        a, b = {k: v for k, v in a.items() if k != "total"}, {k: v for k, v in b.items() if k != "total"}
        assert a.keys() == b.keys() and "mode" not in a
        assert a.get("expr") == b.get("expr") and "parts" not in a and "text" not in a
        assert {k: v for k, v in a["card"].items() if k != "id"} == {k: v for k, v in b["card"].items() if k != "id"}


def test_n2_a_blind_copy_keeps_the_rollers_own_mode(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["restrained"], hidden=True)
    roll(client, table, {"kind": "attack", "target": fight["far"]["id"]}, role="dm", mode="dis")
    assert "mode" not in last(client, table, "dm")                   # the roller's dis meets the target's adv
    got = blind_copies(client, table, "player")[-1]
    assert got["mode"] == "dis" and got["expr"] == "d20dis+5"


def test_n2_seers_still_get_the_dice(table, client, fight, d20):
    patch(client, table, fight["gob"]["id"], conditions=["restrained"])
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"]}, role="dm")
    got = blind_copies(client, table, "player")[-1]
    assert got["mode"] == "adv" and got["expr"] == "d20adv+5" and "parts" in got


# === N3: surprise is the GM's secret until the lost turn is announced ===================================
def test_n3_players_see_no_surprise_marks_before_the_turn_is_lost(table, client, fight):
    ids = [fight["pc"]["id"], fight["gob"]["id"]]
    tr = ini(client, table, "dm", "add", {"tokens": ids}).json()
    by_tok = {e["token"]: e["id"] for e in tr["entries"]}
    ini(client, table, "dm", "set", {"entry": by_tok[fight["pc"]["id"]], "init": 20})
    ini(client, table, "dm", "set", {"entry": by_tok[fight["gob"]["id"]], "init": 5})
    ini(client, table, "dm", "surprise", {"side": "monsters", "on": True})
    ini(client, table, "dm", "surprise", {"side": "party", "on": True})
    assert all(e.get("surprised") for e in entries(client, table)["entries"])
    for role in ("player", "spectator"):
        assert not any("surprised" in e for e in entries(client, table, role)["entries"])
        assert not any(e["type"] == "initiative" and any("surprised" in x for x in e["payload"].get("entries", []))
                       for e in events(client, table, role))
    ini(client, table, "dm", "start")
    assert "Aria is surprised and loses the first turn" in notes(client, table, "player")


# === N4 and N5: every source of advantage and disadvantage is netted once ===============================
def test_attacker_conditions_as_effects():
    got = A.by_attacker(["poisoned", "invisible", "frightened", "charmed"], 3)
    assert [(e["mode"], e["why"]) for e in got] == [
        ("dis", "attacker is poisoned"), ("dis", "attacker has exhaustion 3"), ("adv", "attacker is invisible"),
        (None, "attacker is frightened: disadvantage while it can see the source of its fear")]
    assert A.by_attacker([], 2) == []
    assert [e["why"] for e in A.by_attacker(["blinded", "prone", "restrained"])] == [
        "attacker is blinded", "attacker is prone", "attacker is restrained"]


def test_n4_an_invisible_poisoned_pc_against_a_restrained_target_rolls_flat(table, client, fight, d20):
    set_conditions(client, table, fight["char"]["id"], ["invisible", "poisoned"])
    patch(client, table, fight["gob"]["id"], conditions=["restrained"])
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "from": fight["pc"]["id"]})
    gm = last(client, table, "dm")
    assert "mode" not in gm and gm["expr"] == "d20+5"
    whys = [e["why"] for e in gm["card"]["effects"]]
    assert whys == ["attacker is poisoned", "attacker is invisible", "target is restrained",
                    "advantage and disadvantage cancel"]


def test_n4_the_rollers_pick_is_one_source_among_many(table, client, fight, d20):
    set_conditions(client, table, fight["char"]["id"], ["poisoned"])
    roll(client, table, {"kind": "attack", "target": fight["far"]["id"], "from": fight["pc"]["id"]}, mode="adv")
    gm = last(client, table, "dm")
    assert "mode" not in gm and gm["card"]["effects"][-1]["why"] == "advantage and disadvantage cancel"


def test_n4_without_a_known_attacker_the_rollers_own_conditions_count(table, client, fight, d20):
    """A GM's roll with no attacker token: the client sends its own conditions' mode as `own`."""
    patch(client, table, fight["gob"]["id"], conditions=["restrained"])
    from tests.dmsuite.test_events_ws import connect, send
    ws, sock, _ = connect(client, table["tokens"]["dm"], table["cid"])
    try:
        out = send(sock, {"type": "roll", "expr": "d20+5", "label": "x", "cid": "r", "own": "dis",
                          "card": {"kind": "attack", "target": fight["gob"]["id"]}})
        assert out["type"] == "ack", out
        bad = send(sock, {"type": "roll", "expr": "d20+5", "label": "x", "cid": "s", "own": "meh",
                          "card": {"kind": "attack", "target": fight["gob"]["id"]}})
        assert bad["type"] == "error"
    finally:
        ws.__exit__(None, None, None)
    assert "mode" not in [p for p in blind_copies(client, table, "dm") if p["label"] == "x"][0]


def test_n5_a_poisoned_monster_attacks_with_disadvantage(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["poisoned"])
    roll(client, table, {"kind": "attack", "target": fight["pc"]["id"], "by": fight["far"]["id"]}, role="dm",
         expr="d20+4")
    gm = last(client, table, "dm")
    assert gm["mode"] == "dis" and gm["card"]["effects"] == [{"mode": "dis", "why": "attacker is poisoned"}]


def test_n5_a_frightened_monster_is_a_reminder(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["frightened"])
    roll(client, table, {"kind": "attack", "target": fight["pc"]["id"], "by": fight["far"]["id"]}, role="dm",
         expr="d20+4")
    gm = last(client, table, "dm")
    assert "mode" not in gm and gm["card"]["effects"][0]["mode"] is None


# === N6: who may try to stabilise, and how often ==========================================================
def test_n6_a_healer_who_cant_act_is_refused(table, client, fight):
    healer = create(client, table["tokens"], table["cid"], HEALER)
    dying(client, table, fight)
    for conds in (["unconscious"], ["stunned"], ["incapacitated"], ["paralyzed"], ["petrified"]):
        set_conditions(client, table, healer["id"], conds)
        r = stabilise(client, table, fight["char"]["id"], role="player", how="medicine", healer=healer["id"])
        assert r.status_code == 409 and "can't act" in r.json()["detail"]
    set_conditions(client, table, healer["id"], [])
    hp = client.get(f"{table['base']}/characters/{healer['id']}", headers=auth(table["tokens"]["player"])).json()
    sheet = {**hp["sheet"], "hp": {**hp["sheet"]["hp"], "current": 0}}
    client.put(f"{table['base']}/characters/{healer['id']}", json={"version": hp["version"], "sheet": sheet},
               headers=auth(table["tokens"]["player"]))
    r = stabilise(client, table, fight["char"]["id"], role="player", how="medicine", healer=healer["id"])
    assert r.status_code == 409


def test_n6_each_try_is_logged_for_everyone_and_counted_for_the_gm(table, client, fight, face):
    healer = create(client, table["tokens"], table["cid"], HEALER)
    dying(client, table, fight)
    face(2)
    for n in (1, 2, 3):
        r = stabilise(client, table, fight["char"]["id"], role="player", how="medicine", healer=healer["id"])
        assert r.status_code == 200 and r.json()["stable"] is False
        assert tok(client, table, fight["pc"]["id"])["death"]["tries"] == n
    cards = [e["payload"] for e in events(client, table, "spectator") if e["type"] == "roll"]
    assert len(cards) == 3
    # healed, then dying again: the count starts over
    hurt(client, table, fight["pc"]["id"], amount=-5)
    hurt(client, table, fight["pc"]["id"], amount=30)
    assert "tries" not in tok(client, table, fight["pc"]["id"])["death"]


# === N8: a turn passed over by a removal is announced ====================================================
def test_n8_deleting_the_current_token_announces_a_surprised_next(table, client, fight):
    ids = [fight["pc"]["id"], fight["gob"]["id"], fight["far"]["id"]]
    tr = ini(client, table, "dm", "add", {"tokens": ids}).json()
    by_tok = {e["token"]: e["id"] for e in tr["entries"]}
    for tid, n in zip(ids, (20, 10, 5)):
        ini(client, table, "dm", "set", {"entry": by_tok[tid], "init": n})
    ini(client, table, "dm", "surprise", {"side": "monsters", "on": True})
    ini(client, table, "dm", "start")
    assert entries(client, table)["current"] == by_tok[fight["pc"]["id"]]
    r = client.delete(f"{table['base']}/tokens/{fight['pc']['id']}", headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200
    gm = notes(client, table, "dm")
    assert "Goblin is surprised and loses the first turn" in gm
    assert sum("is surprised and loses the first turn" in x for x in gm) == 2


# === N9: surprising "monsters" marks monsters, not allies or tokenless rows ==============================
def test_n9_surprise_marks_monster_tokens_only(table, client, fight):
    ally = add(client, table, kind="npc", name="Guide", x=3, y=3).json()
    tr = ini(client, table, "dm", "add", {"tokens": [fight["gob"]["id"], ally["id"], fight["pc"]["id"]]}).json()
    ini(client, table, "dm", "add", {"names": ["Falling rocks"]})
    ini(client, table, "dm", "surprise", {"side": "monsters", "on": True})
    got = {e["name"]: bool(e.get("surprised")) for e in entries(client, table)["entries"]}
    assert got == {"Goblin": True, "Guide": False, "Aria": False, "Falling rocks": False}, (got, tr)


# === N10: a fallen monster brought back up can rejoin ===================================================
def test_n10_a_healed_monster_rejoins_the_initiative(table, client, fight):
    by_tok = start_fight(client, table, fight)
    hurt(client, table, fight["gob"]["id"], amount=50)
    ini(client, table, "dm", "next")                         # Aria's turn ends: the goblin leaves
    ini(client, table, "dm", "next")
    assert by_tok[fight["gob"]["id"]] not in [e["id"] for e in entries(client, table)["entries"]]
    hurt(client, table, fight["gob"]["id"], amount=-4)
    tr = ini(client, table, "dm", "add", {"tokens": [fight["gob"]["id"]]})
    assert tr.status_code == 200
    assert fight["gob"]["id"] in [e["token"] for e in tr.json()["entries"]]


# === N11: total cover ====================================================================================
def test_n11_total_cover_says_the_target_cant_be_targeted(table, client, fight, d20):
    d20(15)
    out = roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "cover": "total"}, role="dm")
    assert out["type"] == "ack", out
    gm = last(client, table, "dm")
    assert gm["card"]["cover"] == "total" and "hit" not in gm["card"]
    assert {"mode": None, "why": "total cover: the target can't be targeted directly"} in gm["card"]["effects"]
