"""SearXNG adapter (04_M9 s8.1 + s8.2, task M9.5.1).

Implementation moved from search/router.py unchanged (self-hosted meta
search behind one JSON interface; disabled by default).
"""

from __future__ import annotations

import httpx

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)


def searxng_search(query: str, *, max_results: int, config: dict) -> list[SearchResult]:
    """Self-hosted SearXNG aggregating engines behind one JSON interface."""
    base = (config.get("url") or "").rstrip("/")
    if not base:
        raise EngineError("searxng", "no searxng url configured")
    response = httpx.get(f"{base}/search", params={"q": query, "format": "json"}, timeout=20)
    response.raise_for_status()
    rows = response.json().get("results") or []
    return [
        SearchResult(
            engine="searxng",
            title=r.get("title") or "",
            url=r.get("url") or "",
            snippet=r.get("content") or "",
        )
        for r in rows[:max_results]
    ]


class SearxngAdapter:
    """s8.1 contract object for the searxng engine."""

    name = "searxng"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        from buyerintel.config import load_yaml

        config = {
            "url": ((load_yaml("engines.yaml").get("engines") or {}).get("searxng") or {}).get(
                "url"
            )
        }
        try:
            return searxng_search(q.text, max_results=q.max_results, config=config)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(self.name, str(exc), captcha="captcha" in str(exc).lower()) from exc

    def selftest(self) -> SelftestResult:
        """URL presence only - the instance may be down; probing is the
        live `search-selftest` command's job (s8.7)."""
        from buyerintel.config import load_yaml

        base = ((load_yaml("engines.yaml").get("engines") or {}).get("searxng") or {}).get("url")
        return SelftestResult(
            engine=self.name,
            ok=bool(base),
            detail="url configured" if base else "no searxng url configured",
        )
