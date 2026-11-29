"""Streamlit API guard (04_M9 s10.1): every Streamlit name the UI uses
must exist in the pinned version BEFORE any page/component uses it."""

from __future__ import annotations

import streamlit as st

# the s10.1 list plus the names the M9.6.1 components use (all verified
# against the installed 1.67.0)
USED = [
    # the s10.1 list
    "navigation",
    "Page",
    "dataframe",
    "data_editor",
    "column_config",
    "status",
    "fragment",
    "dialog",
    "file_uploader",
    "metric",
    "container",
    "tabs",
    "pills",
    "segmented_control",
    "cache_data",
    "session_state",
    "rerun",
    "download_button",
    # the s10.3 components
    "metric",
    "markdown",
    "error",
    "caption",
    "columns",
    "button",
    "expander",
    "text_area",
    "subheader",
    "divider",
]


def test_every_streamlit_name_the_ui_uses_exists():
    missing = [name for name in USED if not hasattr(st, name)]
    assert missing == [], f"missing in streamlit {st.__version__}: {missing}"


def test_pinned_version():
    assert st.__version__.startswith("1.67.")
