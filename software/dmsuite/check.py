"""The DM suite's local gate (TASKS T0.12): frontend type-check and build, the pytest suite, and the
browser flow. Run before every push: `cd software && python -m dmsuite check`.

`--jobs N` runs the same tests N files at a time, each in its own process, and each browser flow by itself. The
tests that measure time then run alone at the end. It fails if fewer tests ran than pytest collects, or if the
work tree changed on the way. `--no-timing` leaves out the tests marked `timing`, for a busy machine. Works on
Linux and Windows."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SOFTWARE = Path(__file__).resolve().parents[1]
WEB = SOFTWARE / "dmsuite" / "web"
UNIT = ["tests/dmsuite", "tests/test_no_private_canon.py"]
E2E = "tests/dmsuite/e2e/e2e_flow.py"
MAX_FLOWS = 4                       # each flow runs a server and up to three browsers
NO_TIMING = ["-m", "not timing"]
TIMED = {f"tests/dmsuite/{n}.py" for n in (      # these have time limits, so they get the machine to themselves
    "test_map_renders", "test_p6_loose_ends_review", "test_review_p0", "test_review_p2_fog", "test_rolltables",
    "test_saves", "test_templates_api", "test_perf")}


def npm(*args: str) -> list[str]:
    return [shutil.which("npm") or "npm", *args]          # npm.cmd on Windows, which needs its full name


def step(name: str, cmd: list[str], cwd: Path) -> bool:
    print(f"\n== {name}: {' '.join(cmd)}", flush=True)
    ok = subprocess.run(cmd, cwd=cwd).returncode == 0
    print(f"== {name}: {'ok' if ok else 'FAILED'}", flush=True)
    return ok


def _out(cmd: list[str]) -> tuple[int, str]:
    r = subprocess.run(cmd, cwd=SOFTWARE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                       errors="replace", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return r.returncode, r.stdout


def _tree() -> str:
    """The commit, the changed files and what changed in them, to notice an edit made while the tests ran."""
    out = [_out(["git", *a]) for a in (["rev-parse", "HEAD"], ["status", "--porcelain"], ["diff", "HEAD"])]
    if any(code for code, _ in out):
        raise SystemExit("git can't read the work tree, so a change during the tests would go unseen")
    return "".join(text for _, text in out)


def _collect(*what: str) -> list[str]:
    code, text = _out([sys.executable, "-m", "pytest", *what, "--collect-only", "-q"])
    if code:
        print(text)
        raise SystemExit("the tests couldn't be collected")
    return [ln.strip() for ln in text.splitlines() if "::" in ln]


def counts(text: str) -> dict[str, int]:
    """What pytest's last summary line counts: {"passed": 12, "skipped": 1}."""
    last = next((ln for ln in reversed(text.splitlines()) if re.search(r"\bin [\d.]+s", ln)), "")
    out: dict[str, int] = {}
    for n, what in re.findall(r"(\d+) (passed|failed|errors?|skipped|xfailed|xpassed)", last):
        what = what.rstrip("s") if what.startswith("error") else what
        out[what] = out.get(what, 0) + int(n)
    return out


def run_parallel(jobs: int, e2e: bool = True, timing: bool = True) -> int:
    pick = [] if timing else NO_TIMING
    alone = TIMED if timing else set()
    before, start = _tree(), time.monotonic()
    tests = _collect(*UNIT, *pick)
    flows = _collect(E2E, *pick) if e2e else []
    files = sorted({t.split("::")[0] for t in tests}, key=lambda f: -(SOFTWARE / f).stat().st_size)
    logs = Path(tempfile.mkdtemp(prefix="dmsuite-check-"))
    print(f"\n== {len(tests)} tests in {len(files)} files, {len(flows)} browser flows; logs in {logs}", flush=True)
    total: dict[str, int] = {}
    bad: list[str] = []
    skips: dict[str, int] = {}

    def one(what: str):
        code, text = _out([sys.executable, "-m", "pytest", what, "-q", "-rs", "-p", "no:cacheprovider", *pick])
        (logs / (re.sub(r"[^\w.-]", "_", what) + ".log")).write_text(text, encoding="utf-8", newline="\n")
        return what, code, text

    def note(result) -> None:
        what, code, text = result
        for k, n in counts(text).items():
            total[k] = total.get(k, 0) + n
        for n, why in re.findall(r"^SKIPPED \[(\d+)\] \S+: (.*)", text, re.M):
            skips[why] = skips.get(why, 0) + int(n)
        if code:
            bad.append(what)
            print(f"FAILED {what}\n" + "\n".join(text.splitlines()[-40:]), flush=True)

    with ThreadPoolExecutor(jobs) as units, ThreadPoolExecutor(min(jobs, MAX_FLOWS)) as browsers:
        waiting = [units.submit(one, f) for f in files if f not in alone] + [browsers.submit(one, f) for f in flows]
        for w in waiting:
            note(w.result())
    for f in files:
        if f in alone:
            note(one(f))
    want, ran = len(tests) + len(flows), sum(total.values())
    print(f"\n== {', '.join(f'{n} {k}' for k, n in sorted(total.items()))} of {want}, "
          f"{time.monotonic() - start:.0f} s", flush=True)
    for why, n in sorted(skips.items()):
        print(f"   skipped {n}: {why}")
    if ran != want:
        bad.append(f"{want} tests were collected and {ran} reported")
    if _tree() != before:
        bad.append("the work tree changed while the tests ran")
    for b in bad:
        print(f"FAILED {b}")
    return 1 if bad else 0


def run_checks(e2e: bool = True, jobs: int = 1, timing: bool = True) -> int:
    pick = [] if timing else NO_TIMING
    steps = []
    if not (WEB / "node_modules").is_dir():
        steps.append(("npm ci", npm("ci"), WEB))
    steps += [("frontend check", npm("run", "check"), WEB), ("frontend build", npm("run", "build"), WEB)]
    if jobs <= 1:
        steps.append(("pytest", [sys.executable, "-m", "pytest", *UNIT, "-q", *pick], SOFTWARE))
        if e2e:
            steps.append(("browser flow", [sys.executable, "-m", "pytest", E2E, "-q", *pick], SOFTWARE))
    for name, cmd, cwd in steps:
        if not step(name, cmd, cwd):
            return 1
    if jobs > 1 and run_parallel(jobs, e2e, timing):
        return 1
    print("\nAll checks passed." + ("" if timing else " The tests with time limits were left out."))
    return 0
