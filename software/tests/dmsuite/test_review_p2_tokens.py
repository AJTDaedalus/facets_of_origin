"""Regression tests for docs/REVIEW_dmsuite_p2_tokens.md (K1-K8)."""
import json

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import create
from tests.dmsuite.test_scenes import png
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def player_events(client, tb):
    return client.get(f"{tb['base']}/events?limit=500", headers=auth(tb["tokens"]["player"])).json()


def test_k1_players_get_no_content_from_other_scenes(table, client, campaigns_root):
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    dm = auth(table["tokens"]["dm"])
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=dm).json()["id"]
    add(client, table, kind="marker", name="Secret camp", scene=b)
    client.post(f"{table['base']}/scenes/{b}/drawings", json={"points": [[1, 1], [2, 2]]}, headers=dm)
    text = json.dumps(player_events(client, table))
    assert "Secret camp" not in text and '"points"' not in text
    kinds = {e["type"] for e in player_events(client, table)}
    assert "table.changed" in kinds and not kinds & {"token.changed", "token.removed", "drawing.added"}


def test_k2_hidden_missing_and_elsewhere_look_the_same(table, client, campaigns_root):
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    dm, p = auth(table["tokens"]["dm"]), auth(table["tokens"]["player"])
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=dm).json()["id"]
    hidden = add(client, table, kind="monster", monster="goblin", hidden=True).json()["id"]
    elsewhere = add(client, table, kind="monster", monster="goblin", scene=b).json()["id"]
    for tid in (hidden, elsewhere, 99999):
        assert client.patch(f"{table['base']}/tokens/{tid}", json={"x": 2}, headers=p).status_code == 404
        assert client.post(f"{table['base']}/tokens/{tid}/damage", json={"amount": 1}, headers=p).status_code == 404


def test_k3_spectators_cannot_ping(table, client):
    from tests.dmsuite.test_events_ws import connect
    ws, sock, _ = connect(client, table["tokens"]["spectator"], table["cid"])
    try:
        sock.send_json({"type": "point", "scene": table["sid"], "x": 1, "y": 1, "cid": "a"})
        assert sock.receive_json()["type"] == "error"
    finally:
        ws.__exit__(None, None, None)


def test_k4_each_player_has_their_own_drawing_cap(table, client, monkeypatch):
    from dmsuite.server.routes import table as T
    monkeypatch.setattr(T, "MAX_DRAWINGS_EACH", 2)
    url = f"{table['base']}/scenes/{table['sid']}/drawings"
    line = {"points": [[1, 1], [2, 2]]}
    for _ in range(2):
        assert client.post(url, json=line, headers=auth(table["tokens"]["player"])).status_code == 200
    assert client.post(url, json=line, headers=auth(table["tokens"]["player"])).status_code == 422
    assert client.post(url, json=line, headers=auth(table["tokens"]["dm"])).status_code == 200


def test_k5_deleting_a_character_announces_its_token(table, client):
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    client.delete(f"/api/campaigns/{table['cid']}/characters/{ch['id']}", headers=auth(table["tokens"]["player"]))
    gm = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
    assert {"id": pc["id"], "scene": table["sid"]} in [e["payload"] for e in gm if e["type"] == "token.removed"]
    assert player_events(client, table)[-1]["type"] == "table.changed"
