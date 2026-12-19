"""T6.15 (DECISIONS P6-D7): what the polish slice needs from the server. Campaign cards show the players and
the folder; the codex names links, backlinks and secrets by their titles and first words rather than slugs
and ids; session plans can show [[links]] as titles."""
from dmsuite.codex.book import parse_entry
from tests.dmsuite.conftest import auth, register
from tests.dmsuite.test_events_ws import connect
from tests.dmsuite.test_codex import codex  # noqa: F401  (the fixture)
from tests.dmsuite.test_codex_print import printed, reveal
from tests.dmsuite.test_session_plans import plan_world, put, get  # noqa: F401


def test_campaign_cards_name_the_players_and_show_gms_the_folder(client, world):
    t = world["tokens"]
    dm = {c["title"]: c for c in client.get("/api/campaigns", headers=auth(t["dm"])).json()}
    vale = dm["The Vale"]
    assert vale["players"] == ["player_user"]
    assert vale["folder"].endswith("vale")
    mine = client.get("/api/campaigns", headers=auth(t["player"])).json()
    assert [c["title"] for c in mine] == ["The Vale"]
    assert mine[0]["players"] == ["player_user"]
    assert "folder" not in mine[0]                    # a server path is the GM's business


def test_campaign_cards_with_no_players(client, world):
    t = world["tokens"]
    other = [c for c in client.get("/api/campaigns", headers=auth(t["dm"])).json() if c["title"] == "Test"]
    assert other and other[0]["players"] == ["outsider"]


def test_secrets_are_named_by_their_first_words(client, codex):
    t, cid = codex["tokens"], codex["cid"]
    gm = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["dm"])).json()
    assert gm["secrets"] == [{"id": "cellar", "revealed": False, "first": "A tunnel under the cellar."}]


def test_long_secrets_are_cut_after_six_words():
    e = parse_entry("x", "# X\n\n:::secret\nShe knows the wagon driver from the mill owed money.\n:::\n")
    from dmsuite.server.routes.codex import first_words
    assert first_words(e.secrets[0].text) == "She knows the wagon driver from…"
    assert first_words("  ") == ""


def test_gm_text_numbers_unnamed_secrets_instead_of_showing_their_hash():
    e = parse_entry("x", "# X\n\n:::secret\nOne.\n:::\n\n:::secret id=vault\nTwo.\n:::\n\n:::secret\nThree.\n:::\n")
    text = e.render(set(), gm=True)
    assert e.secrets[0].id.startswith("s") and e.secrets[0].id not in text
    assert "Secret 1" in text and "Secret (vault)" in text and "Secret 3" in text
    assert "Secret 1, revealed" in e.render({e.secrets[0].id}, gm=True)


def test_resolved_links_and_backlinks_carry_titles(client, codex):
    t, cid = codex["tokens"], codex["cid"]
    gm = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["dm"])).json()
    assert gm["links"] == [{"target": "keeper", "label": "keeper", "resolved": "keeper", "title": "The Keeper"}]
    assert gm["backlink_titles"] == [{"path": "keeper", "title": "The Keeper"}]
    reveal(client, codex, "inn")
    p = client.get(f"/api/campaigns/{cid}/codex/inn", headers=auth(t["player"])).json()
    assert p["links"] == [{"target": "keeper", "label": "keeper", "resolved": None}]     # no title of a hidden entry
    assert p["backlink_titles"] == []


def test_print_links_carry_titles_only_when_shown(client, codex):
    d = printed(client, codex, paths="inn", version="gm").json()
    assert d["entries"][0]["links"][0]["title"] == "The Keeper"
    reveal(client, codex, "inn")
    d = printed(client, codex, paths="inn", version="players").json()
    assert "title" not in d["entries"][0]["links"][0]


def test_plan_body_links_resolve_to_titles(client, plan_world):
    t, cid = plan_world["tokens"], plan_world["cid"]
    text = "---\nlinks: []\n---\nMeet [[Mira Holloway]] at [[mira|the inn]], not [[Nobody Here]].\n"
    assert put(client, t, cid, text).status_code == 200
    p = get(client, t, cid).json()
    assert p["body_links"] == [
        {"target": "Mira Holloway", "label": "Mira Holloway", "resolved": None, "title": "Mira Holloway"},
        {"target": "mira", "label": "the inn", "resolved": None, "title": "Mira Holloway"},
        {"target": "Nobody Here", "label": "Nobody Here", "resolved": None}]


def test_a_new_member_is_announced_to_the_gms(client, world):
    """The DM's page learns of a player who joins through an invite, so its member list and the first-run
    card stay current (T6.15). Only GMs' sockets get the notice, and it isn't stored as an event."""
    t, cid = world["tokens"], world["cid"]
    dm_ws, dm, _ = connect(client, t["dm"], cid)
    pl_ws, pl, _ = connect(client, t["player"], cid)
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    register(client, code, "latecomer")
    got = dm.receive_json()
    assert got["type"] == "member" and (got["username"], got["role"]) == ("latecomer", "player")
    pl.send_json({"type": "ping"})
    assert pl.receive_json()["type"] == "pong"         # the player's socket got nothing before its pong
    events = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["dm"])).json()
    assert not [e for e in events if "member" in e["type"]]
    dm_ws.__exit__(None, None, None)
    pl_ws.__exit__(None, None, None)


def test_accepting_an_invite_announces_the_member_too(client, world):
    t, cid = world["tokens"], world["cid"]
    dm_ws, dm, _ = connect(client, t["dm"], cid)
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "spectator"}, headers=auth(t["dm"])).json()["code"]
    assert client.post(f"/api/invites/{code}/accept", headers=auth(t["outsider"])).status_code == 200
    got = dm.receive_json()
    assert got["type"] == "member" and (got["username"], got["role"]) == ("outsider", "spectator")
    dm_ws.__exit__(None, None, None)



def test_review_p7_first_words_read_as_text():
    """Review P7: a secret's button shows its words as read, not its Markdown or [[link]] syntax."""
    from dmsuite.server.routes.codex import first_words
    assert first_words("[[missing_wagon]] owed money to a smuggler") == "missing_wagon owed money to a smuggler"
    assert first_words("Ask [[mira|Mira]] about **the** _cellar_ door") == "Ask Mira about the cellar door"
    assert first_words("> *Hidden* note") == "Hidden note"
