"""T2.9-T2.11: the initiative tracker and roll cards."""
import pytest
from hypothesis import given, strategies as st

from dmsuite.table.initiative import Tracker
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import create
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


# --- the tracker, pure ---------------------------------------------------------------------------------
def entries(*specs):
    return [{"id": f"e{i}", "name": n, "init": v, "dex": d, "tie": t, "token": None}
            for i, (n, v, d, t) in enumerate(specs)]


def test_order_by_init_then_dex_then_tiebreak():
    tr = Tracker({"entries": entries(("a", 12, 1, 0.5), ("b", 15, 0, 0.1), ("c", 12, 3, 0.2),
                                     ("d", 12, 1, 0.9), ("e", None, 5, 0.3))})
    assert [e["name"] for e in tr.order()] == ["b", "c", "d", "a", "e"]


def test_turns_wrap_into_rounds():
    tr = Tracker({"entries": entries(("a", 20, 0, 0), ("b", 10, 0, 0))})
    tr.start()
    assert (tr.round, tr.current()["name"]) == (1, "a")
    tr.next(); assert (tr.round, tr.current()["name"]) == (1, "b")
    tr.next(); assert (tr.round, tr.current()["name"]) == (2, "a")
    tr.prev(); assert (tr.round, tr.current()["name"]) == (1, "b")
    tr.prev(); tr.prev(); assert (tr.round, tr.current()["name"]) == (1, "a")      # no earlier than the start


def test_delay_moves_after_the_next_combatant():
    tr = Tracker({"entries": entries(("a", 20, 0, 0), ("b", 15, 0, 0), ("c", 10, 0, 0))})
    tr.start()
    tr.delay("e0")
    assert [e["name"] for e in tr.order()] == ["b", "a", "c"] and tr.current()["name"] == "b"


def test_removing_the_current_combatant_keeps_the_turn_sensible():
    tr = Tracker({"entries": entries(("a", 20, 0, 0), ("b", 15, 0, 0), ("c", 10, 0, 0))})
    tr.start(); tr.next()
    tr.remove("e1")
    assert tr.current()["name"] == "c"
    tr.remove("e2")
    assert tr.current()["name"] == "a"


@given(st.lists(st.tuples(st.integers(-5, 30), st.integers(-5, 5), st.floats(0, 1)), min_size=1, max_size=10),
       st.lists(st.sampled_from(["next", "prev", "delay"]), max_size=30))
def test_property_current_is_always_an_entry(specs, ops):
    tr = Tracker({"entries": entries(*[(f"n{i}", v, d, t) for i, (v, d, t) in enumerate(specs)])})
    tr.start()
    for op in ops:
        if op == "delay":
            try:
                tr.delay(tr.current()["id"])
            except ValueError:
                assert tr.order()[-1]["id"] == tr.cur        # only the last has no one to wait for
        else:
            getattr(tr, op)()
        assert tr.current() in tr.order() and tr.round >= 1
    assert sorted(e["id"] for e in tr.order()) == sorted(f"e{i}" for i in range(len(specs)))


# --- over HTTP -----------------------------------------------------------------------------------------
def ini(client, tb, role, path, body=None):
    return client.post(f"{tb['base']}/initiative/{path}", json=body or {}, headers=auth(tb["tokens"][role]))


def test_combat_from_first_roll_to_end(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    hid = add(client, table, kind="monster", monster="goblin", x=6, hidden=True).json()
    assert ini(client, table, "player", "add", {"tokens": [pc["id"]]}).status_code == 403
    st = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"], hid["id"]]}).json()
    assert len(st["entries"]) == 3
    st = ini(client, table, "dm", "roll", {"who": "monsters"}).json()
    rolled = {e["name"]: e["init"] for e in st["entries"]}
    assert rolled["Goblin"] is not None and rolled["Goblin 2"] is not None and rolled[ch["sheet"]["name"]] is None
    pc_entry = [e for e in st["entries"] if e["token"] == pc["id"]][0]["id"]
    assert ini(client, table, "player", "roll", {"who": pc_entry}).status_code == 200
    gob_entry = [e for e in st["entries"] if e["token"] == gob["id"]][0]["id"]
    assert ini(client, table, "player", "roll", {"who": gob_entry}).status_code == 403
    st = ini(client, table, "dm", "start").json()
    assert st["active"] and st["round"] == 1
    p = view(client, table, "player")["initiative"]
    assert [e["token"] for e in p["entries"]].count(hid["id"]) == 0 and len(p["entries"]) == 2
    assert all("dex" not in e and "tie" not in e for e in p["entries"])
    # advance until it's the player's turn; then the player may end it
    for _ in range(4):
        cur = view(client, table, "dm")["initiative"]["current"]
        if cur == pc_entry:
            break
        ini(client, table, "dm", "next")
    assert view(client, table, "dm")["initiative"]["current"] == pc_entry
    assert ini(client, table, "player", "next").status_code == 200
    assert ini(client, table, "player", "next").status_code == 403            # not their turn any more
    assert ini(client, table, "spectator", "next").status_code == 403
    assert ini(client, table, "dm", "end").json()["active"] is False
    assert view(client, table, "player")["initiative"]["entries"] == []


def test_set_and_remove(table, client):
    gob = add(client, table, kind="monster", monster="goblin").json()
    st = ini(client, table, "dm", "add", {"tokens": [gob["id"]], "names": ["Lair action"]}).json()
    lair = [e for e in st["entries"] if e["name"] == "Lair action"][0]["id"]
    st = ini(client, table, "dm", "set", {"entry": lair, "init": 20}).json()
    assert [e["init"] for e in st["entries"] if e["id"] == lair] == [20]
    assert ini(client, table, "dm", "set", {"entry": "nope", "init": 3}).status_code == 404
    st = ini(client, table, "dm", "remove", {"entry": lair}).json()
    assert [e["name"] for e in st["entries"]] == ["Goblin"]
    assert ini(client, table, "dm", "add", {"tokens": [gob["id"]]}).json()["entries"].__len__() == 1   # no duplicates
    assert ini(client, table, "dm", "add", {"tokens": [99999]}).status_code == 404


def test_hidden_combatant_turn_shows_no_one(table, client):
    hid = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    vis = add(client, table, kind="monster", monster="goblin", x=4).json()
    st = ini(client, table, "dm", "add", {"tokens": [hid["id"], vis["id"]]}).json()
    for e in st["entries"]:
        ini(client, table, "dm", "set", {"entry": e["id"], "init": 20 if e["token"] == hid["id"] else 5})
    ini(client, table, "dm", "start")
    p = view(client, table, "player")["initiative"]
    assert p["current"] is None and [e["token"] for e in p["entries"]] == [vis["id"]]
    events = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    sent = {x["token"] for e in events if e["type"].startswith("initiative") for x in e["payload"]["state"]["entries"]}
    assert hid["id"] not in sent and vis["id"] in sent


def test_player_initiative_roll_is_public_and_monster_rolls_are_gm_only(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    st = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"]]}).json()
    ini(client, table, "dm", "roll", {"who": "monsters"})
    ini(client, table, "player", "roll", {"who": [e for e in st["entries"] if e["token"] == pc["id"]][0]["id"]})
    rolls = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
             if e["type"] == "roll"]
    assert len(rolls) == 1 and rolls[0]["payload"]["card"]["kind"] == "initiative"


# --- roll cards ----------------------------------------------------------------------------------------
def test_roll_cards(world, client):
    from tests.dmsuite.test_events_ws import connect
    t, cid = world["tokens"], world["cid"]
    ws, sock, _ = connect(client, t["player"], cid)
    try:
        for _ in range(3):
            sock.send_json({"type": "roll", "expr": "d20+5", "label": "Longsword", "cid": "r",
                            "card": {"kind": "attack", "target": "Goblin"}})
            ev = sock.receive_json()["event"]
            sock.receive_json()
            c = ev["payload"]["card"]
            assert c["kind"] == "attack" and c["target"] == "Goblin"
            assert c["nat"] == ev["payload"]["parts"][0]["dice"][0]["v"]
            assert c["crit"] == (c["nat"] == 20) and c["fumble"] == (c["nat"] == 1)
        sock.send_json({"type": "roll", "expr": "2d6+3", "card": {"kind": "damage"}, "cid": "d"})
        ev = sock.receive_json()["event"]
        sock.receive_json()
        assert {k: v for k, v in ev["payload"]["card"].items() if k != "id"} == {"kind": "damage"}
        sock.send_json({"type": "roll", "expr": "d20", "card": {"kind": "fireball"}, "cid": "x"})
        assert sock.receive_json()["type"] == "error"
        sock.send_json({"type": "roll", "expr": "d20", "card": {"kind": "save", "target": "x" * 200}, "cid": "y"})
        assert sock.receive_json()["type"] == "error"
    finally:
        ws.__exit__(None, None, None)


def test_players_see_only_combatants_on_their_scene(table, client, campaigns_root):
    from tests.dmsuite.test_scenes import png
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    dm = auth(table["tokens"]["dm"])
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=dm).json()["id"]
    here = add(client, table, kind="monster", monster="goblin").json()
    away = add(client, table, kind="marker", name="Far camp guard", scene=b).json()
    ini(client, table, "dm", "add", {"tokens": [here["id"], away["id"]]})
    assert [e["token"] for e in view(client, table, "player")["initiative"]["entries"]] == [here["id"]]
    events = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    assert "Far camp guard" not in str(events)
    assert all(e["audience"] != "u:" + str(table["members"]["codm_user"]) for e in events)
