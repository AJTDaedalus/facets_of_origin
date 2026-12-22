"""Regression tests for docs/REVIEW_dmsuite_p2_fog.md (F3-F8; F1, F2 and F9 are client fixes)."""
import pytest

import time

from dmsuite.table import fog as F
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_fog import fog
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def player_events(client, tb):
    return client.get(f"{tb['base']}/events?limit=500", headers=auth(tb["tokens"]["player"])).json()


def test_f3_players_get_only_the_lit_part_of_a_drawing(table, client):
    url = f"{table['base']}/scenes/{table['sid']}/drawings"
    client.post(url, json={"points": [[1, 1], [2, 1], [8, 8]]}, headers=auth(table["tokens"]["dm"]))
    fog(client, table, enabled=True, reveal=[0, 0, 4, 4])
    [d] = view(client, table, "player")["drawings"]
    assert d["points"] == [[1, 1], [2, 1]]


def test_f4_a_large_token_shows_when_any_of_its_squares_is_lit(table, client):
    ogre = add(client, table, kind="marker", name="Ogre", x=3, y=0, size=2).json()   # squares x 3-4
    fog(client, table, enabled=True, reveal=[0, 0, 4, 4])                           # only x 3 is lit
    assert ogre["id"] in {t["id"] for t in view(client, table, "player")["tokens"]}


def test_f5_a_players_own_familiar_stays_theirs_in_fog(table, client):
    fam = add(client, table, kind="npc", name="Familiar", x=8, y=6,
              controllers=[table["members"]["player_user"]]).json()
    fog(client, table, enabled=True, reveal=[0, 0, 2, 2])
    assert fam["id"] in {t["id"] for t in view(client, table, "player")["tokens"]}
    assert client.patch(f"{table['base']}/tokens/{fam['id']}", json={"x": 7},
                        headers=auth(table["tokens"]["player"])).status_code == 200
    assert fam["id"] not in {t["id"] for t in view(client, table, "spectator")["tokens"]}


def test_f6_fogged_token_art_is_not_served(table, client):
    from tests.dmsuite.test_scenes import png
    h = client.post(f"/api/campaigns/{table['cid']}/assets", content=png(64, 64),
                    headers=auth(table["tokens"]["dm"])).json()["hash"]
    add(client, table, kind="monster", monster="goblin", x=8, y=6, art=h)
    url = f"/api/campaigns/{table['cid']}/assets/{h}"
    assert client.get(url, headers=auth(table["tokens"]["player"])).status_code == 200
    fog(client, table, enabled=True, reveal=[0, 0, 2, 2])
    assert client.get(url, headers=auth(table["tokens"]["player"])).status_code == 404


@pytest.mark.timing
def test_f7_degenerate_rects_are_refused_and_visible_is_fast(table, client):
    assert fog(client, table, reveal=[1, 1, 1, 5]).status_code == 422
    f = {"enabled": True, "revealed": None}
    for i in range(300):
        f = F.reveal(f, (i * 0.37 % 9, i * 0.53 % 7, i * 0.37 % 9 + 0.61, i * 0.53 % 7 + 0.43))
    t = time.perf_counter()
    for _ in range(2000):
        F.visible(f, 3.3, 2.2)
    assert time.perf_counter() - t < 0.5


def test_f7_fog_detail_is_capped(monkeypatch):
    monkeypatch.setattr(F, "MAX_POINTS", 50)
    f = {"enabled": True, "revealed": None}
    try:
        for i in range(40):
            f = F.reveal(f, (i * 2, 0, i * 2 + 1, 1))
    except F.FogTooDetailed:
        return
    raise AssertionError("no cap")


def test_f8_no_notice_for_nothing(table, client):
    n = len(player_events(client, table))
    assert fog(client, table).status_code == 422
    fog(client, table, enabled=True, reveal=[0, 0, 2, 2])
    n = len(player_events(client, table))
    url = f"{table['base']}/scenes/{table['sid']}/drawings"
    client.post(url, json={"points": [[8, 6], [9, 6]]}, headers=auth(table["tokens"]["dm"]))
    assert len(player_events(client, table)) == n
