"""T3.4: per-player dynamic vision, explored memory, and notices only to players whose view changed."""
import json
import math
import random

import pytest
from hypothesis import HealthCheck, given, settings as hsettings, strategies as st
from shapely.geometry import LineString

from tests.dmsuite.conftest import auth, register
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_scenes import uvtt

# A 12x8 map: a wall down x=6 with a door at y 3-5 (closed), and a lamp in the east room.
WALLS = {"line_of_sight": [[{"x": 6, "y": 0}, {"x": 6, "y": 3}], [{"x": 6, "y": 5}, {"x": 6, "y": 8}]],
         "portals": [{"position": {"x": 6, "y": 4}, "bounds": [{"x": 6, "y": 3}, {"x": 6, "y": 5}],
                      "rotation": 0, "closed": True, "freestanding": False}],
         "lights": []}


@pytest.fixture
def dungeon(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    m = campaigns_root / "vale" / "maps"
    m.mkdir(exist_ok=True)
    (m / "crypt.dd2vtt").write_text(json.dumps(uvtt(cols=12, rows=8, ppg=20, **WALLS)), encoding="utf-8", newline="\n")
    base = f"/api/campaigns/{cid}"
    sid = client.post(f"{base}/scenes", json={"source": "maps/crypt.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    client.post(f"{base}/table/activate", json={"scene": sid}, headers=auth(t["dm"]))
    code = client.post(f"{base}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    t["player2"] = register(client, code, "second_player")
    members = {m["username"]: m["user_id"] for m in client.get(base, headers=auth(t["dm"])).json()["members"]}
    tb = {**world, "base": base, "sid": sid, "members": members}
    pc = add(client, tb, kind="pc", character=create(client, t, cid)["id"], x=1, y=3).json()
    pc2 = add(client, tb, kind="pc", character=create(client, t, cid, role="player2")["id"], x=1, y=6).json()
    return {**tb, "pc": pc, "pc2": pc2}


def add(client, tb, role="dm", **body):
    return client.post(f"{tb['base']}/tokens", json={"scene": tb["sid"], "x": 1, "y": 1, **body},
                       headers=auth(tb["tokens"][role]))


def view(client, tb, role):
    return client.get(f"{tb['base']}/table", headers=auth(tb["tokens"][role])).json()


def ids(v):
    return {t["id"] for t in v["tokens"]}


def settings_(client, tb, role="dm", **body):
    return client.patch(f"{tb['base']}/scenes/{tb['sid']}", json=body, headers=auth(tb["tokens"][role]))


def move(client, tb, tid, role="dm", **xy):
    return client.patch(f"{tb['base']}/tokens/{tid}", json=xy, headers=auth(tb["tokens"][role]))


def events(client, tb, role):
    return client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()


def test_scene_settings_are_for_gms_and_checked(dungeon, client):
    assert settings_(client, dungeon, "player", vision="dynamic").status_code == 403
    assert settings_(client, dungeon, vision="sometimes").status_code == 422
    assert settings_(client, dungeon, light="pitch").status_code == 422
    assert settings_(client, dungeon).status_code == 422
    assert settings_(client, dungeon, junk=1).status_code == 422
    r = settings_(client, dungeon, vision="dynamic", light="dark")
    assert r.status_code == 200 and r.json()["vision"] == "dynamic" and r.json()["light"] == "dark"
    assert view(client, dungeon, "player")["scene"]["light"] == "dark"
    assert settings_(client, dungeon, name="Crypt").json()["name"] == "Crypt"


def test_gms_get_the_walls_and_players_do_not(dungeon, client):
    gm = view(client, dungeon, "dm")["scene"]
    kinds = sorted(s["kind"] for s in gm["walls"]["segments"])
    assert kinds == ["door", "wall", "wall"]
    assert "walls" not in view(client, dungeon, "player")["scene"]


def test_a_closed_door_hides_the_room_behind_it(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=3).json()
    assert gob["id"] in ids(view(client, dungeon, "player"))            # manual fog, off: everything
    settings_(client, dungeon, vision="dynamic")
    v = view(client, dungeon, "player")
    assert gob["id"] not in ids(v) and dungeon["pc"]["id"] in ids(v)
    assert v["vision"]["visible"] and v["fog"]["enabled"] is True
    assert [d["closed"] for d in v["doors"]] == [True]
    gm = {t["id"]: t for t in view(client, dungeon, "dm")["tokens"]}
    assert gm[gob["id"]]["fogged"] is True
    # the goblin steps into the doorway's line... still behind the door; then into the west room
    move(client, dungeon, gob["id"], x=4, y=1)
    assert gob["id"] in ids(view(client, dungeon, "player"))
    assert {t["id"]: t for t in view(client, dungeon, "dm")["tokens"]}[gob["id"]]["fogged"] is False


def test_darkness_needs_light_or_darkvision(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=4, y=3).json()
    settings_(client, dungeon, vision="dynamic", light="dark")
    assert gob["id"] not in ids(view(client, dungeon, "player"))          # a human in the dark
    r = client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"light": "torch"}},
                     headers=auth(dungeon["tokens"]["dm"]))
    assert r.status_code == 200 and r.json()["light"] == "torch"
    assert gob["id"] in ids(view(client, dungeon, "player"))
    # the second player has no light of their own, but sees the goblin by the first one's torch
    assert gob["id"] in ids(view(client, dungeon, "player2"))
    client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"light": None, "darkvision": 60}},
                 headers=auth(dungeon["tokens"]["dm"]))
    assert gob["id"] in ids(view(client, dungeon, "player"))
    assert gob["id"] not in ids(view(client, dungeon, "player2"))


def test_goblin_darkvision_comes_from_the_stat_block(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=4, y=3).json()
    assert gob["senses"]["darkvision"] == 60
    p = {t["id"]: t for t in view(client, dungeon, "player")["tokens"]}[gob["id"]]
    assert "senses" not in p and "vision" not in p


def test_players_cant_set_vision(dungeon, client):
    r = client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"darkvision": 120}},
                     headers=auth(dungeon["tokens"]["player"]))
    assert r.status_code == 403
    r = client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"light": "sun"}},
                     headers=auth(dungeon["tokens"]["dm"]))
    assert r.status_code == 422


def test_explored_areas_are_remembered_per_player(dungeon, client):
    move(client, dungeon, dungeon["pc2"]["id"], x=9, y=6)          # alone in the dark east room
    settings_(client, dungeon, vision="dynamic", light="dark")
    client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"light": "candle"}},
                 headers=auth(dungeon["tokens"]["dm"]))
    v = view(client, dungeon, "player")
    assert v["vision"]["explored"]
    first = json.dumps(v["vision"]["explored"])
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=4, y=1)
    v = view(client, dungeon, "player")
    from shapely.geometry import Point, shape
    explored = shape(v["vision"]["explored"])
    assert explored.contains(Point(1.5, 3.5)) and explored.contains(Point(4.5, 1.5))   # old and new spots
    assert not shape(v["vision"]["visible"]).contains(Point(1.5, 3.5))
    assert json.dumps(v["vision"]["explored"]) != first
    # the second player, in the dark behind the door, has explored nothing
    assert view(client, dungeon, "player2")["vision"]["explored"] is None
    # the GM clears it
    assert client.delete(f"{dungeon['base']}/scenes/{dungeon['sid']}/explored",
                         headers=auth(dungeon["tokens"]["player"])).status_code == 403
    assert client.delete(f"{dungeon['base']}/scenes/{dungeon['sid']}/explored",
                         headers=auth(dungeon["tokens"]["dm"])).status_code == 200
    explored = shape(view(client, dungeon, "player")["vision"]["explored"])
    assert not explored.contains(Point(1.5, 3.5)) and explored.contains(Point(4.5, 1.5))


def test_notices_go_only_to_players_whose_view_changed(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=1).json()
    settings_(client, dungeon, vision="dynamic")
    n1, n2 = len(events(client, dungeon, "player")), len(events(client, dungeon, "player2"))
    move(client, dungeon, gob["id"], x=10, y=6)                              # unseen, behind the door
    assert len(events(client, dungeon, "player")) == n1 and len(events(client, dungeon, "player2")) == n2
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=2, y=3)     # only its owner's view changes
    e1 = events(client, dungeon, "player")
    assert len(e1) == n1 + 1 and e1[-1]["type"] == "table.changed" and e1[-1]["payload"] == {}
    move(client, dungeon, gob["id"], x=3, y=7)                              # into the west room
    assert events(client, dungeon, "player")[-1]["type"] == "table.changed"
    assert events(client, dungeon, "player2")[-1]["type"] == "table.changed"
    assert all("goblin" not in json.dumps(e).lower() for e in events(client, dungeon, "player"))


def test_removing_a_seen_token_tells_the_players(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=3, y=3).json()
    settings_(client, dungeon, vision="dynamic")
    n = len(events(client, dungeon, "player"))
    client.delete(f"{dungeon['base']}/tokens/{gob['id']}", headers=auth(dungeon["tokens"]["dm"]))
    assert len(events(client, dungeon, "player")) == n + 1
    assert gob["id"] not in ids(view(client, dungeon, "player"))


def test_drawings_show_only_where_the_player_has_been(dungeon, client):
    settings_(client, dungeon, vision="dynamic")
    url = f"{dungeon['base']}/scenes/{dungeon['sid']}/drawings"
    client.post(url, json={"points": [[9, 2], [10, 2]]}, headers=auth(dungeon["tokens"]["dm"]))
    client.post(url, json={"points": [[2, 2], [3, 2]]}, headers=auth(dungeon["tokens"]["dm"]))
    d = view(client, dungeon, "player")["drawings"]
    assert [x["points"] for x in d] == [[[2, 2], [3, 2]]]


def test_secret_doors_are_walls_to_players(dungeon, client):
    """Review V11: this test used to assert the opposite of its name."""
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=3).json()
    settings_(client, dungeon, vision="dynamic")
    d = next(x for x in view(client, dungeon, "dm")["scene"]["walls"]["segments"] if x["kind"] == "door")
    walls = f"{dungeon['base']}/scenes/{dungeon['sid']}/walls"
    client.post(walls, json={"edits": [{"op": "set", "id": d["id"], "secret": True}]}, headers=auth(dungeon["tokens"]["dm"]))
    v = view(client, dungeon, "player")
    assert v["doors"] == [] and gob["id"] not in ids(v)                # closed and secret: a wall
    client.post(walls, json={"edits": [{"op": "set", "id": d["id"], "closed": False}]}, headers=auth(dungeon["tokens"]["dm"]))
    v = view(client, dungeon, "player")
    assert v["doors"] == [] and gob["id"] in ids(v)                    # open: a gap, still not a door


def test_v1_a_player_cant_stand_on_a_wall_to_see_through_it(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=8, y=1).json()
    settings_(client, dungeon, vision="dynamic")
    move(client, dungeon, dungeon["pc"]["id"], role="player", x=5, y=1)
    assert move(client, dungeon, dungeon["pc"]["id"], role="player", x=5.4999999999, y=1).status_code == 422
    assert gob["id"] not in ids(view(client, dungeon, "player"))
    move(client, dungeon, dungeon["pc"]["id"], role="dm", x=5.5, y=1)        # the GM drops it on the wall
    assert gob["id"] not in ids(view(client, dungeon, "player"))


def test_v2_an_unseen_light_moving_sends_no_notices(dungeon, client):
    settings_(client, dungeon, vision="dynamic", light="dark")
    client.patch(f"{dungeon['base']}/tokens/{dungeon['pc']['id']}", json={"vision": {"light": "torch"}},
                 headers=auth(dungeon["tokens"]["dm"]))
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=1).json()
    client.patch(f"{dungeon['base']}/tokens/{gob['id']}", json={"vision": {"light": "lantern"}},
                 headers=auth(dungeon["tokens"]["dm"]))
    n = len(events(client, dungeon, "player"))
    for x, y in ((10, 1), (10, 2), (9, 6), (8, 5), (11, 7)):
        move(client, dungeon, gob["id"], x=x, y=y)
    assert len(events(client, dungeon, "player")) == n


def test_v3_a_door_touching_the_view_at_one_end_is_not_listed(dungeon, client):
    walls = f"{dungeon['base']}/scenes/{dungeon['sid']}/walls"
    w = view(client, dungeon, "dm")["scene"]["walls"]["segments"]
    low = next(x for x in w if x["kind"] == "wall" and x["a"] == [6, 5])
    client.post(walls, json={"edits": [{"op": "add", "a": [0, 5], "b": [6, 5]},
                                       {"op": "set", "id": low["id"], "kind": "door", "locked": True}]},
                headers=auth(dungeon["tokens"]["dm"]))
    settings_(client, dungeon, vision="dynamic")         # nothing explored yet below the new wall
    v = view(client, dungeon, "player")
    assert [d["a"] for d in v["doors"]] == [[6, 3]]                    # the one they can see
    assert client.post(f"{dungeon['base']}/scenes/{dungeon['sid']}/doors/{low['id']}", json={"closed": False},
                       headers=auth(dungeon["tokens"]["player"])).status_code == 404


def test_v4_door_flag_changes_reach_the_players_who_see_it(dungeon, client):
    settings_(client, dungeon, vision="dynamic")
    d = next(x for x in view(client, dungeon, "dm")["scene"]["walls"]["segments"] if x["kind"] == "door")
    n = len(events(client, dungeon, "player"))
    client.post(f"{dungeon['base']}/scenes/{dungeon['sid']}/walls", json={"edits": [{"op": "set", "id": d["id"], "locked": True}]},
                headers=auth(dungeon["tokens"]["dm"]))
    assert len(events(client, dungeon, "player")) == n + 1
    assert view(client, dungeon, "player")["doors"][0]["locked"] is True


def test_v9_fog_switched_off_adds_nothing_to_dynamic_vision(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=3).json()
    fog = f"{dungeon['base']}/scenes/{dungeon['sid']}/fog"
    client.post(fog, json={"enabled": True, "all": "reveal"}, headers=auth(dungeon["tokens"]["dm"]))
    client.post(fog, json={"enabled": False}, headers=auth(dungeon["tokens"]["dm"]))
    settings_(client, dungeon, vision="dynamic")
    assert gob["id"] not in ids(view(client, dungeon, "player"))
    client.post(fog, json={"enabled": True}, headers=auth(dungeon["tokens"]["dm"]))
    assert gob["id"] in ids(view(client, dungeon, "player"))            # the GM's reveal, switched on


def test_v10_vision_settings_merge_and_stay_with_the_party(dungeon, client):
    tok = f"{dungeon['base']}/tokens/{dungeon['pc']['id']}"
    dm = auth(dungeon["tokens"]["dm"])
    client.patch(tok, json={"vision": {"light": "torch"}}, headers=dm)
    r = client.patch(tok, json={"vision": {"darkvision": 60}}, headers=dm).json()
    assert r["vision"] == {"light": "torch", "darkvision": 60}
    assert client.patch(tok, json={"vision": {"light": None}}, headers=dm).json()["vision"] == {"darkvision": 60}
    mine = {t["id"]: t for t in view(client, dungeon, "player")["tokens"]}[dungeon["pc"]["id"]]
    theirs = {t["id"]: t for t in view(client, dungeon, "player2")["tokens"]}[dungeon["pc"]["id"]]
    assert mine["vision"] == {"darkvision": 60} and "vision" not in theirs and "senses" not in theirs


# --- the leak property, against a brute-force line of sight --------------------------------------------
def clear(a, b, walls) -> bool:
    line = LineString([a, b])
    return not any(line.intersects(LineString(w)) for w in walls)


@hsettings(max_examples=16, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(seed=st.integers(0, 10**6), dark=st.booleans())
def test_property_players_get_only_tokens_their_tokens_can_see(world, client, campaigns_root, seed, dark):
    """Off the grid as well as on it, in the dark with a torch as well as in daylight (review V11)."""
    rng = random.Random(seed)
    t, cid = world["tokens"], world["cid"]
    base = f"/api/campaigns/{cid}"
    walls = []
    for _ in range(rng.randint(0, 8)):
        x, y = rng.uniform(0, 12), rng.uniform(0, 8)
        walls.append([{"x": x, "y": y}, {"x": min(12, max(0, x + rng.uniform(-5, 5))),
                                         "y": min(8, max(0, y + rng.uniform(-5, 5)))}])
    m = campaigns_root / "vale" / "maps"
    m.mkdir(exist_ok=True)
    name = f"r{seed}{int(dark)}.dd2vtt"
    (m / name).write_text(json.dumps(uvtt(cols=12, rows=8, ppg=20, line_of_sight=walls)), encoding="utf-8", newline="\n")
    sid = client.post(f"{base}/scenes", json={"source": f"maps/{name}"}, headers=auth(t["dm"])).json()["id"]
    client.post(f"{base}/table/activate", json={"scene": sid}, headers=auth(t["dm"]))
    client.patch(f"{base}/scenes/{sid}", json={"vision": "dynamic", "light": "dark" if dark else "bright"},
                 headers=auth(t["dm"]))
    tb = {**world, "base": base, "sid": sid}
    segs = [((w[0]["x"], w[0]["y"]), (w[1]["x"], w[1]["y"])) for w in walls]
    spot = lambda: (round(rng.uniform(0, 11), 3), round(rng.uniform(0, 7), 3))
    px, py = spot()
    eye = (px + 0.5, py + 0.5)
    if any(LineString(s).distance(LineString([eye, eye])) < 0.01 for s in segs):
        return                                         # on a wall: covered by test_v1
    ch = create(client, t, cid)
    pc = add(client, tb, kind="pc", character=ch["id"], x=px, y=py).json()
    if dark:
        client.patch(f"{base}/tokens/{pc['id']}", json={"vision": {"light": "torch"}}, headers=auth(t["dm"]))
    gobs = [add(client, tb, kind="monster", monster="goblin", x=x, y=y).json() for x, y in (spot() for _ in range(5))]
    got = ids(view(client, tb, "player")) - {pc["id"]}
    reach = 8 if dark else 1e9                         # a torch's dim light: 40 ft
    for g in gobs:
        centres = [(g["x"] + 0.5, g["y"] + 0.5)]
        seen_any = any(clear(eye, c, segs) and math.dist(eye, c) <= reach for c in centres)
        borderline = any(LineString([eye, c]).distance(LineString(s)) < 0.01 for c in centres for s in segs) or \
            any(abs(math.dist(eye, c) - reach) < 0.01 for c in centres)
        if borderline:
            continue
        assert (g["id"] in got) == seen_any, (seed, dark, g)
    for e in events(client, tb, "player"):
        assert e["type"] not in ("token.changed", "token.removed")


def test_gms_can_view_the_table_as_a_player(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=9, y=3).json()
    settings_(client, dungeon, vision="dynamic")
    pid = dungeon["members"]["player_user"]
    url = f"{dungeon['base']}/table?as={pid}"
    v = client.get(url, headers=auth(dungeon["tokens"]["dm"])).json()
    assert v == {**view(client, dungeon, "player"), "as": pid}
    assert gob["id"] not in ids(v) and "walls" not in v["scene"]
    assert client.get(url, headers=auth(dungeon["tokens"]["player2"])).status_code == 403
    dm = dungeon["members"]["dungeonmaster"]
    assert client.get(f"{dungeon['base']}/table?as={dm}", headers=auth(dungeon["tokens"]["dm"])).status_code == 404
    assert client.get(f"{dungeon['base']}/table?as=999", headers=auth(dungeon["tokens"]["dm"])).status_code == 404
