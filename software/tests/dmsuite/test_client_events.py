"""The browser reloads the table on every table event the server emits.

The client decides which events mean "the map changed" with one regex in CampaignPage.svelte. A new
event type the regex misses leaves GMs (who get the full event, not players' bare `table.changed`
notice) looking at a stale map. That happened with `walls.changed` and `door.changed` (Phase 3 slice 3B)
and again with `template.changed` (slice 3C), so this test reads both files and compares them.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "dmsuite"
# events the table routes emit that don't change the map: they feed the log instead
NOT_TABLE = {"damage.applied"}


def emitted() -> set[str]:
    src = (ROOT / "server" / "routes" / "table.py").read_text(encoding="utf-8")
    return set(re.findall(r'"([a-z_]+\.(?:changed|added|removed|cleared|imported|settings|applied))"', src))


def reloads_on() -> re.Pattern:
    src = (ROOT / "web" / "src" / "pages" / "CampaignPage.svelte").read_text(encoding="utf-8")
    m = re.search(r"if \(/(\^\([a-z|]+\))/\.test\(e\.type\)\) tableChanges", src)
    assert m, "the reload regex moved; update this test"
    return re.compile(m.group(1))


def test_every_table_event_reloads_the_map():
    pat = reloads_on()
    events = emitted()
    assert {"token.changed", "walls.changed", "door.changed", "template.changed"} <= events   # the scan works
    missed = sorted(e for e in events - NOT_TABLE if not pat.match(e))
    assert missed == [], f"CampaignPage.svelte doesn't reload the table on {missed}"
