"""Tier chip component (s10.3): `T1`/`T2`/`T3` text with colour."""

from __future__ import annotations

import streamlit as st

from buyerintel.ui.theme import CHIPS, COLORS


def tier_chip(tier: int | None) -> None:
    """One chip: T1/T2/T3 with its token colour; no tier renders a muted
    dash (never an empty element)."""
    if tier in (1, 2, 3):
        text, bg = CHIPS[f"T{tier}"]
        label = f"T{tier}"
    else:
        text, bg = COLORS["muted"], COLORS["surface"]
        label = "-"
    st.markdown(
        f'<span class="bi-chip" style="color:{text};'
        f'background:{bg};border:1px solid {COLORS["border"]}">'
        f"{label}</span>",
        unsafe_allow_html=True,
    )
