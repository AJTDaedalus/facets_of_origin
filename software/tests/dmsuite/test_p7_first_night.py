"""Phase 7.3 (T7.13, T7.14, T7.16, T7.17): the builder's advice, a sheet as a file, one hit of several damage types,
and who has the table open."""
import json

import pytest
from hypothesis import given, strategies as st

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.importer.spells import _mechanics
from dmsuite.rules5e import builder as B
from dmsuite.rules5e import core as R
from dmsuite.rules5e import packschema
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import attack, d20, rolls  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_damage_apply import hurt
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)

ARRAY = dict(zip(R.ABILITIES, (15, 14, 13, 12, 10, 8)))
NEW = {"name": "", "race": "human", "background": "", "classes": [{"cls": "fighter", "level": 1}], "abilities": ARRAY,
       "saves": ["str", "con"], "base_abilities": True}


# --- T7.13: the builder -------------------------------------------------------------------------------------
class Data:
    """A lookup over plain dicts, for classes the SRD doesn't have."""
    def __init__(self, **kinds):
        self.kinds = kinds

    def get(self, kind, slug):
        return self.kinds.get(kind, {}).get(slug)


@pytest.mark.parametrize("scores,want", [(ARRAY, 27), (dict.fromkeys(R.ABILITIES, 8), 0),
                                         ({**ARRAY, "str": 16}, None), ({**ARRAY, "cha": 7}, None)])
def test_points_spent(scores, want):
    assert B.points_spent(scores) == want


@given(st.dictionaries(st.sampled_from(R.ABILITIES), st.integers(8, 15), min_size=6), st.sampled_from(R.ABILITIES))
def test_a_higher_score_never_costs_less(scores, a):
    if scores[a] < 15:
        assert B.points_spent({**scores, a: scores[a] + 1}) > B.points_spent(scores)


def test_the_standard_array_in_any_order_and_nothing_else():
    assert B.is_standard_array(ARRAY) and B.is_standard_array(dict(zip(R.ABILITIES, (8, 10, 12, 13, 14, 15))))
    assert not B.is_standard_array({**ARRAY, "str": 14})


@pytest.mark.parametrize("cls,count,has,hasnt", [("fighter", 2, "athletics", "arcana"), ("rogue", 4, "stealth", "arcana"),
                                                 ("bard", 3, "arcana", None), ("wizard", 2, "arcana", "stealth")])
def test_each_class_has_its_own_skill_list(client, world, cls, count, has, hasnt):
    got = preview(client, world, classes=[{"cls": cls, "level": 1}])["skill_choice"]
    assert got["choose"] == count and has in got["from"] and hasnt not in got["from"]


def test_a_pack_class_says_what_it_picks():
    own = Data(**{"class": {"warden": {"skill_choices": {"count": 2, "from": ["nature", "survival"]}},
                            "any": {"skill_choices": {"count": 1}}, "silent": {}}})
    assert B.skill_choice("warden", own) == {"choose": 2, "from": ["nature", "survival"]}
    assert B.skill_choice("any", own) == {"choose": 1, "from": list(R.SKILLS)}
    assert B.skill_choice("silent", own) is None and B.skill_choice("missing", own) is None
    assert packschema.problems("class", {"skill_choices": {"count": 2, "from": ["nature"]}}) == []
    for bad in (3, {"from": ["nature"]}, {"count": True}, {"count": 1, "from": ["cooking"]}):
        assert "skill_choices" in " ".join(packschema.problems("class", {"skill_choices": bad}))


def preview(client, world, role="player", status=200, **over):
    r = client.post(f"/api/campaigns/{world['cid']}/characters/preview", json={**NEW, **over},
                    headers=auth(world["tokens"][role]))
    assert r.status_code == status, r.text
    return r.json()


def test_the_preview_is_what_the_saved_sheet_will_say_and_saves_nothing(client, world):
    picks = dict(armor="chain-mail", shield=True, weapons=[{"slug": "longsword", "proficient": True}],
                 skills={"athletics": "proficient", "perception": "proficient"})
    seen = preview(client, world, **picks)
    url = f"/api/campaigns/{world['cid']}/characters"
    assert client.get(url, headers=auth(world["tokens"]["dm"])).json() == []
    made = create(client, world["tokens"], world["cid"], {**NEW, **picks, "name": "Aria"})["derived"]
    assert {k: made[k] for k in ("ac", "max_hp", "attacks", "speed")} == {k: seen[k] for k in ("ac", "max_hp", "attacks", "speed")}
    assert (seen["ac"], seen["points"], seen["notes"]) == (18, {"spent": 27, "total": 27}, [])


def test_the_preview_says_what_the_rules_would(client, world):
    notes = preview(client, world, classes=[{"cls": "wizard", "level": 1}], armor="chain-mail", shield=True,
                    skills={"arcana": "proficient", "stealth": "proficient", "history": "proficient"})["notes"]
    assert notes == ["A Wizard picks 2 skills; 3 are picked.", "Not on the Wizard's list: stealth.",
                     "A Wizard isn't proficient with Chain Mail.", "A Wizard isn't proficient with shields."]


def test_a_backgrounds_skills_dont_use_up_the_classs_picks(client, world):
    got = preview(client, world, background="acolyte", skills={"insight": "proficient", "athletics": "proficient",
                                                               "perception": "proficient"})
    assert got["granted_skills"] == ["insight", "religion"] and got["notes"] == []


def test_weapon_proficiency_comes_from_class_and_race(client, world):
    wizard = preview(client, world, classes=[{"cls": "wizard", "level": 1}])["proficient"]
    assert (wizard["dagger"], wizard["longsword"], wizard["crossbow-light"]) == (True, False, True)
    elf = preview(client, world, classes=[{"cls": "wizard", "level": 1}], race="high-elf")["proficient"]
    assert (elf["longsword"], elf["greataxe"]) == (True, False)
    assert all(preview(client, world)["proficient"].values())                       # a fighter: every weapon
    unknown = Data(**{"class": {"warden": {}}, "equipment": {"dagger": {"weapon_category": "Simple"}}})
    assert B.proficient_weapons("warden", "human", unknown, ["dagger"]) == {"dagger": True}


def test_an_imported_race_names_its_traits_and_they_still_count():
    look = Data(**{"class": {"mage": {"proficiencies": [{"index": "daggers"}]}},
                   "race": {"hillfolk": {"traits": ["Dwarven Combat Training"]}},
                   "trait": {"dwarven-combat-training": {"proficiencies": [{"index": "battleaxes"}]}}})
    assert B.proficient_weapons("mage", "hillfolk", look, ["battleaxe", "dagger", "whip"]) == \
        {"battleaxe": True, "dagger": True, "whip": False}


def test_a_preview_refuses_what_a_sheet_would_and_spectators(client, world):
    assert "unknown class" in preview(client, world, status=422, classes=[{"cls": "nope", "level": 1}])["detail"]
    preview(client, world, role="spectator", status=403)
    preview(client, world, role="outsider", status=404 if outsider_404(client, world) else 403)


def outsider_404(client, world):
    return client.get(f"/api/campaigns/{world['cid']}/characters", headers=auth(world["tokens"]["outsider"])).status_code == 404


# --- T7.14: a sheet as a file -------------------------------------------------------------------------------
def export(client, world, cid, role="player"):
    return client.get(f"/api/campaigns/{world['cid']}/characters/{cid}/export", headers=auth(world["tokens"][role]))


def bring(client, world, data, role="player"):
    return client.post(f"/api/campaigns/{world['cid']}/characters/import", json=data, headers=auth(world["tokens"][role]))


def test_a_sheet_goes_out_and_comes_back_the_same(client, world):
    c = create(client, world["tokens"], world["cid"], {**FIGHTER, "notes": "Owes 5 gp. “Quoted”, naïve",
                                                       "inventory": [{"name": "Rope", "qty": 2}]})
    data = json.loads(json.dumps(export(client, world, c["id"]).json()))
    assert (data["dmsuite"], data["version"]) == ("character", 1) and "derived" not in data
    back = bring(client, world, data).json()
    assert back["id"] != c["id"] and back["sheet"] == c["sheet"] and back["derived"] == c["derived"]
    assert back["dropped"] == [] and back["owner"] == c["owner"]


def test_a_hurt_character_comes_back_hurt(client, world):
    """Review R3: the hit points and spent uses are in the file, so they come back with it."""
    c = create(client, world["tokens"], world["cid"])
    data = export(client, world, c["id"]).json()
    rid = c["derived"]["class_resources"][0]["id"]
    data["sheet"]["hp"], data["sheet"]["class_resources_used"] = {"current": 5, "temp": 3}, {rid: 1}
    back = bring(client, world, data).json()
    assert back["sheet"]["hp"] == {"current": 5, "temp": 3} and back["sheet"]["class_resources_used"] == {rid: 1}
    data["sheet"]["hp"]["current"], data["sheet"]["class_resources_used"] = 9999, {rid: 99}
    back = bring(client, world, data).json()
    assert back["sheet"]["hp"]["current"] == back["derived"]["max_hp"]
    assert back["derived"]["class_resources"][0]["used"] == back["derived"]["class_resources"][0]["max"]


def secret_ring(client, world, campaigns_root):
    pack(client, world, campaigns_root, "secret", "gm", [
        {"kind": "magic-item", "slug": "cursed-ring-of-doom", "name": "Plain Ring", "data": {"desc": ["Doom."]}}])
    c = create(client, world["tokens"], world["cid"])
    r = client.post(f"/api/campaigns/{world['cid']}/loot/award", headers=auth(world["tokens"]["dm"]),
                    json={"items": [{"name": "Plain Ring", "slug": "cursed-ring-of-doom", "to": c["id"]},
                                    {"name": "Rope", "to": c["id"]}]})
    assert r.status_code == 200, r.text
    return c["id"]


def test_a_player_never_gets_the_slug_of_an_item_they_cant_read(client, world, campaigns_root):
    """Review R12: a stand-in goes out and the real slug is kept when the player saves."""
    char, url = secret_ring(client, world, campaigns_root), f"/api/campaigns/{world['cid']}/characters"
    mine = client.get(f"{url}/{char}", headers=auth(world["tokens"]["player"]))
    assert "doom" not in mine.text.lower() and mine.json()["sheet"]["inventory"][0]["slug"].startswith("unread-")
    assert "doom" not in export(client, world, char).text.lower()
    body = mine.json()
    body["sheet"]["notes"] = "It itches."
    saved = client.put(f"{url}/{char}", json={"version": body["version"], "sheet": body["sheet"]},
                       headers=auth(world["tokens"]["player"]))
    assert saved.status_code == 200 and "doom" not in saved.text.lower()
    theirs = client.get(f"{url}/{char}", headers=auth(world["tokens"]["dm"])).json()["sheet"]
    assert (theirs["inventory"][0]["slug"], theirs["notes"]) == ("cursed-ring-of-doom", "It itches.")


def test_every_answer_a_player_gets_about_their_sheet_holds_up(client, world, campaigns_root):
    """The second review, N1: an item with no slug beside a hidden one."""
    char, url = secret_ring(client, world, campaigns_root), f"/api/campaigns/{world['cid']}/characters"
    me = auth(world["tokens"]["player"])
    got = client.get(f"{url}/{char}", headers=me).json()
    rid = got["derived"]["class_resources"][0]["id"]
    for r in (client.post(f"{url}/{char}/resources/{rid}", json={"action": "spend"}, headers=me),
              client.post(f"{url}/{char}/level-up", json={"cls": "fighter", "version": got["version"] + 1}, headers=me)):
        assert r.status_code == 200, r.text
        assert "doom" not in r.text.lower() and r.json()["sheet"]["inventory"][1]["name"] == "Rope"


def test_a_page_open_while_the_pack_is_shared_still_saves(client, world, campaigns_root):
    """The second review, N4."""
    char, url = secret_ring(client, world, campaigns_root), f"/api/campaigns/{world['cid']}/characters"
    me = auth(world["tokens"]["player"])
    body = client.get(f"{url}/{char}", headers=me).json()
    f = campaigns_root / "vale" / "packs" / "secret.yaml"
    f.write_text(f.read_text(encoding="utf-8").replace('"audience": "gm"', '"audience": "all"'), encoding="utf-8", newline="\n")
    r = client.put(f"{url}/{char}", json={"version": body["version"], "sheet": body["sheet"]}, headers=me)
    assert r.status_code == 200 and r.json()["sheet"]["inventory"][0]["slug"] == "cursed-ring-of-doom"


@pytest.mark.parametrize("role", ["player", "dm"])
def test_an_item_the_campaign_doesnt_know_comes_in_as_text(client, world, campaigns_root, role):
    """Review R4: one such item used to refuse the whole sheet."""
    data = export(client, world, secret_ring(client, world, campaigns_root), role).json()
    back = bring(client, world, data, role).json()
    it = back["sheet"]["inventory"][0]
    assert it["name"] == "Plain Ring" and not it.get("slug") and back["unlinked"] == ["Plain Ring"]


def test_a_half_elfs_two_extra_skills_are_counted(client, world):
    """Review R16."""
    bard = dict(race="half-elf", classes=[{"cls": "bard", "level": 1}], bonus_choices={"dex": 1, "con": 1})
    five = {s: "proficient" for s in ("arcana", "stealth", "history", "nature", "religion")}
    assert preview(client, world, **bard, skills=five)["notes"] == []
    four = preview(client, world, **bard, skills=dict(list(five.items())[:4]))
    assert four["notes"] == ["A Half-Elf Bard picks 5 skills; 4 are picked."] and four["race_skills"] == 2
    off = preview(client, world, race="half-elf", classes=[{"cls": "wizard", "level": 1}], bonus_choices={"dex": 1, "con": 1},
                  skills={s: "proficient" for s in ("stealth", "athletics", "nature", "arcana")})["notes"]
    assert off == ["Not on the Wizard's list: stealth, athletics, nature."]


def test_a_players_file_brings_no_xp_or_levels_but_a_gms_does(client, world):
    c = create(client, world["tokens"], world["cid"])
    data = export(client, world, c["id"]).json()
    data["sheet"].update(xp=900, levels_granted=2)
    mine = bring(client, world, data).json()
    assert (mine["sheet"]["xp"], mine["sheet"]["levels_granted"]) == (0, 0)
    assert mine["dropped"] == ["XP", "granted levels"]
    theirs = bring(client, world, data, "dm").json()
    assert (theirs["sheet"]["xp"], theirs["sheet"]["levels_granted"], theirs["dropped"]) == (900, 2, [])


def test_a_file_cant_name_its_owner_or_pass_unchecked(client, world):
    c = create(client, world["tokens"], world["cid"])
    data = export(client, world, c["id"]).json()
    other = client.get(f"/api/campaigns/{world['cid']}", headers=auth(world["tokens"]["dm"])).json()["members"][0]["user_id"]
    assert bring(client, world, {**data, "sheet": {**data["sheet"], "owner_id": other}}).json()["owner"] == c["owner"]
    r = bring(client, world, {**data, "sheet": {**data["sheet"], "race": "test-otter"}})
    assert r.status_code == 422 and "unknown race 'test-otter'" in r.json()["detail"]
    r = bring(client, world, {**data, "sheet": {**data["sheet"], "abilities": {"str": 99}}})
    assert r.status_code == 422 and "abilities" in r.json()["detail"]


@pytest.mark.parametrize("data,why", [({}, "isn't a character file"), ({"dmsuite": "character"}, "isn't a character file"),
                                      ({"dmsuite": "character", "version": 9, "sheet": {}}, "version 9"),
                                      ({"name": "Aria"}, "isn't a character file")])
def test_a_file_that_isnt_one_gets_a_readable_refusal(client, world, data, why):
    r = bring(client, world, data)
    assert r.status_code == 422 and why in r.json()["detail"]


def test_only_the_owner_and_gms_export_and_spectators_import_nothing(client, world):
    c = create(client, world["tokens"], world["cid"])
    assert export(client, world, c["id"], "dm").status_code == 200
    assert export(client, world, c["id"], "spectator").status_code == 403
    assert bring(client, world, export(client, world, c["id"]).json(), "spectator").status_code == 403


# --- T7.16: several damage types, one hit -------------------------------------------------------------------
BITE = [{"expr": "2d6+3", "type": "piercing"}, {"expr": "1d8", "type": "fire", "magical": True}]


def bite(client, tb, target, dmg=BITE, **card):
    return attack(client, tb, "dm", target, expr="", kind="damage", extra={"damage": dmg, **card})


def saves(client, tb):
    return client.get(f"{tb['base']}/saves", headers=auth(tb["tokens"]["dm"]))


def test_two_types_are_one_card_with_each_parts_amount(table, client, d20):  # noqa: F811
    gob = add(client, table, kind="monster", monster="goblin").json()
    d20(3)
    assert bite(client, table, gob["id"])["type"] == "ack"
    card, = [e["payload"] for e in rolls(client, table, "dm")]
    assert card["total"] == 9 + 3
    assert card["card"]["parts"] == [{"amount": 9, "type": "piercing"}, {"amount": 3, "type": "fire", "magical": True}]
    assert "type" not in card["card"]


def test_a_critical_hit_doubles_every_parts_dice(table, client, d20):  # noqa: F811
    gob = add(client, table, kind="monster", monster="goblin").json()
    d20(2)
    bite(client, table, gob["id"], crit=True)
    card, = [e["payload"]["card"] for e in rolls(client, table, "dm")]
    assert [p["amount"] for p in card["parts"]] == [4 * 2 + 3, 2 * 2] and card["crit"] is True


def test_each_part_meets_its_own_defence_and_asks_one_concentration_save(table, client, d20):  # noqa: F811
    ch = create(client, table["tokens"], table["cid"], {**FIGHTER, "resistances": ["fire"], "concentration": "Bless",
                                                        "classes": [{"cls": "fighter", "level": 9}]})
    pc = add(client, table, kind="pc", character=ch["id"], x=5, y=5).json()
    d20(6)
    bite(client, table, pc["id"])                                      # 15 piercing, and 6 fire halved
    seq = rolls(client, table, "dm")[-1]["seq"]
    r = hurt(client, table, pc["id"], card=seq).json()
    assert r["applied"]["amount"] == 18 and r["hp"] == pc["hp"] - 18
    asked = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
             if "concentration" in str(e["payload"]) and e["type"].startswith("save")]
    assert len(asked) == 1
    assert hurt(client, table, pc["id"], card=seq).status_code == 409


@pytest.mark.parametrize("dmg", [[], [{"expr": "1d6"}] * 5, [{"expr": "x"}], [{"expr": "1d6", "type": "salt"}], "1d6"])
def test_damage_a_card_cant_carry_is_refused(table, client, dmg):
    gob = add(client, table, kind="monster", monster="goblin").json()
    assert bite(client, table, gob["id"], dmg)["type"] == "error"
    assert rolls(client, table, "dm") == []


def types(level, text):
    """Each damage type read and its dice, or None for one the text gives no dice."""
    return [(d["damage_type"]["index"], next((n for k, v in d.items() if k != "damage_type" for n in v.values()), None))
            for d in _mechanics(level, text).get("damage", [])]


@pytest.mark.parametrize("text,want", [
    ("takes 2d6 cold damage and 1d8 fire damage", [("cold", "2d6"), ("fire", "1d8")]),
    ("takes 1d4 acid damage, 1d6 fire damage on a miss", [("acid", "1d4")]),
    ("takes 2d6 cold damage plus an extra 1d8 thunder damage and 3d4 fire damage", [("cold", "2d6"), ("thunder", "1d8"), ("fire", "3d4")]),
    ("takes 2d6 cold damage. Later it takes 1d8 fire damage", [("cold", "2d6")]),
    ("takes 2d6 cold damage and 1d8 cold damage", [("cold", "2d6")])])
def test_the_importer_keeps_what_a_sentence_deals_together(text, want):
    assert types(3, text) == want


def test_the_srds_spells_of_two_types_are_the_ones_read_that_way():
    spells = json.loads((DATA_DIR / "5e-SRD-Spells.json").read_text(encoding="utf-8"))
    two = {s["index"] for s in spells if len(types(s["level"], " ".join(s["desc"]))) > 1}
    assert two == {"flame-strike", "ice-storm", "meteor-swarm"}


# --- T7.17: who's here --------------------------------------------------------------------------------------
def join(client, world, role, presence=True):
    ws = client.websocket_connect("/ws")
    sock = ws.__enter__()
    sock.send_json({"type": "hello", "token": world["tokens"][role], "campaign": world["cid"], "since": 0,
                    **({"presence": True} if presence else {})})
    return ws, sock, sock.receive_json()["user_id"]


def users(sock):
    while True:
        m = sock.receive_json()
        if m["type"] == "presence":
            return m["users"]


def settled(sock, want):
    """The list as it ends up: joining tells the newcomer twice, once with everyone and once for itself."""
    for _ in range(6):
        if (got := users(sock)) == sorted(want):
            return got
    raise AssertionError(got)


def test_members_come_and_go(client, world):
    a, dm, dm_id = join(client, world, "dm")
    assert users(dm) == [dm_id]
    b, pl, pl_id = join(client, world, "player")
    settled(dm, [dm_id, pl_id])
    settled(pl, [dm_id, pl_id])
    b.__exit__(None, None, None)
    settled(dm, [dm_id])
    a.__exit__(None, None, None)


def test_a_second_tab_keeps_someone_here_until_both_close(client, world):
    a, dm, dm_id = join(client, world, "dm")
    b, one, pl_id = join(client, world, "player")
    c, two, _ = join(client, world, "player")
    settled(dm, [dm_id, pl_id])
    settled(two, [dm_id, pl_id])
    b.__exit__(None, None, None)
    assert client.app.state.hub.here(world["cid"]) == sorted([dm_id, pl_id])
    c.__exit__(None, None, None)
    settled(dm, [dm_id])
    a.__exit__(None, None, None)


def test_only_a_client_that_asks_is_told(client, world):
    ws, sock, _ = connect(client, world["tokens"]["dm"], world["cid"])
    other, _, _ = join(client, world, "player")
    sock.send_json({"type": "ping"})
    assert sock.receive_json()["type"] == "pong"
    other.__exit__(None, None, None)
    ws.__exit__(None, None, None)


# --- T7.18: found in the rehearsal on imported books --------------------------------------------------------
def pack(client, world, campaigns_root, name, audience, entries):
    (campaigns_root / "vale" / "packs").mkdir(exist_ok=True)
    (campaigns_root / "vale" / "packs" / f"{name}.yaml").write_text(
        json.dumps({"pack": name, "audience": audience, "entries": entries}), encoding="utf-8", newline="\n")


def options(client, world, kind, **params):
    r = client.get(f"/api/campaigns/{world['cid']}/compendium", params={"kind": kind, "limit": 1000, **params},
                   headers=auth(world["tokens"]["dm"]))
    return {e["slug"] for e in r.json()}


def test_a_gm_picking_for_a_sheet_sees_only_what_a_sheet_can_use(client, world, campaigns_root):
    race = lambda slug: {"kind": "race", "slug": slug, "name": slug.title(), "data": {"speed": 30}}
    pack(client, world, campaigns_root, "secret", "gm", [race("test-otter")])
    pack(client, world, campaigns_root, "open", "all", [race("test-heron")])
    assert {"test-otter", "test-heron"} <= options(client, world, "race")
    got = options(client, world, "race", shared=True)
    assert "test-heron" in got and "test-otter" not in got
    preview(client, world, "dm", race="test-heron")
    preview(client, world, "dm", status=422, race="test-otter")


def test_a_long_spell_list_comes_whole_a_level_at_a_time(client, world, campaigns_root):
    """What the level-up page asks for: one search stops at 200, and a wizard with the books has over 300."""
    pack(client, world, campaigns_root, "many", "all",
         [{"kind": "spell", "slug": f"test-spark-{i}", "name": f"Test Spark {i}",
           "data": {"level": i % 9 + 1, "classes": [{"index": "wizard"}]}} for i in range(260)])
    assert len(options(client, world, "spell", **{"class": "wizard"})) == 200
    got = set().union(*(options(client, world, "spell", **{"class": "wizard", "level": n}) for n in range(10)))
    assert sum(s.startswith("test-spark-") for s in got) == 260 and "fireball" in got
