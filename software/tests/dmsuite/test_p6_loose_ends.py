"""Phase 6.9 (T6.55-T6.59): calendar edits and timers, unknown pack keys, subclass sidebars, and spells with no
class. Calendars, packs, books and spells here are invented fixtures or bundled SRD data."""
import json
import re
from pathlib import Path

import pytest
import yaml

from dmsuite.compendium import packs as P
from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.index import SRD_KINDS
from dmsuite.importer import entries as E
from dmsuite.importer import run as RUN
from dmsuite.importer import spells as S
from dmsuite.importer.text import book_lines
from dmsuite.rules5e import packschema
from dmsuite.storage.models import KeyValue
from tests.dmsuite.conftest import auth
from tests.dmsuite.test_p6_import import (ADEPT, BACKGROUNDS, DRAKE, FEATS, FIXTURE_SPELLS, ITEMS, RACES,
                                          SUBCLASSES)
from tests.dmsuite.test_p6_import_review import _book
from tests.dmsuite.test_p6_packs import ENTRIES
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)

HEAD = "title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\n"
THREE = ("calendar:\n  months: [{name: Thaw, days: 30}, {name: Bloom, days: 31}, {name: Ember, days: 30}]\n"
         "  weekdays: [Moonday, Fireday, Restday]\n  start: 1203-3-12\n")


def h(tb, role="dm"):
    return auth(tb["tokens"][role])


def set_calendar(campaigns_root, text):
    (campaigns_root / "vale" / "campaign.yaml").write_text(HEAD + text, encoding="utf-8", newline="\n")


def advance(client, tb, **body):
    r = client.post(f"{tb['base']}/calendar/advance", json=body, headers=h(tb))
    assert r.status_code == 200, r.text
    return r.json()["today"]


def timers(client, tb):
    return client.get(f"{tb['base']}/timers", headers=h(tb)).json()


def new_timer(client, tb, **body):
    r = client.post(f"{tb['base']}/timers", json=body, headers=h(tb))
    assert r.status_code == 200, r.text
    return r.json()


def calendar(client, tb, role="dm"):
    return client.get(f"{tb['base']}/calendar", headers=h(tb, role)).json()


@pytest.fixture
def vale(table, campaigns_root):
    set_calendar(campaigns_root, THREE)
    return table


# === T6.55: calendar edits keep the clock and timers (P6-D12) ============================================
def test_t655_changing_month_lengths_doesnt_move_a_timer(vale, client, campaigns_root):
    new_timer(client, vale, label="Torch", minutes=600)
    advance(client, vale, minutes=10)
    set_calendar(campaigns_root, THREE.replace("Thaw, days: 30", "Thaw, days: 12").replace("Bloom, days: 31",
                                                                                          "Bloom, days: 50"))
    assert [(x["label"], x["left"]) for x in timers(client, vale)] == [("Torch", 590)]
    advance(client, vale, minutes=589)
    assert timers(client, vale)[0]["left"] == 1
    advance(client, vale, minutes=1)
    assert timers(client, vale) == []


def test_t655_the_clock_keeps_its_date_across_an_edit(vale, client, campaigns_root):
    assert calendar(client, vale)["today"]["label"] == "12 Ember 1203"
    set_calendar(campaigns_root, THREE.replace("Thaw, days: 30", "Thaw, days: 20"))
    today = calendar(client, vale)["today"]
    assert today["label"] == "12 Ember 1203" and today["time"] == "08:00"


def test_t655_names_and_weekdays_change_only_the_labels(vale, client, campaigns_root):
    new_timer(client, vale, label="Lantern", minutes=90)
    set_calendar(campaigns_root, THREE.replace("Ember", "Cinder").replace("Moonday, Fireday, Restday", "One, Two"))
    assert calendar(client, vale)["today"]["label"] == "12 Cinder 1203"
    assert timers(client, vale)[0]["left"] == 90


def test_t655_a_day_the_edited_calendar_lacks_reads_as_the_nearest_and_the_gm_is_told(vale, client, campaigns_root):
    advance(client, vale, days=18)                                   # 30 Ember
    new_timer(client, vale, label="Vigil", minutes=24 * 60)
    set_calendar(campaigns_root, THREE.replace("Ember, days: 30", "Ember, days: 20"))
    cal = calendar(client, vale)
    assert cal["today"]["label"] == "20 Ember 1203"
    assert any("30" in p and "20 Ember 1203" in p for p in cal["problems"]), cal["problems"]
    assert "problems" not in calendar(client, vale, "player")
    assert timers(client, vale)[0]["left"] == 24 * 60
    # a month taken away altogether: the clock reads as the last day of the year's last month
    set_calendar(campaigns_root, "calendar:\n  months: [{name: Thaw, days: 30}, {name: Bloom, days: 31}]\n")
    assert calendar(client, vale)["today"]["label"] == "31 Bloom 1203"
    assert timers(client, vale)[0]["left"] == 24 * 60
    # moving on from there stores a date the calendar has, and the timer still counts down
    assert advance(client, vale, hours=1)["label"] == "31 Bloom 1203"
    assert timers(client, vale)[0]["left"] == 23 * 60


def test_t655_a_condition_timer_still_lifts_after_an_edit(vale, client, campaigns_root):
    tok = add(client, vale, kind="npc", name="Mira").json()
    new_timer(client, vale, minutes=60, token=tok["id"], condition="poisoned")
    set_calendar(campaigns_root, THREE.replace("Thaw, days: 30", "Thaw, days: 400"))
    advance(client, vale, minutes=59)
    assert "poisoned" in next(t for t in view(client, vale, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]
    advance(client, vale, minutes=1)
    assert "poisoned" not in next(t for t in view(client, vale, "dm")["tokens"] if t["id"] == tok["id"])["conditions"]


def test_t655_a_timer_stored_before_the_upgrade_keeps_its_time(vale, client, app, campaigns_root):
    # 6.7 stored `ends` in the calendar's absolute minutes and no separate count; 12 Ember 1203 08:00 here is
    # day 1203 * 91 + 30 + 31 + 11 of the three-month year
    now = (1203 * 91 + 30 + 31 + 11) * 24 * 60 + 8 * 60
    with app.state.db.session() as s:
        s.add(KeyValue(key=f"timers:{vale['cid']}", value=json.dumps(
            [{"id": "old1", "label": "Old torch", "ends": now + 45, "tell": False}])))
        s.commit()
    assert timers(client, vale)[0]["left"] == 45
    advance(client, vale, minutes=5)                     # the first write pins the count where the clock is
    set_calendar(campaigns_root, THREE.replace("Bloom, days: 31", "Bloom, days: 3"))
    assert timers(client, vale)[0]["left"] == 40
    advance(client, vale, minutes=40)
    assert timers(client, vale) == []


def test_t655_moving_the_clock_back_still_adds_time_after_an_edit(vale, client, campaigns_root):
    new_timer(client, vale, label="Watch", minutes=120)
    set_calendar(campaigns_root, THREE.replace("Thaw, days: 30", "Thaw, days: 1"))
    advance(client, vale, hours=-1)
    assert timers(client, vale)[0]["left"] == 180
    assert calendar(client, vale)["today"]["time"] == "07:00"


# === T6.56: unknown pack keys warn ========================================================================


DESIGN = Path(__file__).resolve().parents[3] / "docs" / "DESIGN_dm_suite.md"


def pack_file(folder, doc, name="homebrew"):
    (folder / "packs").mkdir(exist_ok=True)
    p = folder / "packs" / f"{name}.yaml"
    p.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8", newline="\n")
    return p


def test_t656_a_misspelt_data_key_warns_and_the_entry_still_loads(tmp_path):
    p = pack_file(tmp_path, {"pack": "homebrew", "entries": [
        {"kind": "feat", "slug": "sturdy", "name": "Sturdy", "data": {"desc": "Tough.", "hp_per_lvl": 2}}]})
    _, _, entries, errors, warnings = P.read_pack_full(p)
    assert [e["slug"] for e in entries] == ["sturdy"] and errors == []
    assert warnings == ["homebrew.yaml entry 1 (feat sturdy): unknown key 'hp_per_lvl' is ignored "
                        "(did you mean hp_per_level?)"]
    assert P.read_pack(p)[3] == []                          # the old four-part reader is unchanged


def test_t656_unknown_keys_at_the_top_and_on_an_entry(tmp_path):
    p = pack_file(tmp_path, {"pack": "homebrew", "audeince": "all", "imported": {"book": "b.txt", "kind": "feat"},
                             "entries": [{"kind": "feat", "slug": "sturdy", "name": "Sturdy", "notes": "mine",
                                          "data": {"desc": "Tough."}}]})
    w = P.read_pack_full(p)[4]
    assert w == ["homebrew.yaml: unknown key 'audeince' is ignored (did you mean audience?)",
                 "homebrew.yaml entry 1 (feat sturdy): unknown key 'notes' is ignored"]


def test_t656_nested_shapes_the_schema_knows_warn_too():
    data = {"hit_die": 10, "features": [
        {"level": 1, "name": "Start", "lvl": 2},
        {"level": 2, "name": "Style", "choose": {"count": 1, "cnt": 2, "options": [{"slug": "a", "name": "A",
                                                                                   "nmae": "x"}]}}],
        "resources": [{"id": "vigil", "name": "Vigil", "max": 2, "refill": "short", "refil": "long"}],
        "prepares": {"ability": "wis", "divisor": 2, "bonus": 1}}
    assert packschema.problems("class", data) == []
    assert packschema.unknown_keys("class", data) == [
        "features[1]: unknown key 'lvl' is ignored (did you mean level?)",
        "features[2].choose: unknown key 'cnt' is ignored (did you mean count?)",
        "features[2].choose.options[1]: unknown key 'nmae' is ignored (did you mean name?)",
        "resources[1]: unknown key 'refil' is ignored (did you mean refill?)",
        "prepares: unknown key 'bonus' is ignored"]
    race = {"ability_bonus_options": {"choose": 2, "from": ["str", "dex"], "amount": 1, "amonut": 2}}
    assert packschema.unknown_keys("race", race) == [
        "ability_bonus_options: unknown key 'amonut' is ignored (did you mean amount?)"]
    # a kind with no schema of its own knows the SRD's keys for it
    assert packschema.unknown_keys("monster", {"armor_class": [], "hit_pionts": 3}) == [
        "unknown key 'hit_pionts' is ignored (did you mean hit_points?)"]


def test_t656_every_srd_entry_loads_with_no_warnings():
    for name, kind in SRD_KINDS.items():
        for d in json.loads((DATA_DIR / f"5e-SRD-{name}.json").read_text(encoding="utf-8")):
            entry = {"kind": kind, "slug": d["index"], "name": d["name"], "data": d}
            assert P.unknown_in_entry(entry) == [], (kind, d["index"])


def test_t656_the_design_example_and_the_test_packs_load_with_no_warnings(tmp_path):
    text = DESIGN.read_text(encoding="utf-8")
    block = re.search(r"```yaml\n(pack: homebrew\n.*?)```", text, re.S).group(1)
    p = pack_file(tmp_path, yaml.safe_load(block))
    _, _, entries, errors, warnings = P.read_pack_full(p)
    assert entries and errors == [] and warnings == []
    p = pack_file(tmp_path, {"pack": "fixture", "audience": "all", "entries": ENTRIES}, "fixture")
    _, _, entries, errors, warnings = P.read_pack_full(p)
    assert len(entries) == len(ENTRIES) and errors == [] and warnings == []


def test_t656_the_pack_status_lists_warnings(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    pack_file(campaigns_root / "vale", {"pack": "homebrew", "entries": [
        {"kind": "feat", "slug": "sturdy", "name": "Sturdy", "data": {"desc": "Tough.", "hp_per_lvl": 2}}]})
    (st,) = client.get(f"/api/campaigns/{cid}/packs", headers=auth(t["dm"])).json()
    assert st["entries"] == 1 and st["errors"] == []
    assert st["warnings"] == ["homebrew.yaml entry 1 (feat sturdy): unknown key 'hp_per_lvl' is ignored "
                              "(did you mean hp_per_level?)"]


def test_t656_the_homebrew_editor_says_what_it_ignored(world, client):
    t, cid = world["tokens"], world["cid"]
    url = f"/api/campaigns/{cid}/packs/homebrew/entries/feat/sturdy"
    r = client.put(url, json={"name": "Sturdy", "data": {"desc": "Tough.", "hp_per_level": 2}}, headers=auth(t["dm"]))
    assert r.status_code == 200 and r.json()["warnings"] == []
    r = client.put(url, json={"name": "Sturdy", "data": {"desc": "Tough.", "hp_per_lvl": 2}}, headers=auth(t["dm"]))
    assert r.status_code == 200
    assert r.json()["warnings"] == ["entry (feat sturdy): unknown key 'hp_per_lvl' is ignored (did you mean hp_per_level?)"]


def test_t656_imports_of_every_kind_carry_no_unknown_keys(tmp_path):
    for kind, text in (("monster", DRAKE + "\n" + ADEPT), ("item", ITEMS), ("feat", FEATS),
                       ("subclass", SUBCLASSES), ("race", RACES), ("background", BACKGROUNDS),
                       ("spell", FIXTURE_SPELLS)):
        rep = RUN.run(_book(tmp_path, text, f"{kind}.txt"), kind, f"t-{kind}", tmp_path / "camp")
        assert not [w for w in rep.warnings if "unknown key" in w[1]], (kind, rep.warnings)
        assert P.read_pack_full(rep.pack_path)[4] == [], kind


def test_t656_the_import_report_lists_unknown_keys(tmp_path, monkeypatch):
    real = RUN.KINDS["feat"]

    def odd(lines):
        res = real(lines)
        for e in res.entries:
            e["hp_per_lvl"] = 1
        return res
    monkeypatch.setitem(RUN.KINDS, "feat", odd)
    rep = RUN.run(_book(tmp_path, FEATS), "feat", "feats", tmp_path / "camp")
    got = [w for w in rep.warnings if "unknown key" in w[1]]
    assert got and all("hp_per_lvl" in w[1] for w in got) and len(got) == rep.parsed
    assert "unknown key 'hp_per_lvl' is ignored" in rep.report_path.read_text(encoding="utf-8")


# === T6.57: subclass sidebars and fragments ===============================================================


def subclasses(text, cls=None):
    res = E.parse_subclasses(book_lines(text), cls=cls)
    return res, {e["name"]: e for e in res.entries}


def levels(e):
    return [f["level"] for f in e["features"]]


SIDEBAR_FIRST = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE FIXTURE
Some barbarians follow the fixture, a path of quiet
fury and careful testing.

TALES OF THE FIXTURE
Those on the path keep a creed: test first, then
build, then test again, and never skip the red.

STEADY RAGE
Starting when you choose this path at 3rd level, your
rage is steady.

LEAVING THE FIXTURE
A barbarian who abandons the path loses nothing at
once, but the old habits fade over a season.

FIXTURE HIDE
Beginning at 6th level, you can't be frightened while
raging.

FIXTURE ROAR
At 10th level, your roar is loud.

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


def test_t657_a_sidebar_after_the_heading_and_one_inside_fold_into_the_subclass():
    res, by = subclasses(SIDEBAR_FIRST)
    assert set(by) == {"Path of the Fixture", "Path of the Test"}
    fx = by["Path of the Fixture"]
    assert [(f["level"], f["name"]) for f in fx["features"]] == [(3, "Steady Rage"), (6, "Fixture Hide"),
                                                                 (10, "Fixture Roar")]
    text = " ".join(fx["desc"])
    assert text.startswith("Some barbarians follow the fixture")
    assert "Tales of the Fixture. Those on the path keep a creed" in text
    assert "Leaving the Fixture. A barbarian who abandons the path" in text
    folded = [w for w in res.warnings if "folded into Path of the Fixture" in w[1]]
    assert len(folded) == 2
    assert levels(by["Path of the Test"]) == [3, 6, 10]


CUT_SHORT = """\
MARTIAL ARCHETYPES
Archetypes are chosen at 3rd level.

TEST KNIGHT
A test knight swears to the fixture and rides at the
front of every careful charge.

KNIGHTLY OATH
At 3rd level, you swear an oath to the fixture.

KNIGHTLY LORE
The lore of the test knights fills a long shelf, and
most of it is about horses.

SECOND OATH
Also at 3rd level, you swear a second oath.

STEADFAST
At 7th level, you can't be moved.

LAST STAND
At 10th level, you stand last.

FIXTURE ARCHER
A fixture archer shoots at what the tests point to,
and rarely misses twice.

FIRST ARROW
At 3rd level, you shoot first.

SECOND ARROW
At 7th level, you shoot again.
"""


def test_t657_a_subclass_cut_short_by_a_headed_fragment_gets_its_features_back():
    res, by = subclasses(CUT_SHORT)
    assert set(by) == {"Test Knight", "Fixture Archer"}
    assert [(f["level"], f["name"]) for f in by["Test Knight"]["features"]] == [
        (3, "Knightly Oath"), (3, "Second Oath"), (7, "Steadfast"), (10, "Last Stand")]
    assert "Knightly Lore. The lore of the test knights" in " ".join(by["Test Knight"]["desc"])
    assert levels(by["Fixture Archer"]) == [3, 7]
    assert any("Knightly Lore" in w[0] and "folded into Test Knight" in w[1] for w in res.warnings)


SAME_STYLE = """\
MONASTIC TRADITIONS
Traditions are chosen at 3rd level.

WAY OF THE FIXTURE
Monks of the fixture study the test until it passes,
and then they study it again.

FIXTURE PALM
At 3rd level, your palm is steady.

WAY OF THE TEST
Monks of the test trust only what they have checked
with their own two hands.

TEST PALM
At 3rd level, your palm is checked.

TEST STEP
At 6th level, your step is checked.
"""


def test_t657_a_short_subclass_stays_when_the_next_heading_has_the_groups_style():
    _, by = subclasses(SAME_STYLE)
    assert set(by) == {"Way of the Fixture", "Way of the Test"}
    assert levels(by["Way of the Fixture"]) == [3] and levels(by["Way of the Test"]) == [3, 6]


TAGGED = """\
SACRED OATHS
Oaths are taken at 3rd level.

OATH OF THE FIXTURE
Paladins of the fixture swear to keep every test green
and every build clean.

FIXTURE VOW
3rd-level Oath of the Fixture feature
You vow to test first.

THE FIXTURE CODE
The code is long, and every paladin of the fixture can
recite the first page of it from memory.

FIXTURE AURA
7th-level Oath of the Fixture feature
Allies near you pass their checks.

FIXTURE AVATAR
20th-level Oath of the Fixture feature
You become the fixture.

OATH OF THE TFST
Paladins of the test swear to check twice and to trust
only what they have checked.

TEST VOW
3rd-level Oath of the Test feature
You vow to check twice.

TEST AURA
7th-level Oath of the Test feature
Allies near you check twice.

OPTIONAL TEST STYLE
Paladins who want another fighting style may take this
one, which the fixture book adds to the class.

GUARDED STEP
2nd-level paladin feature
You step carefully.

STEADY HAND
5th-level paladin feature
Your hand is steady.
"""


def test_t657_level_lines_that_name_the_subclass_or_a_class_decide():
    res, by = subclasses(TAGGED)
    assert set(by) == {"Oath of the Fixture", "Oath of the Test"}
    assert levels(by["Oath of the Fixture"]) == [3, 7, 20]
    assert "The Fixture Code. The code is long" in " ".join(by["Oath of the Fixture"]["desc"])
    # the scan misread the heading; the features' own level lines name it
    assert levels(by["Oath of the Test"]) == [3, 7]
    assert any("Oath of the Tfst" in w[1] for w in res.warnings if w[0] == "Oath of the Test")
    # features whose level lines name a class are the class's, not a subclass's
    assert any("Optional Test Style" in w[0] and "paladin" in w[1] for w in res.skipped), res.skipped


CLASS_FEATURES = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE FIXTURE
Some barbarians follow the fixture, a path of quiet
fury and careful testing.

STEADY RAGE
At 3rd level, your rage is steady.

FIXTURE HIDE
At 6th level, you can't be frightened while raging.

FIXTURE ROAR
At 14th level, your roar is loud.

LATE LESSON
At 2nd level, you learn a late lesson, which should
have come before the others and didn't.

CREATING A FIXTURE BARBARIAN
When you make a fixture barbarian, think about where
the fixture came from and who taught you to test.

QUICK START
At 1st level, you start quickly.

UNARMORED TEST
Also at 1st level, you test without armor.

EMPTY HEADING
A heading with prose under it and no features at all
comes last, and is no subclass of anything.
"""


def test_t657_fragments_below_the_subclass_level_running_back_or_without_features_are_dropped():
    res, by = subclasses(CLASS_FEATURES)
    assert set(by) == {"Path of the Fixture"}
    assert levels(by["Path of the Fixture"]) == [3, 6, 14]
    why = {w: r for w, r in res.skipped}
    assert any("Late Lesson" in w and "back" in r for w, r in why.items()), why
    assert any("Creating a Fixture Barbarian" in w and "below" in r for w, r in why.items()), why
    assert any("Empty Heading" in w and "no features" in r for w, r in why.items()), why


OPTIONS_AFTER = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE FIXTURE
Some barbarians follow the fixture, a path of quiet
fury and careful testing.

STEADY RAGE
At 3rd level, your rage is steady.

FIXTURE HIDE
At 6th level, you can't be frightened while raging.

FIXTURE ROAR
At 10th level, your roar is loud.

FIXTURE BOONS
Any barbarian may take one of these boons when the
table agrees, whatever path they walk.

FIRST BOON
Prerequisite: 5th level
You gain the first boon.

SECOND BOON
Prerequisite: 7th level
You gain the second boon.

THIRD BOON
Prerequisite: 9th level
You gain the third boon.
"""


def test_t657_a_list_of_options_at_levels_the_class_gets_no_subclass_feature_is_dropped():
    res, by = subclasses(OPTIONS_AFTER)
    assert set(by) == {"Path of the Fixture"} and levels(by["Path of the Fixture"]) == [3, 6, 10]
    assert any("Fixture Boons" in w and "no subclass feature" in r for w, r in res.skipped), res.skipped


# === T6.58 and T6.59: spells with no class ================================================================

NO_LISTS = FIXTURE_SPELLS.split("WIZARD SPELLS")[0]          # the three spells, with the class lists gone
IMAGE_LISTS = NO_LISTS + """\
WIZARD SPELLS
1st-level wizard feature
"""


def classes_of(e):
    return [c["index"] for c in e["classes"]]


def owner_lists(tmp_path, doc, name="lists.yaml"):
    p = tmp_path / name
    p.write_text(doc if isinstance(doc, str) else yaml.safe_dump(doc), encoding="utf-8", newline="\n")
    return p


def test_t658_an_owner_written_class_list_fills_in_classes(tmp_path):
    lists = owner_lists(tmp_path, {"Wizard": ["Fixture Flare", "test ward"], "test-warden": ["Fixture Flare"],
                                   "Sorcerer": ["Fixture Nova"]})
    rep = RUN.run(_book(tmp_path, NO_LISTS), "spell", "sp", tmp_path / "camp", class_lists=lists)
    by = {e["name"]: e["data"] for e in yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))["entries"]}
    assert classes_of(by["Fixture Flare"]) == ["test-warden", "wizard"]
    assert classes_of(by["Test Ward"]) == ["wizard"] and classes_of(by["Fixture Spark"]) == []
    flare = next(c for c in by["Fixture Flare"]["classes"] if c["index"] == "wizard")
    assert flare == {"index": "wizard", "name": "Wizard", "url": "/api/2014/classes/wizard"}
    text = rep.report_path.read_text(encoding="utf-8")
    assert "Fixture Nova" in text and "names no spell in this book" in text
    assert "spells without a class (1): Fixture Spark" in text


def test_t658_the_owner_lists_add_to_the_books_own(tmp_path):
    lists = owner_lists(tmp_path, {"cleric": ["Test Ward"]})
    rep = RUN.run(_book(tmp_path, FIXTURE_SPELLS), "spell", "sp", tmp_path / "camp", class_lists=lists)
    by = {e["name"]: e["data"] for e in yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))["entries"]}
    assert classes_of(by["Test Ward"]) == ["cleric", "wizard"]
    assert "spells without a class" not in rep.report_path.read_text(encoding="utf-8")


@pytest.mark.parametrize("doc,why", [("- just\n- a list\n", "mapping"),
                                     ({"wizard": "Fixture Flare"}, "list"),
                                     ({"wizard": [3]}, "list"),
                                     ({"!!": ["Fixture Flare"]}, "class"),
                                     ("wizard: [unclosed\n", "YAML")])
def test_t658_a_bad_class_list_file_is_refused_before_anything_is_written(tmp_path, doc, why):
    lists = owner_lists(tmp_path, doc)
    with pytest.raises(RUN.ImportRefused, match=why):
        RUN.run(_book(tmp_path, NO_LISTS), "spell", "sp", tmp_path / "camp", class_lists=lists)
    assert not (tmp_path / "camp").exists()
    with pytest.raises(RUN.ImportRefused, match="only for --kind spell"):
        RUN.run(_book(tmp_path, FEATS), "feat", "ft", tmp_path / "camp", class_lists=owner_lists(
            tmp_path, {"wizard": ["x"]}, "ok.yaml"))
    with pytest.raises(RUN.ImportRefused, match="isn't a file"):
        RUN.run(_book(tmp_path, NO_LISTS), "spell", "sp", tmp_path / "camp", class_lists=tmp_path / "missing.yaml")


def test_t658_the_cli_takes_class_lists(tmp_path, capsys):
    from dmsuite.__main__ import main
    lists = owner_lists(tmp_path, {"wizard": ["Fixture Spark"]})
    code = main(["import", str(_book(tmp_path, NO_LISTS)), "--kind", "spell", "--pack", "sp",
                 "--campaign", str(tmp_path / "camp"), "--class-lists", str(lists)])
    assert code == 0
    assert "spells without a class (2)" in capsys.readouterr().out


RAW = """\
WIZARD SPELLS
1st-level wizard feature
A fixture wizard may learn these too, as well as the
ones any wizard can, and the table below sets them out.
CANTRIP (O LEVEL)
Fixture Spark (evoc.)
1ST LEVEL
Testward (abjur., ritual)
2ND LFVFI
Mirror image Fixture
flare (evoc.)
LANTERN LORE
1st-level wizard feature
A long paragraph about lanterns follows here, which is no
part of any spell list at all.
\f
SORCERER SPELLS LANTERN NOTES
1st-level sorcerer feature
A fixture sorcerer may learn these as well.
2ND LEVEL 6TH LEVEL
Fixture flare Sunbeam
"""


def test_t659_the_raw_text_gives_classes_the_layout_text_lost():
    res = S.parse(book_lines(IMAGE_LISTS), raw=RAW)
    by = {e["name"]: e for e in res.entries}
    assert classes_of(by["Fixture Spark"]) == ["wizard"]
    assert classes_of(by["Test Ward"]) == ["wizard"]
    assert classes_of(by["Fixture Flare"]) == ["sorcerer", "wizard"]
    assert any("raw text" in w for _, w in res.warnings)
    # without the raw text they stay without a class, as before
    res = S.parse(book_lines(IMAGE_LISTS))
    assert all(e["classes"] == [] for e in res.entries)


def test_t659_the_raw_text_never_changes_a_class_the_layout_text_read():
    res = S.parse(book_lines(FIXTURE_SPELLS), raw=RAW)
    by = {e["name"]: e for e in res.entries}
    assert classes_of(by["Fixture Spark"]) == ["wizard"] and classes_of(by["Fixture Flare"]) == ["sorcerer"]


def test_t659_a_pdf_import_reads_the_raw_text_too(tmp_path, monkeypatch):
    calls = []

    def fake(path, raw=False):
        calls.append(raw)
        return RAW if raw else IMAGE_LISTS
    monkeypatch.setattr(RUN, "read_source", fake)
    book = tmp_path / "book.pdf"
    book.write_bytes(b"%PDF-1.4 fixture")
    rep = RUN.run(book, "spell", "sp", tmp_path / "camp")
    assert calls == [False, True]
    by = {e["name"]: e["data"] for e in yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))["entries"]}
    assert classes_of(by["Fixture Flare"]) == ["sorcerer", "wizard"]
    # a text file has no raw layer: one read
    calls.clear()
    RUN.run(_book(tmp_path, IMAGE_LISTS), "spell", "sp2", tmp_path / "camp")
    assert calls == [False]
