"""Adapter package and registry (04_M9 s8.1, tasks M9.5.1 + M9.5.4).

`ADAPTERS` maps engine -> the NAME of the router's module-level search
function, exactly the shape `SearchRouter._call_adapter` has always
resolved via `globals()[...]` - keeping it lets existing tests keep
monkeypatching adapters by name on the router module, and the router
imports this dict (the old name lives on as an import, per s8.1).

The s8.1 contract objects (the `EngineAdapter` implementations) are the
`*Adapter` classes below; `ADAPTER_CLASSES`/`get_adapter` hand them out
(used by the `search-selftest` command, s8.7).

Verified engines (live-captured fixtures, M9.5.4 + M9.5.5): bing, naver,
yahoo_japan, osm (+ duckduckgo via the ddgs library). Unverified (registered,
disabled, truthful `unverified` selftests - no parsers invented, R3):
google (HTML fallback; API needs keys), brave, yandex, baidu, google_maps.
"""

from __future__ import annotations

from buyerintel.search.adapters.baidu import BaiduAdapter
from buyerintel.search.adapters.base import (
    EngineAdapter,
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)
from buyerintel.search.adapters.bing import BingAdapter
from buyerintel.search.adapters.brave import BraveAdapter
from buyerintel.search.adapters.duckduckgo import DuckDuckGoAdapter
from buyerintel.search.adapters.google import GoogleCSEAdapter
from buyerintel.search.adapters.google_maps import GoogleMapsAdapter
from buyerintel.search.adapters.naver import NaverAdapter
from buyerintel.search.adapters.osm import OsmAdapter
from buyerintel.search.adapters.searxng import SearxngAdapter
from buyerintel.search.adapters.yahoo_japan import YahooJapanAdapter
from buyerintel.search.adapters.yandex import YandexAdapter

# engine -> router module-level function name (compat shape, see above)
ADAPTERS = {
    "duckduckgo": "_ddgs_search",
    "google": "_google_cse_search",
    "searxng": "_searxng_search",
    "bing": "_bing_search",
    "brave": "_brave_search",
    "yandex": "_yandex_search",
    "baidu": "_baidu_search",
    "naver": "_naver_search",
    "yahoo_japan": "_yahoo_japan_search",
    "osm": "_osm_search",
    "google_maps": "_google_maps_search",
}

# the s8.1 contract registry
ADAPTER_CLASSES: dict[str, type] = {
    cls.name: cls
    for cls in (
        DuckDuckGoAdapter,
        GoogleCSEAdapter,
        SearxngAdapter,
        BingAdapter,
        BraveAdapter,
        YandexAdapter,
        BaiduAdapter,
        NaverAdapter,
        YahooJapanAdapter,
        OsmAdapter,
        GoogleMapsAdapter,
    )
}

# engines whose adapters were written from live-captured fixtures
# (osm: real Nominatim+Overpass fixtures, M9.5.5; its maps results are
# IntakeRows via OsmAdapter.rows; google_maps: the LIVE feed + place
# fixtures captured by the camoufox rung 2026-12-06, M10.8.5)
VERIFIED = ("duckduckgo", "bing", "naver", "yahoo_japan", "osm",
            "google_maps")


def get_adapter(engine: str):
    """A fresh adapter instance for the engine, or None if unregistered."""
    cls = ADAPTER_CLASSES.get(engine)
    return cls() if cls is not None else None


__all__ = [
    "ADAPTERS",
    "ADAPTER_CLASSES",
    "VERIFIED",
    "EngineAdapter",
    "EngineError",
    "EngineQuery",
    "SearchResult",
    "SelftestResult",
    "get_adapter",
    "BaiduAdapter",
    "BingAdapter",
    "BraveAdapter",
    "DuckDuckGoAdapter",
    "GoogleCSEAdapter",
    "NaverAdapter",
    "SearxngAdapter",
    "YahooJapanAdapter",
    "YandexAdapter",
]
