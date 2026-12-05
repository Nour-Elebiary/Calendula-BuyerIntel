"""The LIVE-captured rendered search fixture (M10.9.23): the owner's
browser stalled on ImportYeti's XHR (the skeleton - a fixture of its
own), the browser rung (rung 3) rendered the rows for real. This test
pins the LIVE evidence offline (A4): the parse is ok and finds the
one importer. The supplier profiles on the page are the OWNER'S OWN
company family - not leads.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from buyerintel.shipments.product_search import parse_search_results

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "importyeti"


def test_the_rendered_search_fixture_parses_ok():
    """THE LIVE CAPTURE (2026-12-05, rung 3): the rendered page is ok
    - the query genuinely returns ONE importer (calendula is niche)
    plus the owner's own /supplier/ profiles (not leads, no
    /company/ anchor)."""
    html = (FIXTURES / "search_results.html").read_text(
        encoding="utf-8", errors="replace")
    state = parse_search_results(html)
    assert state["state"] == "ok"
    slugs = [c["slug"] for c in state["companies"]]
    assert slugs == ["bodyceuticals-calendula-skincare"]


def test_the_skeleton_fixture_stays_skeleton():
    """The owner's mid-load save (the 40 pulse placeholders, the
    spinner): the honest skeleton state - never companies."""
    html = (FIXTURES / "search_shell.html").read_text(
        encoding="utf-8", errors="replace")
    state = parse_search_results(html)
    assert state["state"] == "skeleton"
    assert state["companies"] == []


@pytest.mark.skipif(not (FIXTURES / "search_results.html").is_file(),
                    reason="the live fixture is not on this machine")
def test_no_supplier_profiles_are_companies():
    """The /supplier/ anchors (the owner's own family) never become
    companies - only /company/ anchors do."""
    html = (FIXTURES / "search_results.html").read_text(
        encoding="utf-8", errors="replace")
    state = parse_search_results(html)
    names = " ".join(c["name"] for c in state["companies"])
    assert "Calendula Herbs" not in names
