"""Phase 6.3b (T6.29-T6.31, review M14): effects on the target, a monster at 0 HP and stabilising, spawning
encounters, group initiative and surprise.

Monster content here is SRD 5.1 (CC BY 4.0) only; encounters and characters are invented fixtures."""
import pytest
import yaml

from dmsuite.rules5e import attacks as A
from dmsuite.table.tokens import edge_feet
from dmsuite.table.initiative import Tracker

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_saves import ask, entry, face  # noqa: F401  (fixture)
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


# === T6.29: the pure rules =============================================================================
def test_edge_feet_between_footprints():
    assert edge_feet((1, 1, 1), (2, 1, 1)) == 5                 # side by side
    assert edge_feet((1, 1, 1), (2, 2, 1)) == 5                 # diagonal neighbours
    assert edge_feet((1, 1, 1), (1, 1, 1)) == 0
    assert edge_feet((1, 1, 1), (4, 1, 1)) == 15
    assert edge_feet((0, 0, 2), (3, 0, 1)) == 10                # a large token's near edge
    assert edge_feet((0, 0, 2), (2, 1, 1)) == 5
    assert edge_feet((0, 0, 0.5), (0.5, 0, 0.5)) == 0           # two tiny ones in one square
    assert edge_feet((0, 0, 1), (3, 3, 1), "five") == 15
    assert edge_feet((0, 0, 1), (3, 3, 1), "alternating") == 20


@pytest.mark.parametrize("conds, near, modes", [
    ([], True, []),
    (["prone"], True, ["adv"]),
    (["prone"], False, ["dis"]),
    (["prone"], None, [None]),
    (["restrained"], False, ["adv"]),
    (["blinded"], True, ["adv"]),
    (["stunned"], False, ["adv"]),
    (["unconscious", "prone"], False, ["adv", "dis"]),
    (["poisoned", "charmed"], True, []),
])
def test_target_conditions_on_an_attack(conds, near, modes):
    got = A.against(conds, near)
    assert [e["mode"] for e in got] == modes
    assert all(e["why"].startswith("target is") for e in got)


def test_crits_and_net_mode():
    assert A.crit_against(["paralyzed"], True) == "target is paralyzed, within 5 ft"
    assert A.crit_against(["unconscious"], False) is None
    assert A.crit_against(["unconscious"], None) is None
    assert A.crit_against(["stunned"], True) is None
    assert A.net(["adv", "adv"]) == "adv" and A.net(["adv", "dis", "dis"]) is None and A.net([None]) is None
    assert A.net([]) is None and A.net(["dis", None]) == "dis"
    assert A.cover_bonus("half") == 2 and A.cover_bonus("three-quarters") == 5 and A.cover_bonus(None) == 0
    with pytest.raises(ValueError):
        A.cover_bonus("total")


# === the API =============================================================================================
@pytest.fixture
def fight(table, client):
    """A fighter (AC 18, the player's) next to a goblin (AC 15), and a second goblin across the room."""
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    gob = add(client, table, kind="monster", monster="goblin", x=2, y=1).json()
    far = add(client, table, kind="monster", monster="goblin", x=8, y=6).json()
    return {"pc": pc, "gob": gob, "far": far, "char": ch}


def roll(client, tb, card, expr="d20+5", role="player", mode=None, label="Longsword attack"):
    ws, sock, _ = connect(client, tb["tokens"][role], tb["cid"])
    try:
        return send(sock, {"type": "roll", "expr": expr, "label": label, "cid": "r", "card": card,
                           **({"mode": mode} if mode else {})})
    finally:
        ws.__exit__(None, None, None)


def patch(client, tb, tid, **body):
    r = client.patch(f"{tb['base']}/tokens/{tid}", json=body, headers=auth(tb["tokens"]["dm"]))
    assert r.status_code == 200, r.text
    return r.json()


def last(client, tb, role):
    return rolls(client, tb, role)[-1]["payload"]


def test_t629_a_prone_target_gives_advantage_from_adjacent_and_the_card_says_why(table, client, fight, d20):
    patch(client, table, fight["gob"]["id"], conditions=["prone"])
    d20(10)
    out = roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "from": fight["pc"]["id"]})
    assert out["type"] == "ack", out
    gm = last(client, table, "dm")
    assert gm["mode"] == "adv" and gm["expr"] == "d20adv+5"
    assert gm["card"]["effects"] == [{"mode": "adv", "why": "target is prone, within 5 ft"}]
    mine = last(client, table, "player")
    assert mine["card"]["effects"] == gm["card"]["effects"] and "from" not in mine["card"]


def test_t629_a_prone_target_at_range_gives_disadvantage(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["prone"])
    roll(client, table, {"kind": "attack", "target": fight["far"]["id"], "from": fight["pc"]["id"]})
    gm = last(client, table, "dm")
    assert gm["mode"] == "dis" and gm["card"]["effects"][0]["why"] == "target is prone, beyond 5 ft"


def test_t629_a_players_one_token_is_the_attacker_when_none_is_named(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["prone"])
    roll(client, table, {"kind": "attack", "target": fight["far"]["id"]})
    assert last(client, table, "dm")["mode"] == "dis"


def test_t629_without_an_attacker_a_prone_target_is_a_reminder(table, client, fight, d20):
    patch(client, table, fight["gob"]["id"], conditions=["prone"])
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"]}, role="dm")
    gm = last(client, table, "dm")
    assert "mode" not in gm and gm["card"]["effects"][0]["mode"] is None


def test_t629_the_rollers_own_mode_meets_the_targets(table, client, fight, d20):
    patch(client, table, fight["gob"]["id"], conditions=["restrained"])
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "from": fight["pc"]["id"]}, mode="dis")
    gm = last(client, table, "dm")
    assert "mode" not in gm and gm["expr"] == "d20+5"
    assert gm["card"]["effects"][-1] == {"mode": None, "why": "advantage and disadvantage cancel"}


def test_t629_a_hit_from_adjacent_on_a_paralyzed_target_is_a_crit(table, client, fight, d20):
    patch(client, table, fight["gob"]["id"], conditions=["paralyzed"])
    d20(12)                                              # 12+5 = 17 hits AC 15; not a natural 20
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "from": fight["pc"]["id"],
                         "damage": [{"expr": "1d8+3", "type": "slashing"}]})
    for role in ("dm", "player"):
        c = last(client, table, role)["card"]
        assert c["hit"] is True and c["crit"] is True and c["crit_why"] == "target is paralyzed, within 5 ft"
    d20(2)                                               # a miss is no crit
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "from": fight["pc"]["id"]})
    c = last(client, table, "dm")["card"]
    assert c["hit"] is False and c["crit"] is False and "crit_why" not in c


def test_t629_a_monster_attacks_an_unconscious_pc_from_adjacent(table, client, fight, d20):
    r = client.post(f"{table['base']}/tokens/{fight['pc']['id']}/damage", json={"amount": 500},
                    headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200
    d20(15)                                              # 19 against AC 18
    out = roll(client, table, {"kind": "attack", "target": fight["pc"]["id"], "by": fight["gob"]["id"]},
               expr="d20+4", role="dm")
    assert out["type"] == "ack", out
    c = last(client, table, "dm")["card"]
    assert c["crit"] is True and {"mode": "adv", "why": "target is unconscious"} in c["effects"]
    seen = last(client, table, "player")
    assert seen["card"]["crit_why"] == "target is unconscious, within 5 ft" and "total" not in seen


def test_t629_cover_adds_to_the_targets_ac(table, client, fight, d20):
    d20(10)                                              # 15 against AC 15: a hit, until cover
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "cover": "half"})
    gm = last(client, table, "dm")
    assert gm["card"]["hit"] is False and gm["card"]["cover"] == "half" and gm["card"]["ac"] == 17
    assert last(client, table, "player")["card"]["cover"] == "half"
    d20(13)                                              # 18 against 15 + 5
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "cover": "three-quarters"})
    assert last(client, table, "dm")["card"]["hit"] is False
    d20(15)
    roll(client, table, {"kind": "attack", "target": fight["gob"]["id"], "cover": "three-quarters"})
    assert last(client, table, "dm")["card"]["hit"] is True


@pytest.mark.parametrize("card, why", [
    ({"kind": "attack", "cover": "full"}, "cover"),               # total is a reminder now (review N11)
    ({"kind": "damage", "cover": "half"}, "cover"),
    ({"kind": "attack", "target": "the ogre", "cover": "half"}, "cover"),
    ({"kind": "attack", "from": "x"}, "from"),
    ({"kind": "attack", "from": 99999}, "from"),
])
def test_t629_bad_cover_and_attackers_are_refused(table, client, fight, card, why):
    card = {**card}
    card.setdefault("target", fight["gob"]["id"])
    out = roll(client, table, card)
    assert out["type"] == "error" and why in out["message"], out


def test_t629_a_player_attacks_only_from_a_token_they_control(table, client, fight):
    out = roll(client, table, {"kind": "attack", "target": fight["pc"]["id"], "from": fight["gob"]["id"]})
    assert out["type"] == "error" and "from" in out["message"]


def test_t629_a_hidden_targets_blind_copy_carries_no_effects(table, client, fight, d20):
    patch(client, table, fight["far"]["id"], conditions=["prone"], hidden=True)
    roll(client, table, {"kind": "attack", "target": fight["far"]["id"], "cover": "half"}, role="dm")
    assert last(client, table, "dm")["card"]["effects"]
    for role in ("player", "spectator"):
        got = [e["payload"] for e in rolls(client, table, role)]
        assert all(not {"effects", "cover", "crit_why", "from"} & set(p.get("card", {})) for p in got)


# === review M14: a PC that can't act fails Str and Dex saves ===========================================
def set_conditions(client, tb, char, conds, role="player"):
    c = client.get(f"{tb['base']}/characters/{char}", headers=auth(tb["tokens"][role])).json()
    r = client.put(f"{tb['base']}/characters/{char}", json={"version": c["version"], "sheet": {**c["sheet"], "conditions": conds}},
                   headers=auth(tb["tokens"][role]))
    assert r.status_code == 200, r.text


def save_roll(client, tb, sid, tid, role="player"):
    return client.post(f"{tb['base']}/saves/{sid}/roll", json={"token": tid}, headers=auth(tb["tokens"][role]))


@pytest.mark.parametrize("cond", ["paralyzed", "petrified", "stunned", "unconscious"])
def test_m14_a_pc_fails_str_and_dex_saves_at_once(table, client, fight, face, cond):
    set_conditions(client, table, fight["char"]["id"], [cond])
    for ability in ("str", "dex"):
        sv = ask(client, table, tokens=[fight["pc"]["id"]], ability=ability).json()
        e = entry(sv, fight["pc"]["id"])
        assert e["success"] is False and e["roll"]["auto"] == cond and "fails automatically" in e["roll"]["text"]
        mine = entry(next(x for x in view(client, table, "player")["saves"] if x["id"] == sv["id"]), fight["pc"]["id"])
        assert mine["success"] is False and mine["can_roll"] is False
        assert save_roll(client, table, sv["id"], fight["pc"]["id"]).status_code == 409
    sv = ask(client, table, tokens=[fight["pc"]["id"]], ability="wis").json()
    assert entry(sv, fight["pc"]["id"])["roll"] is None


def test_m14_a_pc_stunned_after_the_save_was_asked_fails_when_it_rolls(table, client, fight, face):
    face(20)
    sv = ask(client, table, tokens=[fight["pc"]["id"]], ability="dex").json()
    set_conditions(client, table, fight["char"]["id"], ["stunned"])
    r = save_roll(client, table, sv["id"], fight["pc"]["id"])
    assert r.status_code == 200, r.text
    e = entry(r.json(), fight["pc"]["id"])
    assert e["success"] is False and e["roll"]["auto"] == "stunned"


# === T6.30: a monster at 0 HP, and stabilising =============================================================
def hurt(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/damage", json=body, headers=auth(tb["tokens"][role]))


def notes(client, tb, role):
    evs = client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()
    return [e["payload"]["text"] for e in evs if e["type"] == "note"]


def tok(client, tb, tid, role="dm"):
    return next((t for t in view(client, tb, role)["tokens"] if t["id"] == tid), None)


def test_t630_a_monster_at_0_is_dead_and_shown_fallen(table, client, fight):
    assert hurt(client, table, fight["gob"]["id"], amount=3).status_code == 200
    assert "fallen" not in tok(client, table, fight["gob"]["id"])
    r = hurt(client, table, fight["gob"]["id"], amount=50)
    assert r.status_code == 200, r.text
    gm = tok(client, table, fight["gob"]["id"])
    assert gm["hp"] == 0 and gm["fallen"] == "dead" and gm["conditions"] == []
    seen = tok(client, table, fight["gob"]["id"], "player")
    assert seen["fallen"] == "dead" and seen["health"] == "down" and "hp" not in seen
    assert "Goblin is dead" in notes(client, table, "dm") and "Goblin is dead" not in notes(client, table, "player")
    # healed back up, it isn't fallen
    hurt(client, table, fight["gob"]["id"], amount=-3)
    assert "fallen" not in tok(client, table, fight["gob"]["id"])


def test_t630_the_attacker_may_knock_a_monster_out_instead(table, client, fight):
    r = hurt(client, table, fight["gob"]["id"], amount=50, ko=True)
    assert r.status_code == 200, r.text
    gm = tok(client, table, fight["gob"]["id"])
    assert gm["fallen"] == "knocked out" and gm["conditions"] == ["unconscious"]
    assert "Goblin is knocked out" in notes(client, table, "dm")
    # a knock-out that doesn't drop it to 0 does nothing more than the damage
    hurt(client, table, fight["far"]["id"], amount=2, ko=True)
    far = tok(client, table, fight["far"]["id"])
    assert far["hp"] == 5 and far["conditions"] == [] and "fallen" not in far


def test_t630_a_pc_knocked_out_is_unconscious_and_stable(table, client, fight):
    r = hurt(client, table, fight["pc"]["id"], amount=30, ko=True)
    assert r.status_code == 200, r.text
    pc = tok(client, table, fight["pc"]["id"])
    assert pc["hp"] == 0 and "unconscious" in pc["conditions"]
    assert pc["death"]["stable"] is True and pc["death"]["dead"] is False and "fallen" not in pc


def test_t630_ko_is_a_gms_call_from_a_damage_card_too(table, client, fight, d20):
    d20(3)
    out = roll(client, table, {"kind": "damage", "target": fight["gob"]["id"]}, expr="1d8+40", role="dm",
               label="Longsword damage")
    assert out["type"] == "ack"
    seq = rolls(client, table, "dm")[-1]["seq"]
    r = hurt(client, table, fight["gob"]["id"], card=seq, ko=True)
    assert r.status_code == 200, r.text
    assert tok(client, table, fight["gob"]["id"])["fallen"] == "knocked out"


def entries(client, tb, role="dm"):
    return view(client, tb, role)["initiative"]


def start_fight(client, tb, fight, inits=(20, 10, 5)):
    ids = [fight["pc"]["id"], fight["gob"]["id"], fight["far"]["id"]]
    tr = ini(client, tb, "dm", "add", {"tokens": ids}).json()
    by_tok = {e["token"]: e["id"] for e in tr["entries"]}
    for tid, n in zip(ids, inits):
        assert ini(client, tb, "dm", "set", {"entry": by_tok[tid], "init": n}).status_code == 200
    assert ini(client, tb, "dm", "start").status_code == 200
    return by_tok


def test_t630_a_fallen_monster_leaves_the_initiative_when_the_turn_ends(table, client, fight):
    by_tok = start_fight(client, table, fight)
    hurt(client, table, fight["gob"]["id"], amount=50)
    tr = entries(client, table)
    assert by_tok[fight["gob"]["id"]] in [e["id"] for e in tr["entries"]]          # not mid-turn
    tr = ini(client, table, "dm", "next").json()
    assert by_tok[fight["gob"]["id"]] not in [e["id"] for e in tr["entries"]]
    assert tr["current"] == by_tok[fight["far"]["id"]]                              # its turn is skipped
    assert "Goblin leaves the initiative" in notes(client, table, "dm")
    assert tok(client, table, fight["gob"]["id"])["fallen"] == "dead"                 # the token stays


def test_t630_a_monster_that_falls_on_its_own_turn_leaves_after_it(table, client, fight):
    by_tok = start_fight(client, table, fight)
    ini(client, table, "dm", "next")
    assert entries(client, table)["current"] == by_tok[fight["gob"]["id"]]
    hurt(client, table, fight["gob"]["id"], amount=50)
    assert entries(client, table)["current"] == by_tok[fight["gob"]["id"]]
    tr = ini(client, table, "dm", "next").json()
    assert tr["current"] == by_tok[fight["far"]["id"]]
    assert by_tok[fight["gob"]["id"]] not in [e["id"] for e in tr["entries"]]


def test_t630_a_dying_pc_stays_in_the_initiative(table, client, fight):
    by_tok = start_fight(client, table, fight)
    hurt(client, table, fight["pc"]["id"], amount=30)
    tr = ini(client, table, "dm", "next").json()
    assert by_tok[fight["pc"]["id"]] in [e["id"] for e in tr["entries"]]


HEALER = {**FIGHTER, "name": "Bren", "skills": {"medicine": "proficient"}}          # Medicine +3


def stabilise(client, tb, char, role="dm", **body):
    return client.post(f"{tb['base']}/characters/{char}/stabilise", json=body, headers=auth(tb["tokens"][role]))


def dying(client, tb, fight):
    assert hurt(client, tb, fight["pc"]["id"], amount=30).status_code == 200
    assert tok(client, tb, fight["pc"]["id"])["death"] == {"success": 0, "failure": 0, "stable": False, "dead": False}


@pytest.mark.parametrize("how", ["spell", "kit"])
def test_t630_the_gm_stabilises_a_dying_pc(table, client, fight, how):
    dying(client, table, fight)
    r = stabilise(client, table, fight["char"]["id"], how=how)
    assert r.status_code == 200, r.text
    assert tok(client, table, fight["pc"]["id"])["death"]["stable"] is True
    word = "spare the dying" if how == "spell" else "a healer's kit"
    assert f"Aria is stable ({word})" in notes(client, table, "player")
    r = client.post(f"{table['base']}/tokens/{fight['pc']['id']}/death-save", headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 409                                                      # no more death saves
    assert stabilise(client, table, fight["char"]["id"], how=how).status_code == 409    # already stable


def test_t630_a_medicine_check_at_dc_10(table, client, fight, face):
    healer = create(client, table["tokens"], table["cid"], HEALER)
    dying(client, table, fight)
    face(6)                                                                          # 9: not stable
    r = stabilise(client, table, fight["char"]["id"], role="player", how="medicine", healer=healer["id"])
    assert r.status_code == 200, r.text
    assert r.json()["stable"] is False and tok(client, table, fight["pc"]["id"])["death"]["stable"] is False
    face(7)                                                                          # 10: stable
    r = stabilise(client, table, fight["char"]["id"], role="player", how="medicine", healer=healer["id"])
    assert r.json()["stable"] is True and r.json()["total"] == 10
    assert tok(client, table, fight["pc"]["id"])["death"]["stable"] is True
    cards = [e["payload"] for e in rolls(client, table, "spectator") if e["payload"].get("card", {}).get("kind") == "check"]
    assert [c["card"]["result"] for c in cards] == ["not stable", "stable"]
    assert cards[0]["label"] == "Bren: Medicine to stabilise Aria"


def test_t630_stabilising_is_refused_when_it_should_be(table, client, fight):
    healer = create(client, table["tokens"], table["cid"], HEALER)
    gm_char = create(client, table["tokens"], table["cid"], {**HEALER, "name": "Cora"}, role="dm")
    assert stabilise(client, table, fight["char"]["id"], how="spell").status_code == 409     # not dying
    dying(client, table, fight)
    assert stabilise(client, table, fight["char"]["id"], role="player", how="spell").status_code == 403
    assert stabilise(client, table, fight["char"]["id"], role="player", how="medicine",
                     healer=gm_char["id"]).status_code == 403
    assert stabilise(client, table, fight["char"]["id"], role="player", how="medicine",
                     healer=fight["char"]["id"]).status_code == 422                          # not themselves
    assert stabilise(client, table, fight["char"]["id"], role="player", how="medicine").status_code == 422
    assert stabilise(client, table, fight["char"]["id"], role="spectator", how="medicine",
                     healer=healer["id"]).status_code == 403
    assert stabilise(client, table, fight["char"]["id"], how="prayer").status_code == 422
    assert stabilise(client, table, 99999, how="spell").status_code == 404


# === T6.31: spawning encounters, group initiative, surprise ===============================================
def test_tracker_skips_a_surprised_entry_once():
    tr = Tracker(None)
    a = tr.add({"name": "A", "init": 20})
    b = tr.add({"name": "B", "init": 10, "surprised": True})
    c = tr.add({"name": "C", "init": 5})
    tr.start()
    assert tr.cur == a["id"]
    tr.next()
    assert tr.cur == c["id"] and [e["id"] for e in tr.take_skipped()] == [b["id"]]
    assert ("end", b["id"], 1) in tr.fired                    # its turn passed: timers on it count
    tr.next()
    assert (tr.round, tr.cur) == (2, a["id"])
    tr.next()
    assert tr.cur == b["id"] and tr.take_skipped() == []


def test_tracker_skips_surprised_entries_at_the_start_and_when_all_are_surprised():
    tr = Tracker(None)
    a = tr.add({"name": "A", "init": 20, "surprised": True})
    b = tr.add({"name": "B", "init": 10})
    tr.start()
    assert (tr.round, tr.cur) == (1, b["id"]) and [e["name"] for e in tr.take_skipped()] == ["A"]
    tr = Tracker(None)
    a = tr.add({"name": "A", "init": 20, "surprised": True})
    tr.add({"name": "B", "init": 10, "surprised": True})
    tr.start()
    assert (tr.round, tr.cur) == (2, a["id"]) and len(tr.take_skipped()) == 2


def test_tracker_a_shared_roll_keeps_a_group_together():
    tr = Tracker(None)
    g = [tr.add({"name": f"Goblin {i}", "dex": 2, "group": "goblin"}) for i in (1, 2, 3)]
    w = tr.add({"name": "Wolf", "dex": 2})
    for _ in range(20):                                      # whatever the tiebreaks drawn, the goblins sit together
        for e in tr.entries:
            e["tie"] = __import__("random").random()
        tr.share([e["id"] for e in g], 12)
        w["init"] = 12
        names = [e["name"] for e in tr.order()]
        i = names.index("Goblin 1")
        assert names[i:i + 3] == ["Goblin 1", "Goblin 2", "Goblin 3"]
        assert {e["init"] for e in g} == {12}


def put_encounter(client, tb, slug="ambush", monsters=(("goblin", 3), ("wolf", 2))):
    r = client.put(f"{tb['base']}/encounters/{slug}?create=true", headers=auth(tb["tokens"]["dm"]),
                   json={"name": slug.title(), "monsters": [{"slug": m, "count": n} for m, n in monsters]})
    assert r.status_code == 200, r.text


def spawn(client, tb, role="dm", **body):
    body = {"encounter": "ambush", "x": 4, "y": 4, **body}
    return client.post(f"{tb['base']}/scenes/{tb['sid']}/spawn", json=body, headers=auth(tb["tokens"][role]))


def test_t631_an_encounter_spawns_numbered_tokens_near_the_point(table, client):
    put_encounter(client, table)
    r = spawn(client, table)
    assert r.status_code == 200, r.text
    made = r.json()["tokens"]
    assert [t["name"] for t in made] == ["Goblin 1", "Goblin 2", "Goblin 3", "Wolf 1", "Wolf 2"]
    assert [t["hp"] for t in made] == [7, 7, 7, 11, 11] and all("roll" not in t for t in made)
    toks = {t["id"]: t for t in view(client, table, "dm")["tokens"]}
    spots = {(toks[t["id"]]["x"], toks[t["id"]]["y"]) for t in made}
    assert len(spots) == 5 and all(abs(x - 4) <= 2 and abs(y - 4) <= 2 for x, y in spots)
    assert all(toks[t["id"]]["kind"] == "monster" and toks[t["id"]]["hp_max"] == t["hp"] for t in made)


def test_t631_rolled_hit_points_are_shown_to_the_gm_alone(table, client, face):
    put_encounter(client, table)
    face(3)
    made = spawn(client, table, hp="rolled").json()["tokens"]
    assert [t["hp"] for t in made] == [6, 6, 6, 8, 8]                       # 2d6 at 3s; 2d8+2 at 3s
    assert made[0]["roll"].startswith("2d6")
    gm = notes(client, table, "dm")
    assert any(x.startswith("Goblin 1: HP 6 (2d6") for x in gm) and any(x.startswith("Wolf 2: HP 8 (2d8 [3, 3] + 2 = 8") for x in gm)
    for role in ("player", "spectator"):
        assert not any("HP" in x for x in notes(client, table, role))
        mine = [t for t in view(client, table, role)["tokens"] if t["name"].startswith(("Goblin", "Wolf"))]
        assert len(mine) == 5 and all(not {"hp", "hp_max", "monster"} & set(t) for t in mine)


def test_t631_a_hidden_spawn_reaches_no_player(table, client):
    put_encounter(client, table)
    assert spawn(client, table, hidden=True).status_code == 200
    for role in ("player", "spectator"):
        assert not [t for t in view(client, table, role)["tokens"] if t["name"].startswith(("Goblin", "Wolf"))]
        assert entries(client, table, role)["entries"] == []


def test_t631_numbering_skips_names_on_the_scene(table, client):
    add(client, table, kind="monster", monster="goblin", x=0, y=0)               # "Goblin"
    put_encounter(client, table, monsters=(("goblin", 2),))
    assert [t["name"] for t in spawn(client, table).json()["tokens"]] == ["Goblin 2", "Goblin 3"]


def test_t631_spawned_monsters_join_the_initiative_and_share_a_roll_per_kind(table, client, face):
    put_encounter(client, table)
    made = spawn(client, table, group=True).json()["tokens"]
    tr = entries(client, table)
    assert len(tr["entries"]) == 5 and {e["token"] for e in tr["entries"]} == {t["id"] for t in made}
    face(9)
    before = len(rolls(client, table, "dm"))
    assert ini(client, table, "dm", "roll", {"who": "monsters"}).status_code == 200
    got = rolls(client, table, "dm")[before:]
    assert [p["payload"]["label"] for p in got] == ["Goblin 1 and 2 more: initiative", "Wolf 1 and 1 more: initiative"]
    order = [e["name"] for e in entries(client, table)["entries"]]
    kinds = [n.split()[0] for n in order]
    assert kinds in (["Goblin"] * 3 + ["Wolf"] * 2, ["Wolf"] * 2 + ["Goblin"] * 3)
    assert len({e["init"] for e in entries(client, table)["entries"] if e["name"].startswith("Goblin")}) == 1


def test_t631_without_grouping_each_rolls_alone(table, client, face):
    put_encounter(client, table, monsters=(("goblin", 2),))
    spawn(client, table)
    before = len(rolls(client, table, "dm"))
    ini(client, table, "dm", "roll", {"who": "monsters"})
    assert len(rolls(client, table, "dm")[before:]) == 2


def test_t631_spawn_without_initiative(table, client):
    put_encounter(client, table)
    assert spawn(client, table, initiative=False).status_code == 200
    assert entries(client, table)["entries"] == []


def test_t631_spawning_is_refused_when_it_should_be(table, client, campaigns_root):
    put_encounter(client, table)
    assert spawn(client, table, role="player").status_code == 403
    assert spawn(client, table, encounter="nowhere").status_code == 404
    assert spawn(client, table, encounter="../x").status_code in (400, 404, 422)
    assert spawn(client, table, x=99, y=1).status_code == 422
    assert spawn(client, table, hp="max").status_code == 422
    r = client.post(f"{table['base']}/scenes/99999/spawn", json={"encounter": "ambush", "x": 1, "y": 1},
                    headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 404
    put_encounter(client, table, slug="horde", monsters=(("goblin", 61),))
    r = spawn(client, table, encounter="horde")
    assert r.status_code == 422 and "60" in r.json()["detail"]
    # a monster the encounter names that no longer exists (a pack taken away): the file is edited by hand
    p = campaigns_root / "vale" / "encounters" / "lost.yaml"
    p.write_text(yaml.safe_dump({"name": "Lost", "monsters": [{"slug": "fixture-gone", "count": 1}]}), encoding="utf-8", newline="\n")
    r = spawn(client, table, encounter="lost")
    assert r.status_code == 422 and "fixture-gone" in r.json()["detail"]


def test_t631_a_surprised_side_skips_its_first_turn(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    put_encounter(client, table, monsters=(("goblin", 2),))
    made = spawn(client, table).json()["tokens"]
    tr = ini(client, table, "dm", "add", {"tokens": [pc["id"]]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    for tid, n in ((made[0]["id"], 20), (made[1]["id"], 15), (pc["id"], 10)):
        ini(client, table, "dm", "set", {"entry": ids[tid], "init": n})
    assert ini(client, table, "dm", "surprise", {"side": "monsters", "on": True}).status_code == 200
    tr = entries(client, table)
    assert [e.get("surprised", False) for e in tr["entries"]] == [True, True, False]
    assert ini(client, table, "player", "surprise", {"side": "monsters", "on": True}).status_code == 403
    tr = ini(client, table, "dm", "start").json()
    assert tr["current"] == ids[pc["id"]] and tr["round"] == 1
    gm = notes(client, table, "dm")
    assert "Goblin 1 is surprised and loses the first turn" in gm and "Goblin 2 is surprised and loses the first turn" in gm
    tr = ini(client, table, "dm", "next").json()
    assert (tr["round"], tr["current"]) == (2, ids[made[0]["id"]])
    assert ini(client, table, "dm", "surprise", {"side": "party", "on": True}).status_code == 409   # combat runs


def test_t631_a_surprised_party_is_told(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    gob = add(client, table, kind="monster", monster="goblin", x=5, y=5).json()
    tr = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"]]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    ini(client, table, "dm", "set", {"entry": ids[pc["id"]], "init": 20})
    ini(client, table, "dm", "set", {"entry": ids[gob["id"]], "init": 5})
    ini(client, table, "dm", "surprise", {"side": "party", "on": True})
    assert [e.get("surprised", False) for e in entries(client, table)["entries"]] == [True, False]
    # the mark is the GM's until the lost turn is announced (review N3; was [True, False] for the player)
    assert [e.get("surprised", False) for e in entries(client, table, "player")["entries"]] == [False, False]
    ini(client, table, "dm", "surprise", {"side": "party", "on": False})
    assert [e.get("surprised", False) for e in entries(client, table)["entries"]] == [False, False]
    ini(client, table, "dm", "surprise", {"side": "party", "on": True})
    tr = ini(client, table, "dm", "start").json()
    assert tr["current"] == ids[gob["id"]]
    assert "Aria is surprised and loses the first turn" in notes(client, table, "player")


def test_t629_cover_adds_to_a_dex_save(table, client, fight, face):
    face(10)                                         # the goblin's Dex save: 10 + 2 = 12, + 2 for half cover
    sv = ask(client, table, tokens=[fight["gob"]["id"], fight["far"]["id"], fight["pc"]["id"]], ability="dex", dc=14,
             cover={str(fight["gob"]["id"]): "half", str(fight["far"]["id"]): "three-quarters",
                    str(fight["pc"]["id"]): "half"}).json()
    assert entry(sv, fight["gob"]["id"])["success"] is True and entry(sv, fight["gob"]["id"])["cover"] == "half"
    assert entry(sv, fight["far"]["id"])["roll"]["total"] == 17
    mine = entry(next(x for x in view(client, table, "player")["saves"] if x["id"] == sv["id"]), fight["pc"]["id"])
    assert mine["cover"] == "half"
    r = client.post(f"{table['base']}/saves/{sv['id']}/roll", json={"token": fight["pc"]["id"]},
                    headers=auth(table["tokens"]["player"]))
    assert entry(r.json(), fight["pc"]["id"])["roll"]["total"] == 10 + 2 + 2                     # Dex +2, cover +2
    bad = ask(client, table, tokens=[fight["gob"]["id"]], ability="wis", cover={str(fight["gob"]["id"]): "half"})
    assert bad.status_code == 422 and "Dex" in bad.json()["detail"]
    bad = ask(client, table, tokens=[fight["gob"]["id"]], cover={str(fight["far"]["id"]): "half"})
    assert bad.status_code == 422
    bad = ask(client, table, tokens=[fight["gob"]["id"]], cover={str(fight["gob"]["id"]): "total"})
    assert bad.status_code == 422
