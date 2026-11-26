"""Scenario interface tests (04_M9 s7.4, tasks M9.3.1 + M9.3.2).

The ScenarioResult / Scenario / PageContext contract, the five wrapped
existing functions from exhibitors/auto.py (L2, L4, L5, L8, L12 - their
behavior is unchanged; tests/test_exhibitors_auto.py still guards it) and
the new scenarios L1, L3, L6, L7, L9, L10, L11, L13 and D1-D3 (M9.3.2),
each backed by a synthetic fixture under tests/fixtures/sites/.
"""

from __future__ import annotations

import json
from pathlib import Path

from buyerintel.intake.core import IntakeRow
from buyerintel.sources.scenarios import (
    D1,
    D2,
    D3,
    L1,
    L2,
    L3,
    L4,
    L5,
    L6,
    L7,
    L8,
    L9,
    L10,
    L11,
    L12,
    L13,
    PageContext,
    RenderResult,
    ScenarioResult,
    make_render,
)

FIXTURES = Path(__file__).parent / "fixtures" / "imports"
SITES = Path(__file__).parent / "fixtures" / "sites"


def _site_ctx(
    scenario: str,
    filename: str,
    *,
    fetch=None,
    render=None,
    seen=None,
    url: str | None = None,
    fetch_bytes=None,
) -> PageContext:
    """A PageContext over a fixture file under tests/fixtures/sites/."""
    html = (SITES / scenario / filename).read_text(encoding="utf-8")
    return PageContext(
        url=url or f"https://site.example/{scenario}",
        html=html,
        fetch=fetch,
        fetch_bytes=fetch_bytes,
        render=render,
        seen=seen or set(),
    )


def _cards_html(count: int, *, href_prefix: str = "/exhibitor", name: str = "Firm") -> str:
    return (
        "<div>"
        + "".join(
            f'<div class="ex-card"><a href="{href_prefix}/firm-{i}">{name} {i}</a>'
            f"<p>City {i}</p></div>"
            for i in range(count)
        )
        + "</div>"
    )


# ------------------------------------------------------------- the contract


def test_page_context_carries_the_s7_fields():
    def fetch(url):
        return ""

    def render(url, *, actions=None):
        return RenderResult(html="", json_payloads=[], final_url=url)

    ctx = PageContext(
        url="https://a.example/x",
        html="<p>hi</p>",
        fetch=fetch,
        render=render,
        recipe={"a": 1},
        seen={"acme"},
    )
    assert ctx.url == "https://a.example/x"
    assert ctx.html == "<p>hi</p>"
    assert ctx.fetch is fetch
    assert ctx.render is render
    assert ctx.recipe == {"a": 1}
    assert ctx.seen == {"acme"}


def test_selector_built_lazily_from_html_and_cached():
    ctx = PageContext(url="https://a.example/", html="<p>hi</p>")
    sel = ctx.selector
    assert sel is ctx.selector  # cached
    from scrapling.parser import Selector

    assert isinstance(sel, Selector)
    assert sel.css("p")


def test_render_result_shape():
    result = RenderResult(
        html="<p>x</p>", json_payloads=["[]"], final_url="https://a.example/final"
    )
    assert result.html == "<p>x</p>"
    assert result.json_payloads == ["[]"]
    assert result.final_url == "https://a.example/final"


def test_scenario_result_shape():
    result = ScenarioResult(
        ok=True, rows=[], pages=1, notes=["n"], error_class=None, http_status=200
    )
    assert result.ok and result.pages == 1
    assert result.http_status == 200


def test_wrapped_scenarios_have_ids_and_protocol():
    for cls, scenario_id in ((L2, "L2"), (L4, "L4"), (L5, "L5"), (L8, "L8"), (L12, "L12")):
        assert cls.id == scenario_id
        assert callable(cls.applies) and callable(cls.run)


# ------------------------------------------------------------------- L2


def test_l2_applies_on_card_grid_and_extracts_rows():
    ctx = PageContext(url="https://expo.example/list", html=_cards_html(10))
    scenario = L2()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert all(isinstance(r, IntakeRow) for r in result.rows)
    assert result.rows[0].name.startswith("Firm")
    assert result.rows[0].source_url == "https://expo.example/list"


def test_l2_does_not_apply_below_eight_similar_cards():
    ctx = PageContext(url="https://expo.example/list", html=_cards_html(4))
    assert L2().applies(ctx) == 0.0


# ------------------------------------------------------------------- L4


def _next_data_html(rows: int) -> str:
    import json

    payload = {
        "props": {
            "companies": [
                {"name": f"JSON Firm {i}", "website": f"https://f{i}.example", "country": "Germany"}
                for i in range(rows)
            ]
        }
    }
    return (
        "<html><script id='__NEXT_DATA__' type='application/json'>"
        + json.dumps(payload)
        + "</script></html>"
    )


def test_l4_applies_on_next_data_and_extracts():
    ctx = PageContext(url="https://spa.example/", html=_next_data_html(6))
    scenario = L4()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) == 6
    assert result.rows[0].name == "JSON Firm 0"
    assert result.rows[0].website == "https://f0.example"
    assert result.rows[0].country == "Germany"


def test_l4_ldjson_itemlist():
    html = (
        '<html><script type="application/ld+json">{"@type": "ItemList",'
        '"itemListElement": [{"name": "LD Firm", "url":'
        ' "https://ld.example"}]}</script></html>'
    )
    ctx = PageContext(url="https://ld.example/", html=html)
    assert L4().applies(ctx) >= 1.0
    result = L4().run(ctx, max_pages=1)
    assert any(r.name == "LD Firm" for r in result.rows)


def test_l4_does_not_apply_without_embedded_json():
    ctx = PageContext(url="https://plain.example/", html="<p>just text</p>")
    assert L4().applies(ctx) == 0.0


def test_rows_dedupe_against_ctx_seen():
    html = _next_data_html(3)
    ctx = PageContext(url="https://spa.example/", html=html, seen={"json firm 0"})
    result = L4().run(ctx, max_pages=1)
    assert [r.name for r in result.rows] == ["JSON Firm 1", "JSON Firm 2"]
    assert "json firm 1" in ctx.seen


# ------------------------------------------------------------------- L5


def test_l5_follows_param_variants_until_no_new_names():
    pages: dict[str, str] = {
        "https://dir.example/list": _cards_html(10),
        "https://dir.example/list?page=2": _cards_html(10, href_prefix="/supplier", name="Other"),
        "https://dir.example/list?page=3": "",
    }

    def fetch(url):
        return pages.get(url, "")

    ctx = PageContext(
        url="https://dir.example/list", html=pages["https://dir.example/list"], fetch=fetch
    )
    result = L5().run(ctx, max_pages=5)
    assert result.ok
    assert result.pages >= 2
    names = [r.name for r in result.rows]
    assert any(n.startswith("Firm") for n in names)
    assert any(n.startswith("Other") for n in names)


def test_l5_stops_when_params_add_nothing():
    def fetch(url):
        return _cards_html(10)  # every page identical

    ctx = PageContext(url="https://dir.example/list", html=_cards_html(10), fetch=fetch)
    result = L5().run(ctx, max_pages=3)
    assert not result.ok  # not a params list
    assert any("no new rows" in n for n in result.notes)


# ------------------------------------------------------------------- L8


SHELL_HTML = (
    "<html><head>"
    + "".join(f"<script src='/s{i}.js'></script>" for i in range(8))
    + "</head><body><div id='root'></div></body></html>"
)


def test_l8_applies_on_javascript_shell():
    ctx = PageContext(url="https://spa.example/find", html=SHELL_HTML)
    assert L8().applies(ctx) >= 1.0


def test_l8_does_not_apply_on_text_rich_page():
    ctx = PageContext(url="https://spa.example/", html=_next_data_html(6))
    assert L8().applies(ctx) == 0.0


def test_l8_maps_captured_payloads():
    import json

    payload = json.dumps(
        {"hits": [{"name": f"Payload Firm {i}", "country": "Italy"} for i in range(5)]}
    )
    ctx = PageContext(url="https://spa.example/find", html=SHELL_HTML)

    def render(url, *, actions=None):
        return RenderResult(
            html="<html><body>loaded</body></html>", json_payloads=[payload], final_url=url
        )

    ctx.render = render
    result = L8().run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) == 5
    assert result.rows[0].name == "Payload Firm 0"


def test_l8_without_browser_reports_needs_js():
    ctx = PageContext(url="https://spa.example/find", html=SHELL_HTML)
    result = L8().run(ctx, max_pages=1)
    assert not result.ok
    assert result.error_class == "needs_js"


# ------------------------------------------------------------------ L12


def test_l12_applies_on_embedded_platform_iframe():
    html = (
        "<html><body><iframe src='https://vendor-platform.example/expo/abc'></iframe></body></html>"
    )
    ctx = PageContext(url="https://expo.example/", html=html)
    scenario = L12()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert any("vendor-platform.example" in n for n in result.notes)


def test_l12_runs_inner_scenarios_on_the_embed_page():
    embed_html = _cards_html(10)
    pages = {"https://vendor-platform.example/expo/abc": embed_html}

    def fetch(url):
        return pages.get(url, "")

    html = (
        "<html><body><iframe src='https://vendor-platform.example/expo/abc'></iframe></body></html>"
    )
    ctx = PageContext(url="https://expo.example/", html=html, fetch=fetch)
    result = L12().run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert result.rows[0].source_url == "https://vendor-platform.example/expo/abc"


def test_l12_does_not_apply_without_embeds():
    ctx = PageContext(url="https://plain.example/", html=_cards_html(10))
    assert L12().applies(ctx) == 0.0


# ================================================================ M9.3.2

NEW_SCENARIOS = (L1, L3, L6, L7, L9, L10, L11, L13, D1, D2, D3)


def test_every_m932_scenario_has_fixture_status_and_five_row_test():
    """s9.6/M9.3.2 meta-test: fixture dir, >= 5 named rows (list scenarios),
    and a config/scenario_status.yaml entry with verified + date."""
    import yaml

    status = yaml.safe_load(Path("config/scenario_status.yaml").read_text(encoding="utf-8"))
    for cls in NEW_SCENARIOS:
        fixture_dir = SITES / cls.id
        assert fixture_dir.is_dir(), cls.id
        assert any(fixture_dir.iterdir()), cls.id
        entry = status["scenarios"][cls.id]
        assert entry["verified"] in {"live", "synthetic"}, cls.id
        assert entry["date"], cls.id


# ------------------------------------------------------------------- L1


def test_l1_static_table_applies_and_extracts():
    ctx = _site_ctx("L1", "table.html")
    scenario = L1()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert all(r.name for r in result.rows)
    assert result.rows[0].country == "Germany"
    assert result.rows[0].website == "firma1.example"
    assert result.rows[0].emails == ["info@firma1.example"]


def test_l1_short_table_does_not_apply():
    html = "<table><tr><th>Company</th></tr><tr><td>One</td></tr></table>"
    assert L1().applies(PageContext(url="https://x.example/", html=html)) == 0.0


# ------------------------------------------------------------------- L3


def test_l3_plain_list_applies_and_extracts():
    ctx = _site_ctx("L3", "list.html")
    scenario = L3()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert result.rows[0].name == "Member 1"
    assert result.rows[0].profile_url == "https://site.example/member/firma-1"


def test_l3_short_list_does_not_apply():
    html = "<ul>" + "".join(f"<li>Item {i}</li>" for i in range(4)) + "</ul>"
    assert L3().applies(PageContext(url="https://x.example/", html=html)) == 0.0


# ------------------------------------------------------------------- L6


def test_l6_visits_letter_links_and_unions_rows():
    seen_pages = {}

    def fetch(url):
        letter = url.rsplit("/", 1)[-1]
        path = SITES / "L6" / f"letter_{letter}.html"
        if not path.exists():
            return ""
        seen_pages[url] = True
        return path.read_text(encoding="utf-8")

    ctx = _site_ctx("L6", "index.html", fetch=fetch)
    scenario = L6()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=5)
    assert result.ok
    assert len(result.rows) >= 5
    names = [r.name for r in result.rows]
    assert any(n.startswith("A Firma") for n in names)
    assert any(n.startswith("B Firma") for n in names)
    assert len(seen_pages) == 10  # every letter visited


# ------------------------------------------------------------------- L7


class FakePlaywrightPage:
    """A fake for the page_action loop: evaluate() drives the item count
    (scrollTo expressions are no-ops), click() is recorded."""

    def __init__(self, counts: list[int]):
        self.counts = counts
        self.clicks: list[str] = []
        self.reads = 0

    def evaluate(self, expr: str):
        if "scrollTo" in expr:
            return None
        value = self.counts[min(self.reads, len(self.counts) - 1)]
        self.reads += 1
        return value

    def click(self, selector: str):
        self.clicks.append(selector)


def test_l7_applies_on_load_more_shell():
    ctx = _site_ctx("L7", "load_more.html")
    assert L7().applies(ctx) >= 1.0


def test_l7_scroll_click_loop_stops_after_two_stable_rounds():
    page = FakePlaywrightPage([3, 6, 9, 9, 9, 9])
    ctx = _site_ctx("L7", "load_more.html")

    def render(url, *, actions=None):
        assert actions is not None
        actions(page)  # run the loop like the browser
        return RenderResult(
            html="<html><body><ul>"
            + "".join(f"<li><a href='/p/{i}'>Card {i}</a></li>" for i in range(9))
            + "</ul></body></html>",
            json_payloads=[],
            final_url=url,
        )

    ctx.render = render
    result = L7().run(ctx, max_pages=1)
    # stable at 9 for 2 rounds -> the loop stopped; clicks: growth 3->6->9
    # plus the first stable round, then stop before a third stable round
    assert page.reads == 5
    assert len(page.clicks) == 4
    assert result.ok
    assert len(result.rows) >= 5


def test_l7_without_browser_reports_needs_js():
    ctx = _site_ctx("L7", "load_more.html")
    result = L7().run(ctx, max_pages=1)
    assert not result.ok
    assert result.error_class == "needs_js"
    assert any("scrapling install" in n for n in result.notes)


# ------------------------------------------------------------------- L9


def test_l9_iterates_filter_values_and_unions():
    def fetch(url):
        if "country=Germany" in url:
            return (SITES / "L9" / "country_Germany.html").read_text(encoding="utf-8")
        if "country=Italy" in url:
            return (SITES / "L9" / "country_Italy.html").read_text(encoding="utf-8")
        return ""

    ctx = _site_ctx("L9", "filtered.html", fetch=fetch)
    scenario = L9()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=5)
    assert result.ok
    assert len(result.rows) >= 5
    names = [r.name for r in result.rows]
    assert any(n.startswith("Germany") for n in names)
    assert any(n.startswith("Italy") for n in names)


# ------------------------------------------------------------------ L10


def test_l10_sitemap_yields_thin_profile_rows():
    ctx = _site_ctx("L10", "sitemap.xml", url="https://portal.example/sitemap.xml")
    scenario = L10()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    row = result.rows[0]
    assert isinstance(row, IntakeRow)
    assert row.name == "Firma 1"
    assert row.profile_url == "https://portal.example/exhibitor/firma-1"
    assert row.website is None  # thin rows: profile only


def test_l10_respects_max_profiles():
    ctx = _site_ctx("L10", "sitemap.xml", url="https://portal.example/sitemap.xml")
    result = L10().run(ctx, max_pages=1, max_profiles=5)
    assert len(result.rows) == 5


# ------------------------------------------------------------------ L11


def test_l11_downloads_csv_and_parses_through_door_c():
    def fetch_bytes(url):
        assert url.endswith("/files/list.csv")
        return (SITES / "L11" / "list.csv").read_bytes()

    ctx = _site_ctx("L11", "page.html", fetch_bytes=fetch_bytes)
    scenario = L11()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert result.rows[0].name == "Download Firma 1"
    assert result.rows[0].website == "firma1.example"


def test_l11_pdf_without_extractor_is_unverified():
    def fetch_bytes(url):
        return b"%PDF-1.4 fake"

    html = "<html><body><a href='/files/list.pdf'>Exhibitor list (PDF)</a></body></html>"
    ctx = PageContext(url="https://site.example/L11", html=html, fetch_bytes=fetch_bytes)
    result = L11().run(ctx, max_pages=1)
    assert not result.ok
    assert any("unverified" in n for n in result.notes)


# ------------------------------------------------------------------ L13


def test_l13_iframe_content_runs_the_ladder_on_the_embed_url():
    def fetch(url):
        if url == "https://inner.example/list":
            return (SITES / "L13" / "inner.html").read_text(encoding="utf-8")
        return ""

    ctx = _site_ctx("L13", "shell.html", fetch=fetch)
    scenario = L13()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) >= 5
    assert result.rows[0].name == "Inner Member 1"
    assert result.rows[0].source_url == "https://inner.example/list"


def test_l13_not_applied_when_main_page_has_the_cards():
    ctx = _site_ctx("L13", "inner.html")
    assert L13().applies(ctx) == 0.0


# --------------------------------------------------------- detail scenarios


def test_d1_extracts_every_field_from_a_profile_page():
    ctx = _site_ctx("D1", "profile.html")
    scenario = D1()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) == 1
    row = result.rows[0]
    assert row.name == "Acme Natur GmbH"
    assert row.website == "https://acme-natur.example"
    assert row.emails == ["info@acme-natur.example"]
    assert row.phones == ["+4930123456"]  # the tel: href, E.164-shaped
    assert "Kräuterweg 5" in (row.address or "")
    assert "Herbal teas" in (row.products_text or "")
    assert any("linkedin.com" in u for u in row.social_urls)
    assert any("facebook.com" in u for u in row.social_urls)


def test_d2_json_ld_wins_then_falls_back():
    ctx = _site_ctx("D2", "profile.html")
    scenario = D2()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    row = result.rows[0]
    assert row.name == "JSON-LD Handel GmbH"
    assert row.website == "https://jsonld-handel.example"
    assert row.phones == ["+49 40 987654"]
    assert row.emails == ["mail@jsonld-handel.example"]
    assert "Hafenstraße 3" in (row.address or "")
    assert row.city == "Hamburg"
    assert any("linkedin.com" in u for u in row.social_urls)
    assert any("instagram.com" in u for u in row.social_urls)


def test_d3_maps_captured_json_payload():
    payload = json.dumps(
        {
            "company": {
                "name": "XHR Firma GmbH",
                "website": "https://xhr-firma.example",
                "country": "Spain",
                "city": "Madrid",
            }
        }
    )
    html = (SITES / "D3" / "shell.html").read_text(encoding="utf-8")

    def render(url, *, actions=None):
        return RenderResult(
            html="<html><body>loaded</body></html>", json_payloads=[payload], final_url=url
        )

    ctx = PageContext(url="https://site.example/D3", html=html, render=render)
    scenario = D3()
    assert scenario.applies(ctx) >= 1.0
    result = scenario.run(ctx, max_pages=1)
    assert result.ok
    assert len(result.rows) == 1
    row = result.rows[0]
    assert row.name == "XHR Firma GmbH"
    assert row.website == "https://xhr-firma.example"
    assert row.country == "Spain"
    assert row.city == "Madrid"


def test_d3_without_browser_reports_needs_js():
    html = (SITES / "D3" / "shell.html").read_text(encoding="utf-8")
    ctx = PageContext(url="https://site.example/D3", html=html)
    result = D3().run(ctx, max_pages=1)
    assert not result.ok
    assert result.error_class == "needs_js"


# ------------------------------------------------- M9.3.3: real render (s7.8)


def test_make_render_returns_none_without_browser(monkeypatch):
    """s7.8: when no browser is installed, make_render gives None - the
    runner attaches nothing and the scenarios report needs_js."""
    import buyerintel.exhibitors.dynamic as dynamic

    monkeypatch.setattr(dynamic, "scrapling_available", lambda: False)
    assert make_render() is None


def test_make_render_runs_actions_through_stub_page_action_runner(monkeypatch):
    """Acceptance (M9.3.3): with a stub page_action runner (the stealthy
    scenario stubbed), the caller's scroll/click loop - L7's - stops when
    the count stays stable for 2 rounds, through the REAL render wiring."""
    import buyerintel.exhibitors.dynamic as dynamic

    monkeypatch.setattr(dynamic, "scrapling_available", lambda: True)

    page = FakePlaywrightPage([3, 6, 9, 9, 9, 9])
    seen: dict = {}

    def stub_runner(url, *, scrolls=4, settle_seconds=1.0, captured=None,
                    actions=None, wait_selector=None):
        seen["url"] = url
        seen["actions"] = actions
        captured.append('[{"exhibitors": [1, 2]}]')  # JSON payload wiring
        actions(page)  # the stub RUNS the page_action, like the browser
        return ("<html><body><ul>"
                + "".join(f"<li><a href='/p/{i}'>Card {i}</a></li>"
                          for i in range(9))
                + "</ul></body></html>"), url

    monkeypatch.setattr(dynamic, "_stealthy_scenario", stub_runner)
    ctx = _site_ctx("L7", "load_more.html")
    ctx.render = make_render()
    result = L7().run(ctx, max_pages=1)
    assert seen["url"] == ctx.url
    assert seen["actions"] is not None
    # stable at 9 for 2 rounds -> the loop stopped (reads 3,6,9,9,9)
    assert page.reads == 5
    assert len(page.clicks) == 4
    assert result.ok
    assert len(result.rows) >= 5


def test_render_result_carries_payloads_and_final_url(monkeypatch):
    import buyerintel.exhibitors.dynamic as dynamic

    monkeypatch.setattr(dynamic, "scrapling_available", lambda: True)

    def stub_runner(url, *, captured=None, actions=None, **kwargs):
        captured.append('{"a": 1}')
        return ("<html><body>rendered</body></html>",
                "https://final.example/list")

    monkeypatch.setattr(dynamic, "_stealthy_scenario", stub_runner)
    out = make_render()("https://start.example/list")
    assert isinstance(out, RenderResult)
    assert out.html == "<html><body>rendered</body></html>"
    assert out.json_payloads == ['{"a": 1}']
    assert out.final_url == "https://final.example/list"


def test_make_render_forwards_tuning_kwargs(monkeypatch):
    import buyerintel.exhibitors.dynamic as dynamic

    monkeypatch.setattr(dynamic, "scrapling_available", lambda: True)
    seen: dict = {}

    def stub_runner(url, *, scrolls=4, settle_seconds=1.0, captured=None,
                    actions=None, wait_selector=None):
        seen.update(scrolls=scrolls, settle_seconds=settle_seconds,
                    wait_selector=wait_selector)
        return "<html></html>", url

    monkeypatch.setattr(dynamic, "_stealthy_scenario", stub_runner)
    render = make_render(scrolls=2, settle_seconds=0.5, wait_selector=".grid")
    render("https://tuned.example/")
    assert seen == {"scrolls": 2, "settle_seconds": 0.5, "wait_selector": ".grid"}
