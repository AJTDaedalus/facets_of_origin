"""Regression tests for docs/REVIEW_dmsuite_p2_scenes.md (S1-S12)."""
import io
import json

import numpy as np
import pytest
from PIL import Image

from dmsuite.table.scenes import SceneFileError, clean_image, read_dd2vtt
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_scenes import ids, maps, png, uvtt  # noqa: F401  (fixture)


@pytest.mark.parametrize("source", ["maps/a\0b.png", "maps/" + "x" * 260 + ".png"])
def test_s1_odd_paths_are_404(maps, client, source):
    t, cid, base = ids(maps)
    assert client.post(f"{base}/scenes", json={"source": source, "grid": 70}, headers=auth(t["dm"])).status_code == 404


def test_s2_deep_json_is_refused():
    deep = b'{"resolution": ' + b"[" * 200000 + b"]" * 200000 + b"}"
    with pytest.raises(SceneFileError):
        read_dd2vtt(deep)


def test_s3_sixteen_bit_images_keep_their_tones():
    arr = (np.arange(64 * 64, dtype=np.uint16).reshape(64, 64) * 16)
    buf = io.BytesIO()
    Image.fromarray(arr, "I;16").save(buf, "PNG")
    out = Image.open(io.BytesIO(clean_image(buf.getvalue()).data))
    px = np.asarray(out.convert("L"))
    assert px.min() < 10 and px.max() > 200 and len(np.unique(px)) > 100


def test_s4_pixel_count_is_capped():
    buf = io.BytesIO()
    Image.new("1", (8000, 8000)).save(buf, "PNG")
    with pytest.raises(SceneFileError, match="pixels"):
        clean_image(buf.getvalue())


def test_s8_symlinks_into_hidden_folders_are_not_listed_or_imported(maps, client, campaigns_root):
    t, cid, base = ids(maps)
    m = campaigns_root / "vale" / "maps"
    (m / "sneaky.png").symlink_to(m / ".hidden" / "x.png")
    (m / "away.png").symlink_to(campaigns_root / "vale" / "outside.png")
    paths = [x["path"] for x in client.get(f"{base}/map-library", headers=auth(t["dm"])).json()]
    assert "maps/sneaky.png" not in paths and "maps/away.png" not in paths
    assert client.post(f"{base}/scenes", json={"source": "maps/sneaky.png", "grid": 70}, headers=auth(t["dm"])).status_code == 404


def test_s9_walls_are_normalised():
    junk = {"x": 1, "y": 2, "evil": "x" * 1000, "nested": [[[[1]]]]}
    d = uvtt(line_of_sight=[[junk, {"x": 3, "y": 4}], "not a line", [{"x": "a", "y": 1}, {"x": 1, "y": 1}]],
             portals=[{"position": {"x": 1, "y": 1}, "bounds": [{"x": 0, "y": 1}, {"x": 2, "y": 1}],
                       "rotation": 0, "closed": True, "freestanding": False, "junk": "x" * 1000}, 5],
             lights=[{"position": {"x": 1, "y": 1}, "range": 4, "intensity": 1, "color": "ffffffff", "shadows": True,
                      "junk": [1] * 100}])
    w = read_dd2vtt(json.dumps(d).encode()).walls
    assert w["line_of_sight"] == [[{"x": 1, "y": 2}, {"x": 3, "y": 4}]]
    assert w["portals"] == [{"position": {"x": 1, "y": 1}, "bounds": [{"x": 0, "y": 1}, {"x": 2, "y": 1}],
                             "rotation": 0, "closed": True, "freestanding": False}]
    assert w["lights"] == [{"position": {"x": 1, "y": 1}, "range": 4, "intensity": 1, "color": "ffffffff", "shadows": True}]


def test_s12_global_change_names_players_with_their_own_scene(maps, client):
    t, cid, base = ids(maps)
    a = client.post(f"{base}/scenes", json={"source": "maps/mapgen/camp.dd2vtt"}, headers=auth(t["dm"])).json()["id"]
    uid = {m["username"]: m["user_id"] for m in client.get(base, headers=auth(t["dm"])).json()["members"]}["player_user"]
    client.post(f"{base}/table/activate", json={"scene": a, "user": uid}, headers=auth(t["dm"]))
    client.post(f"{base}/table/activate", json={"scene": a}, headers=auth(t["dm"]))
    ev = client.get(f"{base}/events", headers=auth(t["spectator"])).json()[-1]
    assert ev["payload"]["unchanged_for"] == [uid]
