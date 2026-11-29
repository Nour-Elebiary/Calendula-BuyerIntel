"""Theme: color tokens, the CSS string, and the typography/spacing scale
(04_M9 s10.3, task M9.6.1).

A calm, botanical, professional look matching the Calendula brand. The
tokens are the s10.3 table exactly; the accent color (`calendula`) is
NEVER used as small text on white (contrast too low) - `amber_deep` and
the other dark tokens carry text. All custom CSS lives in ONE string
(at most 150 lines) selecting only `data-testid` ids the installed
Streamlit 1.67.0 actually renders (verified against the static bundle -
never copied from memory). No web fonts are downloaded: the tool is
local-first and must work offline.
"""

from __future__ import annotations

# ------------------------------------------------------------- tokens
COLORS: dict[str, str] = {
    "bg": "#FBF6EC",  # page background (warm cream)
    "surface": "#FFFFFF",  # cards and tables
    "ink": "#2B2A26",  # body text
    "muted": "#6B6558",  # secondary text
    "calendula": "#E8870F",  # primary accent: fills, buttons, active gate
    "amber_deep": "#8A4B00",  # accent text and links
    "leaf": "#2F5D3A",  # success, headers of the enrichment half
    "sage": "#DCE8D5",  # soft fills for done states
    "danger": "#B3382C",  # failures, dead jobs
    "warn": "#C98A00",  # stuck, needs attention (fill)
    "warn_text": "#7A5200",  # warn's text variant (s10.3)
    "border": "#E7DFCF",  # card border
}

# typography (no web fonts - system stacks only)
HEADING_FONT = "Georgia, 'Times New Roman', serif"
BODY_FONT = "'Segoe UI', system-ui, -apple-system, sans-serif"

# spacing scale (px, s10.3)
SPACING: tuple[int, ...] = (4, 8, 12, 16, 24, 32)

# card geometry (s10.3: radius 10px, 1px border, no heavy shadows)
CARD_RADIUS = 10
CARD_BORDER = "#E7DFCF"

# ------------------------------------------- text/background pair tables
# every pair the test_theme_contrast.py acceptance computes; body and
# small text pairs need 4.5:1
BODY_PAIRS: list[tuple[str, str]] = [
    ("ink", "bg"),
    ("ink", "surface"),
    ("muted", "bg"),
    ("muted", "surface"),
    ("amber_deep", "bg"),  # accent text and links
    ("amber_deep", "surface"),
    ("leaf", "bg"),  # headers / success text
    ("leaf", "surface"),
    ("warn_text", "bg"),
    ("warn_text", "surface"),
    ("danger", "bg"),
    ("danger", "surface"),
    ("ink", "sage"),  # body text on the done-state fill
]

# large text and fills with dark text need 3.0:1
FILL_PAIRS: list[tuple[str, str]] = [
    ("ink", "calendula"),  # dark text on the primary accent fill
    ("ink", "warn"),  # dark text on the warn fill
]

# ------------------------------------------------------- the components
# status pill: kind -> (text color, background color); every state also
# renders a TEXT label (color is never the only signal, s10.5)
PILLS: dict[str, tuple[str, str]] = {
    "active": ("leaf", "sage"),
    "running": ("amber_deep", "bg"),
    "done": ("leaf", "surface"),
    "dormant": ("muted", "surface"),
    "failing": ("warn_text", "bg"),
    "dead": ("danger", "surface"),
}

STATUS_LABELS: dict[str, str] = {
    "active": "active",
    "running": "running",
    "done": "done",
    "dormant": "dormant",
    "failing": "failing",
    "dead": "dead",
}

# tier chip: tier -> text color (on the surface)
CHIPS: dict[str, tuple[str, str]] = {
    "T1": ("leaf", "sage"),
    "T2": ("amber_deep", "bg"),
    "T3": ("muted", "surface"),
}

# gate card left-border color per state
GATE_BORDERS: dict[str, str] = {
    "ok": "leaf",
    "warn": "warn",
    "danger": "danger",
}

# ---------------------------------------------------------------- CSS
CSS = f"""
[data-testid="stApp"] {{
    background: {COLORS["bg"]};
    color: {COLORS["ink"]};
    font-family: {BODY_FONT};
}}
[data-testid="stMain"], [data-testid="stMainBlockContainer"] {{
    background: {COLORS["bg"]};
    color: {COLORS["ink"]};
    padding-top: {SPACING[2]}px;
}}
[data-testid="stHeader"] {{
    background: {COLORS["bg"]};
}}
[data-testid="stSidebar"] {{
    background: {COLORS["surface"]};
    border-right: 1px solid {COLORS["border"]};
}}
h1, h2, h3 {{
    font-family: {HEADING_FONT};
    color: {COLORS["ink"]};
}}
[data-testid="stMarkdownContainer"] {{
    color: {COLORS["ink"]};
}}
[data-testid="stMetric"] {{
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: {CARD_RADIUS}px;
    padding: {SPACING[3]}px {SPACING[4]}px;
}}
[data-testid="stMetricValue"] {{
    font-family: {HEADING_FONT};
    color: {COLORS["ink"]};
}}
[data-testid="stMetricLabel"] {{
    color: {COLORS["muted"]};
}}
[data-testid="stText"] {{
    color: {COLORS["ink"]};
}}
[data-testid="stCaptionContainer"], [data-testid="stMarkdownContainer"] p {{
    color: {COLORS["muted"]};
}}
a, [data-testid="stMarkdownContainer"] a {{
    color: {COLORS["amber_deep"]};
}}
[data-testid="stButton"] > button {{
    background: {COLORS["calendula"]};
    color: {COLORS["ink"]};
    border: 1px solid {COLORS["calendula"]};
    border-radius: {CARD_RADIUS}px;
    font-weight: 600;
}}
[data-testid="stButton"] > button:hover {{
    background: {COLORS["warn"]};
    color: {COLORS["ink"]};
}}
[data-testid="stAlert"] {{
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: {CARD_RADIUS}px;
    color: {COLORS["ink"]};
}}
[data-testid="stExpander"] {{
    background: {COLORS["surface"]};
    border: 1px solid {COLORS["border"]};
    border-radius: {CARD_RADIUS}px;
}}
[data-testid="stDataFrame"] {{
    border: 1px solid {COLORS["border"]};
    border-radius: {CARD_RADIUS}px;
}}
[data-testid="stTabs"] [role="tablist"] {{
    border-bottom: 1px solid {COLORS["border"]};
}}
.bi-card {{
    background: {COLORS["surface"]};
    border: 1px solid {CARD_BORDER};
    border-left: 4px solid {COLORS["leaf"]};
    border-radius: {CARD_RADIUS}px;
    padding: {SPACING[3]}px {SPACING[4]}px;
    box-shadow: none;
}}
.bi-card.bi-card-warn {{ border-left-color: {COLORS["warn"]}; }}
.bi-card.bi-card-danger {{ border-left-color: {COLORS["danger"]}; }}
.bi-card-count {{
    font-family: {HEADING_FONT};
    font-size: 2rem;
    color: {COLORS["ink"]};
    line-height: 1.2;
}}
.bi-card-name {{
    font-weight: 600;
    color: {COLORS["ink"]};
}}
.bi-card-small {{
    color: {COLORS["muted"]};
    font-size: 0.85rem;
    margin: {SPACING[0]}px 0;
}}
.bi-pill, .bi-chip {{
    display: inline-block;
    padding: {SPACING[0]}px {SPACING[2]}px;
    border-radius: 999px;
    font-size: 0.85rem;
    font-weight: 600;
}}
"""
