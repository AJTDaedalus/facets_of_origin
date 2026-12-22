"""T4.8–T4.10 over HTTP: rests, hit dice, loot parcels, XP and milestones."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_rolltables import Fixed
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def base(cid):
    return f"/api/campaigns/{cid}"


def sheet(client, t, cid, ch, role="dm"):
    return client.get(f"{base(cid)}/characters/{ch['id']}", headers=auth(t[role])).json()


def hurt(client, t, cid, ch, **changes):
    """Edit a sheet as the GM (HP, used dice and slots, and so on)."""
    cur = sheet(client, t, cid, ch)
    r = client.put(f"{base(cid)}/characters/{ch['id']}", json={"version": cur["version"],
                                                                 "sheet": {**cur["sheet"], **changes}},
                   headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    return r.json()


def events(client, t, cid, role="player"):
    return client.get(f"{base(cid)}/events?limit=500", headers=auth(t[role])).json()


def set_mode(campaigns_root, mode):
    p = campaigns_root / "vale" / "campaign.yaml"
    p.write_text(p.read_text(encoding="utf-8") + f"advancement: {mode}\n", encoding="utf-8", newline="\n")


@pytest.fixture
def party(world, client):
    t, cid = world["tokens"], world["cid"]
    aria = create(client, t, cid)                                              # fighter 3, the player's
    bram = create(client, t, cid, {**FIGHTER, "name": "Bram"}, role="dm")      # the DM's
    return {**world, "aria": aria, "bram": bram}


# --- T4.8 rests --------------------------------------------------------------------------------------------------

def test_long_rest_restores_and_advances_eight_hours(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    hurt(client, t, cid, aria, hp={"current": 3, "temp": 4}, hit_dice_used={"d10": 3}, exhaustion=2,
         resources=[{"name": "Second Wind", "max": 1, "used": 1, "reset": "short"}])
    before = client.get(f"{base(cid)}/calendar", headers=auth(t["dm"])).json()["today"]
    r = client.post(f"{base(cid)}/rest", json={"kind": "long", "chars": [aria["id"]]}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    assert r.json()["chars"][0]["benefit"]
    after = sheet(client, t, cid, aria)
    s = after["sheet"]
    assert s["hp"] == {"current": after["derived"]["max_hp"], "temp": 0}
    assert s["hit_dice_used"] == {"d10": 2} and s["exhaustion"] == 1 and s["resources"][0]["used"] == 0
    assert after["version"] > aria["version"]
    today = client.get(f"{base(cid)}/calendar", headers=auth(t["dm"])).json()["today"]
    assert today["time"] != before["time"] or today["label"] != before["label"]
    kinds = [e["type"] for e in events(client, t, cid)]
    assert "rest.taken" in kinds and "time.advanced" in kinds
    ev = [e for e in events(client, t, cid) if e["type"] == "time.advanced"][-1]
    assert ev["payload"]["minutes"] == 480 and ev["payload"]["why"] == "long rest"


def test_long_rest_at_zero_hp_has_no_benefit(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    hurt(client, t, cid, aria, hp={"current": 0, "temp": 0}, slots_used=[])
    r = client.post(f"{base(cid)}/rest", json={"kind": "long", "chars": [aria["id"]]}, headers=auth(t["dm"])).json()
    assert not r["chars"][0]["benefit"] and "0 hit points" in r["chars"][0]["reason"]
    assert sheet(client, t, cid, aria)["sheet"]["hp"]["current"] == 0


def test_players_cannot_call_rests(party, client):
    t, cid = party["tokens"], party["cid"]
    for kind in ("short", "long"):
        r = client.post(f"{base(cid)}/rest", json={"kind": kind, "chars": [party["aria"]["id"]]},
                        headers=auth(t["player"]))
        assert r.status_code == 403


def test_rest_for_a_character_in_another_campaign_is_404(party, client):
    t, cid = party["tokens"], party["cid"]
    assert client.post(f"{base(cid)}/rest", json={"kind": "long", "chars": [99999]},
                       headers=auth(t["dm"])).status_code == 404


def test_short_rest_opens_hit_dice_for_the_owner(party, client, app):
    t, cid, aria, bram = party["tokens"], party["cid"], party["aria"], party["bram"]
    hurt(client, t, cid, aria, hp={"current": 5, "temp": 0})
    # no short rest open yet
    assert client.post(f"{base(cid)}/rest/hit-die", json={"char": aria["id"], "die": "d10"},
                       headers=auth(t["player"])).status_code == 409
    client.post(f"{base(cid)}/rest", json={"kind": "short", "chars": [aria["id"], bram["id"]]}, headers=auth(t["dm"]))
    st = client.get(f"{base(cid)}/rest", headers=auth(t["player"])).json()
    mine = {c["name"]: c for c in st["chars"]}
    assert st["open"] and mine["Aria"]["mine"] and mine["Aria"]["hit_dice_left"] == {"d10": 3}
    assert not mine["Bram"]["mine"] and "hit_dice_left" not in mine["Bram"]
    app.state.party_rng = Fixed(6)
    r = client.post(f"{base(cid)}/rest/hit-die", json={"char": aria["id"], "die": "d10"}, headers=auth(t["player"]))
    assert r.status_code == 200, r.text
    assert r.json() == {"die": "d10", "roll": 6, "con": 2, "healed": 8, "hp": 13, "left": 2}
    assert sheet(client, t, cid, aria)["sheet"]["hp"]["current"] == 13
    # someone else's PC, a die the PC doesn't have, and a spectator
    assert client.post(f"{base(cid)}/rest/hit-die", json={"char": bram["id"], "die": "d10"},
                       headers=auth(t["player"])).status_code == 403
    assert client.post(f"{base(cid)}/rest/hit-die", json={"char": aria["id"], "die": "d6"},
                       headers=auth(t["player"])).status_code == 409
    assert client.post(f"{base(cid)}/rest/hit-die", json={"char": aria["id"], "die": "d10"},
                       headers=auth(t["spectator"])).status_code == 403
    ev = [e for e in events(client, t, cid) if e["type"] == "rest.hit_die"]
    assert ev[0]["payload"]["healed"] == 8
    # the GM closes it
    assert client.post(f"{base(cid)}/rest/finish", headers=auth(t["player"])).status_code == 403
    assert client.post(f"{base(cid)}/rest/finish", headers=auth(t["dm"])).status_code == 200
    assert client.get(f"{base(cid)}/rest", headers=auth(t["player"])).json() == {"open": False, "chars": []}
    assert client.post(f"{base(cid)}/rest/finish", headers=auth(t["dm"])).status_code == 409


def test_no_hit_dice_left(party, client, app):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    hurt(client, t, cid, aria, hp={"current": 5, "temp": 0}, hit_dice_used={"d10": 3})
    client.post(f"{base(cid)}/rest", json={"kind": "short", "chars": [aria["id"]]}, headers=auth(t["dm"]))
    r = client.post(f"{base(cid)}/rest/hit-die", json={"char": aria["id"], "die": "d10"}, headers=auth(t["player"]))
    assert r.status_code == 409 and "no d10" in r.json()["detail"]


def test_short_rest_restores_pact_slots_and_advances_an_hour(world, client):
    t, cid = world["tokens"], world["cid"]
    lock = create(client, t, cid, {**FIGHTER, "name": "Wren", "classes": [{"cls": "warlock", "level": 3}],
                                   "armor": None, "shield": False, "weapons": []})
    hurt(client, t, cid, lock, pact_used=2, slots_used=[])
    client.post(f"{base(cid)}/rest", json={"kind": "short", "chars": [lock["id"]]}, headers=auth(t["dm"]))
    assert sheet(client, t, cid, lock)["sheet"]["pact_used"] == 0
    ev = [e for e in events(client, t, cid) if e["type"] == "time.advanced"][-1]
    assert ev["payload"]["minutes"] == 60


def test_a_new_rest_closes_the_open_short_rest(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    client.post(f"{base(cid)}/rest", json={"kind": "short", "chars": [aria["id"]]}, headers=auth(t["dm"]))
    client.post(f"{base(cid)}/rest", json={"kind": "long", "chars": [aria["id"]]}, headers=auth(t["dm"]))
    assert not client.get(f"{base(cid)}/rest", headers=auth(t["player"])).json()["open"]


def test_rest_takes_the_pcs_out_of_combat(table, client):
    t, cid = table["tokens"], table["cid"]
    ch = create(client, t, cid)
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    client.post(f"{table['base']}/initiative/add", json={"tokens": [pc["id"], gob["id"]]}, headers=auth(t["dm"]))
    client.post(f"{table['base']}/initiative/start", headers=auth(t["dm"]))
    client.post(f"{base(cid)}/rest", json={"kind": "short", "chars": [ch["id"]]}, headers=auth(t["dm"]))
    left = [e["token"] for e in view(client, table, "dm")["initiative"]["entries"]]
    assert left == [gob["id"]]


# --- T4.9 loot ---------------------------------------------------------------------------------------------------

def test_award_splits_coins_and_reports_the_remainder(party, client):
    t, cid, aria, bram = party["tokens"], party["cid"], party["aria"], party["bram"]
    hurt(client, t, cid, aria, currency={"gp": 5})
    r = client.post(f"{base(cid)}/loot/award", json={
        "coins": {"gp": 101, "sp": 3}, "split": [aria["id"], bram["id"]],
        "items": [{"name": "Potion of Healing", "qty": 2, "to": aria["id"]}]}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    assert r.json()["remainder"] == {"gp": 1, "sp": 1}
    a = sheet(client, t, cid, aria)["sheet"]
    b = sheet(client, t, cid, bram)["sheet"]
    assert a["currency"] == {"gp": 55, "sp": 1} and b["currency"] == {"gp": 50, "sp": 1}
    assert {"name": "Potion of Healing", "qty": 2, "weight": 0, "notes": ""} in a["inventory"]
    ev = [e for e in events(client, t, cid) if e["type"] == "loot.awarded"][0]["payload"]
    by = {s["name"]: s for s in ev["shares"]}
    assert by["Aria"]["items"] == [{"name": "Potion of Healing", "qty": 2}] and by["Bram"]["coins"] == {"gp": 50, "sp": 1}
    assert "remainder" not in ev


def test_award_quantities_merge_into_the_inventory(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    hurt(client, t, cid, aria, inventory=[{"name": "Torch", "qty": 3, "weight": 1, "notes": ""}])
    client.post(f"{base(cid)}/loot/award", json={"items": [{"name": "torch", "qty": 4, "to": aria["id"]}]},
                headers=auth(t["dm"]))
    inv = sheet(client, t, cid, aria)["sheet"]["inventory"]
    assert inv == [{"name": "Torch", "qty": 7, "weight": 1, "notes": ""}]


@pytest.mark.parametrize("body,code", [
    ({"items": [{"name": "Gem", "qty": 1, "to": 99999}]}, 404),
    ({"coins": {"gp": 10}}, 422),                          # no one to split among
    ({}, 422),                                             # empty parcel
    ({"items": [{"name": "Gem", "qty": 0, "to": 1}]}, 422),
    ({"coins": {"gp": -5}, "split": [1]}, 422),
])
def test_award_refusals(party, client, body, code):
    t, cid = party["tokens"], party["cid"]
    assert client.post(f"{base(cid)}/loot/award", json=body, headers=auth(t["dm"])).status_code == code


def test_award_to_a_pc_in_another_campaign_changes_nothing(party, client, campaigns_root):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    r = client.post(f"{base(cid)}/loot/award", json={"coins": {"gp": 10}, "split": [aria["id"], 99999]},
                    headers=auth(t["dm"]))
    assert r.status_code == 404
    assert sheet(client, t, cid, aria)["sheet"]["currency"] == {}


def test_players_cannot_award_loot(party, client):
    t, cid = party["tokens"], party["cid"]
    body = {"items": [{"name": "Gem", "qty": 1, "to": party["aria"]["id"]}]}
    assert client.post(f"{base(cid)}/loot/award", json=body, headers=auth(t["player"])).status_code == 403


def test_parse_lines_and_encounter_loot(party, client, campaigns_root):
    t, cid = party["tokens"], party["cid"]
    enc = campaigns_root / "vale" / "encounters"
    enc.mkdir()
    (enc / "camp.yaml").write_text("name: Camp\nmonsters: [{slug: goblin, count: 2}]\n"
                                   "loot: ['12 gp and 30 sp', '2 x Potion of healing']\n", encoding="utf-8", newline="\n")
    r = client.post(f"{base(cid)}/loot/parse", json={"lines": ["3 gp", "A silver ring"], "encounter": "camp"},
                    headers=auth(t["dm"])).json()
    assert r == {"coins": {"gp": 15, "sp": 30},
                 "items": [{"name": "A silver ring", "qty": 1}, {"name": "Potion of healing", "qty": 2, "slug": "potion-of-healing"}]}
    assert client.post(f"{base(cid)}/loot/parse", json={"encounter": "nope"}, headers=auth(t["dm"])).status_code == 404


def test_random_magic_item_by_rarity(party, client, app):
    t, cid = party["tokens"], party["cid"]
    app.state.party_rng = Fixed(0)
    r = client.post(f"{base(cid)}/loot/magic-item", json={"rarity": "Legendary"}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    assert r.json()["rarity"] == "legendary" and r.json()["source"] and r.json()["pool"] > 5
    assert client.post(f"{base(cid)}/loot/magic-item", json={"rarity": "mythic"},
                       headers=auth(t["dm"])).status_code == 422
    assert client.post(f"{base(cid)}/loot/magic-item", json={"rarity": "rare"},
                       headers=auth(t["player"])).status_code == 403


def test_pack_magic_items_join_the_pool(party, client, app, campaigns_root):
    import yaml
    t, cid = party["tokens"], party["cid"]
    app.state.party_rng = Fixed(0)
    srd = client.post(f"{base(cid)}/loot/magic-item", json={"rarity": "artifact"}, headers=auth(t["dm"])).json()
    (campaigns_root / "vale" / "packs").mkdir()
    item = {"kind": "magic-item", "slug": "aaa-lantern-of-dusk", "name": "Lantern of Dusk",
            "data": {"name": "Lantern of Dusk", "rarity": "Artifact"}}
    (campaigns_root / "vale" / "packs" / "home.yaml").write_text(
        yaml.safe_dump({"pack": "home", "audience": "all", "entries": [item]}), encoding="utf-8", newline="\n")
    app.state.party_rng = Fixed(0)
    r = client.post(f"{base(cid)}/loot/magic-item", json={"rarity": "artifact"}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    assert r.json()["slug"] == "aaa-lantern-of-dusk" and r.json()["pool"] == srd["pool"] + 1


# --- T4.10 XP and milestones ---------------------------------------------------------------------------------------

def test_milestone_is_the_default_and_grants_a_level(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    p = client.get(f"{base(cid)}/party", headers=auth(t["dm"])).json()
    assert p["mode"] == "milestone" and p["problem"] is None
    assert client.post(f"{base(cid)}/xp", json={"chars": [aria["id"]], "amount": 100},
                       headers=auth(t["dm"])).status_code == 409
    r = client.post(f"{base(cid)}/milestone", json={"chars": [aria["id"]]}, headers=auth(t["dm"]))
    assert r.status_code == 200 and r.json()["chars"][0]["levels_granted"] == 1
    url = f"{base(cid)}/characters/{aria['id']}/level-up"
    pre = client.get(f"{url}?cls=fighter", headers=auth(t["player"])).json()
    assert pre["advancement"]["ready"] and pre["advancement"]["mode"] == "milestone"
    cur = sheet(client, t, cid, aria, "player")
    done = client.post(url, json={"cls": "fighter", "version": cur["version"]}, headers=auth(t["player"])).json()
    assert done["derived"]["level"] == 4 and done["sheet"]["levels_granted"] == 0
    assert any(e["type"] == "level.granted" for e in events(client, t, cid))


def test_xp_mode_awards_and_offers_a_level(party, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid, aria, bram = party["tokens"], party["cid"], party["aria"], party["bram"]
    assert client.post(f"{base(cid)}/milestone", json={"chars": [aria["id"]]}, headers=auth(t["dm"])).status_code == 409
    r = client.post(f"{base(cid)}/xp", json={"chars": [aria["id"], bram["id"]], "amount": 5401},
                    headers=auth(t["dm"])).json()
    assert (r["each"], r["remainder"]) == (2700, 1)
    assert all(c["ready"] for c in r["chars"])                          # fighter 3 reaches 2,700
    p = client.get(f"{base(cid)}/party", headers=auth(t["dm"])).json()
    row = {c["name"]: c for c in p["pcs"]}["Aria"]
    assert row["xp"] == 2700 and row["next_xp"] == 2700 and row["ready"]
    pre = client.get(f"{base(cid)}/characters/{aria['id']}/level-up?cls=fighter", headers=auth(t["player"])).json()
    assert pre["advancement"] == {"mode": "xp", "xp": 2700, "next_xp": 2700, "levels_granted": 0, "ready": True}


def test_xp_from_an_encounter_splits_its_monster_xp(party, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid, aria, bram = party["tokens"], party["cid"], party["aria"], party["bram"]
    enc = campaigns_root / "vale" / "encounters"
    enc.mkdir()
    (enc / "camp.yaml").write_text("name: Camp\nmonsters: [{slug: goblin, count: 3}]\n", encoding="utf-8", newline="\n")     # 3 x 50 XP
    r = client.post(f"{base(cid)}/xp", json={"chars": [aria["id"], bram["id"]], "encounter": "camp"},
                    headers=auth(t["dm"])).json()
    assert (r["total"], r["each"], r["remainder"]) == (150, 75, 0)
    ev = [e for e in events(client, t, cid) if e["type"] == "xp.awarded"][0]["payload"]
    assert ev["encounter"] == "Camp" and ev["each"] == 75


def test_multiclass_total_level_drives_readiness(world, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid = world["tokens"], world["cid"]
    mc = {**FIGHTER, "name": "Cass", "abilities": {**FIGHTER["abilities"], "int": 14},
          "classes": [{"cls": "fighter", "level": 3}, {"cls": "wizard", "level": 2}]}
    ch = create(client, t, cid, mc)
    r = client.post(f"{base(cid)}/xp", json={"chars": [ch["id"]], "amount": 6499}, headers=auth(t["dm"])).json()
    assert not r["chars"][0]["ready"]                                   # level 5 needs 14,000 for 6
    r = client.post(f"{base(cid)}/xp", json={"chars": [ch["id"]], "amount": 7501}, headers=auth(t["dm"])).json()
    assert r["chars"][0]["xp"] == 14000 and r["chars"][0]["ready"]


def test_unknown_advancement_mode_falls_back_with_a_problem(party, client, campaigns_root):
    set_mode(campaigns_root, "vibes")
    p = client.get(f"{base(party['cid'])}/party", headers=auth(party["tokens"]["dm"])).json()
    assert p["mode"] == "milestone" and "vibes" in p["problem"]


def test_players_cannot_award_or_set_their_own_xp(party, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    assert client.post(f"{base(cid)}/xp", json={"chars": [aria["id"]], "amount": 10},
                       headers=auth(t["player"])).status_code == 403
    assert client.post(f"{base(cid)}/milestone", json={"chars": [aria["id"]]},
                       headers=auth(t["player"])).status_code == 403
    cur = sheet(client, t, cid, aria, "player")
    for k, v in (("xp", 50000), ("levels_granted", 3)):
        r = client.put(f"{base(cid)}/characters/{aria['id']}", json={"version": cur["version"],
                                                                      "sheet": {**cur["sheet"], k: v}},
                       headers=auth(t["player"]))
        assert r.status_code == 403
    assert client.get(f"{base(cid)}/party", headers=auth(t["player"])).status_code == 403


def test_milestone_cannot_pass_level_20(world, client):
    t, cid = world["tokens"], world["cid"]
    ch = create(client, t, cid, {**FIGHTER, "classes": [{"cls": "fighter", "level": 19}]})
    assert client.post(f"{base(cid)}/milestone", json={"chars": [ch["id"]]}, headers=auth(t["dm"])).status_code == 200
    assert client.post(f"{base(cid)}/milestone", json={"chars": [ch["id"]]}, headers=auth(t["dm"])).status_code == 409


def test_xp_needs_an_amount_or_an_encounter(party, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    for body in ({"chars": [aria["id"]]}, {"chars": [aria["id"]], "amount": 5, "encounter": "x"}):
        assert client.post(f"{base(cid)}/xp", json=body, headers=auth(t["dm"])).status_code == 422


# --- review fixes (docs/REVIEW_dmsuite_p4_party.md) -----------------------------------------------------------------

def test_p1_players_cannot_create_a_pc_with_xp_or_granted_levels(world, client):
    t, cid = world["tokens"], world["cid"]
    for k, v in (("xp", 50000), ("levels_granted", 2)):
        r = client.post(f"{base(cid)}/characters", json={**FIGHTER, k: v}, headers=auth(t["player"]))
        assert r.status_code == 403
    assert create(client, t, cid, {**FIGHTER, "xp": 900}, role="dm")["sheet"]["xp"] == 900


def test_p2_the_public_xp_event_has_no_totals(party, client, campaigns_root):
    set_mode(campaigns_root, "xp")
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    client.post(f"{base(cid)}/xp", json={"chars": [aria["id"], party["bram"]["id"]], "amount": 101},
                headers=auth(t["dm"]))
    ev = [e for e in events(client, t, cid, "spectator") if e["type"] == "xp.awarded"][0]["payload"]
    assert "remainder" not in ev and all("xp" not in c for c in ev["chars"])
    assert ev["each"] == 50 and ev["chars"][0]["gained"] == 50


def test_p4_an_award_that_gives_nobody_anything_is_refused(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    r = client.post(f"{base(cid)}/loot/award", json={"coins": {"cp": 1}, "split": [aria["id"], party["bram"]["id"]]},
                    headers=auth(t["dm"]))
    assert r.status_code == 422 and "divide" in r.json()["detail"]
    assert sheet(client, t, cid, aria)["version"] == aria["version"]


def test_p6_a_stale_player_edit_gets_409_not_403(party, client):
    t, cid, aria = party["tokens"], party["cid"], party["aria"]
    client.post(f"{base(cid)}/milestone", json={"chars": [aria["id"]]}, headers=auth(t["dm"]))
    r = client.put(f"{base(cid)}/characters/{aria['id']}", json={"version": aria["version"], "sheet": aria["sheet"]},
                   headers=auth(t["player"]))
    assert r.status_code == 409


def test_p10_a_bad_rest_record_reads_as_no_rest(party, client, app):
    from dmsuite.storage.models import KeyValue
    t, cid = party["tokens"], party["cid"]
    with app.state.db.session() as s:
        s.add(KeyValue(key=f"rest:{cid}", value="[1, 2]"))
        s.commit()
    assert client.get(f"{base(cid)}/rest", headers=auth(t["player"])).json() == {"open": False, "chars": []}
    assert client.post(f"{base(cid)}/rest/hit-die", json={"char": party["aria"]["id"], "die": "d10"},
                       headers=auth(t["player"])).status_code == 409
