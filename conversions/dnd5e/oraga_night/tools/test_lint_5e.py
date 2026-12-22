"""Tests for lint_5e.py, the Oraga Night 5e style linter (DESIGN_oraga_5e_official §4).

Run: python -m pytest conversions/dnd5e/oraga_night/tools -q

Every rule family has at least three tests: a hit, a clean miss, and an edge case
(a read-aloud skip, a whitelist, a capitalized or compressed form).
"""
import json
import shutil
import sys
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import lint_5e as L  # noqa: E402

FIX = TOOLS / "fixtures"
FIX_MODULE = FIX / "module"


def fam(text, family, fname="04_The_Ball.md", allow=()):
    """Matched strings for one hard family."""
    return [h.match for h in L.lint_hard(text, fname, allow) if h.family == family]


def box(*lines):
    """An indented italic read-aloud block after a trigger line."""
    body = "\n".join("> " + x for x in lines)
    return "Read this when the doors open:\n\n" + body + "\n"


# --------------------------------------------------------------------------- line classes

class TestClassify:
    def test_readaloud_block_is_whole_block(self):
        kinds = L.classify("Read this:\n\n> *One line,\n> and its tail.*\n\nPlain.\n")
        assert kinds == ["prose", "blank", "readaloud", "readaloud", "blank", "prose"]

    def test_bold_sidebar_is_prose(self):
        kinds = L.classify("> **DM Note — a thing**\n>\n> Text here.\n")
        assert kinds[0] == "prose" and kinds[2] == "prose"

    def test_italic_paragraph_inside_sidebar_is_skipped(self):
        kinds = L.classify("> **Wants.** Nothing.\n> *Made, not born.*\n")
        assert kinds == ["prose", "readaloud"]

    def test_tables_headings_rules(self):
        kinds = L.classify("# Title\n\n| a | b |\n|---|---|\n\n---\n")
        assert kinds == ["heading", "blank", "table", "table", "blank", "rule"]

    def test_statblock_runs_to_rule(self):
        text = ("### Bought Blade\n*Medium Humanoid*\n\n**AC** 16\n**HP** 22 (4d8 + 4)\n\n"
                "Some trait text.\n\n---\n\nAfter the block.\n")
        kinds = L.classify(text, "10_Bestiary.md")
        assert kinds[0] == "heading"
        assert all(k in ("statblock", "blank") for k in kinds[1:7])
        assert kinds[-1] == "prose"

    def test_statblock_with_epithet_line_and_comment(self):
        # T4.4: the epithet sits on its own line above the type line, and a TODO comment
        # can follow the type line; the AC line is then seven lines below the heading.
        text = ("### The Hollow\n*The blank gray mask.*\n\n*Medium Humanoid (Human)*\n"
                "<!-- TODO-Q18: alignment pending. -->\n\n**AC** 16\n**HP** 157 (21d8 + 63)\n")
        kinds = L.classify(text, "10_Bestiary.md")
        assert kinds[1] == "statblock" and kinds[6] == "statblock"

    def test_statblock_2014_armor_class_line(self):
        # 2014 conversion: the block opens with **Armor Class**, not **AC**
        text = ("### Bought Blade\n*Medium Humanoid*\n\n**Armor Class** 16 (Chain Shirt, Shield)\n"
                "**Hit Points** 22 (4d8 + 4)\n\nSome trait text.\n\n---\n\nAfter the block.\n")
        kinds = L.classify(text, "10_Bestiary.md")
        assert all(k in ("statblock", "blank") for k in kinds[1:7])
        assert kinds[-1] == "prose"

    def test_h3_without_ac_is_not_statblock(self):
        kinds = L.classify("### The Palace on Alert\n\nPlain prose here.\n", "10_Bestiary.md")
        assert kinds[2] == "prose"


# --------------------------------------------------------------------------- hard rules

class TestRoleName:
    def test_hit_mm(self):
        assert fam("The MM decides.", "role_name") == ["MM"]

    def test_hit_mirror_master(self):
        assert fam("ask the Mirror Master", "role_name") == ["Mirror Master"]

    def test_miss_dm_and_mmm(self):
        assert fam("The DM decides. MMM is a noise. HMM.", "role_name") == []

    def test_edge_inside_readaloud_still_hits(self):
        assert fam(box("*the MM smiles*"), "role_name") == ["MM"]

    def test_edge_heading_hits(self):
        assert fam("# VIII. The MM Sheet", "role_name") == ["MM"]


class TestLowercaseTerms:
    def test_hit_advantage(self):
        assert fam("They have advantage on the check.", "lowercase_terms") == ["advantage"]

    def test_hit_rests_and_points(self):
        got = fam("After a short rest they regain hit points.", "lowercase_terms")
        assert got == ["short rest", "hit points"]

    def test_hit_condition_and_prone(self):
        got = fam("it has the prone condition; a target is knocked prone", "lowercase_terms")
        assert got == ["prone condition", "knocked prone"]

    def test_hit_action_and_speed(self):
        got = fam("It takes the dash action at half its speed.", "lowercase_terms")
        assert got == ["dash action", "its speed"]

    def test_miss_capitalized(self):
        text = ("They have Advantage. Hit Points 22. A Short Rest. Difficult Terrain. "
                "It has the Prone condition and takes the Dash action; Bloodied.")
        assert fam(text, "lowercase_terms") == []

    def test_miss_inside_word(self):
        assert fam("An advantageous seat; disadvantaged heirs.", "lowercase_terms") == []

    def test_miss_english_idiom(self):
        text = "She takes advantage of the noise, to their advantage, at a disadvantage."
        assert fam(text, "lowercase_terms") == []

    def test_edge_readaloud_skipped(self):
        assert fam(box("*You have the advantage of height.*"), "lowercase_terms") == []

    def test_edge_quoted_speech_skipped(self):
        assert fam('He says, "Press your advantage on him."', "lowercase_terms") == []


class TestBareDC:
    def test_hit_bare(self):
        assert fam("The lock is DC 18 with thieves' tools.", "bare_dc") == ["DC 18"]

    def test_hit_range(self):
        assert fam("Standard is DC 13–15 here.", "bare_dc") == ["DC 13–15"]

    def test_hit_skill_without_ability(self):
        assert fam("a DC 15 Insight check", "bare_dc") == ["DC 15 Insight check"]

    def test_hit_missing_check(self):
        got = fam("- Get between them: DC 13 Strength (Athletics).", "bare_dc")
        assert got == ["DC 13 Strength (Athletics)"]

    def test_miss_full_forms(self):
        text = ("a DC 15 Wisdom (Insight) check; a DC 15 Strength or Dexterity saving throw; "
                "a DC 15 Intelligence (Religion) or DC 15 Charisma (Persuasion) check; "
                "a DC 18 Charisma check; spell save DC 14.")
        assert fam(text, "bare_dc") == []

    def test_miss_statblock_saving_throw_form(self):
        assert fam("***Put Aside.*** *Strength Saving Throw:* DC 14, each creature", "bare_dc") == []

    def test_edge_table_compression_allowed(self):
        text = "| Who | Check |\n|---|---|\n| Corval | 13 Charisma (Persuasion) |\n| Gate | DC 13 |\n"
        assert fam(text, "bare_dc") == []

    def test_edge_table_range_still_hits(self):
        text = "| Who | Check |\n|---|---|\n| Gate | DC 13–15 |\n"
        assert fam(text, "bare_dc") == ["DC 13–15"]


class TestRollCheck:
    def test_hit_roll_ability(self):
        assert fam("Have them roll Wisdom.", "roll_check") == ["roll Wisdom"]

    def test_hit_skill_roll_and_beat(self):
        got = fam("An Insight roll that beats the DC wins.", "roll_check")
        assert got == ["Insight roll", "beats the DC"]

    def test_hit_roll_the_ability(self):
        assert fam("roll the ability and skill that fit", "roll_check") == ["roll the ability"]

    def test_miss(self):
        assert fam("Make a DC 13 Wisdom (Insight) check. Roll initiative.", "roll_check") == []

    def test_edge_readaloud_skipped(self):
        assert fam(box("*The dice roll Wisdom across the floor.*"), "roll_check") == []


class TestSaveDamage:
    def test_hit_save_and_failed_saving_throw(self):
        got = fam("make a DC 13 Dexterity save; on a failed saving throw", "save_damage")
        assert got == ["make a DC 13 Dexterity save", "on a failed saving throw"]

    def test_hit_bare_dice_and_missing_type(self):
        got = fam("It takes 2d6 damage. It deals 7 (2d6) damage.", "save_damage")
        assert got == ["takes 2d6", "7 (2d6) damage"]

    def test_hit_lowercase_type_and_half(self):
        got = fam("7 (2d6) fire damage, half on a success", "save_damage")
        assert got == ["7 (2d6) fire damage", "half on a success"]

    def test_miss(self):
        text = ("must succeed on a DC 13 Dexterity saving throw or take 7 (2d6) Fire damage, "
                "or half as much damage on a successful one.")
        assert fam(text, "save_damage") == []

    def test_edge_fall_keeps_bare_dice(self):
        assert fam("A creature pushed over the rail falls and takes 1d6 Bludgeoning damage.",
                   "save_damage") == []


class TestConversionTalk:
    def test_hit(self):
        got = fam("Heroic Inspiration replaces the original's Sparks in this edition.", "conversion_talk")
        assert got == ["the original", "this edition"]

    def test_hit_source_ch(self):
        assert fam("(source Ch. III) New in this edition:", "conversion_talk") == ["(source Ch", "New in this edition"]

    def test_miss(self):
        assert fam("The light has no visible origin.", "conversion_talk") == []

    def test_edge_whitelisted(self):
        allow = [L.AllowEntry("04_The_Ball.md", "conversion_talk", "the source of the light", "in-world")]
        assert fam("He finds the source of the light.", "conversion_talk", allow=allow) == []


class TestNarratorVoice:
    def test_hit_module(self):
        assert fam("The module would rather you improvise.", "narrator_voice") == ["The module would"]

    def test_hit_honest(self):
        assert fam("**Honest note.** It is hard.", "narrator_voice") == ["Honest note"]

    def test_miss(self):
        assert fam("This adventure is built for four characters.", "narrator_voice") == []

    def test_edge_other_verb(self):
        assert fam("the module contains seven Movements", "narrator_voice") == []


class TestDesignerWe:
    def test_hit(self):
        assert fam("We suggest you open on the street.", "designer_we") == ["We"]

    def test_hit_our(self):
        assert fam("In our playtests it ran long.", "designer_we") == ["our"]

    def test_miss(self):
        assert fam("You open on the street. Use US Letter paper.", "designer_we") == []

    def test_edge_quoted_and_readaloud(self):
        text = 'Raunu says, "We are honored."\n\n' + box("*We walk on.*")
        assert fam(text, "designer_we") == []


class TestBudget2024:
    """2014 conversion: budgets use the DMG bands; the SRD 5.2.1 labels are gone."""
    def test_hit_low(self):
        assert fam("*Budget:* 600 XP — Low.", "budget_2024") == ["Low"]

    def test_hit_under_low_and_beyond_high(self):
        assert fam("*Budget:* 175 XP, under Low; 2,700 XP, beyond High.",
                   "budget_2024") == ["under Low", "beyond High"]

    def test_miss_2014_bands(self):
        assert fam("*Budget:* 1,200 XP; adjusted 2,400 for four: Deadly.", "budget_2024") == []

    def test_edge_not_a_budget_line(self):
        assert fam("The High Prelate keeps a Low table.", "budget_2024") == []

    def test_edge_2024_note_is_exempt(self):
        assert fam("At a 2024 table, 1,200 XP is Moderate for four.", "budget_2024") == []

    def test_deadly_is_legal_now(self):
        assert not any(h.family == "deadly_budget"
                       for h in L.lint_hard("*Budget:* 2,400 XP — Deadly.", "04_The_Ball.md", ()))


class TestRules2024:
    """2014 conversion: 2024-only rules terms are banned outside 2024 notes."""
    def test_hit_terms(self):
        text = "She has Heroic Inspiration. While Bloodied, it uses the Magic action."
        assert fam(text, "rules_2024") == ["Heroic Inspiration", "Bloodied", "Magic action"]

    def test_hit_more_terms(self):
        text = "A 10-foot Emanation; a D20 Test; Weapon Mastery; an origin feat; the Utilize action."
        assert fam(text, "rules_2024") == ["Emanation", "D20 Test", "Weapon Mastery",
                                           "origin feat", "Utilize action"]

    def test_miss_2014_words(self):
        text = "She has Inspiration. At half its Hit Points it uses the Use an Object action."
        assert fam(text, "rules_2024") == []

    def test_hit_2024_species_and_human_traits(self):
        text = "It only narrows the species step. Resourceful, Skillful and the Versatile trait."
        assert fam(text, "rules_2024") == ["species", "Resourceful", "Skillful", "Versatile trait"]

    def test_miss_versatile_weapon_property(self):
        assert fam("A longsword is versatile (1d10).", "rules_2024") == []

    def test_edge_2024_note_line_is_exempt(self):
        assert fam("*At a 2024 table:* read Inspiration as Heroic Inspiration.", "rules_2024") == []

    def test_edge_lowercase_magic_action_not_a_casing_hit(self):
        assert fam("It takes the magic action.", "lowercase_terms") == []
        assert fam("It takes the magic action.", "rules_2024") == ["magic action"]


class TestPCs:
    def test_hit(self):
        assert fam("The PCs arrive.", "pcs") == ["PCs"]

    def test_hit_singular(self):
        assert fam("one PC at a time", "pcs") == ["PC"]

    def test_miss(self):
        assert fam("The characters arrive at the PCB plant.", "pcs") == []


class TestSpelledDistance:
    def test_hit(self):
        assert fam("a twelve-foot drop and thirty feet away", "spelled_distance") == ["twelve-foot", "thirty feet"]

    def test_miss_numerals(self):
        assert fam("a 12-foot drop and 30 feet away", "spelled_distance") == []

    def test_edge_readaloud_keeps_words(self):
        assert fam(box("*The wall is twenty feet high.*"), "spelled_distance") == []


class TestGP:
    def test_hit(self):
        assert fam("The fee is 30 gp.", "gp") == ["gp"]

    def test_miss(self):
        assert fam("The fee is 30 GP; a gpu is not coin.", "gp") == []

    def test_edge_table(self):
        assert fam("| Item | Cost |\n|---|---|\n| Mask | 5 gp |\n", "gp") == ["gp"]


class TestBritish:
    def test_hit(self):
        assert fam("A rumour about the colour of the centre.", "british_spelling") == ["rumour", "colour", "centre"]

    def test_hit_verbs(self):
        assert fam("She recognises it; it is labelled.", "british_spelling") == ["recognises", "labelled"]

    def test_miss(self):
        assert fam("A rumor about the color of the center; honor; favor.", "british_spelling") == []

    def test_edge_readaloud_still_hits(self):
        assert fam(box("*Her honour is intact.*"), "british_spelling") == ["honour"]


class TestGrey:
    def test_hit(self):
        assert fam("three grey masks", "grey") == ["grey"]

    def test_miss(self):
        assert fam("three gray masks; greyhound", "grey") == []

    def test_edge_whitelist(self):
        allow = [L.AllowEntry("10_Bestiary.md", "grey", "grey robes", "INVENTIONS #43")]
        assert fam("in grey robes", "grey", fname="10_Bestiary.md", allow=allow) == []
        assert fam("in grey robes", "grey", fname="04_The_Ball.md", allow=allow) == ["grey"]


class TestDesignersNote:
    def test_hit(self):
        assert fam("**Designer's note.** Why.", "designers_note") == ["Designer's note"]

    def test_hit_curly(self):
        assert fam("Designer’s Note:", "designers_note") == ["Designer’s Note"]

    def test_miss(self):
        assert fam("**DM Note —** Why.", "designers_note") == []


class TestAttendantHabit:
    def test_hit(self):
        assert fam("it answers any direct question", "attendant_habit") == ["direct question"]

    def test_hit_truthful(self):
        assert fam("answers literally and truthfully", "attendant_habit") == ["literally and truthfully"]

    def test_miss(self):
        assert fam("it names no one, and looks for the master", "attendant_habit") == []


class TestWhitelistFile:
    def test_load_format(self, tmp_path):
        p = tmp_path / "allow.txt"
        p.write_text("# comment\n\n08_Handouts.md|*|honor to invite you|Handout 1 is canonical\n", encoding="utf-8", newline="\n")
        entries = L.load_allow(p)
        assert entries == [L.AllowEntry("08_Handouts.md", "*", "honor to invite you", "Handout 1 is canonical")]

    def test_bad_line_raises(self, tmp_path):
        p = tmp_path / "allow.txt"
        p.write_text("no pipes here\n", encoding="utf-8", newline="\n")
        with pytest.raises(ValueError):
            L.load_allow(p)

    def test_star_matches_any_file(self):
        allow = [L.AllowEntry("*", "*", "the players", "people at the table")]
        assert L.is_allowed("05_The_Longest_Night.md", "ask the players first", allow)
        assert not L.is_allowed("05_The_Longest_Night.md", "ask the characters", allow)

    def test_shipped_allow_file_has_handout_1(self):
        entries = L.load_allow(TOOLS / "lint_5e_allow.txt")
        assert any(e.file == "08_Handouts.md" and "invite you" in e.text for e in entries)


# --------------------------------------------------------------------------- soft metrics

class TestSentenceLength:
    def test_mean_words(self):
        m = L.soft_metrics("One two three four. Five six.\n", "04_The_Ball.md")
        assert m["sentences"] == 2 and m["mean_wps"] == 3.0

    def test_long_share_counts_semicolon_split(self):
        long_clause = " ".join(["word"] * 31)
        m = L.soft_metrics(f"{long_clause}. Short one.\n", "x.md")
        assert m["long_sentence_pct"] == 50.0
        m2 = L.soft_metrics(" ".join(["word"] * 20) + "; " + " ".join(["word"] * 20) + ".\n", "x.md")
        assert m2["long_sentence_pct"] == 0.0 and m2["sentences"] == 1

    def test_skips_tables_headings_readaloud(self):
        text = ("# A heading with many words in it\n\n| a b c d | e f g |\n|---|---|\n\n"
                + box("*" + " ".join(["word"] * 50) + ".*") + "\nTwo words.\n")
        m = L.soft_metrics(text, "x.md")
        # only "Read this when the doors open:" and "Two words." are prose
        assert m["sentences"] == 2

    def test_abbreviations_do_not_split(self):
        m = L.soft_metrics("It has 30 ft. of reach and e.g. a cloak. Next.\n", "x.md")
        assert m["sentences"] == 2


class TestEmDash:
    def test_rate(self):
        text = " ".join(["word"] * 99) + " — end.\n"
        m = L.soft_metrics(text, "x.md")
        assert m["words"] == 100 and m["emdash_per_k"] == 10.0

    def test_none(self):
        assert L.soft_metrics("No dashes here at all.\n", "x.md")["emdash_per_k"] == 0.0

    def test_readaloud_dash_ignored(self):
        m = L.soft_metrics(box("*a — b — c*") + "\nPlain prose.\n", "x.md")
        assert m["emdash_per_k"] == 0.0


class TestLongParagraphs:
    def test_counts_over_120(self):
        para = " ".join(["word"] * 121) + "."
        assert L.soft_metrics(para + "\n\nShort.\n", "x.md")["long_paras"] == 1

    def test_exactly_120_is_fine(self):
        para = " ".join(["word"] * 120) + "."
        assert L.soft_metrics(para + "\n", "x.md")["long_paras"] == 0

    def test_background_section_excluded(self):
        para = " ".join(["word"] * 150) + "."
        text = "## Adventure Background\n\n" + para + "\n\n## Next\n\n" + para + "\n"
        assert L.soft_metrics(text, "x.md")["long_paras"] == 1

    def test_list_items_are_separate(self):
        item = "- " + " ".join(["word"] * 70) + "."
        assert L.soft_metrics(item + "\n" + item + "\n", "x.md")["long_paras"] == 0


class TestSoftCounts:
    def test_counts(self):
        text = ("The players decide. A player character is hurt. Perhaps you help. "
                "Is it fair? It is not cruel, but kind.\n")
        m = L.soft_metrics(text, "x.md")
        assert (m["the_players"], m["player_character"], m["perhaps"], m["you"],
                m["rhetorical"], m["not_but"]) == (1, 1, 1, 1, 1, 1)

    def test_clean(self):
        m = L.soft_metrics("The characters decide. The DM helps.\n", "x.md")
        assert (m["the_players"], m["player_character"], m["perhaps"], m["you"],
                m["rhetorical"], m["not_but"]) == (0, 0, 0, 0, 0, 0)

    def test_quotes_and_readaloud_excluded(self):
        text = 'He asks, "Do you dance?"\n\n' + box("*Perhaps you see the players?*")
        m = L.soft_metrics(text, "x.md")
        assert (m["you"], m["rhetorical"], m["perhaps"], m["the_players"]) == (0, 0, 0, 0)

    def test_whitelisted_line_excluded(self):
        allow = [L.AllowEntry("x.md", "soft", "the players at the table", "people")]
        m = L.soft_metrics("Ask the players at the table.\n", "x.md", allow)
        assert m["the_players"] == 0


# --------------------------------------------------------------------------- structure

def struct(rule=None, module=FIX_MODULE):
    hits = L.lint_structure(module)
    return [h for h in hits if rule is None or h.rule == rule]


class TestXref:
    def test_good_refs_resolve(self):
        # the fixture's chapter V carries only references that resolve
        assert [h for h in struct("xref") if h.file == "05_The_Longest_Night.md"] == []

    def test_bad_chapter_title(self):
        m = [h.match for h in struct("xref")]
        assert any("No Such Section" in x for x in m)

    def test_bad_card_area_table(self):
        m = " | ".join(h.match for h in struct("xref"))
        assert "S99" in m and "B77" in m and "Table IV–9" in m

    def test_good_card_area_table_not_flagged(self):
        m = " | ".join(h.match for h in struct("xref"))
        assert "S1" not in m.replace("S99", "") and "B9" not in m and "Table IV–1" not in m

    def test_missing_chapter(self):
        assert any("chapter xiv" in h.match.lower() for h in struct("xref"))

    def test_multiline_chapter_title_resolves(self):
        assert not any("Seating" in h.match for h in struct("xref"))


class TestCreatureBold:
    def test_unknown_creature_flagged(self):
        assert [h.match for h in struct("creature_bold")] == ["Ghost Pirates"]

    def test_plural_and_article_match(self):
        # "Eight **Feuding Kinsmen**" and "**The Attendant**" resolve to their blocks
        assert not any("Kinsmen" in h.match or "Attendant" in h.match for h in struct("creature_bold"))

    def test_non_creature_bold_ignored(self):
        assert not any(h.match == "Nastier" for h in struct("creature_bold"))

    def test_only_chapters_04_05_09(self):
        assert all(h.file in ("04_The_Ball.md", "05_The_Longest_Night.md", "09_The_Snakes.md")
                   for h in struct("creature_bold"))


class TestReadAloudTrigger:
    def test_missing_trigger_flagged(self):
        hits = [h for h in struct("readaloud_trigger") if h.file == "09_The_Snakes.md"]
        assert len(hits) == 1 and "untriggered" in hits[0].match

    def test_trigger_present_not_flagged(self, tmp_path):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n" + box("*Fine.*"), encoding="utf-8", newline="\n")
        assert struct("readaloud_trigger", tmp_path) == []

    def test_heading_is_not_a_trigger(self, tmp_path):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n## Area\n\n> *Box.*\n", encoding="utf-8", newline="\n")
        assert len(struct("readaloud_trigger", tmp_path)) == 1

    def test_trigger_must_be_within_two_lines(self, tmp_path):
        (tmp_path / "04_The_Ball.md").write_text(
            "# IV. The Ball\n\nRead this:\n\n\n\n> *Box.*\n", encoding="utf-8", newline="\n")
        assert len(struct("readaloud_trigger", tmp_path)) == 1

    def test_bold_sidebar_needs_no_trigger(self, tmp_path):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n## Area\n\n> **DM Note —** text.\n", encoding="utf-8", newline="\n")
        assert struct("readaloud_trigger", tmp_path) == []


# --------------------------------------------------------------------------- CLI, baseline, check

@pytest.fixture
def mod(tmp_path):
    d = tmp_path / "module"
    shutil.copytree(FIX_MODULE, d)
    return d


def cli(mod, *args):
    allow = mod / "allow.txt"
    if not allow.exists():
        allow.write_text("", encoding="utf-8", newline="\n")
    return L.main(["--module", str(mod), "--baseline-path", str(mod / "baseline.json"),
                   "--allow", str(allow), *args])


class TestCLI:
    def test_baseline_writes_json(self, mod, capsys):
        assert cli(mod, "--baseline") == 0
        data = json.loads((mod / "baseline.json").read_text(encoding="utf-8"))
        assert set(data) >= {"hard", "soft", "structure"}
        assert data["hard"]["04_The_Ball.md"]["role_name"]["MM"] >= 1

    def test_check_passes_unchanged(self, mod):
        cli(mod, "--baseline")
        assert cli(mod, "--check") == 0

    def test_check_passes_when_hits_go_down(self, mod):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8").replace("The MM", "The DM", 1), encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 0

    def test_check_fails_on_new_hard_hit(self, mod, capsys):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nThe PCs leave with 30 gp.\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 1
        assert "pcs" in capsys.readouterr().out

    def test_check_fails_on_new_structure_hit(self, mod):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nSee card S42.\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 1

    def test_check_fails_on_soft_regression(self, mod, capsys):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\n" + " — ".join(["word"] * 60) + ".\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 1
        assert "emdash_per_k" in capsys.readouterr().out

    def test_check_fails_on_new_soft_count(self, mod):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nPerhaps the players will notice.\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 1

    def test_check_without_baseline_errors(self, mod):
        assert cli(mod, "--check") == 2

    def test_report_prints_table(self, mod, capsys):
        assert cli(mod, "--report") == 0
        out = capsys.readouterr().out
        assert "| file |" in out and "04_The_Ball.md" in out and "TOTAL" in out

    def test_file_limits_scope(self, mod, capsys):
        assert cli(mod, "--file", "09_The_Snakes.md") == 0
        out = capsys.readouterr().out
        assert "09_The_Snakes.md" in out and "04_The_Ball.md:" not in out

    def test_excludes_inventions_and_style(self, mod):
        (mod / "INVENTIONS_5e.md").write_text("The MM invented this.\n", encoding="utf-8", newline="\n")
        (mod / "STYLE_5e.md").write_text("Never write MM.\n", encoding="utf-8", newline="\n")
        rep = L.run(mod, allow=[])
        assert not any(h.file in ("INVENTIONS_5e.md", "STYLE_5e.md") for h in rep["hard"])

    def test_real_module_runs_fast(self):
        import time
        t = time.time()
        rep = L.run(L.MODULE, allow=L.load_allow(L.ALLOW))
        assert time.time() - t < 10
        assert "04_The_Ball.md" in rep["soft"]


# --------------------------------------------------------------------------- fixtures

class TestFixtureFiles:
    def test_hard_fixture_hits_every_family(self):
        text = (FIX / "hard_hits.md").read_text(encoding="utf-8")
        got = {h.family for h in L.lint_hard(text, "04_The_Ball.md")}
        assert got == set(L.HARD_FAMILIES)

    def test_clean_fixture_has_no_hard_hits(self):
        text = (FIX / "clean.md").read_text(encoding="utf-8")
        assert L.lint_hard(text, "04_The_Ball.md") == []

    def test_clean_fixture_meets_soft_targets(self):
        m = L.soft_metrics((FIX / "clean.md").read_text(encoding="utf-8"), "04_The_Ball.md")
        assert m["mean_wps"] <= 19 and m["emdash_per_k"] <= 8 and m["long_paras"] == 0


# =========================================================================== R0.2 upgrades
# (review-fix pass, DESIGN_oraga_5e_review_fixes §2): unwrapping, the rule-scoped
# allowlist, nine new rule families and the defined-terms check. At least three tests each.

class TestUnwrapBlocks:
    def test_wrapped_lines_join(self):
        blocks = L.unwrap("One line\nand its tail.\n\nNext.\n")
        assert [b.text for b in blocks] == ["One line and its tail.", "Next."]

    def test_line_mapping(self):
        b = L.unwrap("Alpha beta\ngamma delta\n")[0]
        assert L.block_line(b, b.text.index("gamma")) == 2 and L.block_line(b, 0) == 1

    def test_list_items_table_rows_and_quotes_split(self):
        text = "- one\n- two\n\n| a |\n| b |\n\nPlain\n> quoted\n"
        assert [b.text for b in L.unwrap(text)] == ["- one", "- two", "| a |", "| b |", "Plain", "quoted"]

    def test_bold_field_labels_in_quotes_split(self):
        text = "> **Wants.** Money.\n> **Breaks.** At half.\n"
        assert len(L.unwrap(text)) == 2


class TestWrappedRules:
    def test_wrapped_save_demand_now_hits(self):
        assert fam("Each guest must make a DC 13\nDexterity save or fall.", "save_damage") == ["make a DC 13 Dexterity save"]

    def test_wrapped_bare_dc_now_hits(self):
        got = fam("The lock is a DC\n18 with thieves' tools, or a DC 15 Strength\n(Athletics).", "bare_dc")
        assert got == ["DC 18", "DC 15 Strength (Athletics)"]

    def test_wrapped_full_form_is_clean(self):
        assert fam("Forcing it takes a DC 15 Strength\n(Athletics) check.", "bare_dc") == []

    def test_hit_line_is_where_the_match_starts(self):
        hits = L.lint_hard("Intro line.\nThe PCs\narrive.\n", "04_The_Ball.md")
        assert [(h.family, h.line) for h in hits] == [("pcs", 2)]


class TestScopedAllow:
    def test_scoped_entry_exempts_only_its_rule(self):
        allow = [L.AllowEntry("04_The_Ball.md", "bare_dc", "the skill that fits, DC 10", "choice")]
        text = "An ability check using the skill that fits, DC 10, and the PCs nod."
        assert fam(text, "bare_dc", allow=allow) == []
        assert fam(text, "pcs", allow=allow) == ["PCs"]

    def test_entry_exempts_only_the_matched_span(self):
        allow = [L.AllowEntry("04_The_Ball.md", "bare_dc", "the skill that fits, DC 10", "choice")]
        text = "Use the skill that fits, DC 10. The lock is DC 18."
        assert fam(text, "bare_dc", allow=allow) == ["DC 18"]

    def test_star_rule_exempts_every_rule(self):
        allow = [L.AllowEntry("08_Handouts.md", "*", "we look forward", "Handout 1")]
        assert fam("as we look forward to a bright future", "designer_we", "08_Handouts.md", allow) == []

    def test_old_three_field_format_raises(self, tmp_path):
        p = tmp_path / "allow.txt"
        p.write_text("08_Handouts.md|honor to invite you|Handout 1 is canonical\n", encoding="utf-8", newline="\n")
        with pytest.raises(ValueError):
            L.load_allow(p)

    def test_shipped_entries_are_scoped(self):
        entries = L.load_allow(TOOLS / "lint_5e_allow.txt")
        assert all(e.rule for e in entries)
        assert any(e.rule == "bare_dc" for e in entries) and any(e.rule == "designer_we" for e in entries)
        assert all(e.rule == "*" for e in entries if "Handout 1" in e.reason)


class TestEmphasisItalics:
    def test_hit_single_word(self):
        assert fam("Bare steel *voids* the whole scene.", "emphasis_italics") == ["*voids*"]

    def test_hit_phrase(self):
        assert fam("Success comes *at a cost* here.", "emphasis_italics") == ["*at a cost*"]

    def test_hit_rules_term(self):
        assert fam("The character gains *Heroic Inspiration*.", "emphasis_italics") == ["*Heroic Inspiration*"]

    def test_miss_spells_labels_bold(self):
        text = "*Failure:* 9 (2d8) Force damage. She casts *Mage Armor*. They face **inward**."
        assert fam(text, "emphasis_italics") == []

    def test_miss_whole_italic_note(self):
        assert fam("*a whole note to the DM in italics, as a paragraph.*", "emphasis_italics") == []

    def test_miss_readaloud_and_speech(self):
        text = 'He says, "It is *mine*."\n\n' + box("*The wall is *very* high.*")
        assert fam(text, "emphasis_italics") == []


class TestOrSkills:
    def test_hit(self):
        assert fam("a DC 13 Wisdom (Insight or Perception) check", "or_skills") == ["(Insight or Perception)"]

    def test_hit_slash(self):
        assert fam("a DC 13 Charisma (Persuasion/Deception) check", "or_skills") == ["(Persuasion/Deception)"]

    def test_miss_spelled_out(self):
        text = "a DC 13 Wisdom (Insight) or DC 13 Wisdom (Perception) check"
        assert fam(text, "or_skills") == []

    def test_edge_table_still_hits(self):
        assert fam("| Who | Check |\n|---|---|\n| Gate | 13 Wisdom (Insight or Perception) |\n", "or_skills") == ["(Insight or Perception)"]


class TestHtmlComment:
    def test_hit(self):
        assert fam("<!-- INVENTIONS #11: for review. -->", "html_comment") == ["<!--"]

    def test_hit_inside_statblock(self):
        text = "### Bought Blade\n*Medium Humanoid*\n<!-- TODO -->\n\n**AC** 16\n"
        assert fam(text, "html_comment", "10_Bestiary.md") == ["<!--"]

    def test_miss(self):
        assert fam("The arrow -> points; a <b>bold</b> tag is not a comment.", "html_comment") == []

    def test_edge_scoped_allow(self):
        allow = [L.AllowEntry("09_The_Snakes.md", "html_comment", "<!-- keep", "anchor")]
        assert fam("<!-- keep -->", "html_comment", "09_The_Snakes.md", allow) == []


class TestRepoFilename:
    def test_hit_chapter_file(self):
        assert fam("chapter IX, *The Snakes* (`09_The_Snakes.md`)", "repo_filename") == ["09_The_Snakes.md"]

    def test_hit_data_files(self):
        assert fam("See facet.yaml and flow.json.", "repo_filename") == ["facet.yaml", "flow.json"]

    def test_miss(self):
        assert fam("See chapter IX and the Bestiary.", "repo_filename") == []

    def test_edge_readme_exempt(self):
        assert fam("| `STYLE_5e.md` | the style sheet |", "repo_filename", "README.md") == []

    def test_edge_image_link_target_is_not_prose(self):
        # R4: chapter VIII embeds the maps; a link target is not a file name in prose
        assert fam("![Map VIII–1: The Palace](maps/map_viii_1_palace.svg)", "repo_filename") == []
        assert fam("*[PNG](maps/map_viii_1_palace.png).*", "repo_filename") == []

    def test_hit_file_name_beside_a_link(self):
        assert fam("See build_maps.py and [the map](maps/a.svg).", "repo_filename") == ["build_maps.py"]


class TestSimJargon:
    def test_hit_simulation(self):
        assert fam("That is how the fight played in simulation.", "sim_jargon") == ["simulation"]

    def test_hit_one_fight_in(self):
        assert fam("A character drops in about one fight in twenty.", "sim_jargon") == ["one fight in twenty"]

    def test_hit_runs_and_monte_carlo(self):
        assert fam("Over 1,000 runs of Monte Carlo it held.", "sim_jargon") == ["1,000 runs", "Monte Carlo"]

    def test_miss_ordinary_runs(self):
        assert fam("After the lights die, the night runs in this order.", "sim_jargon") == []


class TestConversionWide:
    def test_hit_facets_edition(self):
        assert fam("**Sidebar — for players who know the Facets edition**", "conversion_wide") == ["Facets edition"]

    def test_hit_old_domains_and_conversion(self):
        got = fam("A guide to the old domains. This is the fifth-edition conversion.", "conversion_wide")
        assert got == ["old domains", "fifth-edition conversion"]

    def test_hit_inventions(self):
        assert fam("chapter XI (hand it out), and *Inventions*.", "conversion_wide") == ["Inventions"]

    def test_miss(self):
        assert fam("The house inventions; part of the Facets of Origin project (GPLv3).", "conversion_wide") == []


class TestAnachronism:
    def test_hit_memo(self):
        assert fam("The memo from the east arrives.", "anachronism") == ["memo"]

    def test_hit_businessperson(self):
        assert fam("A businessperson who has been shot at.", "anachronism") == ["businessperson"]

    def test_miss(self):
        assert fam("She has a long memory and memorizes every name.", "anachronism") == []

    def test_edge_readaloud_still_hits(self):
        assert fam(box("*A memo lies on the desk.*"), "anachronism") == ["memo"]


class TestTriggerFormat:
    def _hits(self, tmp_path, text):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n" + text, encoding="utf-8", newline="\n")
        return struct("trigger_format", tmp_path)

    def test_pinned_form_passes(self, tmp_path):
        assert self._hits(tmp_path, "**Read this when the doors open:**\n\n> *Box.*\n") == []

    def test_wrapped_pinned_form_passes(self, tmp_path):
        assert self._hits(tmp_path, "**Read this when a character\nsteps out:**\n\n> *Box.*\n") == []

    def test_plain_trigger_hits(self, tmp_path):
        assert len(self._hits(tmp_path, "Read this when the doors open:\n\n> *Box.*\n")) == 1

    def test_card_trigger_hits(self, tmp_path):
        got = self._hits(tmp_path, "***Trigger — read on entering the corridor:***\n\n> *Box.*\n")
        assert len(got) == 1 and "Trigger" in got[0].match

    def test_missing_trigger_is_readaloud_trigger_only(self, tmp_path):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n## Area\n\n> *Box.*\n", encoding="utf-8", newline="\n")
        assert struct("trigger_format", tmp_path) == [] and len(struct("readaloud_trigger", tmp_path)) == 1


class TestBoxLabel:
    def _hits(self, tmp_path, text):
        (tmp_path / "04_The_Ball.md").write_text("# IV. The Ball\n\n" + text, encoding="utf-8", newline="\n")
        return [h.match for h in struct("box_label", tmp_path)]

    def test_heading_style_passes(self, tmp_path):
        assert self._hits(tmp_path, "> **DM Note — the first check of the night**\n>\n> Text.\n") == []

    def test_run_in_colon_hits(self, tmp_path):
        assert len(self._hits(tmp_path, "> **Sidebar — Steel at the ball:** the Orthaen carry.\n")) == 1

    def test_run_in_period_hits(self, tmp_path):
        assert len(self._hits(tmp_path, "> **DM Note — the factor.** The captain never learns.\n")) == 1

    def test_empty_title_hits(self, tmp_path):
        assert len(self._hits(tmp_path, "> **Troubleshooting —** text follows.\n")) == 1

    def test_legend_list_item_ignored(self, tmp_path):
        assert self._hits(tmp_path, "- **Sidebar —** a piece of the world.\n") == []


class TestDefinedTerms:
    @pytest.fixture
    def world(self, tmp_path):
        mod = tmp_path / "m"
        mod.mkdir()
        (mod / "02_The_World_and_the_Night.md").write_text(
            "# II. World\n\nThe **Orthaen**, the city's tribe, rule here.\n", encoding="utf-8", newline="\n")
        (mod / "04_The_Ball.md").write_text(
            "# IV. The Ball\n\nA Scora reads the figure. An Orthaen guard nods. A Dekhi waits.\n", encoding="utf-8", newline="\n")
        st = tmp_path / "s"
        st.mkdir()
        (st / "V1_Lineages.md").write_text("# V1\n\n## Orthaen\n\nx\n\n## Scora\n\ny\n\n## Dekhi\n\nz\n", encoding="utf-8", newline="\n")
        terms = tmp_path / "terms.txt"
        terms.write_text("# term|canon|gloss file|gloss text\n"
                         "Orthaen|V1_Lineages.md|02_The_World_and_the_Night.md|the city's tribe\n"
                         "Scora|V1_Lineages.md|-|-\n", encoding="utf-8", newline="\n")
        return mod, terms, st

    def _hits(self, world):
        mod, terms, st = world
        return L.lint_terms(mod, terms, st)

    def test_unglossed_term_hits(self, world):
        got = [h for h in self._hits(world) if "Scora" in h.match]
        assert len(got) == 1 and got[0].file == "04_The_Ball.md" and got[0].line == 3

    def test_glossed_term_passes(self, world):
        assert not any("Orthaen" in h.match for h in self._hits(world))

    def test_unlisted_canon_term_hits(self, world):
        assert any(h.match == "unlisted canon term: Dekhi" for h in self._hits(world))

    def test_stale_gloss_hits(self, world):
        mod, terms, st = world
        (mod / "02_The_World_and_the_Night.md").write_text("# II. World\n\nThe Orthaen rule.\n", encoding="utf-8", newline="\n")
        assert any("stale gloss: Orthaen" in h.match for h in L.lint_terms(mod, terms, st))

    def test_bad_terms_line_raises(self, tmp_path):
        p = tmp_path / "t.txt"
        p.write_text("Orthaen|V1\n", encoding="utf-8", newline="\n")
        with pytest.raises(ValueError):
            L.load_terms(p)

    def test_canon_vocabulary_reads_settings(self):
        voc = L.canon_vocabulary(L.SETTINGS)
        assert {"Scora", "Kshalo", "Orthaen", "Boranis", "Vaskarin"} <= voc

    def test_real_module_glosses_scora_and_kshalo(self):
        # R2.5 (P2-8): both are glossed at first mention, so the check is clean.
        got = {h.match for h in L.lint_terms(L.MODULE, L.TERMS, L.SETTINGS)}
        assert not any("Scora" in m or "Kshalo" in m for m in got)
        assert not any(m.startswith("unlisted canon term") or m.startswith("stale gloss") for m in got)


class TestNearDuplicate:
    """R5.2 (O38): no paragraph pair across chapters over 80% similar."""

    PARA = ("Callun wants the contract voided before midnight, fears the Circle more than "
            "the Church, and keeps the ledger of every debt the house owes in a cipher only "
            "he and his sister can read, which is why the Circle keeps him close.")

    def _mod(self, tmp_path, a, b):
        (tmp_path / "07_Cast_of_the_Ball.md").write_text("# VII. Cast\n\n" + a + "\n", encoding="utf-8", newline="\n")
        (tmp_path / "09_The_Snakes.md").write_text("# IX. Snakes\n\n" + b + "\n", encoding="utf-8", newline="\n")
        return tmp_path

    def test_copy_across_chapters_hits(self, tmp_path):
        mod = self._mod(tmp_path, self.PARA, self.PARA.replace("before midnight", "by midnight"))
        got = L.lint_near_duplicates(mod)
        assert len(got) == 1 and got[0].rule == "near_duplicate"
        assert got[0].file == "09_The_Snakes.md" and got[0].line == 3
        assert "07_Cast_of_the_Ball.md" in got[0].match

    def test_pointer_passes(self, tmp_path):
        mod = self._mod(tmp_path, self.PARA,
                        "Callun is dangerous with a knife in a crowd and never alone "
                        "(see chapter VII, \"Callun\") for his want, fear and secret, which "
                        "this card does not repeat because the dossier holds them.")
        assert L.lint_near_duplicates(mod) == []

    def test_same_chapter_repeat_ignored(self, tmp_path):
        mod = self._mod(tmp_path, self.PARA + "\n\n" + self.PARA, "Short.")
        assert L.lint_near_duplicates(mod) == []

    def test_short_paragraphs_ignored(self, tmp_path):
        line = "The doors are shut and the guards are watching them closely."
        assert L.lint_near_duplicates(self._mod(tmp_path, line, line)) == []

    def test_whitelist_exempts(self, tmp_path):
        mod = self._mod(tmp_path, self.PARA, self.PARA)
        allow = [L.AllowEntry("09_The_Snakes.md", "near_duplicate", "keeps the ledger",
                              "test")]
        assert L.lint_near_duplicates(mod, allow) == []

    def test_wrapped_and_quoted_copy_hits(self, tmp_path):
        wrapped = "> " + self.PARA[:80] + "\n> " + self.PARA[80:]
        assert len(L.lint_near_duplicates(self._mod(tmp_path, self.PARA, wrapped))) == 1

    def test_reported_in_run_and_report(self, tmp_path):
        mod = self._mod(tmp_path, self.PARA, self.PARA)
        rep = L.run(mod, allow=[], terms=tmp_path / "none.txt", settings=tmp_path)
        assert any(h.rule == "near_duplicate" for h in rep["structure"])
        assert "| near_duplicate | 1 |" in L.report_tables(rep)

    def test_real_module_is_clean(self):
        assert L.lint_near_duplicates(L.MODULE, L.load_allow(L.ALLOW)) == []


# =========================================================================== R5.3 tics
# (review-fix pass, DESIGN_oraga_5e_review_fixes O39, P2-23): module-wide counts of the
# verbal tics with targets, per-file counts, and each file's share of the cut. Read-aloud
# and quoted (canon) speech are never counted. At least three tests per tic family.

TIC_SAMPLES = {
    "exactly": "The door opens exactly at midnight.",
    "the_whole": "The whole room turns to look.",
    "quietly": "Callun quietly leaves the gallery.",
    "out_loud": "Count the bell strokes out loud.",
    "genuinely": "She is genuinely afraid of him.",
    "say_so": "If the clock fills, say so.",
    "permanent_confusion": "He carries guests out, to everyone's permanent confusion.",
    "not_but": "The guard is not cruel but tired.",
}


class TestTics:
    def test_every_family_has_a_target(self):
        assert set(L.TIC_TARGETS) == set(TIC_SAMPLES)
        assert L.TIC_TARGETS == {"exactly": 15, "the_whole": 15, "quietly": 10,
                                 "out_loud": 8, "genuinely": 4, "say_so": 5,
                                 "permanent_confusion": 1, "not_but": 8}

    @pytest.mark.parametrize("tic", sorted(TIC_SAMPLES))
    def test_hit_in_dm_prose(self, tic):
        got = L.tic_counts(TIC_SAMPLES[tic] + "\n", "x.md")
        assert got[tic] == 1
        assert sum(got.values()) == 1

    @pytest.mark.parametrize("tic", sorted(TIC_SAMPLES))
    def test_readaloud_not_counted(self, tic):
        text = box("*" + TIC_SAMPLES[tic] + "*")
        assert L.tic_counts(text, "x.md")[tic] == 0

    @pytest.mark.parametrize("tic", sorted(TIC_SAMPLES))
    def test_quoted_speech_not_counted(self, tic):
        text = 'Vorlain says, "' + TIC_SAMPLES[tic] + '" and leaves.\n'
        assert L.tic_counts(text, "x.md")[tic] == 0

    @pytest.mark.parametrize("tic", sorted(TIC_SAMPLES))
    def test_whitelist_exempts(self, tic):
        s = TIC_SAMPLES[tic]
        allow = [L.AllowEntry("x.md", "tics", s[:-1], "test")]
        assert L.tic_counts(s + "\n", "x.md", allow)[tic] == 0
        other = [L.AllowEntry("y.md", "tics", s[:-1], "other file")]
        assert L.tic_counts(s + "\n", "x.md", other)[tic] == 1

    def test_case_insensitive_and_wrapped(self):
        text = "Exactly so. THE WHOLE night. Say it out\nloud. Say so now.\n"
        got = L.tic_counts(text, "x.md")
        assert (got["exactly"], got["the_whole"], got["out_loud"], got["say_so"]) == (1, 1, 1, 1)

    def test_word_boundaries(self):
        got = L.tic_counts("Inexactly wholesome, the wholeness of loudly saying so.\n", "x.md")
        assert sum(got.values()) == 0

    def test_tables_and_dm_boxes_count(self):
        text = ("| a | b |\n|---|---|\n| exactly | the whole |\n\n"
                "> **DM Note — the clock**\n>\n> Say so quietly.\n")
        got = L.tic_counts(text, "x.md")
        assert (got["exactly"], got["the_whole"], got["say_so"], got["quietly"]) == (1, 1, 1, 1)

    def test_not_but_needs_both_halves_in_one_clause(self):
        assert L.tic_counts("It is not here. But it was.\n", "x.md")["not_but"] == 0
        assert L.tic_counts("It is not cruel, but kind.\n", "x.md")["not_but"] == 1
        assert L.tic_counts("It is the palace, not the gate.\n", "x.md")["not_but"] == 0

    def test_permanent_confusion_variants(self):
        text = ("to everyone's permanent confusion including his own. "
                "To everyone’s permanent confusion, again.\n")
        assert L.tic_counts(text, "x.md")["permanent_confusion"] == 2

    def test_soft_metrics_carry_tics(self):
        m = L.soft_metrics("Exactly the whole thing, quietly.\n", "x.md")
        assert (m["tic_exactly"], m["tic_the_whole"], m["tic_quietly"]) == (1, 1, 1)
        assert m["tic_say_so"] == 0


class TestTicBudget:
    def test_share_is_proportional_and_sums_to_excess(self):
        per_file = {"a.md": {"exactly": 30}, "b.md": {"exactly": 10}, "c.md": {"exactly": 0}}
        b = L.tic_budget(per_file, {"exactly": 20})
        cut = {f: per_file[f]["exactly"] - b[f]["exactly"] for f in per_file}
        assert sum(cut.values()) == 20
        assert cut == {"a.md": 15, "b.md": 5, "c.md": 0}

    def test_under_target_needs_no_cut(self):
        per_file = {"a.md": {"quietly": 3}, "b.md": {"quietly": 4}}
        b = L.tic_budget(per_file, {"quietly": 10})
        assert b == {"a.md": {"quietly": 3}, "b.md": {"quietly": 4}}

    def test_rounding_hits_target_exactly(self):
        per_file = {f"{i}.md": {"say_so": 1} for i in range(7)}
        b = L.tic_budget(per_file, {"say_so": 5})
        assert sum(v["say_so"] for v in b.values()) == 5
        assert all(0 <= v["say_so"] <= 1 for v in b.values())

    def test_budget_never_negative(self):
        per_file = {"a.md": {"permanent_confusion": 4}, "b.md": {"permanent_confusion": 1}}
        b = L.tic_budget(per_file, {"permanent_confusion": 1})
        assert sum(v["permanent_confusion"] for v in b.values()) == 1
        assert all(v["permanent_confusion"] >= 0 for v in b.values())


class TestTicCheckAndReport:
    def test_check_fails_when_a_tic_goes_up(self, mod, capsys):
        cli(mod, "--baseline")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nThe guards genuinely care.\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 1
        assert "tic_genuinely" in capsys.readouterr().out

    def test_check_passes_when_tics_go_down(self, mod):
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nThe guards genuinely care.\n", encoding="utf-8", newline="\n")
        cli(mod, "--baseline")
        p.write_text(p.read_text(encoding="utf-8").replace("genuinely ", ""), encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 0

    def test_old_baseline_without_tics_does_not_fail(self, mod):
        cli(mod, "--baseline")
        bp = mod / "baseline.json"
        data = json.loads(bp.read_text(encoding="utf-8"))
        for m in data["soft"].values():
            for k in [k for k in m if k.startswith("tic_")]:
                del m[k]
        bp.write_text(json.dumps(data), encoding="utf-8", newline="\n")
        p = mod / "04_The_Ball.md"
        p.write_text(p.read_text(encoding="utf-8") + "\nExactly.\n", encoding="utf-8", newline="\n")
        assert cli(mod, "--check") == 0

    def test_report_has_tic_table_with_targets_and_budget(self, mod, capsys):
        assert cli(mod, "--report") == 0
        out = capsys.readouterr().out
        assert "| tic | target | module |" in out
        assert "| exactly | 15 |" in out
        assert "budget" in out.lower()
