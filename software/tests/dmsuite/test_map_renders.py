"""T5.1: map renders as a background job (DECISIONS P5-D1)."""
import os
import asyncio
import shutil
import sys
import time
from pathlib import Path

import pytest

from dmsuite.table import renders as R
from tests.dmsuite.conftest import auth

DEMO_MAPS = Path(__file__).resolve().parents[2] / "dmsuite" / "demo_campaigns" / "lantern_road" / "maps"
SMALL = """map:
  title: Tiny
  width_ft: 10
  height_ft: 10
  feet_per_square: 5
  px_per_square: 20
  supersample: 1
  seed: 1
  include: [styles/inked_parchment.yaml]
steps:
  - {op: base}
  - {op: rect, out: room, x: 0, y: 0, w: 10, h: 10}
  - {op: floor_fill, src: room, name: floor, material: flagstone}
  - {op: wall, src: room, name: w, thickness: 1, material: wall_stone}
"""


# --- recipe paths -------------------------------------------------------------------------------------
def test_recipes_lists_map_yaml_under_maps(tmp_path):
    (tmp_path / "maps" / "sub").mkdir(parents=True)
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "maps" / "sub" / "b.map.yml").write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "maps" / "c.yaml").write_text(SMALL, encoding="utf-8", newline="\n")                # not a recipe name
    (tmp_path / "maps" / ".hide").mkdir()
    (tmp_path / "maps" / ".hide" / "d.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "e.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")                     # outside maps/
    assert R.recipes(tmp_path) == ["maps/a.map.yaml", "maps/sub/b.map.yml"]


def test_recipes_with_no_maps_folder(tmp_path):
    assert R.recipes(tmp_path) == []


@pytest.mark.parametrize("rel", ["../x.map.yaml", "/etc/x.map.yaml", "maps/../x.map.yaml", "maps/.h/x.map.yaml",
                                 "maps/x.yaml", "maps/missing.map.yaml", "", "notmaps/x.map.yaml", None, 5])
def test_resolve_recipe_refuses(tmp_path, rel):
    (tmp_path / "maps").mkdir()
    (tmp_path / "x.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "maps" / "x.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    with pytest.raises(FileNotFoundError):
        R.resolve_recipe(tmp_path, rel)


def test_resolve_recipe_refuses_a_link_out(tmp_path):
    (tmp_path / "maps").mkdir()
    out = tmp_path.parent / "outside.map.yaml"
    out.write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "maps" / "l.map.yaml").symlink_to(out)
    with pytest.raises(FileNotFoundError):
        R.resolve_recipe(tmp_path, "maps/l.map.yaml")


def test_outputs_sit_in_mapgen_beside_the_recipe(tmp_path):
    assert R.outputs_for("maps/sub/cave.map.yaml") == {"png": "maps/sub/mapgen/cave.png",
                                                       "dd2vtt": "maps/sub/mapgen/cave.dd2vtt"}


# --- the queue ------------------------------------------------------------------------------------------
def run(coro):
    return asyncio.run(coro)


async def wait_all(q, cid, timeout=60):
    t0 = time.monotonic()
    while any(j["state"] in ("queued", "running") for j in q.jobs(cid)):
        assert time.monotonic() - t0 < timeout, q.jobs(cid)
        await asyncio.sleep(0.05)
    return q.jobs(cid)


def test_queue_renders_a_recipe(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "tiny.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    seen = []

    async def go():
        q = R.Renders(timeout=120, memory_mb=0, on_change=lambda cid, job: seen.append((cid, job["state"])))
        q.submit(7, tmp_path, "maps/tiny.map.yaml", draft=True)
        jobs = await wait_all(q, 7)
        await q.close()
        return jobs
    jobs = run(go())
    assert jobs[0]["state"] == "done", jobs
    assert jobs[0]["outputs"]["dd2vtt"] == "maps/mapgen/tiny.dd2vtt"
    assert (tmp_path / "maps" / "mapgen" / "tiny.dd2vtt").is_file()
    assert [s for _, s in seen] == ["queued", "running", "done"]
    assert all(c == 7 for c, _ in seen)


def test_queue_reports_a_broken_recipe(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "bad.map.yaml").write_text("map: {title: x, width_ft: 10, height_ft: 10}\nsteps: [{op: no_such_op}]\n", encoding="utf-8", newline="\n")

    async def go():
        q = R.Renders(timeout=60, memory_mb=0)
        q.submit(1, tmp_path, "maps/bad.map.yaml", draft=True)
        jobs = await wait_all(q, 1)
        await q.close()
        return jobs
    job = run(go())[0]
    assert job["state"] == "failed"
    assert "mapgen" in job["error"] and str(tmp_path) not in job["error"]


def test_queue_runs_one_at_a_time_in_order(tmp_path):
    order = []

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", f"import time; time.sleep(0.3); print({recipe.name!r})"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd,
                      on_change=lambda cid, j: order.append((j["path"], j["state"])))
        for n in ("a", "b", "c"):
            (tmp_path / "maps").mkdir(exist_ok=True)
            (tmp_path / "maps" / f"{n}.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
            q.submit(1, tmp_path, f"maps/{n}.map.yaml", draft=True)
        running = [j for j in q.jobs(1) if j["state"] == "running"]
        await asyncio.sleep(0.1)
        running = [j for j in q.jobs(1) if j["state"] == "running"]
        jobs = await wait_all(q, 1)
        await q.close()
        return running, jobs
    running, jobs = run(go())
    assert len(running) == 1
    starts = [p for p, s in order if s == "running"]
    assert starts == ["maps/a.map.yaml", "maps/b.map.yaml", "maps/c.map.yaml"]
    # a fake command leaves no outputs, so the job says so instead of claiming success
    assert all(j["state"] == "failed" and "no map" in j["error"] for j in jobs)


def test_queue_refuses_a_second_render_of_the_same_recipe(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import time; time.sleep(0.5)"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml", draft=True)
        with pytest.raises(R.Busy):
            q.submit(1, tmp_path, "maps/a.map.yaml", draft=False)
        q.submit(2, tmp_path, "maps/a.map.yaml", draft=True)        # another campaign is another job
        await wait_all(q, 1)
        q.submit(1, tmp_path, "maps/a.map.yaml", draft=True)        # and once it's finished, again
        await wait_all(q, 1)
        await wait_all(q, 2)
        await q.close()
    run(go())


def test_queue_kills_a_render_past_the_time_limit(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    async def go():
        q = R.Renders(timeout=0.5, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml", draft=True)
        t0 = time.monotonic()
        jobs = await wait_all(q, 1, timeout=10)
        await q.close()
        return jobs, time.monotonic() - t0
    jobs, took = run(go())
    assert jobs[0]["state"] == "failed" and "time limit" in jobs[0]["error"]
    assert took < 5


def test_queue_keeps_a_bounded_history(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "pass"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd, keep=3)
        for _ in range(5):
            q.submit(1, tmp_path, "maps/a.map.yaml", draft=True)
            await wait_all(q, 1)
        await q.close()
        return q.jobs(1)
    assert len(run(go())) == 3


def test_close_kills_a_running_render(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import time; time.sleep(30)"]

    async def go():
        q = R.Renders(timeout=60, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml", draft=True)
        await asyncio.sleep(0.3)
        t0 = time.monotonic()
        await q.close()
        return time.monotonic() - t0
    assert run(go()) < 5


# --- the routes ---------------------------------------------------------------------------------------
@pytest.fixture
def recipes(world, campaigns_root):
    m = campaigns_root / "vale" / "maps"
    m.mkdir()
    (m / "tiny.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    (m / "bad.map.yaml").write_text("map: {title: x, width_ft: 10, height_ft: 10}\nsteps: [{op: no_such_op}]\n", encoding="utf-8", newline="\n")
    return world


def poll(client, base, h, timeout=60):
    t0 = time.monotonic()
    while True:
        jobs = client.get(f"{base}/map-renders", headers=h).json()
        if not any(j["state"] in ("queued", "running") for j in jobs):
            return jobs
        assert time.monotonic() - t0 < timeout
        time.sleep(0.05)


def test_route_renders_into_the_map_library(client, recipes):
    t, cid = recipes["tokens"], recipes["cid"]
    base, h = f"/api/campaigns/{cid}", auth(t["dm"])
    assert client.get(f"{base}/map-recipes", headers=h).json() == [
        {"path": "maps/bad.map.yaml", "outputs": None, "stale": False},
        {"path": "maps/tiny.map.yaml", "outputs": None, "stale": False}]
    r = client.post(f"{base}/map-recipes/render", json={"path": "maps/tiny.map.yaml", "draft": True}, headers=h)
    assert r.status_code == 202, r.text
    assert r.json()["state"] in ("queued", "running")
    jobs = poll(client, base, h)
    assert jobs[0]["state"] == "done"
    lib = client.get(f"{base}/map-library", headers=h).json()
    assert {"path": "maps/mapgen/tiny.dd2vtt", "imported": False} in lib
    tiny = [x for x in client.get(f"{base}/map-recipes", headers=h).json() if x["path"] == "maps/tiny.map.yaml"][0]
    assert tiny["outputs"]["dd2vtt"] == "maps/mapgen/tiny.dd2vtt" and tiny["stale"] is False
    ev, t0 = [], time.monotonic()
    while not ev and time.monotonic() - t0 < 30:                           # the log line follows the job's own state
        ev = [e for e in client.get(f"{base}/events", headers=h).json() if e["type"] == "map.render"]
    assert [e["payload"]["state"] for e in ev] == ["done"]                 # review M13: only the result is kept
    assert all(e["audience"] == "gm" for e in ev)


def test_route_says_when_a_recipe_changed_after_its_render(client, recipes, campaigns_root):
    t, cid = recipes["tokens"], recipes["cid"]
    base, h = f"/api/campaigns/{cid}", auth(t["dm"])
    client.post(f"{base}/map-recipes/render", json={"path": "maps/tiny.map.yaml", "draft": True}, headers=h)
    poll(client, base, h)
    import os
    p = campaigns_root / "vale" / "maps" / "tiny.map.yaml"
    future = time.time() + 100
    os.utime(p, (future, future))
    tiny = [x for x in client.get(f"{base}/map-recipes", headers=h).json() if x["path"] == "maps/tiny.map.yaml"][0]
    assert tiny["stale"] is True


def test_a_recipe_a_hair_newer_than_its_outputs_is_not_stale(tmp_path):
    """Linux's multigrain timestamps (6.13+) don't order the mtimes of different files: a file written after
    another can carry a coarse time a few milliseconds earlier. A recipe written just before its render then
    looked newer than the render's outputs, and test_route_renders_into_the_map_library failed now and then
    in the full suite. Only a recipe changed well after its outputs counts as stale."""
    import os
    (tmp_path / "maps" / "mapgen").mkdir(parents=True)
    recipe = tmp_path / "maps" / "tiny.map.yaml"
    recipe.write_text(SMALL, encoding="utf-8", newline="\n")
    for p in R.outputs_for("maps/tiny.map.yaml").values():
        (tmp_path / p).write_text("x", encoding="utf-8", newline="\n")
        os.utime(tmp_path / p, (1000.0, 1000.0))
    os.utime(recipe, (1000.02, 1000.02))
    from dmsuite.server.routes.maps import recipe_entry
    assert recipe_entry(tmp_path, "maps/tiny.map.yaml")["stale"] is False
    os.utime(recipe, (1002.0, 1002.0))
    assert recipe_entry(tmp_path, "maps/tiny.map.yaml")["stale"] is True


def test_route_reports_a_broken_recipe(client, recipes):
    t, cid = recipes["tokens"], recipes["cid"]
    base, h = f"/api/campaigns/{cid}", auth(t["dm"])
    client.post(f"{base}/map-recipes/render", json={"path": "maps/bad.map.yaml", "draft": True}, headers=h)
    job = poll(client, base, h)[0]
    assert job["state"] == "failed" and "no_such_op" in job["error"]


@pytest.mark.parametrize("path", ["../vale/campaign.yaml", "maps/../campaign.yaml", "maps/missing.map.yaml",
                                  "campaign.yaml"])
def test_route_refuses_paths_out_of_maps(client, recipes, path):
    t, cid = recipes["tokens"], recipes["cid"]
    r = client.post(f"/api/campaigns/{cid}/map-recipes/render", json={"path": path}, headers=auth(t["dm"]))
    assert r.status_code == 404


def test_route_refuses_a_second_render_while_queued(client, recipes, app):
    t, cid = recipes["tokens"], recipes["cid"]
    base, h = f"/api/campaigns/{cid}", auth(t["dm"])
    app.state.renders.command = lambda recipe, out, draft: [sys.executable, "-c", "import time; time.sleep(1)"]
    assert client.post(f"{base}/map-recipes/render", json={"path": "maps/tiny.map.yaml"}, headers=h).status_code == 202
    r = client.post(f"{base}/map-recipes/render", json={"path": "maps/tiny.map.yaml"}, headers=h)
    assert r.status_code == 409
    poll(client, base, h)


@pytest.mark.parametrize("role,code", [("codm", 202), ("player", 403), ("spectator", 403), ("outsider", 403)])
def test_route_roles(client, recipes, app, role, code):
    t, cid = recipes["tokens"], recipes["cid"]
    app.state.renders.command = lambda recipe, out, draft: [sys.executable, "-c", "pass"]
    base, h = f"/api/campaigns/{cid}", auth(t[role])
    assert client.post(f"{base}/map-recipes/render", json={"path": "maps/tiny.map.yaml"}, headers=h).status_code == code
    want = 200 if code == 202 else 403
    assert client.get(f"{base}/map-renders", headers=h).status_code == want
    assert client.get(f"{base}/map-recipes", headers=h).status_code == want


def test_jobs_are_per_campaign(client, recipes, app):
    t, cid = recipes["tokens"], recipes["cid"]
    app.state.renders.command = lambda recipe, out, draft: [sys.executable, "-c", "pass"]
    client.post(f"/api/campaigns/{cid}/map-recipes/render", json={"path": "maps/tiny.map.yaml"}, headers=auth(t["dm"]))
    other = [c["id"] for c in client.get("/api/campaigns", headers=auth(t["dm"])).json() if c["id"] != cid][0]
    assert client.get(f"/api/campaigns/{other}/map-renders", headers=auth(t["dm"])).json() == []


# --- T5.2: thumbnails ---------------------------------------------------------------------------------
from tests.dmsuite.test_scenes import png, uvtt    # noqa: E402


@pytest.fixture
def library(world, campaigns_root):
    import json
    m = campaigns_root / "vale" / "maps"
    (m / "mapgen").mkdir(parents=True)
    (m / "mapgen" / "camp.dd2vtt").write_text(json.dumps(uvtt(cols=4, rows=3, ppg=100)), encoding="utf-8", newline="\n")
    (m / "plain.png").write_bytes(png(1200, 600))
    (m / "broken.dd2vtt").write_text("{not json", encoding="utf-8", newline="\n")
    (campaigns_root / "vale" / "outside.png").write_bytes(png())
    return world


def thumb(client, world, path, who="dm"):
    return client.get(f"/api/campaigns/{world['cid']}/map-library/thumb", params={"path": path},
                      headers=auth(world["tokens"][who]))


def test_thumb_of_an_image_and_a_uvtt(client, library):
    from PIL import Image
    import io
    for path, size in (("maps/plain.png", (256, 128)), ("maps/mapgen/camp.dd2vtt", (256, 192))):
        r = thumb(client, library, path)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"] == "image/png"
        assert Image.open(io.BytesIO(r.content)).size == size


def test_thumb_is_cached_until_the_file_changes(client, library, campaigns_root, app):
    first = thumb(client, library, "maps/plain.png").content
    calls = []
    import dmsuite.server.routes.maps as M
    real = M.make_thumb
    M.make_thumb = lambda p: calls.append(p) or real(p)
    try:
        assert thumb(client, library, "maps/plain.png").content == first
        assert calls == []
        import os
        p = campaigns_root / "vale" / "maps" / "plain.png"
        p.write_bytes(png(600, 600, color=(10, 10, 10)))
        os.utime(p, (time.time() + 5, time.time() + 5))
        again = thumb(client, library, "maps/plain.png")
        assert again.content != first and len(calls) == 1
    finally:
        M.make_thumb = real


@pytest.mark.parametrize("path", ["outside.png", "../vale/outside.png", "maps/../outside.png", "maps/missing.png",
                                  "campaign.yaml"])
def test_thumb_refuses_paths_out_of_maps(client, library, path):
    assert thumb(client, library, path).status_code == 404


def test_thumb_of_a_broken_file_is_422(client, library):
    assert thumb(client, library, "maps/broken.dd2vtt").status_code == 422


@pytest.mark.parametrize("role", ["player", "spectator", "outsider"])
def test_thumb_is_gm_only(client, library, role):
    assert thumb(client, library, "maps/plain.png", role).status_code == 403


# --- review fixes (docs/REVIEW_dmsuite_p5_maps.md) ------------------------------------------------------
@pytest.mark.parametrize("spelling", ["maps//a.map.yaml", "maps/./a.map.yaml", "maps/link.map.yaml"])
def test_m5_one_recipe_has_one_spelling(tmp_path, spelling):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    (tmp_path / "maps" / "link.map.yaml").symlink_to(tmp_path / "maps" / "a.map.yaml")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import time; time.sleep(0.5)"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd)
        job = q.submit(1, tmp_path, "maps/a.map.yaml")
        assert job["path"] == "maps/a.map.yaml"
        with pytest.raises(R.Busy):
            q.submit(1, tmp_path, spelling)
        await wait_all(q, 1)
        await q.close()
    run(go())


@pytest.mark.skipif(os.name == "nt", reason="ends the process group, which Windows hasn't got")
def test_m9_a_timeout_kills_the_renders_own_children(tmp_path):
    import os
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    pidfile = tmp_path / "grandchild.pid"

    def cmd(recipe, out, draft):
        return [sys.executable, "-c",
                "import subprocess, sys, time\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                f"open({str(pidfile)!r}, 'w').write(str(p.pid))\n"
                "time.sleep(60)\n"]

    async def go():
        q = R.Renders(timeout=1.5, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml")
        jobs = await wait_all(q, 1, timeout=20)
        await q.close()
        return jobs
    assert run(go())[0]["state"] == "failed"
    pid = int(pidfile.read_text(encoding="utf-8"))
    for _ in range(50):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        os.kill(pid, 9)
        pytest.fail("the grandchild outlived the render")


def test_m12_a_failed_render_keeps_the_last_good_map(tmp_path):
    (tmp_path / "maps" / "mapgen").mkdir(parents=True)
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    old = tmp_path / "maps" / "mapgen" / "a.dd2vtt"
    old.write_text("the last good map", encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):          # writes half a map into its output folder, then fails
        return [sys.executable, "-c", f"open({str(out / 'a.dd2vtt')!r}, 'w').write('half'); raise SystemExit(3)"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml")
        jobs = await wait_all(q, 1)
        await q.close()
        return jobs
    assert run(go())[0]["state"] == "failed"
    assert old.read_text(encoding="utf-8") == "the last good map"
    assert not [p for p in (tmp_path / "maps" / "mapgen").iterdir() if p.name.startswith(".render-")]


def test_m10_errors_are_short_and_have_no_traceback_frames(tmp_path):
    (tmp_path / "maps").mkdir()
    (tmp_path / "maps" / "a.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")

    def cmd(recipe, out, draft):
        return [sys.executable, "-c", "import sys; sys.stdout.write('x' * 5_000_000); raise ValueError('boom')"]

    async def go():
        q = R.Renders(timeout=10, memory_mb=0, command=cmd)
        q.submit(1, tmp_path, "maps/a.map.yaml")
        jobs = await wait_all(q, 1)
        await q.close()
        return jobs
    err = run(go())[0]["error"]
    assert "ValueError: boom" in err and 'File "' not in err and len(err) <= 800


def test_m11_recipes_stops_at_the_limit(tmp_path):
    (tmp_path / "maps" / "a").mkdir(parents=True)
    (tmp_path / "maps" / "b").mkdir()
    for d in ("a", "b"):
        for i in range(3):
            (tmp_path / "maps" / d / f"{i}.map.yaml").write_text(SMALL, encoding="utf-8", newline="\n")
    assert len(R.recipes(tmp_path, limit=2)) == 2


def test_m4_the_default_command_sets_limits_in_the_child(tmp_path):
    cmd = R.default_command(tmp_path / "x.map.yaml", tmp_path, True, 512)
    assert cmd[1:4] == ["-m", "dmsuite.table.render_child", "512"] and cmd[-1] == "--draft"
    if os.name == "nt":
        pytest.skip("the limit is read with a Unix module; test_osdep runs into it on both")
    import subprocess
    r = subprocess.run([sys.executable, "-c", "import resource\nfrom dmsuite.table.render_child import limits\n"
                        "limits(512)\nprint(resource.getrlimit(resource.RLIMIT_AS)[0])"],
                       capture_output=True, text=True, cwd=str(R.SOFTWARE), encoding="utf-8")
    assert r.stdout.strip() == str(512 * 1024 * 1024), r.stderr
