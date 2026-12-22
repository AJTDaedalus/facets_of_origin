"""Regression tests for docs/REVIEW_dmsuite_p1_characters.md (H1-H16)."""
import yaml

from dmsuite.rules5e import core as R
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create


def pack(campaigns_root, audience, entries, name="homebrew"):
    d = campaigns_root / "vale" / "packs"
    d.mkdir(exist_ok=True)
    (d / f"{name}.yaml").write_text(yaml.safe_dump({"pack": name, "audience": audience, "entries": entries}), encoding="utf-8", newline="\n")


SECRET_CLASS = {"kind": "class", "slug": "mistcaller", "name": "Mistcaller",
                "data": {"hit_die": 10, "spellcasting_type": "full", "spellcasting_ability": "wis"}}


def test_h1_sheets_cannot_use_gm_only_pack_content(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    pack(campaigns_root, "gm", [SECRET_CLASS])
    r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, "classes": [{"cls": "mistcaller", "level": 1}]},
                    headers=auth(t["player"]))
    assert r.status_code == 422 and "mistcaller" in r.json()["detail"]
    pack(campaigns_root, "all", [SECRET_CLASS], name="options")
    r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, "classes": [{"cls": "mistcaller", "level": 1}]},
                    headers=auth(t["player"]))
    assert r.status_code == 200


def test_h2_pack_weapons_and_armour_derive(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    pack(campaigns_root, "all", [
        {"kind": "equipment", "slug": "bone-mail", "name": "Bone Mail",
         "data": {"armor_category": "Medium", "armor_class": {"base": 15, "dex_bonus": True, "max_bonus": 2}}},
        {"kind": "equipment", "slug": "fishing-spear", "name": "Fishing Spear",
         "data": {"weapon_range": "Melee", "damage": {"damage_dice": "1d8", "damage_type": {"index": "piercing"}},
                  "properties": []}}])
    c = create(client, t, cid, {**FIGHTER, "armor": "bone-mail", "shield": False,
                                "weapons": [{"slug": "fishing-spear", "proficient": True}]})
    assert c["derived"]["ac"] == 17 and c["derived"]["attacks"][0]["damage"] == "1d8+3"


def test_h3_level_up_cannot_add_a_seventh_class(world, client):
    t, cid = world["tokens"], world["cid"]
    six = [{"cls": c, "level": 1} for c in ("fighter", "barbarian", "cleric", "druid", "monk", "paladin")]
    ab = {"str": 13, "dex": 13, "con": 13, "int": 13, "wis": 13, "cha": 13}
    c = create(client, t, cid, {**FIGHTER, "classes": six, "abilities": ab, "armor": None, "shield": False}, role="dm")
    r = client.post(f"/api/campaigns/{cid}/characters/{c['id']}/level-up", json={"cls": "rogue", "version": c["version"]},
                    headers=auth(t["dm"]))
    assert r.status_code == 422
    assert client.get(f"/api/campaigns/{cid}/characters/{c['id']}", headers=auth(t["dm"])).status_code == 200


def test_h4_subclass_must_belong_to_the_class(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "fighter", "level": 2}]})
    url = f"/api/campaigns/{cid}/characters/{c['id']}/level-up"
    bad = client.post(url, json={"cls": "fighter", "subclass": "berserker", "version": c["version"]}, headers=auth(t["player"]))
    assert bad.status_code == 422
    ok = client.post(url, json={"cls": "fighter", "subclass": "champion", "version": c["version"]}, headers=auth(t["player"]))
    assert ok.status_code == 200


def test_h5_barbarian_monk_takes_the_better_unarmoured_defence():
    scores = {"str": 10, "dex": 14, "con": 10, "int": 10, "wis": 18, "cha": 10}
    assert R.armor_class(scores, unarmored=["barbarian", "monk"]) == 16                # monk: 10 + 2 + 4


def test_h6_pack_casters_get_slots(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    half = {"kind": "class", "slug": "warden", "name": "Warden",
            "data": {"hit_die": 10, "spellcasting_type": "half", "spellcasting_ability": "wis"}}
    pack(campaigns_root, "all", [SECRET_CLASS, half])
    full = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "mistcaller", "level": 5}]})["derived"]
    assert full["slots"] == [4, 3, 2] and full["spellcasting"]["mistcaller"]["ability"] == "wis"
    assert create(client, t, cid, {**FIGHTER, "classes": [{"cls": "warden", "level": 5}]})["derived"]["slots"] == [4, 2]


def test_h7_subraces_use_their_race_speed(world, client):
    t, cid = world["tokens"], world["cid"]
    assert create(client, t, cid, {**FIGHTER, "race": "hill-dwarf"})["derived"]["speed"] == 25


def test_h8_jack_of_all_trades_covers_initiative_and_checks(world, client):
    t, cid = world["tokens"], world["cid"]
    bard = {**FIGHTER, "classes": [{"cls": "bard", "level": 2}], "armor": None, "shield": False}
    d = create(client, t, cid, bard)["derived"]
    assert d["initiative"] == 2 + 1 and d["checks"]["str"] == 3 + 1


def test_h9_settled_values_are_bounded(world, client):
    t, cid = world["tokens"], world["cid"]
    for bad in ({"hit_dice_used": {"d1000": 5}}, {"currency": {"gp": 10**12}}):
        r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, **bad}, headers=auth(t["player"]))
        assert r.status_code == 422, bad


def test_h12_owner_id_must_be_an_integer(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.post(f"/api/campaigns/{cid}/characters", json={**FIGHTER, "owner_id": "abc"}, headers=auth(t["dm"]))
    assert r.status_code == 422


def test_h13_passive_perception_with_disadvantage(world, client):
    t, cid = world["tokens"], world["cid"]
    assert create(client, t, cid, {**FIGHTER, "conditions": ["poisoned"]})["derived"]["passive_perception"] == 13 - 5


def test_h14_single_third_caster_table():
    assert R.spell_slots({"knight": 4}, third_casters={"knight"}) == [3]
    assert R.spell_slots({"knight": 7}, third_casters={"knight"}) == [4, 2]
    assert R.spell_slots({"knight": 2}, third_casters={"knight"}) == []


def test_h15_players_level_up_only_through_the_level_up_flow(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    url = f"/api/campaigns/{cid}/characters/{c['id']}"
    sheet = {**c["sheet"], "classes": [{"cls": "fighter", "level": 19}]}
    assert client.put(url, json={"version": c["version"], "sheet": sheet}, headers=auth(t["player"])).status_code == 403
    assert client.put(url, json={"version": c["version"], "sheet": sheet}, headers=auth(t["dm"])).status_code == 200


def test_h15_demoted_owner_cannot_edit(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid)
    members = {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}
    client.patch(f"/api/campaigns/{cid}/members/{members['player_user']}", json={"role": "spectator"}, headers=auth(t["dm"]))
    url = f"/api/campaigns/{cid}/characters/{c['id']}"
    assert client.put(url, json={"version": c["version"], "sheet": c["sheet"]}, headers=auth(t["player"])).status_code == 403
    assert client.delete(url, headers=auth(t["player"])).status_code == 403
    assert client.get(url, headers=auth(t["player"])).status_code == 200                   # still readable


def test_h16_preview_shows_subclass_features(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "fighter", "level": 2}]})
    p = client.get(f"/api/campaigns/{cid}/characters/{c['id']}/level-up?cls=fighter&subclass=champion",
                   headers=auth(t["player"])).json()
    assert "Improved Critical" in [f["name"] for f in p["features"]]
