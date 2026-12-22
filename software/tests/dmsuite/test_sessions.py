"""T4.1: sessions. One runs at a time per campaign, and events written while it runs say so (P4-D1)."""
import pytest
from fastapi.testclient import TestClient

from dmsuite.server.main import create_app
from tests.dmsuite.conftest import auth


def url(cid, rest=""):
    return f"/api/campaigns/{cid}/sessions{rest}"


def create(client, t, cid, title="The Road North", who="dm", **extra):
    return client.post(url(cid), json={"title": title, **extra}, headers=auth(t[who]))


def events(client, t, cid, who="dm"):
    return client.get(f"/api/campaigns/{cid}/events", headers=auth(t[who])).json()


def chat(client, t, cid, text, who="dm"):
    """Send a chat line over the socket and return its stored event."""
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "token": t[who], "campaign": cid, "since": 10 ** 9})
        ws.receive_json()
        ws.send_json({"type": "chat", "text": text, "cid": "c"})
        while True:
            m = ws.receive_json()
            if m["type"] == "event" and m["event"]["type"] == "chat" and m["event"]["payload"]["text"] == text:
                return m["event"]
            assert m["type"] != "error", m


def test_gm_creates_numbered_sessions(world, client):
    t, cid = world["tokens"], world["cid"]
    a = create(client, t, cid).json()
    b = create(client, t, cid, title="Into the Cellar").json()
    assert (a["number"], a["status"], a["title"]) == (1, "planned", "The Road North")
    assert b["number"] == 2
    listed = client.get(url(cid), headers=auth(t["player"])).json()
    assert [s["number"] for s in listed] == [1, 2]


def test_explicit_number_must_be_free(world, client):
    t, cid = world["tokens"], world["cid"]
    assert create(client, t, cid, number=5).json()["number"] == 5
    assert create(client, t, cid, number=5).status_code == 409
    assert create(client, t, cid).json()["number"] == 6


@pytest.mark.parametrize("who", ["player", "spectator", "outsider"])
def test_only_gms_create_start_and_end(world, client, who):
    t, cid = world["tokens"], world["cid"]
    assert create(client, t, cid, who=who).status_code == 403
    create(client, t, cid)
    assert client.post(url(cid, "/1/start"), headers=auth(t[who])).status_code == 403
    assert client.post(url(cid, "/1/end"), headers=auth(t[who])).status_code == 403


def test_codm_may_run_a_session(world, client):
    t, cid = world["tokens"], world["cid"]
    assert create(client, t, cid, who="codm").status_code == 200
    assert client.post(url(cid, "/1/start"), headers=auth(t["codm"])).json()["status"] == "running"


def test_outsider_cant_list(world, client):
    t, cid = world["tokens"], world["cid"]
    assert client.get(url(cid), headers=auth(t["outsider"])).status_code == 403


def test_start_and_end_record_times_dates_and_events(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    s = client.post(url(cid, "/1/start"), headers=auth(t["dm"])).json()
    assert s["status"] == "running" and s["started"] and s["date_start"]
    e = client.post(url(cid, "/1/end"), headers=auth(t["dm"])).json()
    assert e["status"] == "ended" and e["ended"] and e["date_end"]
    types = [(ev["type"], ev["session"]) for ev in events(client, t, cid, "player")]
    assert ("session.started", 1) in types and ("session.ended", 1) in types


def test_one_session_runs_at_a_time(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    create(client, t, cid)
    assert client.post(url(cid, "/1/start"), headers=auth(t["dm"])).status_code == 200
    r = client.post(url(cid, "/2/start"), headers=auth(t["dm"]))
    assert r.status_code == 409


def test_a_running_session_doesnt_block_another_campaign(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    other = [c for c in client.get("/api/campaigns", headers=auth(t["dm"])).json() if c["id"] != cid][0]["id"]
    create(client, t, other)
    assert client.post(url(other, "/1/start"), headers=auth(t["dm"])).status_code == 200


def test_state_changes_are_checked(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    assert client.post(url(cid, "/1/end"), headers=auth(t["dm"])).status_code == 409        # not running
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    assert client.post(url(cid, "/1/start"), headers=auth(t["dm"])).status_code == 409      # already running
    client.post(url(cid, "/1/end"), headers=auth(t["dm"]))
    assert client.post(url(cid, "/1/start"), headers=auth(t["dm"])).status_code == 409      # ended is final
    assert client.post(url(cid, "/9/start"), headers=auth(t["dm"])).status_code == 404


def test_events_are_tagged_only_while_a_session_runs(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    assert chat(client, t, cid, "before")["session"] is None
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    assert chat(client, t, cid, "during", who="player")["session"] == 1
    client.post(url(cid, "/1/end"), headers=auth(t["dm"]))
    assert chat(client, t, cid, "after")["session"] is None
    by_text = {e["payload"]["text"]: e["session"] for e in events(client, t, cid) if e["type"] == "chat"}
    assert by_text == {"before": None, "during": 1, "after": None}


def test_rename_and_delete(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    r = client.patch(url(cid, "/1"), json={"title": "Renamed"}, headers=auth(t["dm"]))
    assert r.json()["title"] == "Renamed"
    assert client.patch(url(cid, "/1"), json={"title": "x"}, headers=auth(t["player"])).status_code == 403
    assert client.delete(url(cid, "/1"), headers=auth(t["dm"])).status_code == 200
    assert client.get(url(cid), headers=auth(t["dm"])).json() == []


def test_only_a_planned_session_can_be_deleted(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    assert client.delete(url(cid, "/1"), headers=auth(t["dm"])).status_code == 409


@pytest.mark.parametrize("bad", [{"title": ""}, {"title": "x" * 200}, {"title": "ok", "number": 0},
                                 {"title": "ok", "number": 100000}])
def test_bad_input(world, client, bad):
    t, cid = world["tokens"], world["cid"]
    assert client.post(url(cid), json=bad, headers=auth(t["dm"])).status_code == 422


def test_players_dont_see_the_plan_path(world, client):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    assert "plan" in client.get(url(cid), headers=auth(t["dm"])).json()[0]
    assert "plan" not in client.get(url(cid), headers=auth(t["player"])).json()[0]


def test_the_session_keeps_running_across_a_restart(world, client, settings):
    t, cid = world["tokens"], world["cid"]
    create(client, t, cid)
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    client.__exit__(None, None, None)
    with TestClient(create_app(settings)) as c2:
        assert c2.get(url(cid), headers=auth(t["dm"])).json()[0]["status"] == "running"
        assert chat(c2, t, cid, "after the restart")["session"] == 1
        assert c2.post(url(cid, "/1/end"), headers=auth(t["dm"])).json()["status"] == "ended"


def test_in_world_date_comes_from_the_calendar(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    (campaigns_root / "vale" / "campaign.yaml").write_text(
        "title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
        "calendar:\n  months: [{name: Thaw, days: 30}]\n  start: 1203-1-12\n", encoding="utf-8", newline="\n")
    create(client, t, cid)
    s = client.post(url(cid, "/1/start"), headers=auth(t["dm"])).json()
    assert s["date_start"] == "1203-1-12"
    client.post(f"/api/campaigns/{cid}/calendar/advance", json={"days": 3}, headers=auth(t["dm"]))
    assert client.post(url(cid, "/1/end"), headers=auth(t["dm"])).json()["date_end"] == "1203-1-15"


def test_migration_0010_keeps_old_events_and_allows_one_running_session(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from dmsuite.storage.db import MIGRATIONS, Database

    db = Database(tmp_path / "x.db")
    db.migrate()
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db.path}")
    cfg.attributes["engine"] = db.engine
    command.downgrade(cfg, "0009")
    with db.engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO campaign (id, slug, title, folder, created) "
                             "VALUES (1, 'c', 'C', '/x', '2026-01-01')"))
        conn.execute(sa.text("INSERT INTO event (campaign_id, seq, ts, type, audience, payload) "
                             "VALUES (1, 1, '2026-01-01', 'chat', 'all', '{}')"))
    command.upgrade(cfg, "head")
    with db.engine.begin() as conn:
        assert conn.execute(sa.text("SELECT session FROM event")).scalar() is None
        conn.execute(sa.text("INSERT INTO game_session (campaign_id, number, title, status) "
                             "VALUES (1, 1, 'a', 'running'), (1, 2, 'b', 'planned'), (1, 3, 'c', 'ended')"))
    with pytest.raises(sa.exc.IntegrityError):
        with db.engine.begin() as conn:
            conn.execute(sa.text("UPDATE game_session SET status = 'running' WHERE number = 2"))
