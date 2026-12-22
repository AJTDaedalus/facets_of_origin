"""T2.1-T2.3: assets, scenes and the active scene."""
import base64
import io
import json

import pytest
from PIL import Image

from dmsuite.table.scenes import SceneFileError, read_dd2vtt
from tests.dmsuite.conftest import auth


def png(w=140, h=100, color=(90, 120, 80)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, "PNG")
    return buf.getvalue()


def uvtt(cols=2, rows=1.5, ppg=70, image=None, **extra) -> dict:
    d = {"format": 0.3, "resolution": {"map_origin": {"x": 0, "y": 0}, "map_size": {"x": cols, "y": rows},
                                      "pixels_per_grid": ppg},
         "line_of_sight": [[{"x": 0, "y": 0}, {"x": 1, "y": 0}]], "portals": [], "lights": [],
         "image": base64.b64encode(image if image is not None else png(int(cols * ppg), int(rows * ppg))).decode()}
    d.update(extra)
    return d


@pytest.fixture
def maps(world, campaigns_root):
    m = campaigns_root / "vale" / "maps"
    (m / "mapgen").mkdir(parents=True)
    (m / "mapgen" / "camp.dd2vtt").write_text(json.dumps(uvtt()), encoding="utf-8", newline="\n")
    (m / "plain.png").write_bytes(png(280, 210))
    (m / "broken.dd2vtt").write_text("{not json", encoding="utf-8", newline="\n")
    (m / ".hidden").mkdir()
    (m / ".hidden" / "x.png").write_bytes(png())
    (campaigns_root / "vale" / "outside.png").write_bytes(png())
    return world


def ids(world):
    t, cid = world["tokens"], world["cid"]
    return t, cid, f"/api/campaigns/{cid}"


# --- the .dd2vtt reader -------------------------------------------------------------------------------
def test_read_dd2vtt():
    s = read_dd2vtt(json.dumps(uvtt()).encode())
    assert (s.cols, s.rows, s.grid, s.width, s.height) == (2, 1.5, 70, 140, 105)
    assert s.walls["line_of_sight"] == [[{"x": 0, "y": 0}, {"x": 1, "y": 0}]]


@pytest.mark.parametrize("bad", [
    b"{not json", b"[]", json.dumps({"resolution": {}}).encode(),
    json.dumps(uvtt(ppg=0, image=png())).encode(), json.dumps(uvtt(ppg="70", image=png())).encode(),
    json.dumps(uvtt(cols=-1, image=png())).encode(), json.dumps(uvtt(image=b"not an image")).encode(),
    json.dumps({**uvtt(), "image": "%%%"}).encode(),
    json.dumps(uvtt(cols=4, rows=4)).encode().replace(b'"x": 4', b'"x": 40'),
])
def test_read_dd2vtt_refuses_bad_files(bad):
    with pytest.raises(SceneFileError):
        read_dd2vtt(bad)


def test_read_dd2vtt_refuses_a_huge_image():
    big = Image.new("1", (9000, 10))
    buf = io.BytesIO()
    big.save(buf, "PNG")
    with pytest.raises(SceneFileError):
        read_dd2vtt(json.dumps(uvtt(cols=9000 / 70, rows=10 / 70, image=buf.getvalue())).encode())


# --- map library and import ---------------------------------------------------------------------------
def test_map_library_lists_importable_files(maps, client):
    t, cid, base = ids(maps)
    lib = client.get(f"{base}/map-library", headers=auth(t["dm"])).json()
    assert [m["path"] for m in lib] == ["maps/broken.dd2vtt", "maps/mapgen/camp.dd2vtt", "maps/plain.png"]
    for role in ("player", "spectator", "outsider"):
        assert client.get(f"{base}/map-library", headers=auth(t[role])).status_code == 403


def test_import_dd2vtt_and_png(maps, client):
    t, cid, base = ids(maps)
    r = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    sc = r.json()
    assert sc["name"] == "camp" and sc["cols"] == 2 and sc["grid"] == 70 and len(sc["asset"]) == 64
    assert client.post(f"{base}/scenes", json={"source": "maps/plain.png"}, headers=auth(t["dm"])).status_code == 422
    r = client.post(f"{base}/scenes", json={"source": "maps/plain.png", "grid": 70, "name": "Plain"}, headers=auth(t["dm"]))
    assert r.json()["cols"] == 4 and r.json()["rows"] == 3
    assert [s["name"] for s in client.get(f"{base}/scenes", headers=auth(t["dm"])).json()] == ["camp", "Plain"]
    lib = {m["path"]: m for m in client.get(f"{base}/map-library", headers=auth(t["dm"])).json()}
    assert lib["maps/mapgen/camp.dd2vtt"]["imported"] is True


@pytest.mark.parametrize("source", ["maps/broken.dd2vtt", "outside.png", "maps/../outside.png", "/etc/passwd",
                                    "maps/.hidden/x.png", "maps/missing.png", "maps/plain.txt"])
def test_import_refuses(maps, client, source):
    t, cid, base = ids(maps)
    r = client.post(f"{base}/scenes", json={"source": source, "grid": 70}, headers=auth(t["dm"]))
    assert r.status_code in (404, 422), (source, r.status_code)


def test_only_gms_manage_scenes(maps, client):
    t, cid, base = ids(maps)
    assert client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["codm"])).status_code == 200
    for role in ("player", "spectator", "outsider"):
        assert client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"},
                           headers=auth(t[role])).status_code == 403
        assert client.get(f"{base}/scenes", headers=auth(t[role])).status_code == 403


def test_rename_and_delete(maps, client):
    t, cid, base = ids(maps)
    sid = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    assert client.patch(f"{base}/scenes/{sid}", json={"name": "The Camp"}, headers=auth(t["dm"])).json()["name"] == "The Camp"
    assert client.patch(f"{base}/scenes/{sid}", json={"name": ""}, headers=auth(t["dm"])).status_code == 422
    client.post(f"{base}/table/activate", json={"scene": sid}, headers=auth(t["dm"]))
    assert client.delete(f"{base}/scenes/{sid}", headers=auth(t["dm"])).status_code == 200
    assert client.get(f"{base}/table", headers=auth(t["player"])).json()["scene"] is None
    assert client.delete(f"{base}/scenes/{sid}", headers=auth(t["dm"])).status_code == 404


def test_scenes_belong_to_their_campaign(maps, client, campaigns_root):
    t, cid, base = ids(maps)
    sid = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    other = cid + 1
    assert client.patch(f"/api/campaigns/{other}/scenes/{sid}", json={"name": "x"}, headers=auth(t["dm"])).status_code == 404
    assert client.post(f"/api/campaigns/{other}/table/activate", json={"scene": sid}, headers=auth(t["dm"])).status_code == 404


# --- active scene and the per-viewer table -------------------------------------------------------------
def members(client, t, cid):
    return {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}


def test_active_scene_and_player_override(maps, client):
    t, cid, base = ids(maps)
    a = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    b = client.post(f"{base}/scenes", json={"source": "maps/plain.png", "grid": 70}, headers=auth(t["dm"])).json()["id"]
    assert client.get(f"{base}/table", headers=auth(t["player"])).json()["scene"] is None
    assert client.post(f"{base}/table/activate", json={"scene": a}, headers=auth(t["player"])).status_code == 403
    client.post(f"{base}/table/activate", json={"scene": a}, headers=auth(t["dm"]))
    view = client.get(f"{base}/table", headers=auth(t["player"])).json()
    assert view["scene"]["id"] == a and "walls" not in view["scene"]
    uid = members(client, t, cid)["player_user"]
    client.post(f"{base}/table/activate", json={"scene": b, "user": uid}, headers=auth(t["dm"]))
    assert client.get(f"{base}/table", headers=auth(t["player"])).json()["scene"]["id"] == b
    assert client.get(f"{base}/table", headers=auth(t["spectator"])).json()["scene"]["id"] == a
    gm = client.get(f"{base}/table", headers=auth(t["dm"])).json()
    assert gm["scene"]["id"] == a and gm["overrides"] == {str(uid): b}
    assert client.get(f"{base}/table?scene={b}", headers=auth(t["dm"])).json()["scene"]["id"] == b
    assert client.get(f"{base}/table?scene={b}", headers=auth(t["spectator"])).json()["scene"]["id"] == a
    client.post(f"{base}/table/activate", json={"scene": None, "user": uid}, headers=auth(t["dm"]))
    assert client.get(f"{base}/table", headers=auth(t["player"])).json()["scene"]["id"] == a
    evs = client.get(f"{base}/events", headers=auth(t["spectator"])).json()
    assert [e["type"] for e in evs].count("scene.changed") == 1       # the override events went to that player only
    assert client.post(f"{base}/table/activate", json={"scene": a, "user": 99999}, headers=auth(t["dm"])).status_code == 404


def test_assets_only_for_those_shown_them(maps, client):
    t, cid, base = ids(maps)
    a = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()
    b = client.post(f"{base}/scenes", json={"source": "maps/plain.png", "grid": 70}, headers=auth(t["dm"])).json()
    url = lambda h: f"{base}/assets/{h}"
    r = client.get(url(a["asset"]), headers=auth(t["dm"]))
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and "immutable" in r.headers["cache-control"]
    assert client.get(url(a["asset"]), headers=auth(t["player"])).status_code == 404
    client.post(f"{base}/table/activate", json={"scene": a["id"]}, headers=auth(t["dm"]))
    assert client.get(url(a["asset"]), headers=auth(t["player"])).status_code == 200
    assert client.get(url(b["asset"]), headers=auth(t["player"])).status_code == 404
    assert client.get(url(a["asset"]), headers=auth(t["outsider"])).status_code == 403
    assert client.get(url("../../etc/passwd"), headers=auth(t["dm"])).status_code == 404
    assert client.get(url("0" * 64), headers=auth(t["dm"])).status_code == 404


def test_asset_upload(world, client):
    t, cid, base = ids(world)
    r = client.post(f"{base}/assets", content=png(64, 64), headers={**auth(t["dm"]), "content-type": "image/png"})
    assert r.status_code == 200 and len(r.json()["hash"]) == 64
    assert client.post(f"{base}/assets", content=b"<svg/>", headers={**auth(t["dm"]), "content-type": "image/png"}).status_code == 422
    assert client.post(f"{base}/assets", content=png(), headers={**auth(t["player"]), "content-type": "image/png"}).status_code == 403
    big = b"\0" * (21 * 1024 * 1024)
    assert client.post(f"{base}/assets", content=big, headers={**auth(t["dm"]), "content-type": "image/png"}).status_code == 413


def test_the_same_image_is_stored_once(maps, client, settings):
    t, cid, base = ids(maps)
    a = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()
    b = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt", "name": "again"}, headers=auth(t["dm"])).json()
    assert a["asset"] == b["asset"]
    assert len(list((settings.data_dir / "assets").iterdir())) == 1
