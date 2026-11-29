"""Empty state component (s10.3): one sentence and one action button."""

from __future__ import annotations

import streamlit as st

from buyerintel.ui.theme import COLORS


def empty_state(sentence: str, button_label: str, *, key: str) -> bool:
    """Render the sentence and the action button; returns True when the
    button was pressed (the page then performs the action)."""
    st.markdown(
        f'<div class="bi-card" style="color:{COLORS["muted"]}">{sentence}</div>',
        unsafe_allow_html=True,
    )
    return st.button(button_label, key=key, type="primary")
