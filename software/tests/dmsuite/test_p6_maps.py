"""Phase 6.7 (T6.37-T6.43): maps and token art from the browser, lining up the grid, condition markers,
members and password resets, the clock and its timers, secrets for one player, and saved rolls.

Characters and book entries here are invented fixtures."""
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from dmsuite.storage.models import Membership, PasswordReset, User
from dmsuite.table.tokens import project_token
from tests.dmsuite.conftest import auth, register
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_scenes import png, uvtt
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def h(tb, role):
    return auth(tb["tokens"][role])


def events(client, tb, role, since=0):
    return client.get(f"{tb['base']}/events?since={since}", headers=h(tb, role)).json()


@pytest.fixture
def two(table, client):
    """The table with a second player, Bram."""
    t, base = table["tokens"], table["base"]
    code = client.post(f"{base}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    t["player2"] = register(client, code, "bram_user")
    members = {m["username"]: m["user_id"] for m in client.get(base, headers=auth(t["dm"])).json()["members"]}
    return {**table, "members": members, "p1": members["player_user"], "p2": members["bram_user"],
            "spec": members["spectator_user"]}


# === T6.37: maps and token art from the browser ==========================================================
def upload(client, tb, body: bytes, role="dm", **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return client.post(f"{tb['base']}/scenes/upload?{qs}", content=body,
                       headers={**h(tb, role), "content-type": "application/octet-stream"})


def test_t637_an_uploaded_image_becomes_a_scene(table, client):
    r = upload(client, table, png(280, 140), name="Cave", grid=70)
    assert r.status_code == 200, r.text
    sc = r.json()
    assert sc["name"] == "Cave" and sc["grid"] == 70 and sc["cols"] == 4 and sc["rows"] == 2
    assert sc["source"] == "upload"
    names = [s["name"] for s in client.get(f"{table['base']}/scenes", headers=h(table, "dm")).json()]
    assert "Cave" in names


def test_t637_an_uploaded_uvtt_keeps_its_grid_and_walls(table, client):
    body = json.dumps(uvtt(cols=3, rows=2, ppg=40, line_of_sight=[[{"x": 0, "y": 0}, {"x": 3, "y": 0}]])).encode()
    sc = upload(client, table, body, name="Hall").json()
    assert sc["grid"] == 40 and sc["cols"] == 3 and len(sc["walls"]["segments"]) == 1


def test_t637_uploads_refuse_with_readable_reasons(table, client):
    r = upload(client, table, png(280, 140), name="NoGrid")
    assert r.status_code == 422 and "grid" in r.json()["detail"]
    r = upload(client, table, b"GIF89a....", grid=70)
    assert r.status_code == 422 and "PNG, JPEG, WebP" in r.json()["detail"]
    r = upload(client, table, b"\x89PNG\r\n\x1a\n" + b"\0" * (21 * 1024 * 1024), grid=70)
    assert r.status_code == 413 and "20 MB" in r.json()["detail"]
    r = upload(client, table, b"{not json", grid=70)
    assert r.status_code == 422 and "Universal VTT" in r.json()["detail"]
    assert upload(client, table, png(), role="player", grid=70).status_code == 403
    r = upload(client, table, png(), grid=7)
    assert r.status_code == 422 and "grid" in r.json()["detail"]
    r = upload(client, table, png(), grid=70, name="x" * 81)
    assert r.status_code == 422


def test_t637_token_art_is_set_and_cleared(table, client):
    tok = add(client, table, kind="npc", name="Mira").json()
    hsh = client.post(f"{table['base']}/assets", content=png(64, 64),
                      headers={**h(table, "dm"), "content-type": "image/png"}).json()["hash"]
    r = client.patch(f"{table['base']}/tokens/{tok['id']}", json={"art": hsh}, headers=h(table, "dm"))
    assert r.json()["art"] == hsh
    seen = next(t for t in view(client, table, "player")["tokens"] if t["id"] == tok["id"])
    assert seen["art"] == hsh
    assert client.get(f"{table['base']}/assets/{hsh}", headers=h(table, "player")).status_code == 200
    r = client.patch(f"{table['base']}/tokens/{tok['id']}", json={"art": None}, headers=h(table, "dm"))
    assert r.json()["art"] is None
    assert client.patch(f"{table['base']}/tokens/{tok['id']}", json={"art": "f" * 64}, headers=h(table, "dm")).status_code == 422


# === T6.38: lining up the grid ===========================================================================
def scene(client, tb, role="dm"):
    return view(client, tb, role)["scene"]


def regrid(client, tb, **body):
    return client.patch(f"{tb['base']}/scenes/{tb['sid']}", json=body, headers=h(tb, "dm"))


def add_wall(client, tb, a, b):
    r = client.post(f"{tb['base']}/scenes/{tb['sid']}/walls", json={"edits": [{"op": "add", "kind": "wall", "a": a, "b": b}]},
                    headers=h(tb, "dm"))
    assert r.status_code == 200, r.text


def test_t638_grid_offset_and_toggle_are_saved_and_sent_to_players(table, client):
    assert scene(client, table)["offset_x"] == 0 and scene(client, table)["show_grid"] is True
    r = regrid(client, table, grid=22.5, offset_x=4, offset_y=2.5)
    assert r.status_code == 200, r.text
    sc = scene(client, table, "player")
    assert (sc["grid"], sc["offset_x"], sc["offset_y"]) == (22.5, 4, 2.5)
    assert sc["cols"] == pytest.approx((200 - 4) / 22.5, abs=1e-3) and sc["rows"] == pytest.approx((160 - 2.5) / 22.5, abs=1e-3)
    assert regrid(client, table, show_grid=False).status_code == 200
    assert scene(client, table, "player")["show_grid"] is False
    assert any(e["type"] == "table.changed" or e["type"].startswith("scene") for e in events(client, table, "player"))


def test_t638_walls_lights_drawings_and_fog_stay_on_the_picture(table, client):
    base, sid = table["base"], table["sid"]
    add_wall(client, table, [1, 1], [3, 1])
    client.post(f"{base}/scenes/{sid}/walls", json={"edits": [{"op": "add_light", "x": 2, "y": 2, "dim": 20, "bright": 10}]},
                headers=h(table, "dm"))
    client.post(f"{base}/scenes/{sid}/drawings", json={"points": [[1, 1], [2, 2]], "color": "#ffffff"},
                headers=h(table, "dm"))
    client.post(f"{base}/scenes/{sid}/fog", json={"enabled": True}, headers=h(table, "dm"))
    client.post(f"{base}/scenes/{sid}/fog", json={"reveal": [0, 0, 2, 2]}, headers=h(table, "dm"))
    tok = add(client, table, kind="npc", name="Stays", x=2, y=3).json()
    assert regrid(client, table, grid=40, offset_x=10, offset_y=0).status_code == 200
    gm = view(client, table, "dm")
    seg = gm["scene"]["walls"]["segments"][-1]
    # a point p squares from the old origin sits at p*20 px; on the new grid that is (p*20 - 10) / 40 squares
    assert seg["a"] == pytest.approx([0.25, 0.5]) and seg["b"] == pytest.approx([1.25, 0.5])
    light = gm["scene"]["walls"]["lights"][-1]
    assert (light["x"], light["y"]) == pytest.approx((0.75, 1.0)) and light["dim"] == 20
    assert gm["drawings"][0]["points"] == [pytest.approx([0.25, 0.5]), pytest.approx([0.75, 1.0])]
    xs = [p[0] for ring in gm["fog"]["revealed"]["coordinates"] for p in ring]
    assert min(xs) == pytest.approx(-0.25) and max(xs) == pytest.approx(0.75)
    moved = next(t for t in gm["tokens"] if t["id"] == tok["id"])
    assert (moved["x"], moved["y"]) == (2, 3)                          # tokens keep their squares


def test_t638_regridding_refuses_bad_values(table, client):
    assert regrid(client, table, grid=7).status_code == 422
    assert regrid(client, table, grid=1025).status_code == 422
    assert regrid(client, table, offset_x=20).status_code == 422       # a whole square is no offset
    assert regrid(client, table, offset_y=-1).status_code == 422
    assert regrid(client, table, grid=30, offset_x=29.5).status_code == 200
    assert client.patch(f"{table['base']}/scenes/{table['sid']}", json={"grid": 30},
                        headers=h(table, "player")).status_code == 403


def test_t638_export_still_lines_up_after_regridding(table, client):
    add_wall(client, table, [1, 1], [3, 1])                             # at 20 px: (20, 20) to (60, 20)
    regrid(client, table, grid=25, offset_x=5, offset_y=5)
    d = client.get(f"{table['base']}/scenes/{table['sid']}/export.dd2vtt", headers=h(table, "dm")).json()
    ppg = d["resolution"]["pixels_per_grid"]
    a, b = d["line_of_sight"][-1]
    assert (a["x"] * ppg, a["y"] * ppg, b["x"] * ppg, b["y"] * ppg) == pytest.approx((20, 20, 60, 20), abs=0.01)


def test_t638_an_image_scene_imported_with_a_fractional_grid_rounds_nothing(table, client):
    sc = upload(client, table, png(281, 140), name="Odd", grid=70).json()
    r = client.patch(f"{table['base']}/scenes/{sc['id']}", json={"grid": 70.25}, headers=h(table, "dm"))
    assert r.json()["grid"] == 70.25 and r.json()["cols"] == pytest.approx(281 / 70.25, abs=1e-3)


# === T6.39: what players get of a monster's health and conditions (unchanged, checked) ====================
def test_t639_players_get_conditions_and_a_word_never_numbers():
    tok = {"id": 1, "kind": "monster", "name": "Ogre", "hp": 20, "hp_max": 59, "temp_hp": 0, "ac": 11,
           "monster": "ogre", "hidden": False, "layer": "token", "x": 0, "y": 0, "size": 2,
           "conditions": ["prone", "poisoned"], "concentration": None, "monster_state": {"spent": []}}
    p = project_token(tok, gm=False)
    assert p["conditions"] == ["prone", "poisoned"] and p["health"] == "bloodied"
    assert not {"hp", "hp_max", "temp_hp", "ac", "monster", "concentration", "monster_state"} & set(p)


def test_t639_the_table_sends_players_the_same(table, client):
    tok = add(client, table, kind="monster", monster="goblin").json()
    client.patch(f"{table['base']}/tokens/{tok['id']}", json={"conditions": ["prone", "blinded"]}, headers=h(table, "dm"))
    seen = next(t for t in view(client, table, "player")["tokens"] if t["id"] == tok["id"])
    assert seen["conditions"] == ["blinded", "prone"] and seen["health"] == "unhurt" and "hp" not in seen


# === T6.40: passwords and reset links ====================================================================
def test_t640_a_player_changes_their_own_password(world, client):
    t = world["tokens"]
    r = client.post("/api/auth/password", json={"current": "wrong-password", "new": "a new password"}, headers=auth(t["player"]))
    assert r.status_code == 403
    r = client.post("/api/auth/password", json={"current": "hunter2hunter2", "new": "short"}, headers=auth(t["player"]))
    assert r.status_code == 422
    r = client.post("/api/auth/password", json={"current": "hunter2hunter2", "new": "a new password"}, headers=auth(t["player"]))
    assert r.status_code == 200 and r.json()["token"]
    assert client.get("/api/me", headers=auth(t["player"])).status_code == 401           # other sessions end
    assert client.get("/api/me", headers=auth(r.json()["token"])).status_code == 200
    assert client.post("/api/auth/login", json={"username": "player_user", "password": "a new password"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "player_user", "password": "hunter2hunter2"}).status_code == 401


def make_link(client, world, uid, role="dm"):
    return client.post(f"/api/campaigns/{world['cid']}/members/{uid}/reset-link", headers=auth(world["tokens"][role]))


def member_ids(client, world):
    return {m["username"]: m["user_id"] for m in
            client.get(f"/api/campaigns/{world['cid']}", headers=auth(world["tokens"]["dm"])).json()["members"]}


def code_of(r):
    return r.json()["url"].rsplit("/", 1)[1]


def test_t640_a_reset_link_works_once_and_is_stored_as_a_hash(world, client, app):
    pid = member_ids(client, world)["player_user"]
    r = make_link(client, world, pid)
    assert r.status_code == 200, r.text
    assert "#/reset/" in r.json()["url"] and r.json()["username"] == "player_user"
    code = code_of(r)
    with app.state.db.session() as s:
        rows = s.scalars(select(PasswordReset)).all()
        assert len(rows) == 1 and rows[0].token_hash == hashlib.sha256(code.encode()).hexdigest()
        assert code not in json.dumps([{c.name: str(getattr(x, c.name)) for c in x.__table__.columns} for x in rows])
    assert client.get(f"/api/auth/reset/{code}").json() == {"username": "player_user", "expires": r.json()["expires"]}
    got = client.post("/api/auth/reset", json={"code": code, "password": "brand new words"})
    assert got.status_code == 200 and got.json()["username"] == "player_user"
    assert client.get("/api/me", headers=auth(world["tokens"]["player"])).status_code == 401   # old sessions end
    assert client.post("/api/auth/login", json={"username": "player_user", "password": "brand new words"}).status_code == 200
    again = client.post("/api/auth/reset", json={"code": code, "password": "another one here"})
    assert again.status_code == 400 and "used" in again.json()["detail"]
    assert client.get(f"/api/auth/reset/{code}").status_code == 400


def test_t640_a_newer_link_replaces_an_older_one_and_links_expire(world, client, app):
    pid = member_ids(client, world)["player_user"]
    old, new = code_of(make_link(client, world, pid)), code_of(make_link(client, world, pid))
    assert client.post("/api/auth/reset", json={"code": old, "password": "brand new words"}).status_code == 400
    with app.state.db.session() as s:
        row = s.scalar(select(PasswordReset).where(PasswordReset.token_hash == hashlib.sha256(new.encode()).hexdigest()))
        rid = row.id

    def age(s):
        s.get(PasswordReset, rid).expires = datetime.now(timezone.utc) - timedelta(minutes=1)
    app.state.db.write_sync(age)
    r = client.post("/api/auth/reset", json={"code": new, "password": "brand new words"})
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    assert client.post("/api/auth/reset", json={"code": "nonsense", "password": "brand new words"}).status_code == 400


def test_t640_who_may_make_a_link_and_for_whom(world, client, app):
    ids = member_ids(client, world)
    assert make_link(client, world, ids["player_user"], role="codm").status_code == 403
    assert make_link(client, world, ids["codm_user"], role="player").status_code == 403
    assert make_link(client, world, ids["dungeonmaster"]).status_code == 400            # not for yourself
    assert make_link(client, world, 99999).status_code == 404
    with app.state.db.session() as s:
        outsider = s.scalar(select(User).where(User.username == "outsider")).id
    assert make_link(client, world, outsider).status_code == 404                       # not in this campaign

    # a member who is also in a campaign someone else runs: only that other DM's admin can help
    def elsewhere(s):
        other = User(username="other_dm", password_hash="x")
        s.add(other)
        s.flush()
        from dmsuite.storage.models import Campaign
        c = Campaign(slug="elsewhere", title="Elsewhere", folder="/nowhere")
        s.add(c)
        s.flush()
        s.add(Membership(user_id=other.id, campaign_id=c.id, role="dm"))
        s.add(Membership(user_id=ids["spectator_user"], campaign_id=c.id, role="player"))
    app.state.db.write_sync(elsewhere)
    r = make_link(client, world, ids["spectator_user"])
    assert r.status_code == 409 and "another campaign" in r.json()["detail"]

    def promote(s):
        s.get(User, ids["codm_user"]).is_admin = True
    app.state.db.write_sync(promote)
    r = make_link(client, world, ids["codm_user"])
    assert r.status_code == 409 and "admin" in r.json()["detail"]


def test_t640_a_reset_closes_the_members_open_sockets(world, client):
    pid = member_ids(client, world)["player_user"]
    ws, sock, _ = connect(client, world["tokens"]["player"], world["cid"])
    code = code_of(make_link(client, world, pid))
    client.post("/api/auth/reset", json={"code": code, "password": "brand new words"})
    msg = sock.receive_json()
    while msg["type"] != "closed":
        msg = sock.receive_json()
    assert "password" in msg["reason"]
    ws.__exit__(None, None, None)


# === T6.41: the clock and its timers =====================================================================
def advance(client, tb, **body):
    r = client.post(f"{tb['base']}/calendar/advance", json=body, headers=h(tb, "dm"))
    assert r.status_code == 200, r.text
    return r.json()


def timers(client, tb, role="dm"):
    return client.get(f"{tb['base']}/timers", headers=h(tb, role))


def new_timer(client, tb, role="dm", **body):
    return client.post(f"{tb['base']}/timers", json=body, headers=h(tb, role))


def test_t641_a_named_timer_runs_out_on_the_clock(table, client):
    r = new_timer(client, table, label="Torch", minutes=60)
    assert r.status_code == 200, r.text
    got = timers(client, table).json()
    assert [(x["label"], x["left"]) for x in got] == [("Torch", 60)]
    advance(client, table, minutes=1)
    assert timers(client, table).json()[0]["left"] == 59
    advance(client, table, minutes=30)
    assert timers(client, table).json()[0]["left"] == 29
    advance(client, table, hours=1)
    assert timers(client, table).json() == []
    ended = [e for e in events(client, table, "dm") if e["type"] == "timer.ended"]
    assert [e["payload"]["label"] for e in ended] == ["Torch"] and ended[0]["audience"] == "gm"
    assert not [e for e in events(client, table, "player") if e["type"] == "timer.ended"]


def test_t641_a_timer_can_tell_the_table(table, client):
    new_timer(client, table, label="The bridge collapses", minutes=10, tell=True)
    advance(client, table, minutes=10)
    ended = [e for e in events(client, table, "player") if e["type"] == "timer.ended"]
    assert [e["payload"]["label"] for e in ended] == ["The bridge collapses"]


def test_t641_a_timer_puts_a_condition_on_and_takes_it_off(table, client):
    tok = add(client, table, kind="npc", name="Mira").json()
    r = new_timer(client, table, minutes=60, token=tok["id"], condition="poisoned")
    assert r.status_code == 200, r.text
    assert r.json()["label"] == "Mira: poisoned"
    assert "poisoned" in next(t for t in view(client, table, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]
    advance(client, table, minutes=59)
    assert "poisoned" in next(t for t in view(client, table, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]
    advance(client, table, minutes=1)
    assert "poisoned" not in next(t for t in view(client, table, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]
    notes = [e["payload"]["text"] for e in events(client, table, "dm") if e["type"] == "note"]
    assert "Mira is no longer poisoned" in notes


def test_t641_a_pc_condition_timer_reaches_the_sheet(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"]).json()
    new_timer(client, table, minutes=10, token=pc["id"], condition="frightened")
    sheet = client.get(f"{table['base']}/characters/{ch['id']}", headers=h(table, "player")).json()["sheet"]
    assert sheet["conditions"] == ["frightened"]
    advance(client, table, minutes=10)
    sheet = client.get(f"{table['base']}/characters/{ch['id']}", headers=h(table, "player")).json()["sheet"]
    assert sheet["conditions"] == []
    assert "Aria is no longer frightened" in [e["payload"]["text"] for e in events(client, table, "player") if e["type"] == "note"]


def test_t641_a_condition_taken_off_by_hand_isnt_announced_again(table, client):
    tok = add(client, table, kind="npc", name="Mira").json()
    new_timer(client, table, minutes=10, token=tok["id"], condition="poisoned")
    client.patch(f"{table['base']}/tokens/{tok['id']}", json={"conditions": []}, headers=h(table, "dm"))
    advance(client, table, minutes=10)
    assert "Mira is no longer poisoned" not in [e["payload"]["text"] for e in events(client, table, "dm") if e["type"] == "note"]
    assert timers(client, table).json() == []


def test_t641_rests_tick_timers_and_the_clock_going_back_doesnt(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    new_timer(client, table, label="Lantern oil", minutes=6 * 60)
    advance(client, table, hours=-2)
    assert timers(client, table).json()[0]["left"] == 8 * 60
    r = client.post(f"{table['base']}/rest", json={"kind": "long", "chars": [ch["id"]]}, headers=h(table, "dm"))
    assert r.status_code == 200, r.text
    assert timers(client, table).json() == []
    assert [e["payload"]["label"] for e in events(client, table, "dm") if e["type"] == "timer.ended"] == ["Lantern oil"]


def test_t641_timers_are_the_gms_and_checked(table, client):
    tok = add(client, table, kind="npc", name="Mira").json()
    assert new_timer(client, table, role="player", label="Mine", minutes=5).status_code == 403
    assert timers(client, table, "player").status_code == 403
    assert new_timer(client, table, label="", minutes=5).status_code == 422
    assert new_timer(client, table, label="Zero", minutes=0).status_code == 422
    assert new_timer(client, table, label="Forever", minutes=11 * 365 * 24 * 60).status_code == 422
    assert new_timer(client, table, minutes=5, token=tok["id"], condition="sleepy").status_code == 422
    assert new_timer(client, table, minutes=5, token=99999, condition="prone").status_code == 404
    assert new_timer(client, table, minutes=5).status_code == 422                    # neither a label nor a condition
    tid = new_timer(client, table, minutes=5, token=tok["id"], condition="prone").json()["id"]
    assert client.delete(f"{table['base']}/timers/{tid}", headers=h(table, "dm")).status_code == 200
    assert "prone" in next(t for t in view(client, table, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]
    assert client.delete(f"{table['base']}/timers/{tid}", headers=h(table, "dm")).status_code == 404


# === T6.42: secrets for one player =======================================================================
@pytest.fixture
def book(two, client, campaigns_root):
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "letter.md").write_text(
        "---\nkind: handout\nimage: letter.png\ndate: 1-1-1\n---\n# A Sealed Letter\nFor the rogue's eyes.\n\n"
        ":::secret id=seal\nThe seal is forged.\n:::\n")
    from PIL import Image
    Image.new("RGB", (40, 30), (200, 180, 140)).save(folder / "book" / "letter.png")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n")
    return two


def codex_views(client, tb, role):
    base = tb["base"]
    hd = h(tb, role)
    return {
        "list": [e["path"] for e in client.get(f"{base}/codex", headers=hd).json()],
        "read": client.get(f"{base}/codex/letter", headers=hd).status_code,
        "search": [x["path"] for x in client.get(f"{base}/codex-search?q=rogue", headers=hd).json()],
        "print": len(client.get(f"{base}/codex-print?path=letter", headers=hd).json()["entries"]),
        "image": client.get(f"{base}/codex-image/letter", headers=hd).status_code,
        "timeline": [x["path"] for x in client.get(f"{base}/timeline", headers=hd).json()],
    }


NOTHING = {"list": [], "read": 404, "search": [], "print": 0, "image": 404, "timeline": []}


def reveal_to(client, tb, to, secret=None, hide=False):
    body = {"to": to, **({"secret": secret} if secret else {})}
    return client.post(f"{tb['base']}/codex/letter/{'hide' if hide else 'reveal'}", json=body, headers=h(tb, "dm"))


def test_t642_an_entry_revealed_to_one_player_reaches_no_one_else(book, client):
    assert reveal_to(client, book, book["p1"]).status_code == 200
    assert codex_views(client, book, "player") == {"list": ["letter"], "read": 200, "search": ["letter"], "print": 1,
                                                  "image": 200, "timeline": ["letter"]}
    for role in ("player2", "spectator"):
        assert codex_views(client, book, role) == NOTHING, role
    e = client.get(f"{book['base']}/codex/letter", headers=h(book, "player")).json()
    assert "forged" not in e["text"]
    gm = client.get(f"{book['base']}/codex/letter", headers=h(book, "dm")).json()
    assert gm["revealed"] is False and gm["shown_to"] == [book["p1"]]


def test_t642_a_secret_for_one_player(book, client):
    r = reveal_to(client, book, book["p1"], secret="seal")
    assert r.status_code == 409                                       # the entry first
    client.post(f"{book['base']}/codex/letter/reveal", json={}, headers=h(book, "dm"))   # the whole table
    assert reveal_to(client, book, book["p1"], secret="seal").status_code == 200
    one = client.get(f"{book['base']}/codex/letter", headers=h(book, "player")).json()["text"]
    other = client.get(f"{book['base']}/codex/letter", headers=h(book, "player2")).json()["text"]
    assert "forged" in one and "forged" not in other
    assert client.get(f"{book['base']}/codex-search?q=forged", headers=h(book, "player2")).json() == []
    p2_print = client.get(f"{book['base']}/codex-print?path=letter", headers=h(book, "player2")).json()["entries"][0]["text"]
    assert "forged" not in p2_print
    gm = client.get(f"{book['base']}/codex/letter", headers=h(book, "dm")).json()
    assert gm["secrets"][0]["shown_to"] == [book["p1"]] and gm["secrets"][0]["revealed"] is False
    assert reveal_to(client, book, book["p1"], secret="seal", hide=True).status_code == 200
    assert "forged" not in client.get(f"{book['base']}/codex/letter", headers=h(book, "player")).json()["text"]


def test_t642_reveal_events_reach_only_the_player_and_the_gms(book, client):
    since = events(client, book, "dm")[-1]["seq"] if events(client, book, "dm") else 0
    reveal_to(client, book, book["p1"])
    got = {r: [e for e in events(client, book, r, since) if e["type"] == "codex.revealed"] for r in
           ("dm", "codm", "player", "player2", "spectator")}
    assert len(got["dm"]) == len(got["codm"]) == len(got["player"]) == 1
    assert got["player2"] == got["spectator"] == []
    assert got["dm"][0]["payload"]["to"] == book["p1"]


def test_t642_reveals_to_one_player_are_checked(book, client):
    assert reveal_to(client, book, book["members"]["dungeonmaster"]).status_code == 422     # a GM sees it all
    assert reveal_to(client, book, book["spec"]).status_code == 200                          # a spectator may be shown
    assert reveal_to(client, book, 99999).status_code == 422
    r = client.post(f"{book['base']}/codex/letter/reveal", json={"to": book["p1"]}, headers=h(book, "player"))
    assert r.status_code == 403


def test_t642_hiding_for_the_table_hides_private_reveals_too(book, client):
    reveal_to(client, book, book["p1"])
    client.post(f"{book['base']}/codex/letter/hide", json={}, headers=h(book, "dm"))
    assert codex_views(client, book, "player") == NOTHING


def test_t642_a_handout_for_one_player(book, client):
    base = book["base"]
    r = client.post(f"{base}/handouts/show", json={"path": "letter", "to": book["p1"]}, headers=h(book, "dm"))
    assert r.status_code == 409                                         # not revealed to them yet
    reveal_to(client, book, book["p1"])
    r = client.post(f"{base}/handouts/show", json={"path": "letter", "to": book["p2"]}, headers=h(book, "dm"))
    assert r.status_code == 409                                         # revealed to someone else
    assert client.post(f"{base}/handouts/show", json={"path": "letter", "to": book["p1"]}, headers=h(book, "dm")).status_code == 200
    shown = {r: [e for e in events(client, book, r) if e["type"] == "handout.shown"] for r in
             ("dm", "player", "player2", "spectator")}
    assert len(shown["dm"]) == len(shown["player"]) == 1 and shown["player2"] == shown["spectator"] == []
    assert shown["dm"][0]["payload"]["to"] == book["p1"]


def whisper(sock, to, text, cid="w"):
    return send(sock, {"type": "chat", "text": text, "to": to, "cid": cid})


def chats(client, tb, role):
    return [e for e in events(client, tb, role) if e["type"] == "chat"]


def test_t642_a_whisper_reaches_one_player_and_the_gms(two, client):
    t, cid = two["tokens"], two["cid"]
    ws, p1, _ = connect(client, t["player"], cid)
    ws_spec, spec, _ = connect(client, t["spectator"], cid)
    ws2, p2, _ = connect(client, t["player2"], cid)
    assert whisper(p1, two["p2"], "Flank left")["type"] == "ack"
    got = p2.receive_json()
    assert got["type"] == "event" and got["event"]["payload"]["text"] == "Flank left"
    assert got["event"]["payload"]["to"] == "user" and got["event"]["payload"]["to_user"] == two["p2"]
    # the spectator's socket gets nothing: the next thing it hears is a public line
    assert send(p1, {"type": "chat", "text": "Out loud", "cid": "o"})["type"] == "ack"
    nxt = spec.receive_json()
    assert nxt["event"]["payload"]["text"] == "Out loud"
    for w in (ws, ws_spec, ws2):
        w.__exit__(None, None, None)
    texts = lambda role: [e["payload"]["text"] for e in chats(client, two, role)]   # noqa: E731
    assert texts("player") == ["Flank left", "Out loud"]
    assert texts("player2") == ["Flank left", "Out loud"]
    assert texts("dm") == ["Flank left", "Out loud"] and texts("codm") == ["Flank left", "Out loud"]
    assert texts("spectator") == ["Out loud"]
    # the backlog a reconnecting spectator is sent holds no whisper either
    ws, spec, welcome = connect(client, t["spectator"], cid)
    assert [e["payload"]["text"] for e in welcome["events"] if e["type"] == "chat"] == ["Out loud"]
    ws.__exit__(None, None, None)


def test_t642_whispers_are_checked(two, client):
    t, cid = two["tokens"], two["cid"]
    ws, p1, _ = connect(client, t["player"], cid)
    assert whisper(p1, two["p1"], "me")["type"] == "error"                   # not to yourself
    assert whisper(p1, 99999, "nobody")["type"] == "error"
    assert whisper(p1, "everyone", "x")["type"] == "error"
    ws.__exit__(None, None, None)
    ws, dm, _ = connect(client, t["dm"], cid)
    assert whisper(dm, two["p1"], "Only you hear the bell")["type"] == "ack"
    ws.__exit__(None, None, None)
    assert "Only you hear the bell" in [e["payload"]["text"] for e in chats(client, two, "player")]
    assert "Only you hear the bell" not in [e["payload"]["text"] for e in chats(client, two, "player2")]
    assert "Only you hear the bell" in [e["payload"]["text"] for e in chats(client, two, "codm")]


def test_t642_a_whisper_to_a_gm_is_a_message_to_the_gms(two, client):
    t, cid = two["tokens"], two["cid"]
    ws, p1, _ = connect(client, t["player"], cid)
    assert whisper(p1, two["members"]["codm_user"], "psst")["type"] == "ack"
    ws.__exit__(None, None, None)
    assert [e["audience"] for e in chats(client, two, "dm") if e["payload"]["text"] == "psst"] == [f"gm+{two['p1']}"]
    assert "psst" not in [e["payload"]["text"] for e in chats(client, two, "player2")]


# === T6.43: saved rolls ==================================================================================
SNEAK = {"name": "Sneak Attack", "expr": "1d8+3d6", "kind": "damage", "type": "piercing"}


def test_t643_a_sheet_keeps_saved_rolls(world, client):
    t, cid = world["tokens"], world["cid"]
    ch = create(client, t, cid, {**FIGHTER, "macros": [SNEAK]})
    assert ch["sheet"]["macros"] == [SNEAK]
    put = lambda m: client.put(f"/api/campaigns/{cid}/characters/{ch['id']}",           # noqa: E731
                               json={"version": ch["version"], "sheet": {**ch["sheet"], "macros": m}}, headers=auth(t["player"]))
    assert put([{**SNEAK, "expr": "1d8+"}]).status_code == 422
    assert put([{**SNEAK, "type": "sharp"}]).status_code == 422
    assert put([{**SNEAK, "kind": "spell"}]).status_code == 422
    assert put([SNEAK] * 31).status_code == 422
    r = put([SNEAK, {"name": "Perception with guidance", "expr": "1d20+3+1d4", "kind": "check"}])
    assert r.status_code == 200, r.text
    assert [m["name"] for m in r.json()["sheet"]["macros"]] == ["Sneak Attack", "Perception with guidance"]


def test_t643_each_member_has_their_own_saved_rolls(world, client):
    t, base = world["tokens"], f"/api/campaigns/{world['cid']}"
    assert client.get(f"{base}/macros", headers=auth(t["dm"])).json() == []
    r = client.put(f"{base}/macros", json=[{"name": "Goblin volley", "expr": "4d6", "kind": "damage", "type": "piercing"}],
                   headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    assert [m["name"] for m in client.get(f"{base}/macros", headers=auth(t["dm"])).json()] == ["Goblin volley"]
    assert client.get(f"{base}/macros", headers=auth(t["player"])).json() == []
    assert client.put(f"{base}/macros", json=[{"name": "Bad", "expr": "d"}], headers=auth(t["player"])).status_code == 422
    assert client.put(f"{base}/macros", json=[{"name": "", "expr": "d6"}], headers=auth(t["player"])).status_code == 422
    assert client.get(f"{base}/macros", headers=auth(t["outsider"])).status_code == 403
    assert client.put(f"{base}/macros", json=[], headers=auth(t["dm"])).status_code == 200
    assert client.get(f"{base}/macros", headers=auth(t["dm"])).json() == []


def test_t640_a_link_dies_with_the_membership(world, client):
    pid = member_ids(client, world)["player_user"]
    code = code_of(make_link(client, world, pid))
    client.delete(f"/api/campaigns/{world['cid']}/members/{pid}", headers=auth(world["tokens"]["dm"]))
    assert client.post("/api/auth/reset", json={"code": code, "password": "brand new words"}).status_code == 400
