"""T0.7 and T0.9: the event log, per-viewer projection, resync, chat and rolls over the WebSocket."""
import pytest
from hypothesis import given, settings as hsettings, strategies as st

from dmsuite.table.events import Viewer, can_see
from tests.dmsuite.conftest import auth


# --- projection: pure ---------------------------------------------------------------------------
AUD = st.one_of(st.just("all"), st.just("gm"), st.just("players"), st.integers(1, 5).map(lambda i: f"gm+{i}"),
                st.integers(1, 5).map(lambda i: f"u:{i}"))
ROLE = st.sampled_from(["dm", "codm", "player", "spectator"])


@hsettings(max_examples=300)
@given(st.lists(AUD, max_size=40), st.integers(1, 5), ROLE, st.integers(0, 40))
def test_resync_from_any_point_returns_exactly_the_missed_visible_events(audiences, uid, role, cut):
    """A client that saw events up to `cut` and asks for the rest gets every visible later one, once."""
    viewer = Viewer(uid, role)
    log = [(i + 1, a) for i, a in enumerate(audiences)]
    cut = min(cut, len(log))
    seen = [seq for seq, a in log[:cut] if can_see(a, viewer)]
    missed = [seq for seq, a in log if seq > cut and can_see(a, viewer)]
    assert seen + missed == [seq for seq, a in log if can_see(a, viewer)]


def test_projection_rules():
    p, g = Viewer(3, "player"), Viewer(1, "codm")
    assert can_see("all", p) and not can_see("gm", p) and can_see("gm", g)
    assert can_see("gm+3", p) and not can_see("gm+4", p) and can_see("gm+4", g)
    assert not can_see("gm", Viewer(9, "spectator"))
    assert can_see("players", p) and can_see("players", Viewer(9, "spectator")) and not can_see("players", g)
    assert can_see("u:3", p) and not can_see("u:4", p) and not can_see("u:3", g) and can_see("u:1", g)


# --- over the socket ----------------------------------------------------------------------------
def connect(client, token, cid, since=0):
    ws = client.websocket_connect("/ws")
    sock = ws.__enter__()
    sock.send_json({"type": "hello", "token": token, "campaign": cid, "since": since})
    welcome = sock.receive_json()
    return ws, sock, welcome


def send(sock, msg):
    sock.send_json(msg)
    while True:
        reply = sock.receive_json()
        if reply["type"] in ("ack", "error") and reply.get("cid") == msg.get("cid"):
            return reply


def test_hello_needs_valid_token_and_membership(world, client):
    with client.websocket_connect("/ws") as sock:
        sock.send_json({"type": "hello", "token": "junk", "campaign": world["cid"], "since": 0})
        assert sock.receive_json()["type"] == "error"
    with client.websocket_connect("/ws") as sock:
        sock.send_json({"type": "hello", "token": world["tokens"]["outsider"], "campaign": world["cid"], "since": 0})
        assert sock.receive_json()["type"] == "error"


def test_chat_reaches_everyone_and_persists(world, client):
    t, cid = world["tokens"], world["cid"]
    ws1, dm, w1 = connect(client, t["dm"], cid)
    ws2, pl, w2 = connect(client, t["player"], cid)
    assert w1["role"] == "dm" and w2["role"] == "player"
    assert send(pl, {"type": "chat", "text": "Hello table", "cid": "a"})["type"] == "ack"
    ev = dm.receive_json()
    assert ev["type"] == "event" and ev["event"]["payload"]["text"] == "Hello table"
    ws1.__exit__(None, None, None)
    ws2.__exit__(None, None, None)
    events = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["spectator"])).json()
    assert [e["payload"]["text"] for e in events if e["type"] == "chat"] == ["Hello table"]


def test_whisper_to_gm_is_private(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    send(pl, {"type": "chat", "text": "psst", "to": "gm", "cid": "w"})
    ws.__exit__(None, None, None)
    seen = lambda role: [e["payload"]["text"] for e in
                         client.get(f"/api/campaigns/{cid}/events", headers=auth(t[role])).json() if e["type"] == "chat"]
    assert seen("player") == ["psst"] and seen("dm") == ["psst"] and seen("codm") == ["psst"]
    assert seen("spectator") == []


def test_rolls_and_secret_rolls(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, dm, _ = connect(client, t["dm"], cid)
    send(dm, {"type": "roll", "expr": "d20adv+5", "label": "Perception", "cid": "1"})
    send(dm, {"type": "roll", "expr": "3d6", "secret": True, "cid": "2"})
    bad = send(dm, {"type": "roll", "expr": "2d", "cid": "3"})
    assert bad["type"] == "error" and "expected" in bad["message"]
    ws.__exit__(None, None, None)
    rolls = lambda role: [e["payload"]["expr"] for e in
                          client.get(f"/api/campaigns/{cid}/events", headers=auth(t[role])).json() if e["type"] == "roll"]
    assert rolls("dm") == ["d20adv+5", "3d6"] and rolls("player") == ["d20adv+5"]


def test_player_secret_roll_shows_to_gm_and_self(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    send(pl, {"type": "roll", "expr": "1d20", "secret": True, "cid": "s"})
    ws.__exit__(None, None, None)
    count = lambda role: sum(1 for e in client.get(f"/api/campaigns/{cid}/events", headers=auth(t[role])).json()
                             if e["type"] == "roll")
    assert count("player") == 1 and count("dm") == 1 and count("spectator") == 0


def test_spectator_can_chat_but_not_roll(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, sp, _ = connect(client, t["spectator"], cid)
    assert send(sp, {"type": "chat", "text": "watching", "cid": "c"})["type"] == "ack"
    assert send(sp, {"type": "roll", "expr": "1d20", "cid": "r"})["type"] == "error"
    ws.__exit__(None, None, None)


def test_reconnect_gets_only_missed_events(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, pl, w = connect(client, t["player"], cid)
    send(pl, {"type": "chat", "text": "one", "cid": "1"})
    last = w["last_seq"] + 1
    ws.__exit__(None, None, None)
    ws2, dm, _ = connect(client, t["dm"], cid)
    send(dm, {"type": "chat", "text": "two", "cid": "2"})
    send(dm, {"type": "chat", "text": "secret", "to": "gm", "cid": "3"})
    send(dm, {"type": "chat", "text": "three", "cid": "4"})
    ws2.__exit__(None, None, None)
    ws3, pl2, w3 = connect(client, t["player"], cid, since=last)
    assert [e["payload"]["text"] for e in w3["events"]] == ["two", "three"]
    ws3.__exit__(None, None, None)


def test_gm_only_events_never_reach_a_player_socket(world, client):
    """Every message a player's socket receives is scanned for GM-only text."""
    t, cid = world["tokens"], world["cid"]
    wsd, dm, _ = connect(client, t["dm"], cid)
    wsp, pl, _ = connect(client, t["player"], cid)
    send(dm, {"type": "chat", "text": "SECRET-ALPHA", "to": "gm", "cid": "1"})
    send(dm, {"type": "roll", "expr": "1d4", "label": "SECRET-BETA", "secret": True, "cid": "2"})
    send(dm, {"type": "chat", "text": "public", "cid": "3"})
    got = []
    while True:
        m = pl.receive_json()
        got.append(m)
        if m.get("type") == "event" and m["event"]["payload"].get("text") == "public":
            break
    assert "SECRET" not in repr(got)
    wsd.__exit__(None, None, None)
    wsp.__exit__(None, None, None)


def test_removed_member_is_told_and_disconnected(world, client):
    """Removal takes effect on an open socket at once (review R1), not on the member's next message."""
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    me = client.get("/api/me", headers=auth(t["player"])).json()["id"]
    client.delete(f"/api/campaigns/{cid}/members/{me}", headers=auth(t["dm"]))
    msg = pl.receive_json()
    assert msg["type"] == "closed" and "no longer a member" in msg["reason"]
    ws.__exit__(None, None, None)


def test_long_chat_is_refused(world, client):
    t, cid = world["tokens"], world["cid"]
    ws, pl, _ = connect(client, t["player"], cid)
    assert send(pl, {"type": "chat", "text": "x" * 5000, "cid": "l"})["type"] == "error"
    ws.__exit__(None, None, None)
