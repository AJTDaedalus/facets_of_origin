"""Phase 7.2 (T7.6-T7.12): the DM's desk. Every threshold, multiplier and pack rule here is invented: the public
repo holds no numbers from the 2014 DMG (P7-D2)."""
import json
import random
import re

import pytest
import yaml
from fastapi.testclient import TestClient
from hypothesis import given, strategies as st

from dmsuite import backup as B
from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.rules5e import encounters as E
from dmsuite.rules5e import travel as T
from dmsuite.server.config import Settings
from dmsuite.server.main import create_app
from dmsuite.table import fights as F
from dmsuite.table.initiative import Tracker
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_quests_calendar import book, reveal  # noqa: F401  (a fixture)
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (a fixture)

RULES = {"name": "Invented rules", "thresholds": {n: [10 * n, 20 * n, 30 * n, 40 * n] for n in range(1, 21)},
         "multipliers": {1: 1, 3: 1.2, 9: 1.7}, "below": 0.8, "above": 2.2,
         "small_party": 2, "large_party": 9}


def write(path, data):
    path.parent.mkdir(exist_ok=True)
    path.write_text(data if isinstance(data, str) else yaml.safe_dump(data), encoding="utf-8", newline="\n")


def api(client, t, cid, method, path, role="dm", **kw):
    return client.request(method, f"/api/campaigns/{cid}{path}", headers=auth(t[role]), **kw)


def events(client, t, cid, role="dm"):
    return client.get(f"/api/campaigns/{cid}/events", headers=auth(t[role])).json()


# --- T7.6 difficulty --------------------------------------------------------------------------------------
def test_t76_rules_file_is_checked():
    assert E.read_rules(RULES).name == "Invented rules"
    for bad, why in [({}, "thresholds"), ({**RULES, "thresholds": {1: [1, 2, 3]}}, "four"),
                     ({**RULES, "thresholds": {1: [4, 3, 2, 1]}}, "rise"),
                     ({**RULES, "thresholds": {21: [1, 2, 3, 4]}}, "1 to 20"),
                     ({**RULES, "multipliers": {2: 2}}, "1 monster"), ({**RULES, "multipliers": {1: "lots"}}, "number"),
                     ("text", "mapping")]:
        with pytest.raises(ValueError, match=why):
            E.read_rules(bad)


def test_t76_multiplier_by_count_and_party_size():
    r = E.read_rules(RULES)
    assert [r.multiplier(n, 4) for n in (0, 1, 2, 3, 8, 9, 50)] == [1, 1, 1, 1.2, 1.2, 1.7, 1.7]
    assert [r.multiplier(n, 1) for n in (1, 3, 9)] == [1.2, 1.7, 2.2]          # a small party takes the next one up
    assert [r.multiplier(n, 9) for n in (1, 3, 9)] == [0.8, 1, 1.2]            # a large one, the next down
    assert r.multiplier(1, 2) == 1 and r.multiplier(1, 8) == 1


def test_t76_rating_names():
    r = E.read_rules(RULES)
    b = r.budget([1, 2])
    assert b == {"easy": 30, "medium": 60, "hard": 90, "deadly": 120}
    assert [r.rating(x, b) for x in (29, 30, 60, 90, 119, 120, 999)] == ["trivial", "easy", "medium", "hard", "hard",
                                                                       "deadly", "deadly"]


@given(st.integers(1, 40), st.integers(1, 10), st.integers(0, 5000))
def test_t76_more_monsters_never_rate_easier(n, party, xp):
    r = E.read_rules(RULES)
    assert r.multiplier(n + 1, party) >= r.multiplier(n, party)
    assert r.multiplier(n, party) >= r.multiplier(n, party + 1)
    order = ["trivial", "easy", "medium", "hard", "deadly"]
    b = r.budget([3] * party)
    assert order.index(r.rating(xp, b)) <= order.index(r.rating(xp + 100, b))


def goblins(client, t, cid, n=2, party=(3, 3, 3, 3)):
    r = api(client, t, cid, "PUT", "/encounters/road", json={"name": "Road", "party_levels": list(party),
                                                           "monsters": [{"slug": "goblin", "count": n}]})
    assert r.status_code == 200, r.text
    return api(client, t, cid, "GET", "/encounters/road").json()


def test_t76_campaign_file_changes_the_rating_and_not_the_award(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    e = goblins(client, t, cid)
    assert e["method"]["kind"] == "budget" and set(e["budget"]) == {"low", "moderate", "high"} and e["adjusted_xp"] == 100
    write(campaigns_root / "vale" / "encounter_rules.yaml", RULES)
    e = goblins(client, t, cid, n=3)
    assert e["method"] == {"kind": "thresholds", "name": "Invented rules", "problem": None}
    assert (e["total_xp"], e["multiplier"], e["adjusted_xp"]) == (150, 1.2, 180)
    assert e["budget"] == {"easy": 120, "medium": 240, "hard": 360, "deadly": 480} and e["rating"] == "easy"
    row = api(client, t, cid, "GET", "/encounters").json()[0]
    assert row["rating"] == "easy" and row["total_xp"] == 150


def test_t76_a_broken_file_is_said_and_the_budget_stays(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write(campaigns_root / "vale" / "encounter_rules.yaml", "thresholds: [")
    e = goblins(client, t, cid)
    assert e["method"]["kind"] == "budget" and "encounter_rules.yaml" in e["method"]["problem"]
    write(campaigns_root / "vale" / "encounter_rules.yaml", {**RULES, "thresholds": {1: [1, 2, 3, 4]}})
    e = goblins(client, t, cid)                                            # no line for level 3
    assert e["method"]["kind"] == "budget" and "level 3" in e["method"]["problem"]


# --- T7.7 pack rules --------------------------------------------------------------------------------------
def pack_rules(folder, audience="gm"):
    write(folder / "packs" / f"house-{audience}.yaml", {"pack": f"house-{audience}", "audience": audience, "entries": [
        {"kind": "rule", "slug": f"mud-{audience}", "name": f"Deep Mud ({audience})",
         "data": {"desc": "Mud takes a boot on a 1.\n\n| d4 | Boot |\n|---|---|\n| 1-2 | left |\n| 3-4 | right |"}}]})


def test_t77_pack_rules_sit_beside_the_srds(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    pack_rules(campaigns_root / "vale", "gm")
    pack_rules(campaigns_root / "vale", "all")

    def names(role, q="mud"):
        r = client.get("/api/rules", params={"q": q, "campaign": cid}, headers=auth(t[role]))
        assert r.status_code == 200, r.text
        return {x["name"]: x["source"] for x in r.json()["sections"] if x["source"] != "srd"}
    assert names("dm") == {"Deep Mud (gm)": "house-gm", "Deep Mud (all)": "house-all"}
    assert names("player") == names("spectator") == {"Deep Mud (all)": "house-all"}
    assert len(names("dm", "")) == 2

    def one(role, slug):
        return client.get(f"/api/rules/rule/{slug}", params={"campaign": cid}, headers=auth(t[role]))
    assert "takes a boot" in one("player", "mud-all").json()["text"]
    assert one("player", "mud-gm").status_code == 404 and one("dm", "mud-gm").status_code == 200
    assert client.get("/api/rules", params={"campaign": cid}, headers=auth(t["outsider"])).status_code in (403, 404)
    r = client.get("/api/rules", params={"q": "mud"}, headers=auth(t["dm"])).json()          # without a campaign
    assert not any("Deep" in x["name"] for x in r["sections"])


def test_t77_a_pack_rule_replaces_the_srds_of_the_same_slug(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write(campaigns_root / "vale" / "packs" / "h.yaml", {"pack": "h", "audience": "gm", "entries": [
        {"kind": "rule", "slug": "speed", "name": "Speed", "data": {"desc": ["Everyone hops.", "Twice."]}}]})

    def text(role):
        return client.get("/api/rules/rule/speed", params={"campaign": cid}, headers=auth(t[role])).json()["text"]
    assert text("dm") == "Everyone hops.\n\nTwice." and "hops" not in text("player")
    rows = client.get("/api/rules", params={"q": "speed", "campaign": cid}, headers=auth(t["dm"])).json()["sections"]
    assert [x["source"] for x in rows if x["slug"] == "speed"] == ["h"]


# --- T7.8 quest status ------------------------------------------------------------------------------------
def quests(client, t, cid, role="dm"):
    return {q["path"]: q for q in api(client, t, cid, "GET", "/quests", role).json()}


def test_t78_status_is_game_state_and_the_book_isnt_touched(book, client, campaigns_root):  # noqa: F811
    t, cid = book["tokens"], book["cid"]
    f = campaigns_root / "vale" / "book" / "wagon.md"
    was = f.read_bytes()
    r = api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": "done"})
    assert r.status_code == 200, r.text
    assert quests(client, t, cid)["wagon"]["status"] == "done" and quests(client, t, cid)["wagon"]["set"] is True
    assert f.read_bytes() == was
    assert quests(client, t, cid, "player") == {}
    assert not [e for e in events(client, t, cid, "player") if e["type"] == "codex.quest"]        # still hidden
    reveal(client, t, cid, "wagon")
    assert quests(client, t, cid, "player")["wagon"]["status"] == "done"
    api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": "failed"})
    e = [e for e in events(client, t, cid, "player") if e["type"] == "codex.quest"]
    assert [x["payload"] for x in e] == [{"path": "wagon", "title": "The Missing Wagon", "status": "failed"}]
    api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": None})                 # back to the book's
    assert quests(client, t, cid)["wagon"]["status"] == "open" and "set" not in quests(client, t, cid)["wagon"]


def test_t78_a_quest_one_player_knows_is_told_to_them_alone(book, client):  # noqa: F811
    t, cid = book["tokens"], book["cid"]
    uid = client.get("/api/me", headers=auth(t["player"])).json()["id"]
    r = api(client, t, cid, "POST", "/codex/wagon/reveal", json={"to": uid})
    assert r.status_code == 200, r.text
    api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": "done"})

    def got(role):
        return [e for e in events(client, t, cid, role) if e["type"] == "codex.quest"]
    assert len(got("player")) == 1 and got("spectator") == [] and len(got("dm")) == 1


@pytest.mark.parametrize("role,body,code", [
    ("player", {"path": "wagon", "status": "done"}, 403), ("dm", {"path": "tracks", "status": "done"}, 404),
    ("dm", {"path": "nope", "status": "done"}, 404), ("dm", {"path": "wagon", "status": "won"}, 422)])
def test_t78_refusals(book, client, role, body, code):  # noqa: F811
    assert api(client, book["tokens"], book["cid"], "PUT", "/quests", role, json=body).status_code == code


def test_t78_a_deleted_quests_status_isnt_inherited(book, client, campaigns_root):  # noqa: F811
    t, cid = book["tokens"], book["cid"]
    api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": "done"})
    f = campaigns_root / "vale" / "book" / "wagon.md"
    text = f.read_text(encoding="utf-8")
    f.unlink()
    api(client, t, cid, "GET", "/codex-status?refresh=true")
    f.write_text(text, encoding="utf-8", newline="\n")
    api(client, t, cid, "GET", "/codex-status?refresh=true")
    assert quests(client, t, cid)["wagon"]["status"] == "open"


# --- T7.9 a roll becomes a fight -----------------------------------------------------------------------------
NAMES = {"bandit": "Bandit", "bandit-captain": "Bandit Captain", "wolf": "Wolf", "giant-fly": "Giant Fly",
         "swarm-of-rats": "Swarm of Rats", "ghoul": "Ghoul", "commoner": "Commoner", "cultist": "Cultist"}


@pytest.mark.parametrize("text,want,missed", [
    ("5 bandits", {"bandit": 5}, []),
    ("5 bandits and a bandit captain", {"bandit": 5, "bandit-captain": 1}, []),
    ("three hungry wolves", {"wolf": 3}, []),
    ("A wolf, 2 swarms of rats and 4 giant flies", {"wolf": 1, "swarm-of-rats": 2, "giant-fly": 4}, []),
    ("2 bandits. 3 more Bandits", {"bandit": 5}, []),
    ("6 marsh lurkers and 1 ghoul", {"ghoul": 1}, ["6 marsh lurkers"]),
    ("A fallen tree blocks the road 200 feet ahead for 2 hours", {}, []),
    ("nothing", {}, []),
    ("**4** *cultists*", {"cultist": 4}, []),
    ("1,000 commoners", {"commoner": 100}, []),
    ("A camp 30 feet from bandits", {"bandit": 1}, []),               # review R5: measures aren't counts
    ("10 minutes later wolves", {"wolf": 1}, []),
    ("4 gp and wolves", {"wolf": 1}, []),
    ("DC 13 wolf", {"wolf": 1}, []),
    ("2 hours before wolves arrive", {"wolf": 1}, []),
    ("a dozen cultists", {"cultist": 12}, []),
    ("two dozen commoners", {"commoner": 24}, []),
    ("half a dozen wolves", {"wolf": 6}, []),
    ("1-3 ghouls", {"ghoul": 1}, ["1-3 ghouls"]),
    ("2 – 4 hungry wolves", {"wolf": 2}, ["2-4 hungry wolves"]),
    ("3 more wolves", {"wolf": 3}, []),
    ("3 or more bandits", {"bandit": 3}, []),
    ("4 of the bandits and a wolf", {"bandit": 4, "wolf": 1}, []),
    ("twelve or so hungry wolves", {"wolf": 12}, []),
    ("9" * 5000 + " wolves", {"wolf": 1}, []),
])
def test_t79_reading_monsters_out_of_a_result(text, want, missed):
    got = F.read(text, F.names(NAMES))
    assert {m["slug"]: m["count"] for m in got["monsters"]} == want and got["unmatched"] == missed


def test_t79_dice_left_in_the_text_are_rolled_and_said():
    got = F.read("2d4 + 1 bandits", F.names(NAMES), random.Random(1))
    n = got["monsters"][0]["count"]
    assert 3 <= n <= 9 and got["rolled"] == [{"dice": "2d4+1", "total": n}]


@given(st.text(max_size=200))
def test_t79_any_text_is_read_without_error(text):
    got = F.read(text, F.names(NAMES))
    assert all(1 <= m["count"] <= 100 for m in got["monsters"])


def test_t79_every_srd_monster_is_found_by_name_and_plural():
    mon = {m["index"]: m["name"] for m in json.loads((DATA_DIR / "5e-SRD-Monsters.json").read_text(encoding="utf-8"))}
    idx = F.names(mon)
    for slug, name in mon.items():
        got = F.read(f"2 {name}", idx)["monsters"]
        assert [(m["slug"], m["count"]) for m in got] == [(slug, 2)], name


def test_t79_a_shapechangers_bare_name_picks_its_fighting_form():
    mon = {m["index"]: m["name"] for m in json.loads((DATA_DIR / "5e-SRD-Monsters.json").read_text(encoding="utf-8"))}
    idx = F.names(mon)

    def got(text):
        return [(m["slug"], m["count"]) for m in F.read(text, idx)["monsters"]]
    assert got("3 werewolves") == [("werewolf-hybrid", 3)] and got("a vampire") == [("vampire-vampire", 1)]
    assert got("2 vampires, 1 wolf") == [("vampire-vampire", 2), ("wolf", 1)]


def test_t79_route_reads_pack_monsters_too_and_is_the_gms(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write(campaigns_root / "vale" / "packs" / "m.yaml", {"pack": "m", "audience": "gm", "entries": [
        {"kind": "monster", "slug": "bog-lurker", "name": "Bog Lurker", "data": {"challenge_rating": 1}}]})
    r = api(client, t, cid, "POST", "/encounters/read", json={"text": "2 bog lurkers, a goblin and 3 tax men"})
    assert r.status_code == 200, r.text
    assert [(m["slug"], m["count"], m["name"]) for m in r.json()["monsters"]] == [("bog-lurker", 2, "Bog Lurker"),
                                                                                 ("goblin", 1, "Goblin")]
    assert r.json()["unmatched"] == ["3 tax men"]
    assert api(client, t, cid, "POST", "/encounters/read", "player", json={"text": "a goblin"}).status_code == 403


# --- T7.10 travel ---------------------------------------------------------------------------------------------
def test_t710_table_matches_the_srd():
    rules = json.loads((DATA_DIR / "5e-SRD-Rule-Sections.json").read_text(encoding="utf-8")) \
        if (DATA_DIR / "5e-SRD-Rule-Sections.json").is_file() else \
        json.loads((DATA_DIR / "5e-SRD-Rules.json").read_text(encoding="utf-8"))
    text = next(r["desc"] for r in rules if r["index"] == "speed")
    text = "\n".join(text) if isinstance(text, list) else text
    for pace, p in T.PACES.items():
        row = re.search(rf"\| {pace.title()}\s*\| \d+ feet\s*\| (\d+) miles\s*\| (\d+) miles\s*\| (.*?)\s*\|", text)
        assert (int(row[1]), int(row[2])) == (p["mph"], p["day"])
        assert ("stealth" in row[3]) == p["stealth"] and ("-5" in row[3]) == (p["passive"] == -5)
    assert "10 + 1 for each hour past 8" in text and "half speed in difficult terrain" in text


def test_t710_distance_and_time():
    assert T.miles(8, "fast") == 30 and T.miles(8, "normal") == 24 and T.miles(8, "slow") == 18 and T.miles(7, "fast") == 28
    assert T.miles(4, "normal", difficult=True) == 6
    assert T.miles(10, "normal") == 30 and T.miles(10, "fast") == 38
    assert T.hours(12, "normal") == 4 and T.hours(12, "normal", difficult=True) == 8


@given(st.floats(0.1, 24), st.sampled_from(["fast", "normal", "slow"]), st.booleans(), st.floats(0, 12))
def test_t710_time_and_distance_agree(h, pace, rough, before):
    m = T.miles(h, pace, rough, before)
    assert T.miles(T.hours(m, pace, rough, before), pace, rough, before) == pytest.approx(m)
    assert T.miles(h, pace, rough, before) <= T.miles(h, pace, False, before) + 1e-9


def test_t710_forced_march_dcs():
    assert T.forced_march(0, 8) == [] and T.forced_march(0, 10) == [11, 12]
    assert T.forced_march(8, 1) == [11] and T.forced_march(9, 1) == [12]
    assert T.forced_march(7.5, 1) == [] and T.forced_march(8.5, 0.5) == [11]


@given(st.floats(0, 12), st.floats(0, 12), st.floats(0, 12))
def test_t710_a_march_in_two_legs_asks_the_same_saves(a, b, c):
    assert T.forced_march(a, b) + T.forced_march(a + b, c) == T.forced_march(a, b + c)


def clock(client, t, cid):
    c = api(client, t, cid, "GET", "/calendar").json()["today"]
    return c["label"], c["time"]


def test_t710_a_leg_moves_the_clock_and_says_what_the_pace_does(world, client):
    t, cid = world["tokens"], world["cid"]
    day, at = clock(client, t, cid)
    assert at == "08:00"
    r = api(client, t, cid, "POST", "/travel", json={"pace": "slow", "miles": 6})
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["hours"], j["miles"], j["today_hours"], j["saves"]) == (3, 6, 3, [])
    assert clock(client, t, cid) == (day, "11:00")
    assert "stealth" in j["effect"].lower()
    lines = [e["payload"]["text"] for e in events(client, t, cid, "player") if e["type"] == "note"]
    assert any("6 miles" in x and "slow" in x for x in lines)
    j = api(client, t, cid, "POST", "/travel", json={"pace": "fast", "hours": 7}).json()
    assert j["today_hours"] == 10 and j["saves"] == [11, 12] and "-5" in j["effect"].replace("−", "-")
    lines = [e["payload"]["text"] for e in events(client, t, cid, "player") if e["type"] == "note"]
    assert any("DC 11" in x and "DC 12" in x for x in lines)


def test_t710_a_new_day_or_a_long_rest_starts_the_count_again(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, FIGHTER)
    api(client, t, cid, "POST", "/travel", json={"pace": "normal", "hours": 6})
    api(client, t, cid, "POST", "/rest", json={"kind": "long", "chars": [c["id"]]})
    assert api(client, t, cid, "GET", "/travel").json()["today_hours"] == 0
    j = api(client, t, cid, "POST", "/travel", json={"pace": "normal", "hours": 1}).json()
    assert j["today_hours"] == 1
    api(client, t, cid, "POST", "/calendar/advance", json={"days": 1})
    assert api(client, t, cid, "GET", "/travel").json()["today_hours"] == 0


def test_t710_a_trial_run_changes_nothing(world, client):
    t, cid = world["tokens"], world["cid"]
    before, n = clock(client, t, cid), len(events(client, t, cid))
    j = api(client, t, cid, "POST", "/travel", json={"pace": "normal", "hours": 9, "dry": True}).json()
    assert j["miles"] == 27 and j["saves"] == [11] and j["dry"] is True
    assert clock(client, t, cid) == before and len(events(client, t, cid)) == n


def test_t710_encounter_rolls_are_the_gms(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    write(campaigns_root / "vale" / "tables" / "road.yaml",
          {"name": "Road trouble", "die": "d4", "entries": [{"range": "1-4", "text": "[[1d4]] bandits"}]})
    ids = [x["id"] for x in api(client, t, cid, "GET", "/rolltables?q=road trouble").json()]
    j = api(client, t, cid, "POST", "/travel", json={"pace": "normal", "hours": 5, "table": ids[0], "every": 2}).json()
    assert [x["at"] for x in j["rolls"]] == ["10:00", "12:00"] and all("bandits" in x["text"] for x in j["rolls"])
    assert len([e for e in events(client, t, cid) if e["type"] == "rolltable.rolled"]) == 2
    assert not [e for e in events(client, t, cid, "player") if e["type"] == "rolltable.rolled"]
    r = api(client, t, cid, "POST", "/travel", json={"pace": "normal", "hours": 5, "table": "pack/none", "every": 2})
    assert r.status_code == 404 and clock(client, t, cid)[1] == "13:00"        # nothing moved


@pytest.mark.parametrize("role,body,code", [
    ("player", {"pace": "slow", "hours": 1}, 403), ("dm", {"pace": "slow"}, 422),
    ("dm", {"pace": "slow", "hours": 1, "miles": 1}, 422), ("dm", {"pace": "gallop", "hours": 1}, 422),
    ("dm", {"pace": "slow", "hours": 0}, 422), ("dm", {"pace": "slow", "hours": 25}, 422),
    ("dm", {"pace": "slow", "miles": 500}, 422), ("dm", {"pace": "slow", "hours": 3, "every": 1}, 422)])
def test_t710_refusals(world, client, role, body, code):
    assert api(client, world["tokens"], world["cid"], "POST", "/travel", role, json=body).status_code == code


# --- T7.11 backups --------------------------------------------------------------------------------------------
def test_t711_on_by_default_beside_the_data(tmp_path, monkeypatch):
    monkeypatch.delenv("DMSUITE_BACKUP_DIR", raising=False)
    s = Settings(data_dir=tmp_path / "data", _env_file=None)
    assert s.backup_dir == (tmp_path / "dmsuite-backups").resolve()
    monkeypatch.setenv("DMSUITE_BACKUP_DIR", "")
    assert Settings(data_dir=tmp_path / "data", _env_file=None).backup_dir is None
    monkeypatch.setenv("DMSUITE_BACKUP_DIR", str(tmp_path / "b"))
    assert Settings(data_dir=tmp_path / "data", _env_file=None).backup_dir == (tmp_path / "b").resolve()
    assert Settings(data_dir=tmp_path / "data", backup_dir=None, _env_file=None).backup_dir is None


def test_t711_data_inside_the_repo_gets_no_default(monkeypatch):
    from dmsuite.server.config import REPO_ROOT
    monkeypatch.delenv("DMSUITE_BACKUP_DIR", raising=False)
    assert Settings(data_dir=REPO_ROOT / "software" / "data", _env_file=None).backup_dir is None


def test_t711_an_admin_sees_the_last_one_and_takes_another(world, client, settings):
    t = world["tokens"]
    r = client.get("/api/admin/backups", headers=auth(t["dm"]))
    assert r.status_code == 200 and r.json()["last"] is None and r.json()["on"] is True
    r = client.post("/api/admin/backups", headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["last"]["name"].startswith("dmsuite-backup-") and j["last"]["size"] > 0 and j["problem"] is None
    assert (settings.backup_dir / j["last"]["name"]).is_file()
    assert client.get("/api/admin/backups", headers=auth(t["dm"])).json()["last"] == j["last"]
    for method in ("get", "post"):
        assert getattr(client, method)("/api/admin/backups", headers=auth(t["player"])).status_code == 403


def test_t711_old_ones_go_and_other_files_stay(world, client, settings):
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    write(settings.backup_dir / "mine.txt", "keep me")
    settings.backup_keep = 2
    for _ in range(4):
        assert client.post("/api/admin/backups", headers=auth(world["tokens"]["dm"])).status_code == 200
    assert len(B._archives(settings.backup_dir)) == 2 and (settings.backup_dir / "mine.txt").is_file()


def test_t711_turned_off_and_failures_are_said(tmp_path, campaigns_root, monkeypatch):
    from tests.dmsuite.conftest import bootstrap
    s = Settings(data_dir=tmp_path / "d2", campaign_roots=[campaigns_root], backup_dir=None, bcrypt_rounds=4,
                 login_rate_limit="1000/minute", _env_file=None)
    with TestClient(create_app(s)) as c:
        dm = bootstrap(c)
        assert c.get("/api/admin/backups", headers=auth(dm)).json()["on"] is False
        assert c.post("/api/admin/backups", headers=auth(dm)).status_code == 409
    s = Settings(data_dir=tmp_path / "d3", campaign_roots=[campaigns_root], backup_dir=tmp_path / "b3", bcrypt_rounds=4,
                 login_rate_limit="1000/minute", _env_file=None)
    with TestClient(create_app(s)) as c:
        dm = bootstrap(c)

        def full(*a, **k):
            raise OSError("No space left on device")
        monkeypatch.setattr(B, "backup", full)
        r = c.post("/api/admin/backups", headers=auth(dm))
        assert r.status_code == 500 and "No space left" in r.json()["detail"]
        assert "No space left" in c.get("/api/admin/backups", headers=auth(dm)).json()["problem"]


# --- T7.12 party and reactions ------------------------------------------------------------------------------------
def test_t712_party_shows_ac_and_passives(world, client):
    t, cid = world["tokens"], world["cid"]
    c = create(client, t, cid, {**FIGHTER, "inventory": [{"name": "Cloak", "slug": "cloak-of-protection", "worn": True,
                                                         "attuned": True}]})
    row = api(client, t, cid, "GET", "/party").json()["pcs"][0]
    assert set(row["passives"]) == {"perception", "insight", "investigation"} and isinstance(row["ac"], int)
    assert row["ac"] == c["derived"]["ac"] == 19 and row["passives"] == c["derived"]["passives"]


def tracker():
    tr = Tracker(None)
    for i, n in enumerate("abc"):
        tr.add({"id": n, "name": n, "init": 20 - i})
    tr.start()
    return tr


def test_t712_a_used_reaction_comes_back_when_its_turn_starts():
    tr = tracker()
    for n in "abc":
        assert tr.react(n, True)["reacted"] is True
    tr.next()
    assert [bool(e.get("reacted")) for e in tr.order()] == [True, False, True]
    tr.next(), tr.next()
    assert [bool(e.get("reacted")) for e in tr.order()] == [False, False, False]
    tr.react("b", True)
    assert "reacted" not in tr.react("b", False)


def test_t712_the_mark_survives_storage_and_a_removed_turn():
    tr = tracker()
    tr.react("b", True), tr.react("c", True)
    tr = Tracker(json.loads(json.dumps(tr.to_dict())))
    assert tr.find("c")["reacted"] is True
    tr.remove("a")                                   # the turn passes to b
    assert tr.cur == "b" and "reacted" not in tr.find("b") and tr.find("c")["reacted"] is True


def test_t712_the_gm_marks_anyone_and_a_player_their_own(table, client):  # noqa: F811
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    gob = add(client, table, kind="monster", monster="goblin", x=4).json()
    st_ = ini(client, table, "dm", "add", {"tokens": [pc["id"], gob["id"]]}).json()
    ids = {e["token"]: e["id"] for e in st_["entries"]}

    def mark(role, tok, used=True):
        return ini(client, table, role, "reaction", {"entry": ids.get(tok, tok), "used": used})
    assert mark("player", pc["id"]).status_code == 200
    assert mark("player", gob["id"]).status_code == 403 and mark("spectator", pc["id"]).status_code == 403
    entries = {e["token"]: e.get("reacted") for e in mark("dm", gob["id"]).json()["entries"]}
    assert entries == {pc["id"]: True, gob["id"]: True}
    seen = {e["token"]: e["reacted"] for e in mark("player", pc["id"], False).json()["entries"]}
    assert seen == {pc["id"]: False, gob["id"]: True}
    assert mark("dm", "nope").status_code == 404
