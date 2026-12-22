"""Regression tests for docs/REVIEW_dmsuite_p1_encounters.md (N1-N9)."""
import yaml

from tests.dmsuite.conftest import auth


def pack(campaigns_root, entries):
    d = campaigns_root / "vale" / "packs"
    d.mkdir(exist_ok=True)
    (d / "prep.yaml").write_text(yaml.safe_dump({"pack": "prep", "entries": entries}), encoding="utf-8", newline="\n")


def test_n1_n3_odd_xp_values(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    pack(campaigns_root, [
        {"kind": "monster", "slug": "comma", "name": "Comma", "data": {"challenge_rating": 4, "xp": "1,100"}},
        {"kind": "monster", "slug": "listy", "name": "Listy", "data": {"challenge_rating": 2, "xp": [1]}},
        {"kind": "monster", "slug": "noxp", "name": "No XP", "data": {"challenge_rating": 1}},
        {"kind": "monster", "slug": "nocr", "name": "Nothing", "data": {}},
        {"kind": "monster", "slug": "neg", "name": "Negative", "data": {"challenge_rating": 0, "xp": -50}}])
    body = {"name": "Odd", "party_levels": [3], "monsters": [{"slug": s, "count": 1} for s in
                                                            ("comma", "listy", "noxp", "nocr", "neg")]}
    assert client.put(f"/api/campaigns/{cid}/encounters/odd", json=body, headers=auth(t["dm"])).status_code == 200
    e = client.get(f"/api/campaigns/{cid}/encounters/odd", headers=auth(t["dm"])).json()
    xp = {m["slug"]: (m["xp"], m["xp_unknown"]) for m in e["monsters"]}
    assert xp["comma"] == (1100, False) and xp["listy"] == (450, False)            # bad value: CR 2 gives 450
    assert xp["noxp"] == (200, False) and xp["nocr"] == (0, True) and xp["neg"] == (10, False)
    assert e["total_xp"] == 1100 + 450 + 200 + 0 + 10


def test_n2_bad_data_doesnt_break_the_list(world, client, campaigns_root, app):
    from dmsuite.storage.models import Character
    t, cid = world["tokens"], world["cid"]
    client.put(f"/api/campaigns/{cid}/encounters/a", json={"name": "A", "monsters": [{"slug": "goblin", "count": 1}]},
               headers=auth(t["dm"]))
    d = campaigns_root / "vale" / "encounters"
    (d / "b.yaml").write_text("name: B\nmonsters: []\nparty_levels: [25]\n", encoding="utf-8", newline="\n")
    members = {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}
    app.state.db.write_sync(lambda s: s.add(Character(campaign_id=cid, owner_id=members["player_user"], name="Broken",
                                                      sheet={"nonsense": True})))
    rows = client.get(f"/api/campaigns/{cid}/encounters", headers=auth(t["dm"])).json()
    assert {r["slug"] for r in rows} == {"a", "b"} and [r for r in rows if r["slug"] == "b"][0]["error"]
    assert client.get(f"/api/campaigns/{cid}/encounters/a", headers=auth(t["dm"])).status_code == 200


def test_n4_party_override_is_returned_separately(world, client):
    t, cid = world["tokens"], world["cid"]
    client.put(f"/api/campaigns/{cid}/encounters/x", json={"name": "X", "monsters": [], "party_levels": [4, 4]},
               headers=auth(t["dm"]))
    e = client.get(f"/api/campaigns/{cid}/encounters/x", headers=auth(t["dm"])).json()
    assert e["party_override"] == [4, 4] and e["party_levels"] == [4, 4]
    client.put(f"/api/campaigns/{cid}/encounters/y", json={"name": "Y", "monsters": []}, headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/encounters/y", headers=auth(t["dm"])).json()["party_override"] is None


def test_n5_create_refuses_an_existing_slug(world, client):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/encounters/x"
    assert client.put(url + "?create=true", json={"name": "X", "monsters": []}, headers=auth(t["dm"])).status_code == 200
    assert client.put(url + "?create=true", json={"name": "X", "monsters": []}, headers=auth(t["dm"])).status_code == 409
    assert client.put(url, json={"name": "X2", "monsters": []}, headers=auth(t["dm"])).status_code == 200
