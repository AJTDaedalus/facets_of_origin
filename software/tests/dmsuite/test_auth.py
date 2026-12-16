"""T0.3: accounts. First user by one-time bootstrap, everyone else by invite; hashed passwords;
a persistent signing secret; logout ends every session; logins are rate limited."""
import time

import pytest
from fastapi.testclient import TestClient

from dmsuite.server.config import Settings
from dmsuite.server.main import create_app
from tests.dmsuite.conftest import auth, bootstrap, make_campaign, register


def test_status_reports_bootstrap_needed_then_not(client):
    assert client.get("/api/auth/status").json()["needs_bootstrap"] is True
    bootstrap(client)
    assert client.get("/api/auth/status").json()["needs_bootstrap"] is False


def test_bootstrap_only_once(client):
    bootstrap(client)
    r = client.post("/api/auth/bootstrap", json={"username": "second", "password": "whatever123"})
    assert r.status_code == 403


def test_bootstrap_user_is_admin(client):
    me = client.get("/api/me", headers=auth(bootstrap(client))).json()
    assert me["username"] == "dungeonmaster" and me["is_admin"] is True


def test_login_and_wrong_password(client):
    bootstrap(client)
    assert client.post("/api/auth/login", json={"username": "dungeonmaster", "password": "correct horse"}).status_code == 200
    assert client.post("/api/auth/login", json={"username": "dungeonmaster", "password": "nope"}).status_code == 401
    assert client.post("/api/auth/login", json={"username": "ghost", "password": "nope"}).status_code == 401


def test_password_is_hashed(client, app):
    bootstrap(client)
    from dmsuite.storage.models import User
    with app.state.db.session() as s:
        u = s.query(User).one()
    assert "correct horse" not in u.password_hash and u.password_hash.startswith("$2")


@pytest.mark.parametrize("payload", [{"username": "ab", "password": "longenough"},
                                     {"username": "bad name!", "password": "longenough"},
                                     {"username": "fine_name", "password": "short"}])
def test_bad_credentials_refused(client, payload):
    assert client.post("/api/auth/bootstrap", json=payload).status_code == 422


def test_no_token_or_bad_token(client):
    bootstrap(client)
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers=auth("not-a-jwt")).status_code == 401


def test_expired_token(settings, client):
    from dmsuite.server.auth import make_token
    bootstrap(client)
    token = make_token(client.app, user_id=1, epoch=0, hours=-1)
    assert client.get("/api/me", headers=auth(token)).status_code == 401


def test_logout_ends_every_session(client):
    t1 = bootstrap(client)
    t2 = client.post("/api/auth/login", json={"username": "dungeonmaster", "password": "correct horse"}).json()["token"]
    assert client.post("/api/auth/logout", headers=auth(t1)).status_code == 200
    assert client.get("/api/me", headers=auth(t1)).status_code == 401
    assert client.get("/api/me", headers=auth(t2)).status_code == 401


def test_token_survives_restart(settings):
    with TestClient(create_app(settings)) as c1:
        token = bootstrap(c1)
    with TestClient(create_app(settings)) as c2:
        assert c2.get("/api/me", headers=auth(token)).status_code == 200


def test_register_needs_a_valid_unused_invite(client, campaigns_root):
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "c1")
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(dm)).json()["code"]
    register(client, code, "alice")
    r = client.post("/api/auth/register", json={"invite": code, "username": "bob", "password": "hunter2hunter2"})
    assert r.status_code == 400 and "used" in r.json()["detail"]
    r = client.post("/api/auth/register", json={"invite": "nonsense", "username": "carol", "password": "hunter2hunter2"})
    assert r.status_code == 400


def test_duplicate_username(client, campaigns_root):
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "c1")
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(dm)).json()["code"]
    r = client.post("/api/auth/register", json={"invite": code, "username": "dungeonmaster", "password": "hunter2hunter2"})
    assert r.status_code == 409


def test_expired_invite(client, app, campaigns_root):
    from datetime import datetime, timedelta, timezone
    from dmsuite.storage.models import Invite
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "c1")
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    code = client.post(f"/api/campaigns/{cid}/invites", json={"role": "player"}, headers=auth(dm)).json()["code"]

    def age(s):
        s.get(Invite, code).expires = datetime.now(timezone.utc) - timedelta(minutes=1)
    app.state.db.write_sync(age)
    r = client.post("/api/auth/register", json={"invite": code, "username": "late", "password": "hunter2hunter2"})
    assert r.status_code == 400 and "expired" in r.json()["detail"]


def test_login_is_rate_limited(tmp_path):
    s = Settings(data_dir=tmp_path, login_rate_limit="3/minute", _env_file=None)
    with TestClient(create_app(s)) as c:
        bootstrap(c)
        codes = [c.post("/api/auth/login", json={"username": "dungeonmaster", "password": "x"}).status_code
                 for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]
