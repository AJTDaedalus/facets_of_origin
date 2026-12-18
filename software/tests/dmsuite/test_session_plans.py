"""T4.2: session plans, Markdown files in the pack folder's sessions/ (P4-D2)."""
import os

import pytest
import yaml

from dmsuite.storage.models import Scene
from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap

PLAN = """---
title: The Road North
scenes: [Ford, Nowhere]
encounters: [ford-ambush, lost-encounter]
links: ["[[Mira Holloway]]", "Ghost Entry"]
---
Open at the ford at dusk.

- [ ] Recap last session
- [x] Print the handout
* [ ] Ask about the ledger

Notes after the list.
"""


@pytest.fixture
def plan_world(world, client, app, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "mira.md").write_text(
        "---\nkind: npc\nrole: innkeeper\n---\n# Mira Holloway\nKeeps the inn and a sharp ledger.\n\n"
        "Second paragraph.\n\n:::secret\nShe owes the smugglers.\n:::\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
                                          "book: book\n")
    (folder / "encounters").mkdir()
    (folder / "encounters" / "ford-ambush.yaml").write_text(
        yaml.safe_dump({"name": "Ambush at the Ford", "monsters": [{"slug": "goblin", "count": 3}]}))

    def add_scene(s):
        s.add(Scene(campaign_id=cid, name="Ford", asset="a" * 64, width=100, height=100, grid=10, cols=10, rows=10))
    app.state.db.write_sync(add_scene)
    client.post(f"/api/campaigns/{cid}/sessions", json={"title": "The Road North"}, headers=auth(t["dm"]))
    return {**world, "folder": folder}


def plan_url(cid, n=1, rest=""):
    return f"/api/campaigns/{cid}/sessions/{n}/plan{rest}"


def put(client, t, cid, text=PLAN, n=1, who="dm"):
    return client.put(plan_url(cid, n), json={"text": text}, headers=auth(t[who]))


def get(client, t, cid, n=1, who="dm"):
    return client.get(plan_url(cid, n), headers=auth(t[who]))


def tick(client, t, cid, text, done=True, who="dm", n=1):
    return client.post(plan_url(cid, n, "/ticks"), json={"text": text, "done": done}, headers=auth(t[who]))


def test_missing_plan_is_404_and_listing_says_so(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    assert get(client, t, cid).status_code == 404
    assert client.get(f"/api/campaigns/{cid}/sessions", headers=auth(t["dm"])).json()[0]["plan"] is False


def test_plan_for_a_session_that_doesnt_exist(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    assert put(client, t, cid, n=7).status_code == 404
    assert get(client, t, cid, n=7).status_code == 404


def test_write_then_read_writes_the_file(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    assert put(client, t, cid).status_code == 200
    assert (plan_world["folder"] / "sessions" / "1.md").read_text() == PLAN
    assert not [p for p in (plan_world["folder"] / "sessions").iterdir() if p.name.startswith(".")]
    p = get(client, t, cid).json()
    assert p["text"] == PLAN and p["title"] == "The Road North"
    assert client.get(f"/api/campaigns/{cid}/sessions", headers=auth(t["dm"])).json()[0]["plan"] is True


def test_checklist_from_task_lines(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    p = get(client, t, cid).json()
    assert p["checklist"] == [{"text": "Recap last session", "done": False},
                              {"text": "Print the handout", "done": True},
                              {"text": "Ask about the ledger", "done": False}]


def test_scenes_resolve_by_name_and_missing_ones_are_reported(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    p = get(client, t, cid).json()
    ford, nowhere = p["scenes"]
    assert ford["name"] == "Ford" and isinstance(ford["id"], int)
    assert nowhere == {"name": "Nowhere", "id": None}
    assert any("Nowhere" in x for x in p["problems"])


def test_encounters_resolve_with_their_rating(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    found, lost = get(client, t, cid).json()["encounters"]
    assert found["slug"] == "ford-ambush" and found["name"] == "Ambush at the Ford"
    assert found["total_xp"] == 150 and "rating" in found and found["monsters"][0]["slug"] == "goblin"
    assert lost == {"slug": "lost-encounter", "missing": True}


def test_links_give_npc_quick_references(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    p = get(client, t, cid).json()
    mira, ghost = p["links"]
    assert mira["path"] == "mira" and mira["title"] == "Mira Holloway" and mira["kind"] == "npc"
    assert mira["summary"] == "Keeps the inn and a sharp ledger."
    assert mira["front"]["role"] == "innkeeper"
    assert mira["secrets"] == ["She owes the smugglers.\n"]
    assert ghost == {"target": "Ghost Entry", "path": None}
    assert any("Ghost Entry" in x for x in p["problems"])


def test_book_text_isnt_copied_into_the_plan_file(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    get(client, t, cid)
    assert "sharp ledger" not in (plan_world["folder"] / "sessions" / "1.md").read_text()


def test_ticks_are_live_state_and_survive_edits(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    assert tick(client, t, cid, "Recap last session").status_code == 200
    assert tick(client, t, cid, "Print the handout", done=False).status_code == 200
    put(client, t, cid, PLAN.replace("Notes after the list.", "New notes.\n- [ ] A new item"))
    items = {c["text"]: c["done"] for c in get(client, t, cid).json()["checklist"]}
    assert items == {"Recap last session": True, "Print the handout": False, "Ask about the ledger": False,
                     "A new item": False}
    assert "- [ ] Recap last session" in (plan_world["folder"] / "sessions" / "1.md").read_text()


def test_tick_needs_an_item_in_the_list(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    assert tick(client, t, cid, "Something else").status_code == 422


@pytest.mark.parametrize("who", ["player", "spectator", "outsider"])
def test_players_cant_read_write_or_tick(plan_world, client, who):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid)
    assert get(client, t, cid, who=who).status_code == 403
    assert put(client, t, cid, who=who).status_code == 403
    assert tick(client, t, cid, "Recap last session", who=who).status_code == 403


def test_codm_may_write_a_plan(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    assert put(client, t, cid, who="codm").status_code == 200


@pytest.mark.parametrize("text", ["---\nscenes: [unclosed\n---\nx\n", "---\n- a list\n---\nx\n",
                                  "---\nscenes: Ford\n---\n", "---\nencounters: [{a: 1}]\n---\n",
                                  "---\ntitle: [1, 2]\n---\n", "x" * 200_001])
def test_bad_plans_are_refused(plan_world, client, text):
    t, cid = plan_world["tokens"], plan_world["cid"]
    assert put(client, t, cid, text).status_code == 422
    assert not (plan_world["folder"] / "sessions" / "1.md").exists()


def test_a_plan_without_front_matter_is_fine(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    put(client, t, cid, "Just notes.\n- [ ] one\n")
    p = get(client, t, cid).json()
    assert p["scenes"] == [] and p["encounters"] == [] and p["links"] == [] and len(p["checklist"]) == 1


def test_a_hand_edited_broken_file_is_reported(plan_world, client):
    t, cid = plan_world["tokens"], plan_world["cid"]
    (plan_world["folder"] / "sessions").mkdir()
    (plan_world["folder"] / "sessions" / "1.md").write_text("---\nscenes: [oops\n---\n- [ ] still here\n")
    p = get(client, t, cid).json()
    assert p["problems"] and p["checklist"] == [{"text": "still here", "done": False}]


def test_sessions_folder_pointing_out_of_the_campaign_is_refused(plan_world, client, tmp_path):
    t, cid = plan_world["tokens"], plan_world["cid"]
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    os.symlink(outside, plan_world["folder"] / "sessions")
    assert put(client, t, cid).status_code == 409
    assert not list(outside.iterdir())
    (outside / "1.md").write_text("- [ ] sneaky\n")
    assert get(client, t, cid).status_code == 409


def test_demo_campaign_in_the_repo_is_read_only(client, campaigns_root):
    dm = bootstrap(client)
    cid = client.post("/api/campaigns", json={"folder": str(DEMO_ROOT / "lantern_road")},
                      headers=auth(dm)).json()["id"]
    t = {"dm": dm}
    client.post(f"/api/campaigns/{cid}/sessions", json={"title": "x"}, headers=auth(dm))
    assert put(client, t, cid, "- [ ] a\n").status_code == 409
