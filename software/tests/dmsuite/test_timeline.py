"""T4.11: the session timeline, pure part. Events become readable lines; runs of moves collapse."""
from dmsuite.table import timeline as TL


def ev(seq, type_, payload, actor=1, audience="all"):
    return {"seq": seq, "ts": "2026-12-18T20:00:00", "actor": actor, "type": type_, "audience": audience,
            "payload": payload, "session": 1}


NAMES = {1: "dm", 2: "aria", 3: "bram"}


def lines(evs):
    return [(l["kind"], l["text"]) for l in TL.build(evs, NAMES)]


def tok(id_, name, x, y, hp=None, hp_max=None):
    return {"token": {"id": id_, "name": name, "x": x, "y": y, "hp": hp, "hp_max": hp_max}}


def test_moves_of_one_token_collapse_to_the_last_position():
    out = lines([ev(1, "token.changed", tok(7, "Goblin", 1, 1), audience="gm"),
                 ev(2, "token.changed", tok(7, "Goblin", 2, 1), audience="gm"),
                 ev(3, "token.changed", tok(7, "Goblin", 3, 4), audience="gm"),
                 ev(4, "token.changed", tok(8, "Aria", 0, 0), audience="gm"),
                 ev(5, "token.changed", tok(7, "Goblin", 5, 5), audience="gm")])
    assert out == [("move", "Goblin: at 3, 4"), ("move", "Aria: at 0, 0"), ("move", "Goblin: at 5, 5")]


def test_a_line_between_breaks_a_run():
    out = lines([ev(1, "token.changed", tok(7, "Goblin", 1, 1)), ev(2, "chat", {"text": "hi", "to": "all"}, actor=2),
                 ev(3, "token.changed", tok(7, "Goblin", 2, 2))])
    assert [k for k, _ in out] == ["move", "chat", "move"]


def test_collapsed_line_keeps_its_first_seq_and_last_state():
    out = TL.build([ev(4, "token.changed", tok(7, "Goblin", 1, 1, 7, 7)),
                    ev(9, "token.changed", tok(7, "Goblin", 2, 2, 3, 7))], NAMES)
    assert len(out) == 1 and out[0]["seq"] == 4 and out[0]["last_seq"] == 9
    assert out[0]["text"] == "Goblin: at 2, 2, 3/7 HP"


def test_rolls_chat_and_cards():
    out = lines([ev(1, "roll", {"label": "Stealth", "total": 14, "text": "1d20 (12) + 2"}, actor=2),
                 ev(2, "roll", {"label": "", "total": 5, "text": "1d6 (5)", "secret": True}, actor=1, audience="gm"),
                 ev(3, "roll", {"label": "Longsword", "total": 17, "text": "1d20 (12) + 5",
                                "card": {"kind": "attack", "target": "Goblin", "hit": True}}, actor=2),
                 ev(4, "chat", {"text": "psst", "to": "gm"}, actor=3, audience="gm+3")])
    assert out == [("roll", "aria rolls Stealth: 14 (1d20 (12) + 2)"),
                   ("roll", "dm rolls in secret: 5 (1d6 (5))"),
                   ("roll", "Longsword vs Goblin: 17, a hit"),
                   ("chat", "bram (to the GM): psst")]


def test_the_rest_of_the_record():
    out = lines([
        ev(1, "session.started", {"number": 1, "title": "Smoke"}),
        ev(2, "codex.revealed", {"path": "npcs/ada.md", "title": "Ada", "secret": False}),
        ev(3, "codex.revealed", {"path": "npcs/ada.md", "title": "Ada", "secret": True}),
        ev(4, "handout.shown", {"path": "maps/x.png", "title": "The map"}),
        ev(5, "rolltable.rolled", {"table": "Road weather", "roll": 3, "text": "Drizzle"}),
        ev(6, "time.advanced", {"minutes": 60, "label": "3 Thaw 1201", "weekday": "Moonday", "time": "09:00"}),
        ev(7, "weather.changed", {"text": "Fog"}),
        ev(8, "weather.changed", {"text": None}),
        ev(9, "rest.taken", {"kind": "short", "minutes": 60, "chars": [{"id": 1, "name": "Aria", "benefit": True},
                                                                       {"id": 2, "name": "Bram", "benefit": False}]}),
        ev(10, "rest.hit_die", {"name": "Aria", "die": "d10", "roll": 6, "con": 2, "healed": 8}),
        ev(11, "loot.awarded", {"shares": [{"name": "Aria", "coins": {"gp": 5}, "items": [{"name": "Rope", "qty": 2}]}]}),
        ev(12, "xp.awarded", {"each": 50, "encounter": "Camp", "chars": [{"name": "Aria", "gained": 50, "ready": True}]}),
        ev(13, "level.granted", {"chars": [{"name": "Aria"}]}),
        ev(14, "initiative.changed", {"state": {}, "turn": "Goblin", "round": 2}, audience="gm"),
        ev(15, "initiative.changed", {"state": {}}, audience="gm"),
        ev(16, "scene.changed", {"scene": 3}),
        ev(17, "note", {"text": "Aria hides"}),
        ev(18, "table.changed", {}, audience="players"),
        ev(19, "session.ended", {"number": 1, "title": "Smoke"}),
    ])
    assert out == [
        ("session", "Session 1, “Smoke”, begins"),
        ("reveal", "Revealed “Ada” in the codex"),
        ("reveal", "Revealed a secret in “Ada”"),
        ("reveal", "Handout shown: “The map”"),
        ("table", "Road weather (3): Drizzle"),
        ("time", "Time passes (1 hour): Moonday, 3 Thaw 1201, 09:00"),
        ("weather", "The weather: Fog"),
        ("weather", "The weather is cleared"),
        ("rest", "Short rest: Aria, Bram (no benefit)"),
        ("rest", "Aria spends a d10: 6 + 2, regains 8 HP"),
        ("loot", "Loot: Aria gets 5 gp, 2 × Rope"),
        ("xp", "50 XP each for Camp: Aria (level ready)"),
        ("level", "A new level for Aria"),
        ("combat", "Round 2: Goblin's turn"),
        ("scene", "The table moves to a new scene"),
        ("note", "Aria hides"),
        ("session", "Session 1, “Smoke”, ends"),
    ]


def test_time_wording():
    assert TL.duration(1) == "1 minute" and TL.duration(90) == "1 hour 30 minutes"
    assert TL.duration(8 * 60) == "8 hours" and TL.duration(2 * 1440 + 60) == "2 days 1 hour"
    assert TL.duration(-60) == "1 hour back"


def test_unknown_and_broken_events_are_skipped_not_fatal():
    out = lines([ev(1, "mystery.thing", {"x": 1}), ev(2, "loot.awarded", {"shares": "nonsense"}),
                 ev(3, "roll", {}), ev(4, "chat", {"text": "ok", "to": "all"}, actor=99)])
    assert out == [("chat", "user 99: ok")]


# --- review fixes (docs/REVIEW_dmsuite_p4_record.md) -----------------------------------------------------------------

def test_q2_real_card_shapes():
    out = lines([
        ev(1, "roll", {"label": "Aria: death save", "total": 14, "text": "1d20 (14)",
                       "card": {"kind": "death", "id": "a", "result": "success"}}, actor=2),
        ev(2, "roll", {"label": "Aria: initiative", "total": 15, "text": "1d20 (13) + 2",
                       "card": {"kind": "initiative", "id": "b"}}, actor=2),
        ev(3, "roll", {"label": "Aria: Longsword attack", "total": 17, "text": "1d20 (12) + 5",
                       "card": {"kind": "attack", "id": "c", "target": "Goblin", "hit": True}}, actor=2),
        ev(4, "roll", {"label": "", "total": 9, "text": "1d20 (9)", "card": {"kind": "save", "id": "d"}}, actor=3),
    ])
    assert out == [("roll", "Aria: death save: 14, success"),
                   ("roll", "Aria: initiative: 15"),
                   ("roll", "Aria: Longsword attack vs Goblin: 17, a hit"),
                   ("roll", "bram's save roll: 9")]


def test_q5_a_roll_shown_later_says_so():
    out = lines([ev(1, "rolltable.rolled", {"table": "Names", "roll": 2, "text": "Ada", "shown": False}, audience="gm"),
                 ev(2, "rolltable.rolled", {"table": "Names", "roll": 2, "text": "Ada", "shown": True, "of": 1})])
    assert out == [("table", "Names (2): Ada"), ("table", "Shown to the table: Names (2): Ada")]


def test_q7_scene_overrides_and_hidden_secrets():
    evs = [ev(1, "scene.changed", {"scene": 3, "unchanged_for": [2]}),
           ev(2, "codex.hidden", {"path": "a", "title": "Ada", "secret": True}, audience="gm")]
    assert [l["text"] for l in TL.build(evs, NAMES, viewer=2)] == ["Hid a secret in “Ada” again"]
    assert [l["text"] for l in TL.build(evs, NAMES, viewer=3)][0] == "The table moves to a new scene"


def test_q8_only_gm_audiences_are_private():
    out = TL.build([ev(1, "chat", {"text": "a", "to": "all"}, audience="players"),
                    ev(2, "chat", {"text": "b", "to": "all"}, audience="u:2"),
                    ev(3, "chat", {"text": "c", "to": "gm"}, audience="gm+2"),
                    ev(4, "note", {"text": "d"}, audience="gm")], NAMES)
    assert [l["private"] for l in out] == [False, False, True, True]
