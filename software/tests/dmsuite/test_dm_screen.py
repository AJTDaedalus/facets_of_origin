"""T4.4, T4.5 and T4.7 over HTTP: the rules reference, roll tables, time of day and weather."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_sessions import chat  # noqa: F401  (the socket helper, reused below)


# --- T4.4 rules ----------------------------------------------------------------------------------------------

def test_rules_list_in_book_order_with_conditions(world, client):
    t = world["tokens"]
    rows = client.get("/api/rules", headers=auth(t["player"])).json()
    names = [r["name"] for r in rows["sections"]]
    assert names.index("Combat") < names.index("The Order of Combat") < names.index("Resting")
    assert any(r["kind"] == "condition" and r["name"] == "Prone" for r in rows["sections"])
    assert "CC BY 4.0" in rows["attribution"] or "Creative Commons" in rows["attribution"]


def test_rules_search(world, client):
    t = world["tokens"]
    rows = client.get("/api/rules?q=short rest", headers=auth(t["player"])).json()["sections"]
    assert rows and rows[0]["name"] == "Short Rest"
    assert client.get("/api/rules?q=" + "x" * 300, headers=auth(t["player"])).status_code == 422


def test_rule_section_and_condition_text(world, client):
    t = world["tokens"]
    r = client.get("/api/rules/rule/madness-effects", headers=auth(t["player"])).json()
    assert r["name"] == "Madness Effects" and "| d100" in r["text"]
    assert [x["name"] for x in r["tables"]] == ["Short-Term Madness", "Long-Term Madness", "Indefinite Madness"]
    c = client.get("/api/rules/condition/prone", headers=auth(t["player"])).json()
    assert c["name"] == "Prone" and "crawl" in c["text"]


@pytest.mark.parametrize("path", ["/api/rules/rule/no-such-thing", "/api/rules/monster/goblin"])
def test_unknown_rule_is_404(world, client, path):
    assert client.get(path, headers=auth(world["tokens"]["player"])).status_code == 404


def test_rules_need_a_login(client):
    assert client.get("/api/rules").status_code == 401


# --- T4.5 roll tables ----------------------------------------------------------------------------------------

@pytest.fixture
def tables(world, campaigns_root):
    folder = campaigns_root / "vale"
    (folder / "tables" / "names").mkdir(parents=True)
    (folder / "tables" / "names" / "dwarf.yaml").write_text("name: Dwarf names\ndie: pick\nentries: [Dain]\n", encoding="utf-8", newline="\n")
    (folder / "tables" / "weather.yaml").write_text(
        "name: Moor weather\ndie: d4\nentries:\n- {range: 1-4, text: 'Fog, {{table:names/dwarf}} says'}\n", encoding="utf-8", newline="\n")
    (folder / "tables" / "broken.yaml").write_text("die: [\n", encoding="utf-8", newline="\n")
    (folder / "book").mkdir()
    (folder / "book" / "omens.md").write_text("# Omens\n\n| d2 | Omen |\n|-|-|\n| 1-2 | A crow |\n\n"
                                              ":::secret\n## Hidden\n| d2 | x |\n|-|-|\n| 1-2 | Doom |\n:::\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
                                          "book: book\nweather_table: Moor weather\n", encoding="utf-8", newline="\n")
    return world


def turl(cid, rest=""):
    return f"/api/campaigns/{cid}/rolltables{rest}"


def test_list_has_pack_book_and_srd_tables(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    rows = client.get(turl(cid), headers=auth(t["dm"])).json()
    by = {r["id"]: r for r in rows}
    assert by["pack/names/dwarf"]["name"] == "Dwarf names"
    assert by["book/omens/1"]["name"] == "Omens" and by["book/omens/2"]["name"] == "Hidden"
    assert any(r["source"] == "srd" and r["name"] == "Short-Term Madness" for r in rows)
    assert not by["pack/broken"]["ok"] and by["pack/broken"]["problems"]


def test_list_search(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    assert [r["name"] for r in client.get(turl(cid, "?q=dwarf"), headers=auth(t["dm"])).json()] == ["Dwarf names"]


@pytest.mark.parametrize("who", ["player", "spectator", "outsider"])
def test_players_cant_list_read_or_roll(tables, client, who):
    t, cid = tables["tokens"], tables["cid"]
    assert client.get(turl(cid), headers=auth(t[who])).status_code == 403
    assert client.get(turl(cid, "/pack/names/dwarf"), headers=auth(t[who])).status_code == 403
    assert client.post(turl(cid, "/roll"), json={"id": "pack/names/dwarf"}, headers=auth(t[who])).status_code == 403


def test_read_one(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    r = client.get(turl(cid, "/book/omens/1"), headers=auth(t["dm"])).json()
    assert r["entries"] == [{"lo": 1, "hi": 2, "text": "A crow", "weight": 1}]
    assert client.get(turl(cid, "/pack/nope"), headers=auth(t["dm"])).status_code == 404


def events(client, t, cid, who):
    return client.get(f"/api/campaigns/{cid}/events", headers=auth(t[who])).json()


def test_a_roll_is_secret_by_default_and_nested_tables_resolve(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    r = client.post(turl(cid, "/roll"), json={"id": "pack/weather"}, headers=auth(t["dm"])).json()
    assert r["text"] == "Fog, Dain says" and r["table"] == "Moor weather" and 1 <= r["roll"] <= 4
    assert [e for e in events(client, t, cid, "codm") if e["type"] == "rolltable.rolled"]
    assert not [e for e in events(client, t, cid, "player") if e["type"] == "rolltable.rolled"]


def test_a_shown_roll_reaches_everyone(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    client.post(turl(cid, "/roll"), json={"id": "book/omens/1", "show": True}, headers=auth(t["dm"]))
    got = [e for e in events(client, t, cid, "player") if e["type"] == "rolltable.rolled"]
    assert got and got[0]["payload"]["text"] == "A crow"


def test_showing_an_earlier_secret_roll(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    r = client.post(turl(cid, "/roll"), json={"id": "pack/names/dwarf"}, headers=auth(t["dm"])).json()
    assert client.post(turl(cid, "/show"), json={"seq": r["seq"]}, headers=auth(t["player"])).status_code == 403
    assert client.post(turl(cid, "/show"), json={"seq": r["seq"]}, headers=auth(t["dm"])).status_code == 200
    got = [e for e in events(client, t, cid, "player") if e["type"] == "rolltable.rolled"]
    assert len(got) == 1 and got[0]["payload"]["text"] == "Dain" and got[0]["payload"]["shown"]
    assert client.post(turl(cid, "/show"), json={"seq": r["seq"]}, headers=auth(t["dm"])).status_code == 409


def test_show_only_takes_a_table_roll_from_this_campaign(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    chat_seq = chat(client, t, cid, "a whisper", who="dm")["seq"]
    assert client.post(turl(cid, "/show"), json={"seq": chat_seq}, headers=auth(t["dm"])).status_code == 404
    assert client.post(turl(cid, "/show"), json={"seq": 99999}, headers=auth(t["dm"])).status_code == 404


def test_rolling_a_broken_or_unknown_table(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    assert client.post(turl(cid, "/roll"), json={"id": "pack/broken"}, headers=auth(t["dm"])).status_code == 409
    assert client.post(turl(cid, "/roll"), json={"id": "pack/nope"}, headers=auth(t["dm"])).status_code == 404


def test_pack_tables_folder_leading_out_is_ignored(tables, client, tmp_path, campaigns_root):
    import os
    t, cid = tables["tokens"], tables["cid"]
    outside = tmp_path / "out"
    outside.mkdir()
    (outside / "leak.yaml").write_text("die: pick\nentries: [secret]\n", encoding="utf-8", newline="\n")
    os.symlink(outside, campaigns_root / "vale" / "tables" / "linked")
    os.symlink(outside / "leak.yaml", campaigns_root / "vale" / "tables" / "file.yaml")
    ids = [r["id"] for r in client.get(turl(cid), headers=auth(t["dm"])).json()]
    assert not [i for i in ids if "leak" in i or "linked" in i or i == "pack/file"]


def test_an_edited_pack_table_is_read_again(tables, client, campaigns_root):
    t, cid = tables["tokens"], tables["cid"]
    f = campaigns_root / "vale" / "tables" / "names" / "dwarf.yaml"
    client.post(turl(cid, "/roll"), json={"id": "pack/names/dwarf"}, headers=auth(t["dm"]))
    f.write_text("name: Dwarf names\ndie: pick\nentries: [Thorin]\n", encoding="utf-8", newline="\n")
    import os
    import time
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert client.post(turl(cid, "/roll"), json={"id": "pack/names/dwarf"}, headers=auth(t["dm"])).json()["text"] == "Thorin"


# --- T4.7 time and weather -----------------------------------------------------------------------------------

def cal(client, t, cid, who="player"):
    return client.get(f"/api/campaigns/{cid}/calendar", headers=auth(t[who])).json()


def advance(client, t, cid, who="dm", **body):
    return client.post(f"/api/campaigns/{cid}/calendar/advance", json=body, headers=auth(t[who]))


@pytest.fixture
def odd(world, campaigns_root):
    (campaigns_root / "vale" / "campaign.yaml").write_text(
        "title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
        "calendar:\n  months: [{name: Thaw, days: 3}, {name: Bloom, days: 2}]\n  start: 1203-2-2\n"
        "  start_time: '22:30'\n", encoding="utf-8", newline="\n")
    return world


def test_time_starts_at_the_configured_hour_and_crosses_midnight_and_year_end(odd, client):
    t, cid = odd["tokens"], odd["cid"]
    assert cal(client, t, cid)["today"]["time"] == "22:30"
    d = advance(client, t, cid, hours=2).json()["today"]
    assert (d["time"], d["label"]) == ("00:30", "1 Thaw 1204")
    d = advance(client, t, cid, minutes=-45).json()["today"]
    assert (d["time"], d["label"]) == ("23:45", "2 Bloom 1203")
    d = advance(client, t, cid, days=1, hours=1, minutes=15).json()["today"]
    assert (d["time"], d["label"]) == ("01:00", "2 Thaw 1204")


def test_time_defaults_to_eight_in_the_morning(world, client):
    t, cid = world["tokens"], world["cid"]
    assert cal(client, t, cid)["today"]["time"] == "08:00"


def test_old_stored_dates_without_a_time_still_read(world, client, app):
    from dmsuite.storage.models import KeyValue
    t, cid = world["tokens"], world["cid"]
    app.state.db.write_sync(lambda s: s.add(KeyValue(key=f"calendar:{cid}", value="5-3-4")))
    today = cal(client, t, cid)["today"]
    assert (today["year"], today["month"], today["day"], today["time"]) == (5, 3, 4, "08:00")


@pytest.mark.parametrize("body", [{"hours": 100000}, {"minutes": 10 ** 9}, {"days": 4000}, {"hours": 1.5}])
def test_bad_advances(world, client, body):
    t, cid = world["tokens"], world["cid"]
    assert advance(client, t, cid, **body).status_code == 422


def test_players_cant_advance_or_set_weather(world, client):
    t, cid = world["tokens"], world["cid"]
    assert advance(client, t, cid, who="player", hours=1).status_code == 403
    assert client.post(f"/api/campaigns/{cid}/weather", json={"text": "Sun"},
                       headers=auth(t["player"])).status_code == 403


def test_advance_event_carries_the_time(world, client):
    t, cid = world["tokens"], world["cid"]
    advance(client, t, cid, hours=1)
    ev = [e for e in events(client, t, cid, "player") if e["type"] == "time.advanced"][-1]
    assert ev["payload"]["time"] == "09:00" and ev["payload"]["minutes"] == 60


def test_weather_by_hand_is_shown_to_everyone(world, client):
    t, cid = world["tokens"], world["cid"]
    assert cal(client, t, cid)["weather"] is None
    r = client.post(f"/api/campaigns/{cid}/weather", json={"text": "Cold rain"}, headers=auth(t["dm"]))
    assert r.json()["weather"] == "Cold rain"
    assert cal(client, t, cid)["weather"] == "Cold rain"
    ev = [e for e in events(client, t, cid, "player") if e["type"] == "weather.changed"]
    assert ev and ev[-1]["payload"]["text"] == "Cold rain"


def test_weather_rolled_from_the_named_table(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    r = client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(t["dm"])).json()
    assert r["weather"] == "Fog, Dain says"
    assert cal(client, t, cid, "dm")["weather_table"] == "Moor weather"
    assert "weather_table" not in cal(client, t, cid, "player")


def test_weather_roll_without_a_table(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    assert client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(t["dm"])).status_code == 409
    (campaigns_root / "vale" / "campaign.yaml").write_text(
        "title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nweather_table: Nothing Here\n", encoding="utf-8", newline="\n")
    r = client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(t["dm"]))
    assert r.status_code == 409 and "Nothing Here" in r.json()["detail"]


@pytest.mark.parametrize("body", [{}, {"text": ""}, {"text": "x" * 300}, {"text": "a", "roll": True}])
def test_bad_weather(world, client, body):
    t, cid = world["tokens"], world["cid"]
    assert client.post(f"/api/campaigns/{cid}/weather", json=body, headers=auth(t["dm"])).status_code == 422


def test_clear_weather(world, client):
    t, cid = world["tokens"], world["cid"]
    client.post(f"/api/campaigns/{cid}/weather", json={"text": "Sun"}, headers=auth(t["dm"]))
    client.post(f"/api/campaigns/{cid}/weather", json={"clear": True}, headers=auth(t["dm"]))
    assert cal(client, t, cid)["weather"] is None



# --- review fixes (docs/REVIEW_dmsuite_p4_screen.md) ----------------------------------------------------

def test_r1_a_shown_roll_gives_players_only_the_result(tables, client, campaigns_root):
    t, cid = tables["tokens"], tables["cid"]
    (campaigns_root / "vale" / "tables" / "plot.yaml").write_text(
        "die: pick\nentries: ['{{table:Secret Ambush Plans}} {{table:names/dwarf}} [[1d99999]]']\n", encoding="utf-8", newline="\n")
    r = client.post(turl(cid, "/roll"), json={"id": "pack/plot", "show": True}, headers=auth(t["dm"])).json()
    assert r["problems"] and r["nested"]                    # the GM's answer keeps them
    got = [e for e in events(client, t, cid, "player") if e["type"] == "rolltable.rolled"]
    assert set(got[0]["payload"]) == {"table", "die", "roll", "text", "shown"}
    assert "Secret Ambush Plans" not in str(got[0]["payload"]).replace(got[0]["payload"]["text"], "")


def test_r4_a_deeply_nested_yaml_file_is_reported(tables, client, campaigns_root):
    t, cid = tables["tokens"], tables["cid"]
    (campaigns_root / "vale" / "tables" / "deep.yaml").write_text("[" * 100000, encoding="utf-8", newline="\n")
    rows = {r["id"]: r for r in client.get(turl(cid), headers=auth(t["dm"])).json()}
    assert not rows["pack/deep"]["ok"] and rows["pack/deep"]["problems"]
    assert client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(t["dm"])).status_code == 200


def test_r4_a_broken_campaign_yaml_doesnt_break_the_calendar(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    (campaigns_root / "vale" / "campaign.yaml").write_bytes(b"title: \xff\xfe\n")
    assert client.get(f"/api/campaigns/{cid}/calendar", headers=auth(t["dm"])).status_code == 200


def test_r6_weather_that_lands_on_a_gap_isnt_published(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "tables").mkdir()
    (folder / "tables" / "w.yaml").write_text("name: W\ndie: d6\nentries: [{range: '1', text: Sun}]\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
                                          "weather_table: W\n", encoding="utf-8", newline="\n")
    codes = {client.post(f"/api/campaigns/{cid}/weather", json={"roll": True}, headers=auth(t["dm"])).status_code
             for _ in range(40)}
    assert codes == {200, 409}
    texts = {e["payload"]["text"] for e in events(client, t, cid, "player") if e["type"] == "weather.changed"}
    assert texts == {"Sun"}


def test_r7_advance_reports_what_passed_and_refuses_nothing(world, client):
    t, cid = world["tokens"], world["cid"]
    assert advance(client, t, cid).status_code == 422
    advance(client, t, cid, hours=8)
    ev = [e for e in events(client, t, cid, "player") if e["type"] == "time.advanced"][-1]
    assert ev["payload"]["minutes"] == 480 and "days" not in ev["payload"]
    advance(client, t, cid, days=-3650)                          # clamped at the start of year 0
    ev = [e for e in events(client, t, cid, "player") if e["type"] == "time.advanced"][-1]
    assert ev["payload"]["minutes"] > -3650 * 24 * 60


def test_r9_a_book_table_in_a_secret_block_is_marked(tables, client):
    t, cid = tables["tokens"], tables["cid"]
    rows = {r["id"]: r for r in client.get(turl(cid), headers=auth(t["dm"])).json()}
    assert rows["book/omens/1"]["secret"] is False and rows["book/omens/2"]["secret"] is True


def test_r5_rules_list_has_no_duplicates(world, client):
    rows = client.get("/api/rules", headers=auth(world["tokens"]["player"])).json()["sections"]
    keys = [(r["kind"], r["slug"]) for r in rows]
    assert len(keys) == len(set(keys))
