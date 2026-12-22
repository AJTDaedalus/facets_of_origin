"""The Phase 3 performance check (TASKS T3.17): `python -m dmsuite perf`.

A 140x100 ft scene with mapgen walls (the proof cave's, tiled 2x2, plus doors), 30 tokens and six players,
in the dark with dynamic vision and a torch on every PC. It times what a real table does, on a fresh
database in a temporary folder:

- each player moving their PC a square, the DM moving a goblin, and a door opening or closing;
- for each action, the events sent and their bytes for each viewer, and the `GET /table` each client then
  makes (a client refetches its table on any scene, token, table, door ... event) with its time and size.

An action has settled for everyone when the last client has its new table. The server runs requests one at
a time in the worst case, so the check reports `serial` (the action plus every refetch in a row) as the
number to hold to the target, and `parallel` (the action plus the slowest refetch) beside it.
"""
from __future__ import annotations

import json
import random
import re
import statistics
import tempfile
import time
from pathlib import Path

TARGET_MS = 250
RELOAD = re.compile(r"^(scene|token|drawing|table|initiative|fog|walls|door|template|save)")   # CampaignPage
WALLS = Path(__file__).with_name("perf_walls.json")
COLS, ROWS = 28, 20                  # 140 x 100 ft
FIGHTER = {"name": "PC", "race": "human", "background": "acolyte", "classes": [{"cls": "fighter", "level": 3}],
           "abilities": {"str": 16, "dex": 14, "con": 14, "int": 10, "wis": 12, "cha": 8},
           "saves": ["str", "con"], "armor": "chain-mail", "weapons": [{"slug": "longsword"}]}


def dungeon() -> dict:
    """The scene as a Universal VTT file: the proof cave's walls in four overlapping tiles, eight doors."""
    from shapely.geometry import LineString, box
    src = json.loads(WALLS.read_text(encoding="utf-8"))
    frame = box(0, 0, COLS, ROWS)
    lines = []
    for ox, oy in ((0, 0), (14, 0), (0, 8.4), (14, 8.4)):
        for line in src["lines"]:
            g = LineString([(x + ox, y + oy) for x, y in line]).intersection(frame)
            for part in getattr(g, "geoms", [g]):
                if part.geom_type == "LineString" and len(part.coords) > 1:
                    lines.append([{"x": x, "y": y} for x, y in part.coords])
    doors = [{"position": {"x": x + 0.5, "y": y}, "bounds": [{"x": x, "y": y}, {"x": x + 1, "y": y}], "closed": True}
             for x, y in ((3, 5), (9, 5), (17, 5), (23, 5), (3, 14), (9, 14), (17, 14), (23, 14))]
    import base64
    png = _png(COLS * 10, ROWS * 10)
    return {"format": 0.3, "resolution": {"map_origin": {"x": 0, "y": 0}, "map_size": {"x": COLS, "y": ROWS},
                                          "pixels_per_grid": 10},
            "line_of_sight": lines, "portals": doors, "lights": [], "image": base64.b64encode(png).decode()}


def _png(w: int, h: int) -> bytes:
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (40, 40, 40)).save(buf, "PNG")
    return buf.getvalue()


class Table:
    """The app in-process, with every broadcast event captured."""

    def __init__(self, root: Path):
        from fastapi.testclient import TestClient
        from dmsuite.server.config import Settings
        from dmsuite.server.main import create_app
        camps = root / "campaigns"
        (camps / "perf" / "maps").mkdir(parents=True)
        (camps / "perf" / "campaign.yaml").write_text("title: Perf\nslug: perf\nsystem: dnd5e-2014\nprivate: true\n", encoding="utf-8", newline="\n")
        (camps / "perf" / "maps" / "dungeon.dd2vtt").write_text(json.dumps(dungeon()), encoding="utf-8", newline="\n")
        app = create_app(Settings(data_dir=root / "data", campaign_roots=[camps], login_rate_limit="10000/minute",
                                  bcrypt_rounds=4, _env_file=None))
        from dmsuite.server.main import tune_gc
        tune_gc()                      # as `serve` does (T5.9)
        self.app, self.client = app, TestClient(app)
        self.client.__enter__()
        self.sent: list[dict] = []
        hub = app.state.hub
        real = hub.broadcast

        async def capture(cid, event):
            self.sent.append(event)
            await real(cid, event)
        hub.broadcast = capture
        c = self.client
        self.dm = c.post("/api/auth/bootstrap", json={"username": "the_dm", "password": "correct horse"}).json()["token"]
        self.cid = c.post("/api/campaigns", json={"folder": str(camps / "perf")}, headers=self.h(self.dm)).json()["id"]
        self.base = f"/api/campaigns/{self.cid}"
        self.players: list[tuple[int, str]] = []
        for i in range(6):
            code = c.post(f"{self.base}/invites", json={"role": "player"}, headers=self.h(self.dm)).json()["code"]
            r = c.post("/api/auth/register", json={"invite": code, "username": f"player{i}", "password": "hunter2hunter2"}).json()
            self.players.append((r["user"]["id"] if "user" in r else None, r["token"]))
        self.sid = c.post(f"{self.base}/scenes", json={"source": "maps/dungeon.dd2vtt"}, headers=self.h(self.dm)).json()["id"]
        c.post(f"{self.base}/table/activate", json={"scene": self.sid}, headers=self.h(self.dm))
        ids = {m["username"]: m["user_id"] for m in c.get(self.base, headers=self.h(self.dm)).json()["members"]}
        self.players = [(ids[f"player{i}"], t) for i, (_, t) in enumerate(self.players)]

    @staticmethod
    def h(tok: str) -> dict:
        return {"Authorization": f"Bearer {tok}"}

    def viewers(self) -> list[tuple[int, str, str]]:
        dm_id = next(m["user_id"] for m in self.client.get(self.base, headers=self.h(self.dm)).json()["members"]
                     if m["role"] == "dm")
        return [(dm_id, "dm", self.dm)] + [(u, "player", t) for u, t in self.players]


def setup(t: Table, seed: int) -> dict:
    """Six PCs with torches spread across the map, 24 goblins, then dark with dynamic vision."""
    c, rng = t.client, random.Random(seed)
    pcs = {}
    spots = [(x + 0.0, y + 0.0) for x in range(1, COLS - 1, 2) for y in range(1, ROWS - 1, 2)]
    rng.shuffle(spots)
    for i, (uid, tok) in enumerate(t.players):
        ch = c.post(f"{t.base}/characters", json={**FIGHTER, "name": f"PC {i}"}, headers=t.h(tok)).json()
        x, y = spots.pop()
        tid = c.post(f"{t.base}/tokens", json={"scene": t.sid, "kind": "pc", "character": ch["id"], "x": x, "y": y},
                     headers=t.h(t.dm)).json()["id"]
        c.patch(f"{t.base}/tokens/{tid}", json={"vision": {"light": "torch"}}, headers=t.h(t.dm))
        pcs[uid] = (tid, tok)
    gobs = []
    for _ in range(24):
        x, y = spots.pop()
        gobs.append(c.post(f"{t.base}/tokens", json={"scene": t.sid, "kind": "monster", "monster": "goblin",
                                                       "x": x, "y": y}, headers=t.h(t.dm)).json()["id"])
    c.patch(f"{t.base}/scenes/{t.sid}", json={"light": "dark"}, headers=t.h(t.dm))
    c.patch(f"{t.base}/scenes/{t.sid}", json={"vision": "dynamic"}, headers=t.h(t.dm))
    walls = c.get(f"{t.base}/table", headers=t.h(t.dm)).json()["scene"]["walls"]
    doors = [w["id"] for w in walls["segments"] if w.get("kind") == "door"]
    return {"pcs": pcs, "gobs": gobs, "doors": doors}


def measure(t: Table, act) -> dict | None:
    """Run one action; then, as each client would, refetch the table where an event says to."""
    from dmsuite.table.events import Viewer, can_see
    t.sent.clear()
    start = time.perf_counter()
    r = act()
    ms = (time.perf_counter() - start) * 1000
    if r.status_code != 200:
        return None
    sent, gets, ev_bytes, ev_count = list(t.sent), [], 0, 0
    for uid, role, tok in t.viewers_cache:
        mine = [e for e in sent if can_see(e["audience"], Viewer(uid, role))]
        ev_count += len(mine)
        ev_bytes += sum(len(json.dumps({"type": "event", "event": e})) for e in mine)
        if any(RELOAD.match(e["type"]) for e in mine):
            s0 = time.perf_counter()
            g = t.client.get(f"{t.base}/table", headers=t.h(tok))
            gets.append(((time.perf_counter() - s0) * 1000, len(g.content)))
    return {"action_ms": ms, "events": ev_count, "event_bytes": ev_bytes, "fetches": len(gets),
            "fetch_ms": [g[0] for g in gets], "fetch_bytes": sum(g[1] for g in gets),
            "serial_ms": ms + sum(g[0] for g in gets), "parallel_ms": ms + max([g[0] for g in gets] or [0])}


def run(rounds: int = 5, seed: int = 1) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        t = Table(Path(tmp))
        t.viewers_cache = t.viewers()
        world = setup(t, seed)
        rng = random.Random(seed)
        c, out = t.client, {"player move": [], "DM moves a goblin": [], "door opened or closed": []}
        steps = [(1, 0), (-1, 0), (0, 1), (0, -1)]
        for _ in range(rounds):
            for uid, (tid, tok) in world["pcs"].items():
                here = next(x for x in c.get(f"{t.base}/table", headers=t.h(t.dm)).json()["tokens"] if x["id"] == tid)
                for dx, dy in rng.sample(steps, 4):
                    m = measure(t, lambda: c.patch(f"{t.base}/tokens/{tid}", json={"x": here["x"] + dx, "y": here["y"] + dy},
                                                   headers=t.h(tok)))
                    if m:
                        out["player move"].append(m)
                        break
            g = rng.choice(world["gobs"])
            m = measure(t, lambda: c.patch(f"{t.base}/tokens/{g}", json={"x": rng.randrange(COLS - 1),
                                                                       "y": rng.randrange(ROWS - 1)}, headers=t.h(t.dm)))
            if m:
                out["DM moves a goblin"].append(m)
            if world["doors"]:
                d = rng.choice(world["doors"])
                m = measure(t, lambda: c.post(f"{t.base}/scenes/{t.sid}/doors/{d}", json={"closed": rng.random() < 0.5},
                                              headers=t.h(t.dm)))
                if m:
                    out["door opened or closed"].append(m)
        segs = len(c.get(f"{t.base}/table", headers=t.h(t.dm)).json()["scene"]["walls"]["segments"])
        t.client.__exit__(None, None, None)
    return {"segments": segs, "tokens": 30, "players": 6, "results": out}


def p(vals: list[float], q: float) -> float:
    vals = sorted(vals)
    return vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))] if vals else 0.0


def report(res: dict) -> str:
    lines = [f"Scene {COLS}x{ROWS} squares, {res['segments']} wall segments, {res['tokens']} tokens, "
             f"{res['players']} players; target {TARGET_MS} ms (serial, p95).", "",
             "| action | n | action ms (median) | refetches | refetch ms (median) | events / bytes (all viewers) | "
             "table bytes | settled, serial ms (median / p95) | parallel ms (p95) |",
             "|---|---|---|---|---|---|---|---|---|"]
    for name, ms in res["results"].items():
        if not ms:
            continue
        fetch = [x for m in ms for x in m["fetch_ms"]]
        lines.append(f"| {name} | {len(ms)} | {statistics.median(m['action_ms'] for m in ms):.0f} | "
                     f"{statistics.median(m['fetches'] for m in ms):.0f} | {statistics.median(fetch) if fetch else 0:.0f} | "
                     f"{statistics.median(m['events'] for m in ms):.0f} / {statistics.median(m['event_bytes'] for m in ms):.0f} | "
                     f"{statistics.median(m['fetch_bytes'] for m in ms):.0f} | "
                     f"{statistics.median(m['serial_ms'] for m in ms):.0f} / {p([m['serial_ms'] for m in ms], 0.95):.0f} | "
                     f"{p([m['parallel_ms'] for m in ms], 0.95):.0f} |")
    return "\n".join(lines)


def main(rounds: int = 5, seed: int = 1, out: str | None = None) -> int:
    res = run(rounds, seed)
    print(report(res))
    if out:
        Path(out).write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    worst = max((p([m["serial_ms"] for m in ms], 0.95) for ms in res["results"].values() if ms), default=0)
    return 0 if worst <= TARGET_MS else 1
