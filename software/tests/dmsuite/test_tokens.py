"""T2.5-T2.7: tokens, their projection for players, moving them, pings and drawings."""
import json

import pytest
from hypothesis import given, settings as hsettings, strategies as st, HealthCheck

from dmsuite.table.tokens import health_word, project_token, square_distance
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_scenes import png, uvtt


@pytest.fixture
def table(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    m = campaigns_root / "vale" / "maps"
    m.mkdir()
    (m / "camp.dd2vtt").write_text(json.dumps(uvtt(cols=10, rows=8, ppg=20)), encoding="utf-8", newline="\n")
    base = f"/api/campaigns/{cid}"
    sid = client.post(f"{base}/scenes", json={"source": "maps/camp.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    client.post(f"{base}/table/activate", json={"scene": sid}, headers=auth(t["dm"]))
    members = {m["username"]: m["user_id"] for m in client.get(base, headers=auth(t["dm"])).json()["members"]}
    return {**world, "base": base, "sid": sid, "members": members}


def add(client, tb, role="dm", **body):
    body = {"scene": tb["sid"], "x": 1, "y": 1, **body}
    return client.post(f"{tb['base']}/tokens", json=body, headers=auth(tb["tokens"][role]))


def view(client, tb, role):
    return client.get(f"{tb['base']}/table", headers=auth(tb["tokens"][role])).json()


# --- pure helpers ------------------------------------------------------------------------------------
def test_health_words():
    assert [health_word(h, 20) for h in (20, 19, 10, 1, 0, -3)] == ["unhurt", "hurt", "bloodied", "bloodied", "down", "down"]
    assert health_word(5, 0) is None and health_word(None, 10) is None


def test_square_distance_rules():
    assert square_distance(3, 3, "five") == 3 and square_distance(3, 3, "alternating") == 4
    assert square_distance(4, 1, "alternating") == 4 and square_distance(0, 0, "five") == 0
    assert square_distance(-2, 5, "five") == 5


def test_projection_drops_numbers():
    tok = {"id": 1, "kind": "monster", "name": "Goblin", "hp": 3, "hp_max": 7, "temp_hp": 0, "ac": 15,
           "monster": "goblin", "hidden": False, "layer": "token", "x": 0, "y": 0, "size": 1, "conditions": []}
    p = project_token(tok, gm=False)
    assert p["health"] == "bloodied" and not {"hp", "hp_max", "ac", "monster", "temp_hp"} & set(p)
    assert project_token({**tok, "hidden": True}, gm=False) is None
    assert project_token({**tok, "layer": "gm"}, gm=False) is None
    assert project_token({**tok, "hidden": True}, gm=True)["hp"] == 3


# --- adding tokens -------------------------------------------------------------------------------------
def test_add_monster_from_the_compendium(table, client):
    r = add(client, table, kind="monster", monster="goblin")
    assert r.status_code == 200, r.text
    g = r.json()
    assert (g["name"], g["hp"], g["hp_max"], g["ac"], g["size"]) == ("Goblin", 7, 7, 15, 1)
    assert add(client, table, kind="monster", monster="goblin").json()["name"] == "Goblin 2"
    ogre = add(client, table, kind="monster", monster="ogre", x=3, y=3).json()
    assert ogre["size"] == 2
    assert add(client, table, kind="monster", monster="no-such-thing").status_code == 404


def test_add_pc_reads_the_sheet(table, client):
    ch = create(client, table["tokens"], table["cid"])
    r = add(client, table, kind="pc", character=ch["id"])
    assert r.status_code == 200, r.text
    tok = r.json()
    assert tok["name"] == ch["sheet"]["name"] and tok["hp"] == ch["derived"]["max_hp"] and tok["ac"] == ch["derived"]["ac"]
    assert tok["controllers"] == [table["members"]["player_user"]]
    mine = [x for x in view(client, table, "player")["tokens"] if x["kind"] == "pc"][0]
    assert mine["hp"] == tok["hp"]                                            # PCs' numbers are shown
    assert add(client, table, kind="pc", character=99999).status_code == 404


def test_add_refuses(table, client):
    assert add(client, table, role="player", kind="marker", name="x").status_code == 403
    assert add(client, table, kind="marker", name="x", x=99).status_code == 422
    assert add(client, table, kind="marker", name="").status_code == 422
    assert add(client, table, kind="dragon", name="x").status_code == 422
    assert add(client, table, kind="marker", name="x", scene=99999).status_code == 404


# --- what players receive ------------------------------------------------------------------------------
def test_hidden_and_gm_layer_tokens_never_reach_players(table, client):
    g = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    trap = add(client, table, kind="marker", name="Pit trap", layer="gm").json()
    seen = add(client, table, kind="monster", monster="goblin", x=4).json()
    for role in ("player", "spectator"):
        v = view(client, table, role)
        assert [x["id"] for x in v["tokens"]] == [seen["id"]]
        assert v["tokens"][0]["health"] == "unhurt" and "hp" not in v["tokens"][0]
    client.patch(f"{table['base']}/tokens/{g['id']}", json={"x": 2}, headers=auth(table["tokens"]["dm"]))
    client.patch(f"{table['base']}/tokens/{seen['id']}", json={"hp": 2}, headers=auth(table["tokens"]["dm"]))
    events = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    text = json.dumps(events)
    assert f'"id": {g["id"]}' not in text and f'"id": {trap["id"]}' not in text and "Pit trap" not in text
    assert '"hp"' not in text and '"bloodied"' not in text           # players get notices, then fetch (K1)
    assert any(e["type"] == "table.changed" for e in events)
    client.patch(f"{table['base']}/tokens/{g['id']}", json={"hidden": False}, headers=auth(table["tokens"]["dm"]))
    assert g["id"] in [x["id"] for x in view(client, table, "player")["tokens"]]
    gm_events = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
    assert all(e["audience"] != "players" for e in gm_events)               # GMs get their own versions only


def test_tokens_only_on_the_scene_a_player_is_shown(table, client, campaigns_root):
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=auth(table["tokens"]["dm"])).json()["id"]
    add(client, table, kind="marker", name="Elsewhere", scene=b)
    assert view(client, table, "player")["tokens"] == []
    assert len(client.get(f"{table['base']}/table?scene={b}", headers=auth(table["tokens"]["dm"])).json()["tokens"]) == 1


@hsettings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=st.lists(st.tuples(st.sampled_from(["add", "hide", "show", "hp", "move", "gm", "remove"]),
                              st.integers(0, 4), st.integers(0, 9)), min_size=1, max_size=12))
def test_property_players_never_see_hidden_ids_or_monster_hp(table, client, ops):
    dm = auth(table["tokens"]["dm"])
    ids, hidden_ever, ever_shown = [], set(), set()
    for op, i, n in ops:
        if op == "add" or not ids:
            tok = add(client, table, kind="monster", monster="goblin", hidden=bool(n % 2)).json()
            ids.append(tok["id"])
            (hidden_ever if n % 2 else ever_shown).add(tok["id"])
            continue
        tid = ids[i % len(ids)]
        url = f"{table['base']}/tokens/{tid}"
        if op == "hide":
            client.patch(url, json={"hidden": True}, headers=dm)
        elif op == "show":
            client.patch(url, json={"hidden": False, "layer": "token"}, headers=dm)
            ever_shown.add(tid)
        elif op == "hp":
            client.patch(url, json={"hp": n}, headers=dm)
        elif op == "move":
            client.patch(url, json={"x": n % 9, "y": n % 7}, headers=dm)
        elif op == "gm":
            client.patch(url, json={"layer": "gm"}, headers=dm)
        else:
            client.delete(url, headers=dm)
            ids.remove(tid)
    v = view(client, table, "player")
    for tok in v["tokens"]:
        assert not {"hp", "hp_max", "ac", "monster"} & set(tok)
    events = client.get(f"{table['base']}/events?limit=500", headers=auth(table["tokens"]["player"])).json()
    for e in events:
        tok = e["payload"].get("token") or {}
        assert not {"hp", "hp_max", "ac", "monster"} & set(tok)
    sent = {e["payload"].get("token", {}).get("id") for e in events} | {e["payload"].get("id") for e in events}
    assert not (hidden_ever - ever_shown) & sent           # hidden from the start and never shown: never sent
    gm = {x["id"]: x for x in view(client, table, "dm")["tokens"]}
    assert {x["id"] for x in v["tokens"]} == {i for i, x in gm.items() if not x["hidden"] and x["layer"] == "token"}


# --- moving and editing ---------------------------------------------------------------------------------
def test_players_move_only_what_they_control(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=5).json()
    p = auth(table["tokens"]["player"])
    assert client.patch(f"{table['base']}/tokens/{pc['id']}", json={"x": 2, "y": 3}, headers=p).status_code == 200
    assert client.patch(f"{table['base']}/tokens/{pc['id']}", json={"hidden": True}, headers=p).status_code == 403
    assert client.patch(f"{table['base']}/tokens/{gob['id']}", json={"x": 2}, headers=p).status_code == 403
    assert client.patch(f"{table['base']}/tokens/{pc['id']}", json={"x": 2}, headers=auth(table["tokens"]["spectator"])).status_code == 403
    assert client.patch(f"{table['base']}/tokens/{pc['id']}", json={"x": 9.5}, headers=p).status_code == 422
    assert client.patch(f"{table['base']}/tokens/{pc['id']}", json={"x": -1}, headers=p).status_code == 422
    client.patch(f"{table['base']}/tokens/{gob['id']}", json={"controllers": [table["members"]["player_user"]]},
                 headers=auth(table["tokens"]["dm"]))
    assert client.patch(f"{table['base']}/tokens/{gob['id']}", json={"x": 6}, headers=p).status_code == 200


def test_hidden_token_is_404_for_players(table, client):
    g = add(client, table, kind="monster", monster="goblin", hidden=True,
            controllers=[table["members"]["player_user"]]).json()
    assert client.patch(f"{table['base']}/tokens/{g['id']}", json={"x": 2},
                        headers=auth(table["tokens"]["player"])).status_code == 404


def test_damage_and_healing(table, client):
    g = add(client, table, kind="monster", monster="goblin").json()
    url = f"{table['base']}/tokens/{g['id']}/damage"
    dm = auth(table["tokens"]["dm"])
    client.patch(f"{table['base']}/tokens/{g['id']}", json={"temp_hp": 2}, headers=dm)
    assert client.post(url, json={"amount": 4}, headers=dm).json()["hp"] == 5       # 2 to temp HP, 2 to HP
    assert client.post(url, json={"amount": -10}, headers=dm).json()["hp"] == 7     # healing stops at max
    assert client.post(url, json={"amount": 50}, headers=dm).json()["hp"] == 0
    assert client.post(url, json={"amount": 1}, headers=auth(table["tokens"]["player"])).status_code == 403
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    r = client.post(f"{table['base']}/tokens/{pc['id']}/damage", json={"amount": 5}, headers=auth(table["tokens"]["player"]))
    assert r.status_code == 200 and r.json()["hp"] == pc["hp"] - 5
    sheet = client.get(f"/api/campaigns/{table['cid']}/characters/{ch['id']}", headers=auth(table["tokens"]["player"])).json()
    assert sheet["sheet"]["hp"]["current"] == pc["hp"] - 5 and sheet["version"] == ch["version"] + 1


def test_conditions_are_checked(table, client):
    g = add(client, table, kind="monster", monster="goblin").json()
    url = f"{table['base']}/tokens/{g['id']}"
    dm = auth(table["tokens"]["dm"])
    assert client.patch(url, json={"conditions": ["prone", "poisoned"]}, headers=dm).json()["conditions"] == ["poisoned", "prone"]
    assert client.patch(url, json={"conditions": ["sleepy"]}, headers=dm).status_code == 422
    assert view(client, table, "player")["tokens"][0]["conditions"] == ["poisoned", "prone"]


def test_delete_token(table, client):
    g = add(client, table, kind="monster", monster="goblin").json()
    assert client.delete(f"{table['base']}/tokens/{g['id']}", headers=auth(table["tokens"]["player"])).status_code == 403
    assert client.delete(f"{table['base']}/tokens/{g['id']}", headers=auth(table["tokens"]["dm"])).status_code == 200
    assert view(client, table, "player")["tokens"] == []
    ev = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()[-1]
    assert ev["type"] == "table.changed" and ev["payload"] == {}


# --- drawings ------------------------------------------------------------------------------------------
def test_drawings(table, client):
    url = f"{table['base']}/scenes/{table['sid']}/drawings"
    line = {"points": [[1, 1], [2, 2], [3, 1]], "color": "#ff0000", "width": 0.1}
    d = client.post(url, json=line, headers=auth(table["tokens"]["player"])).json()
    secret = client.post(url, json={**line, "layer": "gm"}, headers=auth(table["tokens"]["dm"])).json()
    assert client.post(url, json={**line, "layer": "gm"}, headers=auth(table["tokens"]["player"])).status_code == 403
    assert client.post(url, json={**line, "points": [[1, 1]] * 3000}, headers=auth(table["tokens"]["dm"])).status_code == 422
    assert client.post(url, json={**line, "color": "url(javascript:x)"}, headers=auth(table["tokens"]["dm"])).status_code == 422
    assert client.post(url, json=line, headers=auth(table["tokens"]["spectator"])).status_code == 403
    assert [x["id"] for x in view(client, table, "player")["drawings"]] == [d["id"]]
    assert len(view(client, table, "dm")["drawings"]) == 2
    assert client.delete(f"{url}/{secret['id']}", headers=auth(table["tokens"]["player"])).status_code == 404
    assert client.delete(f"{url}/{d['id']}", headers=auth(table["tokens"]["codm"])).status_code == 200
    assert client.delete(url, headers=auth(table["tokens"]["dm"])).status_code == 200
    assert view(client, table, "dm")["drawings"] == []


def test_ruler_rule_is_sent(table, client, campaigns_root):
    assert view(client, table, "player")["diagonals"] == "five"
    y = campaigns_root / "vale" / "campaign.yaml"
    y.write_text(y.read_text(encoding="utf-8") + "diagonals: alternating\n", encoding="utf-8", newline="\n")
    assert view(client, table, "player")["diagonals"] == "alternating"


# --- pings --------------------------------------------------------------------------------------------
def test_points_go_to_those_shown_the_scene_and_are_not_stored(table, client, campaigns_root):
    from tests.dmsuite.test_events_ws import connect
    t, cid = table["tokens"], table["cid"]
    ws_dm, dm, _ = connect(client, t["dm"], cid)
    ws_p, p, _ = connect(client, t["player"], cid)
    try:
        p.send_json({"type": "point", "scene": table["sid"], "x": 2.5, "y": 3, "cid": "a"})
        got = [p.receive_json(), p.receive_json()]
        assert {"type": "point", "scene": table["sid"], "x": 2.5, "y": 3.0,
                "user": table["members"]["player_user"]} in got
        assert dm.receive_json()["type"] == "point"
        p.send_json({"type": "point", "scene": 99999, "x": 1, "y": 1, "cid": "b"})
        assert p.receive_json() == {"type": "error", "cid": "b", "message": "you can only point at the scene you're shown"}
        p.send_json({"type": "point", "scene": table["sid"], "x": "nan", "y": 1, "cid": "c"})
        assert p.receive_json()["type"] == "error"
    finally:
        ws_p.__exit__(None, None, None)
        ws_dm.__exit__(None, None, None)
    assert not [e for e in client.get(f"{table['base']}/events", headers=auth(t["dm"])).json() if e["type"] == "point"]


@hsettings(max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(auds=st.lists(st.sampled_from(["all", "gm", "players", "gm+1", "gm+2", "gm+3", "gm+4", "u:1", "u:2", "u:3"]),
                    min_size=1, max_size=15),
       role=st.sampled_from(["dm", "codm", "player", "spectator"]), uid=st.integers(1, 4))
def test_property_sql_filter_matches_can_see(world, app, auds, role, uid):
    from dmsuite.table.events import Viewer, append, can_see, visible_since
    cid = world["cid"]
    app.state.db.write_sync(lambda s: [append(s, cid, None, "x", {}, a) for a in auds])
    v = Viewer(uid, role)
    with app.state.db.session() as s:
        from sqlalchemy import select
        from dmsuite.storage.models import Event
        from dmsuite.table.events import as_dict
        everything = [as_dict(e) for e in s.scalars(select(Event).where(Event.campaign_id == cid))]
        got = [e["seq"] for e in visible_since(s, cid, 0, v, limit=100000)]
    assert got == sorted(e["seq"] for e in everything if can_see(e["audience"], v))
