"""T0.5: the bundled demo campaign loads and stays generic."""
import yaml

from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap

DEMO = DEMO_ROOT / "lantern_road"


def test_demo_campaign_registers(client):
    dm = bootstrap(client)
    r = client.post("/api/campaigns", json={"folder": str(DEMO)}, headers=auth(dm))
    assert r.status_code == 200 and r.json()["slug"] == "lantern-road-demo"


def test_demo_is_marked_public_and_generic():
    data = yaml.safe_load((DEMO / "campaign.yaml").read_text(encoding="utf-8"))
    assert data["private"] is False and data["system"] == "dnd5e-2014"


def test_demo_book_entries_have_front_matter_and_resolve_links():
    import re
    entries = {p.stem: p.read_text(encoding="utf-8") for p in (DEMO / "book").glob("*.md")}
    assert len(entries) == 3
    for name, text in entries.items():
        assert text.startswith("---\n") and "kind:" in text.split("---")[1], name
        for link in re.findall(r"\[\[([a-z_]+)\]\]", text):
            assert link in entries, (name, link)


def test_demo_map_recipe_renders_its_plan():
    from mapgen.engine import Engine
    from mapgen.recipe import load_recipe
    Engine(load_recipe(DEMO / "maps" / "ruined_cottages.map.yaml"), draft=True).plan()


def test_demo_dungeon_renders_two_rooms_and_one_closed_door(tmp_path):
    """T3.18: the Phase 3 demo dungeon, a draft render as the browser flow makes it."""
    import json
    from mapgen.export import render_recipe
    from dmsuite.table import walls as W
    render_recipe(DEMO / "maps" / "old_cellar.map.yaml", tmp_path, draft=True)
    raw = json.loads((tmp_path / "old_cellar.dd2vtt").read_text(encoding="utf-8"))
    assert raw["resolution"]["map_size"] == {"x": 10.0, "y": 7.0}
    segs = W.normalize(raw)["segments"]
    doors = [s for s in segs if s["kind"] == "door"]
    assert len(doors) == 1 and doors[0]["closed"] and len(segs) > len(doors)
    # in the middle wall, a square wide, between the rooms (the browser flow's sight lines rest on it)
    (ax, ay), (bx, by) = doors[0]["a"], doors[0]["b"]
    assert ax == bx == 5 and sorted([ay, by]) == [3, 4]


def test_demo_dungeon_is_marked_invented():
    head = (DEMO / "maps" / "old_cellar.map.yaml").read_text(encoding="utf-8").split("map:")[0]
    assert "invented" in head and "not canon" in head


def test_demo_session_plan_and_encounter_are_marked_invented_and_resolve(client):
    from tests.dmsuite.conftest import auth, bootstrap
    for f in ("sessions/1.md", "encounters/cottage-goblins.yaml"):
        assert "invented, generic" in (DEMO / f).read_text(encoding="utf-8")
    dm = bootstrap(client)
    cid = client.post("/api/campaigns", json={"folder": str(DEMO)}, headers=auth(dm)).json()["id"]
    client.post(f"/api/campaigns/{cid}/sessions", json={"title": "x"}, headers=auth(dm))
    p = client.get(f"/api/campaigns/{cid}/sessions/1/plan", headers=auth(dm)).json()
    assert p["title"] == "Smoke over the Cottages" and len(p["checklist"]) == 3
    assert [l["path"] for l in p["links"]] == ["mira_holloway", "crossroads_inn"]
    assert p["encounters"][0]["name"] == "Goblins in the Cottages" and p["encounters"][0]["total_xp"] == 100
    assert p["problems"] == ["no scene named 'ruined_cottages'"]        # until the DM imports the map


def test_demo_tables_are_marked_invented_and_roll(client):
    for f in ("tables/names/villagers.yaml", "tables/road_weather.yaml"):
        assert "invented, generic" in (DEMO / f).read_text(encoding="utf-8")
    dm = bootstrap(client)
    cid = client.post("/api/campaigns", json={"folder": str(DEMO)}, headers=auth(dm)).json()["id"]
    rows = {r["id"]: r for r in client.get(f"/api/campaigns/{cid}/rolltables", headers=auth(dm)).json()}
    assert rows["pack/names/villagers"]["ok"] and rows["pack/road_weather"]["ok"]
    assert rows["pack/road_weather"]["problems"] == []
    w = client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(dm)).json()["weather"]
    assert w in ("Clear and cold", "Low cloud and drizzle", "Fog on the road") or \
        (w.startswith("Steady rain, ") and w.endswith(" hours"))
