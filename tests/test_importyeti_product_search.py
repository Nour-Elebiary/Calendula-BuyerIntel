"""The ImportYeti product/HS search flow (M10.9.11b.1, the BOL build
order's first task) - the parsers written from the CAPTURED fixtures
(2026-12-04, all live):

- search_shell.html: the search page over plain HTTP - a Next.js shell,
  the result rows client-rendered (animate-pulse skeletons, ZERO
  company links), the JSON endpoints 403. Honest state: "skeleton".
- cf_challenge.html: the plain-client (httpx) fetch of the profile
  pages - a Cloudflare MANAGED CHALLENGE (403). Honest state:
  "challenge".
- company_profile.html / supplier_profile.html: the REAL profile DOM
  (webfetch's egress passes the challenge): the counterparts table -
  row cells [name+location(+link), activity-bar, "14,363" + product
  descriptions, zero-width filler]; the company page links
  /supplier/<slug>, the supplier page links /company/<slug>.

The rendered-search-row parser is proven against the documented anchor
contract (company_url: "company/wal-mart" in the captured API sample);
the LIVE rendered search fixture is captured on the owner's machine
when the browser stack is installed - the skeleton detection degrades
honestly until then.

A7: no network in the suite.
"""

from __future__ import annotations

from pathlib import Path

from buyerintel.shipments.product_search import (
    build_search_url,
    parse_counterpart_table,
    parse_search_results,
    search_companies,
)

FIXTURES = Path(__file__).parent / "fixtures" / "importyeti"


def _fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------- search


def test_parse_search_the_challenge_is_honest():
    out = parse_search_results(_fixture("cf_challenge.html"))
    assert out["state"] == "challenge"
    assert out["companies"] == []


def test_parse_search_the_skeleton_is_honest():
    """The captured search shell: client-rendered rows, zero links."""
    out = parse_search_results(_fixture("search_shell.html"))
    assert out["state"] == "skeleton"
    assert out["companies"] == []


def test_parse_search_extracts_the_company_anchors():
    rendered = """<html><body>
    <div class="results">
      <a href="/company/caprifoods">Caprifoods</a>
      <a href="https://www.importyeti.com/company/meel">Meel</a>
      <a href="/company/caprifoods">Caprifoods</a>
      <a href="/about">About</a>
    </div></body></html>"""
    out = parse_search_results(rendered)
    assert out["state"] == "ok"
    slugs = [c["slug"] for c in out["companies"]]
    assert slugs == ["caprifoods", "meel"]        # deduped, in order
    assert out["companies"][0]["name"] == "Caprifoods"


def test_build_search_url_product_and_hs_modes():
    assert build_search_url("chamomile") == \
        "https://www.importyeti.com/search?q=chamomile"
    assert build_search_url("frozen vegetables", page=2) == \
        "https://www.importyeti.com/search?q=frozen+vegetables&page=2"
    assert build_search_url("0909", mode="hs") == \
        "https://www.importyeti.com/search?q=0909"


# ------------------------------------------------- the counterpart table


def test_parse_counterpart_table_the_company_suppliers():
    rows = parse_counterpart_table(_fixture("company_profile.html"))
    assert len(rows) >= 5
    exp = [r for r in rows if r["slug"] == "expeditors-vietnam"]
    assert exp, "the top linked supplier missing"
    assert exp[0]["total_shipments"] == 14363
    assert "Expeditors" in exp[0]["name"]
    # the "Missing in source document" marker row: skipped honestly
    assert all("Missing in source" not in r["name"] for r in rows)


def test_parse_counterpart_table_the_supplier_customers():
    rows = parse_counterpart_table(_fixture("supplier_profile.html"))
    assert len(rows) >= 5
    cap = [r for r in rows if r["slug"] == "caprifoods"]
    assert cap, "the top customer missing"
    assert cap[0]["total_shipments"] == 1162
    assert all(r["path"].startswith("/company/") for r in rows)


def test_parse_counterpart_table_empty_is_honest():
    assert parse_counterpart_table("<html><body>nothing</body></html>") == []


# ------------------------------------------------------------ the wiring


def test_search_companies_honest_states(session, monkeypatch):
    from buyerintel.shipments import product_search as mod

    monkeypatch.setattr(mod, "_default_search_fetch",
                        lambda url: _fixture("cf_challenge.html"))
    out = search_companies(session, "chamomile")
    assert out["state"] == "challenge" and not out["companies"]

    monkeypatch.setattr(mod, "_default_search_fetch",
                        lambda url: _fixture("search_shell.html"))
    out = search_companies(session, "chamomile")
    assert out["state"] == "skeleton" and not out["companies"]


def test_search_companies_creates_candidates(session, monkeypatch):
    from buyerintel.shipments import product_search as mod

    rendered = """<html><body>
      <a href="/company/caprifoods">Caprifoods</a>
      <a href="/company/meel">Meel</a>
    </body></html>"""
    monkeypatch.setattr(mod, "_default_search_fetch", lambda url: rendered)
    out = search_companies(session, "frozen vegetables")
    assert out["state"] == "ok"
    assert out["created"] == 2
    from buyerintel.db.models import Company

    names = sorted(c.canonical_name for c in session.query(Company).all())
    assert names == ["Caprifoods", "Meel"]
    # the second run: the same candidates, nothing new
    out2 = search_companies(session, "frozen vegetables")
    assert out2["created"] == 0
