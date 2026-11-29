"""Component functions (04_M9 s10.3, task M9.6.1): an AppTest smoke run
renders all six components and asserts the main elements exist with
their text labels (color is never the only signal)."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

PROBE = """
import streamlit as st

from buyerintel.ui.components import (
    empty_state, error_box, gate_card, kpi_card, status_pill, tier_chip,
)

status_pill("active", "active")
status_pill("dead", "dead")
tier_chip(1)
tier_chip(None)
kpi_card("Companies", 42)
gate_card("Discover", done=7, queued=3, running=1, dead=2, state="danger")
pressed = empty_state("No sources yet.", "Add the first source", key="es")
st.caption(f"pressed={pressed}")
error_box("Import failed", details="row 12: bad date")
"""

# --------------------------------------------------------------- fixtures


def _run_probe():
    at = AppTest.from_string(PROBE, default_timeout=15)
    at.run()
    return at


# ----------------------------------------------------------------- tests


def test_components_render_without_exceptions():
    at = _run_probe()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]


def test_kpi_card_uses_a_metric():
    at = _run_probe()
    metrics = [(m.label, str(m.value)) for m in at.metric]
    assert ("Companies", "42") in metrics


def test_pill_and_chip_and_gate_carry_text_labels():
    """Color is never the only signal: the kind/state text is in the DOM."""
    at = _run_probe()
    markdown = "\n".join(m.value for m in at.markdown)
    for text in ("active", "dead", "T1", "Discover", "DEAD JOBS", "queued"):
        assert text in markdown, text


def test_gate_card_shows_the_counts():
    at = _run_probe()
    markdown = "\n".join(m.value for m in at.markdown)
    assert "7" in markdown and "3" in markdown and "2" in markdown


def test_empty_state_renders_a_real_button():
    at = _run_probe()
    buttons = [b.label for b in at.button]
    assert "Add the first source" in buttons


def test_error_box_renders_error_with_expander_and_copy_area():
    at = _run_probe()
    assert len(at.error) == 1
    # the copy-details text area holds the details
    assert any("row 12: bad date" in (t.value or "") for t in at.text_area)
    assert any(e.label == "Details" for e in at.expander)
