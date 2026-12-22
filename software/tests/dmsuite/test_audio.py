"""T5.5: the audio library, scene playlists and shared playback (DECISIONS P5-D3)."""
import json
import random

import pytest

from dmsuite.table import audio as A
from tests.dmsuite.conftest import auth, register

OGG = b"OggS" + b"\0" * 60
MP3 = b"ID3" + b"\0" * 60


# --- the library ---------------------------------------------------------------------------------------
def test_library_lists_audio_under_audio(tmp_path):
    a = tmp_path / "audio"
    (a / "town").mkdir(parents=True)
    (a / "rain.ogg").write_bytes(OGG)
    (a / "town" / "market.MP3").write_bytes(MP3)
    (a / "notes.txt").write_text("x", encoding="utf-8", newline="\n")
    (a / ".hidden.ogg").write_bytes(OGG)
    (tmp_path / "outside.ogg").write_bytes(OGG)
    assert A.library(tmp_path) == ["audio/rain.ogg", "audio/town/market.MP3"]


def test_library_skips_a_link_out_and_an_oversized_file(tmp_path):
    a = tmp_path / "audio"
    a.mkdir()
    out = tmp_path.parent / "elsewhere.ogg"
    out.write_bytes(OGG)
    (a / "link.ogg").symlink_to(out)
    big = a / "big.ogg"
    with big.open("wb") as f:
        f.truncate(A.MAX_TRACK + 1)
    assert A.library(tmp_path) == []


def test_library_without_a_folder(tmp_path):
    assert A.library(tmp_path) == []


@pytest.mark.parametrize("rel", ["../x.ogg", "/audio/x.ogg", "audio/../x.ogg", "audio/x.txt", "audio/.h/x.ogg",
                                 "audio/missing.ogg", "maps/x.ogg", "", None, 3])
def test_resolve_track_refuses(tmp_path, rel):
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "x.txt").write_text("x", encoding="utf-8", newline="\n")
    (tmp_path / "x.ogg").write_bytes(OGG)
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "x.ogg").write_bytes(OGG)
    with pytest.raises(FileNotFoundError):
        A.resolve_track(tmp_path, rel)


def test_track_hash_changes_with_the_file(tmp_path):
    p = tmp_path / "a.ogg"
    p.write_bytes(OGG)
    h1 = A.track_hash(p)
    assert h1 == A.track_hash(p) and len(h1) == 64
    p.write_bytes(OGG + b"more")
    assert A.track_hash(p) != h1


# --- the playback state ----------------------------------------------------------------------------------
PL = ["audio/a.ogg", "audio/b.ogg", "audio/c.ogg"]


def test_play_pause_resume_keep_the_position():
    st = A.play({}, 4, PL, 1, now=100.0)
    assert (st["index"], st["started"], st["paused"]) == (1, 100.0, None)
    st = A.pause(st, now=130.0)
    assert st["paused"] == 30.0
    st = A.resume(st, now=200.0)
    assert st["started"] == 170.0 and st["paused"] is None
    assert A.pause(A.pause(st, now=210.0), now=500.0)["paused"] == 40.0     # pausing twice keeps the first


def test_next_runs_through_and_stops_without_loop():
    st = A.play({}, 4, PL, 0, now=0.0)
    st = A.next_track(st, now=10.0)
    assert st["index"] == 1 and st["started"] == 10.0
    st = A.next_track(A.next_track(st, now=20.0), now=30.0)
    assert st == {}


def test_next_wraps_with_loop_and_one_track_repeats():
    st = A.play({}, 4, PL, 2, now=0.0, loop=True)
    assert A.next_track(st, now=5.0)["index"] == 0
    one = A.play({}, 4, ["audio/a.ogg"], 0, now=0.0, loop=True)
    again = A.next_track(one, now=60.0)
    assert again["index"] == 0 and again["started"] == 60.0


def test_previous_goes_back_and_restarts_at_the_start():
    st = A.play({}, 4, PL, 1, now=0.0)
    assert A.previous_track(st, now=5.0)["index"] == 0
    assert A.previous_track(A.play({}, 4, PL, 0, now=0.0), now=5.0)["index"] == 0


def test_shuffle_plays_each_track_once_starting_with_the_chosen_one():
    st = A.play({}, 4, PL * 3, 4, now=0.0, shuffle=True, rng=random.Random(3))
    assert st["order"][0] == 4 and sorted(st["order"]) == list(range(9))
    seen = [st["index"]]
    while True:
        st = A.next_track(st, now=1.0)
        if not st:
            break
        seen.append(st["index"])
    assert sorted(seen) == list(range(9))


def test_play_refuses_a_bad_index():
    with pytest.raises(ValueError):
        A.play({}, 4, PL, 3, now=0.0)
    with pytest.raises(ValueError):
        A.play({}, 4, [], 0, now=0.0)


def test_public_state_has_no_file_names():
    st = A.play({}, 4, PL, 1, now=100.0, loop=True)
    pub = A.public(st, {"audio/b.ogg": "h" * 64})
    assert pub == {"playing": True, "track": "h" * 64, "started": 100.0, "paused": None, "loop": True}
    assert "audio" not in json.dumps(pub)
    assert A.public({}, {}) == {"playing": False, "track": None, "started": None, "paused": None, "loop": False}
    assert A.public(st, {})["track"] is None                                # a file that's gone plays nothing


# --- the routes -----------------------------------------------------------------------------------------
@pytest.fixture
def band(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    a = campaigns_root / "vale" / "audio"
    a.mkdir()
    (a / "the_betrayal.ogg").write_bytes(OGG)
    (a / "tavern.mp3").write_bytes(MP3)
    (campaigns_root / "vale" / "secret.ogg").write_bytes(OGG)
    oa = campaigns_root / "other" / "audio"
    oa.mkdir()
    (oa / "elsewhere.ogg").write_bytes(OGG + b"other")
    from PIL import Image
    m = campaigns_root / "vale" / "maps"
    m.mkdir()
    Image.new("RGB", (140, 140)).save(m / "room.png")
    base = f"/api/campaigns/{cid}"
    sid = client.post(f"{base}/scenes", json={"source": "maps/room.png", "grid": 70}, headers=auth(t["dm"])).json()["id"]
    return {**world, "base": base, "sid": sid, "root": campaigns_root}


def hashes_of(band):
    a = band["root"] / "vale" / "audio"
    return {f"audio/{p.name}": A.track_hash(p) for p in a.iterdir()}


def gm(band):
    return auth(band["tokens"]["dm"])


def test_gm_lists_the_library(client, band):
    r = client.get(f"{band['base']}/audio", headers=gm(band))
    assert r.status_code == 200
    assert r.json() == [{"path": "audio/tavern.mp3", "size": len(MP3)}, {"path": "audio/the_betrayal.ogg", "size": len(OGG)}]


@pytest.mark.parametrize("role", ["player", "spectator", "outsider"])
def test_library_and_playlists_are_gm_only(client, band, role):
    h = auth(band["tokens"][role])
    assert client.get(f"{band['base']}/audio", headers=h).status_code == 403
    assert client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": []}, headers=h).status_code == 403
    assert client.put(f"{band['base']}/audio/state", json={"action": "stop"}, headers=h).status_code == 403


def test_playlist_set_and_read(client, band):
    url = f"{band['base']}/scenes/{band['sid']}/playlist"
    assert client.get(url, headers=gm(band)).json() == {"tracks": []}
    r = client.put(url, json={"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}, headers=gm(band))
    assert r.status_code == 200, r.text
    assert client.get(url, headers=gm(band)).json() == {"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}


@pytest.mark.parametrize("bad", ["secret.ogg", "../vale/secret.ogg", "audio/missing.ogg", "maps/room.png"])
def test_playlist_refuses_files_outside_audio(client, band, bad):
    r = client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": [bad]}, headers=gm(band))
    assert r.status_code == 422


def play(client, band, **body):
    return client.put(f"{band['base']}/audio/state", json=body, headers=gm(band))


def test_play_a_scene_playlist_and_players_get_only_a_hash(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/the_betrayal.ogg"]}, headers=gm(band))
    r = play(client, band, action="play", scene=band["sid"], index=0)
    assert r.status_code == 200, r.text
    for role in ("player", "spectator"):
        st = client.get(f"{band['base']}/audio/state", headers=auth(band["tokens"][role])).json()
        assert st["playing"] and len(st["track"]) == 64 and "now" in st
        assert "betrayal" not in json.dumps(st)
    full = client.get(f"{band['base']}/audio/state", headers=gm(band)).json()
    assert full["path"] == "audio/the_betrayal.ogg"
    evs = client.get(f"{band['base']}/events", headers=auth(band["tokens"]["player"])).json()
    mine = [e for e in evs if e["type"] == "audio.changed"]
    assert len(mine) == 1 and "betrayal" not in json.dumps(mine)
    gm_evs = [e for e in client.get(f"{band['base']}/events", headers=gm(band)).json() if e["type"] == "audio.changed"]
    assert len(gm_evs) == 1 and gm_evs[0]["payload"]["path"] == "audio/the_betrayal.ogg"


def test_player_fetches_only_the_playing_track(client, band):
    lib = hashes_of(band)
    pl = auth(band["tokens"]["player"])
    url = lambda h: f"{band['base']}/audio/track/{h}"
    assert client.get(url(lib["audio/tavern.mp3"]), headers=pl).status_code == 404     # nothing playing
    assert client.get(url(lib["audio/tavern.mp3"]), headers=gm(band)).status_code == 200   # a GM can preview
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    r = client.get(url(lib["audio/tavern.mp3"]), headers=pl)
    assert r.status_code == 200 and r.content == MP3 and r.headers["content-type"] == "audio/mpeg"
    assert client.get(url(lib["audio/the_betrayal.ogg"]), headers=pl).status_code == 404
    play(client, band, action="pause")
    assert client.get(url(lib["audio/tavern.mp3"]), headers=pl).status_code == 200          # paused still counts
    play(client, band, action="stop")
    assert client.get(url(lib["audio/tavern.mp3"]), headers=pl).status_code == 404
    assert client.get(url(lib["audio/tavern.mp3"]), headers=auth(band["tokens"]["outsider"])).status_code == 403


def test_a_track_hash_from_another_campaign_is_refused(client, band):
    other = [c["id"] for c in client.get("/api/campaigns", headers=gm(band)).json() if c["id"] != band["cid"]][0]
    theirs = A.track_hash(band["root"] / "other" / "audio" / "elsewhere.ogg")
    assert client.get(f"{band['base']}/audio/track/{theirs}", headers=gm(band)).status_code == 404
    assert client.get(f"{band['base']}/audio/track/not-a-hash", headers=gm(band)).status_code == 404


def test_actions_move_through_the_playlist(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist",
               json={"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}, headers=gm(band))
    assert play(client, band, action="play", scene=band["sid"], index=0).json()["index"] == 0
    assert play(client, band, action="next").json()["index"] == 1
    assert play(client, band, action="previous").json()["index"] == 0
    st = play(client, band, action="pause").json()
    assert st["paused"] is not None
    assert play(client, band, action="resume").json()["paused"] is None
    assert play(client, band, action="loop", value=True).json()["loop"] is True
    assert play(client, band, action="stop").json() == {"loop": True, "shuffle": False}   # kept (review A8)


def test_next_with_if_index_is_skipped_when_someone_moved_on(client, band):
    """The GM's browser asks for the next track when one ends; two tabs ending together move it once."""
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist",
               json={"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0, loop=True)
    assert play(client, band, action="next", if_index=0).json()["index"] == 1
    assert play(client, band, action="next", if_index=0).json()["index"] == 1


@pytest.mark.parametrize("body,code", [
    ({"action": "play", "index": 0}, 422),                              # no scene
    ({"action": "play", "scene": 999, "index": 0}, 404),
    ({"action": "play", "scene": "SID", "index": 5}, 422),
    ({"action": "dance"}, 422),
    ({"action": "next"}, 409),                                          # nothing playing
])
def test_bad_actions(client, band, body, code):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    body = {k: (band["sid"] if v == "SID" else v) for k, v in body.items()}
    assert play(client, band, **body).status_code == code


def test_a_playlist_track_deleted_later_plays_nothing(client, band, campaigns_root):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    (campaigns_root / "vale" / "audio" / "tavern.mp3").unlink()
    st = client.get(f"{band['base']}/audio/state", headers=auth(band["tokens"]["player"])).json()
    assert st["track"] is None


def test_state_survives_a_restart(client, band, settings):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    from fastapi.testclient import TestClient
    from dmsuite.server.main import create_app
    with TestClient(create_app(settings)) as c2:
        st = c2.get(f"{band['base']}/audio/state", headers=auth(band["tokens"]["player"])).json()
        assert st["playing"] and st["track"]


def test_deleting_the_scene_keeps_the_music_going(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    assert client.delete(f"{band['base']}/scenes/{band['sid']}", headers=gm(band)).status_code in (200, 204)
    st = client.get(f"{band['base']}/audio/state", headers=auth(band["tokens"]["player"])).json()
    assert st["playing"]



# --- review fixes (docs/REVIEW_dmsuite_p5_audio.md) ------------------------------------------------------
def length(table):
    return lambda path: table.get(path)


def test_a1_settle_steps_past_ended_tracks():
    st = A.play({}, 4, PL, 0, now=100.0)
    lens = length({"audio/a.ogg": 30, "audio/b.ogg": 40, "audio/c.ogg": 50})
    assert A.settle(st, lens, now=129.0) == st
    moved = A.settle(st, lens, now=175.0)                       # a ended at 130, b at 170
    assert moved["index"] == 2 and moved["started"] == 170.0
    assert A.settle(st, lens, now=500.0) == {}                  # the list ran out, no loop
    looped = A.settle(A.play({}, 4, PL, 0, now=0.0, loop=True), lens, now=125.0)
    assert looped["index"] == 0 and looped["started"] == 120.0


def test_a1_settle_waits_on_an_unknown_length_and_skips_a_missing_file():
    st = A.play({}, 4, PL, 0, now=0.0)
    assert A.settle(st, length({}), now=1e6) == st
    skip = A.settle(st, length({"audio/a.ogg": 0, "audio/b.ogg": 60}), now=10.0)
    assert skip["index"] == 1
    assert A.settle(A.play({}, 4, PL, 0, now=0.0, loop=True), length({p: 0 for p in PL}), now=5.0) == {}
    paused = A.pause(st, now=5.0)
    assert A.settle(paused, length({"audio/a.ogg": 1}), now=100.0) == paused


def test_a6_skipping_while_paused_stays_paused():
    st = A.pause(A.play({}, 4, PL, 0, now=0.0), now=5.0)
    assert A.next_track(st, now=9.0)["paused"] == 0.0
    assert A.previous_track(A.next_track(st, now=9.0), now=10.0)["paused"] == 0.0


def test_a7_a_shuffled_wrap_never_repeats_the_last_track():
    for seed in range(300):
        rng = random.Random(seed)
        st = A.play({}, 4, PL, 0, now=0.0, loop=True, shuffle=True, rng=rng)
        while st["order"].index(st["index"]) < len(PL) - 1:
            st = A.next_track(st, now=1.0, rng=rng)
        last = st["index"]
        assert A.next_track(st, now=2.0, rng=rng)["index"] != last


def report(client, band, track, seconds, role="player"):
    return client.post(f"{band['base']}/audio/duration", json={"track": track, "seconds": seconds},
                       headers=auth(band["tokens"][role]))


def test_a1_the_playlist_moves_on_with_no_browser(client, band, monkeypatch):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist",
               json={"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    h = hashes_of(band)
    assert report(client, band, h["audio/tavern.mp3"], 30).json() == {"recorded": True}
    import dmsuite.server.routes.audio as R
    real = R.time.time
    monkeypatch.setattr(R.time, "time", lambda: real() + 31)
    st = client.get(f"{band['base']}/audio/state", headers=auth(band["tokens"]["player"])).json()
    assert st["track"] == h["audio/the_betrayal.ogg"]
    evs = [e for e in client.get(f"{band['base']}/events", headers=auth(band["tokens"]["player"])).json()
           if e["type"] == "audio.changed"]
    assert evs[-1]["payload"]["track"] == h["audio/the_betrayal.ogg"]


def test_a1_a_players_length_counts_only_until_one_is_known(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    h = hashes_of(band)["audio/tavern.mp3"]
    assert report(client, band, h, 200).json() == {"recorded": True}
    assert report(client, band, h, 1).json() == {"recorded": False}          # can't cut it short now
    assert report(client, band, h, 180, role="dm").json() == {"recorded": True}
    assert report(client, band, hashes_of(band)["audio/the_betrayal.ogg"], 5).status_code == 404
    assert report(client, band, h, 0).status_code == 422
    assert report(client, band, h, 5, role="outsider").status_code == 403


def test_a8_loop_and_shuffle_can_be_set_while_stopped_and_are_used_by_play(client, band):
    assert play(client, band, action="loop", value=True).json() == {"loop": True, "shuffle": False}
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    assert play(client, band, action="play", scene=band["sid"], index=0).json()["loop"] is True


@pytest.mark.parametrize("action", ["loop", "shuffle"])
def test_a9_loop_and_shuffle_need_a_value(client, band, action):
    assert play(client, band, action=action).status_code == 422


def test_a10_a_change_that_changes_nothing_writes_no_event(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    play(client, band, action="pause")
    count = lambda: len([e for e in client.get(f"{band['base']}/events", headers=gm(band)).json() if e["type"] == "audio.changed"])
    before = count()
    play(client, band, action="pause")
    assert count() == before
    gm_ev = [e for e in client.get(f"{band['base']}/events", headers=gm(band)).json() if e["type"] == "audio.changed"][-1]
    assert "playlist" not in gm_ev["payload"] and "order" not in gm_ev["payload"]


def test_a17_play_by_path(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist",
               json={"tracks": ["audio/tavern.mp3", "audio/the_betrayal.ogg"]}, headers=gm(band))
    assert play(client, band, action="play", scene=band["sid"], path="audio/the_betrayal.ogg").json()["index"] == 1
    assert play(client, band, action="play", scene=band["sid"], path="audio/missing.ogg").status_code == 422


def test_identical_files_in_two_campaigns_dont_cross(client, band):
    """Same bytes, same hash: the lookup is still per campaign."""
    (band["root"] / "other" / "audio" / "copy.mp3").write_bytes(MP3)
    other = [c["id"] for c in client.get("/api/campaigns", headers=gm(band)).json() if c["id"] != band["cid"]][0]
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/tavern.mp3"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    h = hashes_of(band)["audio/tavern.mp3"]
    assert client.get(f"/api/campaigns/{other}/audio/track/{h}", headers=auth(band["tokens"]["outsider"])).status_code == 404


def test_player_payloads_hold_only_the_public_keys(client, band):
    client.put(f"{band['base']}/scenes/{band['sid']}/playlist", json={"tracks": ["audio/the_betrayal.ogg"]}, headers=gm(band))
    play(client, band, action="play", scene=band["sid"], index=0)
    pl = auth(band["tokens"]["player"])
    for e in client.get(f"{band['base']}/events?since=0", headers=pl).json():
        if e["type"] == "audio.changed":
            assert set(e["payload"]) == {"playing", "track", "started", "paused", "loop"}
    assert set(client.get(f"{band['base']}/audio/state", headers=pl).json()) == \
        {"playing", "track", "started", "paused", "loop", "now"}


def test_the_page_may_play_audio_from_a_blob(client):
    """The player fetches a track with the login token and plays it from an object URL (T5.6)."""
    csp = client.get("/").headers["content-security-policy"]
    assert "media-src 'self' blob:" in csp
