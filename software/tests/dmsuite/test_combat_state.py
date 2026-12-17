"""T3.14-T3.16 through the API: timed conditions, death saves and concentration (DECISIONS P3-D10 to
P3-D13)."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_characters import FIGHTER, create
from tests.dmsuite.test_damage_apply import hurt
from tests.dmsuite.test_saves import face, roll  # noqa: F401  (fixture)
from tests.dmsuite.test_tokens import add, table, view  # noqa: F401  (fixture)


def post(client, tb, path, role="dm", **body):
    return client.post(f"{tb['base']}{path}", json=body, headers=auth(tb["tokens"][role]))


@pytest.fixture
def fight(table, client):
    """Aria (a PC, 28 HP) and two goblins in initiative, in the order Aria, Goblin 1, Goblin 2; Aria's turn."""
    ch = create(client, table["tokens"], table["cid"], FIGHTER)
    pc = add(client, table, kind="pc", character=ch["id"], x=2, y=2).json()
    g1 = add(client, table, kind="monster", monster="goblin", name="Goblin 1", x=3, y=2).json()
    g2 = add(client, table, kind="monster", monster="goblin", name="Goblin 2", x=4, y=2).json()
    tr = post(client, table, "/initiative/add", tokens=[pc["id"], g1["id"], g2["id"]], names=[]).json()
    ids = {e["token"]: e["id"] for e in tr["entries"]}
    for tok, n in ((pc, 20), (g1, 15), (g2, 10)):
        post(client, table, "/initiative/set", entry=ids[tok["id"]], init=n)
    assert post(client, table, "/initiative/start").status_code == 200
    return {"pc": pc, "g1": g1, "g2": g2, "entry": ids, "char": ch}


def token(client, tb, tid, role="dm"):
    return next((t for t in view(client, tb, role)["tokens"] if t["id"] == tid), None)


def nxt(client, tb, n=1):
    for _ in range(n):
        r = post(client, tb, "/initiative/next")
        assert r.status_code == 200, r.text
    return r.json()


def timed(client, tb, tid, condition="poisoned", role="dm", **body):
    return post(client, tb, "/initiative/effects", role, token=tid, condition=condition, **body)


def notes(client, tb, role="dm"):
    evs = client.get(f"{tb['base']}/events", headers=auth(tb["tokens"][role])).json()
    return [e["payload"]["text"] for e in evs if e["type"] == "note"]


# --- T3.14 condition durations --------------------------------------------------------------------------
def test_a_timed_condition_goes_on_and_comes_off(table, client, fight):
    g1 = fight["g1"]["id"]
    r = timed(client, table, g1, kind="start", anchor=fight["entry"][fight["pc"]["id"]], turns=1)
    assert r.status_code == 200, r.text
    assert "poisoned" in token(client, table, g1)["conditions"]
    ef, = r.json()["effects"]
    assert ef["text"] == "until the start of Aria's next turn"
    nxt(client, table, 2)                                  # Goblin 1, Goblin 2
    assert "poisoned" in token(client, table, g1)["conditions"]
    nxt(client, table)                                     # round 2, Aria starts
    assert "poisoned" not in token(client, table, g1)["conditions"]
    assert "Goblin 1 is no longer poisoned" in notes(client, table)


def test_n_rounds_default_to_the_current_combatant(table, client, fight):
    g2 = fight["g2"]["id"]
    ef, = timed(client, table, g2, "restrained", kind="end", turns=1).json()["effects"]
    assert ef["anchor"] == fight["entry"][fight["pc"]["id"]]      # Aria holds the turn
    nxt(client, table, 3)                                  # Aria's first end doesn't count
    assert "restrained" in token(client, table, g2)["conditions"]
    nxt(client, table)                                     # Aria's turn in round 2 ends
    assert "restrained" not in token(client, table, g2)["conditions"]


def test_a_pcs_condition_lives_on_the_sheet(table, client, fight):
    pc, cid = fight["pc"]["id"], table["cid"]
    timed(client, table, pc, "frightened", kind="end", anchor=fight["entry"][fight["g1"]["id"]], turns=1)
    sheet = client.get(f"/api/campaigns/{cid}/characters/{fight['char']['id']}", headers=auth(table["tokens"]["dm"])).json()
    assert "frightened" in sheet["sheet"]["conditions"]
    nxt(client, table, 2)                                  # Goblin 1's turn ends
    assert "frightened" not in token(client, table, pc)["conditions"]


def test_save_ends_rolls_for_a_monster_at_the_end_of_its_turn(table, client, fight, face):
    g1 = fight["g1"]["id"]
    timed(client, table, g1, "paralyzed", kind="save", ability="wis", dc=12)
    face(5)
    nxt(client, table, 2)                                  # Goblin 1's turn ends: d20(5)-1 fails
    v = view(client, table, "dm")
    assert "paralyzed" in token(client, table, g1)["conditions"]
    sv = v["saves"][-1]
    assert sv["label"] == "Goblin 1: paralyzed (save ends)" and sv["entries"][0]["success"] is False
    face(15)
    nxt(client, table, 3)                                  # round 2: Goblin 1's turn ends again
    assert "paralyzed" not in token(client, table, g1)["conditions"]
    assert view(client, table, "dm")["initiative"]["effects"] == []


def test_save_ends_prompts_the_player_and_their_roll_ends_it(table, client, fight, face):
    pc = fight["pc"]["id"]
    timed(client, table, pc, "stunned", kind="save", ability="con", dc=10)
    nxt(client, table)                                     # Aria's turn ends
    sv = view(client, table, "player")["saves"][-1]
    assert sv["entries"][0]["can_roll"] is True
    nxt(client, table, 3)                                  # a second end while the first is unrolled: one prompt
    assert len(view(client, table, "dm")["saves"]) == 1
    face(12)
    assert roll(client, table, sv["id"], pc).status_code == 200
    assert "stunned" not in token(client, table, pc)["conditions"]


def test_who_may_add_and_drop_timers(table, client, fight):
    g1 = fight["g1"]["id"]
    assert timed(client, table, g1, role="player", kind="start", turns=1).status_code == 403
    assert timed(client, table, g1, "sleepy", kind="start", turns=1).status_code == 422
    assert timed(client, table, g1, kind="later").status_code == 422
    assert timed(client, table, 99999, kind="start", turns=1).status_code == 404
    ef, = timed(client, table, g1, kind="start", turns=1).json()["effects"]
    r = client.delete(f"{table['base']}/initiative/effects/{ef['id']}", headers=auth(table["tokens"]["dm"]))
    assert r.status_code == 200 and r.json()["effects"] == []
    assert "poisoned" in token(client, table, g1)["conditions"]       # the condition stays


def test_a_condition_removed_by_hand_drops_its_timer(table, client, fight):
    g1 = fight["g1"]["id"]
    timed(client, table, g1, kind="start", anchor=fight["entry"][g1], turns=1)
    client.patch(f"{table['base']}/tokens/{g1}", json={"conditions": []}, headers=auth(table["tokens"]["dm"]))
    nxt(client, table)
    assert view(client, table, "dm")["initiative"]["effects"] == []
    assert not any("poisoned" in n for n in notes(client, table))


def test_removing_a_combatant_and_ending_combat_keep_the_condition(table, client, fight):
    g1, g2 = fight["g1"]["id"], fight["g2"]["id"]
    timed(client, table, g1, kind="start", anchor=fight["entry"][g2], turns=1)
    timed(client, table, g2, "blinded", kind="start", anchor=fight["entry"][g1], turns=3)
    post(client, table, "/initiative/remove", entry=fight["entry"][g2])
    effects = view(client, table, "dm")["initiative"]["effects"]
    assert [e["condition"] for e in effects] == ["blinded"]
    assert "poisoned" in token(client, table, g1)["conditions"]
    post(client, table, "/initiative/end")
    assert "blinded" in token(client, table, g2)["conditions"]
    assert any("timer" in n for n in notes(client, table))


def test_players_see_timers_on_tokens_they_see_without_the_dc(table, client, fight):
    g1 = fight["g1"]["id"]
    timed(client, table, g1, kind="save", ability="con", dc=14)
    hidden = add(client, table, kind="monster", monster="goblin", name="Lurker", hidden=True).json()
    post(client, table, "/initiative/add", tokens=[hidden["id"]], names=[])
    timed(client, table, hidden["id"], "prone", kind="start", turns=1)
    effects = view(client, table, "player")["initiative"]["effects"]
    assert [e["condition"] for e in effects] == ["poisoned"]
    assert "dc" not in effects[0] and "14" not in effects[0]["text"]


# --- T3.15 death saves ----------------------------------------------------------------------------------
def death(client, tb, tid, role="player"):
    return post(client, tb, f"/tokens/{tid}/death-save", role)


def state(client, tb, tid, role="dm"):
    return token(client, tb, tid, role)["death"]


def test_dropping_to_0_makes_a_pc_unconscious_and_dying(table, client, fight):
    pc = fight["pc"]["id"]
    assert hurt(client, table, pc, amount=30).status_code == 200
    t = token(client, table, pc)
    assert t["hp"] == 0 and "unconscious" in t["conditions"]
    assert t["death"] == {"success": 0, "failure": 0, "stable": False, "dead": False}


def test_massive_damage_kills_outright(table, client, fight):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28 + 28)                # 28 left over after 0 HP: the maximum
    assert state(client, table, pc)["dead"] is True


@pytest.mark.parametrize("faces, out", [
    ([10, 10, 10], {"success": 0, "failure": 0, "stable": True, "dead": False}),   # the count resets
    ([9, 2, 15], {"success": 1, "failure": 2, "stable": False, "dead": False}),
    ([1, 5], {"success": 0, "failure": 3, "stable": False, "dead": True}),
])
def test_death_saves_count_on_the_sheet(table, client, fight, face, faces, out):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    for f in faces:
        face(f)
        assert death(client, table, pc, "dm").status_code == 200
    assert state(client, table, pc) == out


def test_a_natural_20_brings_them_back(table, client, fight, face):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    face(4)
    death(client, table, pc, "dm")
    face(20)
    death(client, table, pc, "dm")
    t = token(client, table, pc)
    assert t["hp"] == 1 and "unconscious" not in t["conditions"]
    assert t["death"] == {"success": 0, "failure": 0, "stable": False, "dead": False}


def test_damage_at_0_hp_is_a_failure_and_a_crit_two(table, client, fight):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    hurt(client, table, pc, amount=3)
    assert state(client, table, pc)["failure"] == 1
    hurt(client, table, pc, amount=3, crit=True)
    assert state(client, table, pc)["dead"] is True


def test_damage_wakes_a_stable_pc_into_dying_again(table, client, fight, face):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    face(12)
    for _ in range(3):
        death(client, table, pc, "dm")
    hurt(client, table, pc, amount=2)
    assert state(client, table, pc) == {"success": 0, "failure": 1, "stable": False, "dead": False}


def test_healing_clears_the_count_and_only_gms_heal_the_dead(table, client, fight, face):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    face(3)
    death(client, table, pc, "dm")
    hurt(client, table, pc, amount=-5)
    t = token(client, table, pc)
    assert t["hp"] == 5 and "unconscious" not in t["conditions"] and t["death"]["failure"] == 0
    hurt(client, table, pc, amount=100)                    # massive: dead
    assert hurt(client, table, pc, "player", amount=-5).status_code == 409
    assert hurt(client, table, pc, amount=-5).status_code == 200
    assert state(client, table, pc)["dead"] is False


def test_players_roll_on_their_turn_once_a_round(table, client, fight, face):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    face(12)
    assert death(client, table, pc).status_code == 200     # Aria's turn
    assert view(client, table, "player")["initiative"]["entries"][0]["death_rolled"] is True
    assert death(client, table, pc).status_code == 409     # once a round
    nxt(client, table)
    assert death(client, table, pc).status_code == 409     # not her turn
    nxt(client, table, 2)
    assert death(client, table, pc).status_code == 200     # round 2
    assert death(client, table, pc, "spectator").status_code in (403, 404)
    assert death(client, table, fight["g1"]["id"], "dm").status_code == 422


def test_a_death_save_is_a_public_card(table, client, fight, face):
    pc = fight["pc"]["id"]
    hurt(client, table, pc, amount=28)
    face(1)
    death(client, table, pc)
    evs = client.get(f"{table['base']}/events", headers=auth(table["tokens"]["spectator"])).json()
    card = [e for e in evs if e["type"] == "roll" and (e["payload"].get("card") or {}).get("kind") == "death"]
    assert card and card[-1]["payload"]["card"]["result"] == "two failures"


def test_conscious_or_dead_pcs_dont_roll(table, client, fight):
    pc = fight["pc"]["id"]
    assert death(client, table, pc, "dm").status_code == 409
    hurt(client, table, pc, amount=100)
    assert death(client, table, pc, "dm").status_code == 409


# --- T3.16 concentration --------------------------------------------------------------------------------
def conc(client, tb, tid, spell, role="dm"):
    return post(client, tb, f"/tokens/{tid}/concentration", role, spell=spell)


def test_a_monster_concentrates_and_damage_checks_it(table, client, fight, face):
    g1 = fight["g1"]["id"]
    assert conc(client, table, g1, "Hold Person").status_code == 200
    assert token(client, table, g1)["concentration"] == "Hold Person"
    assert "concentration" not in token(client, table, g1, "player")     # players don't see a monster's spell
    face(10)
    hurt(client, table, g1, amount=3)                     # DC 10: d20(10)+0 holds
    assert token(client, table, g1)["concentration"] == "Hold Person"
    sv = view(client, table, "dm")["saves"][-1]
    assert (sv["ability"], sv["dc"], sv["label"]) == ("con", 10, "Goblin 1: concentration (Hold Person)")
    assert view(client, table, "player")["saves"] == []         # nothing of a monster's concentration (D4)
    face(9)
    hurt(client, table, g1, amount=2)
    assert token(client, table, g1)["concentration"] is None
    assert "Goblin 1 loses concentration on Hold Person" in notes(client, table)


def test_the_dc_is_half_the_damage_when_that_is_higher(table, client, fight, face):
    pc = fight["pc"]["id"]
    conc(client, table, pc, "Bless", "player")
    hurt(client, table, pc, amount=25)
    sv = view(client, table, "player")["saves"][-1]
    assert sv["dc"] == 12 and sv["entries"][0]["can_roll"] is True
    face(3)
    roll(client, table, sv["id"], pc)                      # 3 + 4 (CON save, proficient) fails
    assert token(client, table, pc)["concentration"] is None


def test_a_new_spell_replaces_the_old_with_a_note(table, client, fight):
    pc = fight["pc"]["id"]
    conc(client, table, pc, "Bless", "player")
    conc(client, table, pc, "Shield of Faith", "player")
    assert token(client, table, pc)["concentration"] == "Shield of Faith"
    assert "Aria stops concentrating on Bless" in notes(client, table, "player")


def test_incapacitation_and_0_hp_end_it_without_a_save(table, client, fight):
    g1, pc = fight["g1"]["id"], fight["pc"]["id"]
    conc(client, table, g1, "Hold Person")
    client.patch(f"{table['base']}/tokens/{g1}", json={"conditions": ["stunned"]}, headers=auth(table["tokens"]["dm"]))
    assert token(client, table, g1)["concentration"] is None
    conc(client, table, pc, "Bless", "player")
    n = len(view(client, table, "dm")["saves"])
    hurt(client, table, pc, amount=40)
    assert token(client, table, pc)["concentration"] is None
    assert len(view(client, table, "dm")["saves"]) == n    # no check when it ends outright


def test_who_may_set_concentration(table, client, fight):
    assert conc(client, table, fight["g1"]["id"], "Bane", "player").status_code == 403
    assert conc(client, table, fight["pc"]["id"], "x" * 81, "player").status_code == 422
    assert conc(client, table, fight["pc"]["id"], "Bless", "spectator").status_code in (403, 404)
    assert conc(client, table, fight["pc"]["id"], None, "player").status_code == 200


# --- review D1-D9 -----------------------------------------------------------------------------------------
def test_a_pc_sheet_that_no_longer_validates_doesnt_break_the_table(table, client, fight, app):
    """Review D1."""
    from dmsuite.storage.models import Character
    timed(client, table, fight["pc"]["id"], "frightened", kind="end", turns=3)

    def brk(s):
        ch = s.get(Character, fight["char"]["id"])
        ch.sheet = {**ch.sheet, "classes": "oops"}
    app.state.db.write_sync(brk)
    assert client.get(f"{table['base']}/table", headers=auth(table["tokens"]["dm"])).status_code == 200
    assert client.get(f"{table['base']}/table", headers=auth(table["tokens"]["player"])).status_code == 200
    assert post(client, table, "/initiative/next").status_code == 200


def test_deleting_a_scene_mid_combat_still_starts_the_next_turn(table, client, fight, campaigns_root):
    """Review D2: the current combatant's scene goes, and the next one's turn start still counts."""
    from tests.dmsuite.test_scenes import png
    (campaigns_root / "vale" / "maps" / "b.png").write_bytes(png(200, 160))
    dm = auth(table["tokens"]["dm"])
    b = client.post(f"{table['base']}/scenes", json={"source": "maps/b.png", "grid": 20}, headers=dm).json()["id"]
    g3 = add(client, table, kind="monster", monster="goblin", name="G3", scene=b).json()
    tr = post(client, table, "/initiative/add", tokens=[g3["id"]], names=[]).json()
    e3 = next(e["id"] for e in tr["entries"] if e["token"] == g3["id"])
    post(client, table, "/initiative/set", entry=e3, init=18)
    g1, pc = fight["g1"]["id"], fight["pc"]["id"]
    timed(client, table, pc, "frightened", kind="start", anchor=fight["entry"][g1], turns=1)
    timed(client, table, g1, "prone", kind="end", anchor=e3, turns=2)
    nxt(client, table)                                     # G3 (18) holds the turn
    assert client.delete(f"{table['base']}/scenes/{b}", headers=dm).status_code == 200
    v = view(client, table, "dm")["initiative"]
    assert v["current"] == fight["entry"][g1]
    assert "frightened" not in token(client, table, pc)["conditions"]
    assert any("prone" in n and "dropped" in n for n in notes(client, table))


def test_a_condition_put_back_by_hand_doesnt_revive_its_old_timer(table, client, fight):
    """Review D3."""
    g1, dm = fight["g1"]["id"], auth(table["tokens"]["dm"])
    timed(client, table, g1, kind="start", anchor=fight["entry"][g1], turns=1)
    client.patch(f"{table['base']}/tokens/{g1}", json={"conditions": []}, headers=dm)
    client.patch(f"{table['base']}/tokens/{g1}", json={"conditions": ["poisoned"]}, headers=dm)
    assert view(client, table, "dm")["initiative"]["effects"] == []
    nxt(client, table)                                     # Goblin 1's turn starts
    assert "poisoned" in token(client, table, g1)["conditions"]


def test_a_sheet_edit_that_lifts_a_condition_drops_its_timer(table, client, fight):
    pc, cid = fight["pc"]["id"], table["cid"]
    timed(client, table, pc, "frightened", kind="end", turns=3)
    url = f"/api/campaigns/{cid}/characters/{fight['char']['id']}"
    ch = client.get(url, headers=auth(table["tokens"]["player"])).json()
    r = client.put(url, json={"version": ch["version"], "sheet": {**ch["sheet"], "conditions": []}},
                   headers=auth(table["tokens"]["player"]))
    assert r.status_code == 200, r.text
    assert view(client, table, "dm")["initiative"]["effects"] == []


def test_an_unrolled_check_outlasts_older_finished_saves(table, client, fight):
    """Review D8: KEEP_SAVES drops finished saves before a pending concentration check."""
    from dmsuite.server.routes import table as TB
    pc = fight["pc"]["id"]
    conc(client, table, pc, "Bless", "player")
    hurt(client, table, pc, amount=2)                      # Aria's check waits for her roll
    for _ in range(TB.KEEP_SAVES):
        post(client, table, "/saves", ability="dex", dc=10, label="trap", tokens=[fight["g1"]["id"]])
    labels = [sv["label"] for sv in view(client, table, "dm")["saves"]]
    assert len(labels) == TB.KEEP_SAVES and "Aria: concentration (Bless)" in labels


def test_hp_above_0_on_the_sheet_clears_the_death_count(table, client, fight, face):
    """Review D9."""
    pc, cid = fight["pc"]["id"], table["cid"]
    hurt(client, table, pc, amount=28)
    face(3)
    death(client, table, pc, "dm")
    url = f"/api/campaigns/{cid}/characters/{fight['char']['id']}"
    ch = client.get(url, headers=auth(table["tokens"]["dm"])).json()
    sheet = {**ch["sheet"], "hp": {"current": 5, "temp": 0}}
    assert client.put(url, json={"version": ch["version"], "sheet": sheet}, headers=auth(table["tokens"]["dm"])).status_code == 200
    assert state(client, table, pc)["failure"] == 0
