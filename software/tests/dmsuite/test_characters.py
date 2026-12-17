"""T1.6: character sheets, derived on the server, owned by their player."""
import pytest

from tests.dmsuite.conftest import auth

FIGHTER = {
    "name": "Aria", "race": "human", "background": "acolyte",
    "classes": [{"cls": "fighter", "level": 3}],
    "abilities": {"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 8},
    "saves": ["str", "con"], "skills": {"athletics": "proficient", "perception": "proficient"},
    "armor": "chain-mail", "shield": True,
    "weapons": [{"slug": "longsword", "proficient": True}, {"slug": "longbow", "proficient": True}],
}


def create(client, t, cid, sheet=FIGHTER, role="player"):
    r = client.post(f"/api/campaigns/{cid}/characters", json=sheet, headers=auth(t[role]))
    assert r.status_code == 200, r.text
    return r.json()


def test_create_and_derive(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    d = c["derived"]
    assert d["level"] == 3 and d["pb"] == 2 and d["ac"] == 18 and d["initiative"] == 2
    assert d["max_hp"] == 10 + 2 + 2 * (6 + 2)
    assert d["saves"]["str"] == 5 and d["saves"]["dex"] == 2
    assert d["skills"]["athletics"] == 5 and d["passive_perception"] == 13
    assert d["attacks"][0] == {"name": "Longsword", "to_hit": 5, "damage": "1d8+3", "damage_type": "slashing",
                               "ability": "str", "slug": "longsword", "magical": False}
    assert d["hit_dice_max"] == {"d10": 3} and d["speed"] == 30
    assert c["sheet"]["hp"]["current"] == d["max_hp"]                  # a new character starts at full HP


def test_spellcaster_derivation(world, client):
    t, cid = world["tokens"], world["cid"]
    wiz = {**FIGHTER, "name": "Bram", "classes": [{"cls": "wizard", "level": 5}], "armor": None, "shield": False,
           "abilities": {**FIGHTER["abilities"], "int": 18}, "saves": ["int", "wis"], "weapons": []}
    d = create(client, t, cid, wiz)["derived"]
    assert d["slots"] == [4, 3, 2] and d["spellcasting"]["wizard"] == {"ability": "int", "save_dc": 15, "attack": 7}
    assert d["ac"] == 12


def test_client_cannot_set_derived_numbers(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "derived": {"ac": 30}, "ac": 30})
    assert c["derived"]["ac"] == 18


@pytest.mark.parametrize("bad", [
    {"classes": [{"cls": "necromancer", "level": 3}]},
    {"classes": [{"cls": "fighter", "level": 21}]},
    {"classes": [{"cls": "fighter", "level": 12}, {"cls": "wizard", "level": 9}]},
    {"abilities": {**FIGHTER["abilities"], "str": 31}},
    {"race": "kobold-lord"},
    {"armor": "longsword"},
    {"weapons": [{"slug": "chain-mail", "proficient": True}]},
    {"skills": {"juggling": "proficient"}},
    {"name": ""},
])
def test_bad_sheets_are_refused(world, client, bad):
    t, cid = world["tokens"], world["cid"]
    r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, **bad}, headers=auth(t["player"]))
    assert r.status_code == 422, (bad, r.text)


def test_visibility(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}"
    assert client.get(url, headers=auth(t["player"])).status_code == 200
    assert client.get(url, headers=auth(t["codm"])).status_code == 200
    assert client.get(url, headers=auth(t["spectator"])).status_code == 403
    assert client.get(url, headers=auth(t["outsider"])).status_code == 403
    listing = client.get(f"/api/campaigns/{cid}/characters", headers=auth(t["spectator"])).json()
    assert listing == [{"id": c["id"], "name": "Aria", "owner": listing[0]["owner"], "classes": "Fighter 3",
                        "level": 3}]


def test_edit_with_version_and_conflict(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}"
    sheet = {**c["sheet"], "hp": {**c["sheet"]["hp"], "current": 7}}
    r = client.put(url, json={"version": c["version"], "sheet": sheet}, headers=auth(t["player"]))
    assert r.status_code == 200 and r.json()["sheet"]["hp"]["current"] == 7 and r.json()["version"] == c["version"] + 1
    stale = client.put(url, json={"version": c["version"], "sheet": sheet}, headers=auth(t["dm"]))
    assert stale.status_code == 409
    assert client.put(url, json={"version": c["version"] + 1, "sheet": sheet}, headers=auth(t["spectator"])).status_code == 403


def test_hp_cannot_exceed_max_and_temp_is_separate(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}"
    sheet = {**c["sheet"], "hp": {"current": 999, "temp": 5}}
    r = client.put(url, json={"version": c["version"], "sheet": sheet}, headers=auth(t["player"])).json()
    assert r["sheet"]["hp"]["current"] == r["derived"]["max_hp"] and r["sheet"]["hp"]["temp"] == 5


def test_gm_creates_for_a_player_and_deletes(world, client):
    t, cid = world["tokens"], world["cid"]
    members = {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}
    c = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, "owner_id": members["player_user"]},
                    headers=auth(t["dm"])).json()
    assert client.get(f"/api/campaigns/{cid}/characters/{c['id']}", headers=auth(t["player"])).status_code == 200
    r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, "owner_id": members["dungeonmaster"]},
                    headers=auth(t["player"]))
    assert r.status_code == 403                                           # players only create their own
    assert client.delete(f"/api/campaigns/{cid}/characters/{c['id']}", headers=auth(t["player"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}/characters/{c['id']}", headers=auth(t["dm"])).status_code == 404


def test_spectators_cannot_create(world, client):
    t, cid = world["tokens"], world["cid"]
    assert client.post(f"/api/campaigns/{cid}/characters", json=FIGHTER, headers=auth(t["spectator"])).status_code == 403


def test_conditions_and_exhaustion_feed_derived(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "conditions": ["restrained"], "exhaustion": 2})
    d = c["derived"]
    assert d["effects"]["speed_zero"] and d["speed"] == 0
