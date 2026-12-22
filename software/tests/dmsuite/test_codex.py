"""T1.9 and T1.10: the codex reads the setting book in place, links entries, and reveals them piece by piece."""
import os
import time

import pytest

from dmsuite.codex.book import Book, parse_entry
from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap, make_campaign

DEMO_BOOK = DEMO_ROOT / "lantern_road" / "book"


def test_parse_front_matter_title_secrets_and_links():
    text = ("---\nkind: npc\ntags: [innkeeper]\naliases: [Mira]\n---\n# Mira Holloway\n\nRuns [[crossroads_inn]].\n\n"
            ":::secret id=debt\nShe owes the [[missing_wagon|wagon driver]] money.\n:::\n\nMore.\n:::secret\nUnnamed.\n:::\n")
    e = parse_entry("people/mira.md", text)
    assert e.title == "Mira Holloway" and e.kind == "npc" and e.tags == ["innkeeper"] and e.aliases == ["Mira"]
    assert [s.id for s in e.secrets][0] == "debt" and len(e.secrets) == 2
    assert e.secrets[1].id.startswith("s") and len(e.secrets[1].id) == 9
    assert [l.target for l in e.links] == ["crossroads_inn", "missing_wagon"]
    assert "owes" not in e.public_text and "owes" in e.full_text


def test_bad_front_matter_is_reported_not_fatal():
    e = parse_entry("x.md", "---\nkind: [unclosed\n---\n# X\n")
    assert e.title == "X" and e.errors


def test_demo_book_indexes_with_links_and_backlinks():
    b = Book(DEMO_BOOK)
    b.refresh()
    assert set(b.entries) == {"crossroads_inn", "mira_holloway", "missing_wagon"}
    assert b.resolve("Mira Holloway") == "mira_holloway" and b.resolve("crossroads_inn") == "crossroads_inn"
    assert "mira_holloway" in b.backlinks("crossroads_inn")
    assert b.broken_links() == []


def test_broken_links_and_change_detection(tmp_path):
    (tmp_path / "a.md").write_text("# A\nSee [[b]] and [[nowhere]].\n", encoding="utf-8", newline="\n")
    (tmp_path / "b.md").write_text("# B\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path, min_interval=0)
    b.refresh()
    assert b.broken_links() == [("a", "nowhere")]
    (tmp_path / "b.md").unlink()
    assert b.refresh() is True
    assert ("a", "b") in b.broken_links()
    assert b.refresh() is False                                    # nothing changed since


def test_search_respects_visibility(tmp_path):
    (tmp_path / "a.md").write_text("# Alpha\nopen words\n:::secret\nhidden treasure\n:::\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path)
    b.refresh()
    assert [h["path"] for h in b.search("treasure", gm=True)] == ["a"]
    assert b.search("treasure", gm=False, visible={"a": set()}) == []
    assert [h["path"] for h in b.search("open", gm=False, visible={"a": set()})] == ["a"]
    assert b.search("open", gm=False, visible={}) == []


# --- through the API --------------------------------------------------------------------------------
@pytest.fixture
def codex(world, client, campaigns_root):
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "inn.md").write_text(
        "---\nkind: place\n---\n# The Inn\nA warm room. See [[keeper]].\n\n:::secret id=cellar\nA tunnel under the cellar.\n:::\n", encoding="utf-8", newline="\n")
    (folder / "book" / "keeper.md").write_text("---\nkind: npc\n---\n# The Keeper\nKind. Lives at [[inn]].\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n", encoding="utf-8", newline="\n")
    return world


def test_players_see_nothing_until_revealed(codex, client):
    t, cid = codex["tokens"], codex["cid"]
    assert [e["path"] for e in client.get(f"/api/campaigns/{cid}/codex", headers=auth(t["dm"])).json()] == ["inn", "keeper"]
    assert client.get(f"/api/campaigns/{cid}/codex", headers=auth(t["player"])).json() == []
    assert client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["player"])).status_code == 404


def test_reveal_entry_then_secret(codex, client):
    t, cid = codex["tokens"], codex["cid"]
    assert client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={}, headers=auth(t["player"])).status_code == 403
    assert client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={}, headers=auth(t["codm"])).status_code == 200
    e = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["player"])).json()
    assert "warm room" in e["text"] and "tunnel" not in e["text"] and e["secrets"] == []
    assert e["links"] == [{"target": "keeper", "label": "keeper", "resolved": None}]     # keeper still hidden
    client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={"secret": "cellar"}, headers=auth(t["dm"]))
    e = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["player"])).json()
    assert "tunnel" in e["text"]
    gm = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["dm"])).json()
    assert gm["secrets"] == [{"id": "cellar", "revealed": True, "first": "A tunnel under the cellar."}] and gm["revealed"] is True


def test_hide_again(codex, client):
    t, cid = codex["tokens"], codex["cid"]
    client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={}, headers=auth(t["dm"]))
    client.post(f"/api/campaigns/{cid}/codex/inn/hide", json={}, headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["player"])).status_code == 404


def test_reveal_makes_a_table_event(codex, client):
    t, cid = codex["tokens"], codex["cid"]
    client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={}, headers=auth(t["dm"]))
    ev = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["player"])).json()
    assert ev[-1]["type"] == "codex.revealed" and ev[-1]["payload"]["title"] == "The Inn"


def test_player_search_and_backlinks_only_over_revealed(codex, client):
    t, cid = codex["tokens"], codex["cid"]
    client.post(f"/api/campaigns/{cid}/codex/keeper/reveal", json={}, headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/codex-search?q=tunnel", headers=auth(t["player"])).json() == []
    assert client.get(f"/api/campaigns/{cid}/codex-search?q=warm", headers=auth(t["player"])).json() == []
    assert [h["path"] for h in client.get(f"/api/campaigns/{cid}/codex-search?q=tunnel", headers=auth(t["dm"])).json()] == ["inn"]
    keeper = client.get(f"/api/campaigns/{cid}/codex/keeper", headers=auth(t["player"])).json()
    assert keeper["backlinks"] == []                                   # the inn links here but is hidden


def test_status_reports_broken_links_and_orphaned_reveals(codex, client, campaigns_root):
    t, cid = codex["tokens"], codex["cid"]
    client.post(f"/api/campaigns/{cid}/codex/keeper/reveal", json={}, headers=auth(t["dm"]))
    (campaigns_root / "vale" / "book" / "keeper.md").unlink()
    st = client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"])).json()
    assert ["inn", "keeper"] in st["broken_links"] and "keeper" in st["cleared_reveals"]
    assert client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["player"])).status_code == 403


def test_book_path_cannot_point_into_the_public_repo(world, client, campaigns_root):
    from dmsuite.server.config import REPO_ROOT
    t, cid = world["tokens"], world["cid"]
    (campaigns_root / "vale" / "campaign.yaml").write_text(
        f"title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: {REPO_ROOT / 'docs'}\n", encoding="utf-8", newline="\n")
    r = client.get(f"/api/campaigns/{cid}/codex", headers=auth(t["dm"]))
    assert r.status_code == 409


def test_demo_campaign_book_is_allowed(client):
    dm = bootstrap(client)
    cid = client.post("/api/campaigns", json={"folder": str(DEMO_ROOT / "lantern_road")}, headers=auth(dm)).json()["id"]
    assert len(client.get(f"/api/campaigns/{cid}/codex", headers=auth(dm)).json()) == 3
