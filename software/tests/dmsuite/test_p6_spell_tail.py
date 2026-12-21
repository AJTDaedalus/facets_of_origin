"""Phase 6.11 (T6.70-T6.75): casting at targets, damage that comes later, class choices that act, and the
6.2b review's open nits.

Spell and option rules come from structured data: the SRD's own fields, or small tables keyed by SRD slug.
Packs here are invented fixtures. Anything a player mustn't see (a target's AC, a monster's save roll, a
hidden token) is checked over the socket, REST /events and the backlog a new connection gets.
"""
import functools
import json

import pytest

from dmsuite.rules5e import classes as C
from dmsuite.rules5e import packschema as PS
from dmsuite.rules5e import play as P
from dmsuite.rules5e import spell_rules as SR
from dmsuite.rules5e.sheet import Lookup, Sheet, derive
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import d20  # noqa: F401  (fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_events_ws import connect, send
from tests.dmsuite.test_p6_sheet import caster, spells
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)

@functools.lru_cache(maxsize=None)
def _srd():
    from dmsuite.compendium.index import Compendium
    return Compendium.from_srd()


def _srd_lookup():
    return Lookup(_srd())


# --- T6.70: how many targets a spell takes, from data ---------------------------------------------------
def spell(slug):
    from dmsuite.rules5e import core as R
    return next(s for s in R._srd("Spells") if s["index"] == slug)


def test_t670_target_counts_come_from_data():
    assert SR.target_count("fire-bolt", spell("fire-bolt"), 0, 5) == 1
    assert SR.target_count("hold-person", spell("hold-person"), 2, 5) == 1
    assert SR.target_count("hold-person", spell("hold-person"), 4, 7) == 3          # one more per slot above 2nd
    assert SR.target_count("bless", spell("bless"), 1, 1) == 3
    assert SR.target_count("bless", spell("bless"), 3, 5) == 5
    assert SR.target_count("eldritch-blast", spell("eldritch-blast"), 0, 11) == 3    # beams by character level
    assert SR.target_count("scorching-ray", spell("scorching-ray"), 3, 5) == 4
    assert SR.target_count("magic-missile", spell("magic-missile"), 2, 3) == 4       # darts
    assert SR.target_count("fireball", spell("fireball"), 3, 5) == SR.AREA_MAX       # an area: anyone in it


def test_t670_every_table_slug_is_an_srd_spell():
    from dmsuite.rules5e import core as R
    have = {s["index"] for s in R._srd("Spells")}
    assert set(SR.SPELLS) | SR.PLAIN == have and not set(SR.SPELLS) & SR.PLAIN      # every one, and nothing else
    assert SR.repeats("eldritch-blast") and SR.repeats("magic-missile") and not SR.repeats("bless")


def cast(client, tb, role, **body):
    ws, sock, _ = connect(client, tb["tokens"][role], tb["cid"])
    try:
        return send(sock, {"type": "cast", "cid": "c", **body})
    finally:
        ws.__exit__(None, None, None)


def evs(client, tb, role, kind=None):
    got = client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()
    return [e for e in got if kind is None or e["type"] == kind]


def backlog(client, tb, role):
    ws, sock, welcome = connect(client, tb["tokens"][role], tb["cid"])
    ws.__exit__(None, None, None)
    return welcome["events"]


def sheet_of(client, tb, c):
    return client.get(f"{tb['base']}/characters/{c['id']}", headers=auth(tb["tokens"]["dm"])).json()


@pytest.fixture
def goblins(table, client):
    return [add(client, table, kind="monster", monster="goblin", x=3 + i, y=3).json() for i in range(3)]


@pytest.fixture
def wizard(table, client):
    t, cid = table["tokens"], table["cid"]
    c = create(client, t, cid, caster("wizard", 5, spells=spells("fire-bolt", "magic-missile", "fireball",
                                                                    "hold-person", "scorching-ray", "acid-arrow")))
    tok = add(client, table, kind="pc", character=c["id"], x=1, y=1).json()
    return {**c, "token": tok}


def test_t670_an_attack_spell_rolls_once_per_target_and_hides_the_ac(table, client, goblins, wizard, d20):
    d20(14)                                   # 14 + 7 = 21 hits a goblin's AC 15
    got = cast(client, table, "player", char=wizard["id"], spell="scorching-ray", level=2,
               targets=[goblins[0]["id"], goblins[1]["id"]])
    assert got["type"] == "ack", got
    gm = [e["payload"] for e in evs(client, table, "dm", "roll")]
    assert [r["card"]["target_id"] for r in gm] == [goblins[0]["id"], goblins[1]["id"], goblins[0]["id"]]
    assert all(r["card"]["hit"] is True and r["card"]["ac"] == 15 for r in gm)
    assert sheet_of(client, table, wizard)["sheet"]["slots_used"] == [0, 1, 0]
    for seen in ([e["payload"] for e in evs(client, table, "player", "roll")],
                 [e["payload"] for e in backlog(client, table, "player") if e["type"] == "roll"]):
        assert len(seen) == 3 and all("ac" not in r["card"] and r["card"]["hit"] is True for r in seen)
    ws, sock, _ = connect(client, table["tokens"]["player"], table["cid"])     # the live copy, too
    try:
        sock.send_json({"type": "cast", "cid": "x", "char": wizard["id"], "spell": "fire-bolt",
                        "targets": [goblins[2]["id"]]})
        live, reply = None, None
        while reply is None:
            m = sock.receive_json()
            if m["type"] == "event" and m["event"]["type"] == "roll":
                live = m["event"]["payload"]
            elif m["type"] in ("ack", "error") and m.get("cid") == "x":
                reply = m
        assert reply["type"] == "ack", reply
        assert live["card"]["target_id"] == goblins[2]["id"] and "ac" not in live["card"]
    finally:
        ws.__exit__(None, None, None)


def test_t670_too_many_or_unseen_targets_are_refused_before_the_slot(table, client, goblins, wizard):
    hidden = add(client, table, kind="monster", monster="goblin", x=6, y=6, hidden=True).json()
    got = cast(client, table, "player", char=wizard["id"], spell="hold-person", level=2,
               targets=[goblins[0]["id"], goblins[1]["id"]])
    assert got["type"] == "error" and "1 target" in got["message"]
    got = cast(client, table, "player", char=wizard["id"], spell="hold-person", level=2, targets=[hidden["id"]])
    assert got["type"] == "error" and "no such target" in got["message"]
    got = cast(client, table, "player", char=wizard["id"], spell="hold-person", level=2,
               targets=[goblins[0]["id"], goblins[0]["id"]])
    assert got["type"] == "error"                            # one creature once, unless beams or darts
    for bad in ("x", [True], [0.5], list(range(1, 60))):
        assert cast(client, table, "player", char=wizard["id"], spell="fire-bolt", targets=bad)["type"] == "error"
    assert sheet_of(client, table, wizard)["sheet"]["slots_used"] in ([], [0, 0, 0], [0, 0])
    # a GM may aim at a hidden token
    assert cast(client, table, "dm", char=wizard["id"], spell="hold-person", level=3,
                targets=[hidden["id"], goblins[0]["id"]])["type"] == "ack"


def test_t670_a_save_spell_asks_the_targets_save(table, client, goblins, wizard):
    got = cast(client, table, "player", char=wizard["id"], spell="fireball", level=3,
               targets=[g["id"] for g in goblins[:2]] + [wizard["token"]["id"]])
    assert got["type"] == "ack", got
    st = client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).json()
    sv = st["saves"][-1]
    assert sv["ability"] == "dex" and sv["dc"] == 14 and sv["half"] is True
    assert sv["damage"]["type"] == "fire" and sv["damage"]["magical"] is True and sv["damage"]["amount"] >= 8
    assert "Fireball" in sv["label"]
    mons = [e for e in sv["entries"] if e["kind"] == "monster"]
    pc = next(e for e in sv["entries"] if e["kind"] == "pc")
    assert len(mons) == 2 and all(e["roll"] is not None for e in mons) and pc["roll"] is None
    # no damage card: the save carries it, and the GM applies it
    assert not [e for e in evs(client, table, "dm", "roll")]
    pv = client.get(f"{table['base']}/table", headers=auth(table["tokens"]["player"])).json()["saves"][-1]
    pm = [e for e in pv["entries"] if e["kind"] == "monster"]
    assert pm and all("roll" not in e and "bonus" not in e for e in pm)          # a monster's numbers stay hidden
    assert "roll" not in pv["damage"] and next(e for e in pv["entries"] if e["kind"] == "pc")["can_roll"] is True
    for e in evs(client, table, "player") + backlog(client, table, "player"):
        assert e["type"] != "save.changed" and "bonus" not in json.dumps(e["payload"])
    # the player rolls their own save through the existing route
    r = client.post(f"{table['base']}/saves/{sv['id']}/roll", json={"token": wizard["token"]["id"]},
                    headers=auth(table["tokens"]["player"]))
    assert r.status_code == 200, r.text


def test_t670_a_hidden_target_stays_hidden_from_players(table, client, wizard, d20):
    hidden = add(client, table, kind="monster", monster="goblin", x=6, y=6, hidden=True).json()
    d20(14)
    assert cast(client, table, "dm", char=wizard["id"], spell="fire-bolt", targets=[hidden["id"]])["type"] == "ack"
    assert cast(client, table, "dm", char=wizard["id"], spell="fireball", level=3, targets=[hidden["id"]])["type"] == "ack"
    for seen in (evs(client, table, "player"), backlog(client, table, "player")):
        text = json.dumps([e["payload"] for e in seen])
        assert "target" not in text and '"hit"' not in text and "Goblin" not in text
    assert client.get(f"{table['base']}/table", headers=auth(table["tokens"]["player"])).json().get("saves") in (None, [])


def test_t670_a_save_spell_with_no_damage_asks_the_save_only(table, client, goblins, wizard):
    assert cast(client, table, "player", char=wizard["id"], spell="hold-person", level=2,
                targets=[goblins[0]["id"]])["type"] == "ack"
    sv = client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).json()["saves"][-1]
    assert sv["ability"] == "wis" and sv["damage"] is None and sv["half"] is False
    assert sheet_of(client, table, wizard)["sheet"]["concentration"] == "Hold Person"


def test_t670_darts_spread_over_the_targets(table, client, goblins, wizard, d20):
    d20(2)
    got = cast(client, table, "player", char=wizard["id"], spell="magic-missile", level=1,
               targets=[goblins[0]["id"], goblins[1]["id"]])
    assert got["type"] == "ack", got
    rolls = [e["payload"] for e in evs(client, table, "dm", "roll")]
    assert [(r["card"]["target_id"], r["expr"]) for r in rolls] == [(goblins[0]["id"], "2d4+2"), (goblins[1]["id"], "1d4+1")]
    assert all(r["card"]["kind"] == "damage" and r["card"]["type"] == "force" for r in rolls)


def test_t670_without_targets_a_cast_is_as_before(table, client, wizard, d20):
    assert cast(client, table, "player", char=wizard["id"], spell="fireball", level=3)["type"] == "ack"
    roll = evs(client, table, "dm", "roll")[-1]["payload"]
    assert roll["expr"] == "8d6" and roll["card"]["kind"] == "damage" and roll["card"]["dc"] == 14
    assert not client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).json().get("saves")


def test_t670_spell_rows_say_how_many_targets(table, client, wizard):
    rows = {r["slug"]: r for r in sheet_of(client, table, wizard)["derived"]["spells"]}
    assert rows["hold-person"]["targets"] == {"2": 1, "3": 2}
    assert rows["fire-bolt"]["targets"] == {"0": 1} and rows["magic-missile"]["repeat"] is True
    assert rows["fireball"]["targets"]["3"] == SR.AREA_MAX and rows["hold-person"]["repeat"] is False


# --- T6.72: damage that comes later ---------------------------------------------------------------------
@pytest.fixture
def druid(table, client):
    t, cid = table["tokens"], table["cid"]
    return create(client, t, cid, caster("druid", 5, name="Fen", spells=spells("moonbeam", "flaming-sphere")))


def test_t672_moonbeam_rolls_nothing_at_cast_and_its_later_damage_is_upcast(table, client, druid):
    assert cast(client, table, "player", char=druid["id"], spell="moonbeam", level=3)["type"] == "ack"
    assert not evs(client, table, "dm", "roll")
    note = evs(client, table, "player", "note")[-1]["payload"]
    later = note["spell"]["later"]
    assert later["expr"] == "3d10" and later["type"] == "radiant" and later["save"] == "con" and later["half"] is True
    assert later["dc"] == 13 and later["when"]
    assert note["char"] == druid["id"] and "Moonbeam" in note["text"]
    assert sheet_of(client, table, druid)["sheet"]["concentration"] == "Moonbeam"


def test_t672_a_later_spell_with_targets_asks_no_save_at_cast(table, client, druid, goblins):
    assert cast(client, table, "player", char=druid["id"], spell="moonbeam", level=2,
                targets=[goblins[0]["id"]])["type"] == "ack"
    assert not client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).json().get("saves")


def test_t672_flaming_sphere_has_its_save_from_the_table(table, client, druid):
    assert cast(client, table, "player", char=druid["id"], spell="flaming-sphere", level=2)["type"] == "ack"
    later = evs(client, table, "player", "note")[-1]["payload"]["spell"]["later"]
    assert later["expr"] == "2d6" and later["save"] == "dex" and later["type"] == "fire"


def test_t672_acid_arrow_rolls_now_and_later(table, client, wizard, goblins, d20):
    d20(15)
    assert cast(client, table, "player", char=wizard["id"], spell="acid-arrow", level=3,
                targets=[goblins[0]["id"]])["type"] == "ack"
    roll = evs(client, table, "player", "roll")[-1]["payload"]
    assert roll["card"]["kind"] == "attack" and roll["card"]["damage"][0]["expr"] == "5d4"
    assert roll["card"]["spell"]["later"]["expr"] == "3d4"


def test_t672_later_damage_rules():
    got = SR.later("spirit-guardians", spell("spirit-guardians"), 4, 2)
    assert got["expr"] == "4d8" and got["type"] == "radiant" and got["save"] == "wis"
    assert SR.later("fireball", spell("fireball"), 3, 3) is None
    assert SR.damage_now("moonbeam") is False and SR.damage_now("wall-of-fire") is True
    assert SR.damage_now("fireball") is True


# --- T6.73: fighting styles that act ---------------------------------------------------------------------
def styled(style, cls="fighter", **extra):
    feature = "fighter-fighting-style" if cls == "fighter" else f"{cls}-fighting-style"
    choice = f"fighter-fighting-style-{style}" if cls == "fighter" else f"fighting-style-{style}"
    sheet = {**FIGHTER, "classes": [{"cls": cls, "level": 2}], "abilities": {**FIGHTER["abilities"]},
             "choices": [{"cls": cls, "level": 2 if cls != "fighter" else 1, "feature": feature, "choice": choice}],
             **extra}
    return derive(Sheet.model_validate(sheet), _srd_lookup())


def row(d, slug):
    return next(a for a in d["attacks"] if a["slug"] == slug)


def test_t673_defense_and_archery_still_count():
    plain = derive(Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 2}]}), _srd_lookup())
    assert styled("defense")["ac"] == plain["ac"] + 1
    assert row(styled("archery"), "longbow")["to_hit"] == row(plain, "longbow")["to_hit"] + 2


def test_t673_dueling_adds_two_to_one_handed_melee():
    plain = derive(Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 2}]}), _srd_lookup())
    d = styled("dueling", weapons=[{"slug": "longsword"}, {"slug": "greatsword"}, {"slug": "longbow"}])
    assert row(plain, "longsword")["damage"] == "1d8+3" and row(d, "longsword")["damage"] == "1d8+5"
    assert any("Dueling" in n for n in row(d, "longsword")["notes"])
    assert row(d, "greatsword")["damage"] == "2d6+3" and row(d, "longbow")["damage"] == "1d8+2"
    assert d["versatile"]["longsword"] == "1d10+3"                       # two hands: no Dueling
    paladin = styled("dueling", cls="paladin")
    assert row(paladin, "longsword")["damage"] == "1d8+5"


def test_t673_great_weapon_fighting_rerolls_ones_and_twos():
    d = styled("great-weapon-fighting", weapons=[{"slug": "greatsword"}, {"slug": "longsword"}, {"slug": "handaxe"}])
    assert row(d, "greatsword")["damage"] == "2d6r2+3" and any("1s and 2s" in n for n in row(d, "greatsword")["notes"])
    assert row(d, "longsword")["damage"] == "1d8+3" and d["versatile"]["longsword"] == "1d10r2+3"
    assert row(d, "handaxe")["damage"] == "1d6+3"
    from dmsuite.rules5e.dice import roll
    roll(row(d, "greatsword")["damage"])


def test_t673_two_weapon_fighting_and_the_off_hand():
    two = [{"slug": "shortsword"}, {"slug": "scimitar"}, {"slug": "longsword"}]
    plain = derive(Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 2}], "weapons": two}),
                   _srd_lookup())
    assert row(plain, "shortsword")["offhand"] == "1d6" and "offhand" not in row(plain, "longsword")
    d = styled("two-weapon-fighting", weapons=two)
    assert row(d, "shortsword")["offhand"] == "1d6+3" and row(d, "scimitar")["offhand"] == "1d6+3"
    weak = derive(Sheet.model_validate({**FIGHTER, "classes": [{"cls": "fighter", "level": 2}], "weapons": two,
                                        "abilities": {**FIGHTER["abilities"], "str": 8, "dex": 8}}), _srd_lookup())
    assert row(weak, "shortsword")["offhand"] == "1d6-1"                  # a penalty still applies


def test_t673_protection_is_a_reaction_reminder():
    d = styled("protection")
    r = d["reactions"]
    assert len(r) == 1 and r[0]["name"] == "Protection" and "disadvantage" in r[0]["text"] and r[0]["ready"] is True
    assert styled("protection", shield=False)["reactions"][0]["ready"] is False
    assert styled("defense")["reactions"] == []


# --- T6.74: maneuvers from packs ---------------------------------------------------------------------------
MANEUVER_CLASS = {
    "kind": "subclass", "slug": "test-tactician", "name": "Test Tactician",
    "data": {"class": "fighter", "resources": [{"id": "tactic-dice", "name": "Tactic Dice", "max": {3: 4, 7: 5},
                                                "refill": "short", "die": {3: "d8", 10: "d10"}}],
             "features": [{"level": 3, "name": "Tactics", "slug": "test-tactics",
                           "choose": {"count": {3: 2, 7: 3}, "options": [
                               {"name": "Shove Strike", "slug": "shove-strike",
                                "effect": {"spends": "tactic-dice", "adds": "damage"}},
                               {"name": "Sure Aim", "slug": "sure-aim", "effect": {"spends": "tactic-dice", "adds": "attack"},
                                "desc": "Add the die to an attack roll."},
                               {"name": "Steady Breath", "slug": "steady-breath",
                                "effect": {"spends": "tactic-dice", "adds": "roll"}},
                               {"name": "Plain Trick", "slug": "plain-trick"}]}}]},
}


def test_t674_the_schema_takes_an_option_effect():
    assert PS.problems("subclass", MANEUVER_CLASS["data"]) == []
    assert PS.unknown_keys("subclass", MANEUVER_CLASS["data"]) == []
    bad = json.loads(json.dumps(MANEUVER_CLASS["data"]))
    opts = bad["features"][0]["choose"]["options"]
    opts[0]["effect"] = {"spends": "Tactic Dice!", "adds": "everything"}
    opts[1]["effect"] = {"armored_ac": "lots"}
    opts[2]["effect"] = "strong"
    got = " ".join(PS.problems("subclass", bad))
    assert "spends" in got and "adds" in got and "armored_ac" in got and "effect" in got
    bad2 = json.loads(json.dumps(MANEUVER_CLASS["data"]))
    bad2["features"][0]["choose"]["options"][0]["effect"]["sepnds"] = "x"
    assert any("sepnds" in w for w in PS.unknown_keys("subclass", bad2))


def test_t674_srd_styles_have_effects():
    eff = C.option_effect("fighter-fighting-style-dueling", None)
    assert eff == {"one_hand_damage": 2}
    assert C.option_effect("fighting-style-great-weapon-fighting", None) == {"reroll_below": 3}
    assert C.option_effect("fighter-fighting-style-protection", None)["reaction"] is True
    assert C.option_effect("skill-stealth", None) is None


@pytest.fixture
def tactician(world, client, campaigns_root):
    from tests.dmsuite.test_p6_packs import write_pack
    write_pack(campaigns_root / "vale", [MANEUVER_CLASS], name="tactics")
    t, cid = world["tokens"], world["cid"]
    sheet = {**FIGHTER, "classes": [{"cls": "fighter", "level": 3, "subclass": "test-tactician"}],
             "choices": [{"cls": "fighter", "level": 3, "feature": "test-tactics", "choice": "sure-aim"},
                         {"cls": "fighter", "level": 3, "feature": "test-tactics", "choice": "shove-strike"}]}
    return create(client, t, cid, sheet)


def test_t674_maneuvers_show_with_their_die(world, client, tactician):
    m = {x["slug"]: x for x in tactician["derived"]["maneuvers"]}
    assert set(m) == {"sure-aim", "shove-strike"}
    assert m["sure-aim"]["die"] == "d8" and m["sure-aim"]["left"] == 4 and m["sure-aim"]["adds"] == "attack"
    assert m["shove-strike"]["adds"] == "damage" and m["sure-aim"]["text"] == "Add the die to an attack roll."
    assert m["sure-aim"]["resource_name"] == "Tactic Dice"


def test_t674_using_a_maneuver_spends_a_die_and_is_refused_at_none(world, client, tactician):
    t, cid = world["tokens"], world["cid"]
    u = f"/api/campaigns/{cid}/characters/{tactician['id']}/maneuvers/sure-aim"
    for left in (3, 2, 1, 0):
        r = client.post(u, headers=auth(t["player"]))
        assert r.status_code == 200, r.text
        assert next(x for x in r.json()["derived"]["maneuvers"] if x["slug"] == "sure-aim")["left"] == left
    r = client.post(u, headers=auth(t["player"]))
    assert r.status_code == 409 and "Tactic Dice" in r.json()["detail"]
    notes = [e["payload"]["text"] for e in client.get(f"/api/campaigns/{cid}/events", headers=auth(t["dm"])).json()
             if e["type"] == "note"]
    assert any("uses Sure Aim" in n and "d8" in n for n in notes)
    assert client.post(f"/api/campaigns/{cid}/characters/{tactician['id']}/maneuvers/plain-trick",
                       headers=auth(t["player"])).status_code == 404
    assert client.post(u, headers=auth(t["spectator"])).status_code == 403
    # a short rest gives the dice back, by the resource's refill
    assert client.post(f"/api/campaigns/{cid}/rest", json={"kind": "short", "chars": [tactician["id"]]},
                       headers=auth(t["dm"])).status_code == 200
    got = client.get(f"/api/campaigns/{cid}/characters/{tactician['id']}", headers=auth(t["dm"])).json()
    assert next(x for x in got["derived"]["maneuvers"] if x["slug"] == "sure-aim")["left"] == 4


# --- T6.75: the 6.2b nits (P10 here; P5, P6 and P8 in the browser flow) -----------------------------------
def test_t675_p10_a_codm_hears_of_role_changes_and_removals(world, client):
    t, cid = world["tokens"], world["cid"]
    members = {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}
    co_ws, co, _ = connect(client, t["codm"], cid)
    pl_ws, pl, _ = connect(client, t["player"], cid)
    try:
        assert client.patch(f"/api/campaigns/{cid}/members/{members['spectator_user']}", json={"role": "player"},
                            headers=auth(t["dm"])).status_code == 200
        got = co.receive_json()
        assert got == {"type": "member", "user_id": members["spectator_user"], "username": "spectator_user", "role": "player"}
        assert client.delete(f"/api/campaigns/{cid}/members/{members['spectator_user']}",
                             headers=auth(t["dm"])).status_code == 200
        assert co.receive_json() == {"type": "member.gone", "user_id": members["spectator_user"]}
        pl.send_json({"type": "ping"})
        assert pl.receive_json()["type"] == "pong"          # a player's socket hears neither
        evs = client.get(f"/api/campaigns/{cid}/events", headers=auth(t["dm"])).json()
        assert not [e for e in evs if "member" in e["type"]]
    finally:
        co_ws.__exit__(None, None, None)
        pl_ws.__exit__(None, None, None)
