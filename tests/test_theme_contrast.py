"""Theme contrast + visual-design rules (04_M9 s10.3, task M9.5.7's
successor M9.6.1 - tests BEFORE implementation).

The s10.3 token table is the contract: every text/background pair is
computed with the WCAG relative-luminance ratio and must reach 4.5:1 for
body and small text, 3.0:1 for large text and fills with dark text.
The CSS selects only data-testid ids that the installed Streamlit 1.67.0
actually renders (re-derived from the static bundle here, never from
memory), stays in ONE string of at most 150 lines, and downloads no web
fonts (local-first, offline).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from buyerintel.ui.theme import (
    BODY_FONT,
    BODY_PAIRS,
    CARD_BORDER,
    CARD_RADIUS,
    CHIPS,
    COLORS,
    CSS,
    FILL_PAIRS,
    HEADING_FONT,
    PILLS,
    SPACING,
)

# ------------------------------------------------------------- helpers


def _luminance(hexc: str) -> float:
    def lin(channel: float) -> float:
        return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hexc[i : i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _ratio(fg: str, bg: str) -> float:
    a, b = _luminance(fg), _luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


# ------------------------------------------------------------ the tokens


def test_tokens_match_the_spec_table():
    """The exact values of the s10.3 table (plus its two named variants)."""
    assert COLORS == {
        "bg": "#FBF6EC",  # page background (warm cream)
        "surface": "#FFFFFF",  # cards and tables
        "ink": "#2B2A26",  # body text
        "muted": "#6B6558",  # secondary text
        "calendula": "#E8870F",  # primary accent (fills/buttons)
        "amber_deep": "#8A4B00",  # accent text and links
        "leaf": "#2F5D3A",  # success
        "sage": "#DCE8D5",  # soft fills for done states
        "danger": "#B3382C",  # failures, dead jobs
        "warn": "#C98A00",  # stuck, needs attention
        "warn_text": "#7A5200",  # warn's text variant (s10.3)
        "border": "#E7DFCF",  # card border (s10.3)
    }


# ------------------------------------------------------------ the contrast


def test_body_and_small_text_pairs_reach_45():
    """THE ACCEPTANCE: every text/background pair for body and small text
    is at least 4.5:1 (amber_deep is verified against bg AND surface, as
    the spec's table claims)."""
    for fg, bg in BODY_PAIRS:
        ratio = _ratio(COLORS[fg], COLORS[bg])
        assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.2f}"


def test_large_text_and_dark_fills_reach_30():
    """Large text (leaf headers) and fills with dark text (calendula and
    warn buttons/fills under ink) need at least 3.0:1."""
    for fg, bg in FILL_PAIRS:
        ratio = _ratio(COLORS[fg], COLORS[bg])
        assert ratio >= 3.0, f"{fg} on {bg}: {ratio:.2f}"


def test_component_color_pairs_all_meet_45():
    """Status pills and tier chips are small text - every (text, bg) pair
    they use must be 4.5:1 (color is never the only signal, and it must
    also never be an illegible signal)."""
    pairs = set()
    for text, bg in PILLS.values():
        pairs.add((text, bg))
    for text, bg in CHIPS.values():
        pairs.add((text, bg))
    assert len(pairs) >= 5  # the kinds are distinct
    for fg, bg in sorted(pairs):
        ratio = _ratio(COLORS[fg], COLORS[bg])
        assert ratio >= 4.5, f"{fg} on {bg}: {ratio:.2f}"


def test_white_text_on_filled_pills_reaches_45():
    """Filled variants (white on leaf / danger) are small text too."""
    for fill in ("leaf", "danger"):
        ratio = _ratio("#FFFFFF", COLORS[fill])
        assert ratio >= 4.5, f"white on {fill}: {ratio:.2f}"


# ---------------------------------------------------------------- the CSS


def test_css_is_one_string_within_150_lines():
    assert isinstance(CSS, str)
    assert len(CSS.splitlines()) <= 150


def test_css_uses_only_test_ids_the_installed_streamlit_renders():
    """Every data-testid the CSS selects must appear in the installed
    Streamlit's static bundle (the rendered page's ids - never copied
    from memory)."""
    static = (
        Path(__file__).parent.parent
        / ".venv"
        / "Lib"
        / "site-packages"
        / "streamlit"
        / "static"
        / "static"
        / "js"
    )
    bundle = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in static.glob("*.js"))
    used = set(re.findall(r'data-testid="([^"]+)"', CSS))
    assert used, "the CSS must style the app through real test ids"
    for test_id in used:
        assert re.search(r'[\'"`]' + re.escape(test_id) + r'[\'"`]', bundle), test_id


def test_css_uses_no_hashed_emotion_classes():
    assert "st-emotion" not in CSS and "css-" not in CSS


def test_no_web_fonts_downloaded():
    assert "url(" not in CSS and "@font-face" not in CSS


def test_typography_stacks():
    assert HEADING_FONT == "Georgia, 'Times New Roman', serif"
    assert BODY_FONT == "'Segoe UI', system-ui, -apple-system, sans-serif"


def test_spacing_scale_and_card_geometry():
    assert SPACING == (4, 8, 12, 16, 24, 32)
    assert CARD_RADIUS == 10
    assert CARD_BORDER == "#E7DFCF"


# ------------------------------------------------------- config.toml


def test_streamlit_config_theme_matches_the_tokens():
    path = Path(".streamlit/config.toml")
    assert path.exists()
    cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    theme = cfg.get("theme") or {}
    # keys verified against `uv run streamlit config show` (1.67.0)
    valid = {
        "base",
        "primaryColor",
        "backgroundColor",
        "secondaryBackgroundColor",
        "textColor",
        "borderColor",
        "font",
        "headingFont",
        "baseRadius",
        "linkColor",
        "showWidgetBorder",
        "showSidebarBorder",
    }
    assert set(theme) <= valid, set(theme) - valid
    assert theme["primaryColor"] == COLORS["calendula"]
    assert theme["backgroundColor"] == COLORS["bg"]
    assert theme["secondaryBackgroundColor"] == COLORS["surface"]
    assert theme["textColor"] == COLORS["ink"]
    assert theme["borderColor"] == COLORS["border"]


# ------------------------------------------------------ the pills data


def test_status_pill_covers_the_six_states_with_text_labels():
    """s10.3: status pill = text plus colour for active, dormant, failing,
    running, done, dead - every state has a text label, never color alone."""
    from buyerintel.ui.theme import STATUS_LABELS

    assert set(PILLS) == {"active", "dormant", "failing", "running", "done", "dead"}
    for kind, label in STATUS_LABELS.items():
        assert label.strip(), kind  # a text label per state
