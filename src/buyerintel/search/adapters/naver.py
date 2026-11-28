"""Naver adapter (04_M9 s8.2, task M9.5.4f).

Fixture: tests/fixtures/search/naver.html (light HTTP, captured
2026-11-28). Result titles are the anchors with `data-nlog-area` matching
`urB_*.w.link`; queries are in Korean per the spec (the planner's job) -
the adapter sends whatever text it gets.
"""

from __future__ import annotations

import re
from urllib.parse import quote, urlsplit

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

QUERY_URL = "https://search.naver.com/search.naver?query={query}"

# naver-hosted links are navigation, not results
NAVER_HOSTS = ("naver.com", "naver.net", "pstatic.net")
NEW_WINDOW_MARKER = "새 창 열림"


def parse_results(html: str, *, engine: str = "naver") -> list[SearchResult]:
    """The web-result title anchors, written from the saved fixture only."""
    from lxml import html as lh

    tree = lh.fromstring(html)
    out: list[SearchResult] = []
    seen: set[str] = set()
    for anchor in tree.xpath("//a[@data-nlog-area]"):
        area = anchor.get("data-nlog-area") or ""
        if not re.match(r"urB_\w+\.w\.link$", area):
            continue
        href = anchor.get("href") or ""
        host = urlsplit(href).hostname or ""
        if not href.startswith(("http://", "https://")) or any(
            host == h or host.endswith(f".{h}") for h in NAVER_HOSTS
        ):
            continue
        title = " ".join(" ".join(anchor.text_content().split()))
        title = title.replace(NEW_WINDOW_MARKER, "").strip()
        if not title or href in seen:
            continue
        seen.add(href)
        out.append(SearchResult(engine=engine, title=title, url=href, rank=len(out) + 1))
    return out


def search_text(query: str, *, max_results: int) -> list[SearchResult]:
    from buyerintel.search.adapters import light

    html = light.light_get(QUERY_URL.format(query=quote(query)))
    return parse_results(html)[:max_results]


class NaverAdapter:
    """s8.1 contract object for the naver engine."""

    name = "naver"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        try:
            return search_text(q.text, max_results=q.max_results)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(self.name, str(exc)) from exc

    def selftest(self) -> SelftestResult:
        try:
            rows = search_text("herbs", max_results=1)
        except EngineError as exc:
            return SelftestResult(engine=self.name, ok=False, detail=f"blocked: {exc}")
        except Exception as exc:  # noqa: BLE001
            return SelftestResult(engine=self.name, ok=False, detail=str(exc)[:200])
        return SelftestResult(
            engine=self.name,
            ok=bool(rows),
            detail="live query returned results" if rows else "no results",
        )
