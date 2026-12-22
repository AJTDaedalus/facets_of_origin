"""T6.8 (DECISIONS P6-D7): the palette in app.css meets WCAG AA.

The colours are read from the `--name: #hex` variables in the web app's global stylesheet, so a change to
the palette that drops a pair below 4.5:1 (text) or 3:1 (control borders and the focus ring) fails here.
"""
import re
from pathlib import Path

import pytest

APP_CSS = Path(__file__).resolve().parents[2] / "dmsuite" / "web" / "src" / "app.css"


def tokens() -> dict[str, str]:
    css = APP_CSS.read_text(encoding="utf-8")
    return {m.group(1): m.group(2).lower() for m in re.finditer(r"--([a-z0-9-]+)\s*:\s*(#[0-9a-fA-F]{6})\b", css)}


def luminance(hex_: str) -> float:
    def chan(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * chan(r) + 0.7152 * chan(g) + 0.0722 * chan(b)


def ratio(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


DARK = ("ink", "surface", "raised")
# text and the background it's read on: 4.5:1
TEXT = ([("text", bg) for bg in DARK] + [("muted", bg) for bg in DARK]
        + [("brass", bg) for bg in DARK] + [("blood", bg) for bg in DARK] + [("verdigris", bg) for bg in DARK]
        + [("arcane", bg) for bg in DARK]
        + [("on-brass", "brass"), ("parch-ink", "parchment"), ("rubric", "parchment"), ("parch-muted", "parchment")]
        + [("on-brass", "blood")]                                            # a confirm's filled danger button
        + [("parchment", "surface")])                                        # a token's condition badges (T6.39)
# a control's edge and the focus ring against what's around them: 3:1
EDGE = [("control", bg) for bg in DARK] + [("focus", bg) for bg in DARK] + [("brass", bg) for bg in DARK]


def test_the_palette_is_in_app_css():
    have = tokens()
    names = {n for pair in TEXT + EDGE for n in pair}
    missing = sorted(names - have.keys())
    assert not missing, f"app.css has no hex value for: {missing}"


@pytest.mark.parametrize("fg,bg", TEXT, ids=[f"{f}-on-{b}" for f, b in TEXT])
def test_text_pairs_reach_4_5(fg, bg):
    t = tokens()
    assert fg in t and bg in t, f"--{fg} or --{bg} is missing from app.css"
    assert ratio(t[fg], t[bg]) >= 4.5, f"--{fg} {t[fg]} on --{bg} {t[bg]} is {ratio(t[fg], t[bg]):.2f}:1"


@pytest.mark.parametrize("fg,bg", EDGE, ids=[f"{f}-on-{b}" for f, b in EDGE])
def test_control_edges_and_focus_reach_3(fg, bg):
    t = tokens()
    assert fg in t and bg in t, f"--{fg} or --{bg} is missing from app.css"
    assert ratio(t[fg], t[bg]) >= 3.0, f"--{fg} {t[fg]} on --{bg} {t[bg]} is {ratio(t[fg], t[bg]):.2f}:1"


def test_the_ratio_matches_known_values():
    assert ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert ratio("#ffffff", "#ffffff") == pytest.approx(1.0)
    assert ratio("#767676", "#ffffff") == pytest.approx(4.54, abs=0.01)


def test_hairline_is_only_decoration():
    """The decorative hairline is allowed to be faint, but nothing that marks a control may use it: the old
    --line (1.3:1) on input and button borders was the audit's finding #8."""
    css = APP_CSS.read_text(encoding="utf-8")
    for rule in re.findall(r"(input[^{]*|select[^{]*|textarea[^{]*|\.btn[^{]*)\{([^}]*)\}", css):
        assert "--hairline" not in rule[1], rule


WEB_SRC = APP_CSS.parent
# print sets plain white paper on purpose; nothing else colours text or fills with a literal
LITERAL_OK = {"pages/PrintPage.svelte"}


def styles(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    return text if path.suffix == ".css" else "\n".join(re.findall(r"<style[^>]*>(.*?)</style>", text, re.S))


def test_review_l8_styles_use_the_palette_not_literals():
    """A colour written as a literal in a component's style can't be checked against the palette (review L8):
    text, background and border colours go through the variables."""
    bad = []
    for p in sorted(WEB_SRC.rglob("*.svelte")) + [APP_CSS]:
        rel = p.relative_to(WEB_SRC).as_posix()
        if rel in LITERAL_OK:
            continue
        css = styles(p)
        if p == APP_CSS:
            css = re.sub(r"--[a-z0-9-]+\s*:\s*#[0-9a-fA-F]{3,8}", "", css)          # the palette itself
        for m in re.finditer(r"(?<![-\w])(color|background(?:-color)?|border(?:-[a-z]+)?)\s*:[^;{}]*#[0-9a-fA-F]{3,8}", css):
            bad.append(f"{rel}: {m.group(0).strip()}")
    assert bad == []
