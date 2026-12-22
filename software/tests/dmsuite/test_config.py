"""T0.1: settings, health, and refusing private campaign folders inside the public repo."""
from pathlib import Path

import pytest
from pydantic import ValidationError

from dmsuite.server.config import REPO_ROOT, Settings


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_settings_read_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DMSUITE_PORT", "9123")
    monkeypatch.setenv("DMSUITE_DATA_DIR", str(tmp_path))
    s = Settings(_env_file=None)
    assert s.port == 9123 and s.data_dir == tmp_path


def test_campaign_root_inside_repo_is_refused(tmp_path):
    inside = REPO_ROOT / "software"
    with pytest.raises(ValidationError, match="inside the public repo"):
        Settings(data_dir=tmp_path, campaign_roots=[inside], _env_file=None)


def test_demo_root_is_the_one_allowed_inside_repo(tmp_path):
    from tests.dmsuite.conftest import DEMO_ROOT
    s = Settings(data_dir=tmp_path, campaign_roots=[DEMO_ROOT], _env_file=None)
    assert s.campaign_roots == [DEMO_ROOT.resolve()]


def test_symlink_into_repo_is_refused(tmp_path):
    link = tmp_path / "sneaky"
    link.symlink_to(REPO_ROOT / "docs")
    with pytest.raises(ValidationError, match="inside the public repo"):
        Settings(data_dir=tmp_path, campaign_roots=[link], _env_file=None)


def test_database_lives_in_data_dir(tmp_path):
    s = Settings(data_dir=tmp_path, _env_file=None)
    assert s.db_path == tmp_path / "dmsuite.db"


def test_the_other_apps_settings_in_the_same_env_file_are_left_alone(tmp_path, monkeypatch):
    """The Facets app keeps PORT and SECRET_KEY in the .env both apps read; PORT used to win over DMSUITE_PORT."""
    monkeypatch.chdir(tmp_path)
    for k in ("DMSUITE_PORT", "DMSUITE_DATA_DIR", "PORT"):
        monkeypatch.delenv(k, raising=False)
    (tmp_path / ".env").write_text("PORT=8010\nDATA_DIR=elsewhere\n", encoding="utf-8", newline="\n")
    s = Settings()
    assert s.port == 8100 and s.data_dir != Path("elsewhere")
    (tmp_path / ".env").write_text("PORT=8010\nDMSUITE_PORT=8123\n", encoding="utf-8", newline="\n")
    assert Settings().port == 8123
