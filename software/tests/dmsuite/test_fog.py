"""T2.12-T2.13: manual fog and handouts shown to the table."""
import json

from dmsuite.table import fog as F
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import create
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def test_fog_geometry():
    f = {**F.empty(), "enabled": True}
    f = F.reveal(f, (0, 0, 4, 4))
    f = F.reveal(f, (3, 3, 6, 6))
    f = F.hide(f, (1, 1, 2, 2))
    assert F.visible(f, 0.5, 0.5) and F.visible(f, 5, 5) and not F.visible(f, 1.5, 1.5) and not F.visible(f, 8, 8)
    assert F.visible({"enabled": False}, 99, 99)
    f = F.hide_all(f)
    assert not F.visible({**f, "enabled": True}, 0.5, 0.5)
    f = F.reveal_all(f, 10, 8)
    assert F.visible({**f, "enabled": True}, 9.5, 7.5)


def fog(client, tb, role="dm", **body):
    return client.post(f"{tb['base']}/scenes/{tb['sid']}/fog", json=body, headers=auth(tb["tokens"][role]))


def test_fog_hides_tokens_and_drawings_from_players(table, client):
    gob = add(client, table, kind="monster", monster="goblin", x=6, y=5).json()
    near = add(client, table, kind="monster", monster="goblin", x=1, y=1).json()
    ch = create(client, table["tokens"], table["cid"])
    pc = add(client, table, kind="pc", character=ch["id"], x=7, y=6).json()
    url = f"{table['base']}/scenes/{table['sid']}/drawings"
    client.post(url, json={"points": [[6, 5], [7, 5]]}, headers=auth(table["tokens"]["dm"]))
    assert fog(client, table, "player", enabled=True).status_code == 403
    assert fog(client, table, enabled=True, reveal=[0, 0, 4, 4]).status_code == 200
    v = view(client, table, "player")
    assert {t["id"] for t in v["tokens"]} == {near["id"], pc["id"]}      # your party is never fogged
    assert v["drawings"] == [] and v["fog"]["enabled"] is True and v["fog"]["revealed"]
    gm = {t["id"]: t for t in view(client, table, "dm")["tokens"]}
    assert gm[gob["id"]]["fogged"] is True and "fogged" not in v["tokens"][0]
    # moving the fogged goblin sends players nothing; moving it into the light shows it
    before = len(client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json())
    client.patch(f"{table['base']}/tokens/{gob['id']}", json={"x": 7}, headers=auth(table["tokens"]["dm"]))
    assert len(client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()) == before
    client.patch(f"{table['base']}/tokens/{gob['id']}", json={"x": 2, "y": 2}, headers=auth(table["tokens"]["dm"]))
    assert gob["id"] in {t["id"] for t in view(client, table, "player")["tokens"]}
    fog(client, table, enabled=False)
    assert len(view(client, table, "player")["drawings"]) == 1


def test_fog_hides_combatants_and_refuses_moves(table, client):
    gob = add(client, table, kind="monster", monster="goblin", x=6, y=5).json()   # not theirs (see F5)
    client.post(f"{table['base']}/initiative/add", json={"tokens": [gob["id"]]}, headers=auth(table["tokens"]["dm"]))
    fog(client, table, enabled=True, reveal=[0, 0, 2, 2])
    assert view(client, table, "player")["initiative"]["entries"] == []
    assert client.patch(f"{table['base']}/tokens/{gob['id']}", json={"x": 5},
                        headers=auth(table["tokens"]["player"])).status_code == 404


def test_fog_body_is_checked(table, client):
    assert fog(client, table, reveal=[0, 0, "x", 1]).status_code == 422
    assert fog(client, table, reveal=[0, 0, 1]).status_code == 422
    assert fog(client, table, reveal=[3, 3, 1, 1]).status_code == 200            # corners in any order
    assert fog(client, table, all="dark").status_code == 422
    assert fog(client, table, all="hide").json()["fog"]["revealed"] is None


# --- handouts ------------------------------------------------------------------------------------------
def test_show_a_handout(table, client, campaigns_root):
    from tests.dmsuite.test_quests_calendar import PNG
    b = campaigns_root / "vale" / "book"
    b.mkdir()
    (b / "map.png").write_bytes(PNG)
    (b / "letter.md").write_text("---\nkind: handout\nimage: map.png\n---\n# A Letter\n", encoding="utf-8", newline="\n")
    (b / "plain.md").write_text("# Plain\n", encoding="utf-8", newline="\n")
    y = campaigns_root / "vale" / "campaign.yaml"
    y.write_text(y.read_text(encoding="utf-8") + "book: book\n", encoding="utf-8", newline="\n")
    url = f"/api/campaigns/{table['cid']}/handouts/show"
    dm = auth(table["tokens"]["dm"])
    assert client.post(url, json={"path": "letter"}, headers=dm).status_code == 409          # not revealed yet
    client.post(f"/api/campaigns/{table['cid']}/codex/letter/reveal", json={"secret": None}, headers=dm)
    client.post(f"/api/campaigns/{table['cid']}/codex/plain/reveal", json={"secret": None}, headers=dm)
    assert client.post(url, json={"path": "plain"}, headers=dm).status_code == 422          # no image
    assert client.post(url, json={"path": "letter"}, headers=auth(table["tokens"]["player"])).status_code == 403
    assert client.post(url, json={"path": "letter"}, headers=dm).status_code == 200
    ev = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()[-1]
    assert ev["type"] == "handout.shown" and ev["payload"] == {"path": "letter", "title": "A Letter"}
    assert client.post(url, json={"path": "nope"}, headers=dm).status_code == 404
