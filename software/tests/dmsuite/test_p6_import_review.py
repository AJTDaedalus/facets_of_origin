"""Regression tests for docs/REVIEW_dmsuite_p6_import.md (I1-I5, the nits and the test nits).

Every block and entry here is invented or the bundled SRD 5.1 data (CC BY 4.0); nothing comes from a book.
"""
import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

from dmsuite.compendium import packs as P
from dmsuite.compendium.fetch_srd import DATA_DIR
from dmsuite.compendium.packs import read_pack
from dmsuite.importer import entries as E
from dmsuite.importer import monsters as M
from dmsuite.importer import run as RUN
from dmsuite.importer import spells as S
from dmsuite.importer.text import book_lines
from tests.dmsuite import srd_text
from tests.dmsuite.test_p6_import import (ADEPT, BACKGROUNDS, DRAKE, FEATS, FIXTURE_SPELLS, ITEMS, RACES,
                                          SUBCLASSES)

SRD_MONSTERS = json.loads((DATA_DIR / "5e-SRD-Monsters.json").read_text(encoding="utf-8"))


def _book(tmp_path: Path, text: str, name: str = "book.txt") -> Path:
    p = tmp_path / name
    p.write_text(text, encoding="utf-8", newline="\n")
    return p


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "somerepo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    return repo


def _files(d: Path) -> list[str]:
    return sorted(str(p.relative_to(d)) for p in d.rglob("*") if ".git" not in p.parts)


# --- I1: a link out of the campaign folder into a repository -------------------------------------------------

def test_a_symlinked_packs_folder_into_a_repository_is_refused(tmp_path):
    repo = _repo(tmp_path)
    (repo / "leak").mkdir()
    camp = tmp_path / "camp"
    camp.mkdir()
    (camp / "packs").symlink_to(repo / "leak")
    with pytest.raises(RUN.ImportRefused, match="git repository"):
        RUN.run(_book(tmp_path, DRAKE), "monster", "x", camp)
    assert _files(repo / "leak") == []


def test_a_symlinked_pack_file_or_report_into_a_repository_is_refused(tmp_path):
    repo = _repo(tmp_path)
    for target in ("x.yaml", "x.report.txt"):
        camp = tmp_path / f"camp-{target}"
        (camp / "packs").mkdir(parents=True)
        (camp / "packs" / target).symlink_to(repo / target)
        with pytest.raises(RUN.ImportRefused, match="git repository"):
            RUN.run(_book(tmp_path, DRAKE), "monster", "x", camp)
        assert _files(repo) == []


def test_write_pack_itself_refuses_a_folder_that_resolves_into_a_repository(tmp_path):
    repo = _repo(tmp_path)
    (repo / "leak").mkdir()
    camp = tmp_path / "camp"
    camp.mkdir()
    (camp / "packs").symlink_to(repo / "leak")
    entry = {"kind": "feat", "slug": "fixture-feat", "name": "Fixture Feat", "data": {"desc": ["x"]}}
    with pytest.raises(P.PackFileError, match="git repository"):
        P.write_pack(camp, "x", [entry])
    with pytest.raises(P.PackFileError, match="git repository"):
        P.write_pack(repo, "x", [entry])
    assert _files(repo) == ["leak"]


# --- I2: an import replaces only a pack the importer wrote ---------------------------------------------------

HAND_MADE = """\
pack: homebrew
audience: all
entries:
  - kind: feat
    slug: hand-made-feat
    name: Hand Made Feat
    data:
      desc: [A feat the GM wrote in the editor.]
"""


def _camp_with_homebrew(tmp_path: Path) -> Path:
    camp = tmp_path / "camp"
    (camp / "packs").mkdir(parents=True)
    (camp / "campaign.yaml").write_text("title: C\nslug: c\nsystem: dnd5e-2014\nprivate: true\n", encoding="utf-8", newline="\n")
    (camp / "packs" / "homebrew.yaml").write_text(HAND_MADE, encoding="utf-8", newline="\n")
    return camp


def test_an_import_refuses_to_replace_a_hand_made_pack(tmp_path):
    camp = _camp_with_homebrew(tmp_path)
    with pytest.raises(RUN.ImportRefused, match="--replace"):
        RUN.run(_book(tmp_path, FEATS), "feat", "homebrew", camp)
    assert (camp / "packs" / "homebrew.yaml").read_text(encoding="utf-8") == HAND_MADE
    assert not (camp / "packs" / "homebrew.report.txt").exists()


def test_replace_overwrites_a_hand_made_pack_and_keeps_its_audience_out_loud(tmp_path):
    camp = _camp_with_homebrew(tmp_path)
    rep = RUN.run(_book(tmp_path, FEATS), "feat", "homebrew", camp, replace=True)
    doc = yaml.safe_load((camp / "packs" / "homebrew.yaml").read_text(encoding="utf-8"))
    assert doc["audience"] == "all"
    assert "hand-made-feat" not in {e["slug"] for e in doc["entries"]}
    assert "audience all" in rep.text() and "replaced a pack the importer didn't write" in rep.text()


def test_an_imported_pack_carries_a_marker_the_loader_accepts(tmp_path):
    camp = tmp_path / "camp"
    rep = RUN.run(_book(tmp_path, DRAKE, "fixture-book.txt"), "monster", "fx", camp)
    doc = yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))
    assert doc["imported"] == {"book": "fixture-book.txt", "kind": "monster"}
    _, audience, entries, errors = read_pack(rep.pack_path)
    assert errors == [] and audience == "gm" and len(entries) == 1


def test_re_running_keeps_an_audience_the_gm_changed_and_says_so(tmp_path):
    camp = tmp_path / "camp"
    rep = RUN.run(_book(tmp_path, DRAKE), "monster", "fx", camp)
    doc = yaml.safe_load(rep.pack_path.read_text(encoding="utf-8"))
    doc["audience"] = "all"
    rep.pack_path.write_text(yaml.safe_dump(doc), encoding="utf-8", newline="\n")
    rep2 = RUN.run(_book(tmp_path, DRAKE + "\n" + ADEPT), "monster", "fx", camp)
    assert yaml.safe_load(rep2.pack_path.read_text(encoding="utf-8"))["audience"] == "all"
    assert "audience all" in rep2.text()
    rep3 = RUN.run(_book(tmp_path, DRAKE), "monster", "fx", camp, audience="gm")
    assert yaml.safe_load(rep3.pack_path.read_text(encoding="utf-8"))["audience"] == "gm"
    assert "audience changed from all to gm" in rep3.text()


def test_an_imported_pack_edited_in_the_homebrew_editor_is_no_longer_replaced(tmp_path):
    camp = tmp_path / "camp"
    RUN.run(_book(tmp_path, DRAKE), "monster", "fx", camp)
    feat = {"kind": "feat", "slug": "gm-feat", "name": "GM Feat", "data": {"desc": ["mine"]}}
    P.write_entry(P.PackStore(), camp, "fx", feat, "feat", "gm-feat")
    assert "imported" not in yaml.safe_load((camp / "packs" / "fx.yaml").read_text(encoding="utf-8"))
    with pytest.raises(RUN.ImportRefused, match="--replace"):
        RUN.run(_book(tmp_path, ADEPT), "monster", "fx", camp)


def test_the_cli_takes_replace_and_defaults_the_audience_from_the_file(tmp_path, capsys):
    from dmsuite.__main__ import main
    camp = _camp_with_homebrew(tmp_path)
    book = _book(tmp_path, FEATS)
    args = ["import", str(book), "--kind", "feat", "--pack", "homebrew", "--campaign", str(camp)]
    assert main(args) == 1 and "--replace" in capsys.readouterr().err
    assert main(args + ["--replace"]) == 0
    assert yaml.safe_load((camp / "packs" / "homebrew.yaml").read_text(encoding="utf-8"))["audience"] == "all"


# --- I3: one bad block can't end the run -----------------------------------------------------------------------

def test_a_zero_denominator_challenge_skips_that_block_and_keeps_the_rest():
    bad = DRAKE.replace("Challenge 15 (13,000 XP)", "Challenge 1/O (200 XP)")
    res = M.parse(book_lines(bad + "\n" + ADEPT))
    assert [e["name"] for e in res.entries] == ["Test Adept"]
    assert any("page 1" in w and "challenge" in why for w, why in res.skipped), res.skipped


def test_any_exception_in_a_monster_block_is_a_skip_naming_the_page(monkeypatch):
    real = M.parse_block

    def boom(name, rows):
        if name == "Fixture Drake":
            raise RuntimeError("synthetic")
        return real(name, rows)

    monkeypatch.setattr(M, "parse_block", boom)
    res = M.parse(book_lines(DRAKE + "\n" + ADEPT))
    assert [e["name"] for e in res.entries] == ["Test Adept"]
    assert any("page 1" in w and "RuntimeError" in why for w, why in res.skipped), res.skipped


def test_any_exception_in_a_spell_is_a_skip_naming_the_page(monkeypatch):
    first = S.parse(book_lines(FIXTURE_SPELLS)).entries
    names, victim = [e["name"] for e in first], first[0]
    real = S._mechanics

    def boom(level, desc):
        if desc == " ".join(victim["desc"]):
            raise RuntimeError("synthetic")
        return real(level, desc)

    monkeypatch.setattr(S, "_mechanics", boom)
    res = S.parse(book_lines(FIXTURE_SPELLS))
    assert [e["name"] for e in res.entries] == names[1:]
    assert any("page" in w and victim["name"] in w and "RuntimeError" in why for w, why in res.skipped)


@pytest.mark.parametrize("parser,text", [(E.parse_items, ITEMS), (E.parse_feats, FEATS),
                                         (E.parse_subclasses, SUBCLASSES), (E.parse_races, RACES),
                                         (E.parse_backgrounds, BACKGROUNDS)])
def test_any_exception_in_an_entry_is_a_skip_naming_the_page(monkeypatch, parser, text):
    clean = parser(book_lines(text)).entries
    names = [e["name"] for e in clean]
    assert len(names) >= 2
    real = E.slug

    def boom(name):
        if name == names[0]:
            raise RuntimeError("synthetic")
        return real(name)

    monkeypatch.setattr(E, "slug", boom)
    res = parser(book_lines(text))
    got = [e["name"] for e in res.entries]
    # a subrace names its race's slug, so the patched slug fails the first race's subraces too
    want = [e["name"] for e in clean[1:] if e.get("race") != real(names[0])]
    assert names[0] not in got and set(got) >= set(want) and got, (got, res.skipped)
    assert any("page" in w and "RuntimeError" in why for w, why in res.skipped), res.skipped


def test_the_command_reports_a_skipped_block_and_writes_the_rest(tmp_path):
    bad = DRAKE.replace("Challenge 15 (13,000 XP)", "Challenge 1/0 (200 XP)")
    rep = RUN.run(_book(tmp_path, bad + "\n" + ADEPT), "monster", "fx", tmp_path / "camp")
    assert rep.parsed == 1 and "challenge" in rep.report_path.read_text(encoding="utf-8")


# --- I4: numbers the block itself contradicts are kept, with a warning -----------------------------------------

def _warned(text: str) -> tuple[dict, list[str]]:
    res = M.parse(book_lines(text))
    assert len(res.entries) == 1, res.skipped
    return res.entries[0], [why for _, why in res.warnings]


@pytest.mark.parametrize("old,new,field,value,words", [
    ("Hit Points 200 (16d12 + 96)", "Hit Points 20 (16d12 + 96)", "hit_points", 20, "average"),
    ("Hit Points 200 (16d12 + 96)", "Hit Points 200 (16d12 + 9)", "hit_points", 200, "average"),
    ("Challenge 15 (13,000 XP)", "Challenge 15 (450 XP)", "xp", 450, "XP"),
    ("25 (+7) 10 (+0)", "25 (+1) 10 (+0)", "strength", 25, "modifier"),
    ("Armor Class 18 (natural armor)", "Armor Class 180 (natural armor)", None, None, "Armor Class"),
    ("Bite. Melee Weapon Attack: +12 to hit", "Bite. Melee Weapon Attack: +120 to hit", None, None, "attack bonus"),
])
def test_a_number_its_block_contradicts_is_kept_with_a_warning(old, new, field, value, words):
    assert old in DRAKE
    m, warnings = _warned(DRAKE.replace(old, new))
    if field:
        assert m[field] == value
    assert any(words in w for w in warnings), warnings


def test_a_consistent_block_gets_no_number_warnings():
    _, warnings = _warned(DRAKE)
    assert warnings == []


# the bundled SRD data's own XP slips (the data disagrees with the CR table); the books print the table's XP
SRD_XP_SLIPS = {"brass dragon wyrmling", "deep gnome (svirfneblin)", "dretch", "riding horse"}


def test_srd_monsters_set_as_text_raise_no_number_warnings_beyond_the_datas_own_slips():
    res = M.parse(book_lines(srd_text.two_column_pages(
        [ln for m in SRD_MONSTERS for ln in srd_text.monster_text(m) + [""]])))
    flagged = {w.split("(", 1)[1].rsplit(")", 1)[0].lower() for w, why in res.warnings
               if any(k in why for k in ("average", "XP", "modifier", "Armor Class", "attack bonus"))}
    assert flagged == SRD_XP_SLIPS


def test_number_warnings_reach_the_report(tmp_path):
    rep = RUN.run(_book(tmp_path, DRAKE.replace("(13,000 XP)", "(450 XP)")), "monster", "fx", tmp_path / "c")
    assert "XP" in rep.report_path.read_text(encoding="utf-8")


# --- I5: entries that replace an SRD entry, or another pack's -------------------------------------------------

def _srd_monster_book(tmp_path: Path, slug: str) -> Path:
    m = next(x for x in SRD_MONSTERS if x["index"] == slug)
    return _book(tmp_path, "\n".join(srd_text.monster_text(m)) + "\n", f"{slug}.txt")


def test_the_report_lists_entries_that_replace_an_srd_entry(tmp_path):
    rep = RUN.run(_srd_monster_book(tmp_path, "goblin"), "monster", "fx", tmp_path / "camp")
    text = rep.report_path.read_text(encoding="utf-8")
    assert "goblin" in text and "replaces the SRD entry" in text


def test_the_report_lists_entries_another_pack_already_has(tmp_path):
    camp = tmp_path / "camp"
    RUN.run(_book(tmp_path, DRAKE), "monster", "first", camp)
    rep = RUN.run(_book(tmp_path, DRAKE), "monster", "second", camp)
    assert "fixture-drake" in rep.text() and "pack first" in rep.text()
    assert "replaces the SRD entry" not in rep.text()


# --- nits -------------------------------------------------------------------------------------------------------

def test_class_is_slugged_refused_when_empty_and_refused_for_other_kinds(tmp_path):
    camp = tmp_path / "camp"
    rep = RUN.run(_book(tmp_path, SUBCLASSES), "subclass", "sc", camp, cls="Fixture Class!!")
    assert {e["data"]["class"] for e in read_pack(rep.pack_path)[2]} == {"fixture-class"}
    with pytest.raises(RUN.ImportRefused, match="class"):
        RUN.run(_book(tmp_path, SUBCLASSES), "subclass", "sc", camp, cls="!!")
    with pytest.raises(RUN.ImportRefused, match="class"):
        RUN.run(_book(tmp_path, DRAKE), "monster", "fx", camp, cls="wizard")


def test_the_report_is_written_before_the_pack_and_oserror_is_a_message(tmp_path, capsys):
    from dmsuite.__main__ import main
    blocker = tmp_path / "afile"
    blocker.write_text("not a folder", encoding="utf-8", newline="\n")
    assert main(["import", str(_book(tmp_path, DRAKE)), "--kind", "monster", "--pack", "fx",
                 "--campaign", str(blocker / "camp")]) == 1
    assert "dmsuite:" in capsys.readouterr().err


def test_pages_on_a_text_with_no_page_breaks_says_so(tmp_path):
    with pytest.raises(RUN.ImportRefused, match="page breaks"):
        RUN.run(_book(tmp_path, DRAKE), "monster", "fx", tmp_path / "camp", pages="2-3")


def test_pdftotext_gets_an_absolute_path_and_a_timeout(tmp_path, monkeypatch):
    from dmsuite.importer import text as T
    seen = {}

    def fake_run(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return subprocess.CompletedProcess(cmd, 0, b"text", b"")

    monkeypatch.setattr(T.shutil, "which", lambda exe: "/usr/bin/pdftotext")
    monkeypatch.setattr(T.subprocess, "run", fake_run)
    monkeypatch.chdir(tmp_path)
    Path("-upw.pdf").write_bytes(b"%PDF")
    assert T.read_source(Path("-upw.pdf")) == "text"
    assert Path(seen["cmd"][2]).is_absolute() and seen["kw"].get("timeout")


def test_a_very_long_line_is_not_cut_into_narrow_columns():
    long = "1 " * 3000
    texts = ["Fixture Spark      Test Ward      Fixture Flare"] * 8 + [long]
    out = S._subcolumns(texts)
    assert long.strip() in out


def test_audience_all_prints_a_notice(tmp_path, capsys):
    from dmsuite.__main__ import main
    assert main(["import", str(_book(tmp_path, DRAKE)), "--kind", "monster", "--pack", "fx",
                 "--campaign", str(tmp_path / "camp"), "--audience", "all"]) == 0
    assert "every player" in capsys.readouterr().err


def test_the_pack_write_is_flushed_to_disk(tmp_path, monkeypatch):
    synced = []
    real = os.fsync
    monkeypatch.setattr(P.os, "fsync", lambda fd: (synced.append(fd), real(fd))[1])
    (tmp_path / "camp").mkdir()
    P.write_pack(tmp_path / "camp", "x", [])
    assert synced


# --- test nits -----------------------------------------------------------------------------------------------

def test_a_failed_rewrite_leaves_the_first_pack_and_report_byte_identical(tmp_path, monkeypatch):
    camp = tmp_path / "camp"
    rep = RUN.run(_book(tmp_path, DRAKE + "\n" + ADEPT), "monster", "fx", camp)
    pack, report = rep.pack_path.read_bytes(), rep.report_path.read_bytes()

    def fail(src, dst):
        raise OSError("synthetic: disk full")

    monkeypatch.setattr(P.os, "replace", fail)
    with pytest.raises(OSError):
        RUN.run(_book(tmp_path, ADEPT), "monster", "fx", camp)
    assert rep.pack_path.read_bytes() == pack and rep.report_path.read_bytes() == report
    assert not [p for p in (camp / "packs").iterdir() if p.name.endswith(".tmp")]


def test_a_dry_run_into_a_folder_that_does_not_exist_creates_nothing(tmp_path):
    fresh = tmp_path / "fresh"
    rep = RUN.run(_book(tmp_path, DRAKE), "monster", "fx", fresh, dry_run=True)
    assert rep.parsed == 1 and not fresh.exists()


@pytest.mark.parametrize("kind,text,parser", [("item", ITEMS, E.parse_items), ("feat", FEATS, E.parse_feats),
                                              ("subclass", SUBCLASSES, E.parse_subclasses),
                                              ("race", RACES, E.parse_races),
                                              ("background", BACKGROUNDS, E.parse_backgrounds),
                                              ("spell", FIXTURE_SPELLS, S.parse)])
def test_every_kind_writes_every_entry_it_parsed(tmp_path, kind, text, parser):
    want = {e["index"] for e in parser(book_lines(text)).entries}
    rep = RUN.run(_book(tmp_path, text), kind, f"t-{kind}", tmp_path / "camp")
    _, _, entries, errors = read_pack(rep.pack_path)
    assert not errors and {e["slug"] for e in entries} == want and len(want) >= 2
