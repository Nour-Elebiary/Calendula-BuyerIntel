"""Fetch escalation ladder (spec 12.1, addendum 4.8).

Per URL: direct httpx (cached, rate-limited) -> Scrapling stealth ->
Scrapling dynamic -> Botasaurus -> FlareSolverr -> CAPTCHA solver.
A rung runs only after the previous one failed with a block, 403 or
challenge page, and every success is cached. Rungs 4-6 are config-flagged
and OFF by default. Solvers and FlareSolverr never touch logged-in sessions
or API calls carrying keys.

Cache: rows in `search_cache` with engine="ladder", storing the HTML and
the rung that produced it.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.config import load_yaml
from buyerintel.db.models import SearchCache

USER_AGENT = "Calendula-BuyerIntel/0.1 (local personal research)"

# Markers that the response is a bot-challenge page rather than real content.
CHALLENGE_MARKERS = [
    "just a moment",
    "cf-browser-verification",
    "cf_chl_opt",
    "challenge-platform",
    "attention required",
    "checking your browser",
    "captcha-delivery",
]

CACHE_TTL_HOURS = 24 * 7  # fetched pages stay cached for a week

_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)\b.*?</\1>", re.I | re.S)
_TAG_RE = re.compile(r"<[^>]+>")


def _visible_chars(html: str) -> int:
    """Length of the rough visible text: comments, scripts, styles and tags
    stripped, whitespace collapsed (M9.3.3: the 200-JavaScript-shell check).
    """
    text = _TAG_RE.sub("", _SCRIPT_STYLE_RE.sub("", _COMMENT_RE.sub("", html or "")))
    return len(" ".join(text.split()))


class BlockedError(Exception):
    """A rung was blocked (403/429/503, challenge page, or hard failure).

    `permanent=True` marks failures no later rung can fix (e.g. 404: the
    page does not exist) - the ladder aborts instead of escalating.
    """

    def __init__(self, rung: int, message: str, *, captcha: bool = False,
                 permanent: bool = False):
        super().__init__(f"rung {rung}: {message}")
        self.rung = rung
        self.captcha = captcha
        self.permanent = permanent


@dataclass
class FetchResult:
    url: str
    html: str
    rung: int                  # which rung produced the successful fetch
    from_cache: bool = False
    # M10.5.1 (section 10.1): the access client's extended fields - the
    # defaults keep every existing caller and the page cache unchanged.
    attempts: list = field(default_factory=list)   # list[Attempt] (4.3)
    status: int | None = None
    final_url: str | None = None
    cookies: list = field(default_factory=list)

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(self.html.encode("utf-8", "ignore")).hexdigest()


def looks_blocked(status_code: int | None, html: str) -> bool:
    """403/429/503 or a Cloudflare-style challenge page means blocked."""
    if status_code in (403, 429, 503):
        return True
    if status_code is not None and status_code >= 400:
        return False  # a real 404 etc. - the page simply does not exist
    lowered = (html or "")[:4000].lower()
    return any(marker in lowered for marker in CHALLENGE_MARKERS)


def _page_cache_key(url: str) -> str:
    return hashlib.sha256(f"page:{url}".encode()).hexdigest()


def _cache_get(session: Session, url: str) -> FetchResult | None:
    row = session.scalar(
        select(SearchCache).where(SearchCache.cache_key == _page_cache_key(url))
    )
    if row is None or not row.results_json:
        return None
    fetched = row.fetched_at
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=UTC)
    if datetime.now(UTC) - fetched > timedelta(hours=CACHE_TTL_HOURS):
        return None
    data = row.results_json
    return FetchResult(url=url, html=data.get("html") or "", rung=int(data.get("rung") or 1),
                       from_cache=True)


def _cache_put(session: Session, result: FetchResult) -> None:
    key = _page_cache_key(result.url)
    row = session.scalar(select(SearchCache).where(SearchCache.cache_key == key))
    if row is None:
        row = SearchCache(cache_key=key)
        session.add(row)
    row.engine = "ladder"
    row.results_json = {"html": result.html, "rung": result.rung}
    row.fetched_at = datetime.now(UTC)
    session.flush()


# ------------------------------------------------------------------- rungs --
def _rung1_direct(url: str, timeout: float) -> str:
    """Direct httpx with a clear UA and polite timeout."""
    try:
        response = httpx.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout,
                             follow_redirects=True)
    except httpx.HTTPError as exc:
        raise BlockedError(1, f"network error: {exc}") from exc
    if looks_blocked(response.status_code, response.text):
        raise BlockedError(1, f"status {response.status_code} or challenge page")
    if response.status_code >= 400:
        # A 404 etc. is the site saying the page does not exist - no later
        # rung (browser, solver) can fix that.
        raise BlockedError(1, f"status {response.status_code}", permanent=True)
    return response.text


def _rung2_scrapling_stealth(url: str) -> str:
    """Scrapling Fetcher (curl_cffi TLS/impersonation, scrapling >= 0.5)."""
    try:
        from scrapling.fetchers import Fetcher
    except ImportError as exc:
        raise BlockedError(2, f"scrapling fetcher unavailable: {exc}") from exc
    page = Fetcher.get(url)
    html = page.html_content if hasattr(page, "html_content") else str(page)
    status = page.status if hasattr(page, "status") else None
    if looks_blocked(status, html):
        raise BlockedError(2, f"blocked after scrapling fetch (status={status})")
    return html


def _rung3_scrapling_dynamic(url: str, *, page_action=None) -> str:
    """Scrapling StealthyFetcher (Playwright Chromium, scrapling >= 0.5);
    handles JS-rendered pages that plain HTTP cannot see. `page_action`
    (8.2's hook, M10.4.1) is handed the page when given."""
    try:
        from scrapling.fetchers import StealthyFetcher
    except ImportError as exc:
        raise BlockedError(3, f"scrapling stealth unavailable: {exc}") from exc
    try:
        kwargs = {"headless": True, "network_idle": True}
        if page_action is not None:
            kwargs["page_action"] = page_action
        page = StealthyFetcher.fetch(url, **kwargs)
    except Exception as exc:  # noqa: BLE001 - browser failure = blocked
        raise BlockedError(3, f"scrapling stealth failed: {exc}") from exc
    html = page.html_content if hasattr(page, "html_content") else str(page)
    if looks_blocked(page.status if hasattr(page, "status") else None, html):
        raise BlockedError(3, "challenge page after stealth fetch")
    return html


def _rung4_botasaurus(url: str) -> str:
    """Botasaurus anti-bot browser (ADD-014). Flag-gated, off by default."""
    try:
        from botasaurus.browser import browser
    except ImportError as exc:
        raise BlockedError(4, f"botasaurus unavailable: {exc}") from exc

    def scrape(driver, _):
        return driver.page_html

    data = browser(scrape, url)
    html = data if isinstance(data, str) else str(data)
    if looks_blocked(None, html):
        raise BlockedError(4, "challenge page after botasaurus fetch")
    return html


def _rung5_flaresolverr(url: str) -> str:
    """FlareSolverr adapter (ADD-010). Flag-gated, off by default."""
    from buyerintel.enrich.challenges import FlareSolverrError, flaresolverr_fetch

    try:
        solution = flaresolverr_fetch(url)
    except FlareSolverrError as exc:
        raise BlockedError(5, str(exc)) from exc
    if not solution:
        raise BlockedError(5, "flaresolverr returned no solution")
    # BUG B9 (05_M10 10.4): the page is solution['response'] - the old
    # code read solution['html'], which the documented shape has no
    # key for, and returned nothing
    html = solution.get("response") or solution.get("html") or ""
    if looks_blocked(None, html):
        raise BlockedError(5, "challenge page persisted after flaresolverr")
    return html


def _rung6_captcha(url: str) -> str:
    """CAPTCHA solver, last resort (ADD-011). Flag-gated, off by default."""

    # The solver needs the site's challenge key, which we can only extract from
    # the blocked page we already hold; without one, the rung cannot run.
    raise BlockedError(6, "captcha solver requires a challenge key extracted from "
                          "the blocked page; no key present for " + url)


RUNGS = {
    1: ("rung1_direct", None),
    2: ("rung2_scrapling_stealth", "rung2_scrapling_stealth"),
    3: ("rung3_scrapling_dynamic", "rung3_scrapling_dynamic"),
    4: ("rung4_botasaurus", "rung4_botasaurus"),
    5: ("rung5_flaresolverr", "rung5_flaresolverr"),
    6: ("rung6_captcha", "rung6_captcha"),
}


class FetchLadder:
    """Runs the escalation ladder for one URL, with caching and flags."""

    def __init__(self, session: Session, config: dict | None = None):
        self.session = session
        self.cfg = config or load_yaml("enrich.yaml")
        self.ladder = self.cfg.get("ladder") or {}
        network = load_yaml("network.yaml")
        self.timeout = float((network.get("direct") or {}).get("timeout_seconds", 30))

    def _flag(self, rung: int) -> bool:
        if rung == 1:
            return True
        flag = RUNGS[rung][1]
        return bool(self.ladder.get(flag, False))

    def fetch(self, url: str, *,
              min_visible_chars: int | None = None,
              only_rung: int | None = None,
              page_action=None,
              purpose: str | None = None,
              session_key: str | None = None,
              country: str | None = None,
              host_class: str | None = None,
              actions: list | None = None,
              accept=None) -> FetchResult:
        """Cache-first, then rungs in order; a rung runs only after a block.

        Every rung raises `BlockedError` for a block, challenge page, or
        unavailability - that is the signal for the next rung. Config-flagged
        rungs (4-6 off by default) are skipped, not fatal.

        `min_visible_chars` (M9.3.3, default None so every existing caller
        behaves as before): when given and a rung-1 or rung-2 response is a
        200 page whose visible text is shorter, raise BlockedError so the
        next rung - the rung-3 browser - runs (s7.8: a 200 JavaScript shell
        must not end the ladder). Rung 3 IS the browser; it is never
        escalated past.

        `only_rung` (M10.4.1, capture-page/capture-serp): capture what ONE
        rung sees - the target rung runs regardless of the after-block
        escalation rule and its OWN BlockedError propagates (the capture
        metadata records the block). `page_action` (8.2's rung-3 hook):
        passed to the browser rung, which hands it the page (the capture
        tools save the screenshot through it).

        EXTENDED by M10.5.5 (10.1): `purpose`, `session_key`, `country`,
        `host_class`, `actions`, `accept` - the v2 loop's arguments. ANY
        of them given (and no only_rung/page_action) routes the call
        through `AccessClient.get` (the loop of 10.2 over the rungs
        built by build_rungs, with the real picker of 7.3 + 8.3 and the
        proxy feedback report of 7.4); a `Deferred` it raises flows out
        for the job handler to catch. With NONE of them the behavior is
        EXACTLY as before (A8: FetchLadder(session).fetch(url) and every
        existing test keep passing - the old ladder stays the default
        path; the reading is logged in docs/DECISIONS.md).
        """
        if ((purpose or session_key or country or host_class
             or actions or accept)
                and only_rung is None and page_action is None):
            return self._fetch_v2(
                url, min_visible_chars=min_visible_chars, purpose=purpose,
                session_key=session_key, country=country,
                host_class=host_class, actions=actions, accept=accept)
        cached = _cache_get(self.session, url)
        if cached is not None:
            return cached

        blocked = False
        for rung in range(1, 7):
            if not self._flag(rung):
                continue
            if only_rung is not None and rung != only_rung:
                continue
            if only_rung is None and not blocked and rung > 1:
                break  # spec: a rung runs only after the previous one was blocked
            try:
                html = self._run_rung(rung, url, page_action=page_action)
                if (min_visible_chars is not None and rung <= 2
                        and _visible_chars(html) < min_visible_chars):
                    raise BlockedError(
                        rung, f"200 shell: {_visible_chars(html)} visible chars "
                              f"< {min_visible_chars} - escalating to the browser")
                # 9.1: detection runs on EVERY response BEFORE it is
                # cached; a page with a challenge is never cached - it
                # blocks the rung (escalation proceeds; under only_rung
                # the error propagates to the capture tools).
                from buyerintel.access.challenge import (
                    detect,  # lazy: access.types imports this module's BlockedError (A8)
                )

                challenge = detect(url, html=html)
                if challenge is not None:
                    raise BlockedError(
                        rung, f"challenge detected: {challenge.kind} "
                              f"(evidence: {', '.join(challenge.evidence)})",
                        captcha=True)
            except BlockedError as exc:
                if only_rung is not None or exc.permanent:
                    raise  # a forced rung's own error; or page does not exist
                blocked = True
                continue
            result = FetchResult(url=url, html=html, rung=rung)
            _cache_put(self.session, result)
            return result
        raise BlockedError(6, "all enabled rungs blocked for " + url)

    def _fetch_v2(self, url: str, *, min_visible_chars: int | None,
                  purpose: str | None, session_key: str | None,
                  country: str | None, host_class: str | None,
                  actions: list | None, accept) -> FetchResult:
        """10.1: the v2 call goes through AccessClient.get - the loop
        of 10.2 over the rungs built by build_rungs, with the real
        picker (7.3's proxy policy + 8.3's profile pool) and the proxy
        feedback report (7.4). A Deferred it raises flows out for the
        job handler to catch (M10.5.5)."""
        from buyerintel.access.client import (
            DEFAULT_BREAKER_PATH,
            AccessClient,
        )
        from buyerintel.access.config import load_access_config
        from buyerintel.access.pacing import DEFAULT_STATE as DEFAULT_PACING_PATH
        from buyerintel.access.rungs import build_rungs
        from buyerintel.access.selection import (
            make_pick_context,
            make_report,
        )

        config = load_access_config()
        client = AccessClient(
            self.session, config=config,
            rungs=build_rungs(cfg=config, timeout_s=self.timeout),
            pick_context=make_pick_context(self.session, config),
            report=make_report(self.session, config),
            breaker_path=DEFAULT_BREAKER_PATH,
            pacing_path=DEFAULT_PACING_PATH)
        return client.get(url, min_visible_chars=min_visible_chars,
                          purpose=purpose, session_key=session_key,
                          country=country, host_class=host_class,
                          actions=actions, accept=accept)

    def _run_rung(self, rung: int, url: str, *, page_action=None) -> str:
        if rung == 1:
            return _rung1_direct(url, self.timeout)
        if rung == 2:
            return _rung2_scrapling_stealth(url)
        if rung == 3:
            # page_action is passed ONLY when given - the existing
            # monkeypatched fakes take (url) only
            if page_action is not None:
                return _rung3_scrapling_dynamic(url, page_action=page_action)
            return _rung3_scrapling_dynamic(url)
        if rung == 4:
            return _rung4_botasaurus(url)
        if rung == 5:
            return _rung5_flaresolverr(url)
        return _rung6_captcha(url)
