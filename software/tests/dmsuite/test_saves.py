"""T3.13: group saves. Monsters roll on the server, players roll their PCs' saves from a prompt, and one save
card applies damage in full or by half (P3-D9)."""
import pytest

from dmsuite.rules5e import dice, saves as SV
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import Fixed
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


# --- rules ---------------------------------------------------------------------------------------------
def test_monster_save_bonuses():
    dragon = {"dexterity": 14, "constitution": 21,
              "proficiencies": [{"value": 7, "proficiency": {"index": "saving-throw-dex"}}]}
    assert SV.monster_bonus(dragon, "dex") == 7               # proficient, from the stat block
    assert SV.monster_bonus(dragon, "con") == 5               # the ability modifier
    assert SV.monster_bonus({}, "wis") == 0
    assert SV.monster_bonus({"dexterity": 10, "dexterity_save": 6}, "dex") == 6    # review C10
    with pytest.raises(ValueError):
        SV.monster_bonus(dragon, "luck")


@pytest.mark.parametrize("amount, success, half, out", [(28, False, True, 28), (28, True, True, 14), (27, True, True, 13),
                                                        (28, True, False, 0), (28, False, False, 28)])
def test_damage_on_a_save(amount, success, half, out):
    assert SV.damage_taken(amount, success, half) == out


def test_save_expressions():
    assert SV.expr(3, "normal") == "d20+3"
    assert SV.expr(-1, "advantage") == "2d20kh1-1"
    assert SV.expr(0, "disadvantage") == "2d20kl1"


# --- the API -------------------------------------------------------------------------------------------
@pytest.fixture
def face(monkeypatch):
    v = {"v": 10}
    real = dice.roll
    monkeypatch.setattr("dmsuite.server.routes.table.roll_dice", lambda e, rng=None: real(e, Fixed(v["v"])))
    return lambda n: v.update(v=n)


@pytest.fixture
def party(table, client):
    ch = create(client, table["tokens"], table["cid"], {**FIGHTER, "resistances": ["fire"]})
    pc = add(client, table, kind="pc", character=ch["id"], x=2, y=2).json()
    gob = add(client, table, kind="monster", monster="goblin", x=3, y=2).json()
    return {"pc": pc, "gob": gob}


def ask(client, tb, role="dm", **body):
    body = {"ability": "dex", "dc": 13, "label": "Fireball", **body}
    return client.post(f"{tb['base']}/saves", json=body, headers=auth(tb["tokens"][role]))


def roll(client, tb, sid, tid, role="player", **body):
    return client.post(f"{tb['base']}/saves/{sid}/roll", json={"token": tid, **body}, headers=auth(tb["tokens"][role]))


def apply(client, tb, sid, role="dm"):
    return client.post(f"{tb['base']}/saves/{sid}/apply", headers=auth(tb["tokens"][role]))


def entry(save, tid):
    return next(e for e in save["entries"] if e["token"] == tid)


def test_monsters_roll_at_once_and_pcs_wait_for_their_player(table, client, party, face):
    face(10)
    r = ask(client, table, tokens=[party["gob"]["id"], party["pc"]["id"]])
    assert r.status_code == 200
    sv = r.json()
    g = entry(sv, party["gob"]["id"])
    assert (g["bonus"], g["roll"]["total"], g["success"]) == (2, 12, False)      # goblin Dex 14
    p = entry(sv, party["pc"]["id"])
    assert p["roll"] is None and p["success"] is None and p["bonus"] == 2        # Dex 14, not proficient
    assert ask(client, table, "player", tokens=[party["gob"]["id"]]).status_code == 403


def test_players_roll_their_own_pcs_saves_and_gms_roll_for_anyone(table, client, party, face):
    sv = ask(client, table, tokens=[party["gob"]["id"], party["pc"]["id"]]).json()
    assert roll(client, table, sv["id"], party["gob"]["id"]).status_code == 403
    assert roll(client, table, sv["id"], party["pc"]["id"], "spectator").status_code == 403
    face(11)
    r = roll(client, table, sv["id"], party["pc"]["id"])
    assert r.status_code == 200
    assert entry(r.json(), party["pc"]["id"])["roll"]["total"] == 13 and entry(r.json(), party["pc"]["id"])["success"]
    assert roll(client, table, sv["id"], party["pc"]["id"]).status_code == 409    # rolled already
    other = ask(client, table, tokens=[party["pc"]["id"]]).json()
    face(20)
    r = roll(client, table, other["id"], party["pc"]["id"], "dm", mode="advantage")
    assert entry(r.json(), party["pc"]["id"])["roll"]["expr"] == "2d20kh1+2"
    assert roll(client, table, other["id"], party["pc"]["id"], "dm", mode="sideways").status_code == 422


def test_players_see_outcomes_not_monster_numbers(table, client, party, face):
    hidden = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    sv = ask(client, table, tokens=[party["gob"]["id"], party["pc"]["id"], hidden["id"]]).json()
    mine, = view(client, table, "player")["saves"]
    assert [e["token"] for e in mine["entries"]] == [party["gob"]["id"], party["pc"]["id"]]   # not the hidden one
    g = entry(mine, party["gob"]["id"])
    assert g["success"] is False and "bonus" not in g and "roll" not in g
    p = entry(mine, party["pc"]["id"])
    assert p["can_roll"] is True and "bonus" not in p
    assert "dc" in mine and mine["id"] == sv["id"]
    gm, = view(client, table, "dm")["saves"]
    assert len(gm["entries"]) == 3 and entry(gm, hidden["id"])["bonus"] == 2


def test_damage_applies_in_full_or_by_half_after_defences(table, client, party, face):
    face(10)                                                     # goblin 12 fails DC 13; the PC rolls 10+2 too
    sv = ask(client, table, tokens=[party["gob"]["id"], party["pc"]["id"]], dc=12,
             damage={"amount": 8, "type": "fire"}).json()
    assert entry(sv, party["gob"]["id"])["success"] is True     # 12 meets DC 12
    face(1)
    roll(client, table, sv["id"], party["pc"]["id"])             # 3: fails
    hp = {k: v["hp"] for k, v in {t["id"]: t for t in view(client, table, "dm")["tokens"]}.items()}
    r = apply(client, table, sv["id"])
    assert r.status_code == 200
    out = r.json()
    assert entry(out, party["gob"]["id"])["applied"] == 4        # half of 8
    assert entry(out, party["pc"]["id"])["applied"] == 4         # all 8, halved by fire resistance
    after = {t["id"]: t["hp"] for t in view(client, table, "dm")["tokens"]}
    assert after[party["gob"]["id"]] == hp[party["gob"]["id"]] - 4
    assert after[party["pc"]["id"]] == hp[party["pc"]["id"]] - 4
    assert apply(client, table, sv["id"]).status_code == 409    # nothing left to apply
    assert apply(client, table, sv["id"], "player").status_code == 403


def test_apply_waits_for_rolls_only_where_it_must(table, client, party, face):
    sv = ask(client, table, tokens=[party["gob"]["id"], party["pc"]["id"]], damage={"amount": 6}).json()
    out = apply(client, table, sv["id"]).json()                 # the goblin's now, the PC's once rolled
    assert entry(out, party["gob"]["id"])["applied"] is not None and entry(out, party["pc"]["id"])["applied"] is None
    roll(client, table, sv["id"], party["pc"]["id"])
    assert entry(apply(client, table, sv["id"]).json(), party["pc"]["id"])["applied"] is not None


def test_a_save_from_a_template(table, client, party, face):
    t = client.post(f"{table['base']}/scenes/{table['sid']}/templates",
                    json={"shape": "sphere", "origin": [3, 2], "size": 5}, headers=auth(table["tokens"]["dm"])).json()
    sv = ask(client, table, template=t["id"], scene=table["sid"]).json()
    assert sorted(e["token"] for e in sv["entries"]) == sorted(t["hits"]) and t["hits"]
    assert ask(client, table, template="nope", scene=table["sid"]).status_code == 404


def test_saves_are_checked(table, client, party):
    assert ask(client, table, tokens=[party["gob"]["id"]], ability="luck").status_code == 422
    assert ask(client, table, tokens=[party["gob"]["id"]], dc=0).status_code == 422
    assert ask(client, table, tokens=[]).status_code == 422
    assert ask(client, table).status_code == 422                                  # no tokens and no template
    assert ask(client, table, tokens=[99999]).status_code == 404
    assert ask(client, table, tokens=[party["gob"]["id"]], damage={"amount": 5, "type": "sonic"}).status_code == 422


def test_saves_notify_and_can_be_dismissed(table, client, party):
    before = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    sv = ask(client, table, tokens=[party["gob"]["id"]]).json()
    after = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["player"])).json()
    assert len(after) > len(before) and "Fireball" not in str(after[len(before):])
    assert client.delete(f"{table['base']}/saves/{sv['id']}", headers=auth(table["tokens"]["player"])).status_code == 403
    assert client.delete(f"{table['base']}/saves/{sv['id']}", headers=auth(table["tokens"]["dm"])).status_code == 200
    assert view(client, table, "dm")["saves"] == []


def test_rolling_says_the_same_for_hidden_tokens_in_and_out_of_a_save(table, client, party):
    """Review C2: a player can't tell which hidden tokens a save holds."""
    hidden = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    other = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    sv = ask(client, table, tokens=[hidden["id"], party["pc"]["id"]]).json()
    a = roll(client, table, sv["id"], hidden["id"])
    b = roll(client, table, sv["id"], other["id"])
    c = roll(client, table, sv["id"], party["gob"]["id"])                       # visible, not in the save
    assert a.status_code == b.status_code == c.status_code == 403 and a.json() == b.json() == c.json()


def test_a_save_on_hidden_tokens_only_isnt_shown_to_players(table, client, party):
    hidden = add(client, table, kind="monster", monster="goblin", hidden=True).json()
    ask(client, table, tokens=[hidden["id"]], label="Trap", damage={"amount": 9})   # review C4
    assert view(client, table, "player")["saves"] == []
    assert len(view(client, table, "dm")["saves"]) == 1


@pytest.mark.timing
def test_many_saves_load_quickly(table, client, party):
    """Review C3: 20 saves of 50 tokens mustn't make the table slow to load."""
    import time
    client.patch(f"{table['base']}/scenes/{table['sid']}", json={"vision": "dynamic", "light": "dark"},
                 headers=auth(table["tokens"]["dm"]))
    gobs = [add(client, table, kind="monster", monster="goblin", x=i % 9, y=i // 9).json()["id"] for i in range(48)]
    for _ in range(20):
        ask(client, table, tokens=gobs + [party["pc"]["id"]])
    start = time.perf_counter()
    v = view(client, table, "player")
    assert len(v["saves"]) == 20 and time.perf_counter() - start < 2.0


def test_old_saves_drop_off_with_an_event(table, client, party):
    from dmsuite.server.routes import table as TB
    first = ask(client, table, tokens=[party["gob"]["id"]]).json()
    for _ in range(TB.KEEP_SAVES):
        ask(client, table, tokens=[party["gob"]["id"]])
    ids = [x["id"] for x in view(client, table, "dm")["saves"]]
    assert len(ids) == TB.KEEP_SAVES and first["id"] not in ids
    gone = [e for e in client.get(f"{table['base']}/events", headers=auth(table["tokens"]["dm"])).json()
            if e["type"] == "save.removed"]
    assert [e["payload"]["id"] for e in gone] == [first["id"]]                 # review C12
