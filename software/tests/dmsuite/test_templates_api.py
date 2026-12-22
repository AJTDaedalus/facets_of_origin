"""T3.12: templates on the table: placed by GMs and players, shown to those who can see them."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_dynamic_vision import add, dungeon, events, move, settings_, view  # noqa: F401


def place(client, tb, role="dm", **body):
    body = {"shape": "sphere", "origin": [3, 3], "size": 10, **body}
    return client.post(f"{tb['base']}/scenes/{tb['sid']}/templates", json=body, headers=auth(tb["tokens"][role]))


def edit(client, tb, tid, role="dm", **body):
    return client.patch(f"{tb['base']}/scenes/{tb['sid']}/templates/{tid}", json=body,
                        headers=auth(tb["tokens"][role]))


def remove(client, tb, tid, role="dm"):
    return client.delete(f"{tb['base']}/scenes/{tb['sid']}/templates/{tid}", headers=auth(tb["tokens"][role]))


def test_gms_and_players_place_templates_and_see_what_they_catch(dungeon, client):
    gob = add(client, dungeon, kind="monster", monster="goblin", x=2, y=2).json()
    r = place(client, dungeon, "player", origin=[2, 4], size=10)
    assert r.status_code == 200
    t = r.json()
    assert t["by"] == dungeon["members"]["player_user"] and t["shape"] == "sphere"
    assert set(t["hits"]) == {dungeon["pc"]["id"], gob["id"]}
    assert len(t["outline"]) > 8
    gm = view(client, dungeon, "dm")["templates"]
    assert [x["id"] for x in gm] == [t["id"]] and set(gm[0]["hits"]) == set(t["hits"])
    assert [x["id"] for x in view(client, dungeon, "player2")["templates"]] == [t["id"]]
    assert place(client, dungeon, "spectator").status_code == 403


def test_walls_shelter_tokens(dungeon, client):
    east = add(client, dungeon, kind="monster", monster="goblin", x=7, y=1).json()
    west = add(client, dungeon, kind="monster", monster="goblin", x=4, y=1).json()
    t = place(client, dungeon, origin=[5.5, 1.5], size=15).json()
    assert west["id"] in t["hits"] and east["id"] not in t["hits"]          # the wall at x=6 shelters it


def test_owners_and_gms_move_and_remove_templates(dungeon, client):
    t = place(client, dungeon, "player").json()
    r = edit(client, dungeon, t["id"], "player", origin=[4, 4], angle=90)
    assert r.status_code == 200 and r.json()["origin"] == [4, 4]
    # someone else's template answers like a missing one (review C16)
    assert edit(client, dungeon, t["id"], "player2", origin=[1, 1]).status_code == 404
    assert remove(client, dungeon, t["id"], "player2").status_code == 404
    assert edit(client, dungeon, t["id"], "player", origin=[99, 1]).status_code == 422
    assert edit(client, dungeon, "nope", "player", origin=[1, 1]).status_code == 404
    assert remove(client, dungeon, t["id"], "dm").status_code == 200
    assert view(client, dungeon, "player")["templates"] == []
    assert remove(client, dungeon, t["id"], "dm").status_code == 404


def test_bad_templates_are_refused(dungeon, client):
    assert place(client, dungeon, shape="star").status_code == 422
    assert place(client, dungeon, size=0).status_code == 422
    assert place(client, dungeon, origin=[1, 99]).status_code == 422
    assert place(client, dungeon, color="red").status_code == 422
    assert place(client, dungeon, extra=1).status_code == 422


def test_players_have_a_limit_and_scenes_a_bigger_one(dungeon, client):
    from dmsuite.server.routes import table as TB
    for _ in range(TB.MAX_TEMPLATES_EACH):
        assert place(client, dungeon, "player").status_code == 200
    assert place(client, dungeon, "player").status_code == 422
    assert place(client, dungeon, "dm").status_code == 200


def test_players_see_only_templates_they_can_see_and_only_tokens_they_see_caught(dungeon, client):
    settings_(client, dungeon, vision="dynamic", light="dark")
    hidden = add(client, dungeon, kind="monster", monster="goblin", x=2, y=2, hidden=True).json()
    mine = place(client, dungeon, "player", origin=[2, 3.5], size=10).json()
    assert hidden["id"] in [x for x in view(client, dungeon, "dm")["templates"][0]["hits"]]
    seen = view(client, dungeon, "player")["templates"]                     # their own, though it's dark
    assert [x["id"] for x in seen] == [mine["id"]] and hidden["id"] not in seen[0]["hits"]
    assert hidden["id"] not in mine["hits"]                                  # nor in the placer's reply
    far = place(client, dungeon, "dm", origin=[10, 6], size=5).json()        # in the dark east room
    assert far["id"] not in [x["id"] for x in view(client, dungeon, "player")["templates"]]


def test_template_changes_notify_the_table(dungeon, client):
    before = len(events(client, dungeon, "player2"))
    t = place(client, dungeon, "player").json()
    after = events(client, dungeon, "player2")
    assert len(after) > before and "sphere" not in str(after[before:])       # a bare notice
    gm = [e for e in events(client, dungeon, "dm") if e["type"] == "template.changed"]
    assert gm and gm[-1]["payload"]["template"]["id"] == t["id"]


def test_a_template_follows_its_tokens(dungeon, client):
    t = place(client, dungeon, "dm", origin=[9, 6], size=5).json()
    assert dungeon["pc"]["id"] not in t["hits"]
    move(client, dungeon, dungeon["pc"]["id"], x=9, y=5)
    assert dungeon["pc"]["id"] in view(client, dungeon, "dm")["templates"][0]["hits"]


@pytest.mark.timing
def test_far_walls_dont_slow_a_template(dungeon, client):
    """Review C5: only walls near the shape are tested for cover."""
    import time
    from dmsuite.table import templates as T
    far = [((100 + i * 0.01, 0), (100 + i * 0.01, 50)) for i in range(5000)]
    t = T.clean({"shape": "sphere", "origin": [10, 10], "size": 60}, 200, 200)
    toks = [{"id": i, "x": i % 20, "y": i // 20, "size": 1} for i in range(400)]
    start = time.perf_counter()
    assert T.caught(t, toks, far) == T.caught(t, toks, [])
    assert time.perf_counter() - start < 0.06          # about 0.19 s before the filter, 0.01 s after
