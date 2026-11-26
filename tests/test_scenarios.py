"""Scenario interface tests (04_M9 s7.4, task M9.3.1).

The ScenarioResult / Scenario / PageContext contract plus the five wrapped
existing functions from exhibitors/auto.py (L2, L4, L5, L8, L12) - their
behavior is unchanged; tests/test_exhibitors_auto.py still guards it.
"""

from __future__ import annotations

from buyerintel.intake.core import IntakeRow
from buyerintel.sources.scenarios import (
    L2,
    L4,
    L5,
    L8,
    L12,
    PageContext,
    RenderResult,
    ScenarioResult,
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
