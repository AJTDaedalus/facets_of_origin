"""T3.10: attack cards name a target token, and the server judges hit or miss against its AC (P3-D6)."""
import random

import pytest

from dmsuite.rules5e import dice
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)


class Fixed(random.Random):
    """Every die shows `face` (capped at its size)."""
    def __init__(self, face):
        super().__init__(0)
        self.face = face

    def randint(self, a, b):
        return min(self.face, b)


@pytest.fixture
def d20(monkeypatch):
    """Set the face every die shows for the next rolls: d20(10)."""
    face = {"v": 10}
    real = dice.roll
    monkeypatch.setattr("dmsuite.server.ws.roll", lambda expr, rng=None: real(expr, Fixed(face["v"])))
    return lambda v: face.update(v=v)


def attack(client, tb, role, target, expr="d20+5", secret=False, kind="attack", extra=None):
    ws, sock, _ = connect(client, tb["tokens"][role], tb["cid"])
    try:
        return send(sock, {"type": "roll", "expr": expr, "label": "Longsword", "cid": "a", "secret": secret,
                           "card": {"kind": kind, "target": target, **(extra or {})}})
    finally:
        ws.__exit__(None, None, None)


def rolls(client, tb, role):
    evs = client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()
    return [e for e in evs if e["type"] == "roll"]


@pytest.fixture
def goblin(table, client):
    return add(client, table, kind="monster", monster="goblin", x=3, y=3).json()


def test_hits_and_misses_against_the_targets_ac(table, client, goblin, d20):
    assert goblin["ac"] == 15
    d20(10)
    assert attack(client, table, "player", goblin["id"], "d20+5")["type"] == "ack"       # 15: hits AC 15
    assert attack(client, table, "player", goblin["id"], "d20+4")["type"] == "ack"       # 14: misses
    cards = [e["payload"]["card"] for e in rolls(client, table, "player")]
    assert [c["hit"] for c in cards] == [True, False]
    assert all(c["target"] == "Goblin" and c["target_id"] == goblin["id"] for c in cards)


def test_natural_20_always_hits_and_natural_1_always_misses(table, client, goblin, d20):
    d20(20)
    attack(client, table, "player", goblin["id"], "d20-10")
    d20(1)
    attack(client, table, "player", goblin["id"], "d20+40")
    a, b = (e["payload"]["card"] for e in rolls(client, table, "player"))
    assert (a["hit"], a["crit"]) == (True, True)
    assert (b["hit"], b["fumble"]) == (False, True)


def test_everyone_sees_hit_or_miss_and_only_gms_see_the_ac(table, client, goblin, d20):
    attack(client, table, "player", goblin["id"])
    gm, = rolls(client, table, "dm")
    assert gm["payload"]["card"]["ac"] == 15 and gm["audience"] == "gm"
    for role in ("player", "spectator"):
        mine, = rolls(client, table, role)
        assert "ac" not in mine["payload"]["card"] and "hit" in mine["payload"]["card"]
        assert mine["payload"]["total"] == gm["payload"]["total"]


def test_a_secret_attack_reaches_the_gms_and_the_roller_only(table, client, goblin, d20):
    attack(client, table, "player", goblin["id"], secret=True)
    assert rolls(client, table, "spectator") == []
    assert "ac" not in rolls(client, table, "player")[0]["payload"]["card"]
    assert rolls(client, table, "dm")[0]["payload"]["card"]["ac"] == 15
    attack(client, table, "dm", goblin["id"], secret=True)
    assert len(rolls(client, table, "player")) == 1                                # a GM's secret stays theirs
    assert len(rolls(client, table, "dm")) == 2


def test_a_target_the_roller_cant_see_is_refused(table, client, d20):
    hidden = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    r = attack(client, table, "player", hidden["id"])
    assert r["type"] == "error" and "target" in r["message"]
    assert attack(client, table, "player", 99999)["type"] == "error"
    assert attack(client, table, "player", True)["type"] == "error"               # not an id
    assert attack(client, table, "dm", hidden["id"])["type"] == "ack"              # GMs see everything
    seen, = rolls(client, table, "player")                  # the GM's roll, but not what it was aimed at
    assert {k: v for k, v in seen["payload"]["card"].items() if k != "id"} == \
        {"kind": "attack", "nat": 10, "crit": False, "fumble": False}
    assert "Goblin" not in str(seen)


def test_other_cards_and_name_targets_get_no_verdict(table, client, goblin, d20):
    attack(client, table, "player", goblin["id"], "2d6+3", kind="damage")
    attack(client, table, "player", "Goblin")                                     # a plain label, as before
    dmg, named = (e["payload"]["card"] for e in rolls(client, table, "player"))
    assert dmg["target_id"] == goblin["id"] and "hit" not in dmg
    assert named["target"] == "Goblin" and "hit" not in named and "target_id" not in named


def test_a_target_without_an_ac_gets_no_verdict(table, client, d20):
    mark = add(client, table, kind="marker", name="Barrel").json()
    attack(client, table, "player", mark["id"])
    c = rolls(client, table, "player")[0]["payload"]["card"]
    assert c["target"] == "Barrel" and "hit" not in c


def test_each_player_learns_only_of_targets_they_see(table, client, campaigns_root, d20):
    """A GM's open attack on a goblin the player is shown and the spectator isn't (they're shown another
    scene): the player's copy names it, the spectator's doesn't."""
    from tests.dmsuite.test_scenes import png
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    dm = auth(table["tokens"]["dm"])
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=dm).json()["id"]
    client.post(f"{table['base']}/table/activate", json={"scene": b, "user": table["members"]["spectator_user"]},
                headers=dm)
    gob = add(client, table, kind="monster", monster="goblin").json()
    attack(client, table, "dm", gob["id"])
    mine, = rolls(client, table, "player")
    theirs, = rolls(client, table, "spectator")
    assert mine["payload"]["card"]["target"] == "Goblin" and "hit" in mine["payload"]["card"]
    assert "target" not in theirs["payload"]["card"] and "Goblin" not in str(theirs)
    assert mine["payload"]["total"] == theirs["payload"]["total"]


def test_the_natural_die_is_the_kept_one():
    """Review C15: with advantage, the verdict reads the d20 that was kept, not the first one rolled."""
    from dmsuite.server.ws import roll_card
    for seed in range(40):
        r = dice.roll("2d20kh1+5", random.Random(seed))
        dice_ = r.parts[0]["dice"]
        kept = [d["v"] for d in dice_ if d.get("kept")]
        card = roll_card({"kind": "attack"}, r.parts, r.expr, {"id": 1, "name": "x", "ac": 15}, r.total)
        assert card["nat"] == kept[0] == max(d["v"] for d in dice_)
        assert card["hit"] == (card["nat"] == 20 or (card["nat"] != 1 and r.total >= 15))
