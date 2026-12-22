"""Migrations run over a live table's data (review G1 of 6.7). Migration 0013 rebuilt `scene` with foreign keys
on, and SQLite's DROP TABLE then ran every ON DELETE of the tables that point at it: every token and explored
area went and the table lost its current scene. These tests build an older database full of rows, upgrade
it, and check every row and pointer survives with the same values."""
import json
import sqlite3

import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from dmsuite import osdep
from dmsuite.storage.db import MIGRATIONS, Database

WALLS = {"walls": [[[0, 0], [5, 0]], [[5, 0], [5, 4]]], "doors": [], "lights": [{"x": 2, "y": 2, "radius": 20}]}
DRAWINGS = [{"id": "d1", "points": [[1, 1], [2, 2]], "width": 0.1, "color": "#000000"}]
FOG = {"revealed": [[[0, 0], [3, 0], [3, 3], [0, 3]]]}
AREA = {"type": "Polygon", "coordinates": [[[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]]}


def cfg_for(db):
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db.path}")
    cfg.attributes["engine"] = db.engine
    return cfg


def fill_0012(conn):
    x = conn.exec_driver_sql
    x("INSERT INTO user (id, username, password_hash, is_admin, token_epoch, created) VALUES "
      "(1, 'dm', 'h', 0, 0, '2026-01-01'), (2, 'pl', 'h', 0, 0, '2026-01-01')")
    x("INSERT INTO campaign (id, slug, title, folder, created) VALUES (1, 'c', 'C', '/x', '2026-01-01')")
    x("INSERT INTO membership (id, user_id, campaign_id, role) VALUES (1, 1, 1, 'dm'), (2, 2, 1, 'player')")
    x("INSERT INTO scene (id, campaign_id, name, asset, width, height, grid, cols, rows, source, walls, drawings,"
      " fog, created, light, vision, templates, playlist) VALUES (7, 1, 'Cellar', 'abc', 700, 560, 70, 10, 8, '',"
      " ?, ?, ?, '2026-01-01', 'dim', 'dynamic', '[]', '[]')", (json.dumps(WALLS), json.dumps(DRAWINGS), json.dumps(FOG)))
    for i, (name, tx, ty) in enumerate([("Goblin", 3, 4), ("Wolf", 9, 7)], start=1):
        x("INSERT INTO token (id, campaign_id, scene_id, kind, name, x, y, size, layer, hidden, hp, hp_max, temp_hp,"
          " ac, conditions, controllers, color, vision, monster_state) VALUES (?, 1, 7, 'npc', ?, ?, ?, 1, 'token', 0,"
          " 5, 7, 0, 13, '[\"prone\"]', '[]', '#8a5a2b', '{}', '{}')", (i, name, tx, ty))
    x("INSERT INTO explored (scene_id, user_id, area) VALUES (7, 2, ?)", (json.dumps(AREA),))
    x("INSERT INTO table_state (campaign_id, scene_id, overrides, initiative, saves) VALUES (1, 7, ?, '{}', '[]')",
      (json.dumps({"2": 7}),))


def snapshot(path):
    c = sqlite3.connect(path)
    try:
        q = lambda s: [tuple(r) for r in c.execute(s)]
        return {
            "scene": q("SELECT id, campaign_id, name, grid, cols, rows, walls, drawings, fog, light, vision FROM scene"),
            "token": q("SELECT id, scene_id, name, x, y, hp, conditions FROM token ORDER BY id"),
            "explored": q("SELECT scene_id, user_id, area FROM explored"),
            "table_state": q("SELECT campaign_id, scene_id, overrides FROM table_state"),
            "membership": q("SELECT id, user_id, campaign_id, role FROM membership ORDER BY id"),
        }
    finally:
        c.close()


def test_upgrading_a_0012_table_keeps_every_scene_token_explored_area_and_pointer(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate("0012")
    with db.engine.begin() as conn:
        fill_0012(conn)
    before = snapshot(db.path)
    assert len(before["token"]) == 2 and before["table_state"][0][1] == 7
    db.migrate()
    after = snapshot(db.path)
    assert after == before
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
        assert conn.exec_driver_sql("SELECT offset_x, offset_y, show_grid FROM scene").one() == (0, 0, 1)
    db.close()


def test_a_fractional_grid_reads_back_after_the_upgrade(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate("0012")
    with db.engine.begin() as conn:
        fill_0012(conn)
    db.migrate()
    with db.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE scene SET grid = 33.25")
        assert conn.exec_driver_sql("SELECT grid FROM scene").scalar() == 33.25
    db.close()


def test_a_downgrade_that_rebuilds_scene_keeps_tokens_too(tmp_path):
    """0013's downgrade, and 0006/0007/0011's, drop a column of `scene`, which also rebuilds the table."""
    db = Database(tmp_path / "x.db")
    db.migrate("0012")
    with db.engine.begin() as conn:
        fill_0012(conn)
    db.migrate()
    command.downgrade(cfg_for(db), "0010")
    after = snapshot(db.path)
    assert len(after["token"]) == 2 and len(after["explored"]) == 1 and after["table_state"][0][1] == 7
    db.close()


def test_a_migration_that_would_break_a_foreign_key_is_rolled_back(tmp_path, monkeypatch):
    """With foreign keys off during a migration, `PRAGMA foreign_key_check` is the guard; a violation undoes the
    whole upgrade, schema included."""
    import pytest
    from dmsuite.storage import migrate_guard
    db = Database(tmp_path / "x.db")
    db.migrate("0012")
    with db.engine.begin() as conn:
        fill_0012(conn)
    monkeypatch.setattr(migrate_guard, "after_migrations",
                        lambda conn: (conn.exec_driver_sql("DELETE FROM scene"), migrate_guard.check(conn)))
    with pytest.raises(RuntimeError, match="foreign key"):
        db.migrate()
    monkeypatch.undo()
    assert snapshot(db.path)["token"] and sa.inspect(db.engine).get_columns("scene")[6]["name"] == "grid"
    with db.engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar() == "0012"
        assert "offset_x" not in [c["name"] for c in sa.inspect(conn).get_columns("scene")]
    db.close()


def test_an_upgrade_backs_the_database_up_first(tmp_path):
    db = Database(tmp_path / "x.db")
    db.migrate("0012")
    with db.engine.begin() as conn:
        fill_0012(conn)
    db.migrate()
    backups = sorted(tmp_path.glob("x.db.before-*"))
    assert [b.name for b in backups] == ["x.db.before-0014"]
    assert osdep.WINDOWS or oct(backups[0].stat().st_mode & 0o777) == "0o600"
    assert len(snapshot(backups[0])["token"]) == 2
    db.migrate()                                                      # nothing to upgrade: no second copy
    assert sorted(tmp_path.glob("x.db.before-*")) == backups
    fresh = Database(tmp_path / "new.db")
    fresh.migrate()                                                   # a new database has nothing to save
    assert not list(tmp_path.glob("new.db.before-*"))
    db.close(); fresh.close()


def test_0014_deletes_key_value_rows_of_campaigns_that_no_longer_exist(tmp_path):
    """T6.64: KeyValue rows under a campaign prefix whose campaign is gone are deleted; rows of live campaigns,
    of a campaign whose id only starts with a gone one's digits, and server-wide rows stay, values and all."""
    db = Database(tmp_path / "x.db")
    db.migrate("0013")
    keep = {"jwt_secret": "s", "timers:1": "[1]", "hp-undo:1:4": "[2]", "macros:1:2": "[3]", "timers:12": "[4]",
            "journal:12:1:2": "notes", "ip:1": "not a campaign key", "unknown:2": "x", "timers:²": "odd"}
    drop = {"timers:2": "[5]", "timer-apps:2": "{}", "hp-undo:2:7": "[6]", "clock-minutes:2": "90",
            "calendar:3": "c", "journal:3:1:2": "gone", "weather:2": "rain"}
    with db.engine.begin() as conn:
        x = conn.exec_driver_sql
        x("INSERT INTO user (id, username, password_hash, is_admin, token_epoch, created) VALUES "
          "(1, 'dm', 'h', 0, 0, '2026-01-01')")
        x("INSERT INTO campaign (id, slug, title, folder, created) VALUES (1, 'a', 'A', '/a', '2026-01-01'), "
          "(12, 'b', 'B', '/b', '2026-01-01')")
        for k, v in {**keep, **drop}.items():
            x("INSERT INTO kv (key, value) VALUES (?, ?)", (k, v))
    db.migrate()
    with db.engine.connect() as conn:
        assert dict(conn.exec_driver_sql("SELECT key, value FROM kv").fetchall()) == keep
    command.downgrade(cfg_for(db), "0013")                           # nothing to put back, and no error
    with db.engine.connect() as conn:
        assert dict(conn.exec_driver_sql("SELECT key, value FROM kv").fetchall()) == keep
    db.close()


def test_0014_knows_every_prefix_the_code_had_then():
    import importlib
    m = importlib.import_module("dmsuite.storage.migrations.versions.0014_campaign_keys")
    from dmsuite.storage.models import CAMPAIGN_KEYS
    assert set(m.PREFIXES) <= set(CAMPAIGN_KEYS)
