"""Gate card component (s10.3 + s10.4): name, big count, three small
counts (queued, running, failed), a coloured left border and a TEXT
state label so color is never the only signal (s10.5)."""

from __future__ import annotations

import streamlit as st

from buyerintel.ui.theme import COLORS, GATE_BORDERS

STATE_LABELS = {"ok": "OK", "warn": "STUCK", "danger": "DEAD JOBS"}


def gate_card(
    name: str,
    *,
    done: int = 0,
    queued: int = 0,
    running: int = 0,
    dead: int = 0,
    state: str = "ok",
) -> None:
    """One gate card: the big count is the finished jobs, the small counts
    are queued/running/failed; `state` in ok/warn/danger picks the left
    border colour AND the text label."""
    border = COLORS[GATE_BORDERS.get(state, "ok")]
    state_label = STATE_LABELS.get(state, state.upper())
    st.markdown(
        f'<div class="bi-card bi-card-{state}" '
        f'style="border-left-color:{border}">'
        f'<div class="bi-card-name">{name} '
        f'<span style="color:{COLORS["muted"]};font-weight:400">'
        f"({state_label})</span></div>"
        f'<div class="bi-card-count">{done}</div>'
        f'<div class="bi-card-small">queued {queued} &middot; '
        f"running {running} &middot; failed {dead}</div>"
        f"</div>",
        unsafe_allow_html=True,
    )
