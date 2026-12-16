"""T1.2: the compendium index, search and filters (SRD only; packs are T1.3)."""
import pytest

from dmsuite.compendium.index import Compendium
from tests.dmsuite.conftest import auth, bootstrap


@pytest.fixture(scope="module")
def comp():
    return Compendium.from_srd()


def test_loads_every_kind(comp):
    kinds = comp.kinds()
    for k in ("monster", "spell", "equipment", "magic-item", "condition", "class", "race", "rule", "feature"):
        assert kinds.get(k, 0) > 0, k
    assert kinds["monster"] == 334 and kinds["condition"] == 15


def test_name_match_ranks_first(comp):
    hits = comp.search("goblin")
    assert hits[0]["slug"] == "goblin" and hits[0]["kind"] == "monster"


def test_prefix_search(comp):
    assert "fireball" in [h["slug"] for h in comp.search("firebal")]


def test_text_search_finds_body_words(comp):
    assert "blinded" in [h["slug"] for h in comp.search("can't see", kind="condition")]


def test_monster_filters(comp):
    hits = comp.search("", kind="monster", cr_min=10, cr_max=10, limit=100)
    assert hits and all(h["cr"] == 10 for h in hits)
    dragons = comp.search("", kind="monster", type="dragon", limit=200)
    assert dragons and all(h["type"] == "dragon" for h in dragons)
    quarter = comp.search("", kind="monster", cr_min=0.25, cr_max=0.25, limit=200)
    assert any(h["slug"] == "goblin" for h in quarter)


def test_spell_filters(comp):
    hits = comp.search("", kind="spell", level=3, school="evocation", cls="wizard", limit=100)
    slugs = {h["slug"] for h in hits}
    assert "fireball" in slugs and "lightning-bolt" in slugs
    assert all(h["level"] == 3 for h in hits)


def test_item_filters(comp):
    rare = comp.search("", kind="magic-item", rarity="rare", limit=500)
    assert rare and all(h["rarity"] == "rare" for h in rare)


def test_get_entry_and_unknown(comp):
    e = comp.get("monster", "goblin")
    assert e["data"]["name"] == "Goblin" and e["source"] == "srd5.1"
    assert comp.get("monster", "no-such-thing") is None


def test_odd_queries_dont_crash(comp):
    for q in ['"', "AND", "a*b(", "NEAR(", "'; drop table", "x" * 500, "   "]:
        comp.search(q)


def test_limit_is_capped(comp):
    assert len(comp.search("", kind="spell", limit=10_000)) <= 200


def test_api(client):
    t = bootstrap(client)
    r = client.get("/api/compendium?q=goblin&kind=monster", headers=auth(t))
    assert r.status_code == 200 and r.json()[0]["slug"] == "goblin"
    assert client.get("/api/compendium/monster/goblin", headers=auth(t)).json()["data"]["xp"] == 50
    assert client.get("/api/compendium/monster/nope", headers=auth(t)).status_code == 404
    assert client.get("/api/compendium?q=goblin").status_code == 401
    assert "Creative Commons" in client.get("/api/compendium/licence", headers=auth(t)).json()["text"]
