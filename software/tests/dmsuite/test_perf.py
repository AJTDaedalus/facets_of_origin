"""T3.17: the speed-ups for big dynamic-vision scenes give the same answers as the plain code, and their
caches notice every change that matters."""
import json
import math
import random

import numpy as np
import pytest
from shapely.geometry import Point, Polygon, box, shape
from shapely.ops import unary_union

from dmsuite.table import light as L
from dmsuite.table import view as PV
from dmsuite.table import vision as V
from dmsuite.table import walls as W
from dmsuite.table.movement import can_move


# --- helpers ---------------------------------------------------------------------------------------------

def random_walls(rng: random.Random, n: int, w: float = 20, h: float = 14) -> list:
    out = []
    for _ in range(n):
        x, y = rng.uniform(0, w), rng.uniform(0, h)
        a, r = rng.uniform(0, 2 * math.pi), rng.uniform(0.5, 4)
        out.append([[x, y], [min(max(x + r * math.cos(a), 0), w), min(max(y + r * math.sin(a), 0), h)]])
    return out


def naive_sweep(o, segs: np.ndarray, rays: np.ndarray) -> np.ndarray:
    """Every ray against every segment: the sweep before T3.17's angular culling."""
    o = np.asarray(o, dtype=float)
    d = np.stack([np.cos(rays), np.sin(rays)], axis=1)
    a, s = segs[:, 0, :], segs[:, 1, :] - segs[:, 0, :]
    ao = a - o
    den = d[:, None, 0] * s[None, :, 1] - d[:, None, 1] * s[None, :, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = (ao[None, :, 0] * s[None, :, 1] - ao[None, :, 1] * s[None, :, 0]) / den
        u = (ao[None, :, 0] * d[:, None, 1] - ao[None, :, 1] * d[:, None, 0]) / den
    ok = (np.abs(den) > V.EPS) & (t > 1e-9) & (u >= -1e-12) & (u <= 1 + 1e-12)
    t = np.where(ok, t, np.inf).min(axis=1)
    return o + d * t[:, None]


def same_shape(a, b, tol=1e-6) -> bool:
    return a.symmetric_difference(b).area <= tol * max(1.0, a.area, b.area)


def scene(walls: dict, **kw) -> dict:
    d = {"id": 1, "walls": walls, "light": "dark", "vision": "dynamic", "cols": 20, "rows": 14,
         "fog": {"enabled": True, "rev": 0}}
    d.update(kw)
    return d


def tok(i, x, y, **kw) -> dict:
    t = {"id": i, "x": x, "y": y, "size": 1, "layer": "token", "hidden": False, "controllers": [7],
         "senses": {"darkvision": 0, "blindsight": 0}, "light": None, "conditions": []}
    t.update(kw)
    return t


# --- the angular sweep ----------------------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(8))
def test_culled_sweep_matches_every_ray_against_every_wall(seed):
    rng = random.Random(seed)
    segs = np.asarray(random_walls(rng, 60) + [[[0, 0], [20, 0]], [[20, 0], [20, 14]], [[20, 14], [0, 14]],
                                              [[0, 14], [0, 0]]], dtype=float)
    o = (rng.uniform(1, 19), rng.uniform(1, 13))
    rays = np.sort(np.array([rng.uniform(-math.pi, math.pi) for _ in range(500)]))
    assert np.allclose(V._sweep(o, segs, rays), naive_sweep(o, segs, rays), equal_nan=True)


def test_culled_sweep_handles_a_wall_across_the_seam_behind_the_viewer():
    """A wall due west spans the -pi/pi seam: the culling must still test it."""
    segs = np.asarray([[[2, 5], [2, 9]]], dtype=float)
    rays = np.array([-math.pi, math.pi - 1e-4, -math.pi + 1e-4, 0.0])
    got = V._sweep((6, 7), segs, rays)
    assert np.allclose(got[:3, 0], 2.0)
    assert np.isinf(got[3, 0])                      # a miss: inf along x (and inf * 0 = nan along y)


def test_culled_sweep_with_no_walls_hits_nothing():
    assert np.isinf(V._sweep((1, 1), np.empty((0, 2, 2)), np.array([0.0, 1.0]))[:, 0]).all()


# --- the noded, cached visibility -----------------------------------------------------------------------

@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("radius", [None, 3.0])
def test_keyed_visibility_equals_the_uncached_answer(seed, radius):
    rng = random.Random(100 + seed)
    segs = random_walls(rng, 50)
    for _ in range(4):
        o = (rng.uniform(0.5, 19.5), rng.uniform(0.5, 13.5))
        plain = V.visibility(o, segs, (20, 14), radius=radius)
        keyed = V.visibility(o, segs, (20, 14), radius=radius, key=f"rev{seed}")
        assert same_shape(plain, keyed), (o, plain.area, keyed.area)


def test_keyed_visibility_on_a_wall_equals_the_uncached_answer():
    segs = [[[5, 0], [5, 14]], [[0, 7], [20, 7]]]
    for o in [(5, 3), (10, 7), (5, 7)]:
        assert same_shape(V.visibility(o, segs, (20, 14)), V.visibility(o, segs, (20, 14), key="on-wall"))


def test_near_wall_vectorised_matches_shapely():
    rng = random.Random(3)
    segs = random_walls(rng, 40)
    for _ in range(300):
        o = (rng.uniform(0, 20), rng.uniform(0, 14))
        slow = any(Point(o).distance(shape({"type": "LineString", "coordinates": s})) < V.ON_WALL for s in segs)
        assert V._near_wall(o, segs) == slow
    assert V._near_wall((1, 1), []) is False


def test_distances_match_shapely_including_zero_length_segments():
    segs = [[[0, 0], [4, 0]], [[2, 2], [2, 2]], [[5, 5], [8, 9]]]
    got = V.distances((3, 1), segs)
    want = [Point(3, 1).distance(shape({"type": "LineString", "coordinates": s})) if s[0] != s[1]
            else Point(3, 1).distance(Point(s[0])) for s in segs]
    assert np.allclose(got, want)
    assert len(V.distances((0, 0), [])) == 0


# --- movement ---------------------------------------------------------------------------------------------

def test_can_move_still_refuses_ending_on_a_wall_and_lets_a_token_step_off_one():
    wall = [[[3, 0], [3, 10]]]
    assert can_move(wall, (0, 0), (2.48, 0), 1, 10, 10) is False          # centre ends 0.02 from the wall
    assert can_move(wall, (2.5, 2), (4, 2), 1, 10, 10) is True            # centre on the wall steps off
    assert can_move(wall, (0, 0), (5, 0), 1, 10, 10) is False             # can't cross


# --- lights ---------------------------------------------------------------------------------------------------

def test_clipped_equals_a_plain_intersection():
    rng = random.Random(11)
    sight = V.visibility((10, 7), random_walls(rng, 40), (20, 14))
    lights = unary_union([Point(rng.uniform(0, 20), rng.uniform(0, 14)).buffer(rng.uniform(1, 5)) for _ in range(6)])
    assert same_shape(L.clipped(sight, lights), V.areal(sight.intersection(lights)))
    assert L.clipped(sight, Polygon()).is_empty


def test_no_lights_in_a_dark_scene_means_only_darkvision():
    walls = {"segments": [], "lights": [], "rev": "none"}
    assert L.sees((5, 5), {}, False, walls, (20, 14), L.lit(walls, (20, 14), "dark", [])).is_empty
    dv = L.sees((5, 5), {"darkvision": 60}, False, walls, (20, 14), L.lit(walls, (20, 14), "dark", []))
    assert dv.contains(Point(8, 5)) and not dv.contains(Point(18, 5))


# --- the cross-request view cache ---------------------------------------------------------------------------

def walls_with_door(closed: bool) -> dict:
    raw = {"line_of_sight": [[{"x": 10, "y": 0}, {"x": 10, "y": 6}], [{"x": 10, "y": 8}, {"x": 10, "y": 14}]],
           "portals": [{"position": {"x": 10, "y": 7}, "bounds": [{"x": 10, "y": 6}, {"x": 10, "y": 8}],
                        "closed": closed}]}
    return W.normalize(raw)


def test_view_cache_gives_the_same_view_as_computing_it():
    sc = scene(walls_with_door(False), light="bright")
    toks = [tok(1, 3, 6)]
    cached, own, _ = PV.cached_view(sc, toks, 7)
    plain, own2 = PV.player_view(sc, toks, 7)
    assert cached.sig == plain.sig and same_shape(own, own2)


def test_view_cache_notices_a_door_closing():
    toks = [tok(1, 3, 6)]
    open_, _, k1 = PV.cached_view(scene(walls_with_door(False), light="bright"), toks, 7)
    shut, _, k2 = PV.cached_view(scene(walls_with_door(True), light="bright"), toks, 7)
    assert k1 != k2 and open_.sig != shut.sig
    assert open_.geom.contains(Point(15, 7)) and not shut.geom.contains(Point(15, 7))


def test_view_cache_notices_a_token_moving_and_a_torch_lighting():
    sc = scene(walls_with_door(True))
    _, _, k1 = PV.cached_view(sc, [tok(1, 3, 6)], 7)
    _, _, k2 = PV.cached_view(sc, [tok(1, 4, 6)], 7)
    dark, _, _ = PV.cached_view(sc, [tok(1, 3, 6)], 7)
    lit, _, k3 = PV.cached_view(sc, [tok(1, 3, 6, light={"bright": 20, "dim": 40})], 7)
    assert len({k1, k2, k3}) == 3
    assert dark.geom is None or dark.geom.is_empty or dark.geom.area < lit.geom.area


def test_view_cache_notices_the_fog_and_a_scenes_light():
    toks = [tok(1, 3, 6)]
    keys = {PV.cached_view(scene(walls_with_door(True), fog={"enabled": True, "rev": r}), toks, 7)[2] for r in (0, 1)}
    keys |= {PV.cached_view(scene(walls_with_door(True), light=a), toks, 7)[2] for a in ("bright", "dim")}
    assert len(keys) == 4


def test_view_cache_keeps_players_apart():
    sc = scene(walls_with_door(True), light="bright")
    toks = [tok(1, 3, 6, controllers=[7]), tok(2, 15, 6, controllers=[8])]
    mine, _, _ = PV.cached_view(sc, toks, 7)
    theirs, _, _ = PV.cached_view(sc, toks, 8)
    assert mine.geom.contains(Point(3, 3)) and not theirs.geom.contains(Point(3, 3))


# --- what goes over the wire --------------------------------------------------------------------------------

def test_wire_shape_is_close_to_the_exact_one_and_small():
    rng = random.Random(9)
    exact = V.visibility((10, 7), random_walls(rng, 80), (20, 14))
    wire = PV.to_wire(exact)
    drawn = shape(wire)
    assert drawn.hausdorff_distance(exact) <= PV.WIRE_TOLERANCE + 2e-3
    assert len(json.dumps(wire)) < len(json.dumps(PV.to_json(exact)))


def test_wire_shape_of_nothing_is_none():
    assert PV.to_wire(None) is None and PV.to_wire(Polygon()) is None


def test_wire_shape_keeps_a_sliver_rather_than_lose_it():
    sliver = box(0, 0, 5, 0.01)
    assert PV.to_wire(sliver) is not None


# --- the explored memory ------------------------------------------------------------------------------------

def test_explored_area_unchanged_when_the_new_sight_is_within_slack():
    known = box(0, 0, 10, 10)
    old = PV.to_json(known)
    assert PV.remember(old, box(0, 0, 10.03, 10)) is old
    grown = PV.remember(old, box(0, 0, 12, 10))
    assert grown is not old and shape(grown).contains(Point(11, 5))


def test_explored_area_starts_from_nothing():
    assert shape(PV.remember(None, box(0, 0, 2, 2))).area == pytest.approx(4, rel=1e-3)


# --- migration 0009 -------------------------------------------------------------------------------------------

def test_migration_0009_stores_imported_walls_parsed(tmp_path):
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config
    from dmsuite.storage.db import MIGRATIONS, Database
    from dmsuite.storage.models import Campaign, Scene

    db = Database(tmp_path / "x.db")
    db.migrate()
    raw = {"line_of_sight": [[{"x": 0, "y": 0}, {"x": 4, "y": 0}]],
           "portals": [{"position": {"x": 2, "y": 2}, "bounds": [{"x": 1, "y": 2}, {"x": 3, "y": 2}]}]}
    done = W.normalize({"line_of_sight": [[{"x": 9, "y": 9}, {"x": 9, "y": 1}]]})
    with db.session() as s:
        c = Campaign(slug="c", title="C", folder=str(tmp_path))
        s.add(c)
        s.flush()
        for name, walls in (("raw", raw), ("done", done), ("none", {})):
            s.add(Scene(campaign_id=c.id, name=name, asset="a", width=1, height=1, grid=1, cols=1, rows=1,
                        walls=walls))
        s.commit()
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db.path}")
    cfg.attributes["engine"] = db.engine
    command.downgrade(cfg, "0008")
    command.upgrade(cfg, "head")
    with db.engine.connect() as conn:
        rows = dict(conn.execute(sa.text("SELECT name, walls FROM scene")).fetchall())
    got = {k: json.loads(v) for k, v in rows.items()}
    assert got["raw"] == W.normalize(raw) and len(got["raw"]["segments"]) == 2
    assert got["done"] == done                                   # already parsed: left as it was
    assert got["none"]["segments"] == [] and "rev" in got["none"]


# --- review fixes (docs/REVIEW_dmsuite_p3_perf.md) ----------------------------------------------------------

@pytest.mark.parametrize("o", [(0, 6), (20, 6), (10, 0), (10, 14), (0, 0)])
def test_p1_a_light_on_the_map_border_lights_the_same_with_and_without_the_cache(o):
    segs = [[[5, 2], [5, 12]], [[14, 3], [17, 3]]]
    plain = V.visibility(o, segs, (20, 14), radius=6.0)
    keyed = V.visibility(o, segs, (20, 14), radius=6.0, key=f"border{o}")
    assert plain.area > 1 and same_shape(plain, keyed)


def test_p3_noded_cache_keeps_the_busy_scene():
    segs = [[[1, 1], [3, 3]]]
    first = V._noded(segs, (20, 14), "busy")
    for i in range(70):
        V._noded(segs, (20, 14), "busy")                # in use all along
        V._noded([[[i % 19 + 0.5, 1], [2, 5]]], (20, 14), f"other{i}")
    assert V._noded(segs, (20, 14), "busy") is first


# --- T5.9: views side by side, plain JSON, collector settings -------------------------------------------
def random_party(rng: random.Random, players: int = 6) -> list:
    toks = []
    for u in range(players):
        toks.append(tok(u + 1, rng.uniform(1, 19), rng.uniform(1, 13), controllers=[100 + u],
                        light=rng.choice([None, "torch", {"bright": 5, "dim": 10}]),
                        senses={"darkvision": rng.choice([0, 60]), "blindsight": rng.choice([0, 0, 10])},
                        conditions=rng.choice([[], [], ["blinded"]])))
    toks += [tok(50 + i, rng.uniform(1, 19), rng.uniform(1, 13), controllers=[]) for i in range(5)]
    return toks


@pytest.mark.parametrize("seed", range(6))
def test_views_side_by_side_equal_views_one_at_a_time(seed):
    """Differential: `cached_views` on threads against `player_view` for each player alone, on random walls,
    lights, senses and blindness, in the dark and in bright light."""
    rng = random.Random(seed)
    segs = [{"id": i + 1, "a": a, "b": b, "kind": "wall"} for i, (a, b) in enumerate(random_walls(rng, 30))]
    walls = {"segments": segs, "rev": f"t59-{seed}", "lights": []}
    toks = random_party(rng)
    uids = [100 + u for u in range(6)]
    for light in ("dark", "bright"):
        sc = scene(walls, light=light, id=900 + seed)
        got = PV.cached_views(sc, toks, uids)
        for u in uids:
            plain, own = PV.player_view(sc, toks, u)
            view, own2, key = got[u]
            assert view.sig == plain.sig and same_shape(own, own2), (light, u)
            assert key == PV.cached_view(sc, toks, u)[2]


def test_views_side_by_side_for_one_player_or_none():
    sc = scene(walls_with_door(True), light="bright", id=950)
    assert PV.cached_views(sc, [tok(1, 3, 6)], []) == {}
    one = PV.cached_views(sc, [tok(1, 3, 6)], [7, 7])
    assert list(one) == [7] and one[7][0].sig == PV.player_view(sc, [tok(1, 3, 6)], 7)[0].sig


def test_keyed_visibility_from_many_threads_at_once():
    """The sweep cache is shared by the view threads now; hammering it from several threads at once with a
    small cache (so entries are evicted while others read) gives the plain answers and no errors."""
    from concurrent.futures import ThreadPoolExecutor
    rng = random.Random(5)
    segs = [tuple(map(tuple, s)) for s in random_walls(rng, 40)]
    points = [(rng.uniform(0.5, 19.5), rng.uniform(0.5, 13.5)) for _ in range(60)]
    plain = {p: V.visibility(p, segs, (20, 14)) for p in points}
    old = V.CACHE_SIZE
    V.CACHE_SIZE = 8
    try:
        with ThreadPoolExecutor(8) as pool:
            got = list(pool.map(lambda p: (p, V.visibility(p, segs, (20, 14), key="t59-hammer")), points * 4))
    finally:
        V.CACHE_SIZE = old
    assert all(same_shape(g, plain[p]) for p, g in got)


def test_wire_of_is_to_wire_remembered():
    g = box(0, 0, 3, 2).union(box(2, 1, 5, 4))
    assert PV.wire_of(g) == PV.to_wire(g)
    assert PV.wire_of(g) is PV.wire_of(shape(PV.to_json(g)))          # the same shape, found again
    assert PV.wire_of(None) is None and PV.wire_of(Polygon()) is None


def test_serving_freezes_startup_objects_and_collects_less_often(monkeypatch, tmp_path):
    """T5.9: full collections walked everything loaded at startup and paused moves for 40-80 ms. `serve`
    tunes the collector; making an app doesn't, since frozen objects are never freed (review T2)."""
    import gc
    from dmsuite import __main__ as M
    from dmsuite.server import main as SM
    calls = []
    monkeypatch.setenv("DMSUITE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("DMSUITE_CAMPAIGN_ROOTS", json.dumps([str(tmp_path)]))
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: calls.append(("run", gc.get_threshold()[0])))
    before = (gc.get_freeze_count(), gc.get_threshold())
    try:
        assert M.main(["serve", "--port", "1"]) == 0
        assert calls == [("run", 20_000)] and gc.get_freeze_count() >= before[0]
    finally:
        gc.unfreeze()
        gc.set_threshold(*before[1])


def test_making_an_app_leaves_the_collector_alone(app):
    import gc
    assert gc.get_threshold()[0] < 20_000


def test_t1_shared_shapes_are_prepared_before_other_threads_see_them():
    """Two threads preparing one cached shape at once crashed the process (review T1). Every shape the view
    and fog caches hand out is prepared already, so a `View` made from it on any thread only reads."""
    import shapely
    from dmsuite.table import fog as F
    rng = random.Random(11)
    segs = [{"id": i + 1, "a": a, "b": b, "kind": "wall"} for i, (a, b) in enumerate(random_walls(rng, 20))]
    sc = scene({"segments": segs, "rev": "t59-t1", "lights": []}, light="bright", id=990)
    toks = random_party(rng)
    for u, (view, own, key) in PV.cached_views(sc, toks, [100 + u for u in range(6)]).items():
        assert view.geom is None or view.geom.is_empty or shapely.is_prepared(view.geom)
    g, _ = F._parsed({"revealed": PV.to_json(box(0, 0, 2, 2)), "rev": "t59-fog"})
    assert shapely.is_prepared(g)
