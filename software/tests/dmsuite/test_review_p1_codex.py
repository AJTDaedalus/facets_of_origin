"""Regression tests for docs/REVIEW_dmsuite_p1_codex.md (X1-X14)."""
import os
import time

import pytest

from dmsuite.codex.book import Book, parse_entry
from tests.dmsuite.conftest import auth


def player_text(body: str) -> str:
    return parse_entry("x", body).render(set(), gm=False)


@pytest.mark.parametrize("body", [
    "# T\nopen\n:::secret\nLEAK\n",                                  # unclosed
    ":::secret id=a b\nLEAK\n:::\n", ":::secret id=\nLEAK\n:::\n", ":::Secret\nLEAK\n:::\n",
    "::: secret\nLEAK\n:::\n", ":::secret class=x\nLEAK\n:::\n",
    "  :::secret\nLEAK\n  :::\n", "> :::secret\n> LEAK\n> :::\n", "- :::secret\n  LEAK\n  :::\n",
    ":::secret id=a-é\nLEAK\n:::\n", ":::secret id=" + "a" * 60 + "\nLEAK\n:::\n",
    ":::secret\nLEAK\n  :::x\n", ":::secret\nLEAK\n::::\n",
    "# T\n:::secret id=a\nouter\n:::secret id=b\ninner\n:::\nLEAK\n:::\nafter\n",     # nested
    ":::secret\nex:\n```\n:::\n```\nLEAK\n:::\n",                                     # closer inside a code fence
    "```\n:::secret\n```\nLEAK\n:::\n",                                               # opener inside a fence: still hidden
    "# T\r\n:::secret\r\nLEAK\r\n:::\r\n",                                            # CRLF
])
def test_x1_x2_secrets_fail_closed(body):
    assert "LEAK" not in player_text(body)


def test_x1_text_after_a_closed_secret_still_shows():
    t = player_text("# T\nbefore\n:::secret id=a\nhidden\n:::\nafter\n")
    assert "before" in t and "after" in t and "hidden" not in t


def test_x1_odd_openers_are_reported():
    e = parse_entry("x", "# T\n:::secret\nnever closed\n")
    assert any("closed" in p for p in e.errors)


def test_x2_nested_blocks_reveal_together():
    e = parse_entry("x", "# T\n:::secret id=a\nouter\n:::secret id=b\ninner\n:::\nOUTER2\n:::\nafter\n")
    assert [s.id for s in e.secrets] == ["a"]
    assert "OUTER2" in e.render({"a"}, gm=False) and "inner" in e.render({"a"}, gm=False)


def test_x4_bom_before_front_matter():
    e = parse_entry("x", "﻿---\nkind: npc\nplan: LEAK\n---\n# Mira\n")
    assert e.kind == "npc" and "LEAK" not in e.render(set(), gm=False)


def test_x5_title_never_comes_from_a_secret():
    e = parse_entry("people/x", ":::secret\n# LEAK Title\n:::\nplain text\n")
    assert e.title == "x"


def test_duplicate_secret_ids_are_made_unique():
    e = parse_entry("x", ":::secret id=a\none\n:::\n:::secret id=a\ntwo\n:::\n")
    assert [s.id for s in e.secrets] == ["a", "a-2"]
    assert "two" not in e.render({"a"}, gm=False)


def test_x3_secret_of_a_hidden_entry_cant_be_revealed(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "inn.md").write_text("# The Inn\n:::secret id=c\nx\n:::\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n", encoding="utf-8", newline="\n")
    r = client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={"secret": "c"}, headers=auth(t["dm"]))
    assert r.status_code == 409
    assert all(e["type"] != "codex.revealed" for e in client.get(f"/api/campaigns/{cid}/events", headers=auth(t["player"])).json())


def test_x6_refresh_is_throttled(tmp_path):
    for i in range(50):
        (tmp_path / f"e{i}.md").write_text(f"# E{i}\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path, min_interval=10.0)
    assert b.refresh() is True
    (tmp_path / "new.md").write_text("# New\n", encoding="utf-8", newline="\n")
    assert b.refresh() is False                       # inside the interval: no rescan
    assert b.refresh(force=True) is True and "new" in b.entries


def test_x7_hidden_folders_dont_win_name_resolution(tmp_path):
    (tmp_path / ".trash").mkdir()
    (tmp_path / ".trash" / "mira.md").write_text("# Mira\nold\n", encoding="utf-8", newline="\n")
    (tmp_path / "people").mkdir()
    (tmp_path / "people" / "mira.md").write_text("# Mira\nnew\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path)
    b.refresh()
    assert b.resolve("mira") == "people/mira" and ".trash/mira" not in b.entries


def test_x8_search_and_status_routes_dont_shadow_entries(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "search.md").write_text("# Search Party\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n", encoding="utf-8", newline="\n")
    assert client.get(f"/api/campaigns/{cid}/codex/search", headers=auth(t["dm"])).json()["title"] == "Search Party"
    assert client.get(f"/api/campaigns/{cid}/codex-search?q=party", headers=auth(t["dm"])).json()[0]["path"] == "search"
    assert client.get(f"/api/campaigns/{cid}/codex-status", headers=auth(t["dm"])).status_code == 200


def test_x10_a_vanished_entry_loses_its_reveal(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    folder = campaigns_root / "vale"
    (folder / "book").mkdir()
    (folder / "book" / "inn.md").write_text("# The Inn\n", encoding="utf-8", newline="\n")
    (folder / "campaign.yaml").write_text("title: The Vale\nslug: vale\nsystem: dnd5e-2014\nprivate: true\nbook: book\n", encoding="utf-8", newline="\n")
    client.post(f"/api/campaigns/{cid}/codex/inn/reveal", json={}, headers=auth(t["dm"]))
    (folder / "book" / "inn.md").unlink()
    st = client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"])).json()
    assert "inn" in st["cleared_reveals"]
    (folder / "book" / "inn.md").write_text("# A Different Inn\nsecret plans\n", encoding="utf-8", newline="\n")
    client.get(f"/api/campaigns/{cid}/codex-status?refresh=1", headers=auth(t["dm"]))
    assert client.get(f"/api/campaigns/{cid}/codex", headers=auth(t["player"])).json() == []


def test_x11_same_size_edit_with_kept_mtime_is_seen(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("# A\nAAAA\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path, min_interval=0)
    b.refresh()
    st = p.stat()
    tmp = tmp_path / "a.tmp"
    tmp.write_text("# A\nBBBB\n", encoding="utf-8", newline="\n")
    os.utime(tmp, ns=(st.st_atime_ns, st.st_mtime_ns))
    os.replace(tmp, p)
    assert b.refresh() is True and "BBBB" in b.entries["a"].body


def test_x12_truncation_is_reported(tmp_path, monkeypatch):
    import dmsuite.codex.book as B
    monkeypatch.setattr(B, "MAX_FILES", 3)
    for i in range(5):
        (tmp_path / f"e{i}.md").write_text(f"# E{i}\n", encoding="utf-8", newline="\n")
    b = Book(tmp_path)
    b.refresh()
    assert len(b.entries) == 3 and any("only the first 3" in p for p in b.problems)


def test_x14_symlinked_files_outside_the_book_are_skipped(tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("# Outside\nprivate\n", encoding="utf-8", newline="\n")
    root = tmp_path / "book"
    root.mkdir()
    (root / "link.md").symlink_to(outside)
    (root / "real.md").write_text("# Real\n", encoding="utf-8", newline="\n")
    b = Book(root)
    b.refresh()
    assert set(b.entries) == {"real"}
