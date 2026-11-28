"""Light HTTP for search-engine adapters (04_M9 s8.2, task M9.5.4).

s8.2's method order per engine: official API if a key exists, then light
HTTP ("Fetcher.get"), then the browser rung. The fixtures for M9.5.4 were
captured with exactly this helper: one polite request, browser-identifying
(scrapling's curl_cffi impersonation, which is what the search engines
accept; a bot UA gets consent/challenge walls), and `looks_blocked`
(inherited from the fetch ladder) decides whether the page is a challenge.
"""

from __future__ import annotations

from buyerintel.search.adapters.base import EngineError


def light_get(url: str, *, timeout: float = 25.0) -> str:
    """One polite light-HTTP GET; raises EngineError on block or failure."""
    from buyerintel.enrich.fetch import looks_blocked

    try:
        from scrapling.fetchers import Fetcher

        page = Fetcher.get(url, timeout=timeout)
        html = page.html_content if hasattr(page, "html_content") else str(page)
        status = page.status if hasattr(page, "status") else None
        final_url = str(page.url) if hasattr(page, "url") else ""
    except EngineError:
        raise
    except Exception:  # noqa: BLE001 - any failure is a block signal
        # scrapling unavailable or network error: fall back to plain httpx
        # with a browser-identifying UA (the impersonation path's sibling)
        import httpx

        try:
            response = httpx.get(
                url,
                timeout=timeout,
                follow_redirects=True,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 "
                        "Safari/537.36"
                    )
                },
            )
        except httpx.HTTPError as exc2:
            raise EngineError("light", f"network error: {exc2}") from exc2
        html, status, final_url = response.text, response.status_code, str(response.url)

    if looks_blocked(status, html):
        raise EngineError("light", f"blocked (status={status}, final={final_url})", captcha=True)
    # a redirect to a captcha/challenge host is also a block (yandex
    # showcaptchafast, baidu seccaptcha) even when looks_blocked passes
    if any(marker in final_url.lower() for marker in ("captcha", "challenge", "consent", "verify")):
        raise EngineError("light", f"redirected to a challenge page: {final_url}", captcha=True)
    if status is not None and status >= 400:
        raise EngineError("light", f"status {status}")
    return html
