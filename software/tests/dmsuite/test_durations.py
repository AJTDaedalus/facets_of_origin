"""Condition timers in the initiative tracker (T3.14, DECISIONS P3-D10)."""
import pytest

from dmsuite.table.initiative import Tracker, describe


def fight(*names: str) -> Tracker:
    """A started fight with combatants in the given order (a, b, c ...)."""
    tr = Tracker(None)
    for k, n in enumerate(names):
        tr.add({"id": n, "name": n.upper(), "init": 20 - k, "token": k + 1})
    tr.start()
    tr.tick()                       # the first turn's start, before any timer exists
    return tr


def timer(tr: Tracker, kind: str, anchor: str, turns: int = 1, token: int = 9, **kw) -> dict:
    return tr.add_effect({"token": token, "condition": "poisoned", "kind": kind, "anchor": anchor,
                          "turns": turns, **kw})


def step(tr: Tracker, n: int = 1) -> tuple[list, list]:
    expired, due = [], []
    for _ in range(n):
        tr.next()
        e, d = tr.tick()
        expired += e
        due += d
    return expired, due


def test_until_the_start_of_a_combatants_next_turn():
    tr = fight("a", "b", "c")                    # a's turn
    ef = timer(tr, "start", "b")
    assert step(tr) == ([ef], [])               # b's turn starts: gone
    assert tr.effects == []


def test_until_the_end_of_the_current_combatants_next_turn_skips_this_turn():
    tr = fight("a", "b")
    ef = timer(tr, "end", "a")                  # set on a's turn: this turn's end doesn't count
    assert step(tr) == ([], [])                 # a ends, b starts
    assert step(tr) == ([], [])                 # b ends, a starts (round 2)
    assert step(tr) == ([ef], [])               # a's next turn ends


def test_n_rounds_counts_the_anchors_turn_ends():
    tr = fight("a", "b", "c")
    timer(tr, "end", "a", turns=2)
    expired, _ = step(tr, 3 * 2)                # through round 2: a's end in round 2 is the first
    assert expired == []
    expired, _ = step(tr, 1)                    # a ends in round 3
    assert [e["condition"] for e in expired] == ["poisoned"]


def test_save_ends_is_due_at_the_end_of_each_of_the_anchors_turns():
    tr = fight("a", "b")
    ef = timer(tr, "save", "b", ability="con", dc=13)
    assert step(tr) == ([], [])                 # a ends, b starts
    assert step(tr) == ([], [ef])               # b ends: a save is due
    assert step(tr, 2) == ([], [ef])            # and again next round
    assert tr.effects == [ef]                   # only a success (in the route) removes it


def test_a_delay_doesnt_end_the_turn_and_a_turn_starts_once_a_round():
    tr = fight("a", "b", "c")
    start_b = timer(tr, "start", "b", turns=2)
    end_a = timer(tr, "end", "a", token=8)
    tr.delay("a")                               # a waits until after b; b's turn starts
    assert tr.tick() == ([], [])
    assert start_b["turns"] == 1
    tr.next()                                   # b ends; a's delayed turn: it started already this round
    assert tr.tick() == ([], [])
    assert step(tr) == ([], [])                 # a ends (its timer was set on that turn), c starts
    assert step(tr) == ([start_b], [])          # c ends; round 2 starts with b (order now b, a, c)
    assert step(tr) == ([], [])                 # b ends, a starts
    assert step(tr) == ([end_a], [])            # a ends in round 2


def test_turn_order_changes_follow_the_combatant_not_the_slot():
    tr = fight("a", "b", "c")
    ef = timer(tr, "start", "c")
    tr.find("c")["init"] = 30                   # the GM moves c to the top; a still holds the turn
    assert step(tr) == ([], [])                 # a ends; in the new order (c, a, b) b comes next
    assert tr.current()["id"] == "b"
    assert step(tr) == ([ef], [])               # b ends, round 2 starts with c


def test_previous_undoes_nothing_and_doesnt_count_twice():
    tr = fight("a", "b")
    ef = timer(tr, "start", "b", turns=2)
    step(tr)                                    # b starts: 1 left
    tr.prev()
    assert tr.tick() == ([], [])
    step(tr)                                    # b again, same round: not counted
    assert ef["turns"] == 1 and tr.effects == [ef]


def test_a_removed_anchor_drops_its_timers_and_ending_combat_drops_all():
    tr = fight("a", "b", "c")
    on_b = timer(tr, "start", "b")
    on_c = timer(tr, "end", "c", token=7)
    tr.remove("b")
    assert tr.tick() == ([], [])
    assert tr.take_dropped() == [on_b] and tr.effects == [on_c]
    tr.end()
    assert tr.take_dropped() == [on_c] and tr.effects == []


def test_removing_the_current_combatant_starts_the_next_turn():
    tr = fight("a", "b")
    ef = timer(tr, "start", "b")
    tr.remove("a")
    assert tr.tick() == ([ef], [])


def test_timers_survive_a_save_and_reload():
    tr = fight("a", "b")
    timer(tr, "end", "a")
    again = Tracker(tr.to_dict())
    assert step(again, 1) == ([], [])           # the skip for a's current turn was kept
    assert len(step(again, 2)[0]) == 1


@pytest.mark.parametrize("bad", [
    {"kind": "later", "anchor": "a"},
    {"kind": "start", "anchor": "zz"},
    {"kind": "end", "anchor": "a", "turns": 0},
    {"kind": "save", "anchor": "a"},                        # no ability or DC
])
def test_bad_timers_are_refused(bad):
    tr = fight("a", "b")
    with pytest.raises(ValueError):
        tr.add_effect({"token": 1, "condition": "poisoned", "turns": 1, **bad})


def test_descriptions_name_only_shown_combatants():
    tr = fight("a", "b")
    s = timer(tr, "start", "b")
    e = timer(tr, "end", "a", turns=3)
    v = timer(tr, "save", "b", ability="wis", dc=15)
    assert describe(s, "B") == "until the start of B's next turn"
    assert describe(e, "A") == "until the end of A's turn, 3 turns from now"
    assert describe(s, None) == "until the start of another combatant's next turn"
    assert describe(v, "B") == "WIS save DC 15 ends it, at the end of each of B's turns"
    assert describe(v, "B", gm=False) == "a save ends it, at the end of each of B's turns"
