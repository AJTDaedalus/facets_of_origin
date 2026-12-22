"""T1.13: the encounter builder."""
import pytest
import yaml

from dmsuite.rules5e import encounters as E
from tests.dmsuite.conftest import DEMO_ROOT, auth, being_read, bootstrap
from tests.dmsuite.test_characters import FIGHTER, create


def test_budget_table_and_difficulty():
    assert E.XP_BUDGET[1] == (50, 75, 100) and E.XP_BUDGET[20] == (6400, 13200, 22000) and len(E.XP_BUDGET) == 20
    b = E.budget([3, 3, 3, 3])
    assert b == {"low": 600, "moderate": 900, "high": 1600}
    assert E.rating(500, b) == "trivial" and E.rating(600, b) == "low" and E.rating(1000, b) == "moderate"
    assert E.rating(1600, b) == "high" and E.rating(5000, b) == "beyond high"
    with pytest.raises(ValueError):
        E.budget([0])
    assert E.budget([]) == {"low": 0, "moderate": 0, "high": 0}


def test_build_save_read_delete(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    for _ in range(3):
        create(client, t, cid)                                     # three level-3 fighters
    body = {"name": "Ambush at the Ford", "monsters": [{"slug": "goblin", "count": 6}, {"slug": "bugbear", "count": 1}],
            "links": ["inn"], "notes": "From the reeds."}
    assert client.put(f"/api/campaigns/{cid}/encounters/ford-ambush", json=body, headers=auth(t["player"])).status_code == 403
    r = client.put(f"/api/campaigns/{cid}/encounters/ford-ambush", json=body, headers=auth(t["codm"]))
    assert r.status_code == 200
    e = client.get(f"/api/campaigns/{cid}/encounters/ford-ambush", headers=auth(t["dm"])).json()
    assert e["total_xp"] == 6 * 50 + 200 and e["party_levels"] == [3, 3, 3]
    assert e["budget"] == {"low": 450, "moderate": 675, "high": 1200} and e["rating"] == "low"
    assert [m["name"] for m in e["monsters"]] == ["Goblin", "Bugbear"]
    saved = yaml.safe_load((campaigns_root / "vale" / "encounters" / "ford-ambush.yaml").read_text(encoding="utf-8"))
    assert saved["monsters"][0] == {"slug": "goblin", "count": 6}
    assert [x["slug"] for x in client.get(f"/api/campaigns/{cid}/encounters", headers=auth(t["dm"])).json()] == ["ford-ambush"]
    assert client.get(f"/api/campaigns/{cid}/encounters", headers=auth(t["player"])).status_code == 403
    assert client.delete(f"/api/campaigns/{cid}/encounters/ford-ambush", headers=auth(t["dm"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}/encounters/ford-ambush", headers=auth(t["dm"])).status_code == 404


def test_party_levels_override(world, client):
    t, cid = world["tokens"], world["cid"]
    body = {"name": "X", "monsters": [{"slug": "goblin", "count": 1}], "party_levels": [5, 5]}
    client.put(f"/api/campaigns/{cid}/encounters/x", json=body, headers=auth(t["dm"]))
    e = client.get(f"/api/campaigns/{cid}/encounters/x", headers=auth(t["dm"])).json()
    assert e["party_levels"] == [5, 5] and e["budget"]["low"] == 1000


@pytest.mark.parametrize("body", [
    {"name": "X", "monsters": [{"slug": "no-such-monster", "count": 1}]},
    {"name": "X", "monsters": [{"slug": "goblin", "count": 0}]},
    {"name": "X", "monsters": [{"slug": "goblin", "count": 1000}]},
    {"name": "", "monsters": []},
    {"name": "X", "monsters": [], "party_levels": [21]},
])
def test_bad_encounters(world, client, body):
    t, cid = world["tokens"], world["cid"]
    assert client.put(f"/api/campaigns/{cid}/encounters/x", json=body, headers=auth(t["dm"])).status_code == 422


def test_bad_slug_and_read_only_demo(world, client):
    t, cid = world["tokens"], world["cid"]
    assert client.put(f"/api/campaigns/{cid}/encounters/..%2Fx", json={"name": "X", "monsters": []},
                      headers=auth(t["dm"])).status_code in (400, 404)
    dm2 = t["dm"]
    did = client.post("/api/campaigns", json={"folder": str(DEMO_ROOT / "lantern_road")}, headers=auth(dm2)).json()["id"]
    assert client.put(f"/api/campaigns/{did}/encounters/x", json={"name": "X", "monsters": []},
                      headers=auth(dm2)).status_code == 409


def test_pack_monsters_count(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    d = campaigns_root / "vale" / "packs"
    d.mkdir()
    (d / "prep.yaml").write_text(yaml.safe_dump({"pack": "prep", "entries": [
        {"kind": "monster", "slug": "mist-wraith", "name": "Mist Wraith", "data": {"challenge_rating": 3, "xp": 700}}]}), encoding="utf-8", newline="\n")
    client.put(f"/api/campaigns/{cid}/encounters/w", json={"name": "W", "monsters": [{"slug": "mist-wraith", "count": 2}],
                                                          "party_levels": [3]}, headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/encounters/w", headers=auth(t["dm"])).json()["total_xp"] == 1400


def test_broken_encounter_file_is_reported(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    d = campaigns_root / "vale" / "encounters"
    d.mkdir()
    (d / "bad.yaml").write_text("monsters: [\n", encoding="utf-8", newline="\n")
    rows = client.get(f"/api/campaigns/{cid}/encounters", headers=auth(t["dm"])).json()
    assert rows[0]["slug"] == "bad" and rows[0]["error"]


def test_a_save_waits_for_someone_reading_the_encounter(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/encounters/ford"
    assert client.put(url, json={"name": "Old", "monsters": []}, headers=auth(t["dm"])).status_code == 200
    path = campaigns_root / "vale" / "encounters" / "ford.yaml"
    with being_read(path):
        r = client.put(url, json={"name": "New", "monsters": []}, headers=auth(t["dm"]))
    assert r.status_code == 200
    assert client.get(url, headers=auth(t["dm"])).json()["name"] == "New"
    assert [p.name for p in path.parent.iterdir()] == ["ford.yaml"]              # no temp file left behind
