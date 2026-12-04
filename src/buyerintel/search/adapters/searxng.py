"""SearXNG adapter (04_M9 s8.1 + s8.2, task M9.5.1; the owner's
adoption, 2026-12-04: the open slot is OPEN - enabled with the owner's
local instance).

Self-hosted SearXNG aggregates ~261 search engines behind one JSON
interface - no key, no cost; the rung's only limits are the upstream
engines' treatment of the instance's IP (they can CAPTCHA it - the
instance manages its own per-engine suspensions, `unresponsive_engines`
tells which failed and why).

The upgrade over the M9 shape: the `language` param flows (the
regional queries), the response's documented fields are parsed
(title/url/content/engines/score - the provenance engines go into the
SearchResult's extra), and the instance's refusals are honest
EngineErrors (403 = json format disabled in settings.yml, 429 = the
limiter) which the router records and moves past - never a crash.

A7: the tests fake the JSON from the DOCUMENTED response shape
(docs.searxng.org Search API, fetched 2026-12-04 - the capture-log row).
"""

from __future__ import annotations

import logging

import httpx

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

log = logging.getLogger(__name__)


def searxng_search(query: str, *, max_results: int, config: dict,
                   language: str | None = None) -> list[SearchResult]:
    """Self-hosted SearXNG aggregating engines behind one JSON interface."""
    base = (config.get("url") or "").rstrip("/")
    if not base:
        raise EngineError("searxng", "no searxng url configured")
    params: dict = {"q": query, "format": "json"}
    if language:
        params["language"] = language
    try:
        response = httpx.get(f"{base}/search", params=params, timeout=20)
        response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        raise EngineError(
            "searxng",
            f"instance refused: HTTP {exc.response.status_code} "
            f"(403 = json format disabled in the instance's settings.yml; "
            f"429 = the limiter)",
            captcha=False) from exc
    except httpx.HTTPError as exc:
        raise EngineError("searxng", f"instance unreachable: {exc}",
                          captcha=False) from exc
    rows = response.json().get("results") or []
    return [
        SearchResult(
            engine="searxng",
            title=r.get("title") or "",
            url=r.get("url") or "",
            snippet=r.get("content") or "",
            extra={"engines": r.get("engines") or []}
            if r.get("engines") else {},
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
            return searxng_search(q.text, max_results=q.max_results,
                                  config=config, language=q.language)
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
