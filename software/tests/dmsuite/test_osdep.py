"""The suite on Linux and Windows: locks, render limits, text files that read the same on both, and the gate."""
import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dmsuite import check, osdep
from dmsuite.backup import BackupError, _safe_members

SOFTWARE = Path(__file__).resolve().parents[2]


def test_shared_locks_go_together_and_an_exclusive_one_waits_for_neither(tmp_path):
    p = tmp_path / "x.lock"
    with open(p, "a+", encoding="utf-8") as a, open(p, "a+", encoding="utf-8") as b, open(p, "a+", encoding="utf-8") as c:
        osdep.lock(a)
        osdep.lock(b)
        with pytest.raises(BlockingIOError):
            osdep.lock(c, exclusive=True)
        a.close()
        b.close()
        osdep.lock(c, exclusive=True)
        with open(p, "a+", encoding="utf-8") as d, pytest.raises(BlockingIOError):
            osdep.lock(d)


def test_the_data_folder_can_be_renamed_while_its_lock_is_held(tmp_path):
    db = tmp_path / "data" / "dmsuite.db"
    db.parent.mkdir()
    with open(osdep.lock_path(db), "a+", encoding="utf-8") as f:
        osdep.lock(f, exclusive=True)
        db.parent.rename(tmp_path / "aside")
    assert (tmp_path / "aside").is_dir()


def child(code: str, **env) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-c", code], cwd=SOFTWARE, env={**os.environ, **env},
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def test_a_render_over_its_memory_limit_fails_and_one_under_it_doesnt():
    code = "from dmsuite.osdep import limit_self\nlimit_self({})\nx = bytearray(900 * 2**20)\nprint('made it')"
    over, under = child(code.format(500)), child(code.format(3000))
    out, _ = over.communicate(timeout=60)
    assert over.returncode != 0 and b"MemoryError" in out
    out, _ = under.communicate(timeout=60)
    assert under.returncode == 0 and b"made it" in out


@pytest.mark.skipif(not osdep.WINDOWS, reason="Linux ends the child itself (test_map_renders)")
def test_a_render_ends_when_its_server_does():
    server = child("import time\ntime.sleep(60)")
    # a venv's python.exe starts the real one, so the server's own number comes from os.getpid() in life; here the
    # launcher's will do, since it ends with the process it started
    render = child("from dmsuite.osdep import limit_self\nlimit_self(0)\nimport time\nprint('up', flush=True)\n"
                   "time.sleep(60)", **{osdep.PARENT_ENV: str(server.pid)})
    assert render.stdout.readline().strip() == b"up"
    assert render.poll() is None
    server.kill()
    render.wait(timeout=20)
    assert render.returncode != 0


class Tar:
    def __init__(self, name):
        import tarfile
        self.m = tarfile.TarInfo(name)

    def getmembers(self):
        return [self.m]


@pytest.mark.parametrize("name", ["/etc/x", "../x", "packs/../../x", "C:/x", "C:x", "\\x", "packs\\..\\..\\x"])
def test_an_archive_path_that_leaves_either_system_is_refused(name):
    with pytest.raises(BackupError):
        _safe_members(Tar(name))
    assert _safe_members(Tar("packs/1/book/inn.md"))


def test_text_files_name_their_encoding_and_line_ending():
    """Windows defaults to cp1252 and CRLF, so every text file the software opens says UTF-8, and one it writes
    says which line ending."""
    bad = []
    for p in sorted(SOFTWARE.rglob("*.py")):
        rel = p.relative_to(SOFTWARE)
        if any(x.startswith(".") or x in ("node_modules", "_output", "data") for x in rel.parts):
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if not isinstance(n, ast.Call):
                continue
            kw = {k.arg for k in n.keywords}
            name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
            if None in kw:
                continue
            if isinstance(n.func, ast.Attribute) and name in ("read_text", "write_text"):
                if "encoding" not in kw and len(n.args) <= (name == "write_text"):
                    bad.append(f"{rel}:{n.lineno} {name} without encoding")
                if name == "write_text" and "newline" not in kw:
                    bad.append(f"{rel}:{n.lineno} write_text without newline")
            elif isinstance(n.func, ast.Name) and name == "open":
                mode = ast.unparse(n.args[1]) if len(n.args) > 1 else next(
                    (ast.unparse(k.value) for k in n.keywords if k.arg == "mode"), "'r'")
                if "b" not in mode and "encoding" not in kw:
                    bad.append(f"{rel}:{n.lineno} open without encoding")
    assert bad == []


def test_the_parallel_gate_reads_pytests_summary():
    assert check.counts("....\n3 passed, 1 skipped in 2.10s") == {"passed": 3, "skipped": 1}
    assert check.counts("5 passed\nx\n1 failed, 2 passed, 2 errors in 61.00s (0:01:01)") == \
        {"failed": 1, "passed": 2, "error": 2}
    assert check.counts("nothing ran") == {}


def test_the_parallel_gates_timed_files_exist():
    assert [f for f in check.TIMED if not (SOFTWARE / f).is_file()] == []


@pytest.mark.skipif(os.name != "nt", reason="junctions are Windows folder links")
def test_a_backup_leaves_out_a_junction(tmp_path):
    from dmsuite.backup import _walk
    (tmp_path / "real").mkdir()
    (tmp_path / "real" / "a.md").write_text("a", encoding="utf-8", newline="\n")
    subprocess.run(["cmd", "/c", "mklink", "/J", str(tmp_path / "real" / "loop"), str(tmp_path / "real")], check=True)
    skipped: list = []
    assert [p.name for p in _walk(tmp_path, skipped, "")] == ["a.md"]
    assert skipped == ["real/loop/ (a link)"]


@pytest.mark.skipif(os.name != "nt", reason="the lock is beside the database elsewhere")
def test_a_data_folder_at_the_top_of_a_drive_has_its_lock_elsewhere():
    p = osdep.lock_path(Path("C:/dmsuite-nowhere/dmsuite.db"))
    assert p.parent != Path("C:/") and p.parent.is_dir()
    assert p == osdep.lock_path(Path("c:/DMSUITE-nowhere/dmsuite.db"))        # one folder, one lock, however it's typed


def test_check_sees_a_second_edit_to_a_changed_file(monkeypatch):
    from dmsuite import check
    texts = iter(["one", "two"])
    monkeypatch.setattr(check, "_out", lambda cmd: (0, next(texts) if "diff" in cmd else " M a.py"))
    assert check._tree() != check._tree()
    monkeypatch.setattr(check, "_out", lambda cmd: (128, "fatal"))
    with pytest.raises(SystemExit):
        check._tree()


def test_scripts_are_served_as_scripts():
    import mimetypes
    mimetypes.add_type("text/plain", ".js")
    osdep.web_types()
    assert mimetypes.guess_type("a.js")[0] == "text/javascript"
