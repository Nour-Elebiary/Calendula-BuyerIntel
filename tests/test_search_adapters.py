"""Adapter package + registry (04_M9 s8.1, task M9.5.1).

- EngineQuery / EngineAdapter / SelftestResult: the s8.1 contract.
- SearchResult gains optional rank / display_url / extra fields with
  defaults - existing 4-field construction and cache roundtrips keep
  working.
- The DuckDuckGo adapter lives in search/adapters/duckduckgo.py; the
  router's ADAPTERS dict is an IMPORT from search/adapters and the
  router's module-level functions stay monkeypatchable by name.
"""

from __future__ import annotations

import pytest

from buyerintel.search import adapters as adapters_mod
from buyerintel.search import router as router_mod
from buyerintel.search.adapters import (
    ADAPTER_CLASSES,
    DuckDuckGoAdapter,
    EngineQuery,
    GoogleCSEAdapter,
    SearxngAdapter,
)
from buyerintel.search.adapters.base import SelftestResult
from buyerintel.search.router import EngineError, SearchResult, SearchRouter

# ------------------------------------------------------------- the contract


def test_engine_query_defaults_per_spec():
    q = EngineQuery(text="herb buyer germany")
    assert q.engine_hint == []
    assert q.country is None and q.language is None
    assert q.purpose == "find_companies"
    assert q.max_results == 10


def test_search_result_new_fields_have_defaults_and_roundtrip():
    # the old 4-field construction must keep working unchanged
    r = SearchResult(engine="duckduckgo", title="t", url="u", snippet="s")
    assert r.rank is None and r.display_url == "" and r.extra == {}

    rich = SearchResult(
        engine="google_maps",
        title="n",
        url="u",
        rank=3,
        display_url="maps.example",
        extra={"address": "x", "phone": "y"},
    )
    d = rich.as_dict()
    assert d["rank"] == 3 and d["display_url"] == "maps.example"
    assert d["extra"]["phone"] == "y"
    # cache roundtrip: as_dict -> SearchResult(**dict)
    back = SearchResult(**d)
    assert back == rich


# --------------------------------------------------------- adapter registry


@pytest.fixture()
def fast_router(session, monkeypatch):
    """Router with politeness delays removed (mirrors test_search_router)."""
    monkeypatch.setattr(router_mod.time, "sleep", lambda s: None)
    return SearchRouter(
        session,
        config={
            "engines": {
                "duckduckgo": {"enabled": True},
                "google": {"enabled": True},
                "searxng": {"enabled": True, "url": "http://localhost:9999"},
            },
            "politeness": {"default_delay_s": 0, "jitter_s": 0, "cache_ttl_minutes": 60},
            "escalation": {
                "flaresolverr": {"enabled": False},
                "captcha_solver": {"enabled": False},
            },
        },
    )


def test_adapters_registered_and_router_imports_the_dict():
    assert set(ADAPTER_CLASSES) == {
        "duckduckgo",
        "google",
        "searxng",
        "bing",
        "brave",
        "yandex",
        "baidu",
        "naver",
        "yahoo_japan",
        "osm",
        "google_maps",
    }
    # the router's ADAPTERS is the adapters package's dict (an import)
    assert router_mod.ADAPTERS is adapters_mod.ADAPTERS
    assert set(adapters_mod.ADAPTERS) == {
        "duckduckgo",
        "google",
        "searxng",
        "bing",
        "brave",
        "yandex",
        "baidu",
        "naver",
        "yahoo_japan",
        "osm",
        "google_maps",
    }
    for engine, adapter in ADAPTER_CLASSES.items():
        assert adapter.name == engine
        assert callable(adapter.search) and callable(adapter.selftest)


def test_get_adapter_returns_instances():
    from buyerintel.search.adapters import get_adapter

    adapter = get_adapter("duckduckgo")
    assert isinstance(adapter, DuckDuckGoAdapter)
    assert get_adapter("unknown") is None


def test_router_still_monkeypatches_by_name(fast_router, monkeypatch):
    """Compat: the router resolves the module-level function names in its
    own globals at call time - patching router_mod._ddgs_search works."""
    calls = []

    def fake_ddg(query, *, max_results):
        calls.append(query)
        return [router_mod.SearchResult(engine="duckduckgo", title="t", url="u", snippet="s")]

    monkeypatch.setattr(router_mod, "_ddgs_search", fake_ddg)
    results, _stats = fast_router.search("herb buyer germany")
    fast_router.session.commit()
    assert calls == ["herb buyer germany"]
    assert results[0].engine == "duckduckgo"


# ------------------------------------------------------ the ddg adapter


def test_ddg_adapter_maps_country_to_region(monkeypatch):
    # NOTE: ddgs.DDGS is a lazy-loading proxy (its metaclass instantiates
    # ddgs.ddgs.DDGS), so patching the class attr does not intercept calls;
    # the seam is our own search_text implementation.
    seen = {}

    def fake(query, *, max_results, region=None):
        seen["max_results"], seen["region"] = max_results, region
        return [SearchResult(engine="duckduckgo", title="t", url="https://x.example")]

    monkeypatch.setattr("buyerintel.search.adapters.duckduckgo.search_text", fake)

    # a country that maps -> region passed per country (s8.2)
    out = DuckDuckGoAdapter().search(EngineQuery(text="herbs", country="DEU"))
    assert len(out) == 1 and out[0].engine == "duckduckgo"
    assert seen["region"] == "de-de"
    assert seen["max_results"] == 10

    # no country -> today's exact behavior (no region argument)
    seen.clear()
    DuckDuckGoAdapter().search(EngineQuery(text="herbs"))
    assert seen["region"] is None


def test_ddg_adapter_selftest(monkeypatch):
    monkeypatch.setattr(
        "buyerintel.search.adapters.duckduckgo.search_text",
        lambda query, *, max_results, region=None: [
            SearchResult(engine="duckduckgo", title="t", url="u")
        ],
    )
    result = DuckDuckGoAdapter().selftest()
    assert isinstance(result, SelftestResult)
    assert result.ok is True and result.engine == "duckduckgo"

    def boom(query, *, max_results, region=None):
        raise RuntimeError("down")

    monkeypatch.setattr("buyerintel.search.adapters.duckduckgo.search_text", boom)
    assert DuckDuckGoAdapter().selftest().ok is False


# ------------------------------------------------ google / searx adapters


def test_google_adapter_without_keys_raises_engine_error():
    with pytest.raises(EngineError):
        GoogleCSEAdapter().search(EngineQuery(text="q"))
    result = GoogleCSEAdapter().selftest()
    assert result.ok is False
    assert "key" in result.detail.lower()


def test_searxng_adapter_without_url_raises_engine_error(monkeypatch):
    """No configured url = an honest error (search raises, selftest
    reports ok=False). The url is faked empty - the real yaml now
    carries the owner's local instance (the 2026-12-04 adoption)."""
    from buyerintel.config import load_yaml as real_load

    def fake_load(name):
        base = real_load(name)
        if name == "engines.yaml":
            base["engines"]["searxng"] = {"enabled": True, "url": ""}
        return base

    monkeypatch.setattr("buyerintel.config.load_yaml", fake_load)
    with pytest.raises(EngineError):
        SearxngAdapter().search(EngineQuery(text="q"))
    assert SearxngAdapter().selftest().ok is False
