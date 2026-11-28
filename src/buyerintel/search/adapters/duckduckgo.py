"""DuckDuckGo adapter (04_M9 s8.1 + s8.2, task M9.5.1).

The implementation moves here from search/router.py unchanged; the
router keeps a thin `_ddgs_search` wrapper so tests can keep
monkeypatching it by name. New per s8.2: the `region` argument is
passed per country when one maps (`ddgs` wants region-language codes
like 'de-de'; without a mapping today's exact behavior is kept).
"""

from __future__ import annotations

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)


def search_text(query: str, *, max_results: int, region: str | None = None) -> list[SearchResult]:
    """DuckDuckGo via the ddgs library (light rate)."""
    from ddgs import DDGS

    out: list[SearchResult] = []
    with DDGS() as ddgs:
        kwargs: dict = {"max_results": max_results}
        if region:
            kwargs["region"] = region
        for row in ddgs.text(query, **kwargs):
            out.append(
                SearchResult(
                    engine="duckduckgo",
                    title=row.get("title") or "",
                    url=row.get("href") or row.get("link") or "",
                    snippet=row.get("body") or "",
                )
            )
    return out


def _region_for(country: str | None) -> str | None:
    """s8.2: region-language code per country, or None (keep default)."""
    if not country:
        return None
    from buyerintel.intake.normalize import country_to_iso2

    iso2 = country_to_iso2(country)
    return f"{iso2.lower()}-{iso2.lower()}" if iso2 else None


class DuckDuckGoAdapter:
    """s8.1 contract object for the duckduckgo engine."""

    name = "duckduckgo"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        try:
            return search_text(q.text, max_results=q.max_results, region=_region_for(q.country))
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001 - any failure is an EngineError
            raise EngineError(self.name, str(exc), captcha="captcha" in str(exc).lower()) from exc

    def selftest(self) -> SelftestResult:
        try:
            # a query that actually matches documents - a nonsense phrase
            # would report a healthy engine as failing
            rows = search_text("herbs importer", max_results=1)
        except Exception as exc:  # noqa: BLE001
            return SelftestResult(engine=self.name, ok=False, detail=str(exc)[:200])
        return SelftestResult(
            engine=self.name, ok=bool(rows), detail="results" if rows else "no results"
        )
