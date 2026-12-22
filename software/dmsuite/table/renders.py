"""Map renders as a background job (TASKS T5.1, DECISIONS P5-D1).

A recipe is a `*.map.yaml` file anywhere under the campaign's `maps/` folder. mapgen writes its PNG,
`.dd2vtt` and `meta.json` into the `mapgen/` folder beside the recipe, as the command line does, so the
map library finds the result with no extra step.

One render runs at a time, in a child process (`python -m mapgen render`) with a time limit and
a memory limit, so a slow or runaway recipe can't stall the server. The rest wait in
order. The queue is in memory: a restart drops it, and the DM presses Render again.
"""
from __future__ import annotations

import asyncio
import inspect
import itertools
import os
import shutil
import sys
import time
from collections import deque
from pathlib import Path

from dmsuite import osdep

SOFTWARE = Path(__file__).resolve().parents[2]
RECIPE_SUFFIXES = (".map.yaml", ".map.yml")
ACTIVE = ("queued", "running")


class Busy(Exception):
    """The recipe is already queued or rendering for this campaign."""


def _stem(name: str) -> str:
    for suf in RECIPE_SUFFIXES:
        if name.endswith(suf):
            return name[: -len(suf)]
    return name


def recipes(folder: Path, limit: int = 2000) -> list[str]:
    """Recipe files under `maps/`, relative to the campaign folder. Hidden folders and links out are skipped."""
    root = Path(folder).resolve()
    maps = root / "maps"
    out: list[str] = []
    if not maps.is_dir():
        return out
    for dirpath, dirs, files in os.walk(maps):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "mapgen")
        for name in sorted(files):
            if name.startswith(".") or not name.endswith(RECIPE_SUFFIXES):
                continue
            rel = (Path(dirpath) / name).relative_to(root).as_posix()
            try:
                resolve_recipe(root, rel)
            except FileNotFoundError:
                continue
            out.append(rel)
            if len(out) >= limit:
                return sorted(out)                       # review M11
    return sorted(out)


def resolve_recipe(folder: Path, rel) -> Path:
    """A recipe named relative to the campaign folder: under `maps/`, not hidden, not a link out."""
    root = Path(folder).resolve()
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel or "\0" in rel:
        raise FileNotFoundError(rel)
    parts = Path(rel).parts
    if not parts or parts[0] != "maps" or ".." in parts or any(p.startswith(".") for p in parts) \
            or not rel.endswith(RECIPE_SUFFIXES):
        raise FileNotFoundError(rel)
    try:
        p = (root / rel).resolve()
        if not p.is_relative_to(root / "maps") or any(x.startswith(".") for x in p.relative_to(root).parts) \
                or not p.is_file():
            raise FileNotFoundError(rel)
    except (OSError, ValueError):
        raise FileNotFoundError(rel) from None
    return p


def outputs_for(rel: str) -> dict:
    """Where mapgen writes a recipe's map, relative to the campaign folder."""
    p = Path(rel)
    stem = _stem(p.name)
    out = p.parent / "mapgen"
    return {"png": (out / f"{stem}.png").as_posix(), "dd2vtt": (out / f"{stem}.dd2vtt").as_posix()}


def default_command(recipe: Path, out: Path, draft: bool, memory_mb: int = 0) -> list[str]:
    """The child sets its own limits (render_child) so the fork runs no Python in the server (review M4)."""
    cmd = [sys.executable, "-m", "dmsuite.table.render_child", str(int(memory_mb)), str(recipe), "--out", str(out)]
    return cmd + ["--draft"] if draft else cmd


def canonical(folder: Path, recipe: Path) -> str:
    """One spelling per recipe file (`maps//a.map.yaml`, `maps/./a.map.yaml` and a link all name the file
    they resolve to), so the busy check and the output names agree (review M5)."""
    return recipe.relative_to(Path(folder).resolve()).as_posix()


class Renders:
    """The render queue. `on_change(cid, job)` is called (and awaited, if it's a coroutine) on every
    state change: queued, running, done or failed."""

    def __init__(self, timeout: float = 600, memory_mb: int = 4096, on_change=None, command=None, keep: int = 20):
        self.timeout = timeout
        self.memory_mb = memory_mb
        self.on_change = on_change
        self.command = command or (lambda recipe, out, draft: default_command(recipe, out, draft, self.memory_mb))
        self.keep = keep
        self._ids = itertools.count(1)
        self._jobs: dict[int, deque] = {}
        self._queue: asyncio.Queue | None = None
        self._worker: asyncio.Task | None = None
        self._proc = None
        self._current: dict | None = None
        self._pending: set = set()

    # --- public -----------------------------------------------------------------------------------------
    def jobs(self, cid: int) -> list[dict]:
        """This campaign's jobs, newest first."""
        return [self._public(j) for j in reversed(self._jobs.get(cid, ()))]

    def submit(self, cid: int, folder: Path, rel: str, draft: bool = False) -> dict:
        recipe = resolve_recipe(folder, rel)
        rel = canonical(folder, recipe)
        if any(j["path"] == rel and j["state"] in ACTIVE for j in self._jobs.get(cid, ())):
            raise Busy(rel)
        job = {"id": next(self._ids), "cid": cid, "path": rel, "draft": bool(draft), "state": "queued",
               "error": None, "outputs": None, "queued": time.time(), "started": None, "ended": None,
               "_recipe": recipe, "_folder": Path(folder).resolve()}
        hist = self._jobs.setdefault(cid, deque())
        hist.append(job)
        self._trim(hist)
        if self._queue is None:
            self._queue = asyncio.Queue()
        self._queue.put_nowait(job)
        if self._worker is None or self._worker.done():
            self._worker = asyncio.get_running_loop().create_task(self._run())
        self._notify(job)
        return self._public(job)

    def forget(self, cid: int) -> None:
        """A deleted campaign's renders (review Q1 of 6.10): its list goes, its queued jobs never start, the
        one running is killed, and none of them is announced."""
        for job in self._jobs.pop(cid, ()):
            job["_gone"] = True
        if self._current is not None and self._current.get("_gone"):
            self._kill()

    async def close(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            try:
                await self._worker
            except (asyncio.CancelledError, Exception):
                pass
        self._kill()
        p, self._proc = self._proc, None
        if p is not None:
            try:
                await asyncio.wait_for(p.wait(), 5)
            except (asyncio.TimeoutError, ProcessLookupError):
                pass
        if self._pending:
            await asyncio.gather(*self._pending, return_exceptions=True)

    # --- inside -----------------------------------------------------------------------------------------
    def _trim(self, hist: deque) -> None:
        while len(hist) > self.keep:
            for j in hist:
                if j["state"] not in ACTIVE:
                    hist.remove(j)
                    break
            else:
                return

    @staticmethod
    def _public(job: dict) -> dict:
        return {k: v for k, v in job.items() if not k.startswith("_") and k != "cid"}

    def _notify(self, job: dict) -> None:
        if self.on_change is None or job.get("_gone"):
            return
        res = self.on_change(job["cid"], self._public(job))
        if inspect.isawaitable(res):
            t = asyncio.get_running_loop().create_task(res)
            self._pending.add(t)
            t.add_done_callback(self._pending.discard)

    def _kill(self) -> None:
        p = self._proc
        if p is not None and p.returncode is None:
            try:
                osdep.kill_group(p)
            except (ProcessLookupError, PermissionError, OSError):
                try:
                    p.kill()
                except ProcessLookupError:
                    pass

    def _clean(self, text: str, job: dict) -> str:
        text = text.replace(str(job["_recipe"]), job["path"]).replace(str(job["_folder"]) + os.sep, "")
        text = text.replace(str(job["_folder"]), "the campaign folder").replace(str(SOFTWARE), "mapgen")
        lines = [ln for ln in text.strip().splitlines()                 # no traceback frames (review M10)
                 if ln.strip() and not ln.startswith(("  File ", "Traceback ", "    "))]
        return ("\n".join(lines[-6:]) or "the render failed")[-800:]

    async def _run(self) -> None:
        while True:
            job = await self._queue.get()
            if job.get("_gone"):
                continue
            self._current = job
            try:
                await self._render(job)
            except asyncio.CancelledError:
                job.update(state="failed", error="the server stopped", ended=time.time())
                raise
            except Exception as e:                                   # never let one job stop the queue
                job.update(state="failed", error=f"{type(e).__name__}: {e}", ended=time.time())
                self._notify(job)

    @staticmethod
    async def _tail(stream, keep: int = 64 * 1024) -> bytes:
        """Read a stream to its end, keeping only the last `keep` bytes (review M10)."""
        buf = b""
        while True:
            chunk = await stream.read(65536)
            if not chunk:
                return buf
            buf = (buf + chunk)[-keep:]

    async def _render(self, job: dict) -> None:
        job.update(state="running", started=time.time())
        self._notify(job)
        outs = outputs_for(job["path"])
        out_dir = job["_folder"] / Path(outs["dd2vtt"]).parent
        # mapgen writes into a hidden folder first, so a killed or failed render leaves the last good map
        # in place (review M12); the map library skips hidden folders
        tmp = out_dir / f".render-{job['id']}"
        try:
            await self._spawn(job, tmp, outs, out_dir)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self._notify(job)

    async def _spawn(self, job: dict, tmp: Path, outs: dict, out_dir: Path) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, osdep.PARENT_ENV: str(os.getpid()), "PYTHONPATH": os.pathsep.join(filter(None, [str(SOFTWARE), os.environ.get("PYTHONPATH")]))}
        self._proc = await asyncio.create_subprocess_exec(
            *self.command(job["_recipe"], tmp, job["draft"]), cwd=str(SOFTWARE), env=env,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE, start_new_session=True)
        if job.get("_gone"):                                         # forgotten while the process was starting
            self._kill()
        try:
            err = await asyncio.wait_for(self._tail(self._proc.stderr), self.timeout)
            await asyncio.wait_for(self._proc.wait(), 10)
        except asyncio.TimeoutError:
            self._kill()
            await self._proc.wait()
            self._proc = None
            job.update(state="failed", ended=time.time(),
                       error=f"the render ran past the time limit ({self.timeout:g} s) and was stopped")
            return
        finally:
            if self._proc is not None and self._proc.returncode is None:
                self._kill()
        code = self._proc.returncode
        self._proc = None
        if code != 0:
            msg = err.decode("utf-8", "replace")
            if code < 0 and not msg.strip():
                msg = "the render was stopped (it may have run out of memory)"
            job.update(state="failed", ended=time.time(), error=self._clean(msg, job))
            return
        stem = Path(outs["dd2vtt"]).stem
        made = {suf: tmp / f"{stem}{suf}" for suf in (".png", ".dd2vtt", ".meta.json")}
        if not (made[".png"].is_file() and made[".dd2vtt"].is_file()):
            job.update(state="failed", ended=time.time(), error="mapgen finished but wrote no map")
            return
        for suf, p in made.items():
            if p.is_file():
                osdep.replace(p, out_dir / p.name)
        job.update(state="done", ended=time.time(), outputs=outs)
