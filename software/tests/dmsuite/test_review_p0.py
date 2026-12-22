"""Regression tests for docs/REVIEW_dmsuite_p0.md (R1-R12)."""
import asyncio
import random
import time

import pytest

from dmsuite.rules5e.dice import DiceError, roll
from tests.dmsuite.conftest import auth, bootstrap, make_campaign, register
from tests.dmsuite.test_events_ws import connect, send


def member_id(client, t, username, cid):
    return {m["username"]: m["user_id"] for m in
            client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}[username]


def drain_until(sock, pred, limit=50):
    got = []
    for _ in range(limit):
        m = sock.receive_json()
        got.append(m)
        if pred(m):
            return got
    raise AssertionError("never saw the expected message")


# R1 --------------------------------------------------------------------------------------------
def test_r1_demoted_codm_socket_stops_getting_gm_events(world, client):
    t, cid = world["tokens"], world["cid"]
    wsc, codm, _ = connect(client, t["codm"], cid)
    wsp, pl, _ = connect(client, t["player"], cid)
    uid = member_id(client, t, "codm_user", cid)
    assert client.patch(f"/api/campaigns/{cid}/members/{uid}", json={"role": "spectator"},
                        headers=auth(t["dm"])).status_code == 200
    send(pl, {"type": "chat", "text": "WHISPER-1", "to": "gm", "cid": "w"})
    send(pl, {"type": "chat", "text": "public", "cid": "p"})
    got = drain_until(codm, lambda m: m.get("type") == "event" and m["event"]["payload"].get("text") == "public")
    assert "WHISPER-1" not in repr(got)
    wsc.__exit__(None, None, None)
    wsp.__exit__(None, None, None)


def test_r1_removed_member_socket_is_closed(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, codm, _ = connect(client, t["codm"], cid)
    uid = member_id(client, t, "codm_user", cid)
    client.delete(f"/api/campaigns/{cid}/members/{uid}", headers=auth(t["dm"]))
    msg = codm.receive_json()
    assert msg["type"] == "closed"
    ws.__exit__(None, None, None)


def test_r1_logout_closes_sockets(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    client.post("/api/auth/logout", headers=auth(t["player"]))
    assert pl.receive_json()["type"] == "closed"
    ws.__exit__(None, None, None)


# R2 --------------------------------------------------------------------------------------------
def test_r2_overlong_password_is_a_422_not_a_500(client):
    for pw in ("a" * 100, "ü" * 40):
        r = client.post("/api/auth/bootstrap", json={"username": "adminx", "password": pw})
        assert r.status_code == 422, (pw, r.status_code)


# R3 --------------------------------------------------------------------------------------------
def test_r3_backlog_is_filtered_before_paging(world, client, app):
    from dmsuite.table.events import append
    t, cid = world["tokens"], world["cid"]

    def flood(s):
        for i in range(1200):
            append(s, cid, None, "chat", {"text": f"g{i}"}, audience="gm")
        append(s, cid, None, "chat", {"text": "VISIBLE"}, audience="all")
    app.state.db.write_sync(flood)
    events = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["player"])).json()
    assert [e["payload"]["text"] for e in events] == ["VISIBLE"]
    ws, pl, w = connect(client, t["player"], cid)
    backlog = list(w["events"])
    while w.get("more"):
        w = pl.receive_json()
        backlog += w["events"]
    assert [e["payload"]["text"] for e in backlog] == ["VISIBLE"]
    ws.__exit__(None, None, None)


def test_r3_gm_backlog_arrives_in_pages_without_gaps(world, client, app):
    from dmsuite.table.events import append
    t, cid = world["tokens"], world["cid"]
    app.state.db.write_sync(lambda s: [append(s, cid, None, "chat", {"text": str(i)}) for i in range(1300)])
    ws, dm, w = connect(client, t["dm"], cid)
    seqs = [e["seq"] for e in w["events"]]
    while w.get("more"):
        w = dm.receive_json()
        assert w["type"] == "backlog"
        seqs += [e["seq"] for e in w["events"]]
    assert seqs == list(range(1, 1301))
    ws.__exit__(None, None, None)


# R4 --------------------------------------------------------------------------------------------
def test_r4_login_limit_uses_the_tunnel_client_address_and_counts_failures(tmp_path):
    from fastapi.testclient import TestClient
    from dmsuite.server.config import Settings
    from dmsuite.server.main import create_app
    s = Settings(data_dir=tmp_path, login_rate_limit="3/minute", bcrypt_rounds=4, _env_file=None)
    with TestClient(create_app(s)) as c:
        bootstrap(c)
        for _ in range(4):
            c.post("/api/auth/login", json={"username": "nobody", "password": "x"},
                   headers={"CF-Connecting-IP": "203.0.113.9"})
        ok = c.post("/api/auth/login", json={"username": "dungeonmaster", "password": "correct horse"},
                    headers={"CF-Connecting-IP": "198.51.100.7"})
        assert ok.status_code == 200
        for _ in range(5):                                   # successes don't count against anyone
            assert c.post("/api/auth/login", json={"username": "dungeonmaster", "password": "correct horse"},
                          headers={"CF-Connecting-IP": "198.51.100.7"}).status_code == 200


def test_r4_a_username_gets_its_own_failure_bucket(tmp_path):
    from fastapi.testclient import TestClient
    from dmsuite.server.config import Settings
    from dmsuite.server.main import create_app
    s = Settings(data_dir=tmp_path, login_rate_limit="3/minute", bcrypt_rounds=4, _env_file=None)
    with TestClient(create_app(s)) as c:
        bootstrap(c)
        codes = [c.post("/api/auth/login", json={"username": "dungeonmaster", "password": "wrong"},
                        headers={"CF-Connecting-IP": f"10.0.0.{i}"}).status_code for i in range(6)]
    assert codes[:3] == [401] * 3 and 429 in codes[3:]


# R5 --------------------------------------------------------------------------------------------
def test_r5_bad_invite_is_refused_without_touching_the_writer(client, app, monkeypatch):
    calls = []
    orig = app.state.db.write_sync
    monkeypatch.setattr(app.state.db, "write_sync", lambda fn: calls.append(1) or orig(fn))
    bootstrap(client)
    calls.clear()
    r = client.post("/api/auth/register", json={"invite": "nope", "username": "mallory", "password": "hunter2hunter2"})
    assert r.status_code == 400 and calls == []


# R6 --------------------------------------------------------------------------------------------
def test_r6_total_dice_per_expression_are_capped():
    with pytest.raises(DiceError, match="dice in one roll"):
        roll("+".join(["100d1000"] * 20), random.Random(1))
    roll("50d6+50d6", random.Random(1))


def test_r6_roll_events_stay_small(world, client, app):
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    send(pl, {"type": "roll", "expr": "100d1000", "cid": "big"})
    ws.__exit__(None, None, None)
    import json
    ev = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["dm"])).json()[-1]
    assert len(json.dumps(ev)) < 4000


def test_r6_rate_limit_is_per_user_across_sockets(world, client):
    t, cid = world["tokens"], world["cid"]
    a = connect(client, t["player"], cid)
    b = connect(client, t["player"], cid)
    replies = [send(s, {"type": "chat", "text": "x", "cid": f"{i}"}) for i in range(20) for s in (a[1], b[1])]
    assert any(r["type"] == "error" and "slow down" in r["message"] for r in replies)
    a[0].__exit__(None, None, None)
    b[0].__exit__(None, None, None)


# R7 --------------------------------------------------------------------------------------------
def test_r7_existing_member_cannot_be_lowered_by_an_invite(world, client):
    t, cid = world["tokens"], world["cid"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "spectator"}, headers=auth(t["codm"])).json()["code"]
    assert client.post(f"/api/invites/{code}/accept", headers=auth(t["dm"])).status_code == 400
    assert client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["role"] == "dm"


# R8 --------------------------------------------------------------------------------------------
def test_r8_malformed_inputs(world, client):
    t, cid = world["tokens"], world["cid"]
    with client.websocket_connect("/ws") as sock:
        sock.send_json([1, 2])
        assert sock.receive_json()["type"] == "error"
    assert client.get(f"/api/campaigns/{cid}/events?since={10**30}", headers=auth(t["dm"])).status_code in (200, 422)
    ws, dm, _ = connect(client, t["dm"], cid, since=10**30)
    dm.send_text("not json")
    assert dm.receive_json()["type"] == "error"
    dm.send_json({"type": "chat", "text": "long cid", "cid": "x" * 500})
    reply = drain_until(dm, lambda m: m.get("type") in ("ack", "error"))[-1]
    assert reply["type"] == "ack" and reply["cid"] is None          # an oversized cid isn't echoed back
    ws.__exit__(None, None, None)
    assert client.post("/api/campaigns", json={"folder": "/x\u0000y"}, headers=auth(t["dm"])).status_code == 400


# R10 -------------------------------------------------------------------------------------------
@pytest.mark.timing
async def test_r10_a_stalled_connection_does_not_block_others():
    from dmsuite.server.ws import Conn, Hub
    from dmsuite.table.events import Viewer

    class Slow:
        async def send_json(self, m):
            await asyncio.sleep(3600)

        async def close(self, code=1000):
            pass

    class Fast:
        def __init__(self):
            self.got = []

        async def send_json(self, m):
            self.got.append(m)

        async def close(self, code=1000):
            pass

    class App:
        class state:
            pass
    hub = Hub(App())
    slow, fast = Slow(), Fast()
    for w, uid in ((slow, 1), (fast, 2)):
        hub.add(Conn(w, 7, Viewer(uid, "player")))
    t0 = time.monotonic()
    await hub.broadcast(7, {"audience": "all", "seq": 1})
    await asyncio.sleep(0.05)
    assert time.monotonic() - t0 < 0.5 and len(fast.got) == 1
    await hub.close()


# R12 -------------------------------------------------------------------------------------------
def test_r12_invite_from_a_demoted_codm_no_longer_works(world, client):
    t, cid = world["tokens"], world["cid"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(t["codm"])).json()["code"]
    uid = member_id(client, t, "codm_user", cid)
    client.patch(f"/api/campaigns/{cid}/members/{uid}", json={"role": "player"}, headers=auth(t["dm"]))
    r = client.post("/api/auth/register", json={"invite": code, "username": "latecomer", "password": "hunter2hunter2"})
    assert r.status_code == 400


def test_r12_available_skips_symlinks_out_of_the_root(client, campaigns_root, tmp_path):
    dm = bootstrap(client)
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    (outside / "campaign.yaml").write_text("title: Hidden\nslug: hidden\nprivate: true\n", encoding="utf-8", newline="\n")
    (campaigns_root / "link").symlink_to(outside)
    assert all(f["slug"] != "hidden" for f in client.get("/api/campaigns/available", headers=auth(dm)).json())


def test_r12_security_headers_on_api(client):
    r = client.get("/api/health")
    assert "default-src 'self'" in r.headers.get("content-security-policy", "")
    assert r.headers.get("x-content-type-options") == "nosniff"
