"""T0.4: campaigns from folders, invites by role, and role checks on every route."""
import pytest

from tests.dmsuite.conftest import DEMO_ROOT, auth, bootstrap, make_campaign, register


def test_create_from_folder(client, campaigns_root):
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "vale", title="The Vale")
    r = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm))
    assert r.status_code == 200
    mine = client.get("/api/campaigns", headers=auth(dm)).json()
    assert [(c["title"], c["role"]) for c in mine] == [("The Vale", "dm")]


def test_folder_outside_the_roots_is_refused(client, tmp_path):
    dm = bootstrap(client)
    stray = tmp_path / "stray"
    stray.mkdir()
    (stray / "campaign.yaml").write_text("title: X\nslug: stray\nprivate: true\n", encoding="utf-8", newline="\n")
    r = client.post("/api/campaigns", json={"folder": str(stray)}, headers=auth(dm))
    assert r.status_code == 400 and "not under" in r.json()["detail"]


def test_folder_without_campaign_yaml(client, campaigns_root):
    dm = bootstrap(client)
    (campaigns_root / "empty").mkdir()
    r = client.post("/api/campaigns", json={"folder": str(campaigns_root / "empty")}, headers=auth(dm))
    assert r.status_code == 400 and "campaign.yaml" in r.json()["detail"]


def test_private_campaign_inside_repo_is_refused(client):
    """A pack marked private can't be loaded from inside the public repo, even under the demo root."""
    dm = bootstrap(client)
    sneaky = DEMO_ROOT / "_private_test_pack"
    sneaky.mkdir()
    try:
        (sneaky / "campaign.yaml").write_text("title: X\nslug: sneaky\nprivate: true\n", encoding="utf-8", newline="\n")
        r = client.post("/api/campaigns", json={"folder": str(sneaky)}, headers=auth(dm))
        assert r.status_code == 400 and "private" in r.json()["detail"]
    finally:
        (sneaky / "campaign.yaml").unlink()
        sneaky.rmdir()


def test_same_folder_twice(client, campaigns_root):
    dm = bootstrap(client)
    folder = make_campaign(campaigns_root, "vale")
    client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm))
    assert client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).status_code == 409


def test_available_folders_lists_unregistered(client, campaigns_root):
    dm = bootstrap(client)
    make_campaign(campaigns_root, "a")
    b = make_campaign(campaigns_root, "b")
    client.post("/api/campaigns", json={"folder": str(b)}, headers=auth(dm))
    slugs = {f["slug"] for f in client.get("/api/campaigns/available", headers=auth(dm)).json()}
    assert "a" in slugs and "b" not in slugs


def test_invite_roles(world, client):
    t = world["tokens"]
    cid = world["cid"]
    members = client.get(f"/api/campaigns/{cid}", headers=auth(t["player"])).json()["members"]
    assert sorted(m["role"] for m in members) == ["codm", "dm", "player", "spectator"]


def test_existing_user_accepts_invite(world, client):
    t = world["tokens"]
    code = client.post(f"/api/campaigns/{world['cid']}/invites", json={"role": "player"}, headers=auth(t["dm"])).json()["code"]
    assert client.post(f"/api/invites/{code}/accept", headers=auth(t["outsider"])).status_code == 200
    assert client.get(f"/api/campaigns/{world['cid']}", headers=auth(t["outsider"])).status_code == 200


def test_codm_cannot_invite_codm_or_dm(world, client):
    t = world["tokens"]
    r = client.post(f"/api/campaigns/{world['cid']}/invites", json={"role": "codm"}, headers=auth(t["codm"]))
    assert r.status_code == 403
    r = client.post(f"/api/campaigns/{world['cid']}/invites", json={"role": "dm"}, headers=auth(t["codm"]))
    assert r.status_code == 422                        # no one can invite a DM
    assert client.post(f"/api/campaigns/{world['cid']}/invites", json={"role": "dm"}, headers=auth(t["dm"])).status_code == 422


def test_dm_changes_and_removes_members(world, client):
    t = world["tokens"]
    cid = world["cid"]
    members = {m["username"]: m["user_id"] for m in client.get(f"/api/campaigns/{cid}", headers=auth(t["dm"])).json()["members"]}
    pid = members["player_user"]
    assert client.patch(f"/api/campaigns/{cid}/members/{pid}", json={"role": "spectator"}, headers=auth(t["dm"])).status_code == 200
    assert client.delete(f"/api/campaigns/{cid}/members/{pid}", headers=auth(t["dm"])).status_code == 200
    assert client.get(f"/api/campaigns/{cid}", headers=auth(t["player"])).status_code == 403


def test_dm_cannot_demote_or_remove_self(world, client):
    t = world["tokens"]
    cid = world["cid"]
    me = client.get("/api/me", headers=auth(t["dm"])).json()["id"]
    assert client.patch(f"/api/campaigns/{cid}/members/{me}", json={"role": "player"}, headers=auth(t["dm"])).status_code == 400
    assert client.delete(f"/api/campaigns/{cid}/members/{me}", headers=auth(t["dm"])).status_code == 400


def test_member_can_leave(world, client):
    t = world["tokens"]
    cid = world["cid"]
    me = client.get("/api/me", headers=auth(t["spectator"])).json()["id"]
    assert client.delete(f"/api/campaigns/{cid}/members/{me}", headers=auth(t["spectator"])).status_code == 200


# --- every route against every role -------------------------------------------------------------
ROLES = ["dm", "codm", "player", "spectator", "outsider", "anonymous"]

ROUTES = [
    # (method, path template, json, roles allowed)
    ("GET", "/api/campaigns/{cid}", None, {"dm", "codm", "player", "spectator"}),
    ("GET", "/api/campaigns/{cid}/events", None, {"dm", "codm", "player", "spectator"}),
    ("POST", "/api/campaigns/{cid}/invites", {"role": "player"}, {"dm", "codm"}),
    ("POST", "/api/campaigns/{cid}/invites", {"role": "codm"}, {"dm"}),
    ("PATCH", "/api/campaigns/{cid}/members/{pid}", {"role": "player"}, {"dm"}),
    ("GET", "/api/campaigns/available", None, {"dm"}),          # the admin is the bootstrap DM here
    ("GET", "/api/campaigns", None, {"dm", "codm", "player", "spectator", "outsider"}),
    ("GET", "/api/me", None, {"dm", "codm", "player", "spectator", "outsider"}),
    ("GET", "/api/campaigns/{cid}/table", None, {"dm", "codm", "player", "spectator"}),
    ("GET", "/api/campaigns/{cid}/scenes", None, {"dm", "codm"}),
    ("GET", "/api/campaigns/{cid}/map-library", None, {"dm", "codm"}),
    ("POST", "/api/campaigns/{cid}/table/activate", {"scene": None}, {"dm", "codm"}),
]


@pytest.mark.parametrize("method,path,body,allowed", ROUTES, ids=[f"{m} {p} {b}" for m, p, b, _ in ROUTES])
@pytest.mark.parametrize("role", ROLES)
def test_role_matrix(world, client, method, path, body, allowed, role):
    t = world["tokens"]
    members = {m["username"]: m["user_id"] for m in
               client.get(f"/api/campaigns/{world['cid']}", headers=auth(t["dm"])).json()["members"]}
    url = path.format(cid=world["cid"], pid=members["player_user"])
    headers = auth(t[role]) if role != "anonymous" else {}
    r = client.request(method, url, json=body, headers=headers)
    if role in allowed:
        assert r.status_code < 400, (role, r.status_code, r.text)
    else:
        assert r.status_code in (401, 403), (role, r.status_code, r.text)
