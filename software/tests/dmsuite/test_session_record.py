"""T4.11–T4.12 over HTTP: the session timeline, the recap and each player's journal (P4-D8, P4-D9)."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create as create_pc
from tests.dmsuite.test_sessions import chat


def url(cid, rest=""):
    return f"/api/campaigns/{cid}/sessions{rest}"


def roll(client, t, cid, who, expr="d20", secret=False, label=""):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "token": t[who], "campaign": cid, "since": 10 ** 9})
        ws.receive_json()
        ws.send_json({"type": "roll", "expr": expr, "label": label, "secret": secret, "cid": "r"})
        while True:
            m = ws.receive_json()
            assert m["type"] != "error", m
            if m["type"] == "event" and m["event"]["type"] == "roll":
                return m["event"]


def whisper(client, t, cid, who, text):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "hello", "token": t[who], "campaign": cid, "since": 10 ** 9})
        ws.receive_json()
        ws.send_json({"type": "chat", "text": text, "to": "gm", "cid": "w"})
        while True:
            m = ws.receive_json()
            assert m["type"] != "error", m
            if m["type"] == "event" and m["event"]["type"] == "chat":
                return m["event"]


@pytest.fixture
def night(world, client, campaigns_root):
    """Session 1 played: chat, a whisper, a secret roll, a reveal, a handout-free quest reveal, loot, XP,
    time and weather. A second player joins so whispers between players can be checked."""
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "inn.md").write_text("---\nkind: place\n---\n# The Inn\nA warm room.\n", encoding="utf-8", newline="\n")
    (folder / "book" / "rats.md").write_text("---\nkind: quest\n---\n# Rats in the Cellar\nClear them out.\n", encoding="utf-8", newline="\n")
    (folder / "book" / "vault.md").write_text("---\nkind: place\n---\n# The Vault\nNot yet.\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
                                          "book: book\nadvancement: xp\n", encoding="utf-8", newline="\n")
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    from tests.dmsuite.conftest import register
    t["player2"] = register(client, code, "player2_user")
    aria = create_pc(client, t, cid)
    bram = create_pc(client, t, cid, {**FIGHTER, "name": "Bram"}, role="player2")
    base = f"/api/campaigns/{cid}"
    # something before the session: not part of it
    chat(client, t, cid, "before the night")
    client.post(url(cid), json={"title": "Smoke over the Cottages"}, headers=auth(t["dm"]))
    client.post(url(cid, "/1/start"), headers=auth(t["dm"]))
    chat(client, t, cid, "welcome back")
    whisper(client, t, cid, "player", "I pocket the coin")
    roll(client, t, cid, "dm", "1d6", secret=True, label="ambush")
    roll(client, t, cid, "player", "d20", label="Stealth")
    client.post(f"{base}/codex/inn/reveal", json={}, headers=auth(t["dm"]))
    client.post(f"{base}/codex/rats/reveal", json={}, headers=auth(t["dm"]))
    client.post(f"{base}/codex/vault/reveal", json={}, headers=auth(t["dm"]))
    client.post(f"{base}/codex/vault/hide", json={}, headers=auth(t["dm"]))
    client.post(f"{base}/loot/award", json={"coins": {"gp": 21}, "split": [aria["id"], bram["id"]],
                                            "items": [{"name": "Rope", "qty": 1, "to": aria["id"]}]},
                headers=auth(t["dm"]))
    client.post(f"{base}/xp", json={"chars": [aria["id"]], "amount": 300}, headers=auth(t["dm"]))
    client.post(f"{base}/calendar/advance", json={"hours": 2}, headers=auth(t["dm"]))
    client.post(f"{base}/weather", json={"text": "Fog"}, headers=auth(t["dm"]))
    client.post(url(cid, "/1/end"), headers=auth(t["dm"]))
    chat(client, t, cid, "after the night")
    return {**world, "aria": aria, "bram": bram}


def texts(client, t, cid, who):
    r = client.get(url(cid, "/1/timeline"), headers=auth(t[who]))
    assert r.status_code == 200, r.text
    return [l["text"] for l in r.json()["lines"]]


# --- T4.11 timeline ------------------------------------------------------------------------------------------------

def test_gm_timeline_has_everything_from_the_session_only(night, client):
    t, cid = night["tokens"], night["cid"]
    lines = texts(client, t, cid, "dm")
    joined = "\n".join(lines)
    assert lines[0] == "Session 1, “Smoke over the Cottages”, begins" and lines[-1].endswith("ends")
    assert "welcome back" in joined and "I pocket the coin" in joined and "in secret" in joined
    assert "before the night" not in joined and "after the night" not in joined
    assert "Loot: Aria gets 10 gp, Rope; Bram gets 10 gp" in joined
    assert "Hid “The Vault” again" in joined


def test_player_timeline_has_only_what_they_received(night, client):
    t, cid = night["tokens"], night["cid"]
    mine = "\n".join(texts(client, t, cid, "player"))
    other = "\n".join(texts(client, t, cid, "player2"))
    assert "I pocket the coin" in mine                       # their own whisper to the GM
    assert "I pocket the coin" not in other                  # another player's whisper
    for joined in (mine, other):
        assert "in secret" not in joined and "ambush" not in joined
        assert "Hid “The Vault”" not in joined
        assert "welcome back" in joined and "Revealed “The Inn” in the codex" in joined
        assert "The weather: Fog" in joined and "Time passes (2 hours)" in joined


def test_timeline_of_a_missing_session_and_outsiders(night, client):
    t, cid = night["tokens"], night["cid"]
    assert client.get(url(cid, "/9/timeline"), headers=auth(t["dm"])).status_code == 404
    assert client.get(url(cid, "/1/timeline"), headers=auth(t["outsider"])).status_code == 403


def test_a_planned_session_has_no_timeline_for_players(night, client):
    t, cid = night["tokens"], night["cid"]
    client.post(url(cid), json={"title": "Secret plans"}, headers=auth(t["dm"]))
    r = client.get(url(cid, "/2/timeline"), headers=auth(t["player"])).json()
    assert r["lines"] == [] and r["title"] == "Session 2"


# --- T4.12 recap ---------------------------------------------------------------------------------------------------

def test_recap_is_written_published_and_read(night, client, campaigns_root):
    t, cid = night["tokens"], night["cid"]
    assert client.put(url(cid, "/1/recap"), json={"text": "The goblins fled."},
                      headers=auth(t["player"])).status_code == 403
    assert client.put(url(cid, "/1/recap"), json={"text": "The goblins fled."}, headers=auth(t["dm"])).status_code == 200
    assert (campaigns_root / "vale" / "sessions" / "1.recap.md").read_text(encoding="utf-8") == "The goblins fled."
    gm = client.get(url(cid, "/1/recap"), headers=auth(t["dm"])).json()
    assert gm == {"text": "The goblins fled.", "published": False}
    assert client.get(url(cid, "/1/recap"), headers=auth(t["player"])).status_code == 404    # unpublished
    assert client.get(url(cid, "/1/journal"), headers=auth(t["player"])).json()["recap"] is None
    assert client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["player"])).status_code == 403
    assert client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["dm"])).status_code == 200
    assert client.get(url(cid, "/1/recap"), headers=auth(t["player"])).json() == {"text": "The goblins fled.",
                                                                                   "published": True}
    assert client.get(url(cid, "/1/journal"), headers=auth(t["player"])).json()["recap"] == "The goblins fled."
    evs = client.get(f"/api/campaigns/{cid}/events?limit=500", headers=auth(t["player"])).json()
    assert any(e["type"] == "recap.published" and e["payload"]["number"] == 1 for e in evs)
    # unpublishing hides it again
    client.post(url(cid, "/1/recap/publish"), json={"published": False}, headers=auth(t["dm"]))
    assert client.get(url(cid, "/1/recap"), headers=auth(t["player"])).status_code == 404


def test_publishing_needs_a_recap(night, client):
    t, cid = night["tokens"], night["cid"]
    r = client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["dm"]))
    assert r.status_code == 409


def test_recap_for_a_missing_session(night, client):
    t, cid = night["tokens"], night["cid"]
    assert client.put(url(cid, "/9/recap"), json={"text": "x"}, headers=auth(t["dm"])).status_code == 404


# --- T4.12 journal -------------------------------------------------------------------------------------------------

def test_journal_lists_what_this_player_got(night, client):
    t, cid = night["tokens"], night["cid"]
    j = client.get(url(cid, "/1/journal"), headers=auth(t["player"])).json()
    assert [r["title"] for r in j["revealed"]] == ["The Inn", "The Vault"]
    assert [q["title"] for q in j["quests"]] == ["Rats in the Cellar"]
    assert j["loot"] == [{"name": "Aria", "coins": {"gp": 10}, "items": [{"name": "Rope", "qty": 1}]}]
    assert j["xp"] == [{"name": "Aria", "gained": 300, "ready": False}]
    assert j["minutes"] == 120 and j["notes"] == "" and j["title"] == "Smoke over the Cottages"
    j2 = client.get(url(cid, "/1/journal"), headers=auth(t["player2"])).json()
    assert j2["loot"] == [{"name": "Bram", "coins": {"gp": 10}, "items": []}] and j2["xp"] == []


def test_journal_reveals_follow_the_current_reveal_state(night, client):
    """The vault was revealed and hidden again: the journal lists what was shown, as the timeline does."""
    t, cid = night["tokens"], night["cid"]
    j = client.get(url(cid, "/1/journal"), headers=auth(t["player"])).json()
    assert "The Vault" in [r["title"] for r in j["revealed"]]


def test_notes_are_private_to_their_writer(night, client):
    t, cid = night["tokens"], night["cid"]
    r = client.put(url(cid, "/1/journal/notes"), json={"text": "The innkeeper lies."}, headers=auth(t["player"]))
    assert r.status_code == 200
    assert client.get(url(cid, "/1/journal"), headers=auth(t["player"])).json()["notes"] == "The innkeeper lies."
    assert client.get(url(cid, "/1/journal"), headers=auth(t["player2"])).json()["notes"] == ""
    me = client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]
    pid = next(m["user_id"] for m in me if m["username"] == "player_user")
    for who in ("player2", "dm", "codm"):
        assert client.get(url(cid, f"/1/journal?user={pid}"), headers=auth(t[who])).status_code == 403
    assert client.get(url(cid, f"/1/journal?user={pid}"), headers=auth(t["player"])).status_code == 200
    dm_j = client.get(url(cid, "/1/journal"), headers=auth(t["dm"])).json()
    assert dm_j["notes"] == ""


def test_notes_need_a_started_session_and_a_size_limit(night, client):
    t, cid = night["tokens"], night["cid"]
    client.post(url(cid), json={"title": "Later"}, headers=auth(t["dm"]))
    assert client.put(url(cid, "/2/journal/notes"), json={"text": "x"}, headers=auth(t["player"])).status_code == 409
    assert client.put(url(cid, "/1/journal/notes"), json={"text": "x" * 20001},
                      headers=auth(t["player"])).status_code == 422
    assert client.put(url(cid, "/1/journal/notes"), json={"text": "x"}, headers=auth(t["outsider"])).status_code == 403


# --- review fixes (docs/REVIEW_dmsuite_p4_record.md) -----------------------------------------------------------------

def test_q1_a_planned_session_recap_cannot_be_published_and_events_carry_no_title(night, client):
    t, cid = night["tokens"], night["cid"]
    client.post(url(cid), json={"title": "The Betrayal of Mira"}, headers=auth(t["dm"]))
    client.put(url(cid, "/2/recap"), json={"text": "Spoilers"}, headers=auth(t["dm"]))
    assert client.post(url(cid, "/2/recap/publish"), json={"published": True}, headers=auth(t["dm"])).status_code == 409
    client.put(url(cid, "/1/recap"), json={"text": "Done."}, headers=auth(t["dm"]))
    client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["dm"]))
    evs = client.get(f"/api/campaigns/{cid}/events?limit=500", headers=auth(t["player"])).json()
    pub = [e for e in evs if e["type"] == "recap.published"]
    assert pub and all(set(e["payload"]) == {"number"} for e in pub)


def test_q9_publishing_twice_sends_one_event(night, client):
    t, cid = night["tokens"], night["cid"]
    client.put(url(cid, "/1/recap"), json={"text": "Done."}, headers=auth(t["dm"]))
    for _ in range(2):
        client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["dm"]))
    evs = client.get(f"/api/campaigns/{cid}/events?limit=500", headers=auth(t["player"])).json()
    assert len([e for e in evs if e["type"] == "recap.published"]) == 1


def test_q11_an_unreadable_recap_leaves_the_rest_of_the_journal(night, client, campaigns_root):
    t, cid = night["tokens"], night["cid"]
    client.put(url(cid, "/1/recap"), json={"text": "Done."}, headers=auth(t["dm"]))
    client.post(url(cid, "/1/recap/publish"), json={"published": True}, headers=auth(t["dm"]))
    (campaigns_root / "vale" / "sessions" / "1.recap.md").write_bytes(b"\xff\xfe bad")
    j = client.get(url(cid, "/1/journal"), headers=auth(t["player"]))
    assert j.status_code == 200 and j.json()["recap"] is None and j.json()["recap_error"]
    assert j.json()["loot"]


@pytest.mark.parametrize("n", ["0", "99999999999999999999999"])
def test_q15_out_of_range_session_numbers_are_404(night, client, n):
    t, cid = night["tokens"], night["cid"]
    assert client.get(url(cid, f"/{n}/timeline"), headers=auth(t["dm"])).status_code == 404
