"""Adapter package and registry (04_M9 s8.1, task M9.5.1).

`ADAPTERS` maps engine -> the NAME of the router's module-level search
function, exactly the shape `SearchRouter._call_adapter` has always
resolved via `globals()[...]` - keeping it lets existing tests keep
monkeypatching adapters by name on the router module, and the router
imports this dict (the old name lives on as an import, per s8.1).

The s8.1 contract objects (`EngineAdapter` implementations) are the
`*_Adapter` classes below; `ADAPTER_CLASSES`/`get_adapter` hand them
out (used by the self-test, s8.7).
"""

from __future__ import annotations

from buyerintel.search.adapters.base import (
    EngineAdapter,
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)
from buyerintel.search.adapters.duckduckgo import DuckDuckGoAdapter
from buyerintel.search.adapters.google import GoogleCSEAdapter
from buyerintel.search.adapters.searxng import SearxngAdapter

# engine -> router module-level function name (compat shape, see above)
ADAPTERS = {
    "duckduckgo": "_ddgs_search",
    "google": "_google_cse_search",
    "searxng": "_searxng_search",
}

# the s8.1 contract registry
ADAPTER_CLASSES: dict[str, type] = {
    DuckDuckGoAdapter.name: DuckDuckGoAdapter,
    GoogleCSEAdapter.name: GoogleCSEAdapter,
    SearxngAdapter.name: SearxngAdapter,
}


def get_adapter(engine: str):
    """A fresh adapter instance for the engine, or None if unregistered."""
    cls = ADAPTER_CLASSES.get(engine)
    return cls() if cls is not None else None


__all__ = [
    "ADAPTERS",
    "ADAPTER_CLASSES",
    "EngineAdapter",
    "EngineError",
    "EngineQuery",
    "SearchResult",
    "SelftestResult",
    "get_adapter",
]
