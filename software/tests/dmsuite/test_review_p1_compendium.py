"""Regression tests for docs/REVIEW_dmsuite_p1_compendium.md (C1-C13)."""
import os
import threading

import yaml

from dmsuite.compendium.index import Compendium
from dmsuite.compendium.packs import PackStore, search_merged, write_entry
from tests.dmsuite.conftest import auth, being_read, bootstrap, make_campaign
from tests.dmsuite.test_packs import WRAITH


def pack_campaign(client, campaigns_root, entries, audience="all", slug="a"):
    dm = bootstrap(client) if client.get("/api/auth/status").json()["needs_bootstrap"] else None
    folder = make_campaign(campaigns_root, slug)
    (folder / "packs").mkdir()
    (folder / "packs" / "homebrew.yaml").write_text(yaml.safe_dump({"pack": "homebrew", "audience": audience,
                                                                     "entries": entries}), encoding="utf-8", newline="\n")
    return dm, folder


def test_c1_bad_fields_become_entry_errors_not_500s(client, campaigns_root):
    bad = [{"kind": "monster", "slug": "bad", "name": "Bad", "data": {"challenge_rating": "lots"}},
           {"kind": "spell", "slug": "odd", "name": "Odd", "data": {"school": "evocation", "level": "x"}}]
    dm, folder = pack_campaign(client, campaigns_root, [WRAITH] + bad)
    (folder / "packs" / "dated.yaml").write_text("pack: dated\nentries:\n  - {kind: rule, slug: d, name: D, data: {found: 2020-01-01}}\n", encoding="utf-8", newline="\n")
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    assert client.get(f"/api/campaigns/{cid}/compendium?q=goblin", headers=auth(dm)).status_code == 200
    packs = client.get(f"/api/campaigns/{cid}/packs", headers=auth(dm)).json()
    assert sum(p["entries"] for p in packs) == 1                     # only the wraith is readable
    assert sum(len(p["errors"]) for p in packs) == 3                 # bad CR, bad spell level, a YAML date
    r = client.put(f"/api/campaigns/{cid}/packs/homebrew/entries/monster/worse",
                   json={"name": "Worse", "data": {"challenge_rating": "1/0"}}, headers=auth(dm))
    assert r.status_code == 422


def test_c3_reload_is_atomic():
    srd = Compendium.from_srd()
    store = PackStore()
    import tempfile
    from pathlib import Path
    folder = Path(tempfile.mkdtemp())
    (folder / "packs").mkdir()
    goblin = {"kind": "monster", "slug": "goblin", "name": "Goblin", "data": {"challenge_rating": 1}}
    filler = [{"kind": "rule", "slug": f"r{i}", "name": f"Rule {i}", "data": {"desc": "x"}} for i in range(300)]
    pf = folder / "packs" / "p.yaml"
    pf.write_text(yaml.safe_dump({"pack": "p", "audience": "all", "entries": [goblin] + filler}), encoding="utf-8", newline="\n")
    store.ensure(1, folder)
    stop, wrong = False, []

    def churn():
        n = 0
        while not stop:
            n += 1
            os.utime(pf, ns=(n * 10**9, n * 10**9))
            store.ensure(1, folder)

    t = threading.Thread(target=churn)
    t.start()
    try:
        for _ in range(60):
            hits = search_merged(srd, store, 1, "goblin", kind="monster", gm=True)
            g = [h for h in hits if h["slug"] == "goblin"]
            if [h["source"] for h in g] != ["pack:p"]:
                wrong.append(g)
    finally:
        stop = True
        t.join()
    assert wrong == []


def test_c4_concurrent_writes_keep_every_entry(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    errors = []

    def put(i):
        r = client.put(f"/api/campaigns/{cid}/packs/homebrew/entries/monster/m{i}",
                       json={"name": f"M{i}", "data": {}}, headers=auth(t["dm"]))
        if r.status_code != 200:
            errors.append(r.status_code)
    threads = [threading.Thread(target=put, args=(i,)) for i in range(20)]
    [th.start() for th in threads]
    [th.join() for th in threads]
    saved = yaml.safe_load((campaigns_root / "vale" / "packs" / "homebrew.yaml").read_text(encoding="utf-8"))
    assert errors == [] and len(saved["entries"]) == 20


def test_c4_a_save_waits_for_someone_reading_the_pack(tmp_path):
    """Another request reads the pack file while one saves it. Windows refuses to replace a file that's open, so
    the save has to wait for the reader instead of losing the entry."""
    store = PackStore()
    write_entry(store, tmp_path, "homebrew", {"kind": "monster", "slug": "a", "name": "A", "data": {}}, "monster", "a")
    path = tmp_path / "packs" / "homebrew.yaml"
    with being_read(path):
        write_entry(store, tmp_path, "homebrew", {"kind": "monster", "slug": "b", "name": "B", "data": {}}, "monster", "b")
    saved = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert [e["slug"] for e in saved["entries"]] == ["a", "b"]
    assert [p.name for p in path.parent.iterdir()] == ["homebrew.yaml"]          # no temp file left behind


def test_c5_packs_are_gm_only_unless_marked_for_all(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    client.put(f"/api/campaigns/{cid}/packs/secret/entries/monster/final-boss",
               json={"name": "Final Boss", "data": {"challenge_rating": 12}}, headers=auth(t["dm"]))
    for role in ("player", "spectator"):
        assert client.get(f"/api/campaigns/{cid}/compendium?q=final boss", headers=auth(t[role])).json() == []
        assert client.get(f"/api/campaigns/{cid}/compendium/monster/final-boss", headers=auth(t[role])).status_code == 404
    assert client.get(f"/api/campaigns/{cid}/compendium?q=final boss", headers=auth(t["codm"])).json()[0]["slug"] == "final-boss"
    path = campaigns_root / "vale" / "packs" / "secret.yaml"
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert doc["audience"] == "gm"
    doc["audience"] = "all"
    path.write_text(yaml.safe_dump(doc), encoding="utf-8", newline="\n")
    os.utime(path, ns=(10**18, 10**18))
    assert client.get(f"/api/campaigns/{cid}/compendium?q=final boss", headers=auth(t["player"])).json()[0]["slug"] == "final-boss"


def test_c6_exact_srd_match_beats_partial_pack_match(client, campaigns_root):
    goblinish = {"kind": "monster", "slug": "goblin-king", "name": "Goblin King", "data": {"challenge_rating": 3}}
    dm, folder = pack_campaign(client, campaigns_root, [goblinish])
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    hits = client.get(f"/api/campaigns/{cid}/compendium?q=goblin&kind=monster", headers=auth(dm)).json()
    assert hits[0]["slug"] == "goblin"


def test_c7_shadowed_hits_dont_eat_the_limit(client, campaigns_root):
    overrides = [{"kind": "spell", "slug": s, "name": n, "data": {"level": 0}} for s, n in
                 (("acid-splash", "Acid Splash"), ("chill-touch", "Chill Touch"), ("dancing-lights", "Dancing Lights"))]
    dm, folder = pack_campaign(client, campaigns_root, overrides)
    cid = client.post("/api/campaigns", json={"folder": str(folder)}, headers=auth(dm)).json()["id"]
    hits = client.get(f"/api/campaigns/{cid}/compendium?kind=spell&limit=10", headers=auth(dm)).json()
    assert len(hits) == 10


def test_c8_hyphenated_exact_names_rank_first():
    assert Compendium.from_srd().search("half-orc")[0]["slug"] == "half-orc"


def test_c9_filters_ignore_case():
    hits = Compendium.from_srd().search("", kind="spell", school="Evocation", cls="Wizard", level=3, limit=50)
    assert "fireball" in {h["slug"] for h in hits}


def test_c10_broken_or_odd_files(world, client, campaigns_root):
    t, cid = world["tokens"], world["cid"]
    packs = campaigns_root / "vale" / "packs"
    packs.mkdir(exist_ok=True)
    (packs / "dir.yaml").mkdir()
    (packs / "broken.yaml").write_text("entries: [\n", encoding="utf-8", newline="\n")
    (packs / "listy.yaml").write_text("- precious\n- list\n", encoding="utf-8", newline="\n")
    assert client.get(f"/api/campaigns/{cid}/compendium?q=goblin", headers=auth(t["dm"])).status_code == 200
    for name in ("broken", "listy"):
        r = client.put(f"/api/campaigns/{cid}/packs/{name}/entries/monster/x", json={"name": "X", "data": {}},
                       headers=auth(t["dm"]))
        assert r.status_code == 409
    assert (packs / "listy.yaml").read_text(encoding="utf-8") == "- precious\n- list\n"


def test_c11_trailing_newlines_refused(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/packs/evil%0A/entries/monster/x%0A", json={"name": "X", "data": {}},
                   headers=auth(t["dm"]))
    assert r.status_code == 400


def test_c12_huge_entries_refused(world, client):
    t, cid = world["tokens"], world["cid"]
    r = client.put(f"/api/campaigns/{cid}/packs/homebrew/entries/monster/big",
                   json={"name": "Big", "data": {"desc": "x" * 200_000}}, headers=auth(t["dm"]))
    assert r.status_code in (413, 422)
