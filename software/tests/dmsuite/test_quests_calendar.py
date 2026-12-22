"""T1.12: quests and clues, handouts, the calendar and the timeline."""
import base64

import pytest

from dmsuite.codex.calendar import Calendar
from tests.dmsuite.conftest import auth

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


@pytest.fixture
def book(world, campaigns_root):
    folder = campaigns_root / "vale"
    b = folder / "book"
    (b / "handouts").mkdir(parents=True)
    (b / "handouts" / "map.png").write_bytes(PNG)
    (b / "wagon.md").write_text("---\nkind: quest\nstatus: open\ndate: 1203-3-14\n---\n# The Missing Wagon\nFind it.\n", encoding="utf-8", newline="\n")
    (b / "tracks.md").write_text("---\nkind: clue\nquest: wagon\n---\n# Wheel Tracks\nThey leave the road.\n", encoding="utf-8", newline="\n")
    (b / "ledger.md").write_text("---\nkind: clue\nquest: The Missing Wagon\n---\n# The Ledger\nDebts.\n", encoding="utf-8", newline="\n")
    (b / "old-map.md").write_text("---\nkind: handout\nimage: handouts/map.png\n---\n# An Old Map\n", encoding="utf-8", newline="\n")
    (b / "sneaky.md").write_text("---\nkind: handout\nimage: ../campaign.yaml\n---\n# Sneaky\n", encoding="utf-8", newline="\n")
    (b / "founding.md").write_text("---\ndate: 1180-1-1\n---\n# The Founding\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text(
        "title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n"
        "calendar:\n  months: [{name: Thaw, days: 30}, {name: Bloom, days: 31}, {name: Ember, days: 30}]\n"
        "  weekdays: [Moonday, Fireday, Restday]\n  start: 1203-3-12\n", encoding="utf-8", newline="\n")
    return world


def reveal(client, t, cid, path, secret=None):
    r = client.post(f"/api/campaigns/{cid}/codex/{path}/reveal", json={"secret": secret}, headers=auth(t["dm"]))
    assert r.status_code == 200


def test_quests_with_clues_per_viewer(book, client):
    t, cid = book["tokens"], book["cid"]
    q = client.get(f"/api/campaigns/{cid}/quests", headers=auth(t["dm"])).json()
    assert q == [{"path": "wagon", "title": "The Missing Wagon", "status": "open", "revealed": False,
                  "clues": [{"path": "ledger", "title": "The Ledger", "revealed": False},
                            {"path": "tracks", "title": "Wheel Tracks", "revealed": False}]}]
    assert client.get(f"/api/campaigns/{cid}/quests", headers=auth(t["player"])).json() == []
    reveal(client, t, cid, "wagon")
    reveal(client, t, cid, "tracks")
    q = client.get(f"/api/campaigns/{cid}/quests", headers=auth(t["player"])).json()
    assert [c["title"] for c in q[0]["clues"]] == ["Wheel Tracks"] and "revealed" not in q[0]


def test_handout_images_only_when_revealed_and_inside_the_book(book, client):
    t, cid = book["tokens"], book["cid"]
    url = f"/api/campaigns/{cid}/codex-image/old-map"
    assert client.get(url, headers=auth(t["player"])).status_code == 404
    r = client.get(url, headers=auth(t["dm"]))
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == PNG
    reveal(client, t, cid, "old-map")
    assert client.get(url, headers=auth(t["player"])).status_code == 200
    e = client.get(f"/api/campaigns/{cid}/codex/old-map", headers=auth(t["player"])).json()
    assert e["image"] is True
    assert client.get(f"/api/campaigns/{cid}/codex-image/sneaky", headers=auth(t["dm"])).status_code == 404


def test_calendar(book, client):
    t, cid = book["tokens"], book["cid"]
    c = client.get(f"/api/campaigns/{cid}/calendar", headers=auth(t["player"])).json()
    assert c["today"] == {"year": 1203, "month": 3, "day": 12, "label": "12 Ember 1203", "weekday": c["today"]["weekday"],
                          "time": "08:00"}             # T4.7 adds the time of day
    assert client.post(f"/api/campaigns/{cid}/calendar/advance", json={"days": 1}, headers=auth(t["player"])).status_code == 403
    r = client.post(f"/api/campaigns/{cid}/calendar/advance", json={"days": 20}, headers=auth(t["dm"])).json()
    assert r["today"]["label"] == "2 Thaw 1204"                                  # 12 Ember + 20 (a 30-day month) rolls the year
    ev = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["player"])).json()[-1]
    assert ev["type"] == "time.advanced" and ev["payload"]["label"] == "2 Thaw 1204"


def test_timeline_only_visible_dated_entries(book, client):
    t, cid = book["tokens"], book["cid"]
    dm = client.get(f"/api/campaigns/{cid}/timeline", headers=auth(t["dm"])).json()
    assert [(e["path"], e["label"]) for e in dm] == [("founding", "1 Thaw 1180"), ("wagon", "14 Ember 1203")]
    assert client.get(f"/api/campaigns/{cid}/timeline", headers=auth(t["player"])).json() == []


def test_calendar_maths():
    cal = Calendar.from_config({"months": [{"name": "A", "days": 2}, {"name": "B", "days": 3}], "weekdays": ["x", "y"]})
    d = cal.parse("10-2-3")
    assert cal.label(d) == "3 B 10" and cal.add(d, 1) == (11, 1, 1) and cal.add(d, -3) == (10, 1, 2)
    assert cal.parse("nonsense") is None and cal.parse("10-3-1") is None and cal.parse("10-2-4") is None
    default = Calendar.from_config(None)
    assert len(default.months) == 12 and default.days_in_year == 365


# --- review Q1-Q7 ---------------------------------------------------------------------------------
def test_q1_concurrent_advances_add_up(book, client):
    import threading
    t, cid = book["tokens"], book["cid"]
    th = [threading.Thread(target=lambda: client.post(f"/api/campaigns/{cid}/calendar/advance", json={"days": 1},
                                                      headers=auth(t["dm"]))) for _ in range(8)]
    [x.start() for x in th]
    [x.join() for x in th]
    assert client.get(f"/api/campaigns/{cid}/calendar", headers=auth(t["dm"])).json()["today"]["label"] == "20 Ember 1203"


def test_q2_self_referencing_symlink_image(book, client, campaigns_root):
    t, cid = book["tokens"], book["cid"]
    b = campaigns_root / "vale" / "book"
    (b / "loop.png").symlink_to(b / "loop.png")
    (b / "loopy.md").write_text("---\nkind: handout\nimage: loop.png\n---\n# Loopy\n", encoding="utf-8", newline="\n")
    client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/codex/loopy", headers=auth(t["dm"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}/codex-image/loopy", headers=auth(t["dm"])).status_code == 404


def test_q5_no_images_from_hidden_folders(book, client, campaigns_root):
    t, cid = book["tokens"], book["cid"]
    b = campaigns_root / "vale" / "book"
    (b / ".trash").mkdir()
    (b / ".trash" / "old.png").write_bytes(PNG)
    (b / "trashy.md").write_text("---\nkind: handout\nimage: .trash/old.png\n---\n# Trashy\n", encoding="utf-8", newline="\n")
    client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/codex-image/trashy", headers=auth(t["dm"])).status_code == 404


def test_q6_bad_calendar_config_is_reported():
    cal, problems = Calendar.from_config_checked({"months": [{"name": "A", "days": "x"}], "weekdays": 3, "start": "1-13-1"})
    assert len(cal.months) == 12 and len(problems) == 3


def test_q7_odd_quest_status(book, client, campaigns_root):
    t, cid = book["tokens"], book["cid"]
    (campaigns_root / "vale" / "book" / "odd.md").write_text("---\nkind: quest\nstatus: [a, b]\n---\n# Odd\n", encoding="utf-8", newline="\n")
    client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"]))
    q = {x["path"]: x for x in client.get(f"/api/campaigns/{cid}/quests", headers=auth(t["dm"])).json()}
    assert q["odd"]["status"] == "open"
