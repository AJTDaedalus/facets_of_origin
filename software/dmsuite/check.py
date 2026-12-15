"""The DM suite's local gate (TASKS T0.12): frontend type-check and build, the pytest suite, and the
browser flow. Run before every push: `cd software && python -m dmsuite check`."""
import subprocess
import sys
from pathlib import Path

SOFTWARE = Path(__file__).resolve().parents[1]
WEB = SOFTWARE / "dmsuite" / "web"


def step(name: str, cmd: list[str], cwd: Path) -> bool:
    print(f"\n== {name}: {' '.join(cmd)}", flush=True)
    ok = subprocess.run(cmd, cwd=cwd).returncode == 0
    print(f"== {name}: {'ok' if ok else 'FAILED'}", flush=True)
    return ok


def run_checks(e2e: bool = True) -> int:
    steps = []
    if not (WEB / "node_modules").is_dir():
        steps.append(("npm ci", ["npm", "ci"], WEB))
    steps += [("frontend check", ["npm", "run", "check"], WEB),
              ("frontend build", ["npm", "run", "build"], WEB),
              ("pytest", [sys.executable, "-m", "pytest", "tests/dmsuite", "tests/test_no_private_canon.py", "-q"],
               SOFTWARE)]
    if e2e:
        steps.append(("browser flow", [sys.executable, "-m", "pytest", "tests/dmsuite/e2e/e2e_flow.py", "-q"],
                      SOFTWARE))
    for name, cmd, cwd in steps:
        if not step(name, cmd, cwd):
            return 1
    print("\nAll checks passed.")
    return 0
