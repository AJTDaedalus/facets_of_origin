"""Phase 6.4 (T6.32-T6.36): importing the owner's books into private packs (P6-D2).

Nothing here comes from a book. The stat blocks and entries are invented, named for their shape ("Fixture
Drake", "Test Adept"), and set in the 2014 books' layout; the differential tests set the bundled SRD 5.1 data
(CC BY 4.0) as text with `tests/dmsuite/srd_text.py` and parse it back.
"""
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.packs import read_pack
from dmsuite.importer import monsters as M
from dmsuite.importer import run as RUN
from dmsuite.importer.text import book_lines, num, page_lines
from dmsuite.rules5e import monsters as engine
from tests.dmsuite import srd_text

SRD_MONSTERS = json.loads((DATA_DIR / "5e-SRD-Monsters.json").read_text(encoding="utf-8"))


def lines(text: str):
    return book_lines(text)


def one(text: str) -> dict:
    res = M.parse(lines(text))
    assert len(res.entries) == 1, (res.entries, res.skipped)
    return res.entries[0]


# --- text: columns and pages -----------------------------------------------------------------------------

TWO_COLUMNS = """\
FIXTURE PROWLER                                                     Bite. Melee Weapon Attack: +4 to hit, reach 5 ft.,
Medium beast, unaligned                                             one target. Hit: 6 (1d8 + 2) piercing damage.

Armor Class 13 (natural armor)                                      Claw. Melee Weapon Attack: +4 to hit, reach 5 ft.,
Hit Points 22 (4d8 + 4)                                             one target. Hit: 5 (1d6 + 2) slashing damage.
Speed 40 ft., climb 20 ft.

  STR        DEX       CON        INT       WIS        CHA
 14 (+2)    15 (+2)   12 (+1)     3 (-4)   12 (+1)    6 (-2)

Senses darkvision 60 ft., passive Perception 11
Languages —
Challenge 1 (200 XP)

Keen Smell. The prowler has advantage on Wisdom
(Perception) checks that rely on smell.

ACTIONS
Multiattack. The prowler makes two attacks: one
with its bite and one with its claw.
"""


def test_page_lines_reads_the_left_column_then_the_right():
    got = [ln for ln in page_lines(TWO_COLUMNS) if ln.strip()]
    assert got[0] == "FIXTURE PROWLER"
    assert got.index("ACTIONS") < got.index("Bite. Melee Weapon Attack: +4 to hit, reach 5 ft.,")
    assert got[-1] == "one target. Hit: 5 (1d6 + 2) slashing damage."


def test_a_block_split_across_two_columns_is_joined():
    m = one(TWO_COLUMNS)
    assert m["name"] == "Fixture Prowler"
    assert [a["name"] for a in m["actions"]] == ["Multiattack", "Bite", "Claw"]
    assert engine.multiattack(m) == ["Bite", "Claw"]
    assert m["speed"] == {"walk": "40 ft.", "climb": "20 ft."}
    assert m["languages"] == ""


PAGE_BREAK = """\
FIXTURE GUARD
Medium humanoid (any race), any alignment
Armor Class 16 (chain shirt, shield)
Hit Points 11 (2d8 + 2)
Speed 30 ft.
  STR     DEX     CON     INT     WIS     CHA
 13 (+1) 12 (+1) 12 (+1) 10 (+0) 11 (+0) 10 (+0)
Skills Perception +2
Senses passive Perception 12
Languages any one language (usually Common)
Challenge 1/8 (25 XP)

ACTIONS
Spear. Melee or Ranged Weapon Attack: +3 to hit, reach 5 ft.

                                                         42
\f
or range 20/60 ft., one target. Hit: 4 (1d6 + 1) piercing
damage, or 5 (1d8 + 1) piercing damage if used with two
hands to make a melee attack.
"""


def test_a_block_split_across_a_page_break_is_joined():
    m = one(PAGE_BREAK)
    spear = m["actions"][0]
    assert spear["attack_bonus"] == 3
    assert "range 20/60 ft." in spear["desc"]
    assert spear["damage"][0]["damage_dice"] == "1d6+1"
    assert m["challenge_rating"] == 0.125 and m["xp"] == 25
    assert m["type"] == "humanoid" and m["subtype"] == "any race"
    assert m["armor_class"] == [{"type": "armor", "value": 16, "armor": [
        {"index": "chain-shirt", "name": "Chain Shirt"}, {"index": "shield", "name": "Shield"}]}]


# --- monsters: what the SRD lacks, on invented blocks -----------------------------------------------------

DRAKE = """\
FIXTURE DRAKE
Huge dragon, lawful neutral
Armor Class 18 (natural armor)
Hit Points 200 (16d12 + 96)
Speed 40 ft., fly 80 ft., swim 40 ft.
  STR     DEX     CON     INT     WIS     CHA
 25 (+7) 10 (+0) 23 (+6) 14 (+2) 13 (+1) 17 (+3)
Saving Throws Dex +5, Con +11, Wis +6, Cha +8
Skills Perception +11, Stealth +5
Damage Resistances cold; bludgeoning, piercing, and slashing from nonmagical attacks
Damage Immunities lightning
Condition Immunities frightened, paralyzed
Senses blindsight 60 ft., darkvision 120 ft., passive Perception 21
Languages Common, Draconic
Challenge 15 (13,000 XP)

Legendary Resistance (3/Day). If the drake fails a
saving throw, it can choose to succeed instead.

ACTIONS
Multiattack. The drake can use its Fixture Roar. It
then makes three attacks: one with its bite and two
with its claws.
Bite. Melee Weapon Attack: +12 to hit, reach 10 ft.,
one target. Hit: 18 (2d10 + 7) piercing damage plus
5 (1d10) lightning damage.
Claw. Melee Weapon Attack: +12 to hit, reach 5 ft.,
one target. Hit: 14 (2d6 + 7) slashing damage.
Fixture Roar. Each creature of the drake's choice
within 120 feet of it must succeed on a DC 16 Wisdom
saving throw or become frightened for 1 minute.
Storm Breath (Recharge 5–6). The drake exhales
lightning in a 90-foot line. Each creature in that line
must make a DC 19 Dexterity saving throw, taking
66 (12d10) lightning damage on a failed save, or half
as much damage on a successful one.

REACTIONS
Tail Flick. When a creature hits the drake with a
melee attack, the drake gains a +2 bonus to AC
against that attack.

LEGENDARY ACTIONS
The drake can take 3 legendary actions, choosing from
the options below. Only one legendary action option
can be used at a time and only at the end of another
creature's turn. The drake regains spent legendary
actions at the start of its turn.
Notice. The drake makes a Wisdom (Perception) check.
Tail Sweep. The drake makes a claw attack.
Wing Gust (Costs 2 Actions). Each creature within
10 feet of the drake must succeed on a DC 20
Dexterity saving throw or take 14 (2d6 + 7)
bludgeoning damage and be knocked prone.

NEXT HEADING
This prose belongs to the next part of the book.
"""


def test_legendary_actions_recharge_and_per_day_from_an_invented_block():
    m = one(DRAKE)
    f = engine.features(m)
    assert f["legendary"] == 3 and f["resistance"] == 3
    assert f["actions"]["Storm Breath"]["recharge"] == 5
    breath = f["actions"]["Storm Breath"]["save"]
    assert breath == {"ability": "dex", "dc": 19, "dice": "12d10", "type": "lightning", "half": True,
                      "condition": None}
    assert f["actions"]["legendary:Wing Gust (Costs 2 Actions)"]["cost"] == 2
    assert f["actions"]["legendary:Wing Gust (Costs 2 Actions)"]["save"]["condition"] == "prone"
    assert f["actions"]["Fixture Roar"]["save"]["condition"] == "frightened"
    assert f["actions"]["Tail Flick"]["section"] == "reaction"
    assert f["multiattack"] == ["Bite", "Claw", "Claw"]
    bite = [a for a in m["actions"] if a["name"] == "Bite"][0]
    assert [(d["damage_dice"], d["damage_type"]["index"]) for d in bite["damage"]] == [
        ("2d10+7", "piercing"), ("1d10", "lightning")]
    assert m["damage_resistances"] == ["cold", "bludgeoning, piercing, and slashing from nonmagical attacks"]
    assert [c["index"] for c in m["condition_immunities"]] == ["frightened", "paralyzed"]
    assert m["senses"] == {"blindsight": "60 ft.", "darkvision": "120 ft.", "passive_perception": 21}
    saves = {p["proficiency"]["index"]: p["value"] for p in m["proficiencies"]}
    assert saves["saving-throw-con"] == 11 and saves["skill-perception"] == 11
    assert m["proficiency_bonus"] == 5 and m["hit_points_roll"] == "16d12+96"
    assert "next part of the book" not in json.dumps(m)


ADEPT = """\
TEST ADEPT
Medium humanoid (any race), any alignment
Armor Class 12 (15 with mage armor)
Hit Points 40 (9d8)
Speed 30 ft.
  STR     DEX     CON     INT     WIS     CHA
  9 (-1) 14 (+2) 11 (+0) 17 (+3) 12 (+1) 11 (+0)
Saving Throws Int +6, Wis +4
Skills Arcana +6, History +6
Senses passive Perception 11
Languages any four languages
Challenge 6 (2,300 XP)

Spellcasting. The adept is a 9th-level spellcaster. Its
spellcasting ability is Intelligence (spell save DC 14,
+6 to hit with spell attacks). The adept has the
following wizard spells prepared:
Cantrips (at will): fire bolt, light, mage hand
1st level (4 slots): detect magic, mage armor,
magic missile, shield
2nd level (3 slots): misty step, suggestion
3rd level (3 slots): counterspell, fireball, fly
4th level (3 slots): greater invisibility, ice storm
5th level (1 slot): cone of cold
Innate Spellcasting. The adept's innate spellcasting
ability is Charisma (spell save DC 11). It can innately
cast the following spells, requiring no material
components:
At will: detect thoughts
3/day each: invisibility (self only), fixture spark
1/day: plane shift

ACTIONS
Dagger. Melee or Ranged Weapon Attack: +5 to hit,
reach 5 ft. or range 20/60 ft., one target. Hit: 4
(1d4 + 2) piercing damage.
"""


def test_spellcasting_traits_from_an_invented_block():
    m = one(ADEPT)
    assert m["armor_class"][0] == {"type": "dex", "value": 12}
    assert m["armor_class"][1]["type"] == "spell" and m["armor_class"][1]["value"] == 15
    sc = [a for a in m["special_abilities"] if a["name"] == "Spellcasting"][0]["spellcasting"]
    assert sc["level"] == 9 and sc["dc"] == 14 and sc["modifier"] == 6 and sc["ability"]["index"] == "int"
    assert sc["slots"] == {"1": 4, "2": 3, "3": 3, "4": 3, "5": 1}
    names = [s["name"] for s in sc["spells"]]
    assert names[:4] == ["Fire Bolt", "Light", "Mage Hand", "Detect Magic"] and "Cone of Cold" in names
    assert {s["name"]: s["level"] for s in sc["spells"]}["Fireball"] == 3
    innate = [a for a in m["special_abilities"] if a["name"] == "Innate Spellcasting"][0]
    f = engine.features(m)
    assert f["spells"]["spell:Invisibility"]["uses"] == 3
    assert f["spells"]["spell:Fixture Spark"] == {"name": "Fixture Spark", "slug": "fixture-spark", "uses": 3}
    assert f["spells"]["spell:Plane Shift"]["uses"] == 1
    assert f["spells"]["spell:Detect Thoughts"]["uses"] is None
    assert innate["spellcasting"]["components_required"] == ["V", "S"]
    desc = [a for a in m["special_abilities"] if a["name"] == "Spellcasting"][0]["desc"]
    assert "\n1st level (4 slots): detect magic, mage armor, magic missile, shield\n" in desc


SCANNED = """\
FIXTURE  SCRAPPER
Small humanoid (fixture) , neutral evil
Armor Class l5 (leather armor, shield)
Hit Points 2l (6d6)
Speed 30ft.
   STR       DEX        CON          INT       WIS        CHA
  8 (- 1)   14 (+2)     l0 (+0)     10 (+0)   8 (- 1)    ll (+0)
Skills Stealth +6
Senses darkvision 60ft., passive Perception 9
Languages Common
Challenge l (200 XP)

Nimble Escape (2fDay). The scrapper can take the Disengage
action as a bonus action.
Fixture Trick (Recharges after a Short or Long Rest). The
scrapper vanishes until the end of its next turn.

ACTIONS
Scimitar. Melee Weapon Attack:+4 to hit , reach 5 ft . , one
target. Hit: 5 (l d6 + 2) slash in g damage.
"""


def test_scan_slips_are_read_through():
    m = one(SCANNED)
    assert m["name"] == "Fixture Scrapper" and m["subtype"] == "fixture"
    assert m["armor_class"][0]["value"] == 15 and m["hit_points"] == 21 and m["hit_dice"] == "6d6"
    assert [m[a] for a in srd_text.ABILS] == [8, 14, 10, 10, 8, 11]
    assert m["challenge_rating"] == 1 and m["speed"] == {"walk": "30 ft."}
    assert m["senses"]["darkvision"] == "60 ft."
    f = engine.features(m)
    assert f["actions"]["Nimble Escape"]["uses"] == 2
    assert f["actions"]["Fixture Trick"]["uses"] == 1
    sc = m["actions"][0]
    assert sc["attack_bonus"] == 4 and sc["damage"][0]["damage_dice"] == "1d6+2"
    assert sc["damage"][0]["damage_type"]["index"] == "slashing"


def test_num_reads_scanned_digits():
    assert num("l2") == 12 and num("ll") == 11 and num("1 20") == 120 and num("O") == 0 and num("x") is None


def test_a_block_with_no_numbers_is_skipped_with_a_reason():
    res = M.parse(lines("BROKEN THING\nMedium beast, unaligned\nArmor Class 12\nHit Points lots\nSpeed 30 ft.\n"
                         "STR DEX CON INT WIS CHA\n10 (+0) 10 (+0) 10 (+0) 10 (+0) 10 (+0) 10 (+0)\n"
                         "Senses passive Perception 10\nChallenge 1 (200 XP)\n"))
    assert res.entries == []
    assert res.skipped and "hit points" in res.skipped[0][1].lower()


# --- the SRD differential ---------------------------------------------------------------------------------

def monster_key(m: dict) -> dict:
    """The numbers a table uses from a stat block, through the engine's own reader."""
    f = engine.features(m)
    acts = {k: {kk: v[kk] for kk in ("section", "recharge", "uses", "cost", "attack", "save")} | {
        "damage": [(d["expr"], d.get("type")) for d in v["damage"]]} for k, v in f["actions"].items()}
    return {
        "size": m["size"], "type": m["type"], "subtype": m.get("subtype"), "alignment": m["alignment"],
        "ac": [(a["type"], a["value"]) for a in m["armor_class"]], "hp": m["hit_points"], "hd": m["hit_dice"],
        "roll": m["hit_points_roll"], "speed": m["speed"], "abilities": [m[a] for a in srd_text.ABILS],
        "profs": sorted((p["proficiency"]["index"], p["value"]) for p in m["proficiencies"]),
        "vuln": m["damage_vulnerabilities"], "res": m["damage_resistances"], "imm": m["damage_immunities"],
        "cond": [c["index"] for c in m["condition_immunities"]], "senses": m["senses"],
        "languages": m["languages"], "cr": m["challenge_rating"], "xp": m["xp"], "pb": m["proficiency_bonus"],
        "actions": acts, "spells": f["spells"], "legendary": f["legendary"], "resistance": f["resistance"],
        "multiattack": f["multiattack"], "magical": f["magical"],
    }


def _srd_multiattack(m: dict) -> list[str]:
    """The SRD's multiattack as the engine reads it, or its first option where it records options (the engine
    reads only a fixed list; the importer gives the first option, which is the one the text leads with)."""
    got = engine.multiattack(m)
    if got:
        return got
    for a in m.get("actions") or []:
        opts = ((a.get("action_options") or {}).get("from") or {}).get("options") or []
        if a.get("name") == "Multiattack" and opts:
            first = opts[0]
            items = first.get("items") if first.get("option_type") == "multiple" else [first]
            attacks = {x["name"] for x in m["actions"] if x.get("attack_bonus") is not None}
            return [i["action_name"] for i in items for _ in range(int(i.get("count", 1)))
                    if i["action_name"] in attacks]
    return []


# Where the SRD data and the SRD's own text disagree, the text wins; each pair is checked by hand.
SRD_TEXT_SLIPS = {
    # the desc has no stop before the next entry, so the next entry reads as part of this one
    ("frog", "Standing Leap"), ("giant-frog", "Standing Leap"), ("giant-toad", "Standing Leap"),
    ("killer-whale", "Keen Hearing"), ("erinyes", "Longsword"),
    # the SRD data says half damage on a save the text gives no damage for
    ("otyugh", "Tentacle Slam"),
    # the SRD data drops the spear's own piercing damage and keeps only the fire
    ("salamander", "Spear"),
}
# Multiattacks whose SRD list isn't what the text's first option says: an attack named in the plural that
# the block names in the singular (dragon turtle), "each one with a different weapon" (lizardfolk), the
# second of two choices (oni), a shortsword the text adds in a second sentence (veteran), and "only one of
# which can be a bite" (vampire spawn). Two blocks whose SRD list takes in a second sentence, where the
# veteran's doesn't: the grick's beak after a hit and the half-red dragon veteran's shortsword.
SRD_MULTIATTACK_SLIPS = {"dragon-turtle", "lizardfolk", "oni", "veteran", "vampire-spawn", "grick",
                         "half-red-dragon-veteran"}


def monster_diff(m: dict, got: dict) -> dict:
    """What a parsed block gets wrong against the bundled SRD entry. The SRD data is uneven in a few
    fields, so these are checked one way: a save the SRD doesn't record (it lists a DC on some attacks and
    not others), extra damage beyond the SRD's first (it records the hit's extra damage on some attacks and
    not others), an attack bonus of 0 on an entry with no attack, and option entries ("Fire Breath" under
    "Breath Weapons", which the SRD keeps as options inside one action)."""
    want, have = monster_key(m), monster_key(got)
    diff = {k: (want[k], have[k]) for k in want if k not in ("actions", "multiattack") and want[k] != have[k]}
    forms = bool(m.get("forms")) or "Form" in m["name"]
    if _srd_multiattack(m) != have["multiattack"] and not forms and m["index"] not in SRD_MULTIATTACK_SLIPS:
        diff["multiattack"] = (_srd_multiattack(m), have["multiattack"])
    descs = {a["name"]: a.get("desc", "") for k in engine.SECTIONS for a in m.get(k[0]) or []}
    options = " ".join(a.get("desc", "") for k in engine.SECTIONS for a in m.get(k[0]) or []
                       if a.get("options") or a.get("attacks") or "the following" in a.get("desc", ""))
    acts = {}
    for name in set(want["actions"]) | set(have["actions"]):
        w, h = want["actions"].get(name), have["actions"].get(name)
        if (m["index"], name.removeprefix("legendary:")) in SRD_TEXT_SLIPS:
            continue
        if w is None:
            # a shapechanger's SRD form entries leave out traits the book's one block gives every form
            if name.removeprefix("legendary:") not in options and not forms:
                acts[name] = ("not in the SRD", h)
            continue
        if h is None:
            acts[name] = (w, "missing")
            continue
        bad = {}
        for k in ("section", "recharge", "uses", "cost"):
            if w[k] != h[k]:
                bad[k] = (w[k], h[k])
        attack = w["attack"] if w["attack"] or "Attack:" in descs.get(name.removeprefix("legendary:"), "") else None
        if attack != h["attack"]:
            bad["attack"] = (attack, h["attack"])
        if w["save"] is not None and h["save"] is None:
            bad["save"] = (w["save"], None)
        elif w["save"] is not None:
            keys = ("ability", "dc", "half", "condition") + (("dice", "type") if w["damage"] else ())
            if any(w["save"][k] != h["save"][k] for k in keys):
                bad["save"] = (w["save"], h["save"])
        if w["damage"] and h["damage"][:1] != w["damage"][:1]:
            bad["damage"] = (w["damage"], h["damage"])
        if bad:
            acts[name] = bad
    if acts:
        diff["actions"] = acts
    return diff


def _srd_book(entries, render):
    out = []
    for e in entries:
        out += render(e) + [""]
    return srd_text.two_column_pages(out)


@pytest.fixture(scope="module")
def parsed_srd_monsters():
    return M.parse(book_lines(_srd_book(SRD_MONSTERS, srd_text.monster_text)))


def test_every_srd_monster_set_as_text_parses_back_to_the_bundled_numbers(parsed_srd_monsters):
    res = parsed_srd_monsters
    by_name = {e["name"].lower(): e for e in res.entries}
    assert not res.skipped, res.skipped[:5]
    missing = [m["index"] for m in SRD_MONSTERS if m["name"].lower() not in by_name]
    assert not missing, missing[:10]
    bad = {m["index"]: d for m in SRD_MONSTERS if (d := monster_diff(m, by_name[m["name"].lower()]))}
    assert not bad, f"{len(bad)} mismatches; first: {list(bad.items())[:3]}"


# --- the command ------------------------------------------------------------------------------------------

def _campaign(tmp_path: Path) -> Path:
    c = tmp_path / "books"
    c.mkdir()
    (c / "campaign.yaml").write_text("title: Books\nslug: books\nsystem: dnd5e-2014\nprivate: true\n", encoding="utf-8", newline="\n")
    return c


def _book(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "book.txt"
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def test_import_writes_a_pack_that_loads_with_no_errors(tmp_path):
    camp = _campaign(tmp_path)
    rep = RUN.run(_book(tmp_path, DRAKE + "\n" + ADEPT), "monster", "fixture-monsters", camp)
    pack = camp / "packs" / "fixture-monsters.yaml"
    name, audience, entries, errors = read_pack(pack)
    assert errors == [] and audience == "gm" and len(entries) == 2
    assert {e["slug"] for e in entries} == {"fixture-drake", "test-adept"}
    assert rep.parsed == 2 and (camp / "packs" / "fixture-monsters.report.txt").is_file()
    assert "parsed 2" in (camp / "packs" / "fixture-monsters.report.txt").read_text(encoding="utf-8")


def test_dry_run_writes_nothing(tmp_path, capsys):
    camp = _campaign(tmp_path)
    book = _book(tmp_path, DRAKE)
    before = sorted(p.name for p in tmp_path.rglob("*"))
    rep = RUN.run(book, "monster", "fixture-monsters", camp, dry_run=True)
    assert rep.parsed == 1
    assert sorted(p.name for p in tmp_path.rglob("*")) == before


def test_re_running_replaces_the_pack_atomically(tmp_path):
    camp = _campaign(tmp_path)
    RUN.run(_book(tmp_path, DRAKE + "\n" + ADEPT), "monster", "fixture-monsters", camp)
    RUN.run(_book(tmp_path, ADEPT), "monster", "fixture-monsters", camp)
    _, _, entries, errors = read_pack(camp / "packs" / "fixture-monsters.yaml")
    assert [e["slug"] for e in entries] == ["test-adept"] and errors == []
    assert not [p for p in (camp / "packs").iterdir() if p.name.endswith(".tmp")]


def test_import_refuses_a_folder_inside_a_git_repository(tmp_path):
    repo = tmp_path / "somerepo"
    (repo / "campaigns").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    camp = repo / "campaigns" / "books"
    with pytest.raises(RUN.ImportRefused, match="git repository"):
        RUN.run(_book(tmp_path, DRAKE), "monster", "fixture-monsters", camp)
    assert not camp.exists()


def test_import_refuses_this_repository(tmp_path):
    here = Path(__file__).resolve().parent / "not-a-campaign"
    with pytest.raises(RUN.ImportRefused):
        RUN.run(_book(tmp_path, DRAKE), "monster", "fixture-monsters", here)
    assert not here.exists()


def test_import_refuses_a_worktree_style_git_file(tmp_path):
    repo = tmp_path / "wt"
    repo.mkdir()
    (repo / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8", newline="\n")
    with pytest.raises(RUN.ImportRefused):
        RUN.run(_book(tmp_path, DRAKE), "monster", "x", repo / "camp")


def test_a_bad_pack_name_or_kind_is_refused(tmp_path):
    camp = _campaign(tmp_path)
    with pytest.raises(RUN.ImportRefused, match="pack name"):
        RUN.run(_book(tmp_path, DRAKE), "monster", "Bad Name!", camp)
    with pytest.raises(RUN.ImportRefused, match="kind"):
        RUN.run(_book(tmp_path, DRAKE), "vehicle", "x", camp)


def test_the_cli_imports_and_dry_runs(tmp_path, capsys):
    from dmsuite.__main__ import main
    camp = _campaign(tmp_path)
    book = _book(tmp_path, DRAKE)
    assert main(["import", str(book), "--kind", "monster", "--pack", "fx", "--campaign", str(camp),
                 "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "parsed 1" in out and not (camp / "packs").exists()
    assert main(["import", str(book), "--kind", "monster", "--pack", "fx", "--campaign", str(camp)]) == 0
    assert yaml.safe_load((camp / "packs" / "fx.yaml").read_text(encoding="utf-8"))["audience"] == "gm"
    assert main(["import", str(book), "--kind", "monster", "--pack", "fx",
                 "--campaign", str(Path(__file__).resolve().parent)]) == 1
    assert "git repository" in capsys.readouterr().err


def test_an_empty_campaign_folder_gets_a_campaign_file(tmp_path):
    camp = tmp_path / "fresh"
    RUN.run(_book(tmp_path, DRAKE), "monster", "fx", camp)
    data = yaml.safe_load((camp / "campaign.yaml").read_text(encoding="utf-8"))
    assert data["title"] and data["slug"] == "fresh" and data["private"] is True


BANDS = """\
FIXTURE WARDEN                                                    Sweep. Melee Weapon Attack: +6 to hit, reach 10 ft.,
Large construct, unaligned                                        one target. Hit: 13 (2d8 + 4) bludgeoning damage.
Armor Class 17 (natural armor)                                    Pound. Melee Weapon Attack: +6 to hit, reach 5 ft.,
Hit Points 85 (10d10 + 30)                                        one target. Hit: 11 (2d6 + 4) bludgeoning damage.
Speed 30 ft.
  STR     DEX     CON     INT     WIS     CHA
 18 (+4)  9 (-1) 16 (+3)  3 (-4) 10 (+0)  1 (-5)
Senses darkvision 60 ft., passive Perception 10
Languages —
Challenge 5 (1,800 XP)
ACTIONS
Multiattack. The warden makes two attacks: one
with its sweep and one with its pound.



TEST SPRITELING                                                   Prick. Melee Weapon Attack: +5 to hit, reach 5 ft.,
Tiny fey, neutral good                                            one target. Hit: 2 (1d4) piercing damage.
Armor Class 15                                                    Vanish (1/Day). The spriteling turns invisible until
Hit Points 3 (1d4 + 1)                                            the start of its next turn.
Speed 10 ft., fly 40 ft.
  STR     DEX     CON     INT     WIS     CHA
  3 (-4) 18 (+4) 12 (+1) 14 (+2) 13 (+1) 11 (+0)
Senses passive Perception 13
Languages Sylvan
Challenge 1/4 (50 XP)
ACTIONS
Multiattack. The spriteling makes two prick
attacks.
"""


def test_two_blocks_set_in_bands_across_the_page_each_stay_whole():
    res = M.parse(lines(BANDS))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Warden", "Test Spriteling"}
    assert [a["name"] for a in by["Fixture Warden"]["actions"]] == ["Multiattack", "Sweep", "Pound"]
    assert engine.multiattack(by["Fixture Warden"]) == ["Sweep", "Pound"]
    assert [a["name"] for a in by["Test Spriteling"]["actions"]] == ["Multiattack", "Prick", "Vanish"]
    assert engine.features(by["Test Spriteling"])["actions"]["Vanish"]["uses"] == 1


def test_an_untitled_block_is_kept_under_a_name_to_rename():
    text = TWO_COLUMNS.replace("FIXTURE PROWLER", "")
    res = M.parse(lines(text))
    assert [e["name"] for e in res.entries] == ["Untitled Block Page 1"]
    assert any("rename" in w for _, w in res.warnings)


# --- spells -----------------------------------------------------------------------------------------------

from dmsuite.importer import spells as S  # noqa: E402

SRD_SPELLS = json.loads((DATA_DIR / "5e-SRD-Spells.json").read_text(encoding="utf-8"))

FIXTURE_SPELLS = """\
FIXTURE FLARE
2nd-level evocation
Casting Time: 1 action
Range: 90 feet
Components: V, S, M (a pinch of fixture dust worth at
least 10 gp, which the spell consumes)
Duration: Instantaneous
A streak of fixture light strikes a point you choose. Each
creature in a 10-foot-radius sphere must make a Dexterity
saving throw. A creature takes 3d8 radiant damage on a
failed save, or half as much damage on a successful one.
At Higher Levels. When you cast this spell using a spell
slot of 3rd level or higher, the damage increases by 1d8
for each slot level above 2nd.

TEST WARD
1st-level abjuration (ritual)
Casting Time: 1 minute
Range: Self (10-foot radius)
Components: V, S
Duration: Concentration, up to 1 hour
A faint fixture ward surrounds you.

FIXTURE SPARK
Evocation cantrip
Casting Time: 1 action
Range: 60 feet
Components: V, S
Duration: Instantaneous
Make a ranged spell attack against the target. On a hit,
it takes 1d10 lightning damage.

WIZARD SPELLS
CANTRIPS (0 LEVEL)
Fixture Spark
1ST LEVEL
Test Ward
SORCERER SPELLS
2ND LEVEL
Fixture Flare
"""


def test_invented_spells_read_with_components_ritual_concentration_and_classes():
    res = S.parse(lines(FIXTURE_SPELLS))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Flare", "Test Ward", "Fixture Spark"}
    flare = by["Fixture Flare"]
    assert flare["level"] == 2 and flare["school"]["index"] == "evocation"
    assert flare["components"] == ["V", "S", "M"]
    assert flare["material"].startswith("A pinch of fixture dust worth at least 10 gp")
    assert flare["damage"][0]["damage_type"]["index"] == "radiant"
    assert flare["damage"][0]["damage_at_slot_level"]["2"] == "3d8"
    assert flare["dc"]["dc_type"]["index"] == "dex" and flare["dc"]["dc_success"] == "half"
    assert flare["higher_level"][0].startswith("When you cast this spell using a spell slot of 3rd level")
    assert [c["index"] for c in flare["classes"]] == ["sorcerer"]
    ward = by["Test Ward"]
    assert ward["ritual"] and ward["concentration"] and ward["duration"] == "Up to 1 hour"
    assert ward["range"] == "Self (10-foot radius)" and ward["casting_time"] == "1 minute"
    assert [c["index"] for c in ward["classes"]] == ["wizard"]
    spark = by["Fixture Spark"]
    assert spark["level"] == 0 and spark["attack_type"] == "ranged"
    assert spark["damage"][0]["damage_at_character_level"]["1"] == "1d10"


def _class_lists(spells: list[dict]) -> list[str]:
    """The SRD's class spell lists set as a book sets them: a heading per class, then names by level."""
    out = []
    classes = sorted({c["index"] for s in spells for c in s["classes"]})
    for cls in classes:
        out.append(f"{cls.upper()} SPELLS")
        for lv in range(10):
            names = sorted(s["name"] for s in spells if s["level"] == lv and cls in [c["index"] for c in s["classes"]])
            if names:
                out.append("CANTRIPS (0 LEVEL)" if lv == 0 else f"{srd_text._level(lv).upper()} LEVEL")
                out += names
        out.append("")
    return out


def spell_key(s: dict) -> dict:
    dmg = (s.get("damage") or [{}])[0]
    return {
        "level": s["level"], "school": s["school"]["index"], "casting_time": s["casting_time"].split(",")[0],
        "range": s["range"].split("(")[0].strip(), "components": s["components"], "ritual": s["ritual"],
        "material": re.sub(r"(\d)\s*gp", r"\1 gp", (s.get("material") or "").lower().rstrip(".")),
        "duration": s["duration"].lower(),
        "concentration": s["concentration"], "higher": bool(s.get("higher_level")),
        "attack": s.get("attack_type"), "dc": ((s.get("dc") or {}).get("dc_type") or {}).get("index"),
        "damage_type": (dmg.get("damage_type") or {}).get("index"),
        "classes": sorted(c["index"] for c in s["classes"]),
    }


# SRD spells whose structured data disagrees with their own text, checked by hand: the key and the reason.
SPELL_TEXT_SLIPS: dict[tuple[str, str], str] = {
    ("faithful-hound", "attack"): "the data calls it a melee attack; the text only says the hound bites",
}


def test_every_srd_spell_set_as_text_parses_back_to_the_bundled_fields():
    lines_ = []
    for s in SRD_SPELLS:
        lines_ += srd_text.spell_text(s) + [""]
    lines_ += _class_lists(SRD_SPELLS)
    res = S.parse(book_lines(srd_text.two_column_pages(lines_)))
    by = {e["name"].lower(): e for e in res.entries}
    missing = [s["index"] for s in SRD_SPELLS if s["name"].lower() not in by]
    assert not missing, (missing[:10], res.skipped[:5])
    bad = {}
    for s in SRD_SPELLS:
        want, got = spell_key(s), spell_key(by[s["name"].lower()])
        # The SRD data leaves out some saves, attacks and damage its own text states; reading more than the
        # data holds is fine, reading less or reading it differently is not.
        diff = {k: (want[k], got[k]) for k in want if want[k] != got[k] and (s["index"], k) not in SPELL_TEXT_SLIPS
                and not (k in ("attack", "dc", "damage_type") and want[k] is None)}
        if diff:
            bad[s["index"]] = diff
    assert not bad, f"{len(bad)} mismatches; first: {list(bad.items())[:4]}"


# --- items, feats, subclasses, races, backgrounds ----------------------------------------------------------

from dmsuite.importer import entries as E  # noqa: E402
from dmsuite.rules5e import packschema  # noqa: E402

ITEMS = """\
FIXTURE LANTERN
Wondrous item, uncommon (requires attunement)
While attuned to this fixture lantern, you can speak its
command word to make it shine.

TEST ROD OF SPARKS
Rod, very rare (requires attunement by a spellcaster)
This rod has 7 charges. While holding it, you can use an
action to expend 1 charge and loose a spark.
The rod regains 1d6 + 1 expended charges daily at dawn.

FIXTURE BLADE
Weapon (any sword), rare
You gain a +1 bonus to attack and damage rolls made
with this magic weapon.
"""


def test_invented_items_read_type_rarity_attunement_and_charges():
    res = E.parse_items(lines(ITEMS))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Lantern", "Test Rod of Sparks", "Fixture Blade"}
    lantern = by["Fixture Lantern"]
    assert lantern["equipment_category"]["index"] == "wondrous-items"
    assert lantern["rarity"]["name"] == "Uncommon" and lantern["attunement"] is True
    assert lantern["desc"][0] == "Wondrous item, uncommon (requires attunement)"
    rod = by["Test Rod of Sparks"]
    assert rod["rarity"]["name"] == "Very Rare" and rod["attunement"] == "by a spellcaster"
    assert rod["charges"] == 7 and rod["recharge"] == "1d6 + 1 daily at dawn"
    blade = by["Fixture Blade"]
    assert blade["equipment_category"]["index"] == "weapon" and "attunement" not in blade
    assert all(e["_kind"] == "magic-item" for e in res.entries)


FEATS = """\
FIXTURE FOCUS
Prerequisite: Intelligence or Wisdom 13 or higher
You have practised a fixture discipline, gaining the
following benefits:
• Increase your Intelligence or Wisdom score by 1, to a
maximum of 20.
• You can't be surprised while you are conscious.

TEST GRIT
You are tougher than fixtures usually are. You gain the
following benefits:
• Increase your Constitution score by 1, to a maximum of 20.
• Your hit point maximum increases by an amount equal to
twice your level when you gain this feat.

FIXTURE INVOCATION
Prerequisite: 7th level
You can cast a fixture spell once.
"""


def test_invented_feats_read_prerequisites_and_increases():
    res = E.parse_feats(lines(FEATS))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Focus", "Test Grit"}
    focus = by["Fixture Focus"]
    assert focus["prerequisite"] == "Intelligence or Wisdom 13 or higher"
    assert focus["ability_increase"] == {"from": ["int", "wis"], "amount": 1}
    assert focus["desc"][1] == "• Increase your Intelligence or Wisdom score by 1, to a maximum of 20."
    grit = by["Test Grit"]
    assert grit["ability_increase"] == {"con": 1} and "prerequisites" not in grit
    assert not packschema.problems("feat", by["Test Grit"])
    assert not packschema.problems("feat", focus)


SUBCLASSES = """\
PRIMAL PATHS
Paths are chosen at 3rd level.

PATH OF THE FIXTURE
Some barbarians follow the fixture, a path of quiet
fury and careful testing.

STEADY RAGE
Starting when you choose this path at 3rd level, your
rage is steady.

FIXTURE HIDE
Beginning at 6th level, you can't be frightened while
raging.

PATH OF THE TEST
Other barbarians take the path of the test, trusting
in what can be checked twice.

CHECKED STRIKE
At 3rd level, your strikes are checked.

CHAPTER 4: PERSONALITY
"""


def test_invented_subclasses_read_class_features_and_levels():
    res = E.parse_subclasses(lines(SUBCLASSES))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Path of the Fixture", "Path of the Test"}
    fx = by["Path of the Fixture"]
    assert fx["class"] == "barbarian"
    assert [(f["level"], f["name"]) for f in fx["features"]] == [(3, "Steady Rage"), (6, "Fixture Hide")]
    assert fx["desc"][0].startswith("Some barbarians follow the fixture")
    assert not packschema.problems("subclass", fx)
    assert [(f["level"], f["name"]) for f in by["Path of the Test"]["features"]] == [(3, "Checked Strike")]


def test_a_subclass_group_that_names_no_srd_class_needs_the_class_flag():
    text = SUBCLASSES.replace("PRIMAL PATHS", "FIXTURE SPECIALTIES")
    assert E.parse_subclasses(lines(text)).entries == []
    res = E.parse_subclasses(lines(text), cls="test-warden")
    assert {e["class"] for e in res.entries} == {"test-warden"}


SUBCLASS_SPELLS = """\
DIVINE DOMAINS

FIXTURE DOMAIN
Clerics of the fixture keep their tests green.

FIXTURE DOMAIN SPELLS
Cleric Level   Spells
1st            bless, shield
3rd            hold person, silence

BONUS PROFICIENCY
When you choose this domain at 1st level, you gain
proficiency with heavy armor.
"""


def test_a_subclass_spell_table_becomes_spells_by_level():
    res = E.parse_subclasses(lines(SUBCLASS_SPELLS))
    (dom,) = res.entries
    assert dom["class"] == "cleric" and dom["name"] == "Fixture Domain"
    assert dom["spells_by_level"] == {1: ["bless", "shield"], 3: ["hold person", "silence"]}
    assert [(f["level"], f["name"]) for f in dom["features"]] == [(1, "Bonus Proficiency")]


RACES = """\
FIXTURE FOLK TRAITS
Your fixture folk character has these traits.
Ability Score Increase. Your Constitution score increases
by 2.
Age. Fixture folk live for a while.
Size. Fixture folk stand about 4 feet tall. Your size is
Small.
Speed. Your base walking speed is 25 feet.
Darkvision. You can see in dim light within 60 feet of
you as if it were bright light.
Keen Checks. You have proficiency in the Perception skill.
Languages. You can speak, read, and write Common and
Fixtural.
Subrace. Two subraces exist.

HILL FIXTURE
Ability Score Increase. Your Wisdom score increases by 1.
Fixture Toughness. Your hit point maximum increases by 1.

TEST KIN TRAITS
Ability Score Increase. Two different ability scores of
your choice increase by 1.
Size. Your size is Medium.
Speed. Your base walking speed is 30 feet.
Languages. You can speak, read, and write Common.
"""


def test_invented_races_and_subraces_read_their_numbers():
    res = E.parse_races(lines(RACES))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Folk", "Hill Fixture", "Test Kin"}
    folk = by["Fixture Folk"]
    assert folk["_kind"] == "race"
    assert folk["ability_bonuses"] == {"con": 2} and folk["size"] == "Small" and folk["speed"] == 25
    assert folk["darkvision"] == 60 and folk["skills"] == ["perception"]
    assert folk["languages"] == ["Common", "Fixtural"] and folk["traits"] == ["Darkvision", "Keen Checks"]
    hill = by["Hill Fixture"]
    assert hill["_kind"] == "subrace" and hill["race"] == "fixture-folk" and hill["ability_bonuses"] == {"wis": 1}
    assert hill["traits"] == ["Fixture Toughness"]
    kin = by["Test Kin"]
    assert kin["ability_bonus_options"] == {"choose": 2, "from": ["str", "dex", "con", "int", "wis", "cha"],
                                            "amount": 1}
    for e in res.entries:
        assert not packschema.problems(e["_kind"], e), e["name"]


BACKGROUNDS = """\
FIXTURE CLERK
You kept the ledgers of a fixture office.
Skill Proficiencies: Insight, Investigation
Tool Proficiencies: Calligrapher's supplies
Languages: One of your choice
Equipment: A ledger, ink, and a pouch containing 10 gp

FEATURE: OFFICE FRIENDS
Clerks elsewhere will put you up for a night.

TEST HAND
Skill Proficiencies: Athletics, Sleight of Hand
Tool Proficiencies: One type of gaming set
"""


def test_invented_backgrounds_read_skills_tools_and_languages():
    res = E.parse_backgrounds(lines(BACKGROUNDS))
    by = {e["name"]: e for e in res.entries}
    assert set(by) == {"Fixture Clerk", "Test Hand"}
    clerk = by["Fixture Clerk"]
    assert clerk["skills"] == ["insight", "investigation"]
    assert clerk["tools"] == ["Calligrapher's supplies"] and clerk["language_choices"] == 1
    assert any("Office Friends" in d for d in clerk["desc"])
    assert by["Test Hand"]["skills"] == ["athletics", "sleight-of-hand"]
    for e in res.entries:
        assert not packschema.problems("background", e)


def test_every_kind_imports_to_a_pack_that_loads_clean(tmp_path):
    for kind, text in (("item", ITEMS), ("feat", FEATS), ("subclass", SUBCLASSES), ("race", RACES),
                       ("background", BACKGROUNDS), ("spell", FIXTURE_SPELLS)):
        book = tmp_path / f"{kind}.txt"
        book.write_text(text, encoding="utf-8", newline="\n")
        rep = RUN.run(book, kind, f"t-{kind}", tmp_path / "camp")
        _, aud, entries, errors = read_pack(rep.pack_path)
        assert not errors and entries and aud == "gm", (kind, errors)


def test_a_book_with_nothing_of_the_kind_writes_no_pack(tmp_path):
    book = tmp_path / "book.txt"
    book.write_text("Just prose, with no stat blocks in it at all.\n", encoding="utf-8", newline="\n")
    with pytest.raises(RUN.ImportRefused, match="nothing"):
        RUN.run(book, "monster", "empty", tmp_path / "camp")
    assert not (tmp_path / "camp" / "packs" / "empty.yaml").exists()


def test_the_last_spell_stops_at_the_next_chapter():
    tail = "\nAPPENDIX A: FIXTURE RULES\n" + "Rules prose that isn't part of any spell.\n" * 300
    res = S.parse(lines(FIXTURE_SPELLS.split("WIZARD SPELLS")[0] + tail))
    spark = {e["name"]: e for e in res.entries}["Fixture Spark"]
    assert not any("Rules prose" in d for d in spark["desc"])
