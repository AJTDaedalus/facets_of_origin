"""Mists-region military camp (owner, 2026-11-15): black-wood tents, stakes and palisades, piers on pilings,
boats of black wood with a lamp at the prow, fires of the black wood that burn dark and thin the mist."""
import math

import numpy as np
import pytest
import shapely

import mapgen.ops.props as P
from mapgen.recipe import RecipeError
from tests.mapgen.helpers import layer, run

H = dict(width_ft=40, height_ft=30, px_per_square=40, supersample=1)     # 8 px/ft
NEW = ["tent", "stake", "piling", "boat", "dark_fire", "logpile", "torch", "watchtower"]


def canvas(steps):
    store, e = run([{"op": "canvas", "out": "canvas", "color": "#c8c8c8"}] + steps, **H)
    return store.get("canvas").data, e


def parts(kind, size=None, seed=1):
    fn, default = P.PROPS[kind]
    return fn(size or default, np.random.default_rng(seed))


@pytest.mark.parametrize("kind", NEW)
@pytest.mark.parametrize("size", [0.3, 1.0, 4.0, 14.0])
def test_new_props_are_valid(kind, size):
    for seed in range(5):
        for g, ck, iw in parts(kind, size, seed):
            assert not g.is_empty and g.is_valid, (kind, size, seed, ck)
            if ck:
                assert g.geom_type in ("Polygon", "MultiPolygon")
            else:
                assert iw > 0


@pytest.mark.parametrize("kind", NEW)
def test_new_props_fit_their_size(kind):
    allg = shapely.unary_union([g for g, _, _ in parts(kind, 6)])
    minx, miny, maxx, maxy = allg.bounds
    assert max(maxx - minx, maxy - miny) <= 6 * 1.05


class TestCampProps:
    def test_tent_gores_are_shaded_by_light(self):
        ps = parts("tent", 8)
        gores = [g for g, ck, _ in ps if ck == "facet:tent"]
        assert len(gores) >= 6

    def test_tent_reads_dark_on_its_south_east(self):
        c, _ = canvas([{"op": "prop", "kind": "tent", "at": [20, 15], "size": 10, "shadow": 0, "id": "t"}])
        lum = c[..., :3].mean(-1)
        assert lum[120 + 20:120 + 30, 160 + 20:160 + 30].mean() < lum[120 - 30:120 - 20, 160 - 30:160 - 20].mean()

    def test_boat_has_a_pointed_bow_and_a_prow_lamp(self):
        ps = parts("boat", 12)
        hull = next(g for g, ck, _ in ps if ck == "blackwood")
        minx, miny, maxx, maxy = hull.bounds
        assert maxx - minx > 2.5 * (maxy - miny)                            # long and narrow, bow along +x
        lamp = [g for g, ck, _ in ps if ck == "dark_flame"]
        assert len(lamp) == 1 and lamp[0].centroid.x > maxx - 0.25 * (maxx - minx)

    def test_dark_fire_flame_is_darker_than_the_ground(self):
        c, _ = canvas([{"op": "prop", "kind": "dark_fire", "at": [20, 15], "size": 5, "shadow": 0, "id": "f"}])
        assert c[118:122, 158:162, :3].mean() < 0.3

    def test_stake_leans_and_varies(self):
        a = [g.bounds for g, ck, _ in parts("stake", 2, 1) if ck]
        b = [g.bounds for g, ck, _ in parts("stake", 2, 2) if ck]
        assert a != b


LINE = [{"op": "path", "out": "ln", "points": [[4, 15], [36, 15]], "line": True}]


class TestAlong:
    def test_count_follows_spacing(self):
        _, e = canvas(LINE + [{"op": "along", "kind": "piling", "src": "ln", "spacing": 2, "size": 0.8, "id": "a"}])
        assert 15 <= len(e.collector.footprints) <= 17                    # 32 ft / 2 ft, both ends

    def test_gaps_drop_some(self):
        _, e = canvas(LINE + [{"op": "along", "kind": "piling", "src": "ln", "spacing": 2, "size": 0.8, "gaps": 0.5, "id": "a"}])
        assert 3 <= len(e.collector.footprints) <= 13

    def test_props_sit_on_the_line(self):
        _, e = canvas(LINE + [{"op": "along", "kind": "piling", "src": "ln", "spacing": 3, "size": 0.8, "id": "a"}])
        assert all(abs(f.centroid.y - 15) < 0.3 for f in e.collector.footprints)

    def test_offset_moves_them_to_one_side(self):
        _, e = canvas(LINE + [{"op": "along", "kind": "piling", "src": "ln", "spacing": 3, "size": 0.8, "offset": 2, "id": "a"}])
        ys = [f.centroid.y for f in e.collector.footprints]
        assert all(abs(abs(y - 15) - 2) < 0.3 for y in ys) and len({round(y) for y in ys}) == 1

    def test_follow_rotates_with_the_line(self):
        diag = [{"op": "path", "out": "ln", "points": [[4, 4], [30, 26]], "line": True}]
        _, e = canvas(diag + [{"op": "along", "kind": "boat", "src": "ln", "spacing": 14, "size": 8, "id": "a"}])
        f = e.collector.footprints[0]
        r = shapely.minimum_rotated_rectangle(f)
        xy = np.asarray(r.exterior.coords)
        edges = np.diff(xy, axis=0)
        long_edge = edges[np.argmax(np.hypot(*edges.T))]
        ang = math.degrees(math.atan2(long_edge[1], long_edge[0])) % 180
        assert abs(ang - math.degrees(math.atan2(22, 26))) < 12

    def test_deterministic(self):
        a, _ = canvas(LINE + [{"op": "along", "kind": "stake", "src": "ln", "spacing": 1, "jitter": 0.4, "gaps": 0.2, "id": "a"}])
        b, _ = canvas(LINE + [{"op": "along", "kind": "stake", "src": "ln", "spacing": 1, "jitter": 0.4, "gaps": 0.2, "id": "a"}])
        assert np.array_equal(a, b)

    def test_polygon_outline_works(self):
        ring = [{"op": "circle", "out": "c", "center": [20, 15], "r": 8}]
        _, e = canvas(ring + [{"op": "along", "kind": "stake", "src": "c", "spacing": 2, "id": "a"}])
        assert 22 <= len(e.collector.footprints) <= 28                    # 50 ft round

    def test_bad_spacing(self):
        with pytest.raises(RecipeError):
            canvas(LINE + [{"op": "along", "kind": "stake", "src": "ln", "spacing": 0, "id": "a"}])


class TestEstablishedCamp:
    def test_torch_is_a_post_with_a_dark_flame(self):
        ps = parts("torch", 1.4)
        assert any(ck == "dark_flame" for _, ck, _ in ps) and any(ck == "blackwood" for _, ck, _ in ps)

    def test_watchtower_has_four_posts_a_ladder_and_a_fire(self):
        ps = parts("watchtower", 8)
        posts = [g for g, ck, _ in ps if ck == "blackwood" and g.geom_type == "Polygon" and g.area < 1.0]
        assert len(posts) >= 4
        assert sum(1 for g, ck, _ in ps if ck is None) >= 5                  # plank seams and ladder rungs
        assert any(ck == "dark_flame" for _, ck, _ in ps)


class TestBattleScaleRoofs:
    STEPS = [{"op": "rect", "out": "b", "x": 8, "y": 8, "w": 24, "h": 12}]

    def ink_lines(self, **kw):
        c, _ = canvas(self.STEPS + [dict({"op": "buildings", "src": "b", "roofs": ["#808080"], "shadow": 0, "shade": 0, "id": "bd"}, **kw)])
        lum = c[70:150, 70:250, :3].mean(-1)                          # inside the roof, clear of its outline
        return (np.abs(np.diff(lum, axis=0)) > 0.03).sum() + (np.abs(np.diff(lum, axis=1)) > 0.03).sum()

    def test_courses_add_roof_lines(self):
        assert self.ink_lines(courses=0.9, outline=0.12, ridge_width=0.14) > 3 * max(self.ink_lines(outline=0.12, ridge_width=0.14), 1)

    def test_joints_add_more(self):
        assert self.ink_lines(courses=0.9, joints=True, outline=0.12, ridge_width=0.14) > self.ink_lines(courses=0.9, outline=0.12, ridge_width=0.14)

    def test_outline_width_is_used(self):
        thin, _ = canvas(self.STEPS + [{"op": "buildings", "src": "b", "roofs": ["#ffffff"], "shadow": 0, "shade": 0, "outline": 0.1, "ridge": False, "id": "bd"}])
        thick, _ = canvas(self.STEPS + [{"op": "buildings", "src": "b", "roofs": ["#ffffff"], "shadow": 0, "shade": 0, "id": "bd"}])
        assert (thin[..., :3].mean(-1) < 0.5).sum() < (thick[..., :3].mean(-1) < 0.5).sum() / 3

    def test_defaults_unchanged(self):
        a, _ = canvas(self.STEPS + [{"op": "buildings", "src": "b", "id": "bd"}])
        b, _ = canvas(self.STEPS + [{"op": "buildings", "src": "b", "outline": 0.8, "ridge_width": 0.5, "courses": 0, "id": "bd"}])
        assert np.array_equal(a, b)

    def test_rotated_and_l_shaped_roofs(self):
        steps = [{"op": "polygon", "out": "b", "points": [[6, 6], [22, 8], [21, 16], [14, 15], [13, 24], [5, 23]]}]
        c, _ = canvas(steps + [{"op": "buildings", "src": "b", "courses": 1.0, "joints": True, "outline": 0.12, "ridge_width": 0.14, "id": "bd"}])
        assert np.isfinite(c).all()
