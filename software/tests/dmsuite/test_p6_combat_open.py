"""Phase 6.8 (T6.45-T6.48): lair actions on initiative 20, recharge and uses spent from the attack button,
surprise rolled from Stealth against passive Perception, and undoing damage or healing.

Monster content here is SRD 5.1 (CC BY 4.0) only. Lair actions and per-day attacks come from invented
fixture pack monsters, since SRD 5.1 has no lair actions; characters are invented fixtures."""
import json
import random

import pytest
import yaml

from dmsuite.rules5e import dice, monsters as MO
from dmsuite.table.initiative import Tracker, surprised_by

from tests.dmsuite.conftest import auth, register
from tests.dmsuite.test_attacks import d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_saves import face  # noqa: F401  (fixture)
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


# --- helpers ------------------------------------------------------------------------------------------
def h(tb, role):
    return auth(tb["tokens"][role])


def events(client, tb, role):
    return client.get(f"{tb['base']}/events", headers=h(tb, role)).json()


def notes(client, tb, role):
    return [e["payload"]["text"] for e in events(client, tb, role) if e["type"] == "note"]


def socket_events(client, tb, role):
    """What a viewer's socket is sent on joining: the welcome page and every backlog page."""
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


def seen_by(client, tb, role) -> str:
    """Everything a viewer can read: REST /events, the socket backlog and /table, as one string."""
    return json.dumps([events(client, tb, role), socket_events(client, tb, role), view(client, tb, role)])


def entries(client, tb, role="dm"):
    return view(client, tb, role)["initiative"]["entries"]


def tok(client, tb, tid, role="dm"):
    return next((t for t in view(client, tb, role)["tokens"] if t["id"] == tid), None)


def mop(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/monster", json=body, headers=h(tb, role))


def hurt(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/damage", json=body, headers=h(tb, role))


def undo(client, tb, tid, role="dm", **body):
    return client.post(f"{tb['base']}/tokens/{tid}/hp-undo", json=body, headers=h(tb, role))


def history(client, tb, tid, role="dm"):
    return client.get(f"{tb['base']}/tokens/{tid}/hp-history", headers=h(tb, role))


def ws_roll(client, tb, card, expr="d20+4", label="Goblin: Scimitar attack", role="dm"):
    ws, sock, _ = connect(client, tb["tokens"][role], tb["cid"])
    try:
        return send(sock, {"type": "roll", "expr": expr, "label": label, "cid": "c", "card": card})
    finally:
        ws.__exit__(None, None, None)


BEAST = {"name": "Fixture Lair Beast", "size": "Large", "armor_class": 14, "hit_points": 30, "dexterity": 14,
         "wisdom": 12, "lair_actions": [{"name": "Rumble", "desc": "The ground shakes."},
                                        {"name": "Fog", "desc": "Mist fills the cave."}],
         "actions": [{"name": "Spit (2/Day)", "desc": "Ranged spit.", "attack_bonus": 5,
                      "damage": [{"damage_dice": "2d6", "damage_type": {"index": "acid"}}]},
                     {"name": "Bite", "desc": "Melee bite.", "attack_bonus": 5,
                      "damage": [{"damage_dice": "1d8", "damage_type": {"index": "piercing"}}]}]}
HERMIT = {"name": "Fixture Hermit Crab", "size": "Medium", "armor_class": 12, "hit_points": 10, "dexterity": 8,
          "lair_actions": "On initiative 20 the shell hums."}


@pytest.fixture
def pack(campaigns_root):
    packs = campaigns_root / "vale" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture.yaml").write_text(yaml.safe_dump({"pack": "fixture", "audience": "all", "entries": [
        {"kind": "monster", "slug": "fixture-lair-beast", "name": BEAST["name"], "data": BEAST},
        {"kind": "monster", "slug": "fixture-hermit-crab", "name": HERMIT["name"], "data": HERMIT}]}), encoding="utf-8", newline="\n")


@pytest.fixture
def lair(table, client, pack):
    """Aria (the player's fighter), a goblin and a lair beast, in the initiative: Aria 20, beast 12, goblin 5."""
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    gob = add(client, table, kind="monster", monster="goblin", x=2, y=1).json()
    beast = add(client, table, kind="monster", monster="fixture-lair-beast", x=5, y=5).json()
    tr = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"], beast["id"]]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"] if e.get("token")}
    for tid, n in ((pc["id"], 20), (beast["id"], 12), (gob["id"], 5)):
        assert ini(client, table, "dm", "set", {"entry": ids[tid], "init": n}).status_code == 200
    lair_id = next(e["id"] for e in tr["entries"] if e.get("lair") == beast["id"])
    return {"pc": pc, "gob": gob, "beast": beast, "ids": ids, "lair": lair_id, "char": ch}


# === T6.45: lair actions on initiative 20 ================================================================
def test_tracker_a_lair_entry_loses_ties_at_20():
    tr = Tracker(None)
    lair = tr.add({"name": "Lair", "lair": 9, "init": 20, "dex": 0, "tie": 0.99})
    a = tr.add({"name": "A", "init": 20, "dex": -1, "tie": 0.1})
    b = tr.add({"name": "B", "init": 21, "dex": 0})
    c = tr.add({"name": "C", "init": 19, "dex": 5})
    assert [e["name"] for e in tr.order()] == ["B", "A", "Lair", "C"]
    assert lair["id"] and a["id"] and b["id"] and c["id"]


def test_tracker_a_combatant_delaying_past_the_lair_stays_after_it():
    tr = Tracker(None)
    a = tr.add({"name": "A", "init": 20, "dex": 3})
    tr.add({"name": "Lair", "lair": 9, "init": 20, "dex": 0})
    tr.add({"name": "C", "init": 12})
    tr.start()
    tr.delay(a["id"])
    assert [e["name"] for e in tr.order()] == ["Lair", "A", "C"]


def test_lair_use_rules():
    f = MO.features(BEAST)
    st = MO.use_lair({}, f, 1, 1)
    assert st["lair"] == {"n": 1, "round": 1}
    with pytest.raises(MO.Refused, match="this round"):
        MO.use_lair(st, f, 2, 1)
    with pytest.raises(MO.Refused, match="two rounds running"):
        MO.use_lair(st, f, 1, 2)
    assert MO.use_lair(st, f, 2, 2)["lair"] == {"n": 2, "round": 2}
    assert MO.use_lair(st, f, 1, 3)["lair"] == {"n": 1, "round": 3}          # a round between is enough
    with pytest.raises(MO.Unknown):
        MO.use_lair({}, f, 3, 1)
    one = MO.features(HERMIT)                    # one block of text: nothing to tell apart, so no refusal
    assert MO.use_lair(MO.use_lair({}, one, 1, 1), one, 1, 2)["lair"]["round"] == 2
    assert "lair" not in MO.end_of_combat(st) and "lair" not in MO.reset(st) and "lair" not in MO.long_rest(st)


def test_t645_a_lair_creature_gets_one_lair_entry_at_20_that_loses_ties(table, client, lair):
    got = entries(client, table)
    lairs = [e for e in got if e.get("lair")]
    assert len(lairs) == 1 and lairs[0]["init"] == 20 and lairs[0]["name"] == "Lair (Fixture Lair Beast)"
    assert lairs[0]["lair"] == lair["beast"]["id"] and lairs[0].get("token") is None
    assert [e["name"] for e in got] == ["Aria", "Lair (Fixture Lair Beast)", "Fixture Lair Beast", "Goblin"]
    # a second beast of the same kind, and adding the first again, add no second lair
    two = add(client, table, kind="monster", monster="fixture-lair-beast", x=7, y=5).json()
    ini(client, table, "dm", "add", {"tokens": [two["id"], lair["beast"]["id"]]})
    assert sum(1 for e in entries(client, table) if e.get("lair")) == 1
    # a goblin at 20 still goes before the lair
    ini(client, table, "dm", "set", {"entry": lair["ids"][lair["gob"]["id"]], "init": 20})
    names = [e["name"] for e in entries(client, table)]
    assert names.index("Goblin") < names.index("Lair (Fixture Lair Beast)")


def test_t645_spawning_a_lair_creature_adds_its_lair(table, client, pack):
    r = client.put(f"{table['base']}/encounters/den?create=true", headers=h(table, "dm"),
                   json={"name": "Den", "monsters": [{"slug": "fixture-lair-beast", "count": 2}]})
    assert r.status_code == 200, r.text
    r = client.post(f"{table['base']}/scenes/{table['sid']}/spawn", json={"encounter": "den", "x": 4, "y": 4},
                    headers=h(table, "dm"))
    assert r.status_code == 200, r.text
    got = entries(client, table)
    assert [e["name"] for e in got if e.get("lair")] == ["Lair (Fixture Lair Beast 1)"]
    assert len(got) == 3


def test_t645_players_see_a_row_named_lair_and_nothing_of_its_creature(table, client, lair):
    for role in ("player", "spectator"):
        rows = entries(client, table, role)
        row = next(e for e in rows if e["name"] == "Lair")
        assert row["init"] == 20 and "lair" not in row and "Fixture" not in json.dumps(row)
    client.patch(f"{table['base']}/tokens/{lair['beast']['id']}", json={"hidden": True}, headers=h(table, "dm"))
    assert all(e["name"] != "Lair" for e in entries(client, table, "player"))     # hidden with its creature


def test_t645_on_the_lairs_turn_the_gm_is_reminded_and_uses_one(table, client, lair):
    beast = lair["beast"]["id"]
    r = mop(client, table, beast, op="use", action="lair:1")
    assert r.status_code == 409 and "initiative 20" in r.json()["detail"]             # combat hasn't started
    ini(client, table, "dm", "start")
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 409    # Aria's turn
    tr = ini(client, table, "dm", "next").json()
    assert tr["current"] == lair["lair"]
    gm = notes(client, table, "dm")
    assert any("Lair (Fixture Lair Beast)" in n and "Rumble" in n and "two rounds running" in n for n in gm)
    assert mop(client, table, beast, op="use", action="lair:9").status_code == 422
    r = mop(client, table, beast, op="use", action="lair:1")
    assert r.status_code == 200, r.text
    assert r.json()["state"]["lair"] == {"n": 1, "round": 1}
    assert mop(client, table, beast, op="use", action="lair:2").status_code == 409    # one a round
    assert any("Lair (Fixture Lair Beast): Rumble" in n for n in notes(client, table, "dm"))
    # round 2: Rumble was used last round
    for _ in range(4):
        tr = ini(client, table, "dm", "next").json()
    assert tr["current"] == lair["lair"] and tr["round"] == 2
    assert any("last round: Rumble" in n for n in notes(client, table, "dm"))
    r = mop(client, table, beast, op="use", action="lair:1")
    assert r.status_code == 409 and "two rounds running" in r.json()["detail"]
    assert mop(client, table, beast, op="use", action="lair:2").status_code == 200
    assert mop(client, table, beast, op="use", action="lair:1", role="player").status_code == 403
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "Rumble" not in seen and "Mist" not in seen and "Lair (" not in seen
        assert "two rounds running" not in seen and "lair actions" not in seen


def test_t645_the_gm_adds_a_lair_by_hand(table, client, lair):
    r = ini(client, table, "dm", "add", {"lair": [lair["gob"]["id"]]})
    assert r.status_code == 200, r.text
    got = [e for e in r.json()["entries"] if e.get("lair") == lair["gob"]["id"]]
    assert len(got) == 1 and got[0]["name"] == "Lair (Goblin)" and got[0]["init"] == 20
    assert ini(client, table, "dm", "add", {"lair": [lair["gob"]["id"]]}).json()["entries"] == r.json()["entries"]
    assert ini(client, table, "dm", "add", {"lair": [lair["pc"]["id"]]}).status_code == 422
    assert ini(client, table, "dm", "add", {"lair": [99999]}).status_code == 404
    assert ini(client, table, "player", "add", {"lair": [lair["gob"]["id"]]}).status_code == 403
    # a goblin has no lair actions: on its turn the GM gets the reminder without a list
    assert mop(client, table, lair["gob"]["id"], op="use", action="lair:1").status_code in (409, 422)


def test_t645_a_lair_leaves_with_its_creature(table, client, lair):
    ini(client, table, "dm", "start")
    hurt(client, table, lair["beast"]["id"], amount=100)
    ini(client, table, "dm", "next")
    got = entries(client, table)
    assert not any(e.get("lair") for e in got) and all(e["name"] != "Fixture Lair Beast" for e in got)
    assert any("Lair (Fixture Lair Beast) leaves the initiative" in n for n in notes(client, table, "dm"))


def test_t645_removing_the_creature_removes_its_lair(table, client, lair):
    client.delete(f"{table['base']}/tokens/{lair['beast']['id']}", headers=h(table, "dm"))
    assert not any(e.get("lair") for e in entries(client, table))


def test_t645_lair_state_never_reaches_players(table, client, lair):
    ini(client, table, "dm", "start")
    ini(client, table, "dm", "next")
    mop(client, table, lair["beast"]["id"], op="use", action="lair:2")
    assert tok(client, table, lair["beast"]["id"])["monster_state"]["lair"]["n"] == 2
    assert "monster_state" not in json.dumps(view(client, table, "player")["tokens"])


# === T6.46: recharge and uses spent from the attack button ==============================================
@pytest.fixture
def dragon(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    d = add(client, table, kind="monster", monster="adult-red-dragon", x=3, y=1).json()
    return {"pc": pc, "dragon": d}


def test_t646_an_attack_names_its_action_and_spends_a_recharge(table, client, dragon, d20):
    d, pc = dragon["dragon"]["id"], dragon["pc"]["id"]
    # Fire Breath has no attack roll in the data; a pack's recharge attack is the case the button meets, so the
    # check is the server's: any action with a recharge, named on a card, is spent
    out = ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "Fire Breath"}, expr="d20+14")
    assert out["type"] == "ack", out
    assert tok(client, table, d)["monster_state"]["spent"] == ["Fire Breath"]
    out = ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "Fire Breath"}, expr="d20+14")
    assert out["type"] == "error" and "Fire Breath is spent" in out["message"]
    assert len(rolls(client, table, "dm")) == 1                     # the refused one isn't rolled
    for role in ("player", "spectator"):
        assert '"action"' not in json.dumps(rolls(client, table, role))


def test_t646_a_plain_attack_changes_nothing_and_a_counted_one_uses_one(table, client, pack, d20):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()["id"]
    b = add(client, table, kind="monster", monster="fixture-lair-beast", x=3, y=1).json()["id"]
    assert ws_roll(client, table, {"kind": "attack", "target": pc, "by": b, "action": "Bite"})["type"] == "ack"
    assert not tok(client, table, b)["monster_state"]
    for _ in range(2):
        assert ws_roll(client, table, {"kind": "attack", "target": pc, "by": b, "action": "Spit (2/Day)"})["type"] == "ack"
    assert tok(client, table, b)["monster_state"]["used"] == {"Spit (2/Day)": 2}
    out = ws_roll(client, table, {"kind": "attack", "target": pc, "by": b, "action": "Spit (2/Day)"})
    assert out["type"] == "error" and "no uses left" in out["message"]


def test_t646_an_action_is_checked(table, client, dragon, d20):
    d, pc = dragon["dragon"]["id"], dragon["pc"]["id"]
    out = ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "Nope"})
    assert out["type"] == "error" and "no Nope" in out["message"]
    assert ws_roll(client, table, {"kind": "attack", "target": pc, "action": "Bite"})["type"] == "error"   # no by
    assert ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": 7})["type"] == "error"
    assert ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "x" * 200})["type"] == "error"
    assert ws_roll(client, table, {"kind": "check", "by": d, "action": "Bite"})["type"] == "error"
    assert ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "Bite"},
                   role="player")["type"] == "error"


def test_t646_the_recharge_roll_reaches_the_gm_only_on_every_channel(table, client, dragon, face):
    d, pc = dragon["dragon"]["id"], dragon["pc"]["id"]
    ws_roll(client, table, {"kind": "attack", "target": pc, "by": d, "action": "Fire Breath"}, expr="d20+14")
    tr = ini(client, table, "dm", "add", {"tokens": [pc, d]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    ini(client, table, "dm", "set", {"entry": ids[pc], "init": 20})
    ini(client, table, "dm", "set", {"entry": ids[d], "init": 10})
    face(6)
    ini(client, table, "dm", "start")
    ini(client, table, "dm", "next")
    assert any("Fire Breath: recharge roll 6, recharged" in n for n in notes(client, table, "dm"))
    assert "spent" not in tok(client, table, d)["monster_state"]
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "recharge" not in seen and "Fire Breath" not in seen


def test_t646_the_token_panels_view_of_recharge(table, client, dragon):
    """The panel reads the block's features: which actions recharge, and on what."""
    r = client.get(f"{table['base']}/tokens/{dragon['dragon']['id']}/monster", headers=h(table, "dm"))
    f = r.json()["features"]["actions"]
    assert f["Fire Breath"]["recharge"] == 5


# === T6.47: surprise from Stealth ========================================================================
def test_surprise_individual_and_group():
    sneaks = [("a", 16), ("b", 7)]
    assert surprised_by(sneaks, [("x", 13), ("y", 6), ("z", 16)], group=False) == {"y"}
    # a group hides from an observer when at least half its rolls reach that observer's passive Perception
    assert surprised_by(sneaks, [("x", 13), ("y", 6), ("z", 17)], group=True) == {"x", "y"}
    assert surprised_by([("a", 16), ("b", 7), ("c", 5)], [("x", 13)], group=True) == set()
    assert surprised_by([("a", 13)], [("x", 13)], group=False) == {"x"}           # meeting it is enough
    assert surprised_by([], [("x", 13)], group=False) == set()


def test_monster_stealth_and_passive_perception():
    gob = {"dexterity": 14, "wisdom": 8, "senses": {"passive_perception": 9},
           "proficiencies": [{"value": 6, "proficiency": {"name": "Skill: Stealth"}}]}
    assert MO.stealth(gob) == 6 and MO.passive_perception(gob) == 9
    plain = {"dexterity": 8, "wisdom": 14}
    assert MO.stealth(plain) == -1 and MO.passive_perception(plain) == 12
    seer = {"wisdom": 10, "proficiencies": [{"value": 5, "proficiency": {"name": "Skill: Perception"}}]}
    assert MO.passive_perception(seer) == 15
    assert MO.stealth({}) == 0 and MO.passive_perception({}) == 10


class Seq(random.Random):
    """Dice that show the faces given, in order, then 10s."""
    def __init__(self, faces):
        super().__init__(0)
        self.faces = faces

    def randint(self, a, b):
        return min(self.faces.pop(0) if self.faces else 10, b)


@pytest.fixture
def faces(monkeypatch):
    q: list[int] = []
    real = dice.roll
    monkeypatch.setattr("dmsuite.server.routes.table.roll_dice", lambda e, rng=None: real(e, Seq(q)))
    return lambda *fs: q.extend(fs)


SEER = {**FIGHTER, "name": "Bram", "abilities": {**FIGHTER["abilities"], "wis": 20}, "armor": None, "shield": False}


@pytest.fixture
def ambush(table, client):
    """Aria (chain mail, passive Perception 13) and Bram (passive Perception 17), the player's, against two
    goblins (Stealth +6, passive Perception 9), all in the initiative."""
    t = table["tokens"]
    aria = create(client, t, table["cid"], FIGHTER)
    bram = create(client, t, table["cid"], SEER)
    a = add(client, table, kind="pc", character=aria["id"], x=1, y=1).json()
    b = add(client, table, kind="pc", character=bram["id"], x=1, y=2).json()
    g1 = add(client, table, kind="monster", monster="goblin", x=6, y=6).json()
    g2 = add(client, table, kind="monster", monster="goblin", x=7, y=6).json()
    tr = ini(client, table, "dm", "add", {"tokens": [a["id"], b["id"], g1["id"], g2["id"]]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    for tid, n in ((g1["id"], 18), (a["id"], 15), (b["id"], 12), (g2["id"], 3)):
        ini(client, table, "dm", "set", {"entry": ids[tid], "init": n})
    return {"a": a, "b": b, "g1": g1, "g2": g2, "ids": ids}


def surprised(client, tb):
    return {e["name"] for e in entries(client, tb) if e.get("surprised")}


def test_t647_goblins_sneak_and_the_fighter_who_misses_them_is_surprised(table, client, ambush, faces):
    faces(10, 10)                                   # each goblin 16: beats Aria's 13, not Bram's 17
    r = ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    assert r.status_code == 200, r.text
    assert surprised(client, table) == {"Aria"}                        # the first goblin holds the turn at 18
    gm = notes(client, table, "dm")
    line = next(n for n in gm if n.startswith("Surprise"))
    assert "Goblin Stealth 16" in line and "Goblin 2 Stealth 16" in line
    assert "Aria (passive Perception 13): surprised" in line and "Bram (passive Perception 17): notices" in line
    assert "Aria is caught by surprise" in notes(client, table, "player")
    # Goblin 1 acted at 18; Aria's turn is lost, so the turn goes to Bram
    tr = ini(client, table, "dm", "next").json()
    assert tr["current"] == ambush["ids"][ambush["b"]["id"]]
    assert "Aria is surprised and loses the first turn" in notes(client, table, "player")


def test_t647_a_group_check_hides_when_half_the_rolls_do(table, client, ambush, faces):
    faces(10, 1)                                    # 16 and 7: one of two reaches Aria's 13, none Bram's 17
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "group"})
    assert surprised(client, table) == {"Aria"}
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "group check" in gm and "Aria (passive Perception 13): surprised" in gm
    assert "Bram (passive Perception 17): notices" in gm


def test_t647_the_same_rolls_as_individuals_leave_no_one_surprised(table, client, ambush, faces):
    faces(10, 1)
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Aria (passive Perception 13): notices" in gm and "Bram (passive Perception 17): notices" in gm
    assert not any("caught by surprise" in n for n in notes(client, table, "player"))


def test_t647_the_party_sneaks_with_their_armour_and_players_learn_nothing_of_the_goblins(table, client, ambush, faces):
    faces(10, 10, 10)          # Aria in chain mail rolls with disadvantage: 10, 10, +2 = 12; Bram 10 + 2 = 12
    r = ini(client, table, "dm", "start", {"sneak": "party", "check": "individual"})
    assert r.status_code == 200, r.text
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Aria Stealth 12 (disadvantage)" in gm and "Bram Stealth 12" in gm
    assert "Goblin (passive Perception 9): surprised" in gm
    assert "Goblin 2 (passive Perception 9): surprised" in gm
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "passive Perception" not in seen and "Stealth" not in seen and "caught by surprise" not in seen
        assert "Goblin 2 is surprised" not in seen and '"surprised"' not in seen


def test_t647_rolled_surprise_replaces_the_toggles(table, client, ambush, faces):
    ini(client, table, "dm", "surprise", {"side": "party", "on": True})
    ini(client, table, "dm", "surprise", {"side": "monsters", "on": True})
    faces(1, 1)                                     # the goblins roll 7: everyone notices them
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    tr = view(client, table, "dm")["initiative"]
    assert tr["current"] == ambush["ids"][ambush["g1"]["id"]]        # the goblins weren't surprised either
    assert not any(n.endswith("loses the first turn") for n in notes(client, table, "dm"))


def test_t647_refusals(table, client, ambush):
    assert ini(client, table, "player", "start", {"sneak": "monsters"}).status_code == 403
    assert ini(client, table, "dm", "start", {"sneak": "everyone"}).status_code == 422
    assert ini(client, table, "dm", "start", {"sneak": "party", "check": "loud"}).status_code == 422
    for tid in (ambush["g1"]["id"], ambush["g2"]["id"]):
        ini(client, table, "dm", "remove", {"entry": ambush["ids"][tid]})
    r = ini(client, table, "dm", "start", {"sneak": "party"})
    assert r.status_code == 422 and "no one" in r.json()["detail"]
    assert not view(client, table, "dm")["initiative"]["active"]
    assert ini(client, table, "dm", "start").status_code == 200      # a plain start still works


def test_t647_a_pack_monster_without_stealth_uses_its_dex(table, client, pack, faces):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    a = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    crab = add(client, table, kind="monster", monster="fixture-hermit-crab", x=5, y=5).json()
    tr = ini(client, table, "dm", "add", {"tokens": [a["id"], crab["id"]]}).json()
    for e in tr["entries"]:
        ini(client, table, "dm", "set", {"entry": e["id"], "init": 20 if e.get("lair") else 10})
    faces(10)
    ini(client, table, "dm", "start", {"sneak": "monsters"})
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Fixture Hermit Crab Stealth 9" in gm and "Aria (passive Perception 13): notices" in gm


# === T6.48: undo damage and healing ======================================================================
@pytest.fixture
def party(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    gob = add(client, table, kind="monster", monster="goblin", x=2, y=1).json()
    return {"pc": pc, "gob": gob, "char": ch}


def test_t648_the_gm_undoes_damage_to_a_monster(table, client, party):
    g = party["gob"]["id"]
    assert hurt(client, table, g, amount=3).status_code == 200
    hs = history(client, table, g).json()
    assert len(hs["changes"]) == 1 and hs["changes"][0]["amount"] == 3 and hs["changes"][0]["undoable"] is True
    r = undo(client, table, g)
    assert r.status_code == 200, r.text
    assert r.json()["hp"] == 7 and tok(client, table, g)["hp"] == 7
    assert history(client, table, g).json()["changes"] == []
    assert undo(client, table, g).status_code == 409                    # nothing left to undo
    assert any("undid" in n and "Goblin" in n for n in notes(client, table, "dm"))
    for role in ("player", "spectator"):
        assert "undid" not in json.dumps(notes(client, table, role))


def test_t648_undoing_a_kill_and_a_knock_out(table, client, party):
    g = party["gob"]["id"]
    hurt(client, table, g, amount=50)
    assert tok(client, table, g)["fallen"] == "dead"
    undo(client, table, g)
    t = tok(client, table, g)
    assert t["hp"] == 7 and "fallen" not in t
    hurt(client, table, g, amount=50, ko=True)
    assert "unconscious" in tok(client, table, g)["conditions"]
    undo(client, table, g)
    t = tok(client, table, g)
    assert t["hp"] == 7 and t["conditions"] == [] and "fallen" not in t


def test_t648_a_player_undoes_their_own_pc_falling_and_healing(table, client, party):
    p = party["pc"]["id"]
    full = tok(client, table, p)["hp"]
    assert hurt(client, table, p, role="player", amount=full).status_code == 200
    t = tok(client, table, p)
    assert t["hp"] == 0 and "unconscious" in t["conditions"]
    r = undo(client, table, p, role="player")
    assert r.status_code == 200, r.text
    t = tok(client, table, p)
    assert t["hp"] == full and "unconscious" not in t["conditions"] and t["death"]["failure"] == 0
    # at 0 with failures, a heal clears them; undoing the heal puts them back
    hurt(client, table, p, role="player", amount=full)
    hurt(client, table, p, amount=1)                                         # a death save failure
    assert tok(client, table, p)["death"]["failure"] == 1
    hurt(client, table, p, role="player", amount=-5)
    assert tok(client, table, p)["hp"] == 5
    assert undo(client, table, p, role="player").status_code == 200
    t = tok(client, table, p)
    assert t["hp"] == 0 and t["death"]["failure"] == 1 and "unconscious" in t["conditions"]


def test_t648_temp_hp_come_back(table, client, party):
    p = party["pc"]["id"]
    c = client.get(f"{table['base']}/characters/{party['char']['id']}", headers=h(table, "player")).json()
    sheet = {**c["sheet"], "hp": {**c["sheet"]["hp"], "temp": 5}}
    client.put(f"{table['base']}/characters/{party['char']['id']}", json={"version": c["version"], "sheet": sheet},
               headers=h(table, "player"))
    before = tok(client, table, p)["hp"]
    hurt(client, table, p, amount=8)
    assert tok(client, table, p)["temp_hp"] == 0 and tok(client, table, p)["hp"] == before - 3
    undo(client, table, p)
    t = tok(client, table, p)
    assert t["temp_hp"] == 5 and t["hp"] == before


def test_t648_concentration_and_its_save(table, client, party):
    p = party["pc"]["id"]
    client.post(f"{table['base']}/tokens/{p}/concentration", json={"spell": "Bless"}, headers=h(table, "player"))
    hurt(client, table, p, amount=4)
    saves = view(client, table, "dm")["saves"]
    assert any((s.get("link") or {}).get("concentration") == p for s in saves)
    undo(client, table, p)
    assert not any((s.get("link") or {}).get("concentration") == p for s in view(client, table, "dm")["saves"])
    assert tok(client, table, p)["concentration"] == "Bless"
    hurt(client, table, p, amount=500)                    # 0 HP ends it (and kills: massive damage)
    t = tok(client, table, p)
    assert t["concentration"] is None and t["death"]["dead"] is True
    undo(client, table, p)
    t = tok(client, table, p)
    assert t["concentration"] == "Bless" and t["death"]["dead"] is False and t["hp"] > 0


def test_t648_a_card_applied_can_be_undone_and_applied_again(table, client, party, d20):
    g = party["gob"]["id"]
    assert ws_roll(client, table, {"kind": "damage", "target": g}, expr="1d4+1", label="Longsword damage",
                   role="player")["type"] == "ack"
    seq = rolls(client, table, "dm")[-1]["seq"]
    assert hurt(client, table, g, card=seq).status_code == 200
    assert hurt(client, table, g, card=seq).status_code == 409
    assert undo(client, table, g).status_code == 200
    assert tok(client, table, g)["hp"] == 7
    undone = [e for e in events(client, table, "player") if e["type"] == "damage.undone"]
    assert len(undone) == 1 and set(undone[0]["payload"]) == {"card_id"}
    assert hurt(client, table, g, card=seq).status_code == 200
    assert tok(client, table, g)["hp"] < 7


def test_t648_refusals(table, client, party):
    p, g = party["pc"]["id"], party["gob"]["id"]
    hurt(client, table, g, amount=2)
    client.patch(f"{table['base']}/tokens/{g}", json={"conditions": ["prone"]}, headers=h(table, "dm"))
    r = undo(client, table, g)
    assert r.status_code == 409 and "changed since" in r.json()["detail"]
    assert history(client, table, g).json()["changes"][0]["undoable"] is False
    # a player can't touch a monster's history, nor undo the GM's damage to their own PC
    assert history(client, table, g, role="player").status_code == 403
    assert undo(client, table, g, role="player").status_code == 403
    hurt(client, table, p, amount=2)
    assert undo(client, table, p, role="player").status_code == 403
    assert history(client, table, p, role="player").json()["changes"] == []
    assert undo(client, table, p, role="spectator").status_code == 403
    # an id that isn't the last change
    hurt(client, table, p, amount=1)
    first = history(client, table, p).json()["changes"][-1]["id"]
    r = undo(client, table, p, id=first)
    assert r.status_code == 409 and "last" in r.json()["detail"]
    assert undo(client, table, 99999).status_code == 404


def test_t648_five_changes_are_kept(table, client, party):
    p = party["pc"]["id"]
    full = tok(client, table, p)["hp"]
    for _ in range(6):
        hurt(client, table, p, amount=1)
    assert len(history(client, table, p).json()["changes"]) == 5
    for _ in range(5):
        assert undo(client, table, p).status_code == 200
    assert tok(client, table, p)["hp"] == full - 1
    assert undo(client, table, p).status_code == 409


def test_t648_the_history_goes_with_the_token(table, client, party):
    g = party["gob"]["id"]
    hurt(client, table, g, amount=2)
    client.delete(f"{table['base']}/tokens/{g}", headers=h(table, "dm"))
    again = add(client, table, kind="monster", monster="goblin", x=2, y=1).json()
    assert history(client, table, again["id"]).json()["changes"] == []


def test_t648_a_players_undo_on_their_pc_is_told_to_the_table(table, client, party):
    p = party["pc"]["id"]
    hurt(client, table, p, role="player", amount=-1)          # at full: heals nothing, so not kept (review H4)
    hurt(client, table, p, role="player", amount=3)
    undo(client, table, p, role="player")
    assert any("undid" in n and "Aria" in n for n in notes(client, table, "spectator"))


def test_t648_a_second_player_cant_undo_anothers_pc(table, client, party):
    t = table["tokens"]
    code = client.post(f"{table['base']}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    t["player2"] = register(client, code, "bram_user")
    hurt(client, table, party["pc"]["id"], role="player", amount=2)
    assert undo(client, table, party["pc"]["id"], role="player2").status_code == 403
    assert history(client, table, party["pc"]["id"], role="player2").status_code == 403


# === review fixes (docs/REVIEW_dmsuite_p6_combat_open.md) ================================================
def to_lair(client, tb, lair):
    """Start the fight and pass the turn on to the lair (Aria 20, then the lair)."""
    ini(client, tb, "dm", "start")
    assert ini(client, tb, "dm", "next").json()["current"] == lair["lair"]


def lair_entry(client, tb):
    return next((e for e in entries(client, tb) if e.get("lair")), None)


def test_h1_lair_state_is_cleared_when_combat_ends_without_its_creature(table, client, lair):
    beast = lair["beast"]["id"]
    to_lair(client, table, lair)
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 200
    ini(client, table, "dm", "remove", {"entry": lair["ids"][beast]})
    ini(client, table, "dm", "end")
    assert "lair" not in (tok(client, table, beast)["monster_state"] or {})
    # the next fight's first lair action works
    tr = ini(client, table, "dm", "add", {"tokens": [lair["pc"]["id"], beast]}).json()
    for e in tr["entries"]:
        if e.get("lair") is None:
            ini(client, table, "dm", "set", {"entry": e["id"], "init": 21 if e["token"] == lair["pc"]["id"] else 5})
    ini(client, table, "dm", "start")
    ini(client, table, "dm", "next")
    r = mop(client, table, beast, op="use", action="lair:1")
    assert r.status_code == 200, r.text


def test_h1_starting_a_fight_clears_an_old_lair_use(table, client, lair):
    beast = lair["beast"]["id"]
    to_lair(client, table, lair)
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 200
    to_lair(client, table, lair)                   # started over: round 1 again
    r = mop(client, table, beast, op="use", action="lair:1")
    assert r.status_code == 200, r.text


def test_h2_removing_a_creatures_row_removes_its_lair(table, client, lair):
    ini(client, table, "dm", "remove", {"entry": lair["ids"][lair["beast"]["id"]]})
    assert [e["name"] for e in entries(client, table)] == ["Aria", "Goblin"]


def test_h2_the_lair_moves_to_another_of_its_kind_with_its_round(table, client, lair):
    beast = lair["beast"]["id"]
    two = add(client, table, kind="monster", monster="fixture-lair-beast", x=7, y=5).json()
    tr = ini(client, table, "dm", "add", {"tokens": [two["id"]]}).json()
    ini(client, table, "dm", "set", {"entry": next(e["id"] for e in tr["entries"] if e.get("token") == two["id"]),
                                     "init": 8})
    to_lair(client, table, lair)
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 200
    ini(client, table, "dm", "remove", {"entry": lair["ids"][beast]})
    got = lair_entry(client, table)
    assert got is not None and got["lair"] == two["id"] and got["name"] == f"Lair ({two['name']})"
    assert sum(1 for e in entries(client, table) if e.get("lair")) == 1
    r = mop(client, table, two["id"], op="use", action="lair:2")   # the round's lair action is spent already
    assert r.status_code == 409 and "this round" in r.json()["detail"]


def test_h3_a_lair_creature_takes_the_60th_seat(table, client, pack):
    gobs = [add(client, table, kind="monster", monster="goblin", x=1 + i % 9, y=1 + i // 9).json()["id"]
            for i in range(59)]
    assert ini(client, table, "dm", "add", {"tokens": gobs[:50]}).status_code == 200
    assert ini(client, table, "dm", "add", {"tokens": gobs[50:]}).status_code == 200
    beast = add(client, table, kind="monster", monster="fixture-lair-beast", x=5, y=5).json()
    r = ini(client, table, "dm", "add", {"tokens": [beast["id"]]})
    assert r.status_code == 200, r.text
    got = r.json()["entries"]
    assert any(e.get("token") == beast["id"] for e in got) and any(e.get("lair") == beast["id"] for e in got)
    one_more = add(client, table, kind="monster", monster="goblin", x=9, y=7).json()
    r = ini(client, table, "dm", "add", {"tokens": [one_more["id"]]})
    assert r.status_code == 422 and "60" in r.json()["detail"]


def test_h4_a_change_that_changes_nothing_isnt_kept(table, client, party):
    g = party["gob"]["id"]
    hurt(client, table, g, amount=3)
    hurt(client, table, g, amount=-100)
    hurt(client, table, g, amount=-1)                                         # at full: nothing to heal
    assert [c["amount"] for c in history(client, table, g).json()["changes"]] == [-100, 3]
    assert undo(client, table, g).status_code == 200
    assert tok(client, table, g)["hp"] == 4


def test_h5_a_lair_action_used_this_round_can_be_taken_back(table, client, lair):
    beast = lair["beast"]["id"]
    to_lair(client, table, lair)
    assert mop(client, table, beast, op="use", action="lair:2").status_code == 200
    for _ in range(4):
        ini(client, table, "dm", "next")
    # round 2: Rumble by mistake, taken back, and last round's Fog is still barred
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 200
    r = mop(client, table, beast, op="undo", action="lair:1")
    assert r.status_code == 200, r.text
    assert r.json()["state"]["lair"] == {"n": 2, "round": 1}
    assert mop(client, table, beast, op="use", action="lair:2").status_code == 409
    assert mop(client, table, beast, op="undo", action="lair:1").status_code == 409   # nothing used this round
    assert mop(client, table, beast, op="use", action="lair:1").status_code == 200
    assert mop(client, table, beast, op="undo", action="lair:1", role="player").status_code == 403
    assert "lair_was" not in MO.end_of_combat({"lair": {"n": 1, "round": 1}, "lair_was": {"n": 2, "round": 0}})


def test_h6_a_creature_that_is_down_doesnt_sneak(table, client, ambush, faces):
    hurt(client, table, ambush["a"]["id"], amount=500)                     # Aria is dead
    faces(10, 1, 1)                     # Bram 12 beats the goblins' 9; Aria, rolling, would have failed
    r = ini(client, table, "dm", "start", {"sneak": "party", "check": "individual"})
    assert r.status_code == 200, r.text
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Aria Stealth" not in gm and "Bram Stealth 12" in gm and "Aria can't sneak" in gm
    assert "Goblin (passive Perception 9): surprised" in gm


def test_h6_no_one_left_to_sneak_is_refused(table, client, ambush):
    for g in (ambush["g1"]["id"], ambush["g2"]["id"]):
        hurt(client, table, g, amount=50, ko=True)
    r = ini(client, table, "dm", "start", {"sneak": "monsters"})
    assert r.status_code == 422 and "sneak" in r.json()["detail"]


def test_h8_a_poisoned_monster_observers_passive_perception_drops_by_5(table, client, ambush, faces):
    client.patch(f"{table['base']}/tokens/{ambush['g1']['id']}", json={"conditions": ["poisoned"]},
                 headers=h(table, "dm"))
    faces(1, 1, 1)
    ini(client, table, "dm", "start", {"sneak": "party"})
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Goblin (passive Perception 4)" in gm and "Goblin 2 (passive Perception 9)" in gm


def test_h9_the_surprise_line_says_how_ties_and_surprise_work(table, client, ambush, faces):
    faces(10, 10)
    ini(client, table, "dm", "start", {"sneak": "monsters"})
    gm = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "ties go to the sneakers" in gm and "no reactions" in gm


def test_h10_a_player_cant_undo_their_pcs_death_but_the_gm_can(table, client, party):
    p = party["pc"]["id"]
    assert hurt(client, table, p, role="player", amount=500).status_code == 200
    assert tok(client, table, p)["death"]["dead"] is True
    r = undo(client, table, p, role="player")
    assert r.status_code == 409 and "GM's call" in r.json()["detail"]
    assert tok(client, table, p)["death"]["dead"] is True
    assert undo(client, table, p).status_code == 200
    assert tok(client, table, p)["death"]["dead"] is False


def test_h11_the_undo_history_is_kept_per_token(table, client, party, app):
    from dmsuite.storage.models import KeyValue
    p, g = party["pc"]["id"], party["gob"]["id"]
    hurt(client, table, p, amount=1)
    hurt(client, table, g, amount=1)
    cid = table["cid"]
    with app.state.db.session() as s:
        assert s.get(KeyValue, f"hp-undo:{cid}") is None
        assert len(json.loads(s.get(KeyValue, f"hp-undo:{cid}:{p}").value)) == 1
        assert len(json.loads(s.get(KeyValue, f"hp-undo:{cid}:{g}").value)) == 1
    undo(client, table, g)
    client.delete(f"{table['base']}/tokens/{p}", headers=h(table, "dm"))
    with app.state.db.session() as s:
        assert s.get(KeyValue, f"hp-undo:{cid}:{g}") is None              # emptied by the undo
        assert s.get(KeyValue, f"hp-undo:{cid}:{p}") is None              # gone with its token
