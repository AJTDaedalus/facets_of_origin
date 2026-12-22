"""T5.3: a scene exported as Universal VTT (DECISIONS P5-D2)."""
import base64
import io
import json

import pytest
from PIL import Image

from dmsuite.table.scenes import export_uvtt, read_dd2vtt
from dmsuite.table import walls as W
from mapgen.export import uvtt_problems
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_scenes import png, uvtt

WALLS = {"line_of_sight": [[{"x": 0, "y": 0}, {"x": 4, "y": 0}, {"x": 4, "y": 3}]],
         "portals": [{"position": {"x": 2, "y": 3}, "bounds": [{"x": 1.5, "y": 3}, {"x": 2.5, "y": 3}],
                      "rotation": 0, "closed": True, "freestanding": False}],
         "lights": [{"position": {"x": 1, "y": 1}, "range": 4, "intensity": 1, "color": "ffffaa00", "shadows": True}]}


def shape(w: dict):
    segs = sorted((tuple(s["a"]), tuple(s["b"]), s["kind"], s["closed"]) for s in w["segments"])
    lights = sorted((l["x"], l["y"], l["dim"], l["bright"], l["color"]) for l in w["lights"])
    return segs, lights


@pytest.fixture
def scene(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    m = campaigns_root / "vale" / "maps"
    m.mkdir()
    (m / "crypt.dd2vtt").write_text(json.dumps(uvtt(cols=5, rows=4, ppg=50, **WALLS)), encoding="utf-8", newline="\n")
    (m / "plain.jpg").write_bytes(_jpg(200, 100))
    base = f"/api/campaigns/{cid}"
    sid = client.post(f"{base}/scenes", json={"source": "maps/crypt.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    return {**world, "base": base, "sid": sid, "maps": m}


def _jpg(w, h):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 60, 80)).save(buf, "JPEG")
    return buf.getvalue()


def export(client, tb, sid=None, role="dm"):
    return client.get(f"{tb['base']}/scenes/{sid or tb['sid']}/export.dd2vtt", headers=auth(tb["tokens"][role]))


def test_export_round_trips_walls_doors_and_lights(client, scene):
    r = export(client, scene)
    assert r.status_code == 200, r.text
    assert "attachment" in r.headers["content-disposition"] and "crypt.dd2vtt" in r.headers["content-disposition"]
    d = r.json()
    assert uvtt_problems(d) == []
    again = read_dd2vtt(r.content)
    tb = client.get(f"{scene['base']}/scenes", headers=auth(scene["tokens"]["dm"])).json()
    stored = [s for s in tb if s["id"] == scene["sid"]][0]["walls"]
    assert shape(W.normalize(again.walls)) == shape(stored)
    assert (again.cols, again.rows, again.grid) == (5, 4, 50)


def test_export_keeps_the_door_as_it_stands(client, scene):
    w = client.get(f"{scene['base']}/scenes", headers=auth(scene["tokens"]["dm"])).json()[0]["walls"]
    did = [s["id"] for s in w["segments"] if s["kind"] == "door"][0]
    assert client.post(f"{scene['base']}/scenes/{scene['sid']}/doors/{did}", json={"closed": False},
                       headers=auth(scene["tokens"]["dm"])).status_code == 200
    d = export(client, scene).json()
    assert [p["closed"] for p in d["portals"]] == [False]


def test_export_of_gm_edits(client, scene):
    tok = auth(scene["tokens"]["dm"])
    r = client.post(f"{scene['base']}/scenes/{scene['sid']}/walls", headers=tok, json={"edits": [
        {"op": "add", "a": [0, 3], "b": [1, 3], "kind": "window"},
        {"op": "add", "a": [3, 1], "b": [3, 2], "kind": "door", "secret": True},
        {"op": "add_light", "x": 2, "y": 2, "dim": 30, "bright": 10, "color": "#ff0000"}]})
    assert r.status_code == 200, r.text
    d = export(client, scene).json()
    assert uvtt_problems(d) == []
    # UVTT has no window or secret door: both stay walls, as mapgen writes them
    assert len(d["portals"]) == 1
    assert [{"x": 0, "y": 3}, {"x": 1, "y": 3}] in d["line_of_sight"]
    assert [{"x": 3, "y": 1}, {"x": 3, "y": 2}] in d["line_of_sight"]
    red = [l for l in d["lights"] if l["color"] == "ffff0000"][0]
    assert red["range"] == 6 and red["position"] == {"x": 2, "y": 2}


def test_export_of_a_plain_image_has_no_walls_and_a_png(client, scene):
    tok = auth(scene["tokens"]["dm"])
    sid = client.post(f"{scene['base']}/scenes", json={"source": "maps/plain.jpg", "grid": 50}, headers=tok).json()["id"]
    d = export(client, scene, sid).json()
    assert d["line_of_sight"] == [] and d["portals"] == [] and d["lights"] == []
    assert uvtt_problems(d) == []
    assert base64.b64decode(d["image"])[:4] == b"\x89PNG"


@pytest.mark.parametrize("role", ["player", "spectator", "outsider"])
def test_export_is_gm_only(client, scene, role):
    assert export(client, scene, role=role).status_code in (403, 404)


def test_export_of_a_scene_in_another_campaign_is_404(client, scene):
    other = [c["id"] for c in client.get("/api/campaigns", headers=auth(scene["tokens"]["dm"])).json()
             if c["id"] != scene["cid"]][0]
    r = client.get(f"/api/campaigns/{other}/scenes/{scene['sid']}/export.dd2vtt", headers=auth(scene["tokens"]["dm"]))
    assert r.status_code == 404


def test_export_uvtt_unit():
    w = W.normalize(WALLS)
    d = export_uvtt(png(250, 200), 50, w)
    assert uvtt_problems(d) == []
    assert d["portals"][0]["position"] == {"x": 2.0, "y": 3.0}
    assert d["lights"][0]["range"] == 4 and d["lights"][0]["color"] == "ffffaa00"


def test_m6_a_light_keeps_its_dim_radius_and_bright_comes_back_at_half(client, scene):
    """UVTT has one range per light: the dim radius survives, bright reads back as half of it."""
    tok = auth(scene["tokens"]["dm"])
    client.post(f"{scene['base']}/scenes/{scene['sid']}/walls", headers=tok, json={"edits": [
        {"op": "add_light", "x": 2, "y": 2, "dim": 30, "bright": 10, "color": "#ff0000"}]})
    again = W.normalize(read_dd2vtt(export(client, scene).content).walls)
    red = [l for l in again["lights"] if l["color"] == "#ff0000"][0]
    assert (red["dim"], red["bright"]) == (30, 15)
