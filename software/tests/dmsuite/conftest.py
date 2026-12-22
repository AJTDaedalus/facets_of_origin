"""Shared fixtures for the DM suite: a fresh app on a temporary database and campaign root."""
import contextlib
import os
import threading
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dmsuite.server.config import Settings
from dmsuite.server.main import create_app

DEMO_ROOT = Path(__file__).resolve().parents[2] / "dmsuite" / "demo_campaigns"

# Windows has no owner, group and other permissions: a folder there takes its privacy from the one it's in
unix_modes = pytest.mark.skipif(os.name == "nt", reason="Unix file permissions")


@pytest.fixture(autouse=True)
def _links(monkeypatch, tmp_path):
    """Making a link on Windows needs Developer Mode; a test that makes one is skipped, and says so, without it.
    `tmp_path` comes first, because pytest makes a link of its own there and copes when it can't."""
    if os.name != "nt":
        return
    real = os.symlink

    def symlink(*a, **k):
        try:
            real(*a, **k)
        except OSError as e:
            if e.winerror == 1314:
                pytest.skip("links need Windows Developer Mode")
            raise
    monkeypatch.setattr(os, "symlink", symlink)


@pytest.fixture
def campaigns_root(tmp_path):
    root = tmp_path / "campaigns"
    root.mkdir()
    return root


@pytest.fixture
def settings(tmp_path, campaigns_root):
    return Settings(data_dir=tmp_path / "data", campaign_roots=[campaigns_root, DEMO_ROOT],
                    login_rate_limit="1000/minute", bcrypt_rounds=4, _env_file=None)


@pytest.fixture
def app(settings):
    return create_app(settings)


@pytest.fixture
def client(app):
    with TestClient(app) as c:
        yield c


def make_campaign(root: Path, slug: str, private: bool = True, title: str = "Test") -> Path:
    folder = root / slug
    folder.mkdir()
    (folder / "campaign.yaml").write_text(f"title: {title}\nslug: {slug}\nsystem: dnd5e-2014\nprivate: {str(private).lower()}\n", encoding="utf-8", newline="\n")
    return folder


def bootstrap(client, username="dungeonmaster", password="correct horse"):
    r = client.post("/api/auth/bootstrap", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def register(client, code, username, password="hunter2hunter2"):
    r = client.post("/api/auth/register", json={"invite": code, "username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture
def world(client, campaigns_root):
    """A DM with one campaign, and one member of each other role."""
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "vale", private=True, title="The Vale")
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    tokens = {"dm": dm}
    for role in ("codm", "player", "spectator"):
        code = client.post(f"/api/campaigns/{cid}/invites", json={"role": role}, headers=auth(dm)).json()["code"]
        tokens[role] = register(client, code, f"{role}_user")
    out_code = None
    stranger_dm = None
    folder2 = make_campaign(campaigns_root, "other", private=True)
    cid2 = client.post("/api/campaigns", json={"folder": str(folder2)}, headers=auth(dm)).json()["id"]
    code = client.post(f"/api/campaigns/{cid2}/invites", json={"role": "player"}, headers=auth(dm)).json()["code"]
    tokens["outsider"] = register(client, code, "outsider")
    return {"cid": cid, "tokens": tokens}


@contextlib.contextmanager
def being_read(path, seconds=0.2):
    """Hold `path` open for a moment, as another request does while it reads the file. Windows refuses to replace
    an open file, so a save has to wait for the reader."""
    reader = open(path, encoding="utf-8")
    done = threading.Timer(seconds, reader.close)
    done.start()
    try:
        yield
    finally:
        done.join()
