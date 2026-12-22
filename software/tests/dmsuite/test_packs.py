"""T1.3: private packs in a campaign folder."""
import time

import yaml

from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap, make_campaign, register

WRAITH = {"kind": "monster", "slug": "mist-wraith", "name": "Mist Wraith",
          "data": {"name": "Mist Wraith", "type": "undead", "size": "Medium", "challenge_rating": 3,
                   "armor_class": [{"type": "natural", "value": 13}], "hit_points": 45, "hit_dice": "10d8",
                   "desc": "A shape of cold fog with a drowned sailor's face."}}


def setup_two(client, campaigns_root, entries):
    dm = bootstrap(client)
    a = make_campaign(campaigns_root, "a")
    (a / "packs").mkdir()
    (a / "packs" / "homebrew.yaml").write_text(yaml.safe_dump({"pack": "homebrew", "audience": "all", "entries": entries}), encoding="utf-8", newline="\n")
    b = make_campaign(campaigns_root, "b")
    ca = client.post("/api/campaigns", json={"folder": str(a)}, headers=auth(dm)).json()["id"]
    cb = client.post("/api/campaigns", json={"folder": str(b)}, headers=auth(dm)).json()["id"]
    return dm, ca, cb, a


def test_pack_entry_found_in_its_campaign_only(client, campaigns_root):
    dm, ca, cb, _ = setup_two(client, campaigns_root, [WRAITH])
    hit = client.get(f"/api/campaigns/{ca}/compendium?q=mist wraith", headers=auth(dm)).json()
    assert hit[0]["slug"] == "mist-wraith" and hit[0]["source"] == "pack:homebrew"
    assert client.get(f"/api/campaigns/{cb}/compendium?q=mist wraith", headers=auth(dm)).json() == []
    assert client.get(f"/api/campaigns/{cb}/compendium/monster/mist-wraith", headers=auth(dm)).status_code == 404
    assert client.get("/api/compendium?q=mist wraith", headers=auth(dm)).json() == []


def test_pack_entry_replaces_srd_entry(client, campaigns_root):
    goblin = {"kind": "monster", "slug": "goblin", "name": "Goblin",
              "data": {"name": "Goblin", "challenge_rating": 1, "type": "humanoid", "desc": "Tougher here."}}
    dm, ca, cb, _ = setup_two(client, campaigns_root, [goblin])
    a = client.get(f"/api/campaigns/{ca}/compendium/monster/goblin", headers=auth(dm)).json()
    b = client.get(f"/api/campaigns/{cb}/compendium/monster/goblin", headers=auth(dm)).json()
    assert a["source"] == "pack:homebrew" and a["data"]["challenge_rating"] == 1
    assert b["source"] == "srd5.1"
    hits = client.get(f"/api/campaigns/{ca}/compendium?q=goblin&kind=monster", headers=auth(dm)).json()
    assert [h["source"] for h in hits if h["slug"] == "goblin"] == ["pack:homebrew"]


def test_pack_errors_are_reported_not_fatal(client, campaigns_root):
    bad = [WRAITH, {"kind": "dragonish", "slug": "x", "name": "X", "data": {}},
           {"kind": "spell", "slug": "Bad Slug!", "name": "Y", "data": {}},
           {"kind": "spell", "slug": "no-name", "data": {}}]
    dm, ca, _, _ = setup_two(client, campaigns_root, bad)
    packs = client.get(f"/api/campaigns/{ca}/packs", headers=auth(dm)).json()
    assert packs[0]["entries"] == 1 and len(packs[0]["errors"]) == 3
    assert any("kind" in e for e in packs[0]["errors"])


def test_unreadable_pack_file(client, campaigns_root):
    dm = bootstrap(client)
    a = make_campaign(campaigns_root, "a")
    (a / "packs").mkdir()
    (a / "packs" / "broken.yaml").write_text("entries: [\n", encoding="utf-8", newline="\n")
    ca = client.post("/api/campaigns", json={"folder": str(a)}, headers=auth(dm)).json()["id"]
    packs = client.get(f"/api/campaigns/{ca}/packs", headers=auth(dm)).json()
    assert packs[0]["errors"] and client.get(f"/api/campaigns/{ca}/compendium?q=goblin", headers=auth(dm)).status_code == 200


def test_pack_changes_reload(client, campaigns_root):
    dm, ca, _, folder = setup_two(client, campaigns_root, [])
    assert client.get(f"/api/campaigns/{ca}/compendium?q=mist wraith", headers=auth(dm)).json() == []
    time.sleep(0.01)
    (folder / "packs" / "homebrew.yaml").write_text(yaml.safe_dump({"pack": "homebrew", "audience": "all", "entries": [WRAITH]}), encoding="utf-8", newline="\n")
    assert client.get(f"/api/campaigns/{ca}/compendium?q=mist wraith", headers=auth(dm)).json()[0]["slug"] == "mist-wraith"


def test_gm_writes_and_deletes_entries(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/packs/homebrew/entries/monster/mist-wraith"
    body = {"name": "Mist Wraith", "data": WRAITH["data"]}
    assert client.put(url, json=body, headers=auth(t["player"])).status_code == 403
    assert client.put(url, json=body, headers=auth(t["codm"])).status_code == 200
    saved = yaml.safe_load((campaigns_root / "vale" / "packs" / "homebrew.yaml").read_text(encoding="utf-8"))
    assert saved["entries"][0]["slug"] == "mist-wraith"
    # a new pack is GM-only by default (review C5): the co-DM sees the entry, a player doesn't
    assert client.get(f"/api/campaigns/{cid}/compendium/monster/mist-wraith", headers=auth(t["codm"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}/compendium/monster/mist-wraith", headers=auth(t["player"])).status_code == 404
    assert client.delete(url, headers=auth(t["dm"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}/compendium/monster/mist-wraith", headers=auth(t["codm"])).status_code == 404


def test_bad_pack_names_and_kinds_refused(world, client):
    t, cid = world["tokens"], world["cid"]
    for url in (f"/api/campaigns/{cid}/packs/..%2Fescape/entries/monster/x",
                f"/api/campaigns/{cid}/packs/homebrew/entries/dragonish/x",
                f"/api/campaigns/{cid}/packs/homebrew/entries/monster/Bad%20Slug"):
        assert client.put(url, json={"name": "X", "data": {}}, headers=auth(t["dm"])).status_code in (400, 404, 422)


def test_repo_campaigns_are_read_only(client):
    dm = bootstrap(client)
    cid = client.post("/api/campaigns", json={"folder": str(DEMO_ROOT / "lantern_road")}, headers=auth(dm)).json()["id"]
    r = client.put(f"/api/campaigns/{cid}/packs/homebrew/entries/monster/x", json={"name": "X", "data": {}},
                   headers=auth(dm))
    assert r.status_code == 409


def test_members_only(world, client):
    t, cid = world["tokens"], world["cid"]
    assert client.get(f"/api/campaigns/{cid}/compendium?q=goblin", headers=auth(t["outsider"])).status_code == 403
    assert client.get(f"/api/campaigns/{cid}/packs", headers=auth(t["player"])).status_code == 403
