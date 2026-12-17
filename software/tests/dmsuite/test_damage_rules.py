"""T3.11: damage types, resistances, immunities and vulnerabilities (pure rules)."""
import pytest
from hypothesis import given, strategies as st

from dmsuite.rules5e import damage as D


def test_the_thirteen_types():
    assert len(D.TYPES) == 13 and "force" in D.TYPES and "fire" in D.TYPES


@pytest.mark.parametrize("text, types, nonmagical", [
    ("fire", {"fire"}, False),
    ("bludgeoning, piercing, and slashing from nonmagical weapons", {"bludgeoning", "piercing", "slashing"}, True),
    ("bludgeoning, piercing, and slashing from nonmagical attacks (from stoneskin)",
     {"bludgeoning", "piercing", "slashing"}, True),
    ("piercing and slashing from nonmagical weapons that aren't adamantine", {"piercing", "slashing"}, True),
    ("bludgeoning, piercing, and slashing from nonmagical weapons that aren't silvered",
     {"bludgeoning", "piercing", "slashing"}, True),
])
def test_stat_block_entries_parse(text, types, nonmagical):
    rules, notes = D.parse([text])
    assert rules == [D.Rule(frozenset(types), nonmagical)]
    # silvered or adamantine weapons get through, which the GM must judge (review C6)
    assert notes == ([text] if "silvered" in text or "adamantine" in text else [])


def test_a_string_entry_is_split_not_read_by_letter():
    rules, notes = D.parse("fire; cold")
    assert {t for r in rules for t in r.types} == {"fire", "cold"} and notes == []


@pytest.mark.parametrize("text", ["damage from spells", "piercing from magic weapons wielded by good creatures",
                                  "the sound of music"])
def test_conditional_entries_are_left_to_the_gm(text):
    rules, notes = D.parse([text])
    assert rules == [] and notes == [text]


def test_parse_takes_dicts_and_junk():
    rules, notes = D.parse([{"index": "cold", "name": "Cold"}, None, 7, "Fire"])
    assert {t for r in rules for t in r.types} == {"cold", "fire"} and notes == []


def defs(res=(), imm=(), vul=()):
    return D.Defences(D.parse(list(res))[0], D.parse(list(imm))[0], D.parse(list(vul))[0])


@pytest.mark.parametrize("amount, kind, d, magical, out", [
    (10, "fire", defs(), False, (10, 1)),
    (11, "fire", defs(res=["fire"]), False, (5, 0.5)),
    (11, "fire", defs(imm=["fire"]), False, (0, 0)),
    (11, "fire", defs(vul=["fire"]), False, (22, 2)),
    (7, "fire", defs(res=["fire"], vul=["fire"]), False, (6, 1)),           # halve, then double
    (7, "fire", defs(res=["fire"], imm=["fire"]), False, (0, 0)),
    (9, "slashing", defs(res=["bludgeoning, piercing, and slashing from nonmagical weapons"]), False, (4, 0.5)),
    (9, "slashing", defs(res=["bludgeoning, piercing, and slashing from nonmagical weapons"]), True, (9, 1)),
    (9, None, defs(res=["fire"], imm=["cold"]), False, (9, 1)),              # untyped damage
    (9, "cold", defs(res=["fire"]), False, (9, 1)),
])
def test_apply(amount, kind, d, magical, out):
    assert D.adjust(amount, kind, d, magical) == out


def test_an_override_wins():
    d = defs(imm=["fire"])
    assert D.adjust(10, "fire", d, False, override=2) == (20, 2)
    assert D.adjust(10, "fire", d, False, override=0.5) == (5, 0.5)
    with pytest.raises(ValueError):
        D.adjust(10, "fire", d, False, override=3)


def test_unknown_types_are_refused():
    with pytest.raises(ValueError):
        D.adjust(10, "sonic", defs(), False)


@given(st.integers(0, 500), st.sampled_from(D.TYPES), st.sets(st.sampled_from(D.TYPES)),
       st.sets(st.sampled_from(D.TYPES)), st.sets(st.sampled_from(D.TYPES)))
def test_never_negative_and_never_more_than_double(amount, kind, res, imm, vul):
    got, m = D.adjust(amount, kind, defs(res, imm, vul), False)
    assert 0 <= got <= 2 * amount and m in (0, 0.5, 1, 2)
    if kind in imm:
        assert (got, m) == (0, 0)
    elif kind in res and kind not in vul:
        assert got == amount // 2


def test_defences_of_a_monster():
    d, notes = D.of_monster({"damage_resistances": ["necrotic", "damage from spells"],
                             "damage_immunities": ["poison"], "damage_vulnerabilities": []})
    assert D.adjust(10, "necrotic", d, False) == (5, 0.5)
    assert D.adjust(10, "poison", d, False) == (0, 0)
    assert notes == ["resistant to damage from spells"]
    assert D.of_monster({})[0] == D.Defences([], [], [])
