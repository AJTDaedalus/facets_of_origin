"""T5.10: codex entries for print (DECISIONS P5-D7)."""
import pytest

from tests.dmsuite.conftest import auth
from tests.dmsuite.test_codex import codex  # noqa: F401  (the fixture)


def printed(client, w, role="dm", **params):
    return client.get(f"/api/campaigns/{w['cid']}/codex-print", params=params, headers=auth(w["tokens"][role]))


def reveal(client, w, path, secret=None):
    url = f"/api/campaigns/{w['cid']}/codex/{path}/reveal"
    r = client.post(url, json={"secret": secret} if secret else {}, headers=auth(w["tokens"]["dm"]))
    assert r.status_code == 200, r.text


def test_gm_version_has_every_entry_and_marks_every_secret(client, codex):
    r = printed(client, codex, paths="inn,keeper", version="gm")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["version"] == "gm" and d["title"] == "The Vale"
    assert [e["path"] for e in d["entries"]] == ["inn", "keeper"]
    inn = d["entries"][0]["text"]
    assert "tunnel" in inn and "Secret (cellar)" in inn


def test_handout_holds_only_what_players_have_been_shown(client, codex):
    d = printed(client, codex, paths="inn,keeper", version="players").json()
    assert d["entries"] == [] and d["left_out"] == 2
    reveal(client, codex, "inn")
    d = printed(client, codex, paths="inn,keeper", version="players").json()
    assert [e["path"] for e in d["entries"]] == ["inn"] and d["left_out"] == 1
    assert "tunnel" not in d["entries"][0]["text"] and "Secret" not in d["entries"][0]["text"]
    reveal(client, codex, "inn", "cellar")
    d = printed(client, codex, paths="inn", version="players").json()
    assert "tunnel" in d["entries"][0]["text"] and "Secret" not in d["entries"][0]["text"]


def test_handout_links_resolve_only_to_shown_entries(client, codex):
    reveal(client, codex, "inn")
    d = printed(client, codex, paths="inn", version="players").json()
    assert [l["resolved"] for l in d["entries"][0]["links"]] == [None]       # the keeper isn't shown


def test_by_kind_in_title_order(client, codex):
    d = printed(client, codex, kind="npc", version="gm").json()
    assert [e["title"] for e in d["entries"]] == ["The Keeper"]


def test_a_player_gets_the_player_version_and_never_the_gm_one(client, codex):
    reveal(client, codex, "inn")
    assert printed(client, codex, "player", paths="inn", version="gm").status_code == 403
    d = printed(client, codex, "player", paths="inn,keeper").json()
    assert d["version"] == "players" and [e["path"] for e in d["entries"]] == ["inn"]
    assert "left_out" not in d                                              # players don't learn what's hidden
    assert "tunnel" not in str(d)


@pytest.mark.parametrize("params,code", [({}, 422), ({"paths": "inn", "kind": "npc"}, 422),
                                         ({"paths": "nowhere"}, 200), ({"paths": "inn", "version": "x"}, 422)])
def test_bad_requests(client, codex, params, code):
    assert printed(client, codex, **params).status_code == code


def test_outsiders_get_nothing(client, codex):
    assert printed(client, codex, "outsider", paths="inn").status_code == 403


def test_too_many_paths(client, codex):
    assert printed(client, codex, paths=",".join(["inn"] * 201)).status_code == 422


def test_print_pdf_saves_a_handout(client, codex, settings, tmp_path, app):
    """T5.10: the CLI's PDF of a handout holds the shown text and nothing secret."""
    pytest.importorskip("playwright")
    if not (settings.static_dir / "index.html").is_file():
        pytest.skip("the web pages aren't built")
    reveal(client, codex, "inn")
    app.state.db.close()
    from dmsuite.printing import print_pdf
    out = print_pdf(settings, codex["cid"], tmp_path / "handout.pdf", paths=["inn", "keeper"], version="players")
    data = out.read_bytes()
    assert data[:5] == b"%PDF-" and len(data) > 1000
    from pypdf import PdfReader
    text = "".join(p.extract_text() for p in PdfReader(str(out)).pages)
    assert "The Inn" in text and "A warm room" in text
    assert "tunnel" not in text and "The Keeper" not in text and "Kind. Lives" not in text


def test_print_pdf_refuses_bad_choices(settings, tmp_path):
    from dmsuite.printing import PrintError, print_pdf
    with pytest.raises(PrintError, match="paths or --kind"):
        print_pdf(settings, 1, tmp_path / "x.pdf")
    with pytest.raises(PrintError, match="gm or players"):
        print_pdf(settings, 1, tmp_path / "x.pdf", kind="npc", version="x")
