"""Yahoo! JAPAN adapter (04_M9 s8.2, task M9.5.4g).

Fixture: tests/fixtures/search/yahoo_japan.html (light HTTP, captured
2026-11-28). Organic results are `div.sw-Card.Algo` cards; the title
anchor is `.sw-Card__title a` with the visible title in
`.sw-Card__titleMain`. Queries are in Japanese per the spec (the
planner's job).
"""

from __future__ import annotations

from urllib.parse import quote

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

QUERY_URL = "https://search.yahoo.co.jp/search?p={query}"

YAHOO_HOSTS = ("yahoo.co.jp", "yahoo.com", "yimg.jp")


def parse_results(html: str, *, engine: str = "yahoo_japan") -> list[SearchResult]:
    """The sw-Card Algo result cards, written from the saved fixture only."""
    from lxml import html as lh

    tree = lh.fromstring(html)
    out: list[SearchResult] = []
    seen: set[str] = set()
    for card in tree.xpath("//div[contains(@class,'sw-Card') and contains(@class,'Algo')]"):
        anchors = card.xpath(".//div[contains(@class,'sw-Card__title')]//a/@href")
        titles = card.xpath(".//h3[contains(@class,'sw-Card__titleMain')]//text()")
        if not anchors:
            continue
        href = anchors[0]
        if not href.startswith(("http://", "https://")):
            continue
        from urllib.parse import urlsplit

        host = urlsplit(href).hostname or ""
        if any(host == h or host.endswith(f".{h}") for h in YAHOO_HOSTS):
            continue
        title = " ".join(" ".join(titles).split())
        if not title or href in seen:
            continue
        seen.add(href)
        out.append(SearchResult(engine=engine, title=title, url=href, rank=len(out) + 1))
    return out


def search_text(query: str, *, max_results: int) -> list[SearchResult]:
    from buyerintel.search.adapters import light

    html = light.light_get(QUERY_URL.format(query=quote(query)))
    return parse_results(html)[:max_results]


class YahooJapanAdapter:
    """s8.1 contract object for the yahoo_japan engine."""

    name = "yahoo_japan"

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
