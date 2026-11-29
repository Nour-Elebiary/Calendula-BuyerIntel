"""Status pill component (s10.3): text plus colour for active, dormant,
failing, running, done, dead - the text label is always rendered so
color is never the only signal (s10.5)."""

from __future__ import annotations

import streamlit as st

from buyerintel.ui.theme import COLORS, PILLS, STATUS_LABELS


def status_pill(label: str, kind: str) -> None:
    """Render one pill: `label` (the text, defaulting to the kind's own
    label) styled with the s10.3 token pair for `kind`."""
    text, bg = PILLS.get(kind) or (COLORS["muted"], COLORS["surface"])
    text_label = label or STATUS_LABELS.get(kind, kind)
    st.markdown(
        f'<span class="bi-pill" style="color:{text};'
        f'background:{bg};border:1px solid {COLORS["border"]}">'
        f"{text_label}</span>",
        unsafe_allow_html=True,
    )
