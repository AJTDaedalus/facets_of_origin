"""Review J of slice 6.9 (docs/REVIEW_dmsuite_p6_loose_ends.md): regression tests, written before the fixes.

Fixtures use invented names or SRD names only."""
import json
import time

import pytest
import yaml

from dmsuite.compendium import packs as P
from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.index import SRD_KINDS
from dmsuite.importer import run as RUN
from dmsuite.importer import spells as S
from dmsuite.importer import text as T
from dmsuite.importer.text import book_lines
from dmsuite.rules5e import packschema
from dmsuite.storage.models import KeyValue
from tests.dmsuite.test_p6_import import FIXTURE_SPELLS
from tests.dmsuite.test_p6_import_review import _book
from tests.dmsuite.test_p6_loose_ends import (IMAGE_LISTS, NO_LISTS, RAW, THREE, advance, calendar, classes_of,
                                             levels, new_timer, owner_lists, pack_file, set_calendar, subclasses,
                                             timers, vale)  # noqa: F401  (vale is a fixture)
from tests.dmsuite.test_tokens import table  # noqa: F401  (fixture)


# === J1: a campaign from before 6.9, its calendar edited before any advance =================================
def _old_timer(app, tb, left):
    """A timer the 6.7 way: `ends` in the calendar's absolute minutes, and no minute count stored. 12 Ember
    1203 08:00 is day 1203 * 91 + 30 + 31 + 11 of the three-month year."""
    now = (1203 * 91 + 30 + 31 + 11) * 24 * 60 + 8 * 60
    with app.state.db.session() as s:
        s.add(KeyValue(key=f"timers:{tb['cid']}", value=json.dumps(
            [{"id": "old1", "label": "Old torch", "ends": now + left, "tell": False}])))
        s.commit()


def _count(app, tb):
    with app.state.db.session() as s:
        kv = s.get(KeyValue, f"clock-minutes:{tb['cid']}")
        return kv.value if kv else None


def test_j1_the_first_read_pins_the_count_so_a_later_edit_moves_no_timer(vale, client, app, campaigns_root):
    _old_timer(app, vale, 45)
    assert _count(app, vale) is None
    assert timers(client, vale)[0]["left"] == 45             # the first read stores the count
    assert _count(app, vale) is not None
    set_calendar(campaigns_root, THREE.replace("Bloom, days: 31", "Bloom, days: 3"))      # no advance yet
    assert timers(client, vale)[0]["left"] == 45
    advance(client, vale, minutes=44)
    assert timers(client, vale)[0]["left"] == 1
    advance(client, vale, minutes=1)
    assert timers(client, vale) == []


def test_j1_a_players_calendar_view_pins_it_too(vale, client, app, campaigns_root):
    _old_timer(app, vale, 300)
    calendar(client, vale, "player")
    assert _count(app, vale) is not None
    set_calendar(campaigns_root, THREE.replace("Thaw, days: 30", "Thaw, days: 90"))
    assert calendar(client, vale)["today"]["label"] == "12 Ember 1203"
    assert timers(client, vale)[0]["left"] == 300


def test_j1_a_new_campaign_edited_before_any_advance_keeps_new_timers(vale, client, app, campaigns_root):
    calendar(client, vale)
    set_calendar(campaigns_root, THREE.replace("Ember, days: 30", "Ember, days: 13"))
    new_timer(client, vale, label="Lamp", minutes=30)
    set_calendar(campaigns_root, THREE)
    assert timers(client, vale)[0]["left"] == 30


# === J2: same-style headings are peers and never fold =====================================================
EMPTY_PEER_FIRST = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE FIXTURE
Some barbarians follow the fixture, but this book says
no more about them than that, and gives no features.

PATH OF THE TEST
Other barbarians take the path of the test, trusting
in what can be checked twice.

CHECKED STRIKE
At 3rd level, your strikes are checked.

TEST HIDE
At 6th level, your hide is checked too.

TEST ROAR
At 10th level, your roar is checked as well.
"""

EMPTY_PEER_LAST = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE TEST
Other barbarians take the path of the test, trusting
in what can be checked twice.

CHECKED STRIKE
At 3rd level, your strikes are checked.

TEST HIDE
At 6th level, your hide is checked too.

TEST ROAR
At 10th level, your roar is checked as well.

PATH OF THE FIXTURE
Some barbarians follow the fixture, but this book says
no more about them than that, and gives no features.
"""

EMPTY_PEER_BETWEEN = EMPTY_PEER_LAST + """
PATH OF THE THIRD
A third path, walked by few, which the fixture book
sets out after the others.

THIRD STRIKE
At 3rd level, your third strike lands.

THIRD HIDE
At 6th level, your hide holds a third time.
"""


@pytest.mark.parametrize("text", [EMPTY_PEER_FIRST, EMPTY_PEER_LAST])
def test_j2_a_featureless_peer_heading_is_dropped_whichever_side_it_falls(text):
    res, by = subclasses(text)
    assert set(by) == {"Path of the Test"}
    assert levels(by["Path of the Test"]) == [3, 6, 10]
    assert not any("folded" in w[1] for w in res.warnings), res.warnings
    assert any("Path of the Fixture" in w and "no features" in r for w, r in res.skipped), res.skipped


def test_j2_a_real_subclass_after_a_featureless_peer_stays_its_own():
    res, by = subclasses(EMPTY_PEER_BETWEEN)
    assert set(by) == {"Path of the Test", "Path of the Third"}
    assert levels(by["Path of the Third"]) == [3, 6]
    assert not any("folded" in w[1] for w in res.warnings), res.warnings


TAGGED_PEERS = """\
SACRED OATHS
Oaths are taken at 3rd level.

OATH OF THE FIXTURE
Paladins of the fixture swear to keep every test green
and every build clean.

FIXTURE VOW
3rd-level Oath of the Fixture feature
You vow to test first.

OATH OF THE CODE
The table of the oath is long, and every paladin of the
fixture keeps a copy of it.

FIXTURE AURA
7th-level Oath of the Fixture feature
Allies near you pass their checks.
"""


def test_j2_peers_whose_level_lines_name_one_subclass_are_that_subclass():
    res, by = subclasses(TAGGED_PEERS)
    assert set(by) == {"Oath of the Fixture"} and levels(by["Oath of the Fixture"]) == [3, 7]
    assert any("level lines name the same subclass" in w[1] for w in res.warnings), res.warnings


SINGULAR_GROUP = """\
ARCANE TRADITION
This fixture book offers one more tradition to its
wizards, set out below with its features.

SCHOOL OF FIXTURES
Wizards of this school bind small tests into their
spells and check each one before it is cast.

FIXTURE SAVANT
At 2nd level, you copy fixture spells quickly.

FIXTURE WARD
At 6th level, your fixtures ward you.

FIXTURE MASTERY
At 14th level, you master the fixtures.
"""

SINGULAR_THEN_PLURAL = """\
ARCANE TRADITION
Every fixture wizard picks a tradition at 2nd level and
keeps to it for the rest of a long and careful life.

SPELL TESTING
At 3rd level, you test a spell before you cast it, and
this is a class feature, not a tradition's.

ARCANE TRADITIONS
Fixture wizards argue about their traditions at length.

SCHOOL OF FIXTURES
Wizards of this school bind small tests into their
spells and check each one before it is cast.

FIXTURE SAVANT
At 2nd level, you copy fixture spells quickly.

FIXTURE WARD
At 6th level, your fixtures ward you.
"""


def test_j2_a_group_heading_set_in_the_singular_opens_its_group_when_no_plural_one_does():
    _, by = subclasses(SINGULAR_GROUP)
    assert set(by) == {"School of Fixtures"}
    assert by["School of Fixtures"]["class"] == "wizard" and levels(by["School of Fixtures"]) == [2, 6, 14]
    # with the plural heading in the book, the singular one is the class feature that offers them
    res, by = subclasses(SINGULAR_THEN_PLURAL)
    assert set(by) == {"School of Fixtures"} and levels(by["School of Fixtures"]) == [2, 6]


# === J3: raw-text class lists match whole names only ======================================================
LISTS_RAW = """\
WIZARD SPELLS
1ST LEVEL
Greater Glimmer
Warding Bolt Hush
True Polymorph
2ND LEVEL
True Resurrection
Fixture Fla-
re
Mass Fixture
Glowing Hand
"""


def test_j3_a_name_inside_a_longer_name_is_not_on_the_list():
    keys = {"glimmer", "greaterglimmer", "ward", "wardingbolt", "hush", "polymorph", "resurrection",
            "fixtureflare", "fixtureward", "glow", "fixtureglow"}
    got = S.raw_class_lists(LISTS_RAW, keys)
    assert got == {"greaterglimmer": {"wizard"}, "wardingbolt": {"wizard"}, "hush": {"wizard"},
                   "fixtureflare": {"wizard"}}


THREE_SPELLS_RAW = """\
CLERIC SPELLS
1ST LEVEL
Test Ward
WIZARD SPELLS
2ND LEVEL
Fixture Flare
"""


def test_j3_the_raw_lists_add_a_class_the_layout_text_had_no_list_for_and_say_so():
    res = S.parse(book_lines(FIXTURE_SPELLS), raw=THREE_SPELLS_RAW)
    by = {e["name"]: e for e in res.entries}
    assert classes_of(by["Test Ward"]) == ["cleric", "wizard"]
    # the layout text read a wizard list without it: that list stands, and the report says they differ
    assert classes_of(by["Fixture Flare"]) == ["sorcerer"]
    lines = [(w, r) for w, r in res.warnings if "raw text" in r]
    assert any("Test Ward" in w and "added cleric" in r for w, r in lines), lines
    assert any("Fixture Flare" in w and "wizard" in r and "left" in r for w, r in lines), lines


# === J4: warnings cost little, collapse, and are capped ===================================================
def _big_pack(tmp_path, n=3000, stray=20, same=True):
    entries = []
    for i in range(n):
        data = {"size": "Medium", "hit_points": 7}
        for j in range(stray):
            data[f"stray_key_{j}" if same else f"stray_{i}_{j}_" + "x" * 80] = j
        entries.append({"kind": "monster", "slug": f"m{i}", "name": f"M {i}", "data": data})
    return {"pack": "big", "entries": entries}


def test_j4_read_pack_skips_the_warning_pass(tmp_path, monkeypatch):
    p = pack_file(tmp_path, _big_pack(tmp_path, n=20, stray=3), "big")
    called = []
    monkeypatch.setattr(packschema, "unknown", lambda *a, **k: called.append(1) or [])
    assert len(P.read_pack(p)[2]) == 20
    assert called == []


@pytest.mark.timing
def test_j4_repeats_collapse_to_a_line_per_key_with_a_count(tmp_path, monkeypatch):
    doc = _big_pack(tmp_path)
    fuzzy = []
    real = packschema.difflib.get_close_matches
    monkeypatch.setattr(packschema.difflib, "get_close_matches", lambda *a, **k: fuzzy.append(1) or real(*a, **k))
    t0 = time.perf_counter()
    w = P.pack_warnings(doc, "big.yaml")
    took = time.perf_counter() - t0
    assert len(w) == 20
    assert all("3000 entries" in x for x in w), w[:2]
    assert "unknown key 'stray_key_0' is ignored" in w[0]
    assert len(fuzzy) <= 20                      # one fuzzy match per distinct key at most
    assert took < 1.5, took                      # about 3 s before the fix here, 0.1 s after


def test_j4_the_list_is_capped_and_long_keys_are_cut(tmp_path):
    doc = _big_pack(tmp_path, n=300, stray=2, same=False)
    w = P.pack_warnings(doc, "big.yaml")
    assert len(w) == P.MAX_WARNINGS + 1
    assert w[-1] == f"big.yaml: {600 - P.MAX_WARNINGS} more warnings not shown"
    assert all(len(x) < 200 for x in w), max(w, key=len)


def test_j4_the_pack_status_still_lists_warnings_through_the_store(tmp_path):
    pack_file(tmp_path, _big_pack(tmp_path, n=5, stray=1), "big")
    store = P.PackStore()
    store.ensure(1, tmp_path)
    (st,) = store.status[1]
    assert st["warnings"] == ["big.yaml, 5 entries (entry 1, monster m0, and 4 more): unknown key "
                              "'stray_key_0' is ignored"]


# === nits ==================================================================================================
def test_j5_a_close_spelling_in_the_owner_file_is_reported_and_a_new_class_has_no_made_up_url(tmp_path):
    lists = owner_lists(tmp_path, {"wizard": ["Fixture Flar"], "test-warden": ["Test Ward"]})
    rep = RUN.run(_book(tmp_path, NO_LISTS), "spell", "sp", tmp_path / "camp", class_lists=lists)
    by = {e["name"]: e["data"] for e in yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))["entries"]}
    assert classes_of(by["Fixture Flare"]) == ["wizard"]
    assert any(w == "Fixture Flar" and "read as Fixture Flare" in r for w, r in rep.warnings), rep.warnings
    assert by["Test Ward"]["classes"] == [{"index": "test-warden", "name": "Test Warden"}]


def test_j5_two_spells_whose_names_squash_alike_both_get_the_class_with_a_warning():
    entries = [{"name": "Fixture Flare", "classes": []}, {"name": "Fixtureflare", "classes": []}]
    rep = RUN.Report(kind="spell", pack="sp", source="b.txt")
    RUN.merge_class_lists(entries, {"wizard": ["fixture flare"]}, rep)
    assert [classes_of(e) for e in entries] == [["wizard"], ["wizard"]]
    assert any("names 2 spells" in r for _, r in rep.warnings), rep.warnings


@pytest.mark.parametrize("doc", ["no: [Fixture Flare]\n", "on: [Fixture Flare]\n", "1: [Fixture Flare]\n"])
def test_j6_a_key_yaml_reads_as_a_bool_or_number_is_refused(tmp_path, doc):
    with pytest.raises(RUN.ImportRefused, match="class name"):
        RUN.run(_book(tmp_path, NO_LISTS), "spell", "sp", tmp_path / "camp",
                class_lists=owner_lists(tmp_path, doc))
    assert not (tmp_path / "camp").exists()


def test_j7_the_srd_check_finds_a_planted_key_in_every_shape_it_checks():
    planted = "zz_planted"
    for name, kind in SRD_KINDS.items():
        for d in json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text(encoding="utf-8")):
            entry = {"kind": kind, "slug": d["index"], "name": d["name"], "data": d}
            assert P.unknown_in_entry(entry) == [], (kind, d["index"])
            bad = {**entry, "data": {**d, planted: 1}}
            assert [w for w in P.unknown_in_entry(bad) if planted in w] == [
                f"unknown key '{planted}' is ignored"], (kind, d["index"])
    nested = {"features": [{"level": 1, "name": "A", planted: 1, "choose": {"count": 1, planted: 1, "options": [
        {"name": "B", planted: 1}]}}], "resources": [{"id": "r", planted: 1}], "prepares": {"ability": "wis",
                                                                                           planted: 1}}
    for kind in ("class", "subclass"):
        assert sum(planted in w for w in packschema.unknown_keys(kind, nested)) == 5
    race = {"ability_bonus_options": {"choose": 1, "from": ["str"], planted: 1}}
    assert sum(planted in w for w in packschema.unknown_keys("race", race)) == 1


def test_j9_a_failed_raw_read_still_imports_from_the_layout_text(tmp_path, monkeypatch):
    def fake(path, raw=False):
        if raw:
            raise T.SourceError("pdftotext -raw broke")
        return IMAGE_LISTS
    monkeypatch.setattr(RUN, "read_source", fake)
    book = tmp_path / "book.pdf"
    book.write_bytes(b"%PDF-1.4 fixture")
    rep = RUN.run(book, "spell", "sp", tmp_path / "camp")
    assert rep.parsed == 3
    assert any(w == "raw text" and "not read (pdftotext -raw broke)" in r for w, r in rep.warnings), rep.warnings


def test_j9_without_pdftotext_a_pdf_is_refused_before_anything_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(T.shutil, "which", lambda name: None)
    book = tmp_path / "book.pdf"
    book.write_bytes(b"%PDF-1.4 fixture")
    with pytest.raises(RUN.ImportRefused, match="pdftotext isn't installed"):
        RUN.run(book, "spell", "sp", tmp_path / "camp")
    assert not (tmp_path / "camp").exists()


def test_raw_fixture_still_reads_as_before():
    # the 6.9 raw fixture, read with whole-name matching: the wrapped and two-to-a-line names still match
    res = S.parse(book_lines(IMAGE_LISTS), raw=RAW)
    by = {e["name"]: e for e in res.entries}
    assert classes_of(by["Fixture Flare"]) == ["sorcerer", "wizard"]
