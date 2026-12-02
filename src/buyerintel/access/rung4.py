"""access/rung4.py - rung 4, the botasaurus browser (05_M10 section
10.5 + 10.3's rung-4 row, task M10.5.3).

botasaurus 4.0.97 is an OPTIONAL dependency (pyproject's `stealth`
extra, `uv add --optional stealth botasaurus` - pre-approved by the
spec) and imports on the owner's Windows 10 / Python 3.12 (verified
2026-12-02). The rung is imported lazily by rungs.build_rungs, so a
machine without the extra is unaffected - the rung then reports
`unavailable: botasaurus not installed` (10.5).

The browser API is taken from botasaurus's OWN documentation (the
README opened 2026-12-02) and the decorator's signature (inspected,
same day) - no guessed arguments:

- `@browser(proxy=..., user_agent=..., headless=..., output=None,
  raise_exception=True, create_error_logs=False)`: the proxy takes the
  FULL credential URL form verbatim ("http://user:pass@host:port"); the
  proxy/user_agent defaults are None (= the option off); `output=None`
  saves no files (the README's Disable Output section); `raise_
  exception=True` makes failures propagate (the M10.5.1 loop then
  records the attempt and escalates); `create_error_logs=False` avoids
  botasaurus's own error-log files; max_retry stays the default (no
  retry - the M10.5.1 loop owns retries).
- the scrape function receives `driver: Driver, data` and returns
  `driver.page_html` (a property).
- botasaurus launches GOOGLE CHROME; when it is missing but BRAVE is
  installed (the owner's machine), the run is retried through Brave
  via the decorator's `chrome_executable_path` option
  (browser_decorator.py:44) - verified LIVE on localhost (2026-12-02,
  this capture log): Brave launches headless, driver.get navigates,
  page_html carries the page. The -m browser test still skips when
  NEITHER browser can launch.

NO profile mapping: botasaurus's `profile=` names Chrome profiles
(100 MB each, the README's warning) - mapping Calendula's 8.4 profile
dirs onto them is not documented; the proxy and user agent are passed
per 8.2 and the session state stays in session_state (8.4). No secrets
in any log (rule A3): the raw proxy URL travels only inside the
factory call.
"""
from __future__ import annotations

import logging
import os

from buyerintel.access.plumbing import rung4_kwargs
from buyerintel.enrich.fetch import BlockedError

log = logging.getLogger(__name__)


def _require_botasaurus() -> None:
    """10.5: the availability check - a missing extra is a TECHNICAL
    skip, reported with its reason (the M10.5.1 loop records the note
    and escalates to rung 5; the ladder is unaffected)."""
    try:
        from botasaurus.browser import Driver, browser  # noqa: F401
    except ImportError as exc:
        raise BlockedError(4, "unavailable: botasaurus not installed") \
            from exc


def _brave_executable() -> str | None:
    """Brave's standard Windows install paths (the owner's machine has
    Brave under %LOCALAPPDATA% - verified 2026-12-02). Brave is a
    Chromium browser and drives botasaurus's automation fine."""
    candidates = [
        os.path.expandvars(
            r"%ProgramFiles%\BraveSoftware\Brave-Browser\Application"
            r"\brave.exe"),
        os.path.expandvars(
            r"%ProgramFiles(x86)%\BraveSoftware\Brave-Browser"
            r"\Application\brave.exe"),
        os.path.expandvars(
            r"%LOCALAPPDATA%\BraveSoftware\Brave-Browser\Application"
            r"\brave.exe"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            return path
    return None


def _real_factory(url: str, *, proxy: str | None = None,
                  user_agent: str | None = None, headless: bool = True,
                  executable_path: str | None = None) -> str:
    """The real botasaurus run: the @browser decorator with the
    documented options, built per call (the proxy varies per ctx).
    Driver.page_html is the page's HTML (a property, inspected);
    chrome_executable_path is botasaurus's documented option for a
    custom Chromium executable (browser_decorator.py:44)."""
    from botasaurus.browser import Driver, browser

    options = dict(proxy=proxy, user_agent=user_agent, headless=headless,
                   output=None, raise_exception=True,
                   create_error_logs=False)
    if executable_path:
        options["chrome_executable_path"] = executable_path

    @browser(**options)
    def _fetch(driver: Driver, data):
        driver.get(data)
        return driver.page_html

    result = _fetch(url)
    return result if isinstance(result, str) else str(result)


def _chrome_then_brave(url: str, *, proxy: str | None = None,
                       user_agent: str | None = None,
                       headless: bool = True) -> str:
    """botasaurus targets GOOGLE CHROME; when it is missing but Brave is
    installed, the run is retried through Brave via
    chrome_executable_path (verified LIVE on this machine, 2026-12-02:
    Brave launches headless, driver.get navigates, page_html carries
    the page - the probe is in docs/M10_CAPTURE_LOG.md). Google Chrome
    is tried first (botasaurus's anti-detect is tuned for it); any
    other error propagates untouched."""
    try:
        return _real_factory(url, proxy=proxy, user_agent=user_agent,
                             headless=headless)
    except FileNotFoundError as exc:
        if "chrome" not in str(exc).lower():
            raise
        brave = _brave_executable()
        if brave is None:
            raise
        log.info("no Google Chrome - rung 4 uses the installed Brave")
        return _real_factory(url, proxy=proxy, user_agent=user_agent,
                             headless=headless, executable_path=brave)


def rung4(url: str, ctx, *, browser_factory=None,
          headless: bool = True):
    """10.3 rung 4: fn(url, ctx) -> RungResponse - the M10.5.1 client's
    contract. The headless override: the client's headed retry (8.4's
    auto semantics) arrives as ctx.headless=False."""
    profile = ctx.profile or {}
    kwargs, note = rung4_kwargs(profile, proxy_url=ctx.proxy_url)
    if browser_factory is None:
        _require_botasaurus()
        browser_factory = _chrome_then_brave
    effective_headless = (ctx.headless if isinstance(ctx.headless, bool)
                          else headless)
    try:
        html = browser_factory(url, headless=effective_headless, **kwargs)
    except BlockedError:
        raise
    except Exception as exc:   # noqa: BLE001 - the client records + escalates
        raise BlockedError(4, f"botasaurus failed: {exc}") from exc
    from buyerintel.access.client import RungResponse

    return RungResponse(html=html, status=None, notes=[note] if note
                        else [])
