"""Google Programmable Search adapter (04_M9 s8.1 + s8.2, task M9.5.1).

Implementation moved from search/router.py unchanged (official API
first, free quota; needs `google_cse_api_key` + `google_cse_id`).
"""

from __future__ import annotations

import httpx

from buyerintel.config import load_secrets
from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)


def google_cse_search(query: str, *, max_results: int, config: dict) -> list[SearchResult]:
    """Google Programmable Search (official free quota first, per spec)."""
    secrets = load_secrets()
    api_key = secrets.get("google_cse_api_key") or secrets.get("GOOGLE_CSE_API_KEY")
    cse_id = secrets.get("google_cse_id") or secrets.get("GOOGLE_CSE_ID")
    if not api_key or not cse_id:
        raise EngineError("google", "no Programmable Search key/ID configured")
    params = {"key": api_key, "cx": cse_id, "q": query, "num": min(max_results, 10)}
    if config.get("gl"):
        params["gl"] = config["gl"]
    if config.get("hl"):
        params["hl"] = config["hl"]
    response = httpx.get("https://www.googleapis.com/customsearch/v1", params=params, timeout=20)
    if response.status_code in (403, 429):
        raise EngineError("google", f"quota/status {response.status_code}")
    response.raise_for_status()
    items = response.json().get("items") or []
    return [
        SearchResult(
            engine="google",
            title=i.get("title") or "",
            url=i.get("link") or "",
            snippet=i.get("snippet") or "",
        )
        for i in items[:max_results]
    ]


class GoogleCSEAdapter:
    """s8.1 contract object for the google engine."""

    name = "google"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        cfg = {"gl": q.country, "hl": q.language} if (q.country or q.language) else {}
        try:
            return google_cse_search(q.text, max_results=q.max_results, config=cfg)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(self.name, str(exc), captcha="captcha" in str(exc).lower()) from exc

    @staticmethod
    def _has_keys() -> bool:
        secrets = load_secrets()
        return bool(
            (secrets.get("google_cse_api_key") or secrets.get("GOOGLE_CSE_API_KEY"))
            and (secrets.get("google_cse_id") or secrets.get("GOOGLE_CSE_ID"))
        )

    def selftest(self) -> SelftestResult:
        """Key/ID presence only - a live query would spend the free quota."""
        has = self._has_keys()
        detail = (
            "key+id configured"
            if has
            else (
                "no Programmable Search key/ID configured; "
                "HTML fallback unverified (no response fixture, R3)"
            )
        )
        return SelftestResult(
            engine=self.name,
            ok=has,
            detail=detail,
            status="ok" if has else "unverified",
        )
