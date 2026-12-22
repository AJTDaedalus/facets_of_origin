"""What the independent review of phase 7 found (docs/REVIEW_dmsuite_p7.md): a test for each finding the other phase 7
files don't cover."""
import asyncio

import pytest

from dmsuite import backup as BK
from dmsuite.compendium.packs import MAX_DEPTH, read_pack
from dmsuite.rules5e import encounters as E
from dmsuite.rules5e import play as P
from dmsuite.rules5e.sheet import derive
from dmsuite.server.ws import Conn, Hub
from dmsuite.table.events import Viewer
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_attacks import d20, rolls  # noqa: F401  (a fixture)
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_combat_state import death, state
from tests.dmsuite.test_damage_apply import hurt
from tests.dmsuite.test_p7_desk import RULES, api, goblins, quests, write
from tests.dmsuite.test_p7_first_night import bite
from tests.dmsuite.test_p7_gear import advance, d, left, mage, plain, sheet, srd, wand, worn  # noqa: F401  (fixtures)
from tests.dmsuite.test_quests_calendar import book  # noqa: F401  (a fixture)
from tests.dmsuite.test_saves import face  # noqa: F401  (a fixture)
from tests.dmsuite.test_tokens import add, table  # noqa: F401  (a fixture)


# --- R1 ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("entries", ["[" * 5000 + "]" * 5000, "\n" + "- " * 5000 + "x", "{a: " * 400 + "1" + "}" * 400])
def test_r1_a_deeply_nested_pack_is_refused_and_the_server_lives(tmp_path, entries):
    write(tmp_path / "packs" / "deep.yaml", f"pack: deep\nentries: {entries}\n")
    name, audience, got, errors = read_pack(tmp_path / "packs" / "deep.yaml")
    assert (name, audience, got) == ("deep", "gm", []) and "deep.yaml" in errors[0]


def test_r1_ordinary_nesting_still_loads(tmp_path):
    n = MAX_DEPTH - 10
    write(tmp_path / "packs" / "ok.yaml", "pack: ok\nentries:\n- {kind: rule, slug: r, name: R, data: {desc: d, x: "
          + "[" * n + "]" * n + "}}\n")
    assert [e["slug"] for e in read_pack(tmp_path / "packs" / "ok.yaml")[2]] == ["r"]


def test_n5_a_long_chain_of_aliases_is_refused(tmp_path):
    chain = "".join(f"- &a{i} [*a{i - 1}]\n" if i else "- &a0 [1]\n" for i in range(3000))
    write(tmp_path / "packs" / "chain.yaml", "pack: chain\nspare:\n" + chain
          + "entries:\n- {kind: rule, slug: r, name: R, data: {desc: d, x: *a2999}}\n")
    assert read_pack(tmp_path / "packs" / "chain.yaml")[2:][0] == [] and read_pack(tmp_path / "packs" / "chain.yaml")[3]


# --- R6 ---------------------------------------------------------------------------------------------------------
def test_r6_what_adds_to_saves_adds_to_death_saves(plain):  # noqa: F811
    assert d(plain)["death_save"] == 0
    assert d(plain, worn("cloak-of-protection"), worn("ring-of-protection"))["death_save"] == 2
    monk = derive(sheet((("monk", 14),)), plain)
    assert monk["death_save"] == monk["pb"] == 5                            # Diamond Soul


@pytest.mark.parametrize("items,rolled,want", [((), 9, "failure"), ((worn("cloak-of-protection"),), 9, "success"),
                                               ((worn("cloak-of-protection"),), 1, "two failures")])
def test_r6_the_roll_uses_it(table, client, face, items, rolled, want):  # noqa: F811
    ch = create(client, table["tokens"], table["cid"], {**FIGHTER, "inventory": list(items)})
    pc = add(client, table, kind="pc", character=ch["id"], x=5, y=5).json()
    hurt(client, table, pc["id"], amount=pc["hp"])
    face(rolled)
    assert death(client, table, pc["id"], "dm").json()["result"] == want
    assert state(client, table, pc["id"])["success"] == (1 if want == "success" else 0)


# --- R8 ---------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", [10 ** 400, 10 ** 8, float("inf"), float("nan"), -1, True])
def test_r8_a_wild_number_is_a_named_problem(n):
    with pytest.raises(ValueError):
        E.read_rules({**RULES, "thresholds": {1: [1, 2, 3, n]}})
    with pytest.raises(ValueError):
        E.read_rules({**RULES, "multipliers": {1: 1, 2: n}})


def test_r8_the_list_still_opens(world, client, campaigns_root):
    write(campaigns_root / "vale" / "encounter_rules.yaml", f"thresholds: {{3: [1, 2, 3, {'9' * 401}]}}\n")
    e = goblins(client, world["tokens"], world["cid"])
    assert e["method"]["kind"] == "budget" and "encounter_rules.yaml" in e["method"]["problem"]
    assert api(client, world["tokens"], world["cid"], "GET", "/encounters").status_code == 200


# --- R10 --------------------------------------------------------------------------------------------------------
def test_r10_a_dawn_passed_twice_recharges_once(world, client):  # noqa: F811
    t, cid = world["tokens"], world["cid"]
    advance(client, t, cid, 1440)                                              # past a dawn: the clock starts at 8:00
    c = wand(client, t, cid, used=7)
    advance(client, t, cid, -180)
    advance(client, t, cid, 180)
    assert left(client, t, cid, c) == 0
    advance(client, t, cid, -180)
    advance(client, t, cid, 180 + 1440)                                        # and the next dawn still counts
    assert left(client, t, cid, c) >= 2


def test_r10_a_date_set_well_back_starts_counting_there(world, client):  # noqa: F811
    t, cid = world["tokens"], world["cid"]
    advance(client, t, cid, 1440 * 40)
    c = wand(client, t, cid, used=7)
    advance(client, t, cid, -1440 * 30)
    assert left(client, t, cid, c) == 0
    advance(client, t, cid, 1440)
    assert left(client, t, cid, c) >= 2


def test_n3_going_back_a_day_at_a_time_is_a_new_date_too(world, client):  # noqa: F811
    t, cid = world["tokens"], world["cid"]
    advance(client, t, cid, 1440 * 9)
    c = wand(client, t, cid, used=7)
    for _ in range(5):
        advance(client, t, cid, -1440)
    assert left(client, t, cid, c) == 0
    advance(client, t, cid, 1440 * 2)
    assert left(client, t, cid, c) >= 2


# --- R11 --------------------------------------------------------------------------------------------------------
def test_r11_a_book_folder_away_for_a_moment_keeps_quest_status(book, client, campaigns_root):  # noqa: F811
    t, cid = book["tokens"], book["cid"]
    api(client, t, cid, "PUT", "/quests", json={"path": "wagon", "status": "done"})
    here, away = campaigns_root / "vale" / "book", campaigns_root / "vale" / "away"
    here.rename(away)
    api(client, t, cid, "GET", "/codex-status?refresh=true")
    away.rename(here)
    api(client, t, cid, "GET", "/codex-status?refresh=true")
    assert quests(client, t, cid)["wagon"]["status"] == "done"


# --- R13 --------------------------------------------------------------------------------------------------------
def test_r13_the_gms_half_is_of_the_whole_hit(table, client, d20):  # noqa: F811
    ch = create(client, table["tokens"], table["cid"], {**FIGHTER, "resistances": ["fire"]})
    pc = add(client, table, kind="pc", character=ch["id"], x=5, y=5).json()
    d20(1)
    bite(client, table, pc["id"], [{"expr": "1d4+4", "type": "piercing"}, {"expr": "1d4+4", "type": "fire"}])
    seq = rolls(client, table, "dm")[-1]["seq"]
    got = hurt(client, table, pc["id"], card=seq, multiplier=0.5).json()
    assert (got["applied"]["amount"], got["applied"]["multiplier"]) == (5, 0.5)


# --- R14 --------------------------------------------------------------------------------------------------------
def test_r14_mage_armor_for_someone_else_stays_off_the_caster(plain):  # noqa: F811
    s = mage()
    before = derive(s, plain)

    def after(**kw):
        return P.plan_cast(s, before, plain, "mage-armor", level=1, **kw)[0]
    assert after().mage_armor and not after(on_self=False).mage_armor and not after(targets=[3]).mage_armor
    assert after(on_self=False).slots_used == after().slots_used                # the slot is spent either way


# --- R15 --------------------------------------------------------------------------------------------------------
def test_r15_the_last_word_on_whos_here_is_the_true_one():
    async def go():
        hub = Hub(None)
        conns = [Conn(None, 1, Viewer(n, "player"), presence=True) for n in (1, 2, 3, 4)]
        for c in conns:
            hub.rooms[1].add(c)
        for stalled in conns:
            if stalled is conns[0]:
                while not stalled.queue.full():
                    stalled.queue.put_nowait({"type": "x"})
        hub.tell_presence(1)
        for c in conns[1:]:
            got = []
            while not c.queue.empty():
                got.append(c.queue.get_nowait())
            assert got[-1] == {"type": "presence", "users": [2, 3, 4]}
    asyncio.run(go())


# --- R19 --------------------------------------------------------------------------------------------------------
def test_r19_the_daily_backup_waits_its_turn(monkeypatch, tmp_path):
    held = []
    monkeypatch.setattr(BK, "backup", lambda settings, out: held.append(BK._one_at_a_time.locked()))
    monkeypatch.setattr(BK, "rotate", lambda out, keep: held.append((BK._one_at_a_time.locked(), keep)))

    async def go():
        task = asyncio.create_task(BK.daily(None, tmp_path, keep=3, every=60, first=0))
        while len(held) < 2 and not task.done():
            await asyncio.sleep(0.01)
        task.cancel()
    asyncio.run(asyncio.wait_for(go(), 30))
    assert held == [True, (True, 3)]


# --- R20 --------------------------------------------------------------------------------------------------------
def test_r20_only_one_suit_of_magic_armour_counts(plain):  # noqa: F811
    base = d(plain, armor="chain-mail")["ac"]
    got = d(plain, worn("elven-chain"), worn("armor-3"), worn("dwarven-plate"), worn("cloak-of-protection"), armor="chain-mail")
    assert got["ac"] == base + 3 + 1
    assert [r["active"] for r in got["items"]] == [False, True, False, True]
    assert "another suit" in got["items"][0]["why"]
