"""Bing adapter (04_M9 s8.2, task M9.5.4a).

Fixture: tests/fixtures/search/bing.html (light HTTP, captured
2026-11-28). The official Bing Web Search API was retired by Microsoft
(verified per the spec's note) - HTML only. Bing wraps result links in
/ck/a redirects with a base64url `u=a1...` parameter; the parser resolves
them to the real target URL. Parsed only from the saved fixture (R3).
"""

from __future__ import annotations

import base64
from html import unescape
from urllib.parse import parse_qs, quote, urlsplit

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

QUERY_URL = "https://www.bing.com/search?q={query}&count={count}"


def decode_bing_url(href: str) -> str | None:
    """Resolve a Bing /ck/a redirect to the real target URL."""
    href = unescape(href or "")
    if "/ck/a" not in href:
        return href or None
    query = parse_qs(urlsplit(href).query)
    u = (query.get("u") or [""])[0]
    if not u.startswith("a1"):
        return None
    raw = u[2:]
    raw += "=" * (-len(raw) % 4)
    try:
        return base64.urlsafe_b64decode(raw).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001 - a broken redirect is dropped
        return None


def parse_results(html: str, *, engine: str = "bing") -> list[SearchResult]:
    """The organic results: li.b_algo -> h2>a title + resolved href +
    .b_caption caption text. Written from the saved fixture only."""
    from lxml import html as lh

    tree = lh.fromstring(html)
    out: list[SearchResult] = []
    seen: set[str] = set()
    for _rank, block in enumerate(tree.xpath("//li[contains(@class,'b_algo')]"), start=1):
        anchors = block.xpath(".//h2//a/@href")
        titles = block.xpath(".//h2//a//text()")
        if not anchors or not titles:
            continue
        url = decode_bing_url(anchors[0])
        title = " ".join(" ".join(titles).split())
        if not url or not title or url in seen:
            continue
        seen.add(url)
        snippet = " ".join(
            " ".join(block.xpath(".//*[contains(@class,'b_caption')]//p//text()")).split()
        )
        out.append(
            SearchResult(engine=engine, title=title, url=url, snippet=snippet, rank=len(out) + 1)
        )
    return out


def search_text(query: str, *, max_results: int) -> list[SearchResult]:
    """Light HTTP (Fetcher.get per s8.2) + the fixture-built parser."""
    from buyerintel.search.adapters import light

    html = light.light_get(QUERY_URL.format(query=quote(query), count=max(max_results, 10)))
    return parse_results(html)[:max_results]


class BingAdapter:
    """s8.1 contract object for the bing engine."""

    name = "bing"

    def search(self, q: EngineQuery) -> list[SearchResult]:
        try:
            return search_text(q.text, max_results=q.max_results)
        except EngineError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EngineError(self.name, str(exc)) from exc

    def selftest(self) -> SelftestResult:
        try:
            rows = search_text("buyerintel selftest", max_results=1)
        except EngineError as exc:
            return SelftestResult(engine=self.name, ok=False, detail=f"blocked: {exc}")
        except Exception as exc:  # noqa: BLE001
            return SelftestResult(engine=self.name, ok=False, detail=str(exc)[:200])
        return SelftestResult(
            engine=self.name,
            ok=bool(rows),
            detail="live query returned results" if rows else "no results",
        )
