"""T1.8: level-up help for SRD classes."""
import pytest

from dmsuite.rules5e import levelup as LU
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create


def test_class_features_by_level():
    assert [f["name"] for f in LU.features_at("wizard", 2)] == ["Arcane Tradition"]
    assert LU.subclass_level("wizard") == 2 and LU.subclass_level("fighter") == 3 and LU.subclass_level("cleric") == 1
    assert "Evocation Savant" in [f["name"] for f in LU.features_at("wizard", 2, subclass="evocation")]
    assert LU.asi_at("fighter", 4) and LU.asi_at("fighter", 6) and not LU.asi_at("fighter", 5)


def test_multiclass_prerequisites():
    ab = {"str": 15, "dex": 10, "con": 14, "int": 8, "wis": 10, "cha": 10}
    assert LU.multiclass_problems(ab, ["fighter"], "wizard") == ["Wizard needs INT 13"]
    assert LU.multiclass_problems({**ab, "int": 13}, ["fighter"], "wizard") == []
    assert LU.multiclass_problems({**ab, "str": 12, "dex": 13, "int": 13}, ["fighter"], "wizard") == []   # STR or DEX
    assert LU.multiclass_problems({**ab, "str": 12, "int": 13}, ["fighter"], "wizard") == ["Fighter needs STR 13 or DEX 13"]


def test_preview_and_apply(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=fighter", headers=auth(t["player"])).json()
    assert p["new_level"] == 4 and p["hp_gain"] == 8 and p["asi"] is True and p["pb_change"] == 0
    assert any(f["name"] == "Ability Score Improvement" for f in p["features"])
    r = client.post(url, json={"cls": "fighter", "version": c["version"]}, headers=auth(t["player"])).json()
    assert r["derived"]["level"] == 4 and r["derived"]["max_hp"] == c["derived"]["max_hp"] + 8
    assert r["sheet"]["hp"]["current"] == c["sheet"]["hp"]["current"] + 8


def test_subclass_is_asked_for_at_its_level(world, client):
    t, cid = world["tokens"], world["cid"]
    wiz = {**FIGHTER, "name": "Bram", "classes": [{"cls": "wizard", "level": 1}], "armor": None, "shield": False,
           "abilities": {**FIGHTER["abilities"], "int": 16}, "weapons": []}
    c = create(client, t, cid, wiz)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    p = client.get(f"{url}?cls=wizard", headers=auth(t["player"])).json()
    assert p["needs_subclass"] and p["subclass_options"] == [{"slug": "evocation", "name": "Evocation"}]
    bad = client.post(url, json={"cls": "wizard", "version": c["version"]}, headers=auth(t["player"]))
    assert bad.status_code == 422
    ok = client.post(url, json={"cls": "wizard", "subclass": "evocation", "version": c["version"]},
                     headers=auth(t["player"])).json()
    assert ok["sheet"]["classes"][0] == {"cls": "wizard", "level": 2, "subclass": "evocation"}
    assert ok["derived"]["slots"] == [3]


def test_multiclass_level_and_refusal(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    bad = client.post(url, json={"cls": "wizard", "version": c["version"]}, headers=auth(t["player"]))
    assert bad.status_code == 422 and "INT 13" in bad.json()["detail"]
    sheet = {**c["sheet"], "abilities": {**c["sheet"]["abilities"], "int": 14}}
    c2 = client.put(f"/api/campaigns/{cid}/characters/{c['id']}", json={"version": c["version"], "sheet": sheet},
                    headers=auth(t["player"])).json()
    r = client.post(url, json={"cls": "wizard", "version": c2["version"]}, headers=auth(t["player"])).json()
    assert r["derived"]["level"] == 4 and r["derived"]["class_line"] == "Fighter 3 / Wizard 1"
    assert r["derived"]["max_hp"] == c["derived"]["max_hp"] + 4 + 2                    # d6 average 4, +2 Con


def test_level_20_cap_and_permissions(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "fighter", "level": 20}]})
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    assert client.post(url, json={"cls": "fighter", "version": c["version"]}, headers=auth(t["player"])).status_code == 422
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    assert client.post(url, json={"cls": "fighter", "version": c["version"]}, headers=auth(t["spectator"])).status_code == 403
    assert client.post(url, json={"cls": "fighter", "version": c["version"] + 5}, headers=auth(t["dm"])).status_code == 409
