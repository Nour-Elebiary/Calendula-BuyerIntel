"""Adapter contract (04_M9 s8.1, task M9.5.1).

`EngineQuery` is the adapter-facing query (separate from - and never
redefining - `search/querygen.py::SearchQuery`, which the router uses
today). `EngineAdapter` is the protocol every engine adapter satisfies.
`SearchResult` lives here so adapters and the router share ONE class;
the router re-exports it (and `EngineError`) so existing imports keep
working.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable


@dataclass
class EngineQuery:
    """One query as an adapter receives it (s8.1)."""

    text: str
    engine_hint: list[str] = field(default_factory=list)
    country: str | None = None  # ISO-3 or the stored format
    language: str | None = None  # 'en', 'zh', 'ru', 'ko', 'ja', ...
    purpose: str = "find_companies"  # find_companies|find_sources|find_domain|find_people|maps
    max_results: int = 10


@dataclass
class SelftestResult:
    """Outcome of `EngineAdapter.selftest()`.

    s8.7 (M9.5.6): `status` is the truthful vocabulary the
    `search-selftest` command reports - one of ok / blocked /
    parse_failed / unverified ("" = derive from `ok`).
    """

    engine: str
    ok: bool
    detail: str = ""
    status: str = ""
    result_count: int = 0


@dataclass
class SearchResult:
    """One search result (the router's cache unit).

    New in M9 (s8.1): rank / display_url / extra - all defaulted, so
    existing 4-field construction and cached rows keep deserializing.
    Map-result fields (name, address, phone, website, rating, category)
    go into `extra`.
    """

    engine: str
    title: str
    url: str
    snippet: str = ""
    rank: int | None = None
    display_url: str = ""
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "engine": self.engine,
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "rank": self.rank,
            "display_url": self.display_url,
            "extra": self.extra,
        }


class EngineError(Exception):
    """Engine failed (block, captcha, outage)."""

    def __init__(self, engine: str, message: str, *, captcha: bool = False):
        super().__init__(f"{engine}: {message}")
        self.engine = engine
        self.captcha = captcha


@runtime_checkable
class EngineAdapter(Protocol):
    """s8.1: what every engine adapter must satisfy."""

    name: str

    def search(self, q: EngineQuery) -> list[SearchResult]:
        """Run one query; raises EngineError on failure."""
        ...

    def selftest(self) -> SelftestResult:
        """A cheap reachability/health check (s8.7)."""
        ...
