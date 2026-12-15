"""T0.5: the bundled demo campaign loads and stays generic."""
import yaml

from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap

DEMO = DEMO_ROOT / "lantern_road"


def test_demo_campaign_registers(client):
    dm = bootstrap(client)
    r = client.post("/api/campaigns", json={"folder": str(DEMO)}, headers=auth(dm))
    assert r.status_code == 200 and r.json()["slug"] == "lantern-road-demo"


def test_demo_is_marked_public_and_generic():
    data = yaml.safe_load((DEMO / "campaign.yaml").read_text())
    assert data["private"] is False and data["system"] == "dnd5e-2014"


def test_demo_book_entries_have_front_matter_and_resolve_links():
    import re
    entries = {p.stem: p.read_text() for p in (DEMO / "book").glob("*.md")}
    assert len(entries) == 3
    for name, text in entries.items():
        assert text.startswith("---\n") and "kind:" in text.split("---")[1], name
        for link in re.findall(r"\[\[([a-z_]+)\]\]", text):
            assert link in entries, (name, link)


def test_demo_map_recipe_renders_its_plan():
    from mapgen.engine import Engine
    from mapgen.recipe import load_recipe
    Engine(load_recipe(DEMO / "maps" / "ruined_cottages.map.yaml"), draft=True).plan()
