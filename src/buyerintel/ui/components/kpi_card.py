"""KPI card component (s10.3): a native `st.metric` inside the themed
card - one label, one big value."""

from __future__ import annotations

import streamlit as st


def kpi_card(label: str, value, help: str | None = None) -> None:
    """Render one KPI card; `value` may be anything st.metric accepts."""
    st.metric(label=label, value=value, help=help)
