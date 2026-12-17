"""T3.5-T3.6: editing walls and lights, opening doors, and walls stopping players' tokens."""
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_dynamic_vision import add, dungeon, events, ids, move, settings_, view  # noqa: F401


def walls(client, tb, role="dm", *edits):
    return client.post(f"{tb['base']}/scenes/{tb['sid']}/walls", json={"edits": list(edits)},
                       headers=auth(tb["tokens"][role]))


def door(client, tb, did, closed, role="player"):
    return client.post(f"{tb['base']}/scenes/{tb['sid']}/doors/{did}", json={"closed": closed},
                       headers=auth(tb["tokens"][role]))


def the_door(client, tb):
    return next(s for s in view(client, tb, "dm")["scene"]["walls"]["segments"] if s["kind"] == "door")


def test_only_gms_edit_walls(dungeon, client):
    for role in ("player", "spectator", "outsider"):
        assert walls(client, dungeon, role, {"op": "add", "a": [1, 1], "b": [2, 1]}).status_code in (403, 404)


def test_add_move_set_and_delete(dungeon, client):
    r = walls(client, dungeon, "dm", {"op": "add", "kind": "window", "a": [1, 1], "b": [3, 1]},
              {"op": "add_light", "x": 2, "y": 2, "dim": 30})
    assert r.status_code == 200
    w = r.json()
    win = w["segments"][-1]
    assert win["kind"] == "window" and win["id"] == 4
    assert w["lights"] == [{"id": 1, "x": 2, "y": 2, "dim": 30, "bright": 15, "color": "#ffffff"}]
    rev = w["rev"]
    w = walls(client, dungeon, "dm", {"op": "move", "id": 4, "b": [4, 1]}, {"op": "set", "id": 4, "kind": "wall"},
              {"op": "set_light", "id": 1, "dim": 10}).json()
    assert w["segments"][-1]["b"] == [4, 1] and w["segments"][-1]["kind"] == "wall" and w["rev"] != rev
    assert w["lights"][0]["dim"] == 10 and w["lights"][0]["bright"] == 10
    w = walls(client, dungeon, "dm", {"op": "delete", "id": 4}, {"op": "delete_light", "id": 1}).json()
    assert len(w["segments"]) == 3 and w["lights"] == []


def test_wall_edits_are_checked(dungeon, client):
    for bad in ({"op": "add", "a": [1, 1], "b": [1, 1]}, {"op": "add", "a": [1, 1], "b": [99, 1]},
                {"op": "add", "a": [1, 1]}, {"op": "move", "id": 99, "a": [1, 1]},
                {"op": "add_light", "x": 2, "y": 2}, {"op": "add_light", "x": 2, "y": 2, "dim": 10, "color": "red"},
                {"op": "teleport"}, {"op": "add", "a": [1, 1], "b": [2, 2], "junk": 1}):
        assert walls(client, dungeon, "dm", bad).status_code in (404, 422), bad
    # a failed batch changes nothing
    before = view(client, dungeon, "dm")["scene"]["walls"]
    walls(client, dungeon, "dm", {"op": "add", "a": [1, 1], "b": [2, 1]}, {"op": "delete", "id": 99})
    assert view(client, dungeon, "dm")["scene"]["walls"] == before


def test_a_new_wall_hides_what_was_seen(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=4, y=3).json()
    settings_(client, dungeon, vision="dynamic")
    assert gob["id"] in ids(view(client, dungeon, "player"))
    n = len(events(client, dungeon, "player"))
    walls(client, dungeon, "dm", {"op": "add", "a": [3, 0], "b": [3, 8]})
    assert gob["id"] not in ids(view(client, dungeon, "player"))
    assert events(client, dungeon, "player")[n:][-1]["type"] == "table.changed"


def test_players_open_doors_they_stand_by(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=3).json()
    settings_(client, dungeon, vision="dynamic")
    d = the_door(client, dungeon)
    assert door(client, dungeon, d["id"], False).status_code == 422           # too far away
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=5, y=3)
    assert door(client, dungeon, d["id"], False).status_code == 200
    assert gob["id"] in ids(view(client, dungeon, "player"))
    assert view(client, dungeon, "player")["doors"][0]["closed"] is False
    assert door(client, dungeon, d["id"], True).status_code == 200
    assert gob["id"] not in ids(view(client, dungeon, "player"))
    assert door(client, dungeon, d["id"], False, role="spectator").status_code == 403


def test_locked_and_secret_doors(dungeon, client):
    settings_(client, dungeon, vision="dynamic")
    d = the_door(client, dungeon)
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=5, y=3)
    walls(client, dungeon, "dm", {"op": "set", "id": d["id"], "locked": True})
    assert door(client, dungeon, d["id"], False).status_code == 409
    assert door(client, dungeon, d["id"], False, role="dm").status_code == 200       # GMs have the key
    walls(client, dungeon, "dm", {"op": "set", "id": d["id"], "secret": True, "closed": True})
    assert view(client, dungeon, "player")["doors"] == []
    assert door(client, dungeon, d["id"], False).status_code == 404
    assert door(client, dungeon, 1, False).status_code == 404                        # a plain wall isn't a door
    assert door(client, dungeon, 999, False, role="dm").status_code == 404


def test_players_cant_open_a_door_they_cant_see(dungeon, client):
    settings_(client, dungeon, vision="dynamic", light="dark")
    d = the_door(client, dungeon)
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=5, y=3)
    assert door(client, dungeon, d["id"], False).status_code == 404                  # human, no light


def test_walls_stop_players_but_not_gms(dungeon, client):
    pc = dungeon["pc"]["id"]
    move(client, dungeon, pc, role="player", x=5, y=1)
    assert move(client, dungeon, pc, role="player", x=7, y=1).status_code == 422     # through the wall
    assert move(client, dungeon, pc, role="dm", x=7, y=1).status_code == 200
    move(client, dungeon, pc, role="dm", x=5, y=3)
    assert move(client, dungeon, pc, role="player", x=7, y=3).status_code == 422     # the closed door
    door(client, dungeon, the_door(client, dungeon)["id"], False)
    assert move(client, dungeon, pc, role="player", x=7, y=3).status_code == 200


def test_gm_door_events_name_the_door_and_players_get_a_notice(dungeon, client):
    settings_(client, dungeon, vision="dynamic")
    d = the_door(client, dungeon)
    door(client, dungeon, d["id"], False, role="dm")
    gm = [e for e in events(client, dungeon, "dm") if e["type"] == "door.changed"]
    assert gm[-1]["payload"] == {"scene": dungeon["sid"], "id": d["id"], "closed": False}
    assert all(e["type"] != "door.changed" for e in events(client, dungeon, "player"))


def test_wall_and_light_ids_are_never_reused(dungeon, client):
    """Review U4: a GM holding wall 4 selected must not find it pointing at someone else's new wall."""
    w = walls(client, dungeon, "dm", {"op": "add", "kind": "wall", "a": [1, 1], "b": [2, 1]},
              {"op": "add_light", "x": 2, "y": 2, "dim": 30}).json()
    assert w["segments"][-1]["id"] == 4 and w["lights"][-1]["id"] == 1
    walls(client, dungeon, "dm", {"op": "delete", "id": 4}, {"op": "delete_light", "id": 1})
    w = walls(client, dungeon, "dm", {"op": "add", "kind": "wall", "a": [1, 1], "b": [2, 1]},
              {"op": "add_light", "x": 2, "y": 2, "dim": 30}).json()
    assert w["segments"][-1]["id"] == 5 and w["lights"][-1]["id"] == 2


def test_players_are_told_only_of_doors_in_sight(dungeon, client):
    """Review U11: a door seen by torchlight and then out of sight isn't listed, so its state can't be watched."""
    settings_(client, dungeon, vision="dynamic", light="dark")
    pc = dungeon["pc"]["id"]
    move(client, dungeon, pc, x=4, y=3)
    move(client, dungeon, pc, vision={"light": "torch"})
    d = the_door(client, dungeon)
    assert [x["id"] for x in view(client, dungeon, "player")["doors"]] == [d["id"]]
    move(client, dungeon, pc, vision={"light": None})
    v = view(client, dungeon, "player")
    assert v["doors"] == [] and v["vision"]["explored"] is not None          # remembered ground, no door
    before = len(events(client, dungeon, "player"))
    door(client, dungeon, d["id"], False, role="dm")
    assert len(events(client, dungeon, "player")) == before                    # no notice of it opening
