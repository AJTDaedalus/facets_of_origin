"""T5.7: backup and restore (DECISIONS P5-D4)."""
import asyncio
import hashlib
import io
import json
import sqlite3
import tarfile
import threading
import time
from pathlib import Path

import pytest

from dmsuite import backup as B
from dmsuite.server.config import REPO_ROOT, Settings
from dmsuite.storage.db import Database
from tests.dmsuite.conftest import auth, unix_modes


@pytest.fixture
def filled(world, client, campaigns_root, settings, app):
    """The world campaign with a character, a chat line and an asset, and a file in its pack."""
    t, cid = world["tokens"], world["cid"]
    (campaigns_root / "vale" / "book").mkdir()
    (campaigns_root / "vale" / "book" / "inn.md").write_text("# The Inn\n", encoding="utf-8", newline="\n")
    (campaigns_root / "vale" / ".git").mkdir()
    (campaigns_root / "vale" / ".git" / "HEAD").write_text("ref: x\n", encoding="utf-8", newline="\n")
    from tests.dmsuite.test_scenes import png
    r = client.post(f"/api/campaigns/{cid}/assets", content=png(), headers={**auth(t["dm"]), "Content-Type": "image/png"})
    assert r.status_code == 200, r.text
    from dmsuite.table.events import append
    app.state.db.write_sync(lambda s: append(s, cid, None, "chat", {"text": "before the backup", "to": "all"}))
    return world


def rows(db: Path, sql: str):
    con = sqlite3.connect(db)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_backup_holds_the_database_assets_and_packs(filled, settings, tmp_path):
    out = tmp_path / "backups"
    arc = B.backup(settings, out)
    assert arc.parent == out and arc.name.startswith("dmsuite-backup-") and arc.name.endswith(".tar.gz")
    with tarfile.open(arc) as tar:
        names = set(tar.getnames())
        man = json.load(tar.extractfile("manifest.json"))
    assert "dmsuite.db" in names
    assert any(n.startswith("assets/") for n in names)
    cid = str(filled["cid"])
    assert f"packs/{cid}/book/inn.md" in names and f"packs/{cid}/campaign.yaml" in names
    assert not any("/.git/" in n for n in names)
    with tarfile.open(arc) as tar:
        files = {m.name for m in tar.getmembers() if m.isfile()} - {"manifest.json"}
    assert set(man["files"]) == files
    assert man["campaigns"][cid]["folder"].endswith("vale")


def test_backup_without_packs(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "b", packs=False)
    with tarfile.open(arc) as tar:
        assert not any(n.startswith("packs/") for n in tar.getnames())


def test_backup_refuses_a_folder_inside_the_repo(settings):
    with pytest.raises(B.BackupError, match="inside the public repo"):
        B.backup(settings, REPO_ROOT / "software" / "backups")
    with pytest.raises(ValueError):
        Settings(backup_dir=REPO_ROOT / "x", _env_file=None)


def test_backup_during_writes_restores_every_committed_row(settings, tmp_path):
    db = Database(settings.db_path)
    db.migrate()
    from dmsuite.storage.models import KeyValue
    stop = threading.Event()
    written = []

    def writer():
        n = 0
        while not stop.is_set():
            n += 1
            db.write_sync(lambda s, n=n: s.add(KeyValue(key=f"k{n}", value="v")))
            written.append(n)
    th = threading.Thread(target=writer)
    th.start()
    time.sleep(0.2)
    before = len(written)
    arc = B.backup(settings, tmp_path / "b", packs=False)
    stop.set()
    th.join()
    db.close()
    target = tmp_path / "restored"
    B.restore(arc, target)
    got = {k for (k,) in rows(target / "dmsuite.db", "select key from kv where key like 'k%'")}
    assert {f"k{i}" for i in range(1, before + 1)} <= got                 # everything committed before it began
    assert rows(target / "dmsuite.db", "pragma integrity_check") == [("ok",)]


def test_restore_into_an_empty_folder_with_packs_elsewhere(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "b")
    target, packs = tmp_path / "new-data", tmp_path / "new-packs"
    report = B.restore(arc, target, packs_to=packs)
    assert (packs / "vale" / "book" / "inn.md").read_text(encoding="utf-8") == "# The Inn\n"
    folders = [f for (f,) in rows(target / "dmsuite.db", "select folder from campaign")]
    assert str((packs / "vale").resolve()) in folders
    assert any(p.is_file() for p in (target / "assets").iterdir())
    assert any("vale" in line for line in report)
    # and a server starts on it with the campaign and its history intact
    from fastapi.testclient import TestClient
    from dmsuite.server.main import create_app
    s2 = Settings(data_dir=target, campaign_roots=[packs], login_rate_limit="1000/minute", bcrypt_rounds=4,
                  _env_file=None)
    with TestClient(create_app(s2)) as c:
        tok = c.post("/api/auth/login", json={"username": "dungeonmaster", "password": "correct horse"}).json()["token"]
        evs = c.get(f"/api/campaigns/{filled['cid']}/events", headers=auth(tok)).json()
        assert any(e["type"] == "chat" and e["payload"].get("text") == "before the backup" for e in evs)


def test_restore_refuses_a_changed_file(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "b")
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(arc) as src, tarfile.open(bad, "w:gz") as dst:
        for m in src.getmembers():
            data = src.extractfile(m).read() if m.isfile() else None
            if m.name.endswith("inn.md"):
                data = b"# Tampered\n"
                m.size = len(data)
            dst.addfile(m, io.BytesIO(data) if data is not None else None)
    with pytest.raises(B.BackupError, match="inn.md"):
        B.restore(bad, tmp_path / "t")
    assert not (tmp_path / "t" / "dmsuite.db").exists()


def test_restore_refuses_an_extra_or_unsafe_member(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "b", packs=False)
    for name in ("../evil.txt", "extra.txt"):
        bad = tmp_path / f"bad{len(name)}.tar.gz"
        with tarfile.open(arc) as src, tarfile.open(bad, "w:gz") as dst:
            for m in src.getmembers():
                dst.addfile(m, src.extractfile(m) if m.isfile() else None)
            info = tarfile.TarInfo(name)
            info.size = 1
            dst.addfile(info, io.BytesIO(b"x"))
        with pytest.raises(B.BackupError):
            B.restore(bad, tmp_path / f"t{len(name)}")
    assert not (tmp_path / "evil.txt").exists()


def test_restore_refuses_while_a_server_holds_the_database(filled, settings, tmp_path, client):
    arc = B.backup(settings, tmp_path / "b", packs=False)
    with pytest.raises(B.BackupError, match="running"):
        B.restore(arc, settings.data_dir, force=True)


def test_restore_wont_overwrite_without_force_and_force_moves_it_aside(settings, tmp_path):
    db = Database(settings.db_path)
    db.migrate()
    db.close()
    arc = B.backup(settings, tmp_path / "b", packs=False)
    with pytest.raises(B.BackupError, match="not empty"):
        B.restore(arc, settings.data_dir)
    B.restore(arc, settings.data_dir, force=True)
    aside = [p for p in settings.data_dir.parent.iterdir() if p.name.startswith(settings.data_dir.name + ".before-restore-")]
    assert len(aside) == 1 and (aside[0] / "dmsuite.db").is_file()
    assert (settings.data_dir / "dmsuite.db").is_file()


def test_restore_leaves_an_existing_pack_alone_without_force(filled, settings, tmp_path, campaigns_root):
    arc = B.backup(settings, tmp_path / "b")
    (campaigns_root / "vale" / "book" / "inn.md").write_text("# Edited since\n", encoding="utf-8", newline="\n")
    report = B.restore(arc, tmp_path / "t")
    assert (campaigns_root / "vale" / "book" / "inn.md").read_text(encoding="utf-8") == "# Edited since\n"
    assert any("left as it was" in line for line in report)


def test_rotation_keeps_the_newest(tmp_path):
    for i in range(6):
        p = tmp_path / f"dmsuite-backup-2026120{i}-000000.tar.gz"
        p.write_bytes(b"x")
    (tmp_path / "other.txt").write_text("keep me", encoding="utf-8", newline="\n")
    B.rotate(tmp_path, keep=3)
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "dmsuite-backup-20261203-000000.tar.gz", "dmsuite-backup-20261204-000000.tar.gz",
        "dmsuite-backup-20261205-000000.tar.gz", "other.txt"]


def test_daily_loop_takes_and_rotates(settings, tmp_path, monkeypatch):
    db = Database(settings.db_path)
    db.migrate()
    db.close()
    out = tmp_path / "daily"
    left, rotate = [], B.rotate

    def counted(folder, keep):
        rotate(folder, keep)
        left.append(len(list(Path(folder).glob("dmsuite-backup-*.tar.gz"))))
    monkeypatch.setattr(B, "rotate", counted)

    async def go():
        task = asyncio.get_running_loop().create_task(B.daily(settings, out, keep=2, every=0.05, first=0.05))
        t0 = time.monotonic()
        while len(left) < 4 and time.monotonic() - t0 < 60:             # four rounds, however long they take
            await asyncio.sleep(0.02)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    assert left[:4] == [1, 2, 2, 2]


def test_names_dont_collide_within_a_second(settings, tmp_path):
    db = Database(settings.db_path)
    db.migrate()
    db.close()
    a = B.backup(settings, tmp_path / "b", packs=False)
    b = B.backup(settings, tmp_path / "b", packs=False)
    assert a != b and a.is_file() and b.is_file()


def test_cli_backup_and_restore(settings, tmp_path, monkeypatch):
    db = Database(settings.db_path)
    db.migrate()
    db.close()
    monkeypatch.setenv("DMSUITE_DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("DMSUITE_CAMPAIGN_ROOTS", "[]")
    from dmsuite.__main__ import main
    assert main(["backup", "--no-packs", "--out", str(tmp_path / "c")]) == 0
    arc = next((tmp_path / "c").glob("*.tar.gz"))
    monkeypatch.setenv("DMSUITE_DATA_DIR", str(tmp_path / "fresh"))
    assert main(["restore", str(arc)]) == 0
    assert (tmp_path / "fresh" / "dmsuite.db").is_file()
    assert main(["restore", str(arc)]) == 1                                 # not empty now


# --- review fixes (docs/REVIEW_dmsuite_p5_backup.md) -----------------------------------------------------
@unix_modes
def test_b1_the_archive_and_its_folder_are_private(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "private")
    assert arc.stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "private").stat().st_mode & 0o077 == 0


def rewrite(arc: Path, dst: Path, change):
    """A copy of an archive with its manifest changed by `change(manifest)`."""
    with tarfile.open(arc) as src, tarfile.open(dst, "w:gz") as out:
        for m in src.getmembers():
            if m.name == "manifest.json":
                man = json.load(src.extractfile(m))
                change(man)
                data = json.dumps(man).encode()
                m.size = len(data)
                out.addfile(m, io.BytesIO(data))
            else:
                out.addfile(m, src.extractfile(m) if m.isfile() else None)


def test_b2_folders_come_from_the_database_not_the_manifest(filled, settings, tmp_path):
    arc = B.backup(settings, tmp_path / "b")
    cid = str(filled["cid"])
    bad = tmp_path / "bad.tar.gz"
    elsewhere = tmp_path / "planted"
    rewrite(arc, bad, lambda m: m["campaigns"].update({cid: {"folder": str(elsewhere)}, "x": {"folder": "/tmp/x"}}))
    B.restore(bad, tmp_path / "t")
    assert not elsewhere.exists()


def test_b3_packs_to_with_two_folders_of_one_name(world, client, campaigns_root, settings, tmp_path):
    t = world["tokens"]
    second = campaigns_root / "deeper" / "vale"
    second.mkdir(parents=True)
    (second / "campaign.yaml").write_text("title: Twin\nslug: vale2\nsystem: dnd5e-2014\nprivate: true\n", encoding="utf-8", newline="\n")
    (second / "twin.md").write_text("the twin\n", encoding="utf-8", newline="\n")
    r = client.post("/api/campaigns", json={"folder": str(second)}, headers=auth(t["dm"]))
    assert r.status_code == 200, r.text
    arc = B.backup(settings, tmp_path / "b")
    packs = tmp_path / "packs"
    B.restore(arc, tmp_path / "t", packs_to=packs)
    folders = sorted(f for (f,) in rows(tmp_path / "t" / "dmsuite.db", "select folder from campaign"))
    assert len(set(folders)) == len(folders)
    assert any((Path(f) / "twin.md").is_file() for f in folders)


def test_b4_a_failure_halfway_puts_everything_back(filled, settings, tmp_path, monkeypatch):
    target = tmp_path / "data2"
    target.mkdir()
    (target / "keep.txt").write_text("old data", encoding="utf-8", newline="\n")
    arc = B.backup(settings, tmp_path / "b")
    real = Path.rename

    def fail_on_stage(self, dst):
        if Path(dst) == target and self.name == "data":
            raise OSError(28, "No space left on device")
        return real(self, dst)
    monkeypatch.setattr(Path, "rename", fail_on_stage)
    with pytest.raises(B.BackupError, match="undone"):
        B.restore(arc, target, force=True, packs_to=tmp_path / "p")
    monkeypatch.setattr(Path, "rename", real)
    assert (target / "keep.txt").read_text(encoding="utf-8") == "old data"
    assert not (tmp_path / "p" / "vale").exists()
    assert not [p for p in tmp_path.iterdir() if ".before-restore-" in p.name]


def test_b6_links_are_listed_not_silently_dropped(filled, settings, tmp_path, campaigns_root):
    (campaigns_root / "vale" / "link.md").symlink_to(campaigns_root / "vale" / "book" / "inn.md")
    notes = []
    arc = B.backup(settings, tmp_path / "b", notes=notes)
    assert any("link.md" in n for n in notes)
    with tarfile.open(arc) as tar:
        assert any("link.md" in s for s in json.load(tar.extractfile("manifest.json"))["skipped"])


def test_b7_a_filesystem_without_locks_doesnt_stop_the_server(tmp_path, monkeypatch):
    import errno
    from dmsuite import osdep
    real = osdep.lock

    def nolock(f, exclusive=False):
        raise OSError(errno.ENOLCK, "no locks")
    monkeypatch.setattr(osdep, "lock", nolock)
    db = Database(tmp_path / "d" / "dmsuite.db")
    db.close()
    monkeypatch.setattr(osdep, "lock", real)


def test_b7_a_server_cant_start_mid_restore(filled, settings, tmp_path, monkeypatch):
    """While the restore swaps folders it holds the new folder's lock, so a server starting then is told."""
    arc = B.backup(settings, tmp_path / "b", packs=False)
    target = tmp_path / "t"
    seen = []
    import shutil
    real = shutil.rmtree

    def peek(path, *a, **k):                    # the empty old folder is cleared while the restore holds it
        if Path(path) != target:
            return real(path, *a, **k)
        try:
            Database(target / "dmsuite.db").close()
            seen.append("opened")
        except RuntimeError as e:
            seen.append(str(e))
        return real(path, *a, **k)
    monkeypatch.setattr(B.shutil, "rmtree", peek)
    target.mkdir()
    B.restore(arc, target)
    assert seen and all("restore is running" in s for s in seen), seen


def test_b8_a_restart_doesnt_take_an_extra_backup(settings, tmp_path):
    db = Database(settings.db_path)
    db.migrate()
    db.close()
    out = tmp_path / "daily"
    B.backup(settings, out)

    async def go():
        task = asyncio.get_running_loop().create_task(B.daily(settings, out, keep=5, every=60, first=0.05))
        await asyncio.sleep(0.6)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    asyncio.run(go())
    assert len(list(out.glob("dmsuite-backup-*.tar.gz"))) == 1


def test_b10_backups_inside_a_campaign_folder_are_refused(filled, settings, campaigns_root):
    with pytest.raises(B.BackupError, match="campaign folder"):
        B.backup(settings, campaigns_root / "vale" / "backups")


def test_b13_no_owner_names_in_the_archive(filled, settings, tmp_path):
    with tarfile.open(B.backup(settings, tmp_path / "b")) as tar:
        assert all(m.uname == "" and m.uid == 0 for m in tar.getmembers())


def test_b15_a_backup_during_writes_is_one_point_in_time(settings, tmp_path):
    db = Database(settings.db_path)
    db.migrate()
    from dmsuite.storage.models import KeyValue
    stop = threading.Event()

    def writer():
        n = 0
        while not stop.is_set():
            n += 1
            db.write_sync(lambda s, n=n: s.add(KeyValue(key=f"k{n:06d}", value="v")))
    th = threading.Thread(target=writer)
    th.start()
    time.sleep(0.1)
    arcs = [B.backup(settings, tmp_path / "b", packs=False) for _ in range(3)]
    stop.set()
    th.join()
    db.close()
    for i, arc in enumerate(arcs):
        B.restore(arc, tmp_path / f"r{i}")
        keys = sorted(int(k[1:]) for (k,) in rows(tmp_path / f"r{i}" / "dmsuite.db", "select key from kv where key like 'k%'"))
        assert keys == list(range(1, len(keys) + 1))                         # a prefix: no gaps


@pytest.mark.parametrize("folder", ["E:/campaigns/oraga", r"E:\campaigns\oraga", "/home/dm/campaigns/oraga"])
def test_a_backup_from_the_other_system_restores_with_packs_to(filled, settings, tmp_path, folder):
    """Moving from WSL to Windows: the backup names a folder this system hasn't got."""
    if Path(folder).is_absolute():
        pytest.skip("a folder of this system")
    db = sqlite3.connect(settings.db_path)
    cid, = db.execute("select id from campaign order by id").fetchone()
    arc = B.backup(settings, tmp_path / "b")
    # the archive as the other system would have written it: the same packs, its own folder in the database
    un = tmp_path / "un"
    with tarfile.open(arc) as tar:
        tar.extractall(un, filter="data")
    con = sqlite3.connect(un / "dmsuite.db")
    con.execute("update campaign set folder = ? where id = ?", (folder, cid))
    con.commit()
    con.close()
    man = json.loads((un / "manifest.json").read_text(encoding="utf-8"))
    man["files"]["dmsuite.db"] = hashlib.sha256((un / "dmsuite.db").read_bytes()).hexdigest()
    (un / "manifest.json").write_text(json.dumps(man), encoding="utf-8", newline="\n")
    arc2 = tmp_path / "other.tar.gz"
    with tarfile.open(arc2, "w:gz") as tar:
        for p in sorted(un.rglob("*")):
            if p.is_file():
                tar.add(p, p.relative_to(un).as_posix())
    with pytest.raises(B.BackupError, match="--packs-to"):
        B.restore(arc2, tmp_path / "t1")
    assert not (tmp_path / "t1").exists()
    B.restore(arc2, tmp_path / "t2", packs_to=tmp_path / "packs")
    (now,), = rows(tmp_path / "t2" / "dmsuite.db", f"select folder from campaign where id = {cid}")
    assert Path(now) == (tmp_path / "packs" / "oraga").resolve() and (Path(now) / "campaign.yaml").is_file()
