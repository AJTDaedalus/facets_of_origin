"""Phase 6.10 (T6.61-T6.64): creatures that can't be surprised, rests that recharge monsters, monster spell
slots, and deleting a campaign with every row it owns.

Monster and class content here is SRD 5.1 (CC BY 4.0). The "can't be surprised" feat and class feature come
from invented fixture pack entries; characters are invented fixtures."""
import re
from pathlib import Path

import pytest
import sqlalchemy as sa
import yaml

from dmsuite.compendium.index import Compendium
from dmsuite.compendium.packs import PackStore
from dmsuite.rules5e import classes as C
from dmsuite.rules5e import monsters as MO
from dmsuite.rules5e import packschema as PS
from dmsuite.rules5e.sheet import Lookup, Sheet, derive
from dmsuite.storage import models as M

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_initiative import ini
from tests.dmsuite.test_p6_combat_open import entries, faces, h, mop, notes, seen_by, tok  # noqa: F401  (faces)
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (fixture)

SOFTWARE = Path(__file__).resolve().parents[2]

ALERT = {"kind": "feat", "slug": "fixture-alert", "name": "Fixture Alert", "data": {
    "desc": ["Fixture feat: can't be surprised."], "no_surprise": True}}
SENTRY = {"kind": "class", "slug": "test-sentry", "name": "Test Sentry", "data": {
    "hit_die": 10, "saves": ["con", "wis"], "subclass_level": 3, "asi_levels": [4],
    "features": [{"level": 1, "name": "Fixture Watch", "desc": "A fixture feature.", "no_surprise": True},
                 {"level": 2, "name": "Fixture Pounce", "desc": "Another.", "initiative_advantage": True}]}}
ABIL = {"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 8}


def write_pack(folder: Path, entries=(ALERT, SENTRY)):
    packs = folder / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture-tail.yaml").write_text(yaml.safe_dump({"pack": "fixture-tail", "audience": "all",
                                                             "entries": list(entries)}), encoding="utf-8", newline="\n")


@pytest.fixture
def look(tmp_path):
    write_pack(tmp_path)
    store = PackStore()
    store.ensure(1, tmp_path)
    assert all(not s["errors"] and not s["warnings"] for s in store.status[1]), store.status[1]
    return Lookup(Compendium.from_srd(), store, 1)


def sheet(classes, **extra):
    return Sheet.model_validate({**FIGHTER, "name": "Tess", "classes": classes, "armor": None, "shield": False,
                                 "weapons": [], "abilities": dict(ABIL), "saves": [], **extra})


ALERTED = {**FIGHTER, "classes": [{"cls": "fighter", "level": 4}],
           "advances": [{"cls": "fighter", "level": 4, "feat": "fixture-alert"}]}
BARBARIAN = {**FIGHTER, "name": "Brak", "classes": [{"cls": "barbarian", "level": 7}], "armor": None, "shield": False,
             "saves": ["str", "con"]}


# === T6.61: creatures that can't be surprised ===========================================================
def test_t661_the_schema_takes_the_flags_and_refuses_other_shapes():
    assert PS.problems("feat", ALERT["data"]) == []
    assert PS.unknown_keys("feat", ALERT["data"]) == []
    assert PS.problems("class", SENTRY["data"]) == []
    assert PS.unknown_keys("class", SENTRY["data"]) == []
    assert PS.problems("feat", {"no_surprise": "yes"}) == ["no_surprise must be true or false"]
    assert PS.problems("feat", {"initiative_advantage": 1}) == ["initiative_advantage must be true or false"]
    bad = PS.problems("class", {"features": [{"level": 1, "name": "X", "no_surprise": "always"}]})
    assert bad == ["features[1].no_surprise must be true or false"]


def test_t661_feral_instinct_is_structured_srd_data():
    rows = {f["slug"]: f for f in C.class_rules("barbarian")["features"]}
    assert rows["feral-instinct"]["initiative_advantage"] is True
    assert rows["feral-instinct"]["surprise_rage"] is True
    assert "no_surprise" not in rows["feral-instinct"]
    assert not any(f.get("no_surprise") for f in rows.values())


def test_t661_the_derived_sheet_says_who_cant_be_surprised(look):
    d = derive(sheet([{"cls": "fighter", "level": 4}], advances=[{"cls": "fighter", "level": 4, "feat": "fixture-alert"}]), look)
    assert d["surprise"] == {"immune": ["Fixture Alert"], "rage": []}
    d = derive(sheet([{"cls": "test-sentry", "level": 2}]), look)
    assert d["surprise"] == {"immune": ["Fixture Watch"], "rage": []}
    assert d["roll_modes"]["initiative"] == {"mode": "adv", "why": "Fixture Pounce"}
    d = derive(sheet([{"cls": "fighter", "level": 4}]), look)
    assert d["surprise"] == {"immune": [], "rage": []}
    assert d["roll_modes"]["initiative"] == {"mode": None, "why": ""}


def test_t661_feral_instinct_comes_at_level_7_and_poison_cancels_its_advantage(look):
    assert derive(sheet([{"cls": "barbarian", "level": 6}]), look)["roll_modes"]["initiative"]["mode"] is None
    d = derive(sheet([{"cls": "barbarian", "level": 7}]), look)
    assert d["roll_modes"]["initiative"] == {"mode": "adv", "why": "Feral Instinct"}
    assert d["surprise"] == {"immune": [], "rage": ["Feral Instinct"]}
    d = derive(sheet([{"cls": "barbarian", "level": 7}], conditions=["poisoned"]), look)
    assert d["roll_modes"]["initiative"] == {"mode": None, "why": "Feral Instinct and poisoned cancel"}


@pytest.fixture
def ambush(table, client, campaigns_root):
    """Aria (the player's, with the fixture Alert feat), Bram (the player's, a plain fighter) and Brak (a level
    7 barbarian), against two goblins, all in the initiative."""
    write_pack(campaigns_root / "vale")
    t = table["tokens"]
    made = [create(client, t, table["cid"], s) for s in (ALERTED, {**FIGHTER, "name": "Bram"}, BARBARIAN)]
    pcs = [add(client, table, kind="pc", character=c["id"], x=1, y=1 + i).json() for i, c in enumerate(made)]
    g1 = add(client, table, kind="monster", monster="goblin", x=6, y=6).json()
    g2 = add(client, table, kind="monster", monster="goblin", x=7, y=6).json()
    tr = ini(client, table, "dm", "add", {"tokens": [p["id"] for p in pcs] + [g1["id"], g2["id"]]}).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    for tid, n in ((g1["id"], 19), (pcs[0]["id"], 16), (pcs[1]["id"], 14), (pcs[2]["id"], 12), (g2["id"], 3)):
        ini(client, table, "dm", "set", {"entry": ids[tid], "init": n})
    return {"aria": pcs[0], "bram": pcs[1], "brak": pcs[2], "g1": g1, "g2": g2, "ids": ids}


def marks(client, tb):
    return {e["name"]: e.get("surprised") for e in entries(client, tb) if e.get("surprised")}


def test_t661_rolled_surprise_never_marks_a_creature_that_cant_be_surprised(table, client, ambush, faces):
    faces(20, 20)                                    # 26 each: no one notices the goblins
    r = ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    assert r.status_code == 200, r.text
    assert "Aria" not in marks(client, table)
    line = next(n for n in notes(client, table, "dm") if n.startswith("Surprise"))
    assert "Aria (passive Perception 13): can't be surprised (Fixture Alert)" in line
    assert "Bram (passive Perception 13): surprised" in line
    assert "Brak (passive Perception 14): surprised" in line
    assert not any("Aria is caught by surprise" in n for n in notes(client, table, "player"))


def test_t661_the_side_toggle_skips_a_creature_that_cant_be_surprised(table, client, ambush):
    assert ini(client, table, "dm", "surprise", {"side": "party", "on": True}).status_code == 200
    got = marks(client, table)
    assert "Aria" not in got and got["Bram"] is True and got["Brak"] == "rage"
    assert any("Aria can't be surprised (Fixture Alert)" in n for n in notes(client, table, "dm"))


def test_t661_a_surprised_barbarian_with_feral_instinct_keeps_the_turn_with_a_note(table, client, ambush, faces):
    faces(20, 20)
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    assert marks(client, table)["Brak"] == "rage"
    ids = ambush["ids"]
    tr = ini(client, table, "dm", "next").json()          # goblin 1 to Aria
    assert tr["current"] == ids[ambush["aria"]["id"]]
    tr = ini(client, table, "dm", "next").json()          # Bram is surprised: his turn passes to Brak
    assert tr["current"] == ids[ambush["brak"]["id"]]
    told = notes(client, table, "player")
    assert "Bram is surprised and loses the first turn" in told
    assert any(n.startswith("Brak is surprised, but has Feral Instinct: entering a rage first lets them act normally")
               for n in told)
    assert not any("Brak is surprised and loses" in n for n in told)
    assert "Brak" not in marks(client, table)


def test_t661_players_learn_nothing_of_the_goblins(table, client, ambush, faces):
    faces(20, 20)
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "Fixture Alert" not in seen and "passive Perception" not in seen and "Stealth" not in seen


def test_t661_the_tracker_rolls_a_pc_from_the_sheet_with_feral_instinct(table, client, ambush, faces):
    brak = ambush["ids"][ambush["brak"]["id"]]
    ini(client, table, "dm", "remove", {"entry": brak})          # added again, so it has no number yet
    tr = ini(client, table, "dm", "add", {"tokens": [ambush["brak"]["id"]]}).json()
    brak = next(e["id"] for e in tr["entries"] if e.get("token") == ambush["brak"]["id"])
    faces(4, 17)                                          # advantage keeps the 17; Dex 14 gives +2
    r = ini(client, table, "player", "roll", {"who": brak})
    assert r.status_code == 200, r.text
    got = next(e for e in entries(client, table) if e["id"] == brak)
    assert got["init"] == 19


def test_t661_the_tracker_adds_a_feats_initiative_bonus(table, client, campaigns_root, faces):
    write_pack(campaigns_root / "vale", [ALERT, {"kind": "feat", "slug": "fixture-quick", "name": "Fixture Quick",
                                                 "data": {"initiative": 5}}])
    quick = {**FIGHTER, "classes": [{"cls": "fighter", "level": 4}],
             "advances": [{"cls": "fighter", "level": 4, "feat": "fixture-quick"}]}
    pc = add(client, table, kind="pc", character=create(client, table["tokens"], table["cid"], quick)["id"]).json()
    tr = ini(client, table, "dm", "add", {"tokens": [pc["id"]]}).json()
    faces(10)
    ini(client, table, "player", "roll", {"who": tr["entries"][0]["id"]})
    assert entries(client, table)[0]["init"] == 17                         # 10 + Dex 2 + 5


# === T6.62: rests recharge monsters =====================================================================
def test_t662_rest_recharge_is_read_from_the_data():
    f = MO.features(Compendium.from_srd().get("monster", "octopus")["data"])
    assert (f["actions"]["Ink Cloud"]["uses"], f["actions"]["Ink Cloud"]["rest"]) == (1, "short")
    assert MO.features(Compendium.from_srd().get("monster", "adult-red-dragon")["data"])["actions"]["Fire Breath"]["rest"] is None
    f = MO.features({"actions": [{"name": "Howl (Recharges after a Long Rest)", "desc": "x"},
                                 {"name": "Shriek (Recharges after a Short or Long Rest)", "desc": "x"}]})
    howl = f["actions"]["Howl (Recharges after a Long Rest)"]
    assert (howl["uses"], howl["rest"]) == (1, "long")
    assert f["actions"]["Shriek (Recharges after a Short or Long Rest)"]["rest"] == "short"


def test_t662_a_short_rest_readies_recharge_and_rest_uses_but_not_the_day():
    srd = Compendium.from_srd()
    dragon = MO.features(srd.get("monster", "adult-red-dragon")["data"])
    st = MO.use(None, dragon, "Fire Breath")
    st = MO.use(st, dragon, "Legendary Resistance")
    st = MO.use(st, dragon, "legendary:Tail Attack")
    st = {**st, "exhaustion": 2}
    out = MO.short_rest(st, dragon)
    assert out == {"used": {"Legendary Resistance": 1}, "exhaustion": 2}
    octo = MO.features(srd.get("monster", "octopus")["data"])
    ink = "Ink Cloud"
    assert MO.short_rest(MO.use(None, octo, ink), octo) == {}
    assert MO.long_rest(st) == {"exhaustion": 1}


def test_t662_the_party_short_rest_recharges_monsters(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    octo = add(client, table, kind="monster", monster="octopus", x=4, y=4).json()["id"]
    dragon = add(client, table, kind="monster", monster="adult-red-dragon", x=6, y=4).json()["id"]
    ink = "Ink Cloud"
    assert mop(client, table, octo, op="use", action=ink).status_code == 200
    assert mop(client, table, dragon, op="use", action="Fire Breath").status_code == 200
    assert mop(client, table, dragon, op="use", action="Legendary Resistance").status_code == 200
    r = client.post(f"{table['base']}/rest", json={"kind": "short", "chars": [ch["id"]]}, headers=h(table, "dm"))
    assert r.status_code == 200, r.text
    assert tok(client, table, octo)["monster_state"] == {}
    assert tok(client, table, dragon)["monster_state"] == {"used": {"Legendary Resistance": 1}}
    r = client.post(f"{table['base']}/rest", json={"kind": "long", "chars": [ch["id"]]}, headers=h(table, "dm"))
    assert tok(client, table, dragon)["monster_state"] == {}
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "Ink Cloud" not in seen and "Fire Breath" not in seen and "Legendary Resistance" not in seen


def test_t662_one_token_rests(table, client):
    a = add(client, table, kind="monster", monster="octopus", x=4, y=4).json()["id"]
    b = add(client, table, kind="monster", monster="octopus", x=5, y=4).json()["id"]
    ink = "Ink Cloud"
    for t in (a, b):
        mop(client, table, t, op="use", action=ink)
    r = mop(client, table, a, op="short_rest")
    assert r.status_code == 200, r.text
    assert r.json()["state"] == {}
    assert tok(client, table, b)["monster_state"] == {"used": {ink: 1}}
    assert any(n == "Octopus finishes a short rest" for n in notes(client, table, "dm"))
    mop(client, table, b, op="exhaustion", level=2)
    assert mop(client, table, b, op="long_rest").json()["state"] == {"exhaustion": 1}
    assert mop(client, table, b, op="short_rest", role="player").status_code == 403
    assert "finishes a short rest" not in seen_by(client, table, "player")


# === T6.63: monster spell slots =========================================================================
@pytest.fixture
def mage():
    return MO.features(Compendium.from_srd().get("monster", "mage")["data"])


def test_t663_slots_and_slotted_spells_are_read(mage):
    assert mage["slots"] == {"1": 4, "2": 3, "3": 3, "4": 3, "5": 1}
    fb = mage["spells"]["spell:Fireball"]
    assert (fb["level"], fb["slot"], fb["uses"]) == (3, True, None)
    assert mage["spells"]["spell:Fire Bolt"]["slot"] is False                  # a cantrip costs nothing
    djinni = MO.features(Compendium.from_srd().get("monster", "djinni")["data"])
    assert djinni["slots"] == {} and djinni["spells"]["spell:Wind Walk"]["uses"] == 3
    assert not djinni["spells"]["spell:Wind Walk"].get("slot")


def test_t663_casting_spends_a_slot_and_an_empty_level_is_refused(mage):
    st = None
    for _ in range(3):
        st = MO.use(st, mage, "spell:Fireball")
    assert st == {"slots": {"3": 3}}
    with pytest.raises(MO.Refused, match="no 3rd-level slots left"):
        MO.use(st, mage, "spell:Fireball")
    st = MO.use(st, mage, "spell:Fireball", slot=4)                            # upcast
    assert st == {"slots": {"3": 3, "4": 1}}
    with pytest.raises(MO.Refused, match="Fireball is a 3rd-level spell"):
        MO.use(st, mage, "spell:Fireball", slot=2)
    with pytest.raises(MO.Refused, match="no 6th-level slots"):
        MO.use(st, mage, "spell:Fireball", slot=6)
    with pytest.raises(MO.Refused, match="Fire Bolt is a cantrip"):
        MO.use(st, mage, "spell:Fire Bolt")
    st = MO.undo(st, mage, "spell:Fireball", slot=4)
    assert st == {"slots": {"3": 3}}
    st = MO.undo(st, mage, "slot:3")
    assert st == {"slots": {"3": 2}}
    st = MO.use(st, mage, "slot:1")
    assert st == {"slots": {"3": 2, "1": 1}}
    with pytest.raises(MO.Unknown):
        MO.use(st, mage, "slot:7")
    assert MO.short_rest(st, mage) == st                                       # 2014: slots wait for a long rest
    assert MO.long_rest(st) == {}
    assert MO.undo({}, mage, "slot:2") == {}


@pytest.fixture
def caster(table, client):
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=1, y=1).json()
    m = add(client, table, kind="monster", monster="mage", x=4, y=4).json()
    return {"pc": pc, "mage": m["id"], "char": ch}


def test_t663_the_gm_casts_from_the_block_and_players_learn_nothing(table, client, caster):
    m = caster["mage"]
    r = mop(client, table, m, op="use", action="spell:Fireball")
    assert r.status_code == 200, r.text
    assert r.json()["state"] == {"slots": {"3": 1}}
    assert "Mage: Fireball with a 3rd-level slot (2 of 3 left)" in notes(client, table, "dm")
    assert mop(client, table, m, op="use", action="spell:Cone of Cold").status_code == 200
    r = mop(client, table, m, op="use", action="spell:Cone of Cold")
    assert r.status_code == 409 and "no 5th-level slots left (1 of 1 used)" in r.json()["detail"]
    assert mop(client, table, m, op="use", action="spell:Ice Storm", slot=9).status_code == 409
    assert mop(client, table, m, op="use", action="spell:Fireball", slot=10).status_code == 422
    assert mop(client, table, m, op="undo", action="slot:5").json()["state"] == {"slots": {"3": 1}}
    assert mop(client, table, m, op="use", action="spell:Fireball", role="player").status_code == 403
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        assert "Fireball" not in seen and "slot" not in seen and "Cone of Cold" not in seen


def test_t663_slots_reach_the_gm_with_the_block(table, client, caster):
    r = client.get(f"{table['base']}/tokens/{caster['mage']}/monster", headers=h(table, "dm"))
    assert r.json()["features"]["slots"]["3"] == 3
    assert client.get(f"{table['base']}/tokens/{caster['mage']}/monster", headers=h(table, "player")).status_code == 403


def test_t663_a_long_rest_restores_slots_and_a_short_one_doesnt(table, client, caster):
    m = caster["mage"]
    mop(client, table, m, op="use", action="spell:Fireball")
    mop(client, table, m, op="short_rest")
    assert tok(client, table, m)["monster_state"] == {"slots": {"3": 1}}
    client.post(f"{table['base']}/rest", json={"kind": "short", "chars": [caster["char"]["id"]]}, headers=h(table, "dm"))
    assert tok(client, table, m)["monster_state"] == {"slots": {"3": 1}}
    client.post(f"{table['base']}/rest", json={"kind": "long", "chars": [caster["char"]["id"]]}, headers=h(table, "dm"))
    assert tok(client, table, m)["monster_state"] == {}


def test_t663_slot_and_recharge_state_stay_off_every_players_channel(table, client, caster):
    """Socket, REST /events and backlog pages: a cast, a refusal, a recharge spent and a rest."""
    m = caster["mage"]
    d = add(client, table, kind="monster", monster="adult-red-dragon", x=6, y=3).json()["id"]
    assert mop(client, table, m, op="use", action="spell:Counterspell").status_code == 200
    assert mop(client, table, m, op="use", action="spell:Misty Step", slot=3).status_code == 200
    assert mop(client, table, d, op="use", action="Fire Breath").status_code == 200
    assert mop(client, table, d, op="short_rest").status_code == 200
    assert mop(client, table, m, op="long_rest").status_code == 200
    told = " / ".join(notes(client, table, "dm"))              # the GM is told, so there was something to leak
    for word in ("Counterspell", "Misty Step", "short rest", "long rest"):
        assert word in told, told
    for role in ("player", "spectator"):
        seen = seen_by(client, table, role)
        for secret in ("Counterspell", "Misty Step", "slots", "Fire Breath", "spent", "short rest", "long rest"):
            assert secret not in seen, (role, secret)


# === T6.64: deleting a campaign =========================================================================
KV_PREFIXES_IN_CODE = re.compile(r"f\"([a-z][a-z-]*):\{(?:cid|(?:\w+\.)*campaign_id|c(?:ampaign)?\.id)\}")


def test_t664_every_campaign_key_value_prefix_in_the_code_is_registered():
    found = set()
    for p in (SOFTWARE / "dmsuite").rglob("*.py"):
        if "node_modules" not in p.parts:
            found |= set(KV_PREFIXES_IN_CODE.findall(p.read_text(encoding="utf-8")))
    assert {"timers", "hp-undo", "calendar"} <= found               # the scan sees the code
    assert found <= set(M.CAMPAIGN_KEYS), found - set(M.CAMPAIGN_KEYS)


def rows_of(db, cid: int, scenes: list[int]) -> dict:
    """Every row in every table that belongs to campaign `cid`, by table."""
    out = {}
    with db.engine.connect() as c:
        for t in M.Base.metadata.sorted_tables:
            cols = set(t.c.keys())
            if "campaign_id" in cols:
                out[t.name] = c.execute(sa.select(sa.func.count()).select_from(t).where(t.c.campaign_id == cid)).scalar()
            elif "scene_id" in cols:
                out[t.name] = c.execute(sa.select(sa.func.count()).select_from(t).where(t.c.scene_id.in_(scenes or [-1]))).scalar()
            elif t.name == "kv":
                keys = [k for (k,) in c.execute(sa.select(t.c.key))]
                out[t.name] = sum(1 for k in keys if M.campaign_of_key(k) == cid)
            elif t.name == "campaign":
                out[t.name] = c.execute(sa.select(sa.func.count()).select_from(t).where(t.c.id == cid)).scalar()
            else:
                assert t.name == "user", f"a table this walk doesn't know how to key to a campaign: {t.name}"
    return out


def fill(client, tb, app, campaigns_root):
    """A campaign with something in every table and every kind of KeyValue row."""
    base, t = tb["base"], tb["tokens"]
    ch = create(client, t, tb["cid"], FIGHTER)
    pc = add(client, tb, kind="pc", character=ch["id"]).json()
    gob = add(client, tb, kind="monster", monster="goblin", x=3, y=3).json()
    assert client.post(f"{base}/tokens/{gob['id']}/damage", json={"amount": 2}, headers=auth(t["dm"])).status_code == 200
    assert client.post(f"{base}/timers", json={"label": "Torch", "minutes": 60}, headers=auth(t["dm"])).status_code == 200
    client.post(f"{base}/rest", json={"kind": "short", "chars": [ch["id"]]}, headers=auth(t["dm"]))
    client.put(f"{base}/macros", json=[{"name": "Hit", "expr": "1d8+3"}], headers=auth(t["player"]))
    client.post(f"{base}/invites", json={"role": "player"}, headers=auth(t["dm"]))
    ini(client, tb, "dm", "add", {"tokens": [pc["id"], gob["id"]]})

    def more(s):
        for p in M.CAMPAIGN_KEYS:
            key = f"{p}:{tb['cid']}:9" if p in M.CAMPAIGN_KEYS_WITH_TAIL else f"{p}:{tb['cid']}"
            if s.get(M.KeyValue, key) is None:
                s.add(M.KeyValue(key=key, value="x"))
        uid = tb["members"]["player_user"]
        s.add(M.Reveal(campaign_id=tb["cid"], path="npcs/x.md"))
        s.add(M.PlayerReveal(campaign_id=tb["cid"], user_id=uid, path="npcs/x.md"))
        s.add(M.Explored(scene_id=tb["sid"], user_id=uid, area={}))
        s.add(M.Asset(campaign_id=tb["cid"], hash="f" * 64, mime="image/png", width=1, height=1))
        s.add(M.GameSession(campaign_id=tb["cid"], number=1, title="One"))
        s.add(M.PasswordReset(token_hash="a" * 64, user_id=uid, campaign_id=tb["cid"],
                              expires=M.now()))
    app.state.db.write_sync(more)


def test_t664_deleting_a_campaign_leaves_no_row_keyed_to_it(table, client, app, campaigns_root):
    fill(client, table, app, campaigns_root)
    cid, other = table["cid"], table["cid"] + 1
    # a neighbour whose id shares digits (1 and 10/11) keeps its rows
    app.state.db.write_sync(lambda s: s.add_all([M.KeyValue(key=f"timers:{cid}0", value="keep"),
                                                 M.KeyValue(key=f"macros:{other}:{cid}", value="keep")]))
    before = rows_of(app.state.db, cid, [table["sid"]])
    assert all(n > 0 for n in before.values()), before
    other_before = rows_of(app.state.db, other, [])
    r = client.request("DELETE", f"/api/campaigns/{cid}", json={"confirm": "The Vale"}, headers=h(table, "dm"))
    assert r.status_code == 200, r.text
    assert rows_of(app.state.db, cid, [table["sid"]]) == {k: 0 for k in before}
    assert rows_of(app.state.db, other, []) == other_before
    with app.state.db.session() as s:
        assert s.get(M.KeyValue, f"timers:{cid}0").value == "keep"
        assert s.get(M.KeyValue, f"macros:{other}:{cid}").value == "keep"
        assert s.get(M.KeyValue, "jwt_secret") is not None
    assert (campaigns_root / "vale" / "campaign.yaml").is_file()              # the folder stays on disk


def test_t664_who_may_delete_and_the_confirmation(table, client, campaigns_root):
    base = f"/api/campaigns/{table['cid']}"
    for role in ("codm", "player", "spectator", "outsider"):
        assert client.request("DELETE", base, json={"confirm": "The Vale"}, headers=h(table, role)).status_code == 403
    r = client.request("DELETE", base, json={"confirm": "the vale "}, headers=h(table, "dm"))
    assert r.status_code == 422 and "type the campaign's title" in r.json()["detail"]
    assert client.request("DELETE", base, json={}, headers=h(table, "dm")).status_code == 422
    assert client.request("DELETE", base, json={"confirm": "The Vale"}, headers=h(table, "dm")).status_code == 200
    assert client.get(base, headers=h(table, "dm")).status_code == 403
    assert client.get(base, headers=h(table, "player")).status_code == 403
    # the DM here is the server's admin, who is told it's gone
    assert client.request("DELETE", base, json={"confirm": "The Vale"}, headers=h(table, "dm")).status_code == 404
    # the folder can be registered again, and starts empty
    r = client.post("/api/campaigns", json={"folder": str(campaigns_root / "vale")}, headers=h(table, "dm"))
    assert r.status_code == 200, r.text
    assert client.get(f"/api/campaigns/{r.json()['id']}/characters", headers=h(table, "dm")).json() == []


def test_t664_open_sockets_for_the_campaign_close(table, client):
    from tests.dmsuite.test_events_ws import connect
    ws, sock, _ = connect(client, table["tokens"]["player"], table["cid"])
    try:
        client.request("DELETE", f"/api/campaigns/{table['cid']}", json={"confirm": "The Vale"}, headers=h(table, "dm"))
        msg = sock.receive_json()
        while msg["type"] != "closed":
            msg = sock.receive_json()
        assert "deleted" in msg["reason"]
    finally:
        ws.__exit__(None, None, None)


def test_t664_the_pack_cache_forgets_a_deleted_campaign(table, client, app, campaigns_root):
    write_pack(campaigns_root / "vale")
    assert client.get(f"{table['base']}/compendium/feat/fixture-alert", headers=h(table, "dm")).status_code == 200
    client.request("DELETE", table["base"], json={"confirm": "The Vale"}, headers=h(table, "dm"))
    assert app.state.packs.index.get("feat", "fixture-alert", campaign_id=table["cid"]) is None
    assert table["cid"] not in app.state.packs.signatures


def test_t664_campaign_of_key():
    assert M.campaign_of_key("timers:4") == 4
    assert M.campaign_of_key("hp-undo:4:17") == 4
    assert M.campaign_of_key("journal:12:3:5") == 12
    assert M.campaign_of_key("jwt_secret") is None
    assert M.campaign_of_key("timers:x") is None
    assert M.campaign_of_key("unknown:4") is None


# === review Q1-Q8 ========================================================================================
def drop_campaign(client, tb):
    r = client.request("DELETE", tb["base"], json={"confirm": "The Vale"}, headers=h(tb, "dm"))
    assert r.status_code == 200, r.text


def register_again(client, tb, campaigns_root):
    r = client.post("/api/campaigns", json={"folder": str(campaigns_root / "vale")}, headers=h(tb, "dm"))
    assert r.status_code == 200, r.text
    return r.json()["id"]


def test_q1_to_q3_a_deleted_campaigns_id_is_never_given_out_again(table, client, app, campaigns_root):
    """The cause behind Q1, Q2 and Q3: whatever still remembers the old campaign by id can't reach a new one."""
    with app.state.db.session() as s:
        top = max(s.scalars(sa.select(M.Campaign.id)))
    first = {**table, "base": f"/api/campaigns/{top}"}
    if top != table["cid"]:                       # delete the newest one: its id is what SQLite would reuse
        with app.state.db.session() as s:
            title = s.get(M.Campaign, top).title
        assert client.request("DELETE", first["base"], json={"confirm": title}, headers=h(table, "dm")).status_code == 200
    drop_campaign(client, table)
    # a write that was queued behind the delete (Q3) leaves a row no later campaign picks up
    app.state.db.write_sync(lambda s: s.add(M.KeyValue(key=f"macros:{table['cid']}:1", value="[]")))
    new = register_again(client, table, campaigns_root)
    assert new > max(top, table["cid"])
    again = {**table, "cid": new, "base": f"/api/campaigns/{new}"}
    drop_campaign(client, again)
    assert register_again(client, table, campaigns_root) > new


def test_q1_a_deleted_campaigns_renders_stop_and_say_nothing(tmp_path):
    import asyncio
    import sys
    from dmsuite.table import renders as R
    maps = tmp_path / "maps"
    maps.mkdir()
    for n in ("a", "b", "c"):
        (maps / f"{n}.map.yaml").write_text("x: 1\n", encoding="utf-8", newline="\n")
    said = []

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import time; time.sleep(30)" if recipe.name != "c.map.yaml" else "raise SystemExit(3)"]

    async def go():
        q = R.Renders(timeout=60, memory_mb=0, command=cmd, on_change=lambda cid, job: said.append((cid, job["state"])))
        q.submit(1, tmp_path, "maps/a.map.yaml")
        q.submit(1, tmp_path, "maps/b.map.yaml")
        q.submit(2, tmp_path, "maps/c.map.yaml")
        while q._proc is None:
            await asyncio.sleep(0.02)
        said.clear()
        q.forget(1)
        assert q.jobs(1) == []
        for _ in range(500):                      # the other campaign's job gets its turn at once
            if q.jobs(2)[0]["state"] == "failed":
                break
            await asyncio.sleep(0.02)
        assert q.jobs(2)[0]["state"] == "failed"
        await q.close()
    asyncio.run(go())
    assert {cid for cid, _ in said} == {2}
    assert not list(maps.rglob(".render-*"))


def test_q1_q2_every_cache_keyed_by_campaign_forgets_it(table, client, app):
    client.get(f"{table['base']}/codex", headers=h(table, "dm"))
    client.get(f"{table['base']}/tables", headers=h(table, "dm"))
    hooks = {f.__module__.rsplit(".", 1)[-1] for f in app.state.forget_campaign}
    assert {"codex", "rolltables", "renders"} <= hooks
    cells = [c.cell_contents for f in app.state.forget_campaign if f.__closure__ for c in f.__closure__]
    caches = [c for c in cells if isinstance(c, dict)]
    assert len(caches) >= 3                       # the codex's books and cleared reveals, and the roll tables
    for c in caches:
        c.setdefault(table["cid"], ["npcs/secret-villain"])
    drop_campaign(client, table)
    assert all(table["cid"] not in c for c in caches)


def test_q3_the_delete_checks_the_title_inside_its_write(table, client, app, monkeypatch):
    """The title is read again in the same write as the delete, so a rename in between refuses it."""
    real = app.state.db.write

    async def renamed_first(fn):
        def both(s):
            s.get(M.Campaign, table["cid"]).title = "Another Vale"
            s.flush()
            return fn(s)
        return await real(both)
    monkeypatch.setattr(app.state.db, "write", renamed_first)
    r = client.request("DELETE", table["base"], json={"confirm": "The Vale"}, headers=h(table, "dm"))
    assert r.status_code == 422
    monkeypatch.undo()
    assert client.get(table["base"], headers=h(table, "dm")).status_code == 200


@pytest.mark.parametrize("title", ["V" * 260, "  The\n  Long  Vale \n"])
def test_q4_a_long_or_oddly_spaced_title_can_still_be_deleted(table, client, app, title):
    app.state.db.write_sync(lambda s: setattr(s.get(M.Campaign, table["cid"]), "title", title))
    r = client.request("DELETE", table["base"], json={"confirm": " ".join(title.split())}, headers=h(table, "dm"))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("change,want", [
    ({"conditions": ["stunned"]}, "Brak is surprised and loses the first turn (Feral Instinct needs them not to be stunned)"),
    ({"class_resources_used": {"rage": 4}}, "no rages left"),
])
def test_q5_feral_instinct_needs_a_barbarian_who_can_rage(table, client, app, ambush, faces, change, want):
    def hurt(s):
        ch = s.get(M.Character, s.get(M.Token, ambush["brak"]["id"]).character_id)
        ch.sheet = {**ch.sheet, **change}
    app.state.db.write_sync(hurt)
    faces(20, 20)
    ini(client, table, "dm", "start", {"sneak": "monsters", "check": "individual"})
    ini(client, table, "dm", "next")
    ini(client, table, "dm", "next")
    told = [n for n in notes(client, table, "player") if n.startswith("Brak")]
    assert any(want in n for n in told), told


def test_q6_a_short_rest_keeps_this_rounds_lair_action():
    f = MO.features(Compendium.from_srd().get("monster", "adult-red-dragon")["data"])
    st = {"lair": {"round": 2, "name": "Rumble"}, "lair_was": {"round": 1, "name": "Fog"}, "spent": ["Fire Breath"]}
    assert MO.short_rest(st, f) == {"lair": {"round": 2, "name": "Rumble"}, "lair_was": {"round": 1, "name": "Fog"}}


def test_q7_digit_lookalikes_are_refused_not_crashed_on(table, client, caster):
    assert mop(client, table, caster["mage"], op="use", action="slot:²").status_code in (404, 422)
    assert M.campaign_of_key("timers:²") is None
