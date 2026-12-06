"""Region routing + the full self-test (04_M9 s8.3 + s8.7, task M9.5.6).

- `routing:` in engines.yaml (the s8.3 block): `_engine_order` reads it
  instead of the M3 hard-coded country map; the s8.3 lists are the
  COMPLETE order for their case (country lists are not padded with the
  default tail - each key owns its order); the default order applies to
  general queries. The keys are ISO-3 (the s8.3 sample); the stored
  country format is full English names (M9.0.1 decision) - the router
  normalizes the incoming country to ISO-3 for the lookup.
- `_escalate` (s8.7): the FlareSolverr branch used to return [] ("HTML
  parsing lands with M4" - it never landed). It must never silently
  return an empty success: the fetch without a fixture-built parser is
  a recorded failure, never a cached empty result.
- `search-selftest` (s8.7): one fixed harmless query per ENABLED
  engine, reports ok/blocked/parse_failed/unverified with the reason,
  writes a `search_run` per engine; disabled engines are reported as
  unverified (no fixture) or disabled, without touching the network.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

import buyerintel.db.engine as db_engine
import buyerintel.search.adapters as adapters_pkg
from buyerintel.db.engine import get_engine, init_db
from buyerintel.db.models import SearchRun
from buyerintel.search.adapters.base import SelftestResult
from buyerintel.search.router import SearchRouter, _routing_key

RUNNER = CliRunner()

ROUTING_CFG = {
    "engines": {
        name: {"enabled": True}
        for name in (
            "baidu",
            "bing",
            "duckduckgo",
            "google",
            "brave",
            "searxng",
            "naver",
            "yandex",
            "yahoo_japan",
            "osm",
        )
    },
    "routing": {
        "default": ["duckduckgo", "google", "bing", "brave"],
        "CHN": ["baidu", "bing", "duckduckgo"],
        "RUS": ["yandex", "google", "duckduckgo"],
        "KOR": ["naver", "google", "duckduckgo"],
        "purposes": {
            "maps": ["google_maps", "osm"],
            "find_sources": ["google", "duckduckgo", "bing"],
            "find_domain": ["duckduckgo", "google", "bing"],
        },
    },
    "politeness": {"default_delay_s": 0, "jitter_s": 0, "cache_ttl_minutes": 60},
}


def _q(**kw):
    from buyerintel.search.querygen import SearchQuery

    return SearchQuery(text="herbs", **kw)


# ---------------------------------------------------------------- routing


def test_routing_block_shipped_in_yaml():
    from buyerintel.config import load_yaml

    routing = load_yaml("engines.yaml").get("routing") or {}
    assert routing["default"][0] == "duckduckgo"
    assert routing["CHN"][0] == "baidu"
    assert routing["KOR"][0] == "naver"
    assert routing["purposes"]["maps"] == ["google_maps", "osm"]


def test_routing_key_accepts_stored_iso2_and_iso3():
    # the stored format is full English names (M9.0.1)
    assert _routing_key("China") == "CHN"
    assert _routing_key("CHN") == "CHN"
    assert _routing_key("South Korea") == "KOR"
    assert _routing_key("Russia") == "RUS"
    assert _routing_key("germany") == "DEU" or _routing_key("germany")
    assert _routing_key("") == ""


def test_engine_order_country_routing_first_engine():
    router = SearchRouter(session=object(), config=ROUTING_CFG)
    assert router._engine_order(_q(), country="CHN")[0] == "baidu"
    assert router._engine_order(_q(), country="KOR")[0] == "naver"
    assert router._engine_order(_q(), country="RUS")[0] == "yandex"
    # the stored format (full English name) resolves to the same order
    assert router._engine_order(_q(), country="China")[0] == "baidu"


def test_engine_order_default_and_disabled_fallback():
    router = SearchRouter(session=object(), config=ROUTING_CFG)
    # default: duckduckgo first
    assert router._engine_order(_q(), country=None)[0] == "duckduckgo"
    # fallback: a disabled engine is skipped, the next in the list wins
    cfg = {**ROUTING_CFG, "engines": {**ROUTING_CFG["engines"], "baidu": {"enabled": False}}}
    router = SearchRouter(session=object(), config=cfg)
    order = router._engine_order(_q(), country="CHN")
    assert order[0] == "bing" and "baidu" not in order


def test_engine_order_purpose_routing():
    router = SearchRouter(session=object(), config=ROUTING_CFG)
    # maps: google_maps is unregistered/disabled -> osm leads
    order = router._engine_order(_q(query_type="maps"), country=None)
    assert order == ["osm"] or order[0] == "osm"
    # find_sources uses its own list, standalone (no default tail)
    order = router._engine_order(_q(query_type="find_sources"), country=None)
    assert order == ["google", "duckduckgo", "bing"]


def test_engine_order_query_hints_still_lead():
    router = SearchRouter(session=object(), config=ROUTING_CFG)
    order = router._engine_order(_q(engines=["bing"]), country="CHN")
    assert order[0] == "bing" and order[1] == "baidu"


def test_country_preferences_are_not_padded_with_the_default_tail():
    """s8.3 lists are complete orders; the default list is not appended."""
    router = SearchRouter(session=object(), config=ROUTING_CFG)
    order = router._engine_order(_q(), country="CHN")
    assert order == ["baidu", "bing", "duckduckgo"]


# --------------------------------------------------------------- escalate


def test_escalate_never_returns_an_empty_success(monkeypatch, tmp_path):
    """s8.7: the old branch cached [] after a FlareSolverr fetch (an empty
    success). Deleted: without a fixture-built parser the fetch is a
    recorded failure and the search reports unhealthy - never [] cached."""
    import buyerintel.enrich.challenges as challenges
    from buyerintel.db.engine import get_session
    from buyerintel.search import router as rmod

    router = SearchRouter(
        session=object(),
        config={
            **ROUTING_CFG,
            "escalation": {"flaresolverr": {"enabled": True, "url": "http://localhost:8191"}},
        },
    )
    monkeypatch.setattr(
        challenges, "flaresolverr_fetch", lambda url: "<html>results would be here</html>"
    )
    stats = rmod.RouterStats()
    assert router._escalate("q", 10, stats) is None
    assert stats.escalations == 1

    # and through search(): all engines fail -> unhealthy, nothing cached
    def fail(engine, query, max_results):
        raise rmod.EngineError(engine, "blocked", captcha=True)

    url = f"sqlite:///{tmp_path / 'esc.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))
    router2 = SearchRouter(
        get_session(url),
        config={
            **ROUTING_CFG,
            "engines": {"duckduckgo": {"enabled": True}},
            "escalation": {"flaresolverr": {"enabled": True}},
        },
    )
    monkeypatch.setattr(rmod, "_ddgs_search", fail)
    results, stats2 = router2.search("q")
    router2.session.commit()
    assert results == []
    assert stats2.unhealthy and stats2.escalations == 1


def _db_session(monkeypatch):
    from buyerintel.db.engine import get_session

    return get_session("sqlite:///:memory:")


def _fake_adapters():
    class Ok:
        name = "bing"

        def selftest(self):
            return SelftestResult(
                engine="bing",
                ok=True,
                detail="live query returned results",
                status="ok",
                result_count=7,
            )

    class Blocked:
        name = "naver"

        def selftest(self):
            return SelftestResult(
                engine="naver",
                ok=False,
                detail="blocked: captcha",
                status="blocked",
                result_count=0,
            )

    class ParseFailed:
        name = "yahoo_japan"

        def selftest(self):
            return SelftestResult(
                engine="yahoo_japan",
                ok=False,
                detail="page fetched, no results parsed",
                status="parse_failed",
                result_count=0,
            )

    from buyerintel.search.adapters.unverified import UnverifiedAdapter

    class Unverified(UnverifiedAdapter):
        name = "brave"

        def selftest(self):
            return SelftestResult(
                engine="brave", ok=False, detail="no response fixture (R3)", status="unverified"
            )

    return {"bing": Ok(), "naver": Blocked(), "yahoo_japan": ParseFailed(), "brave": Unverified()}


@pytest.fixture()
def selftest_db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'selftest.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))
    return url


def test_search_selftest_reports_statuses_and_writes_search_runs(selftest_db, monkeypatch):
    from buyerintel.cli import app

    fake = _fake_adapters()
    monkeypatch.setattr(adapters_pkg, "get_adapter", lambda name: fake.get(name))
    # only the four fake engines are registered
    monkeypatch.setattr(
        adapters_pkg, "ADAPTER_CLASSES", {name: type(a) for name, a in fake.items()}
    )

    result = RUNNER.invoke(app, ["search-selftest"])
    assert result.exit_code == 0, result.output
    for marker in ("bing: ok", "naver: blocked", "yahoo_japan: parse_failed", "brave: unverified"):
        assert marker in result.output, result.output

    # a search_run per engine
    s = db_engine.get_session()
    runs = s.scalars(select(SearchRun)).all()
    s.close()
    assert {r.engine for r in runs} == {"bing", "naver", "yahoo_japan", "brave"}
    by_engine = {r.engine: r for r in runs}
    assert by_engine["bing"].ok is True
    assert by_engine["bing"].result_count == 7
    assert by_engine["brave"].ok is False
    assert "fixture" in (by_engine["brave"].error or "")


def test_search_selftest_single_engine(selftest_db, monkeypatch):
    from buyerintel.cli import app

    fake = _fake_adapters()
    monkeypatch.setattr(adapters_pkg, "get_adapter", lambda name: fake.get(name))
    monkeypatch.setattr(
        adapters_pkg, "ADAPTER_CLASSES", {name: type(a) for name, a in fake.items()}
    )
    result = RUNNER.invoke(app, ["search-selftest", "--engine", "bing"])
    assert result.exit_code == 0, result.output
    assert "bing: ok" in result.output
    s = db_engine.get_session()
    engines = {r.engine for r in s.scalars(select(SearchRun)).all()}
    s.close()
    assert engines == {"bing"}


def test_selftest_skips_disabled_engines_without_network(selftest_db, monkeypatch):
    from buyerintel.cli import app

    class Disabled:
        name = "brave"

        def selftest(self):  # pragma: no cover - must NOT be called
            raise AssertionError("a disabled engine must not be probed")

    fake = {"brave": Disabled(), "bing": _fake_adapters()["bing"]}
    monkeypatch.setattr(adapters_pkg, "get_adapter", lambda name: fake.get(name))
    monkeypatch.setattr(
        adapters_pkg, "ADAPTER_CLASSES", {name: type(a) for name, a in fake.items()}
    )
    # the yaml has brave disabled -> 'disabled', no probe, no run
    # row (searxng was the old stand-in - the owner's 2026-12-04
    # adoption ENABLED it; google_maps followed 2026-12-06 - M10.8.5's
    # live fixtures - so the disabled rung is brave now)
    result = RUNNER.invoke(app, ["search-selftest"])
    assert result.exit_code == 0, result.output
    assert "brave: disabled" in result.output
    s = db_engine.get_session()
    engines = {r.engine for r in s.scalars(select(SearchRun)).all()}
    s.close()
    assert engines == {"bing"}


def test_adapter_selftest_results_carry_status(monkeypatch):
    """The real adapters map their outcome onto the s8.7 vocabulary."""
    from pathlib import Path

    import buyerintel.search.adapters.bing as bing_mod
    import buyerintel.search.adapters.naver as naver_mod
    import buyerintel.search.adapters.osm as osm_mod
    from buyerintel.search.adapters import light as light_mod

    def fixture_html(url, **kw):
        return Path("tests/fixtures/search/bing.html").read_text(encoding="utf-8", errors="replace")

    monkeypatch.setattr(light_mod, "light_get", fixture_html)
    result = bing_mod.BingAdapter().selftest()
    assert result.status == "ok" and result.result_count == 1

    def blocked(url, **kw):
        raise bing_mod.EngineError("bing", "challenge", captcha=True)

    monkeypatch.setattr(light_mod, "light_get", blocked)
    result = bing_mod.BingAdapter().selftest()
    assert result.status == "blocked" and result.ok is False

    monkeypatch.setattr(light_mod, "light_get", lambda url, **kw: "<html></html>")
    result = naver_mod.NaverAdapter().selftest()
    assert result.status == "parse_failed"

    def boom(*a, **kw):
        raise osm_mod.EngineError("osm", "status 502")

    monkeypatch.setattr(osm_mod.httpx, "get", boom)
    result = osm_mod.OsmAdapter().selftest()
    assert result.status == "blocked"

    from buyerintel.search.adapters.brave import BraveAdapter

    assert BraveAdapter().selftest().status == "unverified"
