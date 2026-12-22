"""T4.5: roll tables from the pack (YAML), the setting book and the SRD (Markdown tables), P4-D3."""
import random

import pytest

from dmsuite.table import rolltables as RT


class Fixed(random.Random):
    """Returns the given values from randint in turn, for dice that must land on a row."""
    def __init__(self, *values):
        super().__init__(0)
        self.values = list(values)

    def randint(self, a, b):
        v = self.values.pop(0)
        assert a <= v <= b, (a, v, b)
        return v

    def randrange(self, start, stop=None, step=1):
        if stop is None:
            start, stop = 0, start
        return self.randint(start, stop - 1)


# --- ranges --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cell,top,want", [("6", 8, (6, 6)), ("01-20", 100, (1, 20)), ("1–5", 8, (1, 5)),
                                           ("91-00", 100, (91, 100)), ("00", 100, (100, 100)),
                                           (" 3 — 4 ", 6, (3, 4)), ("**2-3**", 6, (2, 3))])
def test_ranges(cell, top, want):
    assert RT.parse_range(cell, top) == want


@pytest.mark.parametrize("cell", ["", "x", "5-3", "1-2-3", "-4"])
def test_bad_ranges(cell):
    assert RT.parse_range(cell, 100) is None


def test_00_means_zero_on_a_small_die_is_refused():
    assert RT.parse_range("00", 8) is None


# --- Markdown tables -----------------------------------------------------------------------------------------

BOOK = """# Weather on the Moor

Some prose.

## Daily weather

| d8 | Weather | Notes |
|----|---------|-------|
| 1-3 | Fog | thick |
| 4–6 | Drizzle | |
| 7 | Gale | [[1d4]] trees down |
| 8 | Clear | |

| Name | Age |
|---|---|
| Not | rollable |

### Omens

| d6 | Omen |
|:--:|------|
| 1-2 | A crow |
| 3-5 | A hare |
"""


def test_markdown_tables_with_a_die_header_are_found():
    ts = RT.from_markdown(BOOK, "book/moor", "Weather on the Moor", "book")
    assert [t.name for t in ts] == ["Daily weather", "Omens"]
    daily, omens = ts
    assert daily.id == "book/moor/1" and daily.die == "d8" and daily.source == "book"
    assert [(r.lo, r.hi, r.text) for r in daily.rows] == [(1, 3, "Fog; thick"), (4, 6, "Drizzle"),
                                                          (7, 7, "Gale; [[1d4]] trees down"), (8, 8, "Clear")]
    assert daily.problems == [] and daily.ok
    assert omens.id == "book/moor/2" and omens.problems == ["no row for 6"] and omens.ok    # a gap is allowed


def test_a_table_without_a_heading_takes_the_default_name_and_repeats_are_numbered():
    text = "| d4 | x |\n|-|-|\n| 1-4 | a |\n\n| d4 | y |\n|-|-|\n| 1-4 | b |\n"
    assert [t.name for t in RT.from_markdown(text, "p", "Entry", "book")] == ["Entry", "Entry (2)"]


def test_overlap_and_out_of_range_rows_break_the_table():
    over = RT.from_markdown("| d6 | x |\n|-|-|\n| 1-4 | a |\n| 3-6 | b |\n", "p", "T", "book")[0]
    assert not over.ok and any("overlap" in p for p in over.problems)
    out = RT.from_markdown("| d6 | x |\n|-|-|\n| 1-6 | a |\n| 7 | b |\n", "p", "T", "book")[0]
    assert not out.ok and any("outside" in p for p in out.problems)


def test_an_unreadable_range_is_reported_and_the_rest_kept():
    t = RT.from_markdown("| d4 | x |\n|-|-|\n| 1-2 | a |\n| three | b |\n| 3-4 | c |\n", "p", "T", "book")[0]
    assert len(t.rows) == 2 and any("three" in p for p in t.problems) and t.ok


def test_escaped_pipes_stay_in_the_cell():
    t = RT.from_markdown("| d2 | x |\n|-|-|\n| 1 | a \\| b |\n| 2 | c |\n", "p", "T", "book")[0]
    assert t.rows[0].text == "a | b"


def test_d_percent_and_2d6_headers():
    t = RT.from_markdown("| d% | x |\n|-|-|\n| 01-50 | a |\n| 51-00 | b |\n", "p", "T", "book")[0]
    assert t.die == "d100" and t.ok and t.problems == []
    u = RT.from_markdown("| 2d6 | x |\n|-|-|\n| 2-6 | a |\n| 7 | b |\n| 8-12 | c |\n", "p", "T", "book")[0]
    assert u.die == "2d6" and u.ok and u.problems == []


def test_srd_madness_tables_are_rollable():
    from pathlib import Path
    import json
    rules = json.loads((Path(RT.__file__).resolve().parents[1] / "compendium" / "srd51" / "5e-SRD-Rules.json").read_text(encoding="utf-8"))
    desc = next(r["desc"] for r in rules if r["name"] == "Madness Effects")
    ts = RT.from_markdown(desc, "srd/madness-effects", "Madness Effects", "srd")
    assert [t.name for t in ts] == ["Short-Term Madness", "Long-Term Madness", "Indefinite Madness"]
    assert all(t.ok and t.die == "d100" and t.problems == [] for t in ts)


# --- YAML pack tables ----------------------------------------------------------------------------------------

def test_yaml_pick_list_with_weights():
    t = RT.from_yaml({"name": "Dwarf names", "die": "pick", "entries": ["Brottor", {"text": "Dain", "weight": 3}]},
                     "pack/names/dwarf")
    assert t.ok and t.die == "pick" and [(r.text, r.weight) for r in t.rows] == [("Brottor", 1), ("Dain", 3)]


def test_yaml_dice_table_needs_ranges():
    t = RT.from_yaml({"die": "d4", "entries": [{"range": "1-2", "text": "a"}, {"range": "3-4", "text": "b"}]},
                     "pack/x")
    assert t.ok and t.name == "x"
    bad = RT.from_yaml({"die": "d4", "entries": ["no range"]}, "pack/x")
    assert not bad.ok


@pytest.mark.parametrize("data", [None, [], {"die": "d4"}, {"die": "banana", "entries": ["a"]},
                                  {"die": "pick", "entries": [{"weight": -1, "text": "a"}]},
                                  {"die": "pick", "entries": [{"weight": 1}]}, {"die": "1d4!", "entries": ["a"]},
                                  {"die": "pick", "entries": "abc"}])
def test_bad_yaml_tables_are_reported_not_raised(data):
    t = RT.from_yaml(data, "pack/bad")
    assert not t.ok and t.problems


# --- rolling -------------------------------------------------------------------------------------------------

def lib(*tables):
    return RT.Library(list(tables))


def test_roll_lands_on_the_row_for_the_die():
    t = RT.from_markdown(BOOK, "book/moor", "Moor", "book")[0]
    r = lib(t).roll(t.id, Fixed(5))
    assert r["roll"] == 5 and r["text"] == "Drizzle" and r["table"] == "Daily weather"


def test_a_gap_says_so():
    t = RT.from_markdown(BOOK, "book/moor", "Moor", "book")[1]
    r = lib(t).roll(t.id, Fixed(6))
    assert r["roll"] == 6 and "nothing" in r["text"]


def test_inline_dice_are_rolled():
    t = RT.from_markdown(BOOK, "book/moor", "Moor", "book")[0]
    r = lib(t).roll(t.id, Fixed(7, 3))
    assert r["text"] == "Gale; 3 trees down"


def test_weights_are_respected():
    t = RT.from_yaml({"die": "pick", "entries": [{"text": "rare", "weight": 1}, {"text": "common", "weight": 99}]},
                     "pack/w")
    rng = random.Random(4)
    got = [lib(t).roll(t.id, rng)["text"] for _ in range(2000)]
    assert 0 < got.count("rare") < 100


def test_nested_tables_resolve_by_id_pack_name_or_title():
    names = RT.from_yaml({"name": "Dwarf names", "die": "pick", "entries": ["Dain"]}, "pack/names/dwarf")
    who = RT.from_yaml({"die": "pick", "entries": ["{{table:names/dwarf}} the smith",
                                                    "{{table:Dwarf names}} again"]}, "pack/who")
    lb = lib(names, who)
    assert lb.roll("pack/who", Fixed(0, 0))["text"] == "Dain the smith"
    r = lb.roll("pack/who", Fixed(1, 0))
    assert r["text"] == "Dain again" and r["nested"][0]["table"] == "Dwarf names"


def test_a_cycle_stops_and_is_reported():
    a = RT.from_yaml({"die": "pick", "entries": ["A then {{table:b}}"]}, "pack/a")
    b = RT.from_yaml({"die": "pick", "entries": ["B then {{table:a}}"]}, "pack/b")
    r = lib(a, b).roll("pack/a", random.Random(1))
    assert "loop" in r["text"] and r["problems"]


def test_depth_is_limited_to_five():
    ts = [RT.from_yaml({"die": "pick", "entries": [f"{i} {{{{table:t{i + 1}}}}}"]}, f"pack/t{i}") for i in range(8)]
    r = lib(*ts).roll("pack/t0", random.Random(1))
    assert r["text"].startswith("0 1 2 3 4 5") and "too deep" in r["text"]


def test_unknown_nested_table_and_bad_dice_are_left_with_a_problem():
    t = RT.from_yaml({"die": "pick", "entries": ["{{table:nope}} and [[1d0]]"]}, "pack/t")
    r = lib(t).roll("pack/t", random.Random(1))
    assert "nope" in r["text"] and "[[1d0]]" in r["text"] and len(r["problems"]) == 2


def test_rolling_a_broken_or_unknown_table_raises():
    bad = RT.from_markdown("| d6 | x |\n|-|-|\n| 1-4 | a |\n| 3-6 | b |\n", "p", "T", "book")[0]
    with pytest.raises(RT.TableError):
        lib(bad).roll(bad.id, random.Random(1))
    with pytest.raises(KeyError):
        lib().roll("nope", random.Random(1))


# --- review fixes (docs/REVIEW_dmsuite_p4_screen.md) ----------------------------------------------------

@pytest.mark.timing
def test_r2_wide_fan_out_is_capped():
    import time
    ts = [RT.from_yaml({"die": "pick", "entries": [" ".join(["{{table:t%d}}" % (i + 1)] * 20)]}, f"pack/t{i}")
          for i in range(6)]
    ts.append(RT.from_yaml({"die": "pick", "entries": ["[[1d4]] " * 100]}, "pack/t6"))
    start = time.perf_counter()
    r = lib(*ts).roll("pack/t0", random.Random(1))
    assert time.perf_counter() - start < 1
    assert len(r["nested"]) <= RT.MAX_NESTED
    assert any("nested table rolls" in p for p in r["problems"])


def test_r2_inline_dice_are_capped():
    t = RT.from_yaml({"die": "pick", "entries": ["[[1d4]] " * 100]}, "pack/d")
    r = lib(t).roll("pack/d", random.Random(1))
    assert r["text"].count("[[1d4]]") == 100 - RT.MAX_INLINE and any("inline dice" in p for p in r["problems"])


@pytest.mark.timing
def test_r3_a_long_heading_line_is_fast():
    import time
    text = "# a" + " " * 5000 + "x\n\n| d2 | x |\n|-|-|\n| 1-2 | y |\n"
    start = time.perf_counter()
    ts = RT.from_markdown(text, "p", "Default", "book")
    assert time.perf_counter() - start < 0.5 and ts[0].name == "Default"      # too long to be a heading
    assert RT.from_markdown("## Closed heading ##\n| d2 | x |\n|-|-|\n| 1-2 | y |\n", "p", "D", "book")[0].name \
        == "Closed heading"


def test_r6_a_gap_is_a_problem():
    t = RT.from_markdown(BOOK, "book/moor", "Moor", "book")[1]
    r = lib(t).roll(t.id, Fixed(6))
    assert r["problems"] == ["Omens has no row for 6"]


def test_r9_tables_carry_their_secret_flag_and_numbering_continues():
    a = RT.from_markdown("# Open\n| d2 | x |\n|-|-|\n| 1-2 | a |\n", "b/e", "E", "book", state=(st := {}))
    b = RT.from_markdown("| d2 | x |\n|-|-|\n| 1-2 | b |\n", "b/e", "E", "book", state=st, secret=True)
    assert (a[0].id, a[0].secret) == ("b/e/1", False)
    assert (b[0].id, b[0].secret, b[0].name) == ("b/e/2", True, "Open (2)")


def test_r10_tables_without_outer_pipes_d10_zero_fences_and_truncation():
    t = RT.from_markdown("d4 | x\n-|-\n1-2 | a\n3-4 | b\n", "p", "T", "book")[0]
    assert t.ok and [r.text for r in t.rows] == ["a", "b"]
    d10 = RT.from_markdown("| d10 | x |\n|-|-|\n| 1-9 | a |\n| 0 | b |\n", "p", "T", "book")[0]
    assert d10.ok and d10.problems == [] and (d10.rows[1].lo, d10.rows[1].hi) == (10, 10)
    fenced = "```\n| d2 | x |\n|-|-|\n| 1-2 | a |\n```\n"
    assert RT.from_markdown(fenced, "p", "T", "book") == []
    big = "| d2000 | x |\n|-|-|\n" + "".join(f"| {i} | r |\n" for i in range(1, 1501))
    t = RT.from_markdown(big, "p", "T", "book")[0]
    assert any("first 1000 rows" in p for p in t.problems)
