"""T0.11: the Phase 0 exit scenario in real browsers.

A DM and two players use the app from three browser contexts: the DM sets up the server, opens the
demo campaign and makes invite links; the players sign up through them; everyone chats and rolls; the
DM rolls in secret; the server restarts; everyone reconnects to the same history.

Collected only when named on the command line (it doesn't match test_*.py), so the normal pytest run
stays fast. `python -m dmsuite check` runs it. Playwright is required: a missing install fails here.
"""
import json
import re
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import expect, sync_playwright

SOFTWARE = Path(__file__).resolve().parents[3]
DEMO_ROOT = SOFTWARE / "dmsuite" / "demo_campaigns"
STATIC = SOFTWARE / "dmsuite" / "server" / "static" / "index.html"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, data_dir: Path, port: int, campaigns: Path):
        self.data_dir, self.port, self.proc, self.campaigns = data_dir, port, None, campaigns

    def start(self):
        env = dict(os.environ, DMSUITE_DATA_DIR=str(self.data_dir), DMSUITE_CAMPAIGN_ROOTS=json.dumps([str(self.campaigns)]),
                   DMSUITE_PORT=str(self.port), DMSUITE_BCRYPT_ROUNDS="4")
        self.proc = subprocess.Popen([sys.executable, "-m", "dmsuite", "serve"], cwd=SOFTWARE, env=env)
        # a deadline in time, not tries: refused connections return at once, so 100 tries could be 10 s, less
        # than a busy machine needs to load the compendium. A server that exits says so straight away.
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"server exited with code {self.proc.returncode}")
            try:
                if httpx.get(f"{self.url}/api/health", timeout=0.5).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("server didn't start in 45 s")

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=10)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"


@pytest.fixture
def server(tmp_path):
    assert STATIC.is_file(), "build the frontend first: cd software/dmsuite/web && npm run build"
    # a copy of the demo campaign outside the repo, so the DM can save encounters into it
    import shutil
    campaigns = tmp_path / "campaigns"
    shutil.copytree(DEMO_ROOT / "lantern_road", campaigns / "lantern_road")
    # the demo map, rendered as mapgen would for the owner (a draft, to keep the run short)
    from mapgen.export import render_recipe
    recipe = campaigns / "lantern_road" / "maps" / "ruined_cottages.map.yaml"
    render_recipe(recipe, recipe.parent / "mapgen", draft=True)
    # the Phase 3 demo dungeon (T3.18)
    cellar = campaigns / "lantern_road" / "maps" / "old_cellar.map.yaml"
    render_recipe(cellar, cellar.parent / "mapgen", draft=True)
    # a handout with a picture, for T2.13 (a plain image made here, so the demo book stays text only)
    from PIL import Image
    book = campaigns / "lantern_road" / "book"
    Image.new("RGB", (120, 80), (200, 180, 140)).save(book / "notice.png")
    (book / "notice.md").write_text("---\nkind: handout\nimage: notice.png\n---\n# A Posted Notice\n\nNailed to the inn door.\n\n:::secret\nThe nails are silver.\n:::\n", encoding="utf-8", newline="\n")
    # a bare 12x8 map at 70 px a square, for drawing walls on in the editor (T3.9)
    Image.new("RGB", (840, 560), (70, 70, 80)).save(campaigns / "lantern_road" / "maps" / "vault.png")
    # a 40-second quiet tone for the audio flow (T5.6), made here so the demo folder stays text only
    import math as _m, struct, wave
    (campaigns / "lantern_road" / "audio").mkdir()
    with wave.open(str(campaigns / "lantern_road" / "audio" / "night_wind.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", int(800 * _m.sin(i / 8000 * 2 * _m.pi * 220))) for i in range(8000 * 40)))
    srv = Server(tmp_path / "data", free_port(), campaigns)
    srv.start()
    yield srv
    if srv.proc.poll() is None:
        srv.stop()


def log_texts(page) -> list[str]:
    return [t.strip() for t in page.get_by_test_id("log-line").all_inner_texts()]


def test_dm_and_two_players_play_and_survive_a_restart(server):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)       # the DM opens the demo; two players join

        p1.get_by_test_id("chat-input").fill("Hello from Aria")
        p1.get_by_test_id("chat-send").click()
        p2.get_by_test_id("dice-input").fill("d20adv+3")
        p2.get_by_test_id("dice-roll").click()
        dm.get_by_test_id("dice-input").fill("1d100")
        dm.locator("label", has_text="secret").locator("input").check()
        dm.get_by_test_id("dice-roll").click()

        expect(dm.get_by_test_id("log-line")).to_have_count(3)
        expect(p1.get_by_test_id("log-line")).to_have_count(2)       # the secret roll never reaches players

        # Phase 1 (T1.4): the DM finds a goblin in the compendium and rolls its scimitar attack in the open
        dm.locator("label", has_text="secret").locator("input").uncheck()
        dm.get_by_test_id("tab-compendium").click()
        dm.get_by_test_id("comp-search").fill("goblin")
        expect(dm.get_by_test_id("comp-hit").first).to_contain_text("Goblin")
        dm.get_by_test_id("comp-hit").first.click()
        expect(dm.get_by_test_id("statblock")).to_contain_text("Nimble Escape")
        dm.get_by_test_id("attack-Scimitar").click()
        expect(dm.get_by_test_id("log-line")).to_have_count(4)
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-line")).to_have_count(3)
            expect(pg.get_by_test_id("log-line").last).to_contain_text("Scimitar attack")
            expect(pg.get_by_test_id("roll-card").last).to_contain_text("attack")   # T2.11: a roll card
        expect(dm.get_by_test_id("last-roll")).to_contain_text("Scimitar attack")    # the DM stays on the card
        dm.get_by_test_id("comp-search").fill("fireball")
        expect(dm.get_by_test_id("comp-hit").first).to_contain_text("Fireball")
        dm.get_by_test_id("comp-hit").first.click()
        expect(dm.get_by_test_id("spell-dmg-3")).to_have_text("3: 8d6")
        dm.get_by_test_id("tab-table").click()

        # Phase 1 (T1.7): a player makes a fighter, sees the server's numbers, and rolls Athletics
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-new").click()
        p1.get_by_test_id("nc-name").fill("Aria")
        expect(p1.get_by_test_id("nc-class").locator("option[value='fighter']")).to_have_count(1)
        p1.get_by_test_id("nc-class").select_option("fighter")
        p1.get_by_test_id("nc-method").select_option("own")
        for a, v in (("str", "16"), ("dex", "14"), ("con", "14")):
            p1.get_by_test_id(f"nc-{a}").fill(v)
        p1.get_by_test_id("nc-armor").select_option("chain-mail")
        p1.get_by_test_id("nc-shield").check()
        p1.get_by_test_id("nc-skill-athletics").check()
        p1.get_by_test_id("nc-create").click()
        expect(p1.get_by_test_id("sheet-ac")).to_contain_text("18")
        p1.get_by_test_id("skill-athletics").click()
        expect(p2.get_by_test_id("log-line").last).to_contain_text("Aria: athletics")
        p1.get_by_test_id("lvl-start").click()                       # T1.8: fighter 1 -> 2 adds Action Surge
        expect(p1.get_by_test_id("sheet")).to_contain_text("Action Surge")
        p1.get_by_test_id("lvl-apply").click()
        expect(p1.get_by_test_id("sheet")).to_contain_text("Fighter 2")
        p1.get_by_test_id("tab-table").click()

        # Phase 1 (T1.11): the DM reveals an NPC from the book; a player sees it without its secret,
        # then with it once the DM reveals that too
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="Mira Holloway").click()
        expect(dm.get_by_test_id("codex-entry")).to_contain_text("owed money")      # the DM sees every secret
        dm.get_by_test_id("codex-toggle").click()
        p2.get_by_test_id("tab-codex").click()
        expect(p2.get_by_test_id("codex-row")).to_have_count(1)
        p2.get_by_test_id("codex-row").first.click()
        expect(p2.get_by_test_id("codex-entry")).to_contain_text("Brisk, kind")
        expect(p2.get_by_test_id("codex-entry")).not_to_contain_text("owed money")
        dm.locator("[data-testid^='codex-secret-']").first.click()
        expect(p2.get_by_test_id("codex-entry")).to_contain_text("owed money")
        # T1.12: the DM's quest view lists the book's quest; a day passes and the table hears of it
        dm.get_by_test_id("codex-view-quests").click()
        expect(dm.get_by_test_id("quest")).to_contain_text("The Missing Wagon")
        start = dm.get_by_test_id("today").inner_text()
        dm.get_by_test_id("day-plus").click()
        expect(dm.get_by_test_id("today")).not_to_have_text(start)
        expect(p2.get_by_test_id("log-line").last).to_contain_text("time passes")

        # Phase 1 exit (T1.14): the DM builds an encounter that links to the book's entries and sees its
        # difficulty against the party (Aria, now a level-2 fighter)
        dm.get_by_test_id("tab-encounters").click()
        dm.get_by_test_id("enc-name").fill("Wagon Ambush")
        dm.get_by_test_id("enc-search").fill("goblin")
        dm.get_by_test_id("enc-hit").filter(has_text="Goblin").first.click()
        dm.get_by_test_id("enc-count-goblin").fill("6")
        dm.get_by_test_id("enc-links").select_option(["missing_wagon", "crossroads_inn"])
        dm.get_by_test_id("enc-save").click()
        expect(dm.get_by_test_id("enc-result")).to_contain_text("300 XP")
        expect(dm.get_by_test_id("enc-result")).to_contain_text("beyond high")
        expect(dm.get_by_test_id("enc-row")).to_have_count(2)      # beside the demo's own (T4.3)
        expect(dm.get_by_test_id("enc-row").filter(has_text="Wagon Ambush")).to_have_count(1)
        assert not p2.get_by_test_id("tab-encounters").is_visible()      # players have no encounters tab
        for pg in (dm, p2):
            pg.get_by_test_id("tab-table").click()
        before = {name: log_texts(pg) for name, pg in (("dm", dm), ("p1", p1), ("p2", p2))}
        assert any("Hello from Aria" in t for t in before["p2"])
        assert not any("1d100" in t for t in before["p1"] + before["p2"])

        # the server restarts on the same database; every page reconnects by itself
        server.stop()
        expect(p1.get_by_test_id("status")).not_to_have_text("open")
        expect(p1.get_by_test_id("conn-lost")).to_be_visible()             # T6.3: the loss is said plainly
        server.start()
        for pg in (dm, p1, p2):
            expect(pg.get_by_test_id("status")).to_have_text("open", timeout=15000)
            expect(pg.get_by_test_id("conn-lost")).to_have_count(0)

        dm.get_by_test_id("chat-input").fill("We're back")
        dm.get_by_test_id("chat-send").click()
        for name, pg in (("dm", dm), ("p1", p1), ("p2", p2)):
            expect(pg.get_by_test_id("log-line")).to_have_count(len(before[name]) + 1)
            assert log_texts(pg)[:-1] == before[name]                 # history intact, nothing doubled

        # a fresh page load replays the same history from the database
        p2.reload()
        expect(p2.get_by_test_id("log-line")).to_have_count(8)          # two reveal notices and a day passing

        # T2.4: the DM imports the rendered demo map and shows it; both players see it, a spectator-free table
        expect(p1.get_by_test_id("no-scene")).to_be_visible()
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)
        dm.get_by_test_id("scene-activate").click()
        expect(dm.get_by_test_id("active-scene")).to_have_text("ruined_cottages")
        for pg in (p1, p2):
            expect(pg.get_by_test_id("map-image")).to_be_attached()
            expect(pg.get_by_test_id("scene-name")).to_have_text("ruined_cottages")
            expect(pg.get_by_test_id("log-line").last).to_contain_text("new scene")
        size = p1.evaluate("""() => { const i = document.querySelector('[data-testid=map-image]');
                                     return [i.getAttribute('width'), i.getAttribute('height')]; }""")
        assert size == ["700", "490"], size                              # 100 x 70 ft; a draft renders at 35 px a square

        # T2.5-T2.8: tokens. The DM adds Aria's token, a goblin, and a hidden goblin
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        goblin = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        goblin.click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("add-hidden").check()
        goblin.click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        expect(p1.get_by_test_id("token")).to_have_count(2)              # the hidden goblin never reaches players
        assert p1.locator("[data-testid=token][data-name='Goblin 2']").count() == 0

        # Aria's player drags her token two squares east; the DM sees it move
        aria_dm = dm.locator("[data-testid=token][data-name='Aria']")
        before_move = aria_dm.get_attribute("transform")
        img = p1.get_by_test_id("map-image").bounding_box()
        square = img["width"] / 20
        box = p1.locator("[data-testid=token][data-name='Aria']").bounding_box()
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        p1.mouse.move(cx, cy)
        p1.mouse.down()
        p1.mouse.move(cx + square, cy, steps=4)
        p1.mouse.move(cx + 2 * square, cy, steps=4)
        expect(p1.get_by_test_id("drag-feet")).to_have_text("10 ft")
        p1.mouse.up()
        expect(aria_dm).not_to_have_attribute("transform", before_move)

        # the DM hurts the visible goblin; players see a health word, never its numbers
        dm.locator("[data-testid=token][data-name='Goblin']").click()
        dm.get_by_test_id("tp-amount").fill("4")
        dm.get_by_test_id("tp-damage").click()
        expect(dm.get_by_test_id("tp-hp")).to_contain_text("3")
        p1.locator("[data-testid=token][data-name='Goblin']").click()
        expect(p1.get_by_test_id("tp-health")).to_have_text("Looks bloodied")
        expect(p1.get_by_test_id("tp-hp")).to_have_count(0)

        # a ping reaches the DM; then the DM reveals the hidden goblin
        p1.get_by_test_id("tool-ping").click()
        p1.mouse.click(img["x"] + 5 * square, img["y"] + 5 * square)
        expect(dm.get_by_test_id("ping")).to_have_count(1)
        expect(dm.get_by_test_id("ping")).to_have_count(0)                # and fades (it once stayed forever)
        dm.locator("[data-testid=token][data-name='Goblin 2']").click()
        dm.get_by_test_id("tp-hide").click()
        expect(p1.get_by_test_id("token")).to_have_count(3)
        expect(p1.get_by_test_id("log")).not_to_contain_text("user ")   # everyone shows by name
        # T2.9-T2.10: initiative. The DM adds everyone and rolls for the goblins; Aria's player rolls for her
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(3)
        dm.get_by_test_id("init-roll-monsters").click()
        aria_entry = p1.get_by_test_id("init-entry").filter(has_text="Aria")
        aria_entry.get_by_test_id("init-roll").click()
        expect(aria_entry.get_by_test_id("init-roll")).to_have_count(0)
        expect(p1.get_by_test_id("roll-card").last).to_contain_text("Aria: initiative")
        dm.get_by_test_id("init-start").click()
        expect(p1.get_by_test_id("log-turn").last).to_contain_text("round 1")
        expect(dm.get_by_test_id("turn-ring")).to_have_count(1)
        for _ in range(3):                                         # the DM runs the goblins until Aria is up
            # judged from the log line, which has arrived; the tracker reloads a moment later
            if "Aria's turn" in p1.get_by_test_id("log-turn").last.inner_text():
                break
            next_turn(dm, p1)
        expect(p1.get_by_test_id("log-turn").last).to_contain_text("Aria's turn")
        expect(p1.get_by_test_id("init-next")).to_have_count(1)
        n = p1.get_by_test_id("log-turn").count()
        p1.get_by_test_id("init-next").click()                    # "End my turn"
        expect(p1.get_by_test_id("log-turn")).to_have_count(n + 1)
        expect(p1.get_by_test_id("init-next")).to_have_count(0)

        # T2.12: fog. With nothing revealed a player sees only the party; the DM drags a reveal over the map
        dm.get_by_test_id("tool-fog").click()
        dm.get_by_test_id("fog-on").check()
        expect(p1.get_by_test_id("token")).to_have_count(1)
        expect(p1.get_by_test_id("fog")).to_have_count(1)
        expect(dm.get_by_test_id("fog")).to_have_count(1)        # the DM's own map reloads too (review F1)
        if os.environ.get("DMSUITE_SHOTS"):
            dm.get_by_test_id("tab-table").click()     # already there; keeps the shot steady
            p1.screenshot(path=f"{os.environ['DMSUITE_SHOTS']}/fog_player.png", full_page=True)
        dm_img = dm.get_by_test_id("map-image").bounding_box()
        dm.mouse.move(dm_img["x"] + 2, dm_img["y"] + 2)
        dm.mouse.down()
        dm.mouse.move(dm_img["x"] + dm_img["width"] - 2, dm_img["y"] + dm_img["height"] - 2, steps=5)
        dm.mouse.up()
        expect(p1.get_by_test_id("token")).to_have_count(3)
        if os.environ.get("DMSUITE_SHOTS"):
            dm.screenshot(path=f"{os.environ['DMSUITE_SHOTS']}/fog_dm.png", full_page=True)

        # T2.13: the DM reveals a handout and shows it; it opens for the players
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="A Posted Notice").click()
        dm.get_by_test_id("codex-toggle").click()
        dm.get_by_test_id("codex-show").click()
        expect(p1.get_by_test_id("handout-modal")).to_contain_text("A Posted Notice")
        expect(p2.get_by_test_id("handout-modal")).to_be_visible()
        expect(dm.get_by_test_id("handout-modal")).to_have_count(0)        # not for the one who showed it
        p1.get_by_test_id("handout-close").click()
        expect(p1.get_by_test_id("handout-modal")).to_have_count(0)
        if os.environ.get("DMSUITE_SHOTS"):                       # for a person to look at the table
            dm.screenshot(path=f"{os.environ['DMSUITE_SHOTS']}/dm.png", full_page=True)
            p1.screenshot(path=f"{os.environ['DMSUITE_SHOTS']}/player.png", full_page=True)
        browser.close()


# --- Phase 2 exit (T2.14) ------------------------------------------------------------------------------
def open_table(browser, server):
    """A DM opens the demo campaign and two players join through invites."""
    dm, p1, p2 = (browser.new_context().new_page() for _ in range(3))
    dm.goto(server.url)
    dm.get_by_test_id("username").fill("dungeonmaster")
    dm.get_by_test_id("password").fill("correct horse")
    dm.get_by_test_id("submit").click()
    dm.get_by_test_id("add-lantern-road-demo").click()
    expect(dm.get_by_test_id("status")).to_have_text("open")
    links = []
    open_screen(dm)
    for _ in range(2):
        dm.get_by_test_id("invite-make").click()
        field = dm.get_by_test_id("invite-url")
        expect(field).to_have_value(re.compile("/#/invite/"))
        if links:
            expect(field).not_to_have_value(links[-1])
        links.append(field.input_value())
    close_screen(dm)
    for page, name, link in ((p1, "aria", links[0]), (p2, "bram", links[1])):
        page.goto(link)
        page.get_by_test_id("username").fill(name)
        page.get_by_test_id("password").fill("hunter2hunter2")
        page.get_by_test_id("submit").click()
        page.get_by_test_id("campaign-link").click()
        expect(page.get_by_test_id("status")).to_have_text("open")
    return dm, p1, p2


def make_fighter(page, name, race="human"):
    page.get_by_test_id("tab-characters").click()
    page.get_by_test_id("char-new").click()
    page.get_by_test_id("nc-name").fill(name)
    page.get_by_test_id("nc-race").select_option(race)
    page.get_by_test_id("nc-class").select_option("fighter")
    page.get_by_test_id("nc-method").select_option("own")
    for a, v in (("str", "16"), ("dex", "14"), ("con", "14")):
        page.get_by_test_id(f"nc-{a}").fill(v)
    page.get_by_test_id("nc-armor").select_option("chain-mail")
    page.get_by_test_id("nc-weapon-longsword").check()
    page.get_by_test_id("nc-create").click()
    expect(page.get_by_test_id("sheet-ac")).to_contain_text("16")
    page.get_by_test_id("tab-table").click()


def token(page, name):
    return page.locator(f"[data-testid=token][data-name='{name}']")


def centres(dm):
    """Every token's centre in map units, from the DM's view (which includes hidden ones)."""
    out = {}
    for name, tf in dm.eval_on_selector_all("[data-testid=token]",
                                            "els => els.map(e => [e.dataset.name, e.getAttribute('transform')])"):
        x, y = re.match(r"translate\(([-\d.]+) ([-\d.]+)\)", tf).groups()
        out[name] = (float(x), float(y))
    return out


def step(page, dm, name):
    """Drag a token one square to a free neighbour, judged on the DM's map, so it never ends on a token the
    player can't see (and no click later lands on two stacked tokens)."""
    grid = float(dm.get_by_test_id("map-image").get_attribute("width")) / 20
    at = centres(dm)
    me = at.pop(name)
    for dx, dy in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)):
        dest = (me[0] + dx * grid, me[1] + dy * grid)
        if all(abs(dest[0] - x) > grid / 2 or abs(dest[1] - y) > grid / 2 for x, y in at.values()):
            break
    page.get_by_test_id("map-image").scroll_into_view_if_needed()   # the attack buttons below may have scrolled it
    img = page.get_by_test_id("map-image").bounding_box()
    square = img["width"] / 20
    box = token(page, name).bounding_box()
    cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(cx, cy)
    page.mouse.down()
    page.mouse.move(cx + dx * square / 2, cy + dy * square / 2, steps=3)
    page.mouse.move(cx + dx * square, cy + dy * square, steps=3)
    page.mouse.up()
    expect(token(dm, name)).not_to_have_attribute("transform", f"translate({me[0]:g} {me[1]:g})")


def players_never_see_the_hidden_goblin(*pages):
    for pg in pages:
        expect(pg.get_by_test_id("token")).to_have_count(3)
        expect(pg.locator("body")).not_to_contain_text("Goblin 2")
        expect(pg.locator("body")).not_to_contain_text(re.compile(r"HP \d+ / 7"))   # a goblin's HP, anywhere


def attack(pg, dm, who, target):
    """A player attacks from their token with a card, then rolls damage; the DM applies the rolled damage.
    Returns the damage."""
    token(pg, who).click()
    pg.get_by_test_id("qa-target").select_option(target)
    pg.get_by_test_id("qa-atk-longsword").click()
    expect(pg.get_by_test_id("roll-card").last).to_contain_text(f"{who}: Longsword attack vs {target}")
    # the server judges it against the goblin's AC (T3.10): players see hit or miss, the DM also the AC
    expect(pg.get_by_test_id("roll-card").last.get_by_test_id("card-verdict")).to_have_text(re.compile(r"^(hit|miss)$"))
    expect(pg.get_by_test_id("roll-card").last.get_by_test_id("card-ac")).to_have_count(0)
    expect(dm.get_by_test_id("roll-card").filter(has_text=f"{who}: Longsword attack").last
           .get_by_test_id("card-ac")).to_have_text("AC 15")
    pg.get_by_test_id("qa-dmg-longsword").click()
    card = pg.get_by_test_id("roll-card").last
    expect(card).to_contain_text(f"{who}: Longsword damage vs {target}")
    dmg = int(card.locator("strong").inner_text())
    expect(card).to_contain_text("slashing")
    expect(card.get_by_test_id("card-apply")).to_have_count(0)        # a player can't apply it to a goblin
    # the DM applies the card from the log (T3.11); a goblin has no defence against slashing
    dcard = dm.get_by_test_id("roll-card").filter(has_text=f"{who}: Longsword damage vs {target}").last
    dcard.get_by_test_id("card-apply").click()
    expect(dcard.get_by_test_id("card-applied")).to_have_text(f"applied {dmg}")
    token(dm, target).click()                                         # the DM's panel shows its HP
    return dmg


def test_phase2_exit_two_rounds_of_combat(server):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_fighter(p2, "Kell")
        players = {"Aria": p1, "Kell": p2}

        # the DM imports and shows the demo map, then adds both PCs, a goblin and a hidden goblin
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("map-image")).to_be_attached()
        for name in players:
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        goblin = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        goblin.click()
        dm.get_by_test_id("add-hidden").check()
        goblin.click()
        dm.get_by_test_id("add-hidden").uncheck()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        assert len(set(centres(dm).values())) == 4       # quick adds each get their own square
        players_never_see_the_hidden_goblin(p1, p2)

        # initiative: the DM adds everyone and rolls for the goblins; each player rolls for their own PC
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(4)
        dm.get_by_test_id("init-roll-monsters").click()
        for name, pg in players.items():
            pg.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-roll").click()
        expect(dm.get_by_test_id("init-roll")).to_have_count(0)
        for pg in (p1, p2):
            expect(pg.get_by_test_id("init-entry")).to_have_count(3)        # not the hidden goblin
        dm.get_by_test_id("init-start").click()

        # two full rounds: each PC moves, attacks the goblin with a card and rolls damage, which the DM
        # applies; a visible goblin's turn hurts a PC; the hidden goblin's turn passes unseen by players
        hits, dealt, goblin_turns = 0, 0, 0
        turns = dm.get_by_test_id("log-turn")
        # T6.30: a fallen monster leaves the initiative after the turn it fell in (approved behaviour change, see LOG)
        # The goblin takes a turn each round while it stands; when it falls on a PC's turn it leaves the order at
        # the next turn change. Read the round before that change, so the count can't race the tracker (review N7).
        order = [e.strip() for e in dm.locator("[data-testid=init-entry] .grow").all_inner_texts()]
        fell_in = None
        for _ in range(12):
            expect(dm.get_by_test_id("init-round")).to_have_text(re.compile(r"round \d"))
            if dm.get_by_test_id("init-round").inner_text() == "round 3":
                break
            n = turns.count()
            now = dm.locator("[data-testid=init-entry].now .grow").inner_text().strip()
            if now in players:
                pg = players[now]
                expect(pg.get_by_test_id("init-next")).to_have_count(1)      # "End my turn"
                step(pg, dm, now)
                if hits == 0:                          # a reload must not rebuild the attack buttons (review X1)
                    token(pg, now).click()
                    panel = pg.get_by_test_id("quick-attacks").element_handle()
                hits += 1
                standing = dealt < 7
                dealt += attack(pg, dm, now, "Goblin")
                expect(dm.get_by_test_id("tp-hp")).to_contain_text(f"HP {max(0, 7 - dealt)} ")
                if hits == 1:
                    assert panel.evaluate("e => e.isConnected")
                fell = standing and dealt >= 7
                rnd_now = int(dm.get_by_test_id("init-round").inner_text().split()[-1])     # before Next
                pg.get_by_test_id("init-next").click()
                if fell:
                    fell_in = (rnd_now, now)
                    expect(dm.get_by_test_id("log-note").filter(has_text="Goblin leaves the initiative")).to_have_count(1)
                    expect(dm.get_by_test_id("init-entry")).to_have_count(3)
            else:
                if now == "Goblin":                                    # it hits Aria for 2
                    assert dealt < 7                      # it acts only while it stands
                    goblin_turns += 1
                    token(dm, "Aria").click()
                    dm.get_by_test_id("tp-amount").fill("2")
                    dm.get_by_test_id("tp-damage").click()
                dm.get_by_test_id("init-next").click()
            expect(turns).to_have_count(n + 1)
            players_never_see_the_hidden_goblin(p1, p2)
            token(p1, "Goblin").click()                               # a health word, never a number
            expect(p1.get_by_test_id("tp-health")).to_be_visible()
            expect(p1.get_by_test_id("tp-hp")).to_have_count(0)
        expect(dm.get_by_test_id("init-round")).to_have_text("round 3")
        assert hits == 4
        token(p1, "Goblin").click()
        expect(p1.get_by_test_id("tp-health")).to_have_text("Looks down")
        token(p1, "Aria").click()
        assert fell_in is not None
        rnd, feller = fell_in
        assert goblin_turns == rnd - 1 + (order.index("Goblin") < order.index(feller))
        expect(dm.get_by_test_id("log-note").filter(has_text="Goblin leaves the initiative")).to_have_count(1)
        expect(p1.get_by_test_id("tp-hp")).to_contain_text(f"HP {12 - 2 * goblin_turns} / 12")   # from her sheet

        # the DM reveals the hidden goblin, the party brings it down, and combat ends
        token(dm, "Goblin 2").click()
        dm.get_by_test_id("tp-hide").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("token")).to_have_count(4)
            expect(pg.get_by_test_id("init-entry")).to_have_count(3)    # T6.30: a fallen monster leaves the initiative after the turn it fell in (approved behaviour change, see LOG)
        dealt2 = 0
        for _ in range(10):                                            # Kell's longsword brings it down
            dealt2 += attack(p2, dm, "Kell", "Goblin 2")
            if dealt2 >= 7:
                break
        expect(dm.get_by_test_id("tp-hp")).to_contain_text("HP 0 ")
        token(p2, "Goblin 2").click()
        expect(p2.get_by_test_id("tp-health")).to_have_text("Looks down")
        expect(p2.get_by_test_id("tp-hp")).to_have_count(0)
        dm.get_by_test_id("init-end").click()
        dm.get_by_test_id("confirm-ok").click()                       # the in-app confirm (T6.12)
        for pg in (p1, p2):
            expect(pg.get_by_test_id("init-entry")).to_have_count(0)
        if os.environ.get("DMSUITE_SHOTS"):
            p1.screenshot(path=f"{os.environ['DMSUITE_SHOTS']}/exit_player.png", full_page=True)
        browser.close()


# --- Phase 3: vision in the browser (T3.7-T3.9) -------------------------------------------------------
def call(page, method, path, body=None):
    """The REST API with the page's own login, for setting positions exactly."""
    return page.evaluate("""async ([m, p, b]) => {
        const r = await fetch(p, {method: m, body: b === null ? undefined : JSON.stringify(b),
            headers: {"Authorization": "Bearer " + localStorage.getItem("dmsuite.token"), "Content-Type": "application/json"}});
        return [r.status, await r.json()]; }""", [method, path, body])


def next_turn(dm, log=None):
    """The DM presses Next and waits for the turn to pass, in the log and in the DM's tracker. The log line
    comes first and the tracker reloads after it; Next names the turn the DM sees, and the server ignores one
    that has already passed (a double click), so pressing again too soon does nothing."""
    log = log or dm
    n = log.get_by_test_id("log-turn").count()
    now = dm.locator("[data-testid=init-entry][aria-current=true]")
    expect(now).to_have_count(1)
    was = now.inner_text()
    dm.get_by_test_id("init-next").click()
    expect(log.get_by_test_id("log-turn")).to_have_count(n + 1)
    expect(now).not_to_have_text(was, use_inner_text=True)
    expect(now).to_have_count(1)


def click_square(page, x, y, cols=12, rows=8):
    """Click a point on the map, given in squares (12 by 8 on the vault)."""
    page.get_by_test_id("map-image").scroll_into_view_if_needed()
    box = page.get_by_test_id("map-image").bounding_box()
    sq = box["width"] / cols
    # a hair inside the map's edge, so the click lands on it; corners snap to the nearest half square
    x, y = min(max(x, 0.05), cols - 0.05), min(max(y, 0.05), rows - 0.05)
    page.mouse.click(box["x"] + x * sq, box["y"] + y * sq)


def draw_line(dm, kind, *pts):
    dm.get_by_test_id(f"wall-kind-{kind}").click()
    for x, y in pts:
        click_square(dm, x, y)
    click_square(dm, *pts[-1])                 # the last corner again ends the line


def test_phase3_vision_walls_doors_and_a_torch(server):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, _ = open_table(browser, server)
        errors = []                                   # any script error on either page fails the flow (review U1)
        for pg in (dm, p1):
            pg.on("pageerror", lambda e: errors.append(str(e)))
        make_fighter(p1, "Aria")
        dm.get_by_test_id("library-row").filter(has_text="vault.png").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()

        # the DM draws a wall down the middle with a door in it, in the editor
        dm.get_by_test_id("tool-walls").click()
        draw_line(dm, "wall", (6, 0), (6, 3))
        expect(dm.get_by_test_id("wall")).to_have_count(1)
        draw_line(dm, "door", (6, 3), (6, 5))
        expect(dm.get_by_test_id("wall")).to_have_count(2)
        draw_line(dm, "wall", (6, 5), (6, 8))
        expect(dm.get_by_test_id("wall")).to_have_count(3)
        expect(dm.locator("[data-testid=wall][data-kind=door]")).to_have_count(1)
        # a light placed and taken away again; a wall picked and its end dragged
        dm.get_by_test_id("wall-kind-light").click()
        click_square(dm, 9, 6)
        expect(dm.get_by_test_id("light")).to_have_count(1)
        click_square(dm, 9, 6)
        dm.get_by_test_id("light-delete").click()
        expect(dm.get_by_test_id("light")).to_have_count(0)
        dm.get_by_test_id("wall-kind-wall").click()
        click_square(dm, 6, 1.5)
        expect(dm.get_by_test_id("wall-panel")).to_be_visible()
        box = dm.get_by_test_id("map-image").bounding_box()
        sq = box["width"] / 12
        dm.mouse.move(box["x"] + 6 * sq, box["y"] + 0.05 * sq)
        dm.mouse.down()
        dm.mouse.move(box["x"] + 6 * sq, box["y"] + 0.3 * sq, steps=3)
        dm.mouse.move(box["x"] + 6 * sq, box["y"] + 0.5 * sq, steps=3)
        dm.mouse.up()
        # the wall now starts half a square down (35 px at 70 px a square)
        expect(dm.locator("[data-testid=wall][y1='35'], [data-testid=wall][y2='35']")).to_have_count(1)

        # Aria in the west room, a goblin in the east one; the scene goes dark, with dynamic vision
        dm.get_by_test_id("tool-move").click()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        gob = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        gob.click()
        gob.click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        status, table = call(dm, "GET", f"/api/campaigns/{cid}/table")
        ids = {t["name"]: t["id"] for t in table["tokens"]}
        # a second goblin in Aria's own room, four squares off
        for name, x, y in (("Aria", 2, 3), ("Goblin", 9, 3), ("Goblin 2", 0, 7)):
            assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids[name]}", {"x": x, "y": y})[0] == 200
        # dark first, so nothing is explored by day; each change is waited for on the server (review U6)
        with dm.expect_response(lambda r: r.request.method == "PATCH" and "/scenes/" in r.url):
            dm.get_by_test_id("scene-light").select_option("dark")
        with dm.expect_response(lambda r: r.request.method == "PATCH" and "/scenes/" in r.url):
            dm.get_by_test_id("scene-vision").select_option("dynamic")

        # a human in the dark sees only herself, and the room around her stays black
        expect(p1.get_by_test_id("token")).to_have_count(1)
        expect(p1.get_by_test_id("fog")).to_be_attached()
        expect(p1.get_by_test_id("door")).to_have_count(0)

        # a candle lights 10 feet: still no goblin and no door; a torch (40 feet) shows her room and the door,
        # but not through it
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-light").select_option("candle")
        expect(dm.get_by_test_id("tp-light")).to_have_value("candle")
        expect(p1.locator("mask[id^=dimmask] path").first).to_have_attribute("d", re.compile(r"M"))
        expect(p1.get_by_test_id("token")).to_have_count(1)
        expect(p1.get_by_test_id("door")).to_have_count(0)
        dm.get_by_test_id("tp-light").select_option("torch")
        expect(p1.get_by_test_id("door")).to_have_count(1)
        expect(token(p1, "Goblin 2")).to_be_attached()
        expect(token(p1, "Goblin")).to_have_count(0)

        # she walks up to the door (a drag on the map) and opens it: the goblin is there
        p1.get_by_test_id("map-image").scroll_into_view_if_needed()
        box = p1.get_by_test_id("map-image").bounding_box()
        sq = box["width"] / 12
        p1.mouse.move(box["x"] + 2.5 * sq, box["y"] + 3.5 * sq)
        p1.mouse.down()
        p1.mouse.move(box["x"] + 4 * sq, box["y"] + 3.5 * sq, steps=4)
        p1.mouse.move(box["x"] + 5.5 * sq, box["y"] + 3.5 * sq, steps=4)
        p1.mouse.up()
        expect(token(dm, "Aria")).to_have_attribute("transform", f"translate({5.5 * 70:g} {3.5 * 70:g})")
        p1.get_by_test_id("door-handle").click()
        expect(p1.locator("[data-testid=door]")).to_have_attribute("data-closed", "false")
        expect(token(p1, "Goblin")).to_be_attached()


        # the DM looks through her eyes, then she shuts the door again
        dm.get_by_test_id("view-as").select_option(label="aria")
        expect(dm.get_by_test_id("viewing-as")).to_contain_text("aria")
        expect(dm.get_by_test_id("token")).to_have_count(3)
        expect(dm.get_by_test_id("wall")).to_have_count(0)
        expect(dm.get_by_test_id("tool-walls")).to_have_count(0)      # no editing through her eyes (U2)
        expect(dm.get_by_test_id("active-scene")).not_to_have_text("nothing")
        p1.get_by_test_id("door-handle").click()
        expect(token(p1, "Goblin")).to_have_count(0)
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("view-as").select_option("")
        expect(dm.get_by_test_id("token")).to_have_count(3)

        # T3.12: Aria drops a 10 ft sphere on Goblin 2 by her torchlight; both tables see whom it catches
        p1.get_by_test_id("tool-template").click()
        p1.get_by_test_id("tpl-shape").select_option("sphere")
        p1.get_by_test_id("tpl-size").fill("10")
        click_square(p1, 1, 7)
        for pg in (p1, dm):
            expect(pg.get_by_test_id("template")).to_have_count(1)
            expect(pg.get_by_test_id("tpl-row")).to_contain_text("10 ft sphere: Goblin 2")
            expect(pg.get_by_test_id("caught")).to_have_count(1)

        # T3.13: a DEX save for what the sphere caught; the goblin rolls on the server, the DM applies
        # 8 fire, and Aria sees the outcome but not the goblin's numbers
        dm.get_by_test_id("save-new").click()
        dm.get_by_test_id("save-ability").select_option("dex")
        dm.get_by_test_id("save-dc").fill("12")
        dm.get_by_test_id("save-label").fill("Fire burst")
        dm.get_by_test_id("save-from").select_option(index=1)
        dm.get_by_test_id("save-damage").fill("8")
        dm.get_by_test_id("save-ask").click()
        gob2 = dm.locator("[data-testid=save-entry][data-name='Goblin 2']")
        expect(gob2.get_by_test_id("save-result")).to_have_text(re.compile("^(saved|failed)$"))
        result = gob2.get_by_test_id("save-result").inner_text()
        seen = p1.locator("[data-testid=save-entry][data-name='Goblin 2']")
        expect(seen.get_by_test_id("save-result")).to_have_text(result)
        expect(gob2.locator(".muted")).to_have_count(1)                  # the DM sees the goblin's total
        expect(seen.locator(".muted")).to_have_count(0)                  # Aria doesn't
        dm.get_by_test_id("save-apply").click()
        expect(gob2.get_by_test_id("save-applied")).to_have_text("−4" if result == "saved" else "−8")
        dm.get_by_test_id("save-dismiss").click()
        expect(p1.get_by_test_id("save-card")).to_have_count(0)

        # a WIS save for Aria alone: she rolls it from her prompt and the DM sees the result
        dm.get_by_test_id("save-new").click()
        dm.get_by_test_id("save-ability").select_option("wis")
        dm.get_by_test_id("save-dc").fill("5")
        dm.locator("label", has_text="Aria").get_by_test_id("save-pick").check()
        dm.get_by_test_id("save-ask").click()
        expect(dm.locator("[data-testid=save-entry][data-name='Aria']")).to_contain_text("Roll")
        p1.get_by_test_id("save-roll").click()
        expect(dm.locator("[data-testid=save-entry][data-name='Aria'] [data-testid=save-result]")).to_have_text(
            re.compile("^(saved|failed)$"))
        p1.get_by_test_id("tpl-remove").first.click()
        expect(dm.get_by_test_id("template")).to_have_count(0)

        # T3.16: Aria (12 HP) concentrates on Bless; 4 damage asks her for a CON save at DC 10, which she rolls
        token(p1, "Aria").click()
        p1.get_by_test_id("tp-conc-spell").fill("Bless")
        p1.get_by_test_id("tp-conc-set").click()
        token(dm, "Aria").click()
        expect(dm.get_by_test_id("tp-conc")).to_contain_text("Bless")
        dm.get_by_test_id("tp-amount").fill("4")
        dm.get_by_test_id("tp-damage").click()
        expect(dm.get_by_test_id("save-card").last).to_contain_text("Aria: concentration (Bless)")
        p1.get_by_test_id("save-roll").click()
        aria_save = dm.locator("[data-testid=save-card]").last.locator("[data-testid=save-result]")
        expect(aria_save).to_have_text(re.compile("^(saved|failed)$"))
        if aria_save.inner_text() == "failed":
            expect(dm.get_by_test_id("tp-conc")).to_have_count(0)
            expect(p1.get_by_test_id("log-note").last).to_contain_text("Aria loses concentration on Bless")
        else:
            expect(dm.get_by_test_id("tp-conc")).to_contain_text("Bless")
        while dm.get_by_test_id("save-dismiss").count():
            n = dm.get_by_test_id("save-dismiss").count()
            dm.get_by_test_id("save-dismiss").first.click()
            expect(dm.get_by_test_id("save-dismiss")).not_to_have_count(n)

        # T3.14: combat, and Goblin 2 is knocked prone until the start of the current combatant's next turn
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(3)
        dm.get_by_test_id("init-roll-monsters").click()
        p1.get_by_test_id("init-entry").filter(has_text="Aria").get_by_test_id("init-roll").click()
        expect(dm.get_by_test_id("init-start")).to_be_enabled()
        dm.get_by_test_id("init-start").click()
        # the DM's log has every turn; Aria's skips the hidden goblin's
        expect(dm.get_by_test_id("log-turn").last).to_contain_text("round 1")
        dm.get_by_test_id("timer-form").locator("summary").click()
        dm.get_by_test_id("timer-token").select_option(label="Goblin 2")
        dm.get_by_test_id("timer-condition").select_option("prone")
        dm.get_by_test_id("timer-kind").select_option("start")
        # Aria's turn, by name: the fireball may have downed Goblin 2, and a monster at 0 HP that went first
        # leaves when its turn ends, which drops a timer that waits for its next one
        dm.get_by_test_id("timer-anchor").select_option(label="Aria")
        dm.get_by_test_id("timer-add").click()
        for pg in (dm, p1):
            expect(pg.get_by_test_id("init-effect")).to_contain_text("prone: until the start of")
        for _ in range(3):
            next_turn(dm)
        expect(dm.get_by_test_id("init-effect")).to_have_count(0)
        expect(dm.get_by_test_id("log-note").filter(has_text="Goblin 2 is no longer prone")).to_have_count(1)

        # T3.15: 8 more drops Aria to 0 HP (not massive damage); on her turn she rolls a death save
        dm.get_by_test_id("tp-amount").fill("8")
        dm.get_by_test_id("tp-damage").click()
        expect(p1.get_by_test_id("init-dying")).to_contain_text("dying")
        for _ in range(3):
            if "Aria's turn" in dm.get_by_test_id("log-turn").last.inner_text():
                break
            next_turn(dm)
        p1.get_by_test_id("init-death").click()
        expect(dm.get_by_test_id("roll-card").last).to_contain_text("Aria: death save")
        expect(dm.get_by_test_id("roll-card").last.get_by_test_id("card-result")).to_be_visible()
        expect(p1.get_by_test_id("init-death")).to_have_count(0)        # once a round
        assert errors == []
        browser.close()


# --- Phase 3 exit (T3.18): the demo dungeon ------------------------------------------------------------
def drag(page, frm, to, cols):
    """Drag whatever stands at square centre `frm` to square centre `to`, through a midpoint."""
    page.get_by_test_id("map-image").scroll_into_view_if_needed()
    box = page.get_by_test_id("map-image").bounding_box()
    sq = box["width"] / cols
    at = lambda x, y: (box["x"] + x * sq, box["y"] + y * sq)
    page.mouse.move(*at(*frm))
    page.mouse.down()
    page.mouse.move(*at((frm[0] + to[0]) / 2, (frm[1] + to[1]) / 2), steps=4)
    page.mouse.move(*at(*to), steps=4)
    page.mouse.up()


def brightness(page, cols, points):
    """The mean brightness of the screen around each map point (in squares)."""
    from io import BytesIO
    from PIL import Image
    page.get_by_test_id("map-image").scroll_into_view_if_needed()
    box = page.get_by_test_id("map-image").bounding_box()
    shot = Image.open(BytesIO(page.screenshot())).convert("L")
    sq = box["width"] / cols
    out = []
    for x, y in points:
        cx, cy, r = box["x"] + x * sq, box["y"] + y * sq, sq * 0.2
        from PIL import ImageStat
        out.append(ImageStat.Stat(shot.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r)))).mean[0])
    return out


def test_phase3_exit_the_old_cellar(server):
    """A DM and two players explore a mapgen dungeon in the dark: Aria (human) with a torch, Bram (dwarf) by
    darkvision. A closed door hides the east room, the west room stays explored, and a fight there uses a
    targeted attack, a template with a group save, and a concentration check."""
    cols = 10                                          # the cellar is 50 by 35 ft
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        errors = []
        for pg in (dm, p1, p2):
            pg.on("pageerror", lambda e: errors.append(str(e)))
        make_fighter(p1, "Aria")
        make_fighter(p2, "Bram", race="dwarf")
        dm.get_by_test_id("library-row").filter(has_text="old_cellar.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("map-image")).to_be_attached()
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        status, table = call(dm, "GET", f"/api/campaigns/{cid}/table")
        assert len(table["scene"]["walls"]["segments"]) >= 4
        assert [d["closed"] for d in table["scene"]["walls"]["segments"] if d["kind"] == "door"] == [True]

        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-pc").filter(has_text="Bram").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        gob = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        gob.click()
        gob.click()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        status, table = call(dm, "GET", f"/api/campaigns/{cid}/table")
        ids = {t["name"]: t["id"] for t in table["tokens"]}
        # both PCs in the west room, both goblins in the east one, beyond the closed door
        for name, x, y in (("Aria", 2, 2), ("Bram", 2, 4), ("Goblin", 7, 2), ("Goblin 2", 7, 4)):
            assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids[name]}", {"x": x, "y": y})[0] == 200
        with dm.expect_response(lambda r: r.request.method == "PATCH" and "/scenes/" in r.url):
            dm.get_by_test_id("scene-light").select_option("dark")
        with dm.expect_response(lambda r: r.request.method == "PATCH" and "/scenes/" in r.url):
            dm.get_by_test_id("scene-vision").select_option("dynamic")

        # each sees what their character can: Aria, a human in the dark, only herself; Bram, a dwarf, both
        expect(p1.get_by_test_id("token")).to_have_count(1)
        expect(token(p2, "Aria")).to_be_attached()
        expect(p2.get_by_test_id("token")).to_have_count(2)
        expect(p2.get_by_test_id("door")).to_have_count(1)
        # Aria lights a torch: now she sees Bram and the door, and neither of them sees a goblin
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-light").select_option("torch")
        expect(p1.get_by_test_id("token")).to_have_count(2)
        expect(p1.get_by_test_id("door")).to_have_count(1)
        for pg in (p1, p2):
            expect(pg.locator("body")).not_to_contain_text("Goblin")

        # Bram walks to the door and opens it. Through the doorway he sees both goblins; Aria, from her
        # corner, sees only the one in line with the door
        px = float(dm.get_by_test_id("map-image").get_attribute("width")) / cols     # image pixels a square
        at = lambda x, y: f"translate({x * px:g} {y * px:g})"                       # a token's centre
        drag(p2, (2.5, 4.5), (4.5, 3.5), cols)
        expect(token(dm, "Bram")).to_have_attribute("transform", at(4.5, 3.5))
        expect(p2.locator("body")).not_to_contain_text("Goblin")       # at the door, still shut: nothing (E4)
        p2.get_by_test_id("door-handle").click()
        expect(p2.locator("[data-testid=door]")).to_have_attribute("data-closed", "false")
        expect(token(p2, "Goblin")).to_be_attached()
        expect(token(p2, "Goblin 2")).to_be_attached()
        expect(token(p1, "Goblin 2")).to_be_attached()
        expect(token(p1, "Goblin")).to_have_count(0)

        # Bram steps through and up to the north wall; the west room stays explored for him, dimmed, though
        # he no longer sees it. Its north-west corner is a square and a half from any line through the door
        drag(p2, (4.5, 3.5), (6.5, 3.5), cols)
        expect(token(dm, "Bram")).to_have_attribute("transform", at(6.5, 3.5))
        drag(p2, (6.5, 3.5), (6.5, 1.5), cols)
        expect(token(dm, "Bram")).to_have_attribute("transform", at(6.5, 1.5))
        from shapely.geometry import Point, shape
        corner = Point(1.5, 1.5)
        for _ in range(20):                       # the notice and the refetch may trail the move (E7)
            status, mine = call(p2, "GET", f"/api/campaigns/{cid}/table")
            if not shape(mine["vision"]["visible"]).contains(corner):
                break
            p2.wait_for_timeout(100)
        assert shape(mine["vision"]["explored"]).contains(corner)
        assert not shape(mine["vision"]["visible"]).contains(corner)
        # and on his screen (E1): what he sees is brighter than what he remembers, which is brighter than
        # what he's never seen (outside the walls)
        expect(p2.get_by_test_id("fog-explored")).to_be_attached()
        p2.wait_for_timeout(300)
        lum = brightness(p2, cols, [(6.5, 3.5), (1.5, 1.5), (0.3, 3.5)])
        assert lum[0] > lum[1] + 15 and lum[1] > lum[2] + 15, lum

        # the fight. A targeted attack: Bram swings at the goblin beside him
        attack(p2, dm, "Bram", "Goblin")

        # Aria drops a 10 ft sphere on both goblins, and on Bram beside them; the DM asks for a DEX save for
        # what it caught, the goblins roll on the server and Bram rolls his own
        p1.get_by_test_id("tool-template").click()
        p1.get_by_test_id("tpl-shape").select_option("sphere")
        p1.get_by_test_id("tpl-size").fill("10")
        click_square(p1, 7.5, 3, cols, 7)              # within 2 squares of both goblins and of Bram
        expect(dm.get_by_test_id("tpl-row")).to_contain_text("Goblin 2")
        expect(dm.get_by_test_id("caught")).to_have_count(3)
        dm.get_by_test_id("save-new").click()
        dm.get_by_test_id("save-ability").select_option("dex")
        dm.get_by_test_id("save-dc").fill("12")
        dm.get_by_test_id("save-label").fill("Fire burst")
        dm.get_by_test_id("save-from").select_option(label="the 10 ft sphere (3)")
        dm.get_by_test_id("save-damage").fill("6")
        hp = lambda: {t["name"]: t["hp"] for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"]}
        before = hp()
        dm.get_by_test_id("save-ask").click()
        p2.get_by_test_id("save-roll").click()
        results = {}
        for name in ("Goblin", "Goblin 2", "Bram"):
            entry = dm.locator(f"[data-testid=save-entry][data-name='{name}']")
            expect(entry.get_by_test_id("save-result")).to_have_text(re.compile("^(saved|failed)$"))
            results[name] = entry.get_by_test_id("save-result").inner_text()
            expect(p2.locator(f"[data-testid=save-entry][data-name='{name}'] [data-testid=save-result]")
                   ).to_have_text(results[name])
        # Aria sees the goblin in the doorway's save but not the other's (E3)
        expect(p1.locator("[data-testid=save-entry][data-name='Goblin 2']")).to_have_count(1)
        expect(p1.locator("[data-testid=save-entry][data-name='Goblin']")).to_have_count(0)
        dm.get_by_test_id("save-apply").click()
        # 6 fire, halved on a save (E2); Bram's dwarven resilience is to poison, not fire
        for name in ("Goblin", "Goblin 2", "Bram"):
            expect(dm.locator(f"[data-testid=save-entry][data-name='{name}'] [data-testid=save-applied]")
                   ).to_have_text("−3" if results[name] == "saved" else "−6")
        after = hp()
        # (HP stops at 0: Bram's swing may already have dropped the goblin)
        assert {n: before[n] - after[n] for n in results} == {
            n: min(before[n], 3 if r == "saved" else 6) for n, r in results.items()}
        dm.get_by_test_id("save-dismiss").click()
        p1.get_by_test_id("tpl-remove").first.click()
        expect(dm.get_by_test_id("template")).to_have_count(0)

        # Aria concentrates on Bless; 4 damage asks her for a CON save at DC 10, which she rolls
        p1.get_by_test_id("tool-move").click()
        token(p1, "Aria").click()
        p1.get_by_test_id("tp-conc-spell").fill("Bless")
        p1.get_by_test_id("tp-conc-set").click()
        token(dm, "Aria").click()
        expect(dm.get_by_test_id("tp-conc")).to_contain_text("Bless")
        dm.get_by_test_id("tp-amount").fill("4")
        dm.get_by_test_id("tp-damage").click()
        expect(dm.get_by_test_id("save-card").last).to_contain_text("Aria: concentration (Bless)")
        p1.get_by_test_id("save-roll").click()
        expect(dm.locator("[data-testid=save-card]").last.locator("[data-testid=save-result]")).to_have_text(
            re.compile("^(saved|failed)$"))

        # through it all, Aria never saw the goblin out of her line of sight: not on the map, in the log, in
        # a template row or a save, and not in what the server sent her (E3)
        expect(p1.locator("[data-testid=token][data-name='Goblin']")).to_have_count(0)
        expect(p1.locator("body")).not_to_contain_text(re.compile(r"Goblin(?! 2)"))
        status, hers = call(p1, "GET", f"/api/campaigns/{cid}/table")
        assert not re.search(r"Goblin(?! 2)", json.dumps(hers)), "Aria's table names the unseen goblin"
        assert errors == []
        browser.close()


def test_phase4_session_plan(server):
    """T4.3: the DM opens the demo session's plan, ticks an item, activates its scene, adds its encounter
    hidden, and starts the session. Players see the session start but nothing of the plan."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)

        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("Smoke over the Cottages")
        dm.get_by_test_id("session-create").click()
        expect(dm.get_by_test_id("plan-tick")).to_have_count(3)            # the plan file shipped with the demo
        expect(dm.get_by_test_id("plan-problems")).to_have_count(0)       # the scene is imported now
        expect(dm.get_by_test_id("plan-quickref").first).to_contain_text("Mira Holloway")
        expect(dm.get_by_test_id("plan-secret").first).to_contain_text("smuggler")
        expect(dm.get_by_test_id("plan-notes")).to_contain_text("they know where the wagon went")
        expect(dm.get_by_test_id("plan-notes")).not_to_contain_text("Recap the missing wagon")
        expect(dm.get_by_test_id("plan-encounter")).to_contain_text("100 XP")

        dm.get_by_test_id("plan-tick").first.check()
        dm.get_by_test_id("tab-table").click()
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-row").first.click()
        expect(dm.get_by_test_id("plan-tick").first).to_be_checked()      # a tick is kept on the server

        dm.get_by_test_id("plan-activate").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("scene-name")).to_have_text("ruined_cottages")
        dm.get_by_test_id("plan-add-encounter").click()
        expect(dm.get_by_test_id("plan-add-encounter")).to_be_enabled()
        dm.get_by_test_id("tab-table").click()
        expect(dm.locator("[data-testid=token][data-name^='Goblin']")).to_have_count(2)
        for pg in (p1, p2):
            expect(pg.get_by_test_id("scene-name")).to_have_text("ruined_cottages")
            expect(pg.locator("[data-testid=token][data-name^='Goblin']")).to_have_count(0)   # added hidden

        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-start").click()
        expect(dm.get_by_test_id("session-end")).to_be_visible()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-session")).to_contain_text("session 1")
            pg.get_by_test_id("tab-sessions").click()
            expect(pg.get_by_test_id("session-status")).to_have_text("running")
            pg.get_by_test_id("session-row").first.click()
            expect(pg.get_by_test_id("plan-tick")).to_have_count(0)
            expect(pg.locator("body")).not_to_contain_text("smuggler")
            expect(pg.locator("body")).not_to_contain_text("Goblins in the Cottages")
        browser.close()


def test_phase4_dm_screen(server):
    """T4.4–T4.7: rules for everyone; a secret name roll that players don't see, a roll shown afterwards,
    time moving on by the hour, and weather rolled from the campaign's table."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)

        # a player looks up a rule and has no table, name or time panes
        open_screen(p1)
        p1.get_by_test_id("rules-search").fill("prone")
        p1.get_by_test_id("rule-row").filter(has_text="Prone").first.click()
        expect(p1.get_by_test_id("rule-text")).to_contain_text("crawl")
        expect(p1.get_by_test_id("screen-tables")).to_have_count(0)

        # a secret name: the DM sees it, the players don't
        open_screen(dm)
        dm.get_by_test_id("screen-names").click()
        dm.get_by_test_id("name-roll").filter(has_text="Villager names").click()
        expect(dm.get_by_test_id("table-result")).to_contain_text("Villager names")
        expect(dm.get_by_test_id("log-table")).to_have_count(1)
        secret_name = dm.get_by_test_id("table-result-text").inner_text()
        assert secret_name in ("Ada", "Bertram", "Cissy", "Dunstan", "Edith", "Fenwick", "Greta", "Hob")
        p2.get_by_test_id("chat-input").fill("ready")
        p2.get_by_test_id("chat-send").click()
        expect(dm.get_by_test_id("log-line").last).to_contain_text("ready")      # the feed has caught up
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-table")).to_have_count(0)

        # the DM then shows it to the table
        dm.get_by_test_id("table-show-last").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-table")).to_have_count(1)
            expect(pg.get_by_test_id("log-table")).to_contain_text(secret_name)

        # an SRD table, rolled in the open from the Tables pane
        dm.get_by_test_id("screen-tables").click()
        dm.get_by_test_id("tables-search").fill("short-term madness")
        expect(dm.get_by_test_id("table-row")).to_have_count(1)
        dm.get_by_test_id("table-show").check()
        dm.get_by_test_id("table-roll").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-table")).to_have_count(2)
            expect(pg.get_by_test_id("log-table").last).to_contain_text("Short-Term Madness")

        # an hour passes and the weather is rolled from the campaign's table
        dm.get_by_test_id("screen-today").click()
        expect(dm.get_by_test_id("screen-date")).to_contain_text("08:00")
        dm.get_by_test_id("time-1h").click()
        for pg in (dm, p1, p2):
            expect(pg.get_by_test_id("clock")).to_have_text("09:00")
        dm.get_by_test_id("weather-roll").click()
        expect(dm.get_by_test_id("screen-weather")).not_to_have_text("not set")
        w = dm.get_by_test_id("screen-weather").inner_text()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("weather")).to_have_text(w)
            expect(pg.get_by_test_id("log-weather")).to_contain_text(w)
        browser.close()


def test_phase4_rests_loot_and_levels(server):
    """T4.8–T4.10: a short rest where a player spends a hit die, a loot parcel split with a remainder, a
    milestone level taken on the sheet, and a long rest that moves the clock."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_fighter(p2, "Bram")
        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        aria = next(c for c in call(p1, "GET", f"/api/campaigns/{cid}/characters")[1] if c["name"] == "Aria")
        cur = call(p1, "GET", f"/api/campaigns/{cid}/characters/{aria['id']}")[1]
        call(p1, "PUT", f"/api/campaigns/{cid}/characters/{aria['id']}",
             {"version": cur["version"], "sheet": {**cur["sheet"], "hp": {"current": 2, "temp": 0}}})

        # a short rest for both; Aria's player spends a hit die and everyone sees it
        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-row")).to_have_count(2)
        dm.get_by_test_id("party-all").click()
        dm.get_by_test_id("rest-short").click()
        expect(dm.get_by_test_id("rest-open")).to_be_visible()
        expect(p1.get_by_test_id("rest-prompt")).to_be_visible()
        expect(p1.get_by_test_id("rest-hp")).to_have_text("2/12 HP")
        p1.get_by_test_id("rest-spend").first.click()
        expect(p1.get_by_test_id("rest-last")).to_contain_text("CON")
        for pg in (dm, p2):
            expect(pg.get_by_test_id("log-hitdie")).to_contain_text("Aria spends a d10")
        expect(p2.get_by_test_id("rest-prompt")).to_be_visible()       # Bram's own dice, not Aria's
        expect(p2.get_by_test_id("rest-prompt")).not_to_contain_text("Aria")
        dm.get_by_test_id("rest-finish").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("rest-prompt")).to_have_count(0)

        # loot: typed lines plus the encounter's own, 31 gp split two ways leaves 1 gp to place
        dm.get_by_test_id("loot-lines").fill("31 gp\n2 x Potion of healing")
        dm.get_by_test_id("loot-add").click()
        expect(dm.get_by_test_id("loot-item")).to_have_count(1)
        dm.get_by_test_id("loot-enc").select_option("cottage-goblins")
        dm.get_by_role("button", name="Add its loot").click()
        expect(dm.get_by_test_id("loot-item")).to_have_count(2)
        expect(dm.get_by_test_id("loot-sp")).to_have_value("12")
        dm.get_by_test_id("loot-award").click()
        expect(dm.get_by_test_id("loot-remainder")).to_have_text("left over to place: 1 gp")
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log-loot")).to_contain_text("Aria: 15 cp, 6 sp, 15 gp")
            expect(pg.get_by_test_id("log-loot")).to_contain_text("2 × Potion of healing")
            expect(pg.get_by_test_id("log-loot")).to_contain_text("a dented copper lantern")
        expect(dm.get_by_test_id("party-coins").first).to_have_text("15 cp, 6 sp, 15 gp")

        # a milestone level: the player sees it on the sheet and takes it
        dm.get_by_test_id("milestone-grant").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(p1.get_by_test_id("log-level")).to_contain_text("Aria")
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(p1.get_by_test_id("lvl-granted")).to_contain_text("a level")
        p1.get_by_test_id("lvl-start").click()
        p1.get_by_test_id("lvl-apply").click()
        expect(p1.get_by_test_id("lvl-granted")).to_have_count(0)
        party = call(dm, "GET", f"/api/campaigns/{cid}/party")[1]
        assert {p["name"]: (p["level"], p["levels_granted"]) for p in party["pcs"]} == {"Aria": (2, 0), "Bram": (1, 1)}

        # a long rest: eight hours pass for everyone
        start = dm.get_by_test_id("clock").inner_text()
        dm.get_by_test_id("rest-long").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("party-notice")).to_contain_text("Long rest taken")
        for pg in (dm, p1, p2):
            expect(pg.get_by_test_id("clock")).not_to_have_text(start)
        p2.get_by_test_id("tab-table").click()
        expect(p2.get_by_test_id("log-rest").last).to_contain_text("long rest: Aria, Bram")
        browser.close()


def test_phase4_exit_a_whole_session(server):
    """T4.14: a session from plan to recap. Each player's journal and timeline hold the loot, the level, the
    reveal and the recap, and nothing whispered by the other player or rolled in secret."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_fighter(p2, "Bram")
        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)

        # the plan: activate its scene, add its encounter hidden, start the session
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("Smoke over the Cottages")
        dm.get_by_test_id("session-create").click()
        expect(dm.get_by_test_id("plan-encounter")).to_contain_text("100 XP")
        dm.get_by_test_id("plan-activate").click()
        dm.get_by_test_id("plan-add-encounter").click()
        expect(dm.get_by_test_id("plan-add-encounter")).to_be_enabled()
        dm.get_by_test_id("session-start").click()
        expect(dm.get_by_test_id("session-end")).to_be_visible()

        # a short fight: everyone in initiative, a goblin's blow lands on Aria, then the fight ends
        dm.get_by_test_id("tab-table").click()
        for name in ("Aria", "Bram"):
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(4)
        dm.get_by_test_id("init-roll-monsters").click()
        for name, pg in (("Aria", p1), ("Bram", p2)):
            pg.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-roll").click()
        expect(dm.get_by_test_id("init-roll")).to_have_count(0)          # every roll is in: starting sooner is refused
        dm.get_by_test_id("init-start").click()
        expect(dm.get_by_test_id("init-round")).to_have_text("round 1")
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-amount").fill("5")
        dm.get_by_test_id("tp-damage").click()
        expect(dm.get_by_test_id("tp-hp")).to_contain_text("HP 7 ")
        dm.get_by_test_id("init-end").click()
        # Playwright dismissed the old browser confirm() here, so combat went on; the in-app confirm is
        # cancelled to keep that, and the tracker stays running (T6.12)
        dm.get_by_test_id("confirm-cancel").click()
        expect(dm.get_by_test_id("init-start")).to_have_count(0)

        # a secret name roll, then a roll shown to the table; Bram whispers to the DM
        open_screen(dm)
        dm.get_by_test_id("screen-names").click()
        dm.get_by_test_id("name-roll").filter(has_text="Villager names").click()
        expect(dm.get_by_test_id("table-result")).to_contain_text("Villager names")
        dm.get_by_test_id("screen-tables").click()
        dm.get_by_test_id("tables-search").fill("road weather")
        dm.get_by_test_id("table-show").check()
        dm.get_by_test_id("table-row").filter(has_text="Road weather").get_by_test_id("table-roll").click()
        expect(p1.get_by_test_id("log-table")).to_contain_text("Road weather")
        p2.get_by_test_id("chat-input").fill("Bram slips the coin into his boot")
        p2.get_by_test_id("chat-to").select_option("gm")             # the "to GM" box became a recipient list (T6.42)
        p2.get_by_test_id("chat-send").click()
        expect(dm.get_by_test_id("log-line").last).to_contain_text("slips the coin")

        # a reveal, loot, a milestone level and a short rest where Aria's player spends a hit die
        assert call(dm, "POST", f"/api/campaigns/{cid}/codex/crossroads_inn/reveal", {})[0] == 200
        # All is off until the party has loaded, when it would tick no one
        held: list = []
        hold_party = lambda route: held.append(route)
        party_url = f"**/api/campaigns/{cid}/party"
        dm.route(party_url, hold_party)
        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-all")).to_be_disabled()
        while held:
            held.pop().continue_()
        dm.unroute(party_url, hold_party)
        dm.get_by_test_id("party-all").click()
        dm.get_by_test_id("loot-lines").fill("20 gp")
        dm.get_by_test_id("loot-add").click()
        expect(dm.get_by_test_id("loot-gp")).to_have_value("20")
        dm.get_by_test_id("loot-award").click()
        expect(dm.get_by_test_id("party-notice")).to_have_text("Loot awarded.")
        # with the page's refresh after the grant held back, Short rest is off, so a click can't be dropped
        dm.route(party_url, hold_party)
        dm.get_by_test_id("milestone-grant").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("party-notice")).to_contain_text("Level granted")
        expect(dm.get_by_test_id("rest-short")).to_be_disabled()
        while held:
            held.pop().continue_()
        dm.unroute(party_url, hold_party)
        dm.get_by_test_id("rest-short").click()
        expect(p1.get_by_test_id("rest-hp")).to_have_text("7/12 HP")
        p1.get_by_test_id("rest-spend").first.click()
        expect(p1.get_by_test_id("rest-last")).to_contain_text("CON")
        dm.get_by_test_id("rest-finish").click()

        # an hour passes and the weather turns
        dm.get_by_test_id("tab-table").click()
        open_screen(dm)
        dm.get_by_test_id("screen-today").click()
        dm.get_by_test_id("time-1h").click()
        dm.get_by_test_id("weather-input").fill("Light rain")
        dm.get_by_test_id("weather-set").click()
        expect(p1.get_by_test_id("weather")).to_have_text("Light rain")

        # the recap, published, and the session ends
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-row").first.click()
        dm.get_by_test_id("view-recap").click()
        dm.get_by_test_id("recap-text").fill("The goblins fled east with the wagon's tracks.")
        dm.get_by_test_id("recap-publish").click()
        expect(dm.get_by_test_id("recap-published")).to_be_visible()
        dm.get_by_test_id("view-plan").click()
        dm.get_by_test_id("session-end").click()
        expect(dm.get_by_test_id("session-status").first).to_have_text("ended")
        dm.get_by_test_id("view-timeline").click()
        expect(dm.get_by_test_id("timeline-line").filter(has_text="Villager names")).to_have_count(1)
        expect(dm.get_by_test_id("timeline-line").filter(has_text="slips the coin")).to_have_count(1)

        # each player's journal and timeline
        for pg, me, other in ((p1, "Aria", "Bram"), (p2, "Bram", "Aria")):
            pg.get_by_test_id("tab-sessions").click()
            pg.get_by_test_id("session-row").first.click()
            expect(pg.get_by_test_id("journal-recap")).to_contain_text("The goblins fled east")
            expect(pg.get_by_test_id("journal-loot")).to_have_text(f"{me}: 10 gp")
            expect(pg.get_by_test_id("journal-loot")).not_to_contain_text(other)
            expect(pg.get_by_test_id("view-recap")).to_have_count(0)
            expect(pg.get_by_test_id("view-plan")).to_have_count(0)
            expect(pg.get_by_test_id("journal-level")).to_have_text(f"{me}: a new level")
            expect(pg.get_by_test_id("journal-revealed")).to_contain_text("The Crossroads Inn")
            expect(pg.get_by_test_id("journal-time")).to_have_text("Time passed: 2 hours")
            pg.get_by_test_id("view-timeline").click()
            lines = pg.get_by_test_id("timeline-line")
            expect(lines.first).to_contain_text("Session 1")
            expect(lines.filter(has_text="Road weather")).to_have_count(1)
            expect(lines.filter(has_text="Villager names")).to_have_count(0)        # rolled in secret
            expect(lines.filter(has_text="in secret")).to_have_count(0)
            whispered = lines.filter(has_text="slips the coin")
            expect(whispered).to_have_count(1 if me == "Bram" else 0)
            pg.get_by_test_id("view-journal").click()

        # notes stay with their writer
        p1.get_by_test_id("journal-notes").fill("Mira knew more than she said.")
        p1.get_by_test_id("view-timeline").click()                   # unsaved notes survive a look elsewhere
        p1.get_by_test_id("view-journal").click()
        expect(p1.get_by_test_id("journal-notes")).to_have_value("Mira knew more than she said.")
        p1.get_by_test_id("journal-notes-save").click()
        expect(p1.get_by_test_id("record-saved")).to_have_text("Notes saved.")
        p2.reload()
        p2.get_by_test_id("tab-sessions").click()
        p2.get_by_test_id("session-row").first.click()
        expect(p2.get_by_test_id("journal-notes")).to_have_value("")
        p1.reload()
        p1.get_by_test_id("tab-sessions").click()
        p1.get_by_test_id("session-row").first.click()
        expect(p1.get_by_test_id("journal-notes")).to_have_value("Mira knew more than she said.")
        dm.get_by_test_id("view-journal").click()
        expect(dm.get_by_test_id("journal-notes")).to_have_value("")
        browser.close()


def test_phase5_render_import_and_export_a_map(server):
    """T5.2, T5.4: the DM renders the demo cellar's recipe from the app, sees its thumbnail, imports the
    map and downloads the scene as Universal VTT, which passes the Foundry importer check."""
    from mapgen.export import uvtt_problems
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        row = dm.get_by_test_id("recipe-row").filter(has_text="old_cellar.map.yaml")
        expect(row.locator("img.thumb")).to_be_visible()                     # rendered when the server started
        row.get_by_test_id("render-draft").click()
        expect(row.get_by_test_id("render-state")).to_be_visible()
        expect(row.get_by_test_id("render-state")).to_have_count(0, timeout=120_000)
        expect(row.get_by_test_id("render-error")).to_have_count(0)
        expect(row.locator("img.thumb")).to_be_visible()
        row.get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)
        with dm.expect_download() as dl:
            dm.get_by_test_id("scene-row").first.get_by_test_id("scene-export").click()
        d = json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))
        assert dl.value.suggested_filename.endswith(".dd2vtt")
        assert uvtt_problems(d) == []
        assert len(d["portals"]) == 1 and d["line_of_sight"]
        for pg in (p1, p2):                                                   # players never see the library
            expect(pg.get_by_test_id("map-library")).to_have_count(0)
        browser.close()


def test_recap_typed_before_a_slow_load_is_kept(server):
    """The Phase 4 exit failed twice when the recap's first GET answered after the DM had typed: the
    late answer wiped the text and nothing was published. Here that GET is held for 1.5 s."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("Slow Night")
        dm.get_by_test_id("session-create").click()
        dm.get_by_test_id("session-start").click()
        expect(dm.get_by_test_id("session-status").first).to_have_text("running")

        def slow(route):
            if route.request.method == "GET":
                time.sleep(1.5)
            route.continue_()
        dm.route("**/sessions/*/recap", slow)
        dm.get_by_test_id("view-recap").click()
        dm.get_by_test_id("recap-text").fill("They waited out the storm.")
        dm.wait_for_timeout(2000)                                       # the held GET answers now
        expect(dm.get_by_test_id("recap-text")).to_have_value("They waited out the storm.")
        dm.get_by_test_id("recap-publish").click()
        expect(dm.get_by_test_id("recap-published")).to_be_visible()
        browser.close()


@pytest.mark.timing
def test_phase5_ambient_audio(server):
    """T5.6: the DM builds the scene's playlist and plays it; each player's browser plays the same track at
    the same moment, a late joiner included, and pause and stop reach everyone. No player learns its name."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)
        open_screen(dm)
        dm.get_by_test_id("audio-open").click()
        dm.get_by_test_id("audio-lib-row").filter(has_text="night_wind.wav").get_by_test_id("audio-add").click()
        expect(dm.get_by_test_id("playlist-row")).to_have_count(1)
        dm.get_by_test_id("playlist-play").click()
        expect(dm.get_by_test_id("audio-now")).to_have_text("night_wind.wav")
        dm.wait_for_timeout(3000)
        late = browser.new_context().new_page()                            # Aria again, joining late
        late.goto(server.url)
        late.get_by_test_id("username").fill("aria")
        late.get_by_test_id("password").fill("hunter2hunter2")
        late.get_by_test_id("submit").click()
        late.get_by_test_id("campaign-link").click()
        for pg in (p1, p2, late):
            expect(pg.get_by_test_id("audio-player")).to_be_visible()
            if pg.get_by_test_id("audio-enable").count():
                pg.get_by_test_id("audio-enable").click()
            expect(pg.get_by_test_id("audio-status")).to_have_text("playing")
            assert "night_wind" not in pg.content()
        pos = lambda pg: pg.get_by_test_id("audio-el").evaluate("a => a.currentTime")
        a, b = pos(p1), pos(late)
        assert a > 2.5 and abs(a - b) < 1.0, (a, b)                         # the late joiner is in step
        dm.get_by_test_id("audio-pause").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("audio-status")).to_have_text("paused")
        dm.get_by_test_id("audio-stop").click()
        for pg in (p1, p2):
            expect(pg.get_by_test_id("audio-player")).to_have_count(0)
        browser.close()


PHONE = {"viewport": {"width": 375, "height": 740}, "is_mobile": True, "has_touch": True, "device_scale_factor": 2}


def fits_a_phone(pg, where):
    """Nothing wider than the screen, and every visible button at least 40 px tall (T5.8, P5-D6)."""
    wide = pg.evaluate("() => document.documentElement.scrollWidth")
    culprits = [] if wide <= 375 else pg.evaluate("""() => [...document.querySelectorAll('body *')]
        .filter(e => e.getBoundingClientRect().right > 376)
        .map(e => `${e.tagName.toLowerCase()}.${[...e.classList].join('.')}[${e.dataset.testid || ''}] ${Math.round(e.getBoundingClientRect().right)}`)
        .slice(-6)""")
    assert wide <= 375, f"{where}: the page is {wide} px wide: {culprits}"
    small = pg.evaluate("""() => [...document.querySelectorAll('button')]
        .filter(b => b.offsetParent !== null)
        .map(b => [b.innerText.trim() || b.title || b.dataset.testid, b.getBoundingClientRect().height])
        .filter(([_, h]) => h > 0 && h < 40)""")
    assert not small, f"{where}: buttons under 40 px: {small[:8]}"


def test_phase5_a_player_on_a_phone(server):
    """T5.8: a player on a 375 px phone makes a character, rolls from the sheet, chats, reads the rules
    and the codex, and opens the session journal, with no sideways scrolling and buttons big enough."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm = browser.new_context().new_page()
        dm.goto(server.url)
        dm.get_by_test_id("username").fill("dungeonmaster")
        dm.get_by_test_id("password").fill("correct horse")
        dm.get_by_test_id("submit").click()
        dm.get_by_test_id("add-lantern-road-demo").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        open_screen(dm)
        dm.get_by_test_id("invite-make").click()
        expect(dm.get_by_test_id("invite-url")).to_have_value(re.compile("/#/invite/"))
        link = dm.get_by_test_id("invite-url").input_value()
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("On the Road")
        dm.get_by_test_id("session-create").click()
        dm.get_by_test_id("session-start").click()

        ph = browser.new_context(**PHONE).new_page()
        ph.goto(link)
        ph.get_by_test_id("username").fill("aria")
        ph.get_by_test_id("password").fill("hunter2hunter2")
        ph.get_by_test_id("submit").click()
        fits_a_phone(ph, "the campaign list")
        ph.get_by_test_id("campaign-link").click()
        expect(ph.get_by_test_id("status")).to_have_text("open")
        fits_a_phone(ph, "the table")
        make_fighter(ph, "Aria")
        ph.get_by_test_id("tab-characters").click()
        ph.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(ph.get_by_test_id("sheet-ac")).to_contain_text("16")
        fits_a_phone(ph, "the sheet")
        ph.get_by_test_id("skill-athletics").click()
        ph.get_by_test_id("tab-table").click()
        expect(ph.get_by_test_id("log-line").filter(has_text="Athletics")).to_have_count(1)
        ph.get_by_test_id("chat-input").fill("From my phone")
        ph.get_by_test_id("chat-send").click()
        expect(dm.get_by_test_id("log-line").filter(has_text="From my phone")).to_have_count(1)
        fits_a_phone(ph, "the table after rolling")
        open_screen(ph)
        ph.get_by_test_id("rules-search").fill("grappl")
        expect(ph.get_by_test_id("rule-row").first).to_be_visible()
        fits_a_phone(ph, "the rules")
        ph.get_by_test_id("tab-codex").click()
        fits_a_phone(ph, "the codex")
        ph.get_by_test_id("tab-sessions").click()
        ph.get_by_test_id("session-row").first.click()
        expect(ph.get_by_test_id("journal-notes")).to_be_visible()
        fits_a_phone(ph, "the journal")
        browser.close()


def test_a_published_recap_survives_a_session_list_reload(server):
    """The session list reloads on every session event, and each reload handed the record a new row object.
    That re-ran its reset with the same session and view, so a recap published just before a reload showed
    as unpublished with no text (it failed test_phase4_exit_a_whole_session about one run in three)."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm = browser.new_context().new_page()
        dm.goto(server.url)
        dm.get_by_test_id("username").fill("dungeonmaster")
        dm.get_by_test_id("password").fill("correct horse")
        dm.get_by_test_id("submit").click()
        dm.get_by_test_id("add-lantern-road-demo").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("First Night")
        dm.get_by_test_id("session-create").click()
        dm.get_by_test_id("session-start").click()
        expect(dm.get_by_test_id("session-end")).to_be_visible()
        dm.get_by_test_id("view-recap").click()
        dm.get_by_test_id("recap-text").fill("The wagon was found.")
        dm.get_by_test_id("recap-publish").click()
        expect(dm.get_by_test_id("recap-published")).to_be_visible()
        # a tick reloads the list and the recap; the list's answer is held so it lands after the recap's, the
        # order that cleared the published mark. The plan is fetched only after the new rows are in place.
        def hold(route):
            if route.request.method == "GET":
                time.sleep(0.6)
            route.continue_()
        dm.route(f"**/api/campaigns/{cid}/sessions", hold)
        with dm.expect_response(lambda r: r.url.endswith(f"/api/campaigns/{cid}/sessions/1/plan")):
            status, _ = call(dm, "POST", f"/api/campaigns/{cid}/sessions/1/plan/ticks",
                             {"text": "Recap the missing wagon", "done": True})
        assert status == 200
        expect(dm.get_by_test_id("recap-published")).to_be_visible()
        expect(dm.get_by_test_id("recap-text")).to_have_value("The wagon was found.")
        browser.close()


def test_an_encounter_added_straight_after_activate_lands(server):
    """Adding a plan's encounter straight after activating its scene read the table before the activation
    landed and stopped with "activate a scene first" (it failed the Phase 4 exit flow now and then). Here the
    activation is held so the second click always comes first."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm = browser.new_context().new_page()
        dm.goto(server.url)
        dm.get_by_test_id("username").fill("dungeonmaster")
        dm.get_by_test_id("password").fill("correct horse")
        dm.get_by_test_id("submit").click()
        dm.get_by_test_id("add-lantern-road-demo").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("Smoke over the Cottages")
        dm.get_by_test_id("session-create").click()
        expect(dm.get_by_test_id("plan-encounter")).to_contain_text("100 XP")

        def hold(route):
            time.sleep(0.8)
            route.continue_()
        dm.route(f"**/api/campaigns/{cid}/table/activate", hold)
        # the tokens are held too: the activation ending used to free the button with the adding still under way
        dm.route(f"**/api/campaigns/{cid}/tokens", hold)
        dm.get_by_test_id("plan-activate").click(no_wait_after=True)
        dm.get_by_test_id("plan-add-encounter").click()
        expect(dm.get_by_test_id("plan-add-encounter")).to_be_enabled()           # disabled until it's done
        monsters = [t for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"] if t["kind"] == "monster"]
        assert [t["hidden"] for t in monsters] == [True, True]
        expect(dm.get_by_text("activate a scene first")).to_have_count(0)
        browser.close()


def test_phase5_print_a_handout(server):
    """T5.11: the DM reveals an NPC and prints a handout from the codex; the handout has what players see
    and not the secret, and the GM version marks the secret."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        dm = ctx.new_page()
        dm.goto(server.url)
        dm.get_by_test_id("username").fill("dungeonmaster")
        dm.get_by_test_id("password").fill("correct horse")
        dm.get_by_test_id("submit").click()
        dm.get_by_test_id("add-lantern-road-demo").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="Mira Holloway").click()
        dm.get_by_test_id("codex-toggle").click()
        expect(dm.get_by_test_id("codex-toggle")).to_have_text("Hide")
        dm.get_by_test_id("print-version").select_option("players")
        with ctx.expect_page() as popup:
            dm.get_by_test_id("print-entry-btn").click()
        hand = popup.value
        expect(hand.locator("[data-print-ready='1']")).to_have_count(1)
        expect(hand.get_by_test_id("print-entry")).to_have_count(1)
        expect(hand.get_by_test_id("print-entry")).to_contain_text("Brisk, kind")
        expect(hand.get_by_test_id("print-page")).not_to_contain_text("owed money")
        hand.emulate_media(media="print")
        assert hand.get_by_test_id("print-now").is_hidden()                        # app chrome isn't printed
        dm.get_by_test_id("print-version").select_option("gm")
        with ctx.expect_page() as popup:
            dm.get_by_test_id("print-kind-btn").click()
        gm = popup.value
        expect(gm.locator("[data-print-ready='1']")).to_have_count(1)
        expect(gm.get_by_test_id("print-page")).to_contain_text("owed money")
        expect(gm.get_by_test_id("print-page")).to_contain_text("Secret")
        browser.close()


def test_phase5_exit_render_play_print_export_back_up_and_restore(server, tmp_path):
    """T5.12: the DM renders the demo recipe from the app, imports it, plays its playlist, prints a handout
    for the players, exports the scene and takes a backup. A player on a phone hears the track, reads and
    prints the handout and rolls from their sheet. The backup restores into empty folders, and a server
    started on them has the campaign, the character, the scene and its playlist."""
    from mapgen.export import uvtt_problems
    from dmsuite import backup as B
    from dmsuite.server.config import Settings
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm = browser.new_context().new_page()
        dm.goto(server.url)
        dm.get_by_test_id("username").fill("dungeonmaster")
        dm.get_by_test_id("password").fill("correct horse")
        dm.get_by_test_id("submit").click()
        dm.get_by_test_id("add-lantern-road-demo").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        open_screen(dm)
        dm.get_by_test_id("invite-make").click()
        expect(dm.get_by_test_id("invite-url")).to_have_value(re.compile("/#/invite/"))
        link = dm.get_by_test_id("invite-url").input_value()

        # a player joins on a phone and makes a character
        phone_ctx = browser.new_context(**PHONE)
        ph = phone_ctx.new_page()
        ph.goto(link)
        ph.get_by_test_id("username").fill("aria")
        ph.get_by_test_id("password").fill("hunter2hunter2")
        ph.get_by_test_id("submit").click()
        ph.get_by_test_id("campaign-link").click()
        expect(ph.get_by_test_id("status")).to_have_text("open")
        make_fighter(ph, "Aria")

        # the DM renders the cellar from its recipe, imports it, and plays the scene's playlist
        row = dm.get_by_test_id("recipe-row").filter(has_text="old_cellar.map.yaml")
        row.get_by_test_id("render-draft").click()
        expect(row.get_by_test_id("render-state")).to_be_visible()
        expect(row.get_by_test_id("render-state")).to_have_count(0, timeout=120_000)
        expect(row.get_by_test_id("render-error")).to_have_count(0)
        row.get_by_test_id("library-import").click()
        expect(dm.get_by_test_id("scene-row")).to_have_count(1)
        open_screen(dm)
        dm.get_by_test_id("audio-open").click()
        dm.get_by_test_id("audio-lib-row").filter(has_text="night_wind.wav").get_by_test_id("audio-add").click()
        expect(dm.get_by_test_id("playlist-row")).to_have_count(1)
        dm.get_by_test_id("playlist-play").click()
        expect(dm.get_by_test_id("audio-now")).to_have_text("night_wind.wav")

        # the player hears it, with no file name on the page
        expect(ph.get_by_test_id("audio-player")).to_be_visible()
        if ph.get_by_test_id("audio-enable").count():
            ph.get_by_test_id("audio-enable").click()
        expect(ph.get_by_test_id("audio-status")).to_have_text("playing")
        assert "night_wind" not in ph.content()
        fits_a_phone(ph, "the table with music")

        # the DM reveals Mira and prints the players' handout: what they see, not her secret
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="Mira Holloway").click()
        dm.get_by_test_id("codex-toggle").click()
        expect(dm.get_by_test_id("codex-toggle")).to_have_text("Hide")
        dm.get_by_test_id("print-version").select_option("players")
        with dm.context.expect_page() as popup:
            dm.get_by_test_id("print-entry-btn").click()
        hand = popup.value
        expect(hand.locator("[data-print-ready='1']")).to_have_count(1)
        expect(hand.get_by_test_id("print-entry")).to_contain_text("Brisk, kind")
        expect(hand.get_by_test_id("print-page")).not_to_contain_text("owed money")

        # the player reads it on the phone and prints it there too
        ph.get_by_test_id("tab-codex").click()
        ph.get_by_test_id("codex-row").filter(has_text="Mira Holloway").click()
        expect(ph.get_by_test_id("codex-entry")).to_contain_text("Brisk, kind")
        fits_a_phone(ph, "the handout")
        with phone_ctx.expect_page() as popup:
            ph.get_by_test_id("print-entry-btn").click()
        mine = popup.value
        expect(mine.get_by_test_id("print-entry")).to_contain_text("Brisk, kind")
        expect(mine.get_by_test_id("print-page")).not_to_contain_text("owed money")
        mine.close()

        # and rolls from the sheet
        ph.get_by_test_id("tab-characters").click()
        ph.get_by_test_id("char-row").filter(has_text="Aria").click()
        ph.get_by_test_id("skill-athletics").click()
        ph.get_by_test_id("tab-table").click()
        expect(ph.get_by_test_id("log-line").filter(has_text="Athletics")).to_have_count(1)
        expect(dm.get_by_test_id("log-line").filter(has_text="Athletics")).to_have_count(1)

        # the DM exports the scene: a Universal VTT file Foundry's importer accepts
        dm.get_by_test_id("tab-table").click()
        with dm.expect_download() as dl:
            dm.get_by_test_id("scene-row").first.get_by_test_id("scene-export").click()
        d = json.loads(Path(dl.value.path()).read_text(encoding="utf-8"))
        assert uvtt_problems(d) == [] and len(d["portals"]) == 1
        browser.close()

    # a backup while the server runs, restored into empty folders
    settings = Settings(data_dir=server.data_dir, campaign_roots=[server.campaigns], _env_file=None)
    notes: list[str] = []
    arc = B.backup(settings, tmp_path / "backups", notes=notes)
    assert os.name == "nt" or arc.stat().st_mode & 0o777 == 0o600
    with pytest.raises(B.BackupError, match="server is running"):
        B.restore(arc, server.data_dir, force=True)
    report = B.restore(arc, tmp_path / "restored" / "data", packs_to=tmp_path / "restored" / "campaigns")
    assert any("restored" in line for line in report), report
    again = Server(tmp_path / "restored" / "data", free_port(), tmp_path / "restored" / "campaigns")
    again.start()
    try:
        h = {"Authorization": "Bearer " + httpx.post(f"{again.url}/api/auth/login",
                                                     json={"username": "dungeonmaster", "password": "correct horse"}).json()["token"]}
        camps = httpx.get(f"{again.url}/api/campaigns", headers=h).json()
        assert [c["title"] for c in camps] == ["Lantern Road (demo)"]
        cid = camps[0]["id"]
        assert [c["name"] for c in httpx.get(f"{again.url}/api/campaigns/{cid}/characters", headers=h).json()] == ["Aria"]
        scenes = httpx.get(f"{again.url}/api/campaigns/{cid}/scenes", headers=h).json()
        assert len(scenes) == 1
        tracks = httpx.get(f"{again.url}/api/campaigns/{cid}/scenes/{scenes[0]['id']}/playlist", headers=h).json()["tracks"]
        assert tracks == ["audio/night_wind.wav"]
        mira = httpx.get(f"{again.url}/api/campaigns/{cid}/codex/mira_holloway", headers=h).json()
        assert mira["revealed"] is True                                        # the reveal came back too
    finally:
        again.stop()


def test_phase6_fixes(server):
    """T6.1-T6.7 in the browser: the sidebar's add buttons keep their size, initiative can be typed, the
    advantage switch applies to a sheet roll and resets, an attack's damage rolls from the log, and an
    encounter's loot survives the editor."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()

        # T6.4: the add-token buttons are full size, and a scene's name isn't cut to a letter
        dm.get_by_test_id("add-monster-q").fill("goblin")
        goblin = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        expect(goblin).to_be_visible()
        for b in dm.get_by_test_id("add-pc").all() + [goblin]:
            box = b.bounding_box()
            assert box["width"] >= 40 and box["height"] >= 14, box
        name = dm.get_by_test_id("scene-row").first.locator("button.name")
        assert name.bounding_box()["width"] >= 120

        # T6.5: the player types Aria's number once; the DM types the goblin's and then changes Aria's
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        expect(dm.get_by_test_id("token")).to_have_count(1)
        goblin.click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)
        mine = p1.get_by_test_id("init-entry").filter(has_text="Aria")
        mine.get_by_test_id("init-num").click()
        mine.get_by_test_id("init-set-input").fill("17")
        mine.get_by_test_id("init-set-input").press("Enter")
        expect(dm.get_by_test_id("init-entry").filter(has_text="Aria").get_by_test_id("init-num")).to_have_text("17")
        expect(mine.get_by_test_id("init-num")).to_have_count(0)            # typed once, like a roll
        expect(p1.locator("[data-testid=initiative] .error")).to_have_count(0)   # Enter then blur sent once (F2)
        expect(dm.get_by_test_id("log-line").filter(has_text="Aria: initiative 17 (typed)")).to_have_count(1)   # F9
        gob = dm.get_by_test_id("init-entry").filter(has_text="Goblin")
        gob.get_by_test_id("init-num").click()
        gob.get_by_test_id("init-set-input").fill("9")
        gob.get_by_test_id("init-set-input").press("Enter")
        expect(gob.get_by_test_id("init-num")).to_have_text("9")
        gob.get_by_test_id("init-num").click()                                # Escape cancels (F2)
        gob.get_by_test_id("init-set-input").fill("3")
        gob.get_by_test_id("init-set-input").press("Escape")
        gob.get_by_test_id("init-num").click()                                # an empty field changes nothing (F1)
        gob.get_by_test_id("init-set-input").fill("")
        gob.get_by_test_id("init-set-input").press("Enter")
        dm.wait_for_timeout(500)
        expect(gob.get_by_test_id("init-num")).to_have_text("9")
        expect(p1.get_by_test_id("init-entry").first).to_contain_text("Aria")      # 17 goes before 9

        # T6.6: advantage on a sheet roll, then the switch goes back to normal
        p1.get_by_test_id("roll-mode-adv").click()
        expect(p1.get_by_test_id("roll-mode-adv")).to_have_attribute("aria-pressed", "true")
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        p1.get_by_test_id("skill-athletics").click()
        expect(p1.get_by_test_id("roll-mode-normal")).to_have_attribute("aria-pressed", "true")
        p1.get_by_test_id("tab-table").click()
        expect(dm.get_by_test_id("log-line").filter(has_text="Athletics").last).to_contain_text("2d20kh1")

        # T6.7: the DM rolls a goblin's scimitar from its stat block; the log offers its damage, once
        dm.locator("label", has_text="secret").locator("input").uncheck()
        dm.get_by_test_id("tab-compendium").click()
        dm.get_by_test_id("comp-search").fill("goblin")
        expect(dm.get_by_test_id("comp-hit").first).to_contain_text("Goblin")
        dm.get_by_test_id("comp-hit").first.click()
        expect(dm.get_by_test_id("statblock")).to_contain_text("Nimble Escape")
        dm.get_by_test_id("attack-Scimitar").click()
        dm.get_by_test_id("tab-table").click()
        card = dm.get_by_test_id("roll-card").filter(has_text="Scimitar attack").last
        expect(card.get_by_test_id("card-damage")).to_have_text(re.compile(r"^(Critical damage|Damage)$"))
        expect(p1.get_by_test_id("roll-card").filter(has_text="Scimitar attack").last.get_by_test_id("card-damage")).to_have_count(0)
        card.get_by_test_id("card-damage").click()
        expect(card.get_by_test_id("card-damage-rolled")).to_be_visible()
        dmg = dm.get_by_test_id("roll-card").filter(has_text="Scimitar damage").last
        expect(dmg).to_contain_text("slashing")

        # T6.1: loot typed in the encounter editor is still there after a save and a reopen
        dm.get_by_test_id("tab-encounters").click()
        dm.get_by_test_id("enc-name").fill("Ford Ambush")
        dm.get_by_test_id("enc-search").fill("goblin")
        dm.get_by_test_id("enc-hit").first.click()
        dm.get_by_test_id("enc-loot").fill("12 gp\na silver locket")
        dm.get_by_test_id("enc-save").click()
        expect(dm.get_by_test_id("enc-row").filter(has_text="Ford Ambush")).to_have_count(1)
        dm.get_by_test_id("enc-new").click()
        expect(dm.get_by_test_id("enc-loot")).to_have_value("")
        dm.get_by_test_id("enc-row").filter(has_text="Ford Ambush").click()
        expect(dm.get_by_test_id("enc-loot")).to_have_value("12 gp\na silver locket")
        browser.close()



# --- Phase 6.2a: look and layout (T6.8-T6.11) ---------------------------------------------------------
def open_screen(pg):
    """The rules, tables, names, weather, audio and invites live in the Screen drawer (T6.10)."""
    btn = pg.get_by_test_id("screen-open")
    if btn.get_attribute("aria-expanded") != "true":
        btn.click()
    expect(pg.get_by_test_id("screen-drawer")).to_be_visible()


def close_screen(pg):
    btn = pg.get_by_test_id("screen-open")
    if btn.get_attribute("aria-expanded") == "true":
        btn.click()
    expect(pg.get_by_test_id("screen-drawer")).to_be_hidden()


def unnamed_fields(pg) -> list[str]:
    """Visible inputs, selects and textareas with no accessible name: a placeholder doesn't count (T6.9)."""
    return pg.evaluate("""() => [...document.querySelectorAll('input, select, textarea')]
        .filter(e => e.type !== 'hidden' && e.getClientRects().length && getComputedStyle(e).visibility !== 'hidden')
        .filter(e => !((e.getAttribute('aria-label') || '').trim() || e.getAttribute('aria-labelledby')
                       || [...(e.labels || [])].some(l => l.textContent.trim()) || (e.title || '').trim()))
        .map(e => `${e.tagName.toLowerCase()}[${e.dataset.testid || e.placeholder || e.type}]`)""")


def brass_buttons_per_panel(pg) -> list:
    """Panels holding more than one filled gold button: each area has at most one primary (P6-D7)."""
    return pg.evaluate("""() => {
        const brass = getComputedStyle(document.documentElement).getPropertyValue('--brass').trim();
        const probe = document.createElement('div'); probe.style.color = brass; document.body.append(probe);
        const rgb = getComputedStyle(probe).color; probe.remove();
        return [...document.querySelectorAll('.panel, [data-testid=map-tools]')]
          .filter(p => p.getClientRects().length)
          .map(p => [p.dataset.testid || p.className, [...p.querySelectorAll('button')]
                     .filter(b => b.getClientRects().length && getComputedStyle(b).backgroundColor === rgb)
                     .map(b => b.innerText.trim())])
          .filter(([_, bs]) => bs.length > 1); }""")


def on_screen(pg, loc, what):
    box = loc.bounding_box()
    vp = pg.viewport_size
    assert box, f"{what} isn't drawn"
    assert box["y"] >= 0 and box["y"] + box["height"] <= vp["height"] + 0.5, f"{what} is off screen: {box}"
    assert box["x"] >= 0 and box["x"] + box["width"] <= vp["width"] + 0.5, f"{what} is off screen: {box}"


def no_page_scroll(pg, where):
    got = pg.evaluate("() => [window.scrollY, document.documentElement.scrollHeight, window.innerHeight]")
    assert got[0] == 0 and got[1] <= got[2], f"{where}: the page scrolls ({got})"


def type_initiative(dm, name, n):
    row = dm.get_by_test_id("init-entry").filter(has=dm.locator(".who", has_text=re.compile(f"^{name}$")))
    row.get_by_test_id("init-num").click()
    row.get_by_test_id("init-set-input").fill(str(n))
    row.get_by_test_id("init-set-input").press("Enter")
    expect(row.get_by_test_id("init-num")).to_have_text(str(n))


def test_phase6_look(server):
    """T6.8-T6.11: labelled fields, tabs and toggles, one gold button per area; the DM's table at 1440x900
    in combat with the map, the current turn, the log and the dice on one screen; a roll toast on any tab;
    and a "your turn" banner and title, on a desktop and on a phone."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        for pg in (dm, p1):
            pg.set_viewport_size({"width": 1440, "height": 900})
        make_fighter(p1, "Aria")
        ph = browser.new_context(**PHONE).new_page()                      # Bram, on his phone
        ph.goto(server.url)
        ph.get_by_test_id("username").fill("bram")
        ph.get_by_test_id("password").fill("hunter2hunter2")
        ph.get_by_test_id("submit").click()
        ph.get_by_test_id("campaign-link").click()
        expect(ph.get_by_test_id("status")).to_have_text("open")
        make_fighter(ph, "Bram")
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        for name in ("Aria", "Bram"):
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(3)

        # T6.9: tabs are tabs, tools are toggles, and every field has a name
        tabs = dm.get_by_role("tablist", name="Campaign")
        expect(tabs.get_by_role("tab")).to_have_count(7)
        expect(dm.get_by_test_id("tab-table")).to_have_attribute("aria-selected", "true")
        expect(dm.get_by_test_id("tab-codex")).to_have_attribute("aria-selected", "false")
        expect(dm.get_by_test_id("tool-move")).to_have_attribute("aria-pressed", "true")
        dm.get_by_test_id("tool-ruler").click()
        expect(dm.get_by_test_id("tool-ruler")).to_have_attribute("aria-pressed", "true")
        expect(dm.get_by_test_id("tool-move")).to_have_attribute("aria-pressed", "false")
        dm.get_by_test_id("tool-move").click()
        token(dm, "Goblin").click()                                       # the token panel's fields too
        token(p1, "Aria").click()
        for pg, who in ((dm, "the DM"), (p1, "a player")):
            assert not unnamed_fields(pg), f"{who}'s table: {unnamed_fields(pg)}"
            assert not brass_buttons_per_panel(pg), f"{who}'s table: {brass_buttons_per_panel(pg)}"
            open_screen(pg)
            assert not unnamed_fields(pg), f"{who}'s table with the screen open: {unnamed_fields(pg)}"
            pg.get_by_test_id("screen-open").click()
            expect(pg.get_by_test_id("screen-drawer")).to_be_hidden()
            pg.get_by_test_id("tab-characters").click()
            expect(pg.get_by_test_id("tab-characters")).to_have_attribute("aria-selected", "true")
            pg.get_by_test_id("char-row").filter(has_text="Aria").click()
            expect(pg.get_by_test_id("sheet-ac")).to_contain_text("16")
            assert not unnamed_fields(pg), f"{who}'s sheet: {unnamed_fields(pg)}"
            assert not brass_buttons_per_panel(pg), f"{who}'s sheet: {brass_buttons_per_panel(pg)}"
        dm.get_by_test_id("tab-encounters").click()
        dm.get_by_test_id("enc-search").fill("goblin")
        dm.get_by_test_id("enc-hit").first.click()
        assert not unnamed_fields(dm), f"the encounters screen: {unnamed_fields(dm)}"
        for pg in (dm, p1):
            pg.get_by_test_id("tab-table").click()

        # T6.11: a roll from the sheet shows its toast there, to the roller only, and it goes away
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        p1.get_by_test_id("skill-athletics").click()
        toast = p1.get_by_test_id("roll-toast")
        expect(toast).to_be_visible()
        expect(toast).to_contain_text(re.compile("athletics", re.I))
        expect(toast.get_by_test_id("roll-toast-total")).to_have_text(re.compile(r"^-?\d+$"))
        expect(toast).to_contain_text(re.compile(r"1d20 \[\d+\]"))
        expect(p1.get_by_test_id("roll-toasts")).to_have_attribute("aria-live", "polite")
        on_screen(p1, toast, "the roll toast")
        expect(dm.get_by_test_id("roll-toast")).to_have_count(0)            # not the DM's roll
        expect(toast).to_be_hidden(timeout=10000)
        p1.get_by_test_id("tab-table").click()

        # a natural 20 or 1 is named in words: roll plain d20s until one comes up (0.9^150 that none does)
        p1.get_by_test_id("dice-input").fill("d20")
        p1.get_by_test_id("dice-label").fill("luck")
        seen = None
        for i in range(150):
            if i and i % 28 == 0:
                # the server takes at most 30 commands per user per 10 s (ws.RATE); an unlucky run of 30 plain
                # rolls hit it and the 31st was refused with "slow down", so let the window pass
                p1.wait_for_timeout(10_500)
            p1.get_by_test_id("dice-roll").click()
            t = p1.get_by_test_id("roll-toast").last
            expect(t).to_have_attribute("data-n", str(i + 2))             # the sheet's roll was toast 1
            text = t.inner_text()
            nat = int(re.search(r"1d20 \[(\d+)\]", text).group(1))
            assert ("natural 20" in text) == (nat == 20) and ("natural 1" in text) == (nat == 1), text
            if nat in (1, 20):
                seen = nat
                break
        assert seen, "no natural 20 or 1 in 150 rolls"

        # combat: typed numbers put Aria first and Bram second
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(3)
        for name, n in (("Aria", 20), ("Bram", 15), ("Goblin", 10)):
            type_initiative(dm, name, n)
        dm.get_by_test_id("init-start").click()

        # T6.10: the DM's rows carry HP, AC and conditions; a player's don't
        gob = dm.get_by_test_id("init-entry").filter(has_text="Goblin")
        expect(gob.get_by_test_id("init-hp")).to_have_text(re.compile(r"7\s*/\s*7"))
        expect(gob.get_by_test_id("init-ac")).to_contain_text("15")
        expect(p1.get_by_test_id("init-hp")).to_have_count(0)
        expect(p1.get_by_test_id("init-ac")).to_have_count(0)

        # T6.11: Aria's up: her banner and title, not Bram's
        expect(p1.get_by_test_id("turn-banner")).to_contain_text("Aria")
        expect(p1).to_have_title(re.compile(r"^Your turn"))
        expect(ph.get_by_test_id("turn-banner")).to_have_count(0)
        assert not ph.title().startswith("Your turn")
        p1.get_by_test_id("tab-codex").click()                              # on any tab
        expect(p1.get_by_test_id("turn-banner")).to_be_visible()
        p1.get_by_test_id("tab-table").click()

        # the log names a player's one character
        p1.get_by_test_id("chat-input").fill("I keep my shield up.")
        p1.get_by_test_id("chat-send").click()
        line = dm.get_by_test_id("log-line").filter(has_text="I keep my shield up.")
        expect(line.get_by_test_id("log-who")).to_contain_text("Aria")

        # T6.10: at 1440x900 everything for a turn is on one screen, for the DM and for Aria
        for pg, who in ((dm, "the DM"), (p1, "Aria")):
            pg.evaluate("() => window.scrollTo(0, 0)")
            on_screen(pg, pg.get_by_test_id("map"), f"{who}: the map")
            on_screen(pg, pg.locator("[data-testid=init-entry][aria-current=true]"), f"{who}: the current turn")
            on_screen(pg, pg.get_by_test_id("log-line").last, f"{who}: the last log line")
            on_screen(pg, pg.get_by_test_id("dice-input"), f"{who}: the dice box")
            no_page_scroll(pg, who)
            mb = pg.get_by_test_id("map").bounding_box()
            assert mb["height"] >= 500, f"{who}: the map is only {mb['height']} px tall"
        mb = dm.get_by_test_id("map").bounding_box()
        assert mb["width"] >= 700, f"the DM's map is only {mb['width']} px wide"
        dm.get_by_test_id("rail-fold").click()                               # the DM's tools fold away
        expect(dm.get_by_test_id("scene-panel")).to_be_hidden()
        assert dm.get_by_test_id("map").bounding_box()["width"] > mb["width"] + 150
        dm.get_by_test_id("rail-fold").click()
        expect(dm.get_by_test_id("scene-panel")).to_be_visible()

        # Aria ends her turn from the banner; Bram's phone says it's his
        p1.get_by_test_id("turn-end").click()
        expect(p1.get_by_test_id("turn-banner")).to_have_count(0)
        expect(p1).not_to_have_title(re.compile(r"^Your turn"))
        banner = ph.get_by_test_id("turn-banner")
        expect(banner).to_contain_text("Bram")
        expect(ph).to_have_title(re.compile(r"^Your turn"))
        on_screen(ph, banner, "the phone's turn banner")
        fits_a_phone(ph, "the table on Bram's turn")
        ph.get_by_test_id("tab-characters").click()
        ph.get_by_test_id("char-row").filter(has_text="Bram").click()
        ph.get_by_test_id("skill-athletics").click()
        t = ph.get_by_test_id("roll-toast")
        expect(t).to_be_visible()
        expect(t).to_contain_text(re.compile("athletics", re.I))
        on_screen(ph, t, "the phone's roll toast")
        on_screen(ph, banner, "the phone's turn banner on the sheet")
        fits_a_phone(ph, "the sheet with a toast")
        ph.get_by_test_id("turn-end").click()
        expect(ph.get_by_test_id("turn-banner")).to_have_count(0)
        expect(dm.locator("[data-testid=init-entry][aria-current=true]")).to_contain_text("Goblin")
        browser.close()


def test_phase6_look_review(server):
    """Review L1, L11, L14, L15: the GM's Roll for monsters doesn't toast, Escape closes the Screen drawer,
    a player's copy of the GM's attack isn't marked GM-only, and news on the table marks the Table tab."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        goblin = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        goblin.click()
        expect(dm.get_by_test_id("token")).to_have_count(1)
        goblin.click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("init-add-all").click()
        dm.get_by_test_id("init-roll-monsters").click()
        expect(dm.get_by_test_id("log-line").filter(has_text="initiative")).to_have_count(2)
        expect(dm.get_by_test_id("roll-toast")).to_have_count(0)                       # L1

        open_screen(dm)
        dm.keyboard.press("Escape")                                                     # L11
        expect(dm.get_by_test_id("screen-drawer")).to_be_hidden()

        p1.get_by_test_id("tab-codex").click()                                          # L15
        dm.get_by_test_id("chat-input").fill("The goblins grin.")
        dm.get_by_test_id("chat-send").click()
        expect(p1.get_by_test_id("unread")).to_have_text("1")
        p1.get_by_test_id("tab-table").click()
        expect(p1.get_by_test_id("unread")).to_have_count(0)
        expect(p1.get_by_test_id("log-line").last).to_be_in_viewport()                 # L13

        dm.locator("label", has_text="secret").locator("input").uncheck()               # L14
        dm.get_by_test_id("tab-compendium").click()
        dm.get_by_test_id("comp-search").fill("goblin")
        expect(dm.get_by_test_id("comp-hit").first).to_contain_text("Goblin")
        dm.get_by_test_id("comp-hit").first.click()
        dm.get_by_test_id("attack-Scimitar").click()
        line = p1.get_by_test_id("log-line").filter(has_text="Scimitar attack").last
        expect(line).to_be_visible()
        expect(line.locator(".tag", has_text="secret")).to_have_count(0)
        assert "private" not in (line.get_attribute("class") or "")
        browser.close()


def same_login(browser, pg, url, **ctx):
    """A second browser for the user logged in on `pg` (a phone or a tablet), opened at `url`."""
    page = browser.new_context(**ctx).new_page()
    page.goto(url)
    page.evaluate("t => localStorage.setItem('dmsuite.token', t)", pg.evaluate("() => localStorage.getItem('dmsuite.token')"))
    page.goto(url)
    page.reload()
    expect(page.get_by_test_id("status")).to_have_text("open")
    return page


def before_content(pg, loc):
    return loc.evaluate("e => getComputedStyle(e, '::before').content")


def test_phase6_polish(server):
    """T6.12-T6.15 and review L3, L9-L11: in-app confirms and the handout as a dialog; health, hidden tokens
    and hit or miss shown by more than colour; the phone's bottom bar, map shape and the DM's drawer, and a
    tablet's map height; the header, campaign cards, first-run guidance, the fog note, codex names in place of
    slugs, "No matches", the map library's file names and the level-up button."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        for pg in (dm, p1):
            pg.set_viewport_size({"width": 1440, "height": 900})

        # T6.15: the brand, a breadcrumb naming the campaign, and an account menu holding Log out
        expect(dm.get_by_test_id("brand")).to_be_visible()
        expect(dm.get_by_test_id("crumb-campaign")).to_have_text("Lantern Road (demo)")
        expect(dm.get_by_test_id("logout")).to_have_count(0)
        dm.get_by_test_id("account").click()
        expect(dm.get_by_test_id("account-menu")).to_be_visible()
        expect(dm.get_by_test_id("logout")).to_be_visible()
        dm.keyboard.press("Escape")
        expect(dm.get_by_test_id("account-menu")).to_have_count(0)

        # the first-run card: no map yet, two players joined, no characters
        guide = dm.get_by_test_id("no-scene")
        expect(guide).to_contain_text("Import a map")
        expect(guide.get_by_test_id("firstrun-invite")).to_have_class(re.compile(r"\bdone\b"))
        expect(guide.get_by_test_id("firstrun-map")).not_to_have_class(re.compile(r"\bdone\b"))
        guide.get_by_test_id("firstrun-invite-open").click()
        expect(dm.get_by_test_id("screen-drawer")).to_be_visible()
        expect(dm.get_by_test_id("invite-make")).to_be_focused()
        close_screen(dm)
        expect(p1.get_by_test_id("no-scene")).to_contain_text("hasn't put a map on the table")

        # L11: arrow keys move along the tabs, and only the selected tab is in the Tab order
        dm.get_by_test_id("tab-table").focus()
        dm.keyboard.press("ArrowRight")
        expect(dm.get_by_test_id("tab-sessions")).to_have_attribute("aria-selected", "true")
        expect(dm.get_by_test_id("tab-sessions")).to_be_focused()
        expect(dm.get_by_test_id("tab-table")).to_have_attribute("tabindex", "-1")
        expect(dm.get_by_role("tabpanel")).to_have_attribute("aria-labelledby", "ctab-sessions")
        dm.keyboard.press("End")
        expect(dm.get_by_test_id("tab-compendium")).to_have_attribute("aria-selected", "true")
        dm.get_by_test_id("comp-search").fill("zzzzqqq")                       # T6.15: an empty search says so
        expect(dm.get_by_test_id("comp-no-matches")).to_contain_text("No matches")
        dm.get_by_test_id("tab-compendium").focus()
        dm.keyboard.press("Home")
        expect(dm.get_by_test_id("tab-table")).to_have_attribute("aria-selected", "true")

        # L3: a character made while Aria sits at the table names its player's lines
        make_fighter(p1, "Aria")
        make_fighter(p2, "Corvin")
        p2.get_by_test_id("chat-input").fill("Corvin, at your service.")
        p2.get_by_test_id("chat-send").click()
        expect(p1.get_by_test_id("log-line").filter(has_text="at your service").get_by_test_id("log-who")).to_contain_text("Corvin")

        # the map library shows file names, with the path on hover
        row = dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt")
        expect(row).not_to_contain_text("maps/")
        expect(row.locator("[title*='maps/']")).to_have_count(1)
        row.get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        for name in ("Aria", "Corvin"):
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        gob = dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$"))
        gob.click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        dm.get_by_test_id("add-hidden").check()
        gob.click()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        dm.get_by_test_id("add-hidden").uncheck()

        # T6.15: a player under total fog is told why the map is dark
        dm.get_by_test_id("tool-fog").click()
        dm.get_by_test_id("fog-on").check()
        expect(p1.get_by_test_id("fog-note")).to_contain_text("hasn't revealed")
        expect(dm.get_by_test_id("fog-note")).to_have_count(0)
        dm.get_by_test_id("fog-on").uncheck()
        expect(p1.get_by_test_id("fog-note")).to_have_count(0)
        dm.get_by_test_id("tool-move").click()

        # T6.13: a hidden token has a mark, not only a fade; bloodied and down have shapes, for both sides
        expect(token(dm, "Goblin 2").get_by_test_id("hidden-mark")).to_have_count(1)
        expect(token(dm, "Goblin").get_by_test_id("hidden-mark")).to_have_count(0)
        token(dm, "Goblin").click()
        dm.get_by_test_id("tp-amount").fill("4")
        dm.get_by_test_id("tp-damage").click()
        for pg in (dm, p1):
            expect(token(pg, "Goblin")).to_have_attribute("data-health", "bloodied")
            expect(token(pg, "Goblin").get_by_test_id("health-mark")).to_have_count(1)
        expect(token(dm, "Aria").get_by_test_id("health-mark")).to_have_count(0)

        # hit and miss carry a mark as well as a colour
        token(p1, "Aria").click()
        p1.get_by_test_id("qa-target").select_option("Goblin")
        p1.get_by_test_id("qa-atk-longsword").click()
        verdict = p1.get_by_test_id("roll-card").last.get_by_test_id("card-verdict")
        expect(verdict).to_have_text(re.compile(r"^(hit|miss)$"))
        assert before_content(p1, verdict) in ('"✓ "', '"✗ "'), before_content(p1, verdict)

        # T6.12: removing a token asks in the page; Escape says no and gives the focus back
        token(dm, "Goblin 2").click()
        dm.get_by_test_id("tp-delete").click()
        dialog = dm.get_by_test_id("confirm-dialog")
        expect(dialog).to_be_visible()
        expect(dialog).to_contain_text("Remove Goblin 2?")
        dm.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        expect(dm.get_by_test_id("tp-delete")).to_be_focused()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        dm.get_by_test_id("tp-delete").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        dm.get_by_test_id("tool-draw").click()                                   # Clear all asks too
        dm.get_by_role("button", name="Clear all").click()
        expect(dialog).to_be_visible()
        dm.get_by_test_id("confirm-cancel").click()
        expect(dialog).to_be_hidden()
        dm.get_by_test_id("tool-move").click()

        # T6.12: the handout is a dialog with its text; Escape and the backdrop close it, focus comes back
        p1.get_by_test_id("chat-input").focus()
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="A Posted Notice").click()
        dm.get_by_test_id("codex-toggle").click()
        dm.get_by_test_id("codex-show").click()
        modal = p1.get_by_test_id("handout-modal")
        expect(modal).to_be_visible()
        assert modal.evaluate("e => e.tagName === 'DIALOG' && e.open")
        expect(modal.get_by_test_id("handout-text")).to_have_text("Nailed to the inn door.")
        expect(p1.get_by_test_id("handout-close")).to_be_focused()
        p1.keyboard.press("Escape")
        expect(modal).to_have_count(0)
        expect(p1.get_by_test_id("chat-input")).to_be_focused()
        dm.get_by_test_id("codex-show").click()
        expect(p1.get_by_test_id("handout-modal")).to_be_visible()
        p1.mouse.click(8, 450)                                                    # the backdrop
        expect(p1.get_by_test_id("handout-modal")).to_have_count(0)
        expect(p2.get_by_test_id("handout-modal")).to_be_visible()
        p2.get_by_test_id("handout-close").click()
        expect(p2.get_by_test_id("handout-modal")).to_have_count(0)

        # T6.15: the codex names secrets by their first words, and links and backlinks by title
        dm.get_by_test_id("codex-row").filter(has_text="Mira Holloway").click()
        entry = dm.get_by_test_id("codex-entry")
        secret = dm.locator("[data-testid^='codex-secret-']").first
        expect(secret).to_contain_text("Reveal secret 1")
        expect(secret).to_contain_text("She knows the wagon driver")
        expect(secret).not_to_contain_text(re.compile(r"\bs[0-9a-f]{8}\b"))
        expect(entry).not_to_contain_text(re.compile(r"\bs[0-9a-f]{8}\b"))
        expect(entry.locator(".md a").first).to_have_text("The Crossroads Inn")
        expect(dm.get_by_test_id("codex-backlinks")).to_have_text("Linked from: The Crossroads Inn")
        expect(entry).not_to_contain_text("crossroads_inn")

        # a session plan's [[links]] show their titles
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("Smoke over the Cottages")
        dm.get_by_test_id("session-create").click()
        dm.get_by_test_id("plan-edit").click()
        text = dm.get_by_test_id("plan-text").input_value()
        dm.get_by_test_id("plan-text").fill(text + "\nAsk [[mira_holloway]] about it.\n")
        assert "monospace" in dm.get_by_test_id("plan-text").evaluate("e => getComputedStyle(e).fontFamily")   # the raw file
        dm.get_by_test_id("plan-save").click()
        expect(dm.get_by_test_id("plan-notes")).to_contain_text("Ask Mira Holloway about it.")
        # prose textareas are dark and not monospace (T6.15)
        dm.get_by_test_id("view-recap").click()
        recap = dm.get_by_test_id("recap-text")
        style = recap.evaluate("e => [getComputedStyle(e).backgroundColor, getComputedStyle(e).fontFamily]")
        assert style[0] != "rgb(255, 255, 255)" and "monospace" not in style[1], style

        # the level-up button says it's the GM's call when the level isn't due
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        p1.get_by_test_id("lvl-start").click()
        expect(p1.get_by_test_id("lvl-not-due")).to_be_visible()
        expect(p1.get_by_test_id("lvl-apply")).to_contain_text("anyway")
        p1.get_by_test_id("tab-table").click()

        # the campaign cards: the role and the players; the folder for the DM only
        p2.get_by_test_id("brand").click()
        card = p2.get_by_test_id("campaign-link")
        expect(card).to_contain_text("Lantern Road (demo)")
        expect(card).to_contain_text("You play")
        expect(card.get_by_test_id("campaign-players")).to_contain_text("aria, bram")
        expect(card.locator(".folder")).to_have_count(0)
        dm.get_by_test_id("account").click()
        dm.get_by_test_id("account-menu").get_by_role("link", name="Your campaigns").click()
        expect(dm.get_by_test_id("campaign-link")).to_contain_text("You run it")
        expect(dm.get_by_test_id("campaign-link").locator(".folder")).to_contain_text("lantern_road")
        dm.get_by_test_id("campaign-link").click()
        expect(dm.get_by_test_id("status")).to_have_text("open")
        p2.get_by_test_id("campaign-link").click()
        expect(p2.get_by_test_id("status")).to_have_text("open")

        # T6.14, L10: a tablet keeps the map tall, with the DM's tools in a drawer
        tab = same_login(browser, dm, dm.url, viewport={"width": 900, "height": 1100})
        expect(tab.get_by_test_id("map-image")).to_be_attached()
        expect(tab.get_by_test_id("scene-panel")).to_be_hidden()
        no_page_scroll(tab, "the tablet")
        mb = tab.get_by_test_id("map").bounding_box()
        assert mb["height"] >= 450, f"the tablet's map is only {mb['height']} px tall"
        tab.get_by_test_id("rail-fold").click()
        expect(tab.get_by_test_id("scene-panel")).to_be_visible()
        assert tab.get_by_test_id("scene-panel").evaluate("e => getComputedStyle(e).position") == "fixed"
        tab.get_by_test_id("rail-close").click()
        expect(tab.get_by_test_id("scene-panel")).to_be_hidden()

        # T6.14: on a phone the DM's tools are a drawer too
        pdm = same_login(browser, dm, dm.url, **PHONE)
        expect(pdm.get_by_test_id("scene-panel")).to_be_hidden()
        fits_a_phone(pdm, "the DM's phone")
        pdm.get_by_test_id("rail-fold").click()
        expect(pdm.get_by_test_id("scene-panel")).to_be_visible()
        fits_a_phone(pdm, "the DM's phone with the drawer open")
        pdm.get_by_test_id("rail-close").click()
        expect(pdm.get_by_test_id("scene-panel")).to_be_hidden()

        # Corvin's player on a phone: a one-line header, tabs along the bottom, the map first and in its shape
        ph = same_login(browser, p2, p2.url, **PHONE)
        expect(ph.get_by_test_id("map-image")).to_be_attached()
        fits_a_phone(ph, "the phone's table")
        head = ph.locator("header").bounding_box()
        assert head["height"] <= 56, f"the phone's header is {head['height']} px tall"
        bar = ph.get_by_test_id("campaign-tabs").bounding_box()
        assert abs(bar["y"] + bar["height"] - 740) <= 1, f"the tabs aren't along the bottom: {bar}"
        m = ph.get_by_test_id("map").bounding_box()
        init = ph.get_by_test_id("initiative")
        log = ph.get_by_test_id("log").bounding_box()
        assert m["y"] < log["y"], "the map isn't first"
        assert m["width"] >= 340, f"the phone's map is {m['width']} px wide"
        img = ph.get_by_test_id("map-image")
        shape = float(img.get_attribute("width")) / float(img.get_attribute("height"))
        assert abs(m["width"] / m["height"] - shape) < 0.03, f"the map box {m} isn't the map's shape {shape:.3f}"
        on_screen(ph, ph.get_by_test_id("map"), "the phone's map")
        ph.get_by_test_id("tab-codex").click()                                    # the bar switches tabs
        expect(ph.get_by_test_id("tab-codex")).to_have_attribute("aria-selected", "true")
        ph.get_by_test_id("tab-table").click()

        # in combat, Corvin's turn: the banner, the map and a roll toast are all on the phone's screen
        dm.get_by_test_id("init-add-all").click()
        for name, n in (("Corvin", 20), ("Aria", 15), ("Goblin", 10)):
            type_initiative(dm, name, n)
        dm.get_by_test_id("init-start").click()
        expect(init).to_be_visible()
        banner = ph.get_by_test_id("turn-banner")
        expect(banner).to_contain_text("Corvin")
        ph.evaluate("() => window.scrollTo(0, 0)")
        ph.get_by_test_id("dice-roll").scroll_into_view_if_needed()
        ph.get_by_test_id("dice-roll").click()
        ph.evaluate("() => window.scrollTo(0, 0)")
        toast = ph.get_by_test_id("roll-toast")
        expect(toast).to_be_visible()
        on_screen(ph, toast, "the phone's roll toast")
        on_screen(ph, banner, "the phone's turn banner")
        on_screen(ph, ph.get_by_test_id("map"), "the phone's map in combat")
        tb = toast.bounding_box()
        assert tb["y"] + tb["height"] <= bar["y"] + 0.5, "the toast is under the tab bar"
        fits_a_phone(ph, "the phone in combat")
        dm.get_by_test_id("init-end").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(0)
        browser.close()


def test_phase6_polish_review(server):
    """Review P1: a handout shown to the table opens as the players' version on every screen, a co-DM's
    included, so its secret block never shows under the picture."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        open_screen(dm)
        # the box used to keep showing the last link, for another role and already used, until the new one came
        dm.route("**/invites", lambda route: (time.sleep(0.5), route.continue_()))
        old = dm.get_by_test_id("invite-url").input_value()
        dm.get_by_test_id("invite-role").select_option("codm")
        dm.get_by_test_id("invite-make").click()
        expect(dm.get_by_test_id("invite-url")).to_have_value(re.compile("/#/invite/"))
        link = dm.get_by_test_id("invite-url").input_value()
        assert link != old
        close_screen(dm)
        co = browser.new_context().new_page()
        co.goto(link)
        co.get_by_test_id("username").fill("cora")
        co.get_by_test_id("password").fill("hunter2hunter2")
        co.get_by_test_id("submit").click()
        co.get_by_test_id("campaign-link").click()
        expect(co.get_by_test_id("status")).to_have_text("open")

        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-row").filter(has_text="A Posted Notice").click()
        expect(dm.get_by_test_id("codex-entry")).to_contain_text("silver")          # the GM's own view has it
        dm.get_by_test_id("codex-toggle").click()
        dm.get_by_test_id("codex-show").click()
        for pg in (co, p1):
            expect(pg.get_by_test_id("handout-modal")).to_contain_text("Nailed to the inn door")
            expect(pg.get_by_test_id("handout-modal")).not_to_contain_text("silver")
        browser.close()



def make_caster(page, name, cls="wizard", level=3):
    """A spellcaster from the builder, its casting score at 16."""
    page.get_by_test_id("tab-characters").click()
    page.get_by_test_id("char-new").click()
    page.get_by_test_id("nc-name").fill(name)
    page.get_by_test_id("nc-class").select_option(cls)
    page.locator("label.field", has_text="Level").locator("input").fill(str(level))
    ability = {"wizard": "int", "cleric": "wis", "druid": "wis"}.get(cls, "cha")
    page.get_by_test_id("nc-method").select_option("own")
    for a in ("str", "dex", "con", "int", "wis", "cha"):
        page.get_by_test_id(f"nc-{a}").fill("16" if a == ability else "12")
    page.get_by_test_id("nc-create").click()
    expect(page.get_by_test_id("sheet-spells")).to_be_visible()


def add_spell(page, query, slug):
    if page.get_by_test_id("spell-add").get_attribute("open") is None:
        page.get_by_test_id("spell-add").locator("summary").click()
    page.get_by_test_id("spell-search").fill(query)
    page.get_by_test_id("spell-find").click()
    page.get_by_test_id(f"spell-add-{slug}").click()
    expect(page.locator(f"[data-testid=spell-row][data-slug={slug}]")).to_be_visible()


def test_phase6_sheet(server):
    """T6.16-T6.20: a wizard prepares spells and casts one with a higher slot, seeing the slot spent and the
    card in the log; a fighter spends Second Wind and a short rest gives it back; attunement stops at three;
    the GM grants inspiration and the player spends it; a poisoned fighter's attack rolls with disadvantage."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_caster(p2, "Bram", "wizard", 3)

        # T6.16: Bram adds two spells, prepares the levelled one, and sees the count against the limit
        expect(p2.get_by_test_id("spell-limit-wizard")).to_contain_text("prepared 0 of 6")
        add_spell(p2, "magic missile", "magic-missile")
        add_spell(p2, "fire bolt", "fire-bolt")
        expect(p2.get_by_test_id("spell-cast-magic-missile")).to_be_disabled()
        expect(p2.get_by_test_id("spell-why-magic-missile")).to_have_text("prepare it first")
        p2.get_by_test_id("spell-prep-magic-missile").check()
        expect(p2.get_by_test_id("spell-limit-wizard")).to_contain_text("prepared 1 of 6")
        expect(p2.get_by_test_id("spell-limit-wizard")).to_contain_text("cantrips 1 of 3")
        p2.get_by_test_id("spell-open-magic-missile").click()
        expect(p2.get_by_test_id("spell-card-dialog")).to_contain_text("three glowing darts")
        p2.get_by_test_id("spell-card-close").click()
        expect(p2.get_by_test_id("spell-card-dialog")).to_be_hidden()

        # T6.17: cast it with a level 2 slot; the slot is spent and one card reaches the log
        expect(p2.get_by_test_id("slots-2")).to_have_attribute("aria-label", "Level 2 slots: 2 of 2 free")
        p2.get_by_test_id("spell-cast-magic-missile").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_visible()
        p2.get_by_test_id("cast-slot-2").check()
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_hidden()
        expect(p2.get_by_test_id("slots-2")).to_have_attribute("aria-label", "Level 2 slots: 1 of 2 free")
        expect(p2.get_by_test_id("slots-1")).to_have_attribute("aria-label", "Level 1 slots: 4 of 4 free")
        for pg in (dm, p1):
            card = pg.get_by_test_id("roll-card").filter(has_text="Magic Missile")
            expect(card).to_have_count(1)
            expect(card).to_contain_text("Bram casts Magic Missile (level 2 slot)")
            expect(card).to_contain_text("force")

        # T6.18: Aria spends Second Wind; a short rest the DM calls gives it back on her open sheet
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(p1.get_by_test_id("res-left-second-wind")).to_have_text("1 of 1 left")
        p1.get_by_test_id("res-use-second-wind").click()
        expect(p1.get_by_test_id("res-left-second-wind")).to_have_text("0 of 1 left")
        expect(p1.get_by_test_id("res-use-second-wind")).to_be_disabled()
        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-row")).to_have_count(2)            # "All" picks only the rows loaded
        dm.get_by_test_id("party-all").click()
        dm.get_by_test_id("rest-short").click()
        expect(dm.get_by_test_id("rest-open")).to_be_visible()
        expect(p1.get_by_test_id("res-left-second-wind")).to_have_text("1 of 1 left")
        dm.get_by_test_id("rest-finish").click()
        dm.get_by_test_id("tab-table").click()
        expect(dm.get_by_test_id("log-note").filter(has_text="Aria uses Second Wind")).to_have_count(1)

        # T6.20: three attuned items, and the fourth is refused with the reason
        for i, item in enumerate(("Ring of warmth", "Cloak", "Wand", "Amulet")):
            p1.get_by_test_id("inv-new").fill(item)
            p1.get_by_test_id("inv-add").click()
            expect(p1.get_by_test_id(f"inv-attune-{i}")).to_be_visible()
        for i in range(3):
            p1.get_by_test_id(f"inv-attune-{i}").check()
            expect(p1.get_by_test_id("attuned-count")).to_contain_text(f"attuned {i + 1} of 3")
        p1.get_by_test_id("inv-attune-3").click()          # not check(): a quick refusal unticks it before that looks
        expect(p1.get_by_test_id("sheet-error")).to_contain_text("at most three")
        expect(p1.get_by_test_id("inv-attune-3")).not_to_be_checked()
        expect(p1.get_by_test_id("attuned-count")).to_contain_text("attuned 3 of 3")

        # inspiration: the DM grants it from Aria's sheet; her open sheet shows it and she spends it
        expect(p1.get_by_test_id("insp-state")).to_have_text("No inspiration")
        expect(p1.get_by_test_id("insp-grant")).to_have_count(0)                   # players can't grant it
        dm.get_by_test_id("tab-characters").click()
        dm.get_by_test_id("char-row").filter(has_text="Aria").click()
        dm.get_by_test_id("insp-grant").click()
        expect(dm.get_by_test_id("insp-state")).to_have_text("Inspired")
        expect(p1.get_by_test_id("insp-state")).to_have_text("Inspired")
        p1.get_by_test_id("insp-spend").click()
        expect(p1.get_by_test_id("insp-state")).to_have_text("No inspiration")
        dm.get_by_test_id("tab-table").click()
        expect(dm.get_by_test_id("log-note").filter(has_text="Aria spends inspiration")).to_have_count(1)

        # conditions on rolls: poisoned, Aria's attack button says so and rolls with disadvantage
        p1.get_by_test_id("cond-poisoned").check()
        expect(p1.get_by_test_id("atk-longsword")).to_contain_text("disadvantage")
        expect(p1.get_by_test_id("atk-longsword").locator(".why")).to_have_attribute("title", "disadvantage: poisoned")
        expect(p1.get_by_test_id("sheet-modes")).to_contain_text("Attacks: disadvantage: poisoned")
        expect(p1.get_by_test_id("skill-athletics")).to_be_visible()
        p1.get_by_test_id("atk-longsword").click()
        expect(dm.get_by_test_id("log-line").filter(has_text="Longsword attack").last).to_contain_text("2d20kl1")
        expect(p1.get_by_test_id("roll-mode-normal")).to_have_attribute("aria-pressed", "true")
        browser.close()


def test_phase6_sheet_review(server):
    """Review S1-S15: a wizard adds a racial cantrip that doesn't count against the list; Magic Missile names
    its darts; on a phone the character list folds to the open sheet, a stunned fighter's Str save says it
    fails, and a refused change shows its reason on the first screen."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_caster(p2, "Bram", "wizard", 3)

        # S1: a spell from a race is picked as such, tagged on the row, and leaves the cantrip count alone
        add_spell(p2, "fire bolt", "fire-bolt")
        p2.get_by_test_id("spell-source").select_option("race")
        add_spell(p2, "thaumaturgy", "thaumaturgy")
        expect(p2.get_by_test_id("spell-source-thaumaturgy")).to_contain_text("race")
        expect(p2.get_by_test_id("spell-limit-wizard")).to_contain_text("cantrips 1 of 3")
        expect(p2.get_by_test_id("spell-cast-thaumaturgy")).to_be_enabled()
        expect(p2.get_by_role("button", name="Cast Fire Bolt")).to_be_visible()      # S10: rows have names

        # S2: Magic Missile from a level 2 slot is four darts on one damage card
        p2.get_by_test_id("spell-source").select_option("class")
        add_spell(p2, "magic missile", "magic-missile")
        p2.get_by_test_id("spell-prep-magic-missile").check()
        p2.get_by_test_id("spell-cast-magic-missile").click()
        p2.get_by_test_id("cast-slot-2").check()
        p2.get_by_test_id("cast-go").click()
        expect(dm.get_by_test_id("roll-card").filter(has_text="Magic Missile")).to_contain_text("4 darts")

        # S12, S5, S4 on Aria's phone
        ph = same_login(browser, p1, p1.url, **PHONE)
        ph.get_by_test_id("tab-characters").click()
        ph.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(ph.get_by_test_id("char-new")).to_be_hidden()
        expect(ph.get_by_test_id("char-switch")).to_be_visible()
        sheet_top = ph.get_by_test_id("sheet").bounding_box()["y"]
        assert sheet_top < 300, f"the phone's sheet starts {sheet_top} px down"
        ph.get_by_test_id("char-switch").click()
        expect(ph.get_by_test_id("char-new")).to_be_visible()
        ph.get_by_test_id("char-row").filter(has_text="Aria").click()
        ph.get_by_test_id("cond-stunned").check()
        expect(ph.get_by_test_id("save-str")).to_contain_text("auto-fail")
        expect(ph.get_by_test_id("save-con")).not_to_contain_text("auto-fail")
        ph.get_by_test_id("cond-stunned").uncheck()
        for i, item in enumerate(("Ring", "Cloak", "Wand", "Amulet")):
            ph.get_by_test_id("inv-new").fill(item)
            ph.get_by_test_id("inv-add").click()
            expect(ph.get_by_test_id(f"inv-attune-{i}")).to_be_visible()
        for i in range(3):
            ph.get_by_test_id(f"inv-attune-{i}").check()
            expect(ph.get_by_test_id("attuned-count")).to_contain_text(f"attuned {i + 1} of 3")
        ph.get_by_test_id("inv-attune-3").click()
        alert = ph.get_by_role("alert")
        expect(alert).to_contain_text("at most three")
        on_screen(ph, alert, "the refusal on a phone")
        fits_a_phone(ph, "the sheet with a refusal")
        browser.close()


# an invented pack for the browser (P6-D2: no book content); the same shapes as tests/dmsuite/test_p6_packs.py
FIXTURE_PACK = {"pack": "fixture", "audience": "all", "entries": [
    {"kind": "class", "slug": "test-warden", "name": "Test Warden", "data": {
        "hit_die": 10, "saves": ["con", "wis"], "subclass_level": 2, "asi_levels": [3],
        "features": [{"level": 1, "name": "Watchful Start", "desc": "A first-level fixture feature."},
                     {"level": 2, "name": "Warden Style", "slug": "warden-style", "desc": "Pick one fixture style.",
                      "choose": {"count": 1, "options": [{"slug": "style-a", "name": "Style A"},
                                                         {"slug": "style-b", "name": "Style B"}]}}],
        "resources": [{"id": "vigil", "name": "Vigil", "max": {1: 2, 3: 3}, "refill": "short"}]}},
    {"kind": "subclass", "slug": "test-warden-path", "name": "Test Warden Path", "data": {
        "class": "test-warden", "features": [{"level": 2, "name": "Path Gift", "desc": "A subclass fixture feature."}],
        "resources": [{"id": "path-dice", "name": "Path dice", "max": {2: 4}, "die": "d8", "refill": "short"}]}},
    {"kind": "feat", "slug": "fixture-sturdy", "name": "Fixture Sturdy", "data": {
        "desc": ["Fixture feat: +2 HP per level."], "hp_per_level": 2}},
]}


def shot(page, name):
    """A screenshot for the reviewer when DMSUITE_SHOTS names a folder; nothing otherwise."""
    folder = os.environ.get("DMSUITE_SHOTS")
    if folder:
        page.screenshot(path=str(Path(folder) / f"{name}.png"), full_page=True)


def test_phase6_packs(server):
    """T6.21-T6.25: a hill dwarf acolyte fighter made in the builder gets the race's increases, languages and
    traits and the background's skills; levelled 1 to 4 she picks a fighting style, an archetype and an
    increase, each shown on the sheet. A class from a private pack levels up with its subclass, its named
    choice and its resources."""
    import yaml
    packs = server.campaigns / "lantern_road" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture.yaml").write_text(yaml.safe_dump(FIXTURE_PACK, sort_keys=False), encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)

        # T6.24: the builder takes base scores and shows what the race adds
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-new").click()
        p1.get_by_test_id("nc-name").fill("Aria")
        p1.get_by_test_id("nc-race").select_option("hill-dwarf")
        expect(p1.get_by_test_id("nc-bonus-con")).to_have_text("+2")
        expect(p1.get_by_test_id("nc-bonus-wis")).to_have_text("+1")
        p1.get_by_test_id("nc-background").select_option("acolyte")
        p1.get_by_test_id("nc-class").select_option("fighter")
        p1.get_by_test_id("nc-method").select_option("own")
        for a, v in (("str", "15"), ("dex", "14"), ("con", "14")):
            p1.get_by_test_id(f"nc-{a}").fill(v)
        p1.get_by_test_id("nc-armor").select_option("chain-mail")
        p1.get_by_test_id("nc-weapon-longsword").check()
        p1.get_by_test_id("nc-create").click()
        expect(p1.get_by_test_id("score-con")).to_contain_text("16")
        expect(p1.get_by_test_id("score-wis")).to_contain_text("11")
        expect(p1.get_by_test_id("sheet-languages")).to_contain_text("Dwarvish")
        expect(p1.get_by_test_id("sheet-traits")).to_contain_text("Dwarven Toughness")
        expect(p1.get_by_test_id("skill-religion")).to_contain_text("+3")          # Int 12, proficient (acolyte)
        p1.get_by_test_id("tool-new").fill("smith's tools")
        p1.get_by_test_id("tool-add").click()
        expect(p1.get_by_test_id("sheet-tools")).to_contain_text("smith's tools")
        p1.get_by_test_id("lang-new").fill("Elvish")
        p1.get_by_test_id("lang-add").click()
        expect(p1.get_by_test_id("sheet-languages")).to_contain_text("Elvish")

        # T6.25: fighter 1 to 2 asks for the fighting style the first level gave
        p1.get_by_test_id("lvl-start").click()
        expect(p1.get_by_test_id("lvl-choice-fighter-fighting-style")).to_contain_text("Fighting Style")
        p1.get_by_test_id("lvl-choice-fighter-fighting-style-0").select_option("fighter-fighting-style-defense")
        shot(p1, "levelup_fighting_style")
        p1.get_by_test_id("lvl-apply").click()
        expect(p1.get_by_test_id("sheet-choices")).to_contain_text("Fighting Style: Defense")
        expect(p1.get_by_test_id("sheet")).to_contain_text("Fighter 2")
        # 2 to 3: the archetype
        p1.get_by_test_id("lvl-start").click()
        p1.get_by_test_id("lvl-subclass").select_option("champion")
        expect(p1.get_by_test_id("lvl-choice-fighter-fighting-style")).to_have_count(0)
        p1.get_by_test_id("lvl-apply").click()
        expect(p1.get_by_test_id("sheet")).to_contain_text("Fighter 3")
        expect(p1.get_by_test_id("sheet-features")).to_contain_text("Improved Critical")
        # 3 to 4: an increase, +2 Strength
        p1.get_by_test_id("lvl-start").click()
        expect(p1.get_by_test_id("lvl-asi")).to_be_visible()
        p1.get_by_test_id("lvl-asi-kind").select_option("feat")
        expect(p1.get_by_test_id("lvl-feat").locator("option[value='fixture-sturdy']")).to_have_count(1)
        p1.get_by_test_id("lvl-asi-kind").select_option("plus2")
        p1.get_by_test_id("lvl-asi-a").select_option("str")
        shot(p1, "levelup_increase")
        p1.get_by_test_id("lvl-apply").click()
        expect(p1.get_by_test_id("sheet")).to_contain_text("Fighter 4")
        expect(p1.get_by_test_id("score-str")).to_contain_text("17")
        expect(p1.get_by_test_id("sheet-increases")).to_contain_text("STR +2")
        shot(p1, "sheet_gains_desktop")

        # the same sheet on a phone fits the screen
        ph = same_login(browser, p1, p1.url, **PHONE)
        ph.get_by_test_id("tab-characters").click()
        ph.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(ph.get_by_test_id("sheet-choices")).to_contain_text("Fighting Style: Defense")
        fits_a_phone(ph, "the sheet with feats, increases, tools and languages")
        shot(ph, "sheet_gains_phone")
        ph.get_by_test_id("lvl-start").click()
        expect(ph.get_by_test_id("lvl-apply")).to_be_visible()
        fits_a_phone(ph, "the level-up choices")
        shot(ph, "levelup_phone")

        # T6.21: a pack class levels up with its subclass, its named choice and its resources
        p2.get_by_test_id("tab-characters").click()
        p2.get_by_test_id("char-new").click()
        p2.get_by_test_id("nc-name").fill("Bram")
        expect(p2.get_by_test_id("nc-class").locator("option[value='test-warden']")).to_have_count(1)
        p2.get_by_test_id("nc-class").select_option("test-warden")
        p2.get_by_test_id("nc-create").click()
        expect(p2.get_by_test_id("res-left-vigil")).to_have_text("2 of 2 left")
        expect(p2.get_by_test_id("sheet-features")).to_contain_text("Watchful Start")
        p2.get_by_test_id("lvl-start").click()
        p2.get_by_test_id("lvl-subclass").select_option("test-warden-path")
        p2.get_by_test_id("lvl-choice-warden-style-0").select_option("style-b")
        shot(p2, "levelup_pack_class")
        p2.get_by_test_id("lvl-apply").click()
        expect(p2.get_by_test_id("sheet")).to_contain_text("Test Warden 2")
        expect(p2.get_by_test_id("res-left-path-dice")).to_have_text("4 of 4 left")
        expect(p2.get_by_test_id("sheet-choices")).to_contain_text("Warden Style: Style B")
        expect(p2.get_by_test_id("sheet-features")).to_contain_text("Path Gift")

        # review K1: a level's improvement left unpicked is owed on the sheet, and filled later
        p2.get_by_test_id("lvl-start").click()
        expect(p2.get_by_test_id("lvl-asi")).to_be_visible()
        p2.get_by_test_id("lvl-apply").click()
        owed = p2.get_by_test_id("owed-test-warden-3")
        expect(owed).to_contain_text("Ability increase or feat to choose")
        owed.get_by_test_id("owed-kind").select_option("feat")
        expect(owed.get_by_test_id("owed-feat").locator("option[value='fixture-sturdy']")).to_have_count(1)
        owed.get_by_test_id("owed-feat").select_option("fixture-sturdy")
        shot(p2, "owed_improvement")
        owed.get_by_test_id("owed-take").click()
        expect(p2.get_by_test_id("owed-test-warden-3")).to_have_count(0)
        expect(p2.get_by_test_id("sheet-feats")).to_contain_text("Fixture Sturdy")
        browser.close()


def shot_of(loc, name):
    """A screenshot of one element (a panel that scrolls inside the page) when DMSUITE_SHOTS names a folder."""
    folder = os.environ.get("DMSUITE_SHOTS")
    if folder:
        loc.scroll_into_view_if_needed()
        loc.page.evaluate("() => document.querySelectorAll('[data-testid=roll-toasts]').forEach(e => e.style.visibility = 'hidden')")
        loc.screenshot(path=str(Path(folder) / f"{name}.png"))
        loc.page.evaluate("() => document.querySelectorAll('[data-testid=roll-toasts]').forEach(e => e.style.visibility = '')")


def test_phase6_monsters(server):
    """T6.26-T6.28: the GM opens a goblin's stat block from its token and attacks a PC with it, judged against
    her AC, and the damage applies with her resistance; players see the verdict, not the goblin's bonus. An
    adult red dragon's Wing Attack fills a group save that knocks a paralyzed goblin prone (it fails on its
    own), and spends two legendary actions. Its Fire Breath is marked spent and rolls to recharge at the start
    of its turn, a line in the GM's log. A failed save offers Legendary Resistance. All SRD 5.1 monsters."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        # Aria fights unarmoured (AC 12, so the goblin's +4 usually hits) and resists slashing
        aria = next(c for c in call(dm, "GET", f"/api/campaigns/{cid}/characters")[1] if c["name"] == "Aria")
        full = call(dm, "GET", f"/api/campaigns/{cid}/characters/{aria['id']}")[1]
        sheet = {**full["sheet"], "armor": None, "shield": False, "resistances": ["slashing"]}
        status, _ = call(dm, "PUT", f"/api/campaigns/{cid}/characters/{aria['id']}", {"version": full["version"], "sheet": sheet})
        assert status == 200

        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
        dm.get_by_test_id("add-monster-q").fill("adult red dragon")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Adult Red Dragon$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        # the huge dragon gets room of its own, so it doesn't cover the others
        status, tb = call(dm, "GET", f"/api/campaigns/{cid}/table")
        at = {t["name"]: t for t in tb["tokens"]}
        was = token(dm, "Adult Red Dragon").get_attribute("transform")
        x = at["Aria"]["x"] - 5 if at["Aria"]["x"] >= 5 else at["Aria"]["x"] + 4
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{at['Adult Red Dragon']['id']}",
                    {"x": x, "y": min(at["Aria"]["y"], tb["scene"]["rows"] - 3)})[0] == 200
        expect(token(dm, "Adult Red Dragon")).not_to_have_attribute("transform", was)

        # T6.26: Aria, then the goblin: its panel opens the stat block, aimed at Aria by default
        token(dm, "Aria").click()
        token(dm, "Goblin").click()
        mon = dm.get_by_test_id("tp-monster")
        mon.get_by_test_id("tp-statblock").click()
        block = dm.get_by_test_id("tp-block")                            # over the map, beside the panel
        expect(block.get_by_test_id("statblock")).to_contain_text("Nimble Escape")
        expect(block).to_contain_text("HP 7 / 7")
        shot(dm, "monsters_token_statblock_page")
        expect(mon.get_by_test_id("tp-target").locator("option:checked")).to_have_text("Aria")
        shot(dm, "monsters_token_statblock_page")
        block.get_by_test_id("attack-Scimitar").scroll_into_view_if_needed()
        shot_of(block, "monsters_token_statblock")
        shot_of(mon.locator(".row").first, "monsters_target_pick")
        cards = dm.get_by_test_id("roll-card").filter(has_text="Goblin: Scimitar attack vs Aria")
        for n in range(1, 13):
            block.get_by_test_id("attack-Scimitar").click()
            expect(cards).to_have_count(n)
            expect(cards.last.get_by_test_id("card-ac")).to_have_text("AC 12")
            if cards.last.get_by_test_id("card-verdict").inner_text() == "hit":
                break
        else:
            raise AssertionError("twelve misses in a row against AC 12")
        # the player sees hit or miss, and nothing of the goblin's +4: no expression, total or AC
        pcard = p1.get_by_test_id("roll-card").filter(has_text="Goblin: Scimitar attack vs Aria").last
        expect(pcard.get_by_test_id("card-verdict")).to_have_text("hit")
        expect(pcard).not_to_contain_text("d20")
        expect(pcard).not_to_contain_text("+4")
        expect(pcard.get_by_test_id("card-ac")).to_have_count(0)
        expect(pcard.locator("strong")).to_have_count(0)
        cards.last.get_by_test_id("card-damage").click()
        # a natural 20 labels it critical damage (P6-D4)
        scim = re.compile(r"Goblin: Scimitar damage( \(critical\))? vs Aria")
        dcard = dm.get_by_test_id("roll-card").filter(has_text=scim).last
        expect(dcard).to_contain_text("slashing")
        dmg = int(dcard.locator("strong").inner_text())
        expect(p1.get_by_test_id("roll-card").filter(has_text=scim).last).not_to_contain_text("1d6")
        hp = next(t["hp"] for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"] if t["name"] == "Aria")
        dcard.get_by_test_id("card-apply").click()
        expect(dcard.get_by_test_id("card-applied")).to_have_text(f"applied {dmg // 2}")         # resisted
        assert next(t["hp"] for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"]
                    if t["name"] == "Aria") == hp - dmg // 2

        # T6.27: the goblin is paralyzed; the dragon's Wing Attack fills the save form from its data
        block.get_by_test_id("tp-block-close").click()
        expect(block).to_have_count(0)
        dm.get_by_test_id("token-panel").locator("details summary", has_text="Conditions").click()
        dm.get_by_test_id("token-panel").locator("label", has_text="paralyzed").locator("input").check()
        expect(dm.get_by_test_id("token-panel")).to_contain_text("paralyzed")
        token(dm, "Adult Red Dragon").click()
        mon.get_by_test_id("tp-statblock").click()
        expect(block.get_by_test_id("legendary-pool")).to_have_text("3 of 3 left this round")
        expect(block.get_by_test_id("uses-Legendary-Resistance")).to_have_text("3 of 3 left")
        expect(block.get_by_test_id("recharge-Fire-Breath")).to_have_text("ready")
        expect(block).to_contain_text("Fire Breath (Recharge 5–6).")
        block.locator("[data-testid=sb-action][data-name='Fire Breath']").scroll_into_view_if_needed()
        shot_of(block, "monsters_dragon_actions")
        block.locator("[data-testid=sb-action][data-name='Tail Attack']").scroll_into_view_if_needed()
        shot_of(block, "monsters_legendary_block")
        block.get_by_test_id("save-Wing-Attack-(Costs-2-Actions)").click()
        form = dm.get_by_test_id("save-form")
        expect(form.get_by_test_id("save-ability")).to_have_value("dex")
        expect(form.get_by_test_id("save-dc")).to_have_value("22")
        expect(form.get_by_test_id("save-damage")).to_have_value("2d6+8")
        expect(form.get_by_test_id("save-dtype")).to_have_value("bludgeoning")
        expect(form.get_by_test_id("save-condition")).to_have_value("prone")
        expect(form.get_by_test_id("save-half")).not_to_be_checked()
        form.locator("[data-testid=save-pick][data-name='Goblin']").check()
        shot_of(form, "monsters_save_from_action")
        form.get_by_test_id("save-ask").click()
        card = dm.get_by_test_id("save-card").filter(has_text="Adult Red Dragon: Wing Attack")
        gob = card.locator("[data-testid=save-entry][data-name='Goblin']")
        expect(gob.get_by_test_id("save-auto")).to_have_text("auto-fail (paralyzed)")
        expect(block.get_by_test_id("legendary-pool")).to_have_text("1 of 3 left this round")
        card.get_by_test_id("save-apply").click()
        expect(gob.get_by_test_id("save-took")).to_have_text("prone")
        expect(gob.get_by_test_id("save-applied")).to_have_text(re.compile(r"^−\d+$"))
        gtok = next(t for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"] if t["name"] == "Goblin")
        assert "prone" in gtok["conditions"] and gtok["hp"] < 7

        # T6.28: Fire Breath is spent when its save is asked, and rolls to recharge at the dragon's turn
        block.get_by_test_id("save-Fire-Breath").click()
        expect(form.get_by_test_id("save-dc")).to_have_value("21")
        expect(form.get_by_test_id("save-damage")).to_have_value("18d6")
        expect(form.get_by_test_id("save-half")).to_be_checked()
        form.locator("[data-testid=save-pick][data-name='Aria']").check()
        form.get_by_test_id("save-ask").click()
        expect(block.get_by_test_id("recharge-Fire-Breath")).to_have_text("spent")
        expect(block.get_by_test_id("save-Fire-Breath")).to_be_disabled()
        p1.get_by_test_id("save-card").filter(has_text="Fire Breath").get_by_test_id("save-roll").click()
        dm.get_by_test_id("tp-init").click()
        block.get_by_test_id("tp-block-close").click()                   # the block covers part of the map
        token(dm, "Goblin").click()
        dm.get_by_test_id("tp-init").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)
        dm.get_by_test_id("init-roll-monsters").click()
        expect(dm.get_by_test_id("init-roll")).to_have_count(0)
        dm.get_by_test_id("init-start").click()
        # the start's own turn line first, so the count below can't be taken before it lands (and a second
        # Next start the dragon's turn twice)
        expect(dm.get_by_test_id("log-turn").filter(has_text="round 1:")).to_have_count(1)
        recharge = dm.get_by_test_id("log-note").filter(has_text="Adult Red Dragon: Fire Breath: recharge roll")
        for _ in range(3):
            if recharge.count():
                break
            next_turn(dm)
        expect(recharge).to_have_count(1)
        expect(dm.get_by_test_id("log-note").filter(has_text="Adult Red Dragon: legendary actions back to 3")).to_have_count(1)
        # the player's log has every turn line the GM's has, so the writes that made the recharge notes have
        # reached p1 before the check (review M12), and p1 does see notes from those writes
        expect(p1.get_by_test_id("log-turn")).to_have_count(dm.get_by_test_id("log-turn").count())
        expect(p1.get_by_test_id("log-turn").last).to_contain_text("Adult Red Dragon")
        expect(p1.get_by_test_id("log")).not_to_contain_text("recharge")
        expect(p1.get_by_test_id("log")).not_to_contain_text("legendary actions back")
        token(dm, "Adult Red Dragon").click()
        mon.get_by_test_id("tp-statblock").click()
        expect(block.get_by_test_id("legendary-pool")).to_have_text("3 of 3 left this round")
        rolled = int(re.search(r"recharge roll (\d)", recharge.inner_text()).group(1))
        expect(block.get_by_test_id("recharge-Fire-Breath")).to_have_text("ready" if rolled >= 5 else "spent")

        # a failed save offers Legendary Resistance: Dex +6 never makes DC 30
        dm.get_by_test_id("save-new").click()
        form.get_by_test_id("save-ability").select_option("dex")
        form.get_by_test_id("save-dc").fill("30")
        form.get_by_test_id("save-label").fill("Earthquake")
        form.locator("[data-testid=save-pick][data-name='Adult Red Dragon']").check()
        form.get_by_test_id("save-ask").click()
        lr = dm.get_by_test_id("save-card").filter(has_text="Earthquake").locator("[data-testid=save-entry][data-name='Adult Red Dragon']")
        expect(lr.get_by_test_id("save-result")).to_have_text("failed")
        expect(lr.get_by_test_id("save-lr")).to_have_text("Use Legendary Resistance (3 left)")
        expect(p1.get_by_test_id("save-lr")).to_have_count(0)
        shot_of(dm.get_by_test_id("save-card").filter(has_text="Earthquake"), "monsters_legendary_resistance")
        lr.get_by_test_id("save-lr").click()
        expect(lr.get_by_test_id("save-result")).to_have_text("saved")
        expect(block.get_by_test_id("uses-Legendary-Resistance")).to_have_text("2 of 3 left")
        expect(dm.get_by_test_id("log-note").filter(has_text="Adult Red Dragon uses Legendary Resistance and succeeds (2 left)")).to_have_count(1)
        expect(p1.get_by_test_id("save-card").filter(has_text="Earthquake")
               .locator("[data-testid=save-entry][data-name='Adult Red Dragon']").get_by_test_id("save-result")).to_have_text("saved")

        # the token panel with the dragon's block on a phone
        ph = same_login(browser, dm, dm.url, **PHONE)
        token(ph, "Adult Red Dragon").click()
        ph.get_by_test_id("tp-monster").get_by_test_id("tp-statblock").click()
        expect(ph.get_by_test_id("tp-block").get_by_test_id("legendary-pool")).to_have_text("3 of 3 left this round")
        fits_a_phone(ph, "a monster's stat block in the token panel")
        ph.get_by_test_id("tp-monster").scroll_into_view_if_needed()
        shot(ph, "monsters_token_panel_phone")
        shot_of(ph.get_by_test_id("token-panel"), "monsters_token_panel_phone_panel")
        shot_of(ph.get_by_test_id("tp-block"), "monsters_block_phone")
        browser.close()


def test_phase6_monsters_b(server):
    """T6.29-T6.31: Aria attacks a prone goblin from beside it (advantage, and the card says why) and from across
    the room (disadvantage), with cover on the card. A goblin dropped to 0 is shown fallen and leaves the
    initiative when the turn ends. Aria, dying, is stabilised by the GM. A saved encounter is spawned on the
    scene with rolled HP, shown to the GM alone, shares one initiative per kind, and the surprised monsters lose
    their first turn. Players' copies carry no rolled HP. All SRD 5.1 monsters."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        status, _ = call(dm, "PUT", f"/api/campaigns/{cid}/encounters/ambush-b?create=true",
                         {"name": "Ambush at the Ford", "monsters": [{"slug": "goblin", "count": 3}, {"slug": "wolf", "count": 2}]})
        assert status == 200
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        status, tb = call(dm, "GET", f"/api/campaigns/{cid}/table")
        cols, rows = tb["scene"]["cols"], tb["scene"]["rows"]
        ids = {t["name"]: t["id"] for t in tb["tokens"]}
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Aria']}", {"x": 2, "y": 2})[0] == 200
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}", {"x": 3, "y": 2, "conditions": ["prone"]})[0] == 200

        # T6.29: from beside the prone goblin, advantage; the card says why
        token(p1, "Aria").click()
        p1.get_by_test_id("qa-target").select_option("Goblin")
        p1.get_by_test_id("qa-atk-longsword").click()
        near = p1.get_by_test_id("roll-card").filter(has_text="Aria: Longsword attack vs Goblin").last
        expect(near.get_by_test_id("card-why")).to_have_text("advantage: target is prone, within 5 ft")
        expect(near).to_contain_text("2d20kh1")
        # from across the room, disadvantage, and with half cover on the card
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}", {"x": 8, "y": 2})[0] == 200
        expect(token(p1, "Goblin")).to_have_attribute("transform", re.compile(r"translate\("))
        p1.get_by_test_id("qa-cover").select_option("half")
        n = p1.get_by_test_id("roll-card").filter(has_text="Aria: Longsword attack vs Goblin").count()
        p1.get_by_test_id("qa-atk-longsword").click()
        cards = p1.get_by_test_id("roll-card").filter(has_text="Aria: Longsword attack vs Goblin")
        expect(cards).to_have_count(n + 1)
        far = cards.last
        expect(far.get_by_test_id("card-why")).to_have_text("disadvantage: target is prone, beyond 5 ft")
        expect(far.get_by_test_id("card-cover")).to_have_text("half cover, +2 AC")
        expect(far).to_contain_text("2d20kl1")
        gfar = dm.get_by_test_id("roll-card").filter(has_text="Aria: Longsword attack vs Goblin").last
        expect(gfar.get_by_test_id("card-ac")).to_have_text("AC 17 with cover")                 # 15 + 2
        shot_of(far, "monsters_b_card_effects_cover")
        shot_of(near, "monsters_b_card_advantage")

        # T6.30: the goblin falls in Aria's turn, is shown fallen, and leaves the initiative when the turn ends
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}", {"x": 3, "y": 2, "conditions": []})[0] == 200
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-init").click()
        token(dm, "Goblin").click()
        dm.get_by_test_id("tp-init").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)
        tr = call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["initiative"]
        eid = {e["name"]: e["id"] for e in tr["entries"]}
        assert call(dm, "POST", f"/api/campaigns/{cid}/initiative/set", {"entry": eid["Aria"], "init": 20})[0] == 200
        assert call(dm, "POST", f"/api/campaigns/{cid}/initiative/set", {"entry": eid["Goblin"], "init": 10})[0] == 200
        dm.get_by_test_id("init-start").click()
        expect(dm.get_by_test_id("log-turn").filter(has_text="round 1: Aria's turn")).to_have_count(1)
        panel = dm.get_by_test_id("token-panel")
        panel.get_by_test_id("tp-amount").fill("50")
        panel.get_by_test_id("tp-damage").click()
        expect(token(dm, "Goblin")).to_have_attribute("data-fallen", "dead")
        expect(token(p1, "Goblin")).to_have_attribute("data-fallen", "dead")
        expect(panel.get_by_test_id("tp-fallen")).to_have_text("dead")
        expect(dm.get_by_test_id("init-fallen")).to_have_text("dead")
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)                       # not mid-turn
        expect(dm.get_by_test_id("log-note").filter(has_text="Goblin is dead")).to_have_count(1)
        shot_of(dm.get_by_test_id("map"), "monsters_b_fallen_token")
        shot_of(panel, "monsters_b_fallen_panel")
        dm.get_by_test_id("init-next").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(1)
        expect(dm.get_by_test_id("log-note").filter(has_text="Goblin leaves the initiative")).to_have_count(1)
        expect(token(dm, "Goblin")).to_have_attribute("data-fallen", "dead")              # until the GM removes it
        expect(p1.get_by_test_id("log")).not_to_contain_text("Goblin is dead")

        # T6.30: Aria drops to 0 and is dying; the GM stabilises her with spare the dying
        hp = next(t["hp"] for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"] if t["name"] == "Aria")
        token(dm, "Aria").click()
        panel.get_by_test_id("tp-amount").fill(str(hp))
        panel.get_by_test_id("tp-damage").click()
        stab = panel.get_by_test_id("stabilise")
        expect(stab.get_by_test_id("stab-spell")).to_be_visible()
        expect(dm.get_by_test_id("init-dying")).to_have_text("dying ✓0 ✗0")
        shot_of(panel, "monsters_b_stabilise")
        stab.get_by_test_id("stab-spell").click()
        expect(dm.get_by_test_id("init-dying")).to_have_text("stable")
        expect(p1.get_by_test_id("log-note").filter(has_text="Aria is stable (spare the dying)")).to_have_count(1)
        expect(panel.get_by_test_id("stabilise")).to_have_count(0)
        dm.get_by_test_id("init-end").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(0)
        # the GM clears the fallen goblin away
        token(dm, "Goblin").click()
        panel.get_by_test_id("tp-delete").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(token(dm, "Goblin")).to_have_count(0)

        # T6.31: the saved encounter, placed where the GM clicks, with rolled HP each shown to the GM
        dm.get_by_test_id("spawn-enc").select_option("ambush-b")
        dm.get_by_test_id("spawn-hp").select_option("rolled")
        expect(dm.get_by_test_id("spawn-group")).to_be_checked()
        shot_of(dm.get_by_test_id("spawn-form"), "monsters_b_spawn_form")
        dm.get_by_test_id("spawn-place").click()
        expect(dm.get_by_test_id("spawn-hint")).to_be_visible()
        click_square(dm, 6.5, 5.5, cols, rows)
        result = dm.get_by_test_id("spawn-result")
        expect(result.locator("li")).to_have_count(5)
        expect(result).to_contain_text("Goblin 1: HP")
        expect(result).to_contain_text("(2d6 [")
        expect(result).to_contain_text("Wolf 2: HP")
        expect(dm.get_by_test_id("token")).to_have_count(6)
        expect(p1.get_by_test_id("token")).to_have_count(6)
        for n in ("Goblin 1", "Goblin 2", "Goblin 3", "Wolf 1", "Wolf 2"):
            expect(dm.get_by_test_id("log-note").filter(has_text=f"{n}: HP ")).to_have_count(1)
        expect(dm.get_by_test_id("init-entry")).to_have_count(5)
        shot(dm, "monsters_b_spawned_page")
        shot_of(dm.get_by_test_id("map"), "monsters_b_spawned_map")
        # players get no rolled HP: not on the tokens, not in the log
        mine = call(p1, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"]
        spawned = [t for t in mine if re.match(r"^(Goblin|Wolf) \d$", t["name"])]
        assert len(spawned) == 5 and all(not {"hp", "hp_max", "monster", "monster_state"} & set(t) for t in spawned)
        expect(p1.get_by_test_id("log-turn").last).to_be_attached()
        assert "2d6" not in str(call(p1, "GET", f"/api/campaigns/{cid}/events")[1])
        expect(p1.get_by_test_id("log")).not_to_contain_text("HP ")

        # one initiative per kind, and the surprised monsters lose their first turn
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-init").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(6)
        dm.get_by_test_id("init-roll-monsters").click()
        expect(dm.get_by_test_id("roll-card").filter(has_text="Goblin 1 and 2 more: initiative")).to_have_count(1)
        expect(dm.get_by_test_id("roll-card").filter(has_text="Wolf 1 and 1 more: initiative")).to_have_count(1)
        tr = call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["initiative"]
        inits = {e["name"]: e["init"] for e in tr["entries"]}
        assert inits["Goblin 1"] == inits["Goblin 2"] == inits["Goblin 3"] and inits["Wolf 1"] == inits["Wolf 2"]
        names = [e["name"].split()[0] for e in tr["entries"] if e["name"] != "Aria"]
        assert names in (["Goblin"] * 3 + ["Wolf"] * 2, ["Wolf"] * 2 + ["Goblin"] * 3)
        aria = next(e["id"] for e in tr["entries"] if e["name"] == "Aria")
        assert call(dm, "POST", f"/api/campaigns/{cid}/initiative/set", {"entry": aria, "init": 1})[0] == 200
        dm.get_by_test_id("init-surprise-monsters").click()
        expect(dm.get_by_test_id("init-surprised")).to_have_count(5)
        expect(dm.get_by_test_id("init-surprise-monsters")).to_have_attribute("aria-pressed", "true")
        expect(p1.get_by_test_id("init-entry").filter(has_text="Aria")).to_have_count(1)
        expect(p1.get_by_test_id("init-surprised")).to_have_count(0)        # the GM's secret (review N3)
        shot_of(dm.get_by_test_id("initiative"), "monsters_b_surprise")
        dm.get_by_test_id("init-start").click()
        expect(dm.get_by_test_id("log-turn").filter(has_text="round 1: Aria's turn")).to_have_count(2)
        expect(dm.get_by_test_id("log-note").filter(has_text="is surprised and loses the first turn")).to_have_count(5)
        expect(dm.get_by_test_id("init-surprised")).to_have_count(0)
        expect(dm.get_by_test_id("init-round")).to_have_text("round 1")
        dm.get_by_test_id("init-next").click()
        expect(dm.get_by_test_id("init-round")).to_have_text("round 2")
        expect(dm.locator("[data-testid=init-entry][aria-current=true]")).to_contain_text(re.compile(r"Goblin 1|Wolf 1"))

        # the spawn form and the stabilise control on a phone
        ph = same_login(browser, dm, dm.url, **PHONE)
        ph.get_by_test_id("rail-fold").click()
        ph.get_by_test_id("spawn-form").scroll_into_view_if_needed()
        expect(ph.get_by_test_id("spawn-form")).to_be_visible()
        fits_a_phone(ph, "the spawn form in the DM's tools")
        shot(ph, "monsters_b_spawn_phone")
        shot_of(ph.get_by_test_id("spawn-form"), "monsters_b_spawn_phone_form")
        browser.close()


def grid_picture(path, w=700, h=480, grid=48, ox=12, oy=20):
    """A plain map with its own grid drawn on it, off the corner by (ox, oy) and `grid` px a square: what a
    downloaded map with a margin looks like. Made here, so the repo holds no map images."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (w, h), (196, 178, 140))
    d = ImageDraw.Draw(im)
    for x in range(ox, w, grid):
        d.line([(x, 0), (x, h)], fill=(70, 55, 40), width=2)
    for y in range(oy, h, grid):
        d.line([(0, y), (w, y)], fill=(70, 55, 40), width=2)
    d.rectangle([ox + grid * 3, oy + grid * 2, ox + grid * 6, oy + grid * 5], outline=(40, 30, 20), width=5)
    im.save(path)


def test_phase6_maps(server, tmp_path):
    """T6.37-T6.43: the GM uploads a map with an odd grid and a margin, lines the grid up with the live preview
    and hides the lines, gives a goblin a picture, and its conditions show as lettered badges. The GM changes a
    member's role and makes a reset link that Aria uses once; Bram changes his own password. The clock runs a
    torch out and takes a timed condition off. A posted notice is revealed and shown to Aria alone, Aria
    whispers to Bram, and both a sheet and the GM roll saved rolls. At the end the GM removes Bram."""
    shots = os.environ.get("DMSUITE_SHOTS")
    pic = tmp_path / "upload_cave.png"
    grid_picture(pic)
    from PIL import Image
    Image.new("RGB", (64, 64), (60, 120, 60)).save(tmp_path / "goblin.png")
    (tmp_path / "map.gif").write_bytes(b"GIF89a")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)

        # T6.37: a wrong file is refused in the browser, a picture becomes a scene
        dm.get_by_test_id("map-file").set_input_files(str(tmp_path / "map.gif"))
        expect(dm.get_by_test_id("map-file-problem")).to_have_text("choose a PNG, JPEG, WebP, .dd2vtt or .uvtt file")
        expect(dm.get_by_test_id("map-upload-send")).to_be_disabled()
        dm.get_by_test_id("grid-px").fill("50")
        dm.get_by_test_id("map-file").set_input_files(str(pic))
        dm.get_by_test_id("map-name").fill("The Upload Cave")
        shot_of(dm.get_by_test_id("map-upload"), "maps_upload_form")
        dm.get_by_test_id("map-upload-send").click()
        expect(dm.get_by_test_id("scene-name")).to_have_text("The Upload Cave")
        dm.get_by_test_id("scene-row").filter(has_text="The Upload Cave").get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("scene-name")).to_have_text("The Upload Cave")
        tb = call(dm, "GET", f"/api/campaigns/{cid}/table")[1]
        assert tb["scene"]["grid"] == 50 and tb["scene"]["source"] == "upload"

        # T6.38: the grid lined up with a live preview, then saved; players draw the same
        dm.get_by_test_id("grid-align").click()
        dm.get_by_test_id("grid-grid").fill("48")
        dm.get_by_test_id("grid-ox").fill("12")
        dm.get_by_test_id("grid-oy").fill("20")
        img = dm.get_by_test_id("map-image")
        expect(img).to_have_attribute("x", re.compile(r"^-12\.5"))           # 12 px at 50/48, before saving
        expect(p1.get_by_test_id("map-image")).to_have_attribute("x", "0")     # a preview is the GM's alone
        if shots:
            dm.get_by_test_id("map").screenshot(path=str(Path(shots) / "maps_grid_preview.png"))
        shot_of(dm.get_by_test_id("grid-panel"), "maps_grid_panel")
        dm.get_by_test_id("grid-save").click()
        expect(dm.get_by_test_id("grid-align")).to_be_visible()
        sc = call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["scene"]
        assert (sc["grid"], sc["offset_x"], sc["offset_y"]) == (48, 12, 20)
        expect(p1.get_by_test_id("map-image")).to_have_attribute("x", "-12")
        expect(p1.get_by_test_id("grid-lines")).to_have_count(1)
        dm.get_by_test_id("grid-show").uncheck()
        expect(p1.get_by_test_id("grid-lines")).to_have_count(0)
        if shots:
            p1.get_by_test_id("map").screenshot(path=str(Path(shots) / "maps_grid_hidden_player.png"))
        dm.get_by_test_id("grid-show").check()
        expect(p1.get_by_test_id("grid-lines")).to_have_count(1)

        # T6.37: a goblin gets a picture from the GM's computer
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        ids = {t["name"]: t["id"] for t in call(dm, "GET", f"/api/campaigns/{cid}/table")[1]["tokens"]}
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}", {"x": 4, "y": 3})[0] == 200
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Aria']}", {"x": 2, "y": 3})[0] == 200
        token(dm, "Goblin").click()
        dm.get_by_test_id("tp-art-file").set_input_files(str(tmp_path / "goblin.png"))
        expect(token(dm, "Goblin").locator("image")).to_have_count(1)
        expect(token(p1, "Goblin").locator("image")).to_have_count(1)
        shot_of(dm.get_by_test_id("tp-art"), "maps_token_art_control")

        # T6.39: a badge per condition; the tooltip names them; past four the last badge counts the rest
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}",
                    {"conditions": ["prone", "blinded", "poisoned"]})[0] == 200
        marks = token(p1, "Goblin").get_by_test_id("cond-mark")
        expect(marks).to_have_count(3)
        assert sorted(marks.evaluate_all("els => els.map(e => e.querySelector('text').textContent.trim())")) == ["Bl", "Po", "Pr"]
        tip = token(p1, "Goblin").locator(":scope > title")
        expect(tip).to_have_text(re.compile(r"Goblin \(unhurt\) · blinded, poisoned, prone$"))
        expect(token(dm, "Goblin").locator(":scope > title")).to_have_text(re.compile(r"7/7 HP · blinded, poisoned, prone$"))
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}",
                    {"conditions": ["prone", "blinded", "poisoned", "restrained", "deafened"]})[0] == 200
        expect(token(p1, "Goblin").get_by_test_id("cond-more").locator("text")).to_have_text("+2")
        if shots:
            p1.get_by_role("button", name="Zoom in").click()
            p1.get_by_role("button", name="Zoom in").click()
            p1.get_by_test_id("map").screenshot(path=str(Path(shots) / "maps_condition_badges_player.png"))
        assert call(dm, "PATCH", f"/api/campaigns/{cid}/tokens/{ids['Goblin']}", {"conditions": []})[0] == 200
        expect(token(p1, "Goblin").get_by_test_id("cond-mark")).to_have_count(0)

        # T6.40: the DM changes Bram's role and back, and makes Aria a reset link
        open_screen(dm)
        bram = dm.get_by_test_id("member").filter(has_text="bram")
        bram.get_by_test_id("member-role").select_option("spectator")
        members = lambda: {m["username"]: m["role"] for m in call(dm, "GET", f"/api/campaigns/{cid}")[1]["members"]}  # noqa: E731
        for _ in range(50):
            if members()["bram"] == "spectator":
                break
            dm.wait_for_timeout(100)
        assert members()["bram"] == "spectator"
        bram.get_by_test_id("member-role").select_option("player")
        for _ in range(50):
            if members()["bram"] == "player":
                break
            dm.wait_for_timeout(100)
        assert members()["bram"] == "player"
        dm.get_by_test_id("member").filter(has_text="aria").get_by_test_id("member-reset").click()
        url = dm.get_by_test_id("reset-url")
        expect(url).to_have_value(re.compile(r"/#/reset/"))
        shot_of(dm.get_by_test_id("screen-drawer"), "maps_members_reset_link")
        link = url.input_value()
        close_screen(dm)
        fresh = browser.new_context().new_page()
        fresh.goto(link)
        expect(fresh.get_by_test_id("reset-user")).to_have_text("aria")
        fresh.get_by_test_id("reset-password").fill("a brand new phrase")
        fresh.get_by_test_id("reset-again").fill("a brand new phrase")
        shot(fresh, "maps_reset_page")
        fresh.get_by_test_id("reset-submit").click()
        expect(fresh.get_by_test_id("campaign-link")).to_be_visible()
        expect(p1.get_by_test_id("status")).not_to_have_text("open")          # her old session is over
        fresh.goto(link)
        expect(fresh.get_by_test_id("reset-error")).to_contain_text("already used")
        fresh.goto(server.url)
        fresh.get_by_test_id("campaign-link").click()
        expect(fresh.get_by_test_id("status")).to_have_text("open")
        p1 = fresh
        # Bram changes his own password from the account menu
        p2.get_by_test_id("account").click()
        p2.get_by_test_id("account-link").click()
        p2.get_by_test_id("pw-current").fill("hunter2hunter2")
        p2.get_by_test_id("pw-new").fill("bram's new words")
        p2.get_by_test_id("pw-again").fill("bram's new words")
        p2.get_by_test_id("pw-change").click()
        expect(p2.get_by_test_id("pw-done")).to_be_visible()
        shot(p2, "maps_account_password")
        p2.goto(server.url)
        p2.get_by_test_id("campaign-link").click()
        expect(p2.get_by_test_id("status")).to_have_text("open")

        # T6.41: the clock runs a torch out (the GM is told) and takes a timed condition off
        open_screen(dm)
        dm.get_by_test_id("screen-today").click()
        before = dm.get_by_test_id("clock").inner_text()
        dm.get_by_test_id("time-1m").click()
        expect(dm.get_by_test_id("clock")).not_to_have_text(before)
        dm.get_by_test_id("timer-label").fill("Torch")
        dm.get_by_test_id("timer-n").fill("1")
        dm.get_by_test_id("timer-unit").select_option("h")
        dm.get_by_test_id("timer-add").click()
        expect(dm.get_by_test_id("timer")).to_have_count(1)
        expect(dm.get_by_test_id("timer-left")).to_have_text("1 h left")
        dm.get_by_test_id("time-n").fill("25")
        dm.get_by_test_id("time-unit").select_option("min")
        dm.get_by_test_id("time-by").click()
        expect(dm.get_by_test_id("timer-left")).to_have_text("35 min left")
        shot_of(dm.get_by_test_id("timers"), "maps_timers")
        dm.get_by_test_id("time-1h").click()
        expect(dm.get_by_test_id("timer")).to_have_count(0)
        expect(dm.get_by_test_id("log-timer")).to_have_text("time's up: Torch")
        expect(p1.get_by_test_id("log-timer")).to_have_count(0)
        close_screen(dm)
        token(dm, "Goblin").click()
        dm.get_by_test_id("tp-timed-cond").select_option("frightened")
        dm.get_by_test_id("tp-timed-n").fill("10")
        dm.get_by_test_id("tp-timed-unit").select_option("1")
        dm.get_by_test_id("tp-timed-add").click()
        expect(token(p1, "Goblin").get_by_test_id("cond-mark").locator("text")).to_have_text("Fr")
        open_screen(dm)
        dm.get_by_test_id("time-10m").click()
        expect(token(p1, "Goblin").get_by_test_id("cond-mark")).to_have_count(0)
        expect(dm.get_by_test_id("log-note").filter(has_text="Goblin is no longer frightened")).to_have_count(1)
        close_screen(dm)

        # T6.42: the notice and its secret for Aria alone, then the handout shown to her
        aria_id = {m["username"]: m["user_id"] for m in call(dm, "GET", f"/api/campaigns/{cid}")[1]["members"]}["aria"]
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_role("button", name=re.compile("A Posted Notice")).first.click()
        dm.get_by_test_id("codex-one-who").select_option(str(aria_id))
        dm.get_by_test_id("codex-one-toggle").click()
        expect(dm.get_by_test_id("codex-shown-to")).to_contain_text("aria")
        dm.locator("[data-testid^=codex-one-secret-]").first.click()
        expect(dm.get_by_test_id("codex-shown-to")).to_have_text("Shown alone to: aria (the entry, secret 1)")
        shot_of(dm.get_by_test_id("codex-entry"), "maps_codex_one_player")
        p1.get_by_test_id("tab-codex").click()
        p1.get_by_role("button", name=re.compile("A Posted Notice")).first.click()
        expect(p1.get_by_test_id("codex-entry")).to_contain_text("The nails are silver.")
        p2.get_by_test_id("tab-codex").click()
        expect(p2.get_by_role("button", name=re.compile("A Posted Notice"))).to_have_count(0)
        p1.get_by_test_id("tab-table").click()
        p2.get_by_test_id("tab-table").click()
        dm.get_by_test_id("codex-one-show").click()
        expect(p1.get_by_test_id("handout-modal")).to_be_visible()
        expect(p1.get_by_test_id("handout-text")).to_contain_text("The nails are silver.")
        shot(p1, "maps_handout_one_player")
        p1.get_by_test_id("handout-close").click()
        expect(dm.get_by_test_id("log-handout")).to_have_text(re.compile("shows aria “A Posted Notice”"))
        p2.wait_for_timeout(300)
        expect(p2.get_by_test_id("handout-modal")).to_have_count(0)
        expect(p2.get_by_test_id("log-handout")).to_have_count(0)

        # T6.42: Aria whispers to Bram; the GM sees it, marked
        dm.get_by_test_id("tab-table").click()
        p1.get_by_test_id("chat-to").select_option(label="bram (whisper)")
        p1.get_by_test_id("chat-input").fill("Cover the back door")
        p1.get_by_test_id("chat-send").click()
        line = lambda pg: pg.get_by_test_id("log-line").filter(has_text="Cover the back door")  # noqa: E731
        expect(line(p2).get_by_test_id("log-whisper")).to_have_text("whispers to you")
        expect(line(dm).get_by_test_id("log-whisper")).to_have_text("whisper to bram")
        expect(line(p1).get_by_test_id("log-whisper")).to_have_text("whisper to bram")
        shot_of(p2.get_by_test_id("log"), "maps_whisper_recipient")

        # T6.43: a saved roll on Aria's sheet, and one beside the GM's dice box
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        p1.get_by_test_id("sheet-macros").locator("summary").click()
        p1.get_by_test_id("sheet-macro-name").fill("Sneak Attack")
        p1.get_by_test_id("sheet-macro-expr").fill("1d8+3d6")
        p1.get_by_test_id("sheet-macro-kind").select_option("damage")
        p1.get_by_test_id("sheet-macro-type").select_option("piercing")
        p1.get_by_test_id("sheet-macro-save").click()
        expect(p1.get_by_test_id("sheet-macro")).to_have_count(1)
        shot_of(p1.get_by_test_id("sheet-macros"), "maps_sheet_saved_roll")
        p1.get_by_test_id("sheet-macro-roll").click()
        expect(p1.get_by_test_id("roll-toast").last).to_contain_text("Aria: Sneak Attack")
        card = dm.get_by_test_id("roll-card").filter(has_text="Aria: Sneak Attack")
        expect(card).to_have_count(1)
        expect(card).to_contain_text("piercing")
        dm.get_by_test_id("my-macros-toggle").click()
        box = dm.get_by_test_id("my-macros-box")
        box.get_by_test_id("my-macros").locator("summary").click()
        box.get_by_test_id("my-macro-name").fill("Goblin volley")
        box.get_by_test_id("my-macro-expr").fill("4d6")
        box.get_by_test_id("my-macro-save").click()
        expect(box.get_by_test_id("my-macro")).to_have_count(1)
        shot_of(box, "maps_dm_saved_rolls")
        dm.get_by_test_id("my-macros-toggle").click()
        expect(dm.get_by_test_id("my-macros-box")).to_have_count(0)
        dm.get_by_test_id("my-macro-quick").click()                    # from the quick-roll row
        expect(dm.get_by_test_id("log-line").filter(has_text="Goblin volley")).to_have_count(1)
        shot_of(dm.get_by_role("group", name="Quick rolls"), "maps_dm_saved_quick")

        # T6.40: the GM removes Bram, whose page says so
        open_screen(dm)
        dm.get_by_test_id("member").filter(has_text="bram").get_by_test_id("member-remove").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("member").filter(has_text="bram")).to_have_count(0)
        expect(p2.get_by_text("you are no longer a member of this campaign")).to_be_visible()
        if shots:
            dm.screenshot(path=str(Path(shots) / "maps_dm_table.png"))
        browser.close()


# an invented lair creature for the browser (P6-D2; SRD 5.1 has no lair actions), in the shapes rules5e reads
LAIR_PACK = {"pack": "fixture-lair", "audience": "all", "entries": [
    {"kind": "monster", "slug": "fixture-lair-beast", "name": "Fixture Lair Beast", "data": {
        "name": "Fixture Lair Beast", "size": "Large", "type": "monstrosity", "alignment": "unaligned",
        "armor_class": [{"type": "natural", "value": 14}], "hit_points": 40, "hit_dice": "6d10",
        "speed": {"walk": "30 ft."}, "strength": 16, "dexterity": 14, "constitution": 14, "intelligence": 3,
        "wisdom": 12, "charisma": 6, "challenge_rating": 3, "xp": 700,
        "proficiencies": [{"value": 4, "proficiency": {"index": "skill-stealth", "name": "Skill: Stealth"}}],
        "senses": {"passive_perception": 11},
        "actions": [{"name": "Lash", "desc": "Melee weapon attack: one target. Hit: acid damage.", "attack_bonus": 5,
                     "usage": {"type": "recharge on roll", "dice": "1d6", "min_value": 5},
                     "damage": [{"damage_dice": "2d6", "damage_type": {"index": "acid", "name": "Acid"}}]}],
        "lair_actions": [{"name": "Rumble", "desc": "The ground shakes; each creature on it must hold on."},
                         {"name": "Fog", "desc": "Mist fills the cave until the next initiative 20."}]}}]}


def test_phase6_combat_open(server):
    """T6.45-T6.49: a lair creature brings its lair to initiative 20, and the GM uses a lair action on it; the
    monsters sneak and the suite rolls surprise from Stealth against passive Perception, with the numbers for
    the GM alone; the creature's recharge attack, sent from its stat block, is spent and rolls to recharge at
    its turn; and damage applied from a card is undone from the token panel, so the card can be applied
    again. Players never see the lair's actions, a Stealth roll or a passive Perception."""
    import yaml
    packs = server.campaigns / "lantern_road" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture-lair.yaml").write_text(yaml.safe_dump(LAIR_PACK, sort_keys=False), encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        base = f"/api/campaigns/{cid}"
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
        dm.get_by_test_id("add-monster-q").fill("fixture lair")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Fixture Lair Beast$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(3)
        # the beast gets room of its own, a few squares from Aria
        tb = call(dm, "GET", f"{base}/table")[1]
        at = {t["name"]: t for t in tb["tokens"]}
        x = at["Aria"]["x"] - 4 if at["Aria"]["x"] >= 4 else at["Aria"]["x"] + 3
        assert call(dm, "PATCH", f"{base}/tokens/{at['Fixture Lair Beast']['id']}",
                    {"x": x, "y": min(at["Aria"]["y"], tb["scene"]["rows"] - 2)})[0] == 200

        # T6.45: adding the tokens brings the beast's lair at 20; players see a row named "Lair"
        dm.get_by_test_id("init-add-all").click()
        rows = dm.get_by_test_id("init-entry")
        expect(rows).to_have_count(4)
        expect(rows.filter(has_text="Lair (Fixture Lair Beast)")).to_have_count(1)
        # a player sees the lair while they see its creature, by the name "Lair" and nothing of the creature
        expect(p1.get_by_test_id("init-entry").filter(has_text="Aria")).to_have_count(1)
        expect(p1.get_by_test_id("init-entry").locator(".who").filter(has_text=re.compile(r"^\s*Lair\s*$"))).to_have_count(
            1 if token(p1, "Fixture Lair Beast").count() else 0)
        expect(p1.get_by_test_id("initiative")).not_to_contain_text("Lair (")
        tr = call(dm, "GET", f"{base}/table")[1]["initiative"]
        for e in tr["entries"]:
            if e.get("token") is not None:
                n = {"Aria": 15, "Fixture Lair Beast": 12, "Goblin": 8}[e["name"]]
                assert call(dm, "POST", f"{base}/initiative/set", {"entry": e["id"], "init": n})[0] == 200
        expect(rows.first).to_contain_text("Lair (Fixture Lair Beast)")       # 20 goes first

        # T6.47: the monsters sneak; the suite rolls their Stealth against Aria's passive Perception
        dm.get_by_test_id("init-sneak-side").select_option("monsters")
        dm.get_by_test_id("init-sneak-group").check()
        expect(dm.get_by_test_id("init-start")).to_have_text("Roll surprise, start")
        shot_of(dm.get_by_test_id("initiative"), "combat_open_sneak_form")
        dm.get_by_test_id("init-start").click()
        surprise = dm.get_by_test_id("log-note").filter(has_text="Surprise (the monsters sneak, a group check)")
        expect(surprise).to_have_count(1)
        text = surprise.inner_text()
        assert "Goblin Stealth" in text and "Fixture Lair Beast Stealth" in text and "Aria (passive Perception" in text
        expect(dm.get_by_test_id("log-turn").filter(has_text="round 1:")).to_have_count(1)
        expect(p1.get_by_test_id("log-turn").filter(has_text="round 1:")).to_have_count(1)
        caught = p1.get_by_test_id("log-note").filter(has_text="Aria is caught by surprise")
        expect(caught).to_have_count(1 if re.search(r"Aria \(passive Perception \d+\): surprised", text) else 0)
        for pg in (p1, p2):
            expect(pg.get_by_test_id("log")).not_to_contain_text("passive Perception")
            expect(pg.get_by_test_id("log")).not_to_contain_text("Stealth")
            expect(pg.get_by_test_id("init-surprised")).to_have_count(0)

        # T6.45: the lair holds the turn at 20; the GM sees its actions and the rule, and uses one
        turn = dm.get_by_test_id("lair-turn")
        expect(turn.get_by_test_id("lair-action")).to_have_count(2)
        expect(turn).to_contain_text("not the same one two rounds running")
        expect(dm.get_by_test_id("log-note").filter(has_text="Lair (Fixture Lair Beast): lair actions on initiative 20")).to_have_count(1)
        turn.get_by_test_id("lair-use").first.click()
        expect(turn.get_by_test_id("lair-use").first).to_have_text("used")
        expect(turn.get_by_test_id("lair-use").last).to_be_disabled()
        expect(dm.get_by_test_id("log-note").filter(has_text="Lair (Fixture Lair Beast): Rumble")).to_have_count(1)
        shot_of(dm.get_by_test_id("initiative"), "combat_open_lair_turn")
        expect(p1.get_by_test_id("lair-turn")).to_have_count(0)
        # review H5: a lair action used by mistake is taken back, then used again
        turn.get_by_test_id("lair-undo").click()
        expect(turn.get_by_test_id("lair-use").first).to_have_text("use")
        expect(turn.get_by_test_id("lair-use").last).to_be_enabled()
        expect(dm.get_by_test_id("log-note").filter(has_text="Rumble taken back")).to_have_count(1)
        turn.get_by_test_id("lair-use").first.click()
        expect(turn.get_by_test_id("lair-use").first).to_have_text("used")

        # T6.46: the beast's Lash, from its stat block, is spent by the attack and can't be sent again
        token(dm, "Aria").click()
        token(dm, "Fixture Lair Beast").click()
        mon = dm.get_by_test_id("tp-monster")
        expect(mon.get_by_test_id("tp-recharge")).to_have_text("Lash: ready")
        mon.get_by_test_id("tp-statblock").click()
        block = dm.get_by_test_id("tp-block")
        expect(mon.get_by_test_id("tp-target").locator("option:checked")).to_have_text("Aria")
        expect(block.get_by_test_id("recharge-Lash")).to_have_text("ready")
        block.get_by_test_id("attack-Lash").click()
        expect(dm.get_by_test_id("roll-card").filter(has_text="Fixture Lair Beast: Lash attack vs Aria")).to_have_count(1)
        expect(block.get_by_test_id("recharge-Lash")).to_have_text("spent")
        expect(block.get_by_test_id("attack-Lash")).to_be_disabled()
        expect(mon.get_by_test_id("tp-recharge")).to_have_text("Lash: spent")
        shot_of(block, "combat_open_block_spent")
        shot_of(mon, "combat_open_panel_spent")

        # T6.48: the Lash's acid, rolled at Aria and applied from the card, then undone from her token
        block.locator("[data-testid=sb-action][data-name='Lash']").get_by_role("button", name=re.compile("2d6")).click()
        dcard = dm.get_by_test_id("roll-card").filter(has_text="Fixture Lair Beast: Lash Acid damage vs Aria").last
        expect(dcard).to_contain_text("acid")
        hp = next(t["hp"] for t in call(dm, "GET", f"{base}/table")[1]["tokens"] if t["name"] == "Aria")
        dcard.get_by_test_id("card-apply").click()
        expect(dcard.get_by_test_id("card-applied")).to_have_count(1)
        pcard = p1.get_by_test_id("roll-card").filter(has_text="Lash Acid damage vs Aria").last
        expect(pcard.get_by_test_id("card-applied")).to_have_count(1)
        took = hp - next(t["hp"] for t in call(dm, "GET", f"{base}/table")[1]["tokens"] if t["name"] == "Aria")
        assert took > 0
        block.get_by_test_id("tp-block-close").click()
        token(dm, "Aria").click()
        row = dm.get_by_test_id("tp-undo-row")
        expect(row).to_contain_text(f"last: {took} damage")
        shot_of(row, "combat_open_undo_row")
        row.get_by_test_id("tp-undo").click()
        expect(dm.get_by_test_id("tp-hp")).to_contain_text(f"HP {hp}")
        expect(dcard.get_by_test_id("card-applied")).to_have_count(0)
        expect(dcard.get_by_test_id("card-apply")).to_have_count(1)
        expect(pcard.get_by_test_id("card-applied")).to_have_count(0)
        expect(dm.get_by_test_id("log-note").filter(has_text="undid the last damage to Aria")).to_have_count(1)
        expect(p1.get_by_test_id("log-note").filter(has_text="undid the last damage to Aria")).to_have_count(1)
        expect(dm.get_by_test_id("tp-undo-row")).to_have_count(0)

        # T6.46: the beast's turn rolls a d6 for the spent Lash, in the GM's log only
        recharge = dm.get_by_test_id("log-note").filter(has_text="Fixture Lair Beast: Lash: recharge roll")
        for _ in range(3):
            if recharge.count():
                break
            next_turn(dm)
        expect(recharge).to_have_count(1)
        expect(p1.get_by_test_id("log-turn")).to_have_count(dm.get_by_test_id("log-turn").count())
        rolled = int(re.search(r"recharge roll (\d)", recharge.inner_text()).group(1))
        token(dm, "Fixture Lair Beast").click()
        expect(dm.get_by_test_id("tp-monster").get_by_test_id("tp-recharge")).to_have_text(
            "Lash: ready" if rolled >= 5 else "Lash: spent")
        for pg in (p1, p2):
            log = pg.get_by_test_id("log")
            for secret in ("recharge", "Rumble", "lair actions", "passive Perception", "Stealth"):
                expect(log).not_to_contain_text(secret)
        shot(dm, "combat_open_dm_table")
        shot(p1, "combat_open_player_table")
        browser.close()


ALERT_PACK = {"pack": "fixture-alert", "audience": "all", "entries": [
    {"kind": "feat", "slug": "fixture-alert", "name": "Fixture Alert", "data": {
        "desc": ["Fixture feat: can't be surprised."], "no_surprise": True}}]}
ALERT_FIGHTER = {"name": "Aria", "race": "human", "background": "acolyte", "classes": [{"cls": "fighter", "level": 4}],
                 "abilities": {"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 8},
                 "saves": ["str", "con"], "skills": {"athletics": "proficient", "perception": "proficient"},
                 "armor": "chain-mail", "shield": True, "weapons": [{"slug": "longsword", "proficient": True}],
                 "advances": [{"cls": "fighter", "level": 4, "feat": "fixture-alert"}]}


def test_phase6_monster_tail(server):
    """T6.61-T6.64: a fighter with a pack feat that says she can't be surprised is left out of the goblins'
    surprise, with the reason in the GM's log; the GM casts an SRD mage's slotted spells from its stat block
    until the 3rd-level slots run out, upcasts one, gives a slot back, and rests the token short (slots stay)
    and long (they come back); players see none of it; and the DM deletes the campaign, which sends everyone
    back to their campaign list."""
    import yaml
    packs = server.campaigns / "lantern_road" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture-alert.yaml").write_text(yaml.safe_dump(ALERT_PACK, sort_keys=False), encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        base = f"/api/campaigns/{cid}"
        status, made = call(p1, "POST", f"{base}/characters", ALERT_FIGHTER)
        assert status == 200, made
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p1.get_by_test_id("map-image")).to_be_attached()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        for q, name in (("goblin", "Goblin"), ("mage", "Mage")):
            dm.get_by_test_id("add-monster-q").fill(q)
            dm.get_by_test_id("add-monster").filter(has_text=re.compile(rf"^\+ {name}$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(3)

        # T6.61: the monsters sneak; Aria can't be surprised, whatever they roll
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(3)
        tr = call(dm, "GET", f"{base}/table")[1]["initiative"]
        for e in tr["entries"]:
            n = {"Aria": 15, "Goblin": 12, "Mage": 8}[e["name"]]
            assert call(dm, "POST", f"{base}/initiative/set", {"entry": e["id"], "init": n})[0] == 200
        dm.get_by_test_id("init-sneak-side").select_option("monsters")
        dm.get_by_test_id("init-start").click()
        surprise = dm.get_by_test_id("log-note").filter(has_text="Surprise (the monsters sneak")
        expect(surprise).to_have_count(1)
        expect(surprise).to_contain_text(re.compile(r"Aria \(passive Perception \d+\): can't be surprised \(Fixture Alert\)"))
        expect(dm.get_by_test_id("init-entry").filter(has_text="Aria").get_by_test_id("init-surprised")).to_have_count(0)
        expect(p1.get_by_test_id("log-turn").filter(has_text="round 1:")).to_have_count(1)
        expect(p1.get_by_test_id("log-note").filter(has_text="Aria is caught by surprise")).to_have_count(0)
        shot_of(surprise, "monster_tail_surprise_line")

        # T6.63: the mage's stat block has slot pips; Fireball spends 3rd-level slots until none are left
        token(dm, "Aria").click()
        token(dm, "Mage").click()
        mon = dm.get_by_test_id("tp-monster")
        expect(mon.get_by_test_id("tp-slots")).to_contain_text("3rd 3/3")
        mon.get_by_test_id("tp-statblock").click()
        block = dm.get_by_test_id("tp-block")
        third = block.get_by_test_id("slots-3")
        expect(third.locator(".pip.on")).to_have_count(3)
        # one cast a spell: Fireball fills in the group save at the level picked, and asking it spends the slot
        form, fireball = dm.get_by_test_id("save-form"), block.get_by_test_id("sb-cast-fireball")

        def ask_fireball(dice, level):
            expect(form.get_by_test_id("save-label")).to_have_value("Mage: Fireball")
            expect(form.get_by_test_id("save-damage")).to_have_value(dice)
            expect(form.get_by_test_id("save-source")).to_have_text(f"Asking it uses Fireball with a {level}-level slot.")
            form.locator("[data-testid=save-pick][data-name='Goblin']").check()
            form.get_by_test_id("save-ask").click()

        expect(block.locator("[data-testid=cast-Fireball]")).to_have_count(0)
        for left in (2, 1, 0):
            fireball.click()
            expect(form).to_be_visible()
            expect(third.locator(".pip.on")).to_have_count(left + 1)          # nothing is spent until it's asked
            ask_fireball("8d6", "3rd")
            expect(form).to_have_count(0)
            expect(dm.get_by_test_id("log-note").filter(
                has_text=f"Mage: Fireball with a 3rd-level slot ({left} of 3 left)")).to_have_count(1)
        expect(third.locator(".pip.on")).to_have_count(0)
        expect(fireball).to_be_disabled()
        expect(fireball).to_have_attribute("title", "No 3rd-level slots left")
        mage = next(t["id"] for t in call(dm, "GET", f"{base}/table")[1]["tokens"] if t["name"] == "Mage")
        status, out = call(dm, "POST", f"{base}/tokens/{mage}/monster", {"op": "use", "action": "spell:Fireball"})
        assert status == 409 and "no 3rd-level slots left (3 of 3 used)" in out["detail"], out
        expect(mon.get_by_test_id("tp-slots")).to_contain_text("3rd 0/3")
        # upcast with a 4th-level slot, then give a 3rd-level one back
        block.get_by_test_id("cast-level").select_option("4")
        expect(fireball).to_have_text("cast (4th)")
        expect(block.get_by_test_id("sb-cast-cone-of-cold")).to_have_text("cast")
        fireball.click()
        ask_fireball("9d6", "4th")
        expect(dm.get_by_test_id("log-note").filter(has_text="Mage: Fireball with a 4th-level slot (2 of 3 left)")).to_have_count(1)
        # review R18: Ice Storm brings both its types, and only the hail grows
        block.get_by_test_id("cast-level").select_option("5")
        block.get_by_test_id("sb-cast-ice-storm").click()
        expect(form.get_by_test_id("save-damage")).to_have_value("3d8")
        expect(form.get_by_test_id("save-dtype")).to_have_value("bludgeoning")
        expect(form.get_by_test_id("save-damage-2")).to_have_value("4d6")
        expect(form.get_by_test_id("save-dtype-2")).to_have_value("cold")
        form.get_by_role("button", name="Cancel").click()
        block.get_by_test_id("cast-level").select_option("0")
        block.get_by_test_id("sb-cast-ice-storm").click()
        form.locator("[data-testid=save-pick][data-name='Goblin']").check()
        shot_of(form, "monster_tail_ice_storm_form")
        form.get_by_test_id("save-ask").click()
        ice = dm.get_by_test_id("save-card").filter(has_text="Mage: Ice Storm").get_by_test_id("save-dmg")
        expect(ice).to_have_text(re.compile(r"^\d+ bludgeoning \(2d8\) \+ \d+ cold \(4d6\), half on a success$"))
        expect(dm.get_by_test_id("log-note").filter(has_text="Mage: Ice Storm with a 4th-level slot (1 of 3 left)")).to_have_count(1)
        # the slot goes before the save is asked: the save is refused and the form says why
        block.get_by_test_id("cast-level").select_option("5")
        fireball.click()
        expect(form.get_by_test_id("save-damage")).to_have_value("10d6")
        saves = len(call(dm, "GET", f"{base}/table")[1]["saves"])
        assert call(dm, "POST", f"{base}/tokens/{mage}/monster", {"op": "use", "action": "slot:5"})[0] == 200
        ask_fireball("10d6", "5th")
        expect(dm.get_by_test_id("saves")).to_contain_text("no 5th-level slots left")
        assert len(call(dm, "GET", f"{base}/table")[1]["saves"]) == saves
        form.get_by_role("button", name="Cancel").click()
        # upcast damage spends its slot and rolls more darts; a refused slot rolls nothing
        block.get_by_test_id("cast-level").select_option("2")
        block.get_by_test_id("sb-cast-magic-missile").click()
        missile = dm.get_by_test_id("roll-card").filter(has_text="Mage: Magic Missile damage")
        expect(missile).to_have_count(1)
        expect(missile).to_contain_text("4d4")
        expect(dm.get_by_test_id("log-note").filter(has_text="Magic Missile with a 2nd-level slot (2 of 3 left)")).to_have_count(1)
        full = lambda route: route.fulfill(status=409, content_type="application/json", body='{"detail": "no slots left"}')
        dm.route(f"**/tokens/{mage}/monster", lambda route: full(route) if route.request.method == "POST" else route.continue_())
        block.get_by_test_id("sb-cast-magic-missile").click()
        expect(block).to_contain_text("no slots left")
        dm.unroute(f"**/tokens/{mage}/monster")
        # a spell with nothing to roll still spends its slot
        block.get_by_test_id("sb-cast-misty-step").click()
        expect(block.get_by_test_id("sb-cast-note")).to_contain_text("Misty Step has nothing to roll")
        expect(dm.get_by_test_id("log-note").filter(has_text="Misty Step with a 2nd-level slot (1 of 3 left)")).to_have_count(1)
        expect(missile).to_have_count(1)
        block.get_by_test_id("cast-level").select_option("0")
        block.get_by_test_id("slot-undo-3").click()
        expect(third.locator(".pip.on")).to_have_count(1)
        shot_of(block.get_by_test_id("sb-action").filter(has=dm.get_by_test_id("sb-slots")), "monster_tail_block_slots")
        shot_of(mon, "monster_tail_panel_slots")

        # T6.62: a short rest leaves slots spent; a long rest gives them back
        mon.get_by_test_id("monster-short-rest").click()
        expect(dm.get_by_test_id("log-note").filter(has_text="Mage finishes a short rest")).to_have_count(1)
        expect(mon.get_by_test_id("tp-slots")).to_contain_text("3rd 1/3")
        mon.get_by_test_id("monster-long-rest").click()
        expect(dm.get_by_test_id("log-note").filter(has_text="Mage finishes a long rest")).to_have_count(1)
        expect(mon.get_by_test_id("tp-slots")).to_contain_text("3rd 3/3")
        expect(third.locator(".pip.on")).to_have_count(3)
        shot(dm, "monster_tail_dm_table")
        shot(p1, "monster_tail_player_table")
        for pg in (p1, p2):
            log = pg.get_by_test_id("log")
            for secret in ("Fireball", "slot", "Fixture Alert", "short rest", "passive Perception"):
                expect(log).not_to_contain_text(secret)

        # a counted innate spell uses the same button: one that rolls nothing spends its use, and it can be given back
        block.get_by_test_id("tp-block-close").click()
        dm.get_by_test_id("add-monster-q").fill("drow")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Drow$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        token(dm, "Drow").click()
        dm.get_by_test_id("tp-monster").get_by_test_id("tp-statblock").click()
        dark, left = block.get_by_test_id("sb-cast-darkness"), block.get_by_test_id("uses-spell:Darkness")
        expect(left).to_have_text("1/1")
        dark.click()
        expect(left).to_have_text("0/1")
        expect(dark).to_be_disabled()
        block.get_by_role("button", name="Give back a use of Darkness").click()
        expect(left).to_have_text("1/1")
        block.get_by_test_id("sb-cast-faerie-fire").click()
        form.locator("[data-testid=save-pick][data-name='Goblin']").check()
        expect(block.get_by_test_id("uses-spell:Faerie-Fire")).to_have_text("1/1")
        form.get_by_test_id("save-ask").click()
        expect(block.get_by_test_id("uses-spell:Faerie-Fire")).to_have_text("0/1")

        # T6.64: the DM deletes the campaign, typing its title; everyone is back at their list
        block.get_by_test_id("tp-block-close").click()
        open_screen(dm)
        box = dm.get_by_test_id("campaign-delete")
        box.locator("summary").click()
        go = box.get_by_test_id("campaign-delete-go")
        expect(go).to_be_disabled()
        box.get_by_test_id("campaign-delete-title").fill("Lantern Road")
        expect(go).to_be_disabled()
        box.get_by_test_id("campaign-delete-title").fill("Lantern Road (demo)")
        shot_of(box, "monster_tail_delete_box")
        go.click()
        expect(dm).to_have_url(re.compile(r"#/$"))
        expect(dm.get_by_test_id("campaign-link")).to_have_count(0)
        assert call(p1, "GET", base)[0] == 403
        p1.goto(server.url)
        expect(p1.get_by_test_id("campaign-link")).to_have_count(0)
        browser.close()


# an invented subclass whose maneuvers spend its own dice (T6.74); no book content
TACTICS_PACK = {"pack": "fixture-tactics", "audience": "all", "entries": [
    {"kind": "subclass", "slug": "test-tactician", "name": "Test Tactician", "data": {
        "class": "fighter",
        "resources": [{"id": "tactic-dice", "name": "Tactic Dice", "max": {3: 4, 7: 5}, "refill": "short",
                       "die": {3: "d8", 10: "d10"}}],
        "features": [{"level": 3, "name": "Tactics", "slug": "test-tactics", "choose": {"count": {3: 2}, "options": [
            {"name": "Shove Strike", "slug": "shove-strike", "effect": {"spends": "tactic-dice", "adds": "damage"}},
            {"name": "Steady Breath", "slug": "steady-breath", "effect": {"spends": "tactic-dice", "adds": "roll"}}]}}]}}]}


def test_phase6_spell_tail(server):
    """T6.70-T6.75: Bram casts Scorching Ray at two goblins (two rays at one) and Aria sees hits without their AC;
    Fireball asks the goblins' saves; Moonbeam rolls nothing at cast and its later damage comes from its log
    line. Aria's sheet (fighter 3, paladin 2) shows Dueling and Great Weapon Fighting in its numbers, an off-hand button, and a fixture
    maneuver that spends a die and rides on a damage roll. The nits: the tab keys, the DM's rail across 1100 px
    and Escape, and seven tabs on a phone."""
    import yaml
    packs = server.campaigns / "lantern_road" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "fixture-tactics.yaml").write_text(yaml.safe_dump(TACTICS_PACK, sort_keys=False), encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        cid = re.search(r"/campaign/(\d+)", dm.url).group(1)
        base = f"/api/campaigns/{cid}"
        bram = {"name": "Bram", "race": "human", "background": "acolyte", "classes": [{"cls": "wizard", "level": 5}],
                "abilities": {"str": 10, "dex": 14, "con": 14, "int": 16, "wis": 12, "cha": 10}, "saves": ["int", "wis"],
                "skills": {}, "armor": None, "shield": False, "weapons": [],
                "spells": [{"slug": "scorching-ray", "prepared": True}, {"slug": "fireball", "prepared": True},
                           {"slug": "moonbeam", "source": "other"}]}
        status, got = call(p2, "POST", f"{base}/characters", bram)
        assert status == 200, got
        # a cleric for the two-type Flame Strike (review R18)
        status, got = call(p2, "POST", f"{base}/characters", {**bram, "name": "Sera", "classes": [{"cls": "cleric", "level": 11}],
                                                               "saves": ["wis", "cha"], "spells": [{"slug": "flame-strike", "prepared": True}]})
        assert status == 200, got
        aria = {"name": "Aria", "race": "human", "background": "acolyte",
                "classes": [{"cls": "fighter", "level": 3, "subclass": "test-tactician"}, {"cls": "paladin", "level": 2}],
                "abilities": {"str": 16, "dex": 12, "con": 14, "int": 10, "wis": 12, "cha": 13}, "saves": ["str", "con"],
                "skills": {}, "armor": "chain-mail", "shield": True,
                "weapons": [{"slug": "longsword"}, {"slug": "greatsword"}, {"slug": "shortsword"}],
                "choices": [{"cls": "fighter", "level": 1, "feature": "fighter-fighting-style",
                             "choice": "fighter-fighting-style-dueling"},
                            {"cls": "paladin", "level": 2, "feature": "paladin-fighting-style",
                             "choice": "fighting-style-great-weapon-fighting"},
                            {"cls": "fighter", "level": 3, "feature": "test-tactics", "choice": "shove-strike"},
                            {"cls": "fighter", "level": 3, "feature": "test-tactics", "choice": "steady-breath"}]}
        status, got = call(p1, "POST", f"{base}/characters", aria)
        assert status == 200, got
        # a second character with the same maneuvers, for switching sheets (review R6)
        status, got = call(p1, "POST", f"{base}/characters", {**aria, "name": "Wren", "classes": aria["classes"][:1],
                                                               "choices": [c for c in aria["choices"] if c["cls"] == "fighter"]})
        assert status == 200, got

        # the DM sets the table: the map, Bram's token and two goblins beside him
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-activate").click()
        expect(p2.get_by_test_id("map-image")).to_be_attached()
        dm.get_by_test_id("add-pc").filter(has_text="Bram").click()
        dm.get_by_test_id("add-monster-q").fill("goblin")
        for n in (2, 3):
            dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Goblin$")).click()
            expect(dm.get_by_test_id("token")).to_have_count(n)
        tb = call(dm, "GET", f"{base}/table")[1]
        me = next(t for t in tb["tokens"] if t["name"] == "Bram")
        gobs = [t["id"] for t in tb["tokens"] if t["kind"] == "monster"]
        for i, g in enumerate(gobs):
            assert call(dm, "PATCH", f"{base}/tokens/{g}", {"x": me["x"] + 1, "y": me["y"] + i})[0] == 200
        seen = {t["id"] for t in call(p2, "GET", f"{base}/table")[1]["tokens"]}
        assert set(gobs) <= seen, "Bram should see both goblins"

        # T6.70, T6.71: Scorching Ray from a level 2 slot, two rays at one goblin and one at the other
        p2.get_by_test_id("tab-characters").click()
        p2.get_by_test_id("char-row").filter(has_text="Bram").click()
        p2.get_by_test_id("spell-cast-scorching-ray").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_visible()
        p2.get_by_test_id("cast-slot-2").check()
        expect(p2.get_by_test_id("cast-target-count")).to_contain_text("0 of 3")
        p2.get_by_test_id(f"cast-target-{gobs[0]}").fill("2")
        p2.get_by_test_id(f"cast-target-{gobs[1]}").fill("1")
        expect(p2.get_by_test_id("cast-target-count")).to_contain_text("3 of 3")
        shot(p2, "spell_tail_cast_targets")
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_hidden()
        rays = dm.get_by_test_id("roll-card").filter(has_text="Scorching Ray")
        expect(rays).to_have_count(3)
        expect(rays.get_by_test_id("card-ac")).to_have_count(3)
        expect(rays.filter(has_text="vs Goblin")).to_have_count(3)
        seen_rays = p1.get_by_test_id("roll-card").filter(has_text="Scorching Ray")
        expect(seen_rays).to_have_count(3)
        expect(seen_rays.get_by_test_id("card-verdict")).to_have_count(3)
        expect(seen_rays.get_by_test_id("card-ac")).to_have_count(0)            # the goblins' AC stays the GM's

        # a save spell: Fireball asks both goblins' Dex saves, rolled at once, with its damage on the save
        p2.get_by_test_id("spell-cast-fireball").click()
        p2.get_by_test_id("cast-slot-3").check()
        for g in gobs:
            p2.get_by_test_id(f"cast-target-{g}").check()
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_hidden()
        dm.get_by_test_id("tab-table").click()
        card = dm.get_by_test_id("save-card").filter(has_text="Bram: Fireball")
        expect(card).to_be_visible()
        expect(card.get_by_test_id("save-entry")).to_have_count(2)
        expect(dm.get_by_test_id("roll-card").filter(has_text="Fireball")).to_have_count(0)
        sv = call(dm, "GET", f"{base}/table")[1]["saves"][-1]
        assert sv["dc"] == 14 and sv["ability"] == "dex" and all(e["roll"] for e in sv["entries"])
        shot(dm, "spell_tail_dm_fireball_save")

        # T6.71 from a stat block: a mage's Fire Bolt at Bram rolls as the monster; its Fireball fills the save
        dm.get_by_test_id("add-monster-q").fill("mage")
        dm.get_by_test_id("add-monster").filter(has_text=re.compile(r"^\+ Mage$")).click()
        expect(dm.get_by_test_id("token")).to_have_count(4)
        token(dm, "Bram").click()
        token(dm, "Mage").click()
        mon = dm.get_by_test_id("tp-monster")
        mon.get_by_test_id("tp-statblock").click()
        block = dm.get_by_test_id("tp-block")
        expect(mon.get_by_test_id("tp-target").locator("option:checked")).to_have_text("Bram")
        block.get_by_test_id("sb-cast-fire-bolt").click()
        bolt = dm.get_by_test_id("roll-card").filter(has_text="Mage: Fire Bolt vs Bram")
        expect(bolt).to_have_count(1)
        expect(bolt.get_by_test_id("card-ac")).to_have_text("AC 12")
        seen_bolt = p2.get_by_test_id("roll-card").filter(has_text="Mage: Fire Bolt vs Bram")
        expect(seen_bolt.get_by_test_id("card-verdict")).to_have_count(1)
        expect(seen_bolt).not_to_contain_text("d20")
        # review R13: a spell with no attack or save rolls its damage at the target
        block.get_by_test_id("sb-cast-magic-missile").click()
        expect(dm.get_by_test_id("roll-card").filter(has_text="Mage: Magic Missile damage vs Bram")).to_contain_text("3d4")
        expect(p2.get_by_test_id("roll-card").filter(has_text="Mage: Magic Missile damage")).to_have_count(1)
        block.get_by_test_id("sb-cast-fireball").click()
        expect(dm.get_by_test_id("save-form")).to_be_visible()
        expect(dm.get_by_test_id("save-dc")).to_have_value("14")
        expect(dm.get_by_test_id("save-label")).to_have_value("Mage: Fireball")
        shot_of(block, "spell_tail_mage_statblock")

        # T6.72: Moonbeam from a level 3 slot rolls nothing now; its line offers the later damage, upcast
        p2.get_by_test_id("spell-cast-moonbeam").click()
        p2.get_by_test_id("cast-slot-3").check()
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_hidden()
        line = p2.get_by_test_id("log-line").filter(has_text="casts Moonbeam")
        expect(line.get_by_test_id("card-later-when")).to_contain_text("3d10 radiant")
        expect(line.get_by_test_id("card-later-when")).to_contain_text("CON save for half")
        expect(p1.get_by_test_id("log-line").filter(has_text="casts Moonbeam").get_by_test_id("card-later")).to_have_count(0)
        expect(dm.get_by_test_id("log-line").filter(has_text="casts Moonbeam").get_by_test_id("card-later")).to_have_count(1)
        expect(dm.get_by_test_id("roll-card").filter(has_text="Moonbeam")).to_have_count(0)
        p2.get_by_test_id("tab-table").click()
        line.get_by_test_id("card-later").click()
        beam = dm.get_by_test_id("roll-card").filter(has_text="Moonbeam damage")
        expect(beam).to_have_count(1)
        expect(beam).to_contain_text("radiant")
        expect(beam).to_contain_text("3d10")
        shot(p2, "spell_tail_moonbeam_log")

        # review R11: a cast the DM makes for Bram offers its later damage to Bram's player too, and not to Aria's
        dm.get_by_test_id("tab-characters").click()
        dm.get_by_test_id("char-row").filter(has_text="Bram").click()
        dm.get_by_test_id("spell-cast-moonbeam").click()
        expect(dm.get_by_test_id("cast-targets")).to_have_count(0)               # R14: nothing to aim at the cast
        dm.get_by_test_id("cast-slot-2").check()
        dm.get_by_test_id("cast-go").click()
        expect(dm.get_by_test_id("cast-dialog")).to_be_hidden()
        lines = lambda pg: pg.get_by_test_id("log-line").filter(has_text="casts Moonbeam")
        expect(lines(p2).get_by_test_id("card-later")).to_have_count(2)
        expect(lines(p1)).to_have_count(2)
        expect(lines(p1).get_by_test_id("card-later")).to_have_count(0)
        dm.get_by_test_id("tab-table").click()

        # review R18: Flame Strike from a 6th-level slot deals fire and radiant, and the caster picks which one grows
        p2.get_by_test_id("tab-characters").click()
        p2.get_by_test_id("char-row").filter(has_text="Sera").click()
        p2.get_by_test_id("spell-cast-flame-strike").click()
        p2.get_by_test_id("cast-slot-5").check()
        expect(p2.get_by_test_id("cast-grows")).to_have_count(0)
        p2.get_by_test_id("cast-slot-6").check()
        p2.get_by_test_id("cast-grows").select_option("radiant")
        for g in gobs:
            p2.get_by_test_id(f"cast-target-{g}").check()
        shot(p2, "spell_tail_flame_strike_dialog")
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("cast-dialog")).to_be_hidden()
        strike = dm.get_by_test_id("save-card").filter(has_text="Sera: Flame Strike")
        expect(strike.get_by_test_id("save-dmg")).to_have_text(
            re.compile(r"^\d+ fire \(4d6\) \+ \d+ radiant \(5d6\), half on a success$"))
        shot_of(strike, "spell_tail_flame_strike_save")
        strike.get_by_test_id("save-apply").click()
        expect(strike.get_by_test_id("save-applied")).to_have_count(2)

        # T6.73, T6.74: Aria's sheet; Dueling, Great Weapon Fighting and the off hand show in the numbers
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(p1.get_by_test_id("dmg-longsword")).to_contain_text("1d8+5")
        expect(p1.get_by_test_id("atk-notes-longsword")).to_contain_text("Dueling +2")
        expect(p1.get_by_test_id("dmg-greatsword")).to_contain_text("2d6r2+3")
        expect(p1.get_by_test_id("atk-notes-greatsword")).to_contain_text("1s and 2s")
        expect(p1.get_by_test_id("atk-vers-longsword")).to_contain_text("1d10r2+3")
        expect(p1.get_by_test_id("atk-off-shortsword")).to_contain_text("1d6 off hand")
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 4 left")
        p1.get_by_test_id("man-arm-shove-strike").click()
        expect(p1.get_by_test_id("man-arm-shove-strike")).to_have_attribute("aria-pressed", "true")
        expect(p1.get_by_test_id("man-left")).to_contain_text("made from this sheet")
        # review R6: a double tap spends one die and rolls once
        p1.get_by_test_id("dmg-longsword").evaluate("b => { b.click(); b.click(); }")
        hit = dm.get_by_test_id("roll-card").filter(has_text="Aria: Longsword damage + Shove Strike")
        expect(hit).to_have_count(1)
        expect(hit).to_contain_text("1d8")
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 3 left")
        expect(p1.get_by_test_id("man-arm-shove-strike")).to_have_attribute("aria-pressed", "false")
        p1.get_by_test_id("man-use-steady-breath").click()
        expect(dm.get_by_test_id("roll-card").filter(has_text="Aria: Steady Breath")).to_have_count(1)
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 2 left")
        expect(dm.get_by_test_id("log-note").filter(has_text="Aria uses Shove Strike")).to_have_count(1)
        p1.get_by_test_id("sheet-maneuvers").scroll_into_view_if_needed()
        shot(p1, "spell_tail_fighter_sheet")
        p1.get_by_test_id("man-use-steady-breath").evaluate("b => { b.click(); b.click(); }")
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 1 left")
        expect(dm.get_by_test_id("roll-card").filter(has_text="Aria: Steady Breath")).to_have_count(2)
        # an armed maneuver stays with its character: Wren's sheet opens with none, and Aria's comes back with none
        p1.get_by_test_id("man-arm-shove-strike").click()
        p1.get_by_test_id("char-row").filter(has_text="Wren").click()
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 4 left")
        expect(p1.get_by_test_id("man-arm-shove-strike")).to_have_attribute("aria-pressed", "false")
        p1.get_by_test_id("dmg-longsword").click()
        wren = dm.get_by_test_id("roll-card").filter(has_text="Wren: Longsword damage")
        expect(wren).to_have_count(1)
        expect(wren).not_to_contain_text("Shove Strike")
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 4 left")
        expect(dm.get_by_test_id("roll-card").filter(has_text="Longsword damage")).to_have_count(2)
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(p1.get_by_test_id("man-left")).to_contain_text("Tactic Dice: 1 left")
        expect(p1.get_by_test_id("man-arm-shove-strike")).to_have_attribute("aria-pressed", "false")

        # T6.75, P6: Left and Right move along the tabs; Up and Down leave them alone
        dm.get_by_test_id("tab-table").focus()
        dm.keyboard.press("ArrowDown")
        expect(dm.get_by_test_id("tab-table")).to_have_attribute("aria-selected", "true")
        dm.keyboard.press("ArrowRight")
        expect(dm.get_by_test_id("tab-sessions")).to_have_attribute("aria-selected", "true")
        dm.keyboard.press("ArrowLeft")
        expect(dm.get_by_test_id("tab-table")).to_have_attribute("aria-selected", "true")
        # P8: across 1100 px the rail folds and opens again; as a drawer, Escape shuts it
        dm.set_viewport_size({"width": 1000, "height": 800})
        expect(dm.get_by_test_id("scene-panel")).to_be_hidden()
        dm.get_by_test_id("rail-fold").click()
        expect(dm.get_by_test_id("scene-panel")).to_be_visible()
        dm.keyboard.press("Escape")
        expect(dm.get_by_test_id("scene-panel")).to_be_hidden()
        dm.set_viewport_size({"width": 1440, "height": 900})
        expect(dm.get_by_test_id("scene-panel")).to_be_visible()
        # P5: the DM's seven tabs fit a phone's bar, none cut short
        ph = same_login(browser, dm, dm.url, **PHONE)
        bar = ph.get_by_test_id("campaign-tabs")
        expect(bar.locator('[role="tab"]')).to_have_count(7)
        assert bar.evaluate("b => b.scrollWidth <= b.clientWidth"), "the tab bar scrolls"
        assert ph.eval_on_selector_all('[data-testid=campaign-tabs] [role="tab"] .lbl-short',
                                       "els => els.every(e => e.scrollWidth <= e.parentElement.clientWidth)")
        for t in ph.get_by_test_id("campaign-tabs").locator('[role="tab"]').all():
            box = t.bounding_box()
            assert box and box["x"] >= 0 and box["x"] + box["width"] <= 375.5
        shot_of(bar, "spell_tail_dm_phone_tabs")
        browser.close()


def test_phase7_gear(server):
    """T7.1-T7.5: a cloak from the loot parcel is linked, and it raises AC once it's attuned and worn. Its card opens
    from the sheet. A typed belt is linked by name. A wand's charges are used, refused past the end and come back when
    a rest passes dawn. A wizard's Mage Armor sets the AC until a long rest."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_caster(p2, "Bram", "wizard", 3)

        # the DM types a cloak and a wand into the parcel, and both are recognised
        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-row")).to_have_count(2)
        dm.get_by_test_id("loot-lines").fill("Cloak of Protection\nWand of Fireballs")
        dm.get_by_test_id("loot-add").click()
        expect(dm.get_by_test_id("loot-item").filter(has_text="linked")).to_have_count(2)
        for i, who in enumerate(("Aria", "Bram")):
            dm.get_by_test_id("loot-to").nth(i).select_option(label=who)
        dm.get_by_test_id("loot-award").click()
        expect(dm.get_by_test_id("loot-item")).to_have_count(0)

        # Aria's cloak does nothing until she attunes to it, and then counts
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        expect(p1.get_by_test_id("inv-state-0")).to_have_text("+1 AC, +1 to saves: not worn")
        p1.get_by_test_id("inv-worn-0").check()
        expect(p1.get_by_test_id("inv-state-0")).to_contain_text("attune to it first")
        expect(p1.get_by_test_id("sheet-ac")).to_contain_text("16")
        p1.get_by_test_id("inv-attune-0").check()
        expect(p1.get_by_test_id("sheet-ac")).to_contain_text("17")
        expect(p1.get_by_test_id("sheet-changes")).to_contain_text("+1 AC Cloak of Protection")
        p1.get_by_test_id("inv-card-0").click()
        expect(p1.get_by_test_id("item-card-dialog")).to_contain_text("while you wear this cloak")
        shot(p1, "p7_item_card")
        p1.get_by_test_id("item-card-close").click()

        # a belt she typed in is linked to its entry, and attuning puts it on
        p1.get_by_test_id("inv-new").fill("Dwarf belt")
        p1.get_by_test_id("inv-add").click()
        p1.get_by_test_id("inv-link-1").click()
        p1.get_by_test_id("inv-link-search").fill("belt of dwarvenkind")
        p1.get_by_test_id("inv-hit-belt-of-dwarvenkind").click()
        p1.get_by_test_id("inv-attune-1").check()
        expect(p1.get_by_test_id("inv-worn-1")).to_be_checked()
        expect(p1.get_by_test_id("score-con")).to_contain_text("17")
        expect(p1.get_by_test_id("def-line")).to_have_text("resistant: poison")
        shot(p1, "p7_gear_sheet")
        p1.get_by_test_id("inv-worn-1").uncheck()
        expect(p1.get_by_test_id("score-con")).to_contain_text("15")
        expect(p1.get_by_test_id("def-line")).to_have_text("none")

        # Bram uses the wand's charges; the count and the log agree
        p2.get_by_test_id("tab-characters").click()
        p2.get_by_test_id("char-row").filter(has_text="Bram").click()
        for left in range(6, -1, -1):
            p2.get_by_test_id("inv-use-0").click()
            expect(p2.get_by_test_id("inv-charges-0")).to_contain_text(f"{left} of 7 charges")
        expect(p2.get_by_test_id("inv-use-0")).to_be_disabled()
        expect(p1.get_by_test_id("log-note").filter(has_text="uses 1 charge of Wand of Fireballs (0 of 7 left)")).to_have_count(1)

        # Mage Armor from a cast
        ac = p2.get_by_test_id("sheet-ac")
        expect(ac).to_contain_text("11")
        add_spell(p2, "mage armor", "mage-armor")
        p2.get_by_test_id("spell-prep-mage-armor").check()
        p2.get_by_test_id("spell-cast-mage-armor").click()
        p2.get_by_test_id("cast-go").click()
        expect(ac).to_contain_text("14")
        expect(p2.get_by_test_id("mage-armor")).to_be_checked()
        shot(p2, "p7_mage_armor")

        # three long rests pass a dawn: some charges are back, and Mage Armor is over
        dm.get_by_test_id("party-all").click()
        for n in range(3):
            dm.get_by_test_id("rest-long").click()
            dm.get_by_test_id("confirm-ok").click()
            expect(p1.get_by_test_id("log-rest")).to_have_count(n + 1)
            expect(dm.get_by_test_id("rest-long")).to_be_enabled()
        expect(p2.get_by_test_id("inv-charges-0")).not_to_contain_text("0 of 7 charges")
        expect(p1.get_by_test_id("log-note").filter(has_text="At dawn, Bram's Wand of Fireballs regains")).to_have_count(1)
        expect(ac).to_contain_text("11")
        browser.close()


def test_phase7_desk(server):
    """T7.6-T7.12: the DM backs up, reads a house rule, travels with encounter rolls, opens one as a fight rated by
    the campaign's own thresholds, closes a quest, reads the party's AC and passives, and marks reactions."""
    folder = server.campaigns / "lantern_road"
    levels = "\n".join(f"  {n}: [{40 * n}, {80 * n}, {120 * n}, {160 * n}]" for n in range(1, 21))
    for name, text in {                                   # invented numbers and rules
            "encounter_rules.yaml": f"name: Lantern Road rules\nthresholds:\n{levels}\nmultipliers: {{1: 1, 2: 1.2}}\n",
            "packs/house.yaml": "pack: house\naudience: all\nentries:\n- {kind: rule, slug: lantern-oil, name: Lantern Oil, "
                                "data: {desc: A lantern gutters at midnight.}}\n",
            "tables/road_trouble.yaml": "name: Road trouble\ndie: d4\nentries:\n"
                                        "- {range: 1-4, text: 2 goblins and 3 fog lanterns}\n"}.items():
        (folder / name).parent.mkdir(exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_fighter(p2, "Bram")

        # the campaigns page: no backup yet, then one
        dm.goto(server.url)
        expect(dm.get_by_test_id("backup-last")).to_contain_text("No backup yet")
        dm.get_by_test_id("backup-now").click()
        expect(dm.get_by_test_id("backup-last")).to_contain_text("Last backup")
        shot(dm, "p7_backups")
        p1.goto(server.url)
        expect(p1.get_by_test_id("campaign-link")).to_be_visible()
        expect(p1.get_by_test_id("backups")).to_have_count(0)
        for pg in (dm, p1):
            pg.get_by_test_id("campaign-link").click()
            expect(pg.get_by_test_id("status")).to_have_text("open")

        # a house rule beside the SRD's, for a player too
        open_screen(p1)
        p1.get_by_test_id("rules-search").fill("lantern oil")
        expect(p1.get_by_test_id("rule-pack").first).to_have_text("house")
        p1.get_by_test_id("rule-row").first.click()
        expect(p1.get_by_test_id("rule-text")).to_contain_text("gutters at midnight")
        close_screen(p1)

        # nine hours on the road: the forced march is said before and after, and the rolls are the DM's
        open_screen(dm)
        dm.get_by_test_id("screen-today").click()
        dm.get_by_test_id("travel-n").fill("9")
        dm.get_by_test_id("travel-pace").select_option("slow")
        expect(dm.get_by_test_id("travel-plan")).to_contain_text("20 miles in 9 hours")
        expect(dm.get_by_test_id("travel-march")).to_contain_text("DC 11")
        dm.get_by_test_id("travel-table").select_option(label="Road trouble")
        shot(dm, "p7_travel")
        dm.get_by_test_id("travel-go").click()
        expect(dm.get_by_test_id("travel-fight")).to_have_count(2)
        expect(dm.get_by_test_id("screen-date")).to_contain_text("17:00")
        expect(p1.get_by_test_id("log")).to_contain_text("Forced march")
        expect(p1.get_by_test_id("log-table")).to_have_count(0)

        # one of them becomes a fight, rated by the campaign's rules
        dm.get_by_test_id("travel-fight").first.click()
        expect(dm.get_by_test_id("enc-unmatched")).to_contain_text("3 fog lanterns")
        expect(dm.get_by_test_id("enc-count-goblin")).to_have_value("2")
        close_screen(dm)
        dm.get_by_test_id("enc-save").click()
        expect(dm.get_by_test_id("enc-result")).to_contain_text("100 XP")
        expect(dm.get_by_test_id("enc-result")).to_contain_text("easy 80, medium 160, hard 240, deadly 320")
        expect(dm.get_by_test_id("enc-adjusted")).to_contain_text("120 XP")
        expect(dm.get_by_test_id("enc-method")).to_contain_text("Lantern Road rules")
        shot(dm, "p7_fight")

        # a quest is done: Aria hears of it once it's revealed to her
        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        assert call(dm, "POST", f"/api/campaigns/{cid}/codex/missing_wagon/reveal", {})[0] == 200
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("codex-view-quests").click()
        dm.get_by_test_id("quest-set").select_option("done")
        expect(dm.get_by_test_id("quest-status")).to_have_text("done")
        expect(p1.get_by_test_id("log-quest")).to_contain_text("The Missing Wagon")
        p1.get_by_test_id("tab-codex").click()
        p1.get_by_test_id("codex-view-quests").click()
        expect(p1.get_by_test_id("quest-status")).to_have_text("done")
        expect(p1.get_by_test_id("quest-set")).to_have_count(0)
        p1.get_by_test_id("tab-table").click()

        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-ac").first).to_have_text("16")
        expect(dm.get_by_test_id("party-passives").first).to_contain_text("Per 1")
        shot(dm, "p7_party")

        # reactions: Aria marks hers, the DM the other's, and each comes back as its turn starts
        dm.get_by_test_id("tab-table").click()
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-row").first.get_by_test_id("scene-activate").click()
        for name in ("Aria", "Bram"):
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)
        for name, n in (("Aria", "20"), ("Bram", "10")):
            dm.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-num").click()
            dm.get_by_test_id("init-set-input").fill(n)
            dm.get_by_test_id("init-set-input").press("Enter")
            expect(dm.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-num")).to_have_text(n)
        dm.get_by_test_id("init-start").click()

        def react(page, name):
            return page.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-react")
        expect(react(p1, "Bram")).to_have_count(0)                 # only her own
        react(p1, "Aria").click()
        expect(react(dm, "Aria")).to_have_attribute("aria-pressed", "true")
        react(dm, "Bram").click()
        expect(p1.get_by_test_id("init-reacted")).to_have_count(1)
        shot(dm, "p7_reactions")
        dm.get_by_test_id("init-next").click()
        expect(react(dm, "Bram")).to_have_attribute("aria-pressed", "false")
        expect(react(dm, "Aria")).to_have_attribute("aria-pressed", "true")
        dm.get_by_test_id("init-next").click()
        expect(react(p1, "Aria")).to_have_attribute("aria-pressed", "false")
        browser.close()


def test_phase7_first_night(server, tmp_path):
    """T7.13-T7.17: a player builds a character with help, keeps it as a file and brings it back, the member list
    shows who's here, tokens move by arrow keys, N is Next turn, a phone pinches the map, and a two-type bite is one
    hit asking one concentration save."""
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)

        # T7.13: the standard array swaps, the class's own skills are counted, and the numbers show before Create
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-new").click()
        p1.get_by_test_id("nc-name").fill("Aria")
        p1.get_by_test_id("nc-class").select_option("fighter")
        expect(p1.get_by_test_id("nc-str")).to_have_value("15")
        p1.get_by_test_id("nc-str").select_option("14")
        expect(p1.get_by_test_id("nc-dex")).to_have_value("15")
        p1.get_by_test_id("nc-str").select_option("15")
        expect(p1.get_by_test_id("nc-skill-count")).to_have_text("0 of 2 picked")
        expect(p1.get_by_test_id("nc-skill-arcana")).to_have_count(0)
        p1.get_by_test_id("nc-skill-athletics").check()
        expect(p1.get_by_test_id("nc-notes")).to_contain_text("picks 2 skills; 1 is picked")
        p1.get_by_test_id("nc-skill-perception").check()
        p1.get_by_test_id("nc-armor").select_option("chain-mail")
        p1.get_by_test_id("nc-weapon-longsword").check()
        expect(p1.get_by_test_id("nc-ac")).to_have_text("AC 16")
        expect(p1.get_by_test_id("nc-hp")).to_have_text("HP 12")             # d10, and Con 13 + 1 for a human
        expect(p1.get_by_test_id("nc-attacks")).to_contain_text("Longsword +5")
        expect(p1.get_by_test_id("nc-notes")).to_have_count(0)
        p1.get_by_test_id("nc-class").select_option("wizard")                # a longsword isn't a wizard's, unless a trait says so
        expect(p1.get_by_test_id("nc-attacks")).to_contain_text("Longsword +3")
        p1.get_by_test_id("nc-trained").check()
        expect(p1.get_by_test_id("nc-attacks")).to_contain_text("Longsword +5")
        p1.get_by_test_id("nc-trained").uncheck()
        p1.get_by_test_id("nc-class").select_option("fighter")
        p1.get_by_test_id("nc-method").select_option("points")
        expect(p1.get_by_test_id("nc-points")).to_have_text("27 of 27 points spent")
        p1.get_by_test_id("nc-cha").fill("9")
        expect(p1.get_by_test_id("nc-points")).to_have_text("28 of 27 points spent")
        p1.get_by_test_id("nc-cha").fill("8")
        shot(p1, "p7_builder")
        p1.get_by_test_id("nc-create").click()
        expect(p1.get_by_test_id("sheet-ac")).to_contain_text("16")

        # T7.14: out to a file and back in, and a file that isn't one says so
        with p1.expect_download() as dl:
            p1.get_by_test_id("sheet-export").click()
        assert dl.value.suggested_filename == "Aria.json"
        out = tmp_path / "Aria.json"
        dl.value.save_as(out)
        out.write_text(out.read_text(encoding="utf-8").replace('"name": "Aria"', '"name": "Bryn"').replace('"xp": 0', '"xp": 50'),
                       encoding="utf-8", newline="\n")
        p1.get_by_test_id("char-import").set_input_files(str(out))
        expect(p1.get_by_test_id("char-import-note")).to_contain_text("without XP")
        expect(p1.get_by_test_id("sheet").locator("h3").first).to_have_text("Bryn")
        expect(p1.get_by_test_id("char-row")).to_have_count(2)
        bad = tmp_path / "notes.json"
        bad.write_text("not a sheet", encoding="utf-8", newline="\n")
        p1.get_by_test_id("char-import").set_input_files(str(bad))
        expect(p1.get_by_test_id("char-import-error")).to_contain_text("isn't a character file")
        p1.get_by_test_id("tab-table").click()

        # T7.17: who's here, as Bram leaves and comes back
        open_screen(dm)
        there = dm.locator("[data-testid=member][data-name=bram] [data-testid=member-here]")
        expect(there).to_have_attribute("data-here", "true")
        shot(dm, "p7_members")
        p2.goto("about:blank")
        expect(there).to_have_attribute("data-here", "false")
        p2.goto(server.url)
        p2.get_by_test_id("campaign-link").click()
        expect(there).to_have_attribute("data-here", "true")
        close_screen(dm)

        cid = call(dm, "GET", "/api/campaigns")[1][0]["id"]
        # T7.15: arrow keys, under a drag's rules
        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-row").first.get_by_test_id("scene-activate").click()
        dm.get_by_test_id("add-pc").filter(has_text="Aria").click()
        expect(token(dm, "Aria")).to_have_count(1)
        dm.get_by_test_id("add-monster-q").fill("basilisk")
        dm.get_by_test_id("add-monster").filter(has_text="Basilisk").first.click()
        expect(token(dm, "Basilisk")).to_have_count(1)
        grid = float(dm.get_by_test_id("map-image").get_attribute("width")) / 20
        x0, y0 = centres(dm)["Aria"]
        token(p1, "Aria").focus()
        for key in ("ArrowRight", "ArrowRight", "ArrowDown"):
            p1.keyboard.press(key)
        there = f"translate({x0 + 2 * grid:g} {y0 + grid:g})"
        expect(token(p1, "Aria")).to_have_attribute("transform", there)
        expect(token(dm, "Aria")).to_have_attribute("transform", there)
        beast = token(p1, "Basilisk").get_attribute("transform")
        token(p1, "Basilisk").focus()
        p1.keyboard.press("ArrowRight")
        expect(token(p1, "Basilisk")).to_have_attribute("transform", beast)          # not hers to move
        shot(p1, "p7_focus")

        # N: Next turn for the DM, but not while typing, and not for a player
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry")).to_have_count(2)
        for name, n in (("Aria", "20"), ("Basilisk", "10")):
            dm.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-num").click()
            dm.get_by_test_id("init-set-input").fill(n)
            dm.get_by_test_id("init-set-input").press("Enter")
            expect(dm.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-num")).to_have_text(n)
        dm.get_by_test_id("init-start").click()
        turn = lambda pg, name: pg.locator("[data-testid=init-entry][aria-current]").filter(has_text=name)
        expect(turn(dm, "Aria")).to_have_count(1)
        dm.get_by_test_id("add-monster-q").fill("nn")
        p1.keyboard.press("n")
        expect(dm.get_by_test_id("add-monster-q")).to_have_value("nn")
        expect(turn(dm, "Aria")).to_have_count(1)
        dm.get_by_test_id("add-monster-q").blur()
        dm.keyboard.press("n")
        expect(turn(dm, "Basilisk")).to_have_count(1)
        expect(turn(p1, "Basilisk")).to_have_count(1)

        # a phone: two fingers zoom in on the map and move no token
        phone = same_login(browser, p1, p1.url, **PHONE)
        expect(phone.get_by_test_id("token")).to_have_count(2)
        phone.get_by_test_id("map").scroll_into_view_if_needed()
        box = phone.get_by_test_id("map").bounding_box()
        width = lambda: float(phone.get_by_test_id("map").get_attribute("viewBox").split()[2])
        before, placed = width(), token(phone, "Aria").get_attribute("transform")
        cdp = phone.context.new_cdp_session(phone)
        cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2

        def touch(kind, *gaps):
            cdp.send("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [
                {"x": cx + side * gap, "y": cy, "id": i} for gap in gaps for i, side in enumerate((-1, 1))]})
        touch("touchStart", 30)
        for gap in (40, 50, 60):
            touch("touchMove", gap)
        touch("touchEnd")
        phone.wait_for_function(
            "w => Number(document.querySelector('[data-testid=map]').getAttribute('viewBox').split(' ')[2]) < w", arg=before * 0.7)
        expect(token(phone, "Aria")).to_have_attribute("transform", placed)

        # T7.16: the bite's piercing and poison are one card, applied once, with one concentration save
        token(p1, "Aria").click()
        p1.get_by_test_id("tp-conc-spell").fill("Bless")
        p1.get_by_test_id("tp-conc-set").click()
        me = call(dm, "GET", f"/api/campaigns/{cid}/characters")[1]           # sturdy enough that no bite drops her
        ch = call(dm, "GET", f"/api/campaigns/{cid}/characters/{next(c['id'] for c in me if c['name'] == 'Aria')}")[1]
        assert call(dm, "PUT", f"/api/campaigns/{cid}/characters/{ch['id']}",
                    {"version": ch["version"], "sheet": {**ch["sheet"], "hp": {**ch["sheet"]["hp"], "temp": 90}}})[0] == 200
        token(dm, "Basilisk").click()
        dm.get_by_test_id("tp-monster").get_by_test_id("tp-statblock").click()
        dm.get_by_test_id("tp-target").select_option("Aria")
        block = dm.get_by_test_id("tp-block").get_by_test_id("attack-Bite")
        block.scroll_into_view_if_needed()
        cards = dm.get_by_test_id("roll-card")
        for i in range(25):                     # +5 against AC 16: a hit is all but certain within these
            block.click()
            expect(cards.filter(has_text="Bite attack")).to_have_count(i + 1)
            if cards.filter(has_text="Bite attack").last.get_by_test_id("card-damage").count():
                break
            dm.wait_for_timeout(400)            # the server takes 30 commands in 10 seconds
        cards.filter(has_text="Bite attack").last.get_by_test_id("card-damage").click()
        hit = cards.filter(has_text="Bite damage")
        expect(hit).to_have_count(1)
        expect(hit.get_by_test_id("card-parts")).to_have_text(re.compile(r"^\d+ piercing, \d+ poison$"))
        hit.get_by_test_id("card-apply").click()
        expect(hit.get_by_test_id("card-applied")).to_be_visible()
        expect(dm.get_by_text(re.compile("concentration \\(Bless\\)")).first).to_be_visible()
        shot(dm, "p7_two_types")
        browser.close()


def test_phase7_exit_a_whole_evening(server, tmp_path):
    """T7.18: from an empty database to a recap. Two players build characters, a cloak is found and worn, the road
    brings goblins that become a fight, the party sleeps past dawn, the recap goes out, and the backup taken from the
    page brings it all back on another server."""
    from dmsuite import backup as B
    (server.campaigns / "lantern_road" / "tables" / "road_trouble.yaml").write_text(
        "name: Road trouble\ndie: d4\nentries:\n- {range: 1-4, text: 2 goblins}\n", encoding="utf-8", newline="\n")
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        dm, p1, p2 = open_table(browser, server)
        make_fighter(p1, "Aria")
        make_caster(p2, "Bram", "wizard", 1)
        add_spell(p2, "mage armor", "mage-armor")
        p2.get_by_test_id("spell-prep-mage-armor").check()

        dm.get_by_test_id("library-row").filter(has_text="ruined_cottages.dd2vtt").get_by_test_id("library-import").click()
        dm.get_by_test_id("scene-row").first.get_by_test_id("scene-activate").click()
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-new-title").fill("The Road East")
        dm.get_by_test_id("session-create").click()
        dm.get_by_test_id("session-start").click()
        expect(dm.get_by_test_id("session-end")).to_be_visible()

        # found, handed out, attuned and worn
        dm.get_by_test_id("tab-party").click()
        expect(dm.get_by_test_id("party-row")).to_have_count(2)
        dm.get_by_test_id("loot-lines").fill("Cloak of Protection")
        dm.get_by_test_id("loot-add").click()
        dm.get_by_test_id("loot-to").first.select_option(label="Aria")
        dm.get_by_test_id("loot-award").click()
        expect(dm.get_by_test_id("loot-item")).to_have_count(0)
        p1.get_by_test_id("tab-characters").click()
        p1.get_by_test_id("char-row").filter(has_text="Aria").click()
        p1.get_by_test_id("inv-worn-0").check()
        p1.get_by_test_id("inv-attune-0").check()
        expect(p1.get_by_test_id("sheet-ac")).to_contain_text("17")
        dm.get_by_test_id("tab-codex").click()
        dm.get_by_test_id("tab-party").click()                       # looked at again, it has the new AC
        expect(dm.get_by_test_id("party-row").filter(has_text="Aria").get_by_test_id("party-ac")).to_have_text("17")

        # Bram armours himself, and it shows on his sheet
        p2.get_by_test_id("spell-cast-mage-armor").click()
        p2.get_by_test_id("cast-go").click()
        expect(p2.get_by_test_id("sheet-ac")).to_contain_text("14")

        # on the road, and goblins
        open_screen(dm)
        dm.get_by_test_id("screen-today").click()
        dm.get_by_test_id("travel-n").fill("4")
        dm.get_by_test_id("travel-table").select_option(label="Road trouble")
        dm.get_by_test_id("travel-go").click()
        dm.get_by_test_id("travel-fight").first.click()
        expect(dm.get_by_test_id("enc-count-goblin")).to_have_value("2")
        close_screen(dm)
        dm.get_by_test_id("enc-name").fill("Goblins on the road")
        dm.get_by_test_id("enc-save").click()
        expect(dm.get_by_test_id("enc-result")).to_contain_text("100 XP")

        # the fight: placed on the map, everyone rolls, blows land, the goblins fall
        for pg in (dm, p1, p2):
            pg.get_by_test_id("tab-table").click()
        for name in ("Aria", "Bram"):
            dm.get_by_test_id("add-pc").filter(has_text=name).click()
        expect(dm.get_by_test_id("token")).to_have_count(2)
        dm.get_by_test_id("spawn-enc").select_option(label="Goblins on the road")
        dm.get_by_test_id("spawn-place").click()
        click_square(dm, 3, 3, cols=20)
        expect(dm.get_by_test_id("token")).to_have_count(4)
        dm.get_by_test_id("init-add-all").click()
        expect(dm.get_by_test_id("init-entry").filter(has_text="Bram")).to_have_count(1)
        dm.get_by_test_id("init-roll-monsters").click()
        for name, pg in (("Aria", p1), ("Bram", p2)):
            pg.get_by_test_id("init-entry").filter(has_text=name).get_by_test_id("init-roll").click()
        expect(dm.get_by_test_id("init-roll")).to_have_count(0)
        dm.get_by_test_id("init-start").click()
        expect(dm.get_by_test_id("init-round")).to_have_text("round 1")
        goblins = [n for n in centres(dm) if n.startswith("Goblin")]
        attack(p1, dm, "Aria", goblins[0])
        for g in goblins:
            token(dm, g).click()
            dm.get_by_test_id("tp-amount").fill("20")
            dm.get_by_test_id("tp-damage").click()
            expect(token(dm, g)).to_have_attribute("data-health", "down")
        token(dm, "Aria").click()
        dm.get_by_test_id("tp-amount").fill("4")
        dm.get_by_test_id("tp-damage").click()
        expect(dm.get_by_test_id("tp-hp")).to_contain_text("HP 8 ")
        shot(dm, "p7_evening_fight")
        dm.get_by_test_id("init-end").click()
        dm.get_by_test_id("confirm-ok").click()
        expect(dm.get_by_test_id("init-round")).to_have_count(0)

        # sleep past dawn: Aria is whole, Bram's spell is over
        dm.get_by_test_id("tab-party").click()
        dm.get_by_test_id("party-all").click()
        for n in range(3):
            dm.get_by_test_id("rest-long").click()
            dm.get_by_test_id("confirm-ok").click()
            expect(p1.get_by_test_id("log-rest")).to_have_count(n + 1)
            expect(dm.get_by_test_id("rest-long")).to_be_enabled()
        expect(dm.get_by_test_id("party-row").filter(has_text="Bram").get_by_test_id("party-ac")).to_have_text("11")
        expect(dm.get_by_test_id("party-row").filter(has_text="Aria")).to_contain_text("12")

        # the recap, and the session ends
        dm.get_by_test_id("tab-sessions").click()
        dm.get_by_test_id("session-row").first.click()
        dm.get_by_test_id("view-recap").click()
        dm.get_by_test_id("recap-text").fill("Two goblins, one cloak, and a long sleep.")
        dm.get_by_test_id("recap-publish").click()
        expect(dm.get_by_test_id("recap-published")).to_be_visible()
        dm.get_by_test_id("view-plan").click()
        dm.get_by_test_id("session-end").click()
        expect(dm.get_by_test_id("session-status").first).to_have_text("ended")
        p1.get_by_test_id("tab-sessions").click()
        p1.get_by_test_id("session-row").first.click()
        expect(p1.get_by_test_id("journal-recap")).to_contain_text("one cloak")

        dm.goto(server.url)
        dm.get_by_test_id("backup-now").click()
        expect(dm.get_by_test_id("backup-last")).to_contain_text("Last backup")
        browser.close()

    # the page's own backup, restored somewhere new
    arc, = (server.data_dir.parent / "dmsuite-backups").glob("*.tar.gz")
    B.restore(arc, tmp_path / "restored" / "data", packs_to=tmp_path / "restored" / "campaigns")
    again = Server(tmp_path / "restored" / "data", free_port(), tmp_path / "restored" / "campaigns")
    again.start()
    try:
        login = httpx.post(f"{again.url}/api/auth/login", json={"username": "aria", "password": "hunter2hunter2"}).json()
        h = {"Authorization": f"Bearer {login['token']}"}
        cid = httpx.get(f"{again.url}/api/campaigns", headers=h).json()[0]["id"]
        rows = httpx.get(f"{again.url}/api/campaigns/{cid}/characters", headers=h).json()
        aria = next(c for c in rows if c["name"] == "Aria")
        sheet = httpx.get(f"{again.url}/api/campaigns/{cid}/characters/{aria['id']}", headers=h).json()
        assert sheet["derived"]["ac"] == 17 and sheet["sheet"]["inventory"][0]["slug"] == "cloak-of-protection"
        assert {c["name"] for c in rows} == {"Aria", "Bram"}
    finally:
        again.stop()
