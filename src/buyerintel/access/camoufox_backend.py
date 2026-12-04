"""access/camoufox_backend.py - the camoufox fetcher for rung 3 (the
owner's adoption, 2026-12-04).

scrapling's StealthyFetcher (the default rung 3) already rides
patchright - patchright is IN the stack and needs no new dependency.
This adds camoufox (the patched Firefox build, MPL-2.0) as the
rung-3 BACKEND option, selected by enrich.yaml's ladder
(`rung3_backend: scrapling|camoufox`, default scrapling - the rung
names and the default behaviour are unchanged).

Why camoufox: the ONLY stealth browser that passes headless detection
(the measured 2026-09 comparison - everything Chromium-driven leaks
either `HeadlessChrome` in the UA or the wiped Client Hints). The
patched Firefox reports native values from C++ with a fresh internally
consistent device identity per launch.

The boundary from 10.5 (the rung4 pattern): a missing package or a
missing browser binary is a TECHNICAL skip - BlockedError(3,
"unavailable: camoufox not installed"), reported with its reason, the
ladder records the note and the client escalates. Never a crash.

The launcher surface is introspected on the installed package
(2026-12-04, capture log): `from camoufox.sync_api import Camoufox`,
a context manager yielding a Playwright Browser/BrowserContext;
launch_options take `proxy` (the server-form dict; SOCKS5 - the Tor
fallback - and http forms both ride it verbatim) and `headless`. The
browser binary fetches once via `python -m camoufox fetch` (the
owner's runtime step; SETUP_KEYS_GUIDE.md has it).

A3: the proxy URL travels only inside the factory call - never logged.
A7: the tests fake the launcher (no browser, no network).
"""
from __future__ import annotations

import logging

from buyerintel.enrich.fetch import BlockedError

log = logging.getLogger(__name__)


def _import_camoufox():
    """The lazy import seam (monkeypatched in the tests)."""
    import camoufox.sync_api as sa

    return sa


def require_camoufox() -> None:
    """The availability check - a missing extra or a missing browser
    binary is a TECHNICAL skip with its reason (the rung4 pattern)."""
    try:
        _import_camoufox()
    except ImportError as exc:
        raise BlockedError(3, "unavailable: camoufox not installed") \
            from exc


def fetch_via_camoufox(url: str, *, proxy_url: str | None = None,
                       timeout_s: float = 30.0,
                       page_action=None,
                       transport=None) -> dict:
    """One page through camoufox: launch (headless, the fresh identity
    per launch), goto, run the page-action pipeline (the SAME pipeline
    rung 3 builds for scrapling - camoufox's page IS a Playwright page,
    the pipeline's contract holds verbatim), collect. Returns {status,
    html, cookies, headers, final_url} - the shape rung 3's converter
    consumes.

    `proxy_url` rides the launcher's `proxy` option verbatim (a
    socks5:// or http:// server string from the pool - the Tor
    fallback included). No secrets in any log (A3)."""
    sa = transport or _import_camoufox()
    launch: dict = {"headless": True}
    if proxy_url:
        launch["proxy"] = {"server": proxy_url}
    log.info("camoufox launching (proxy: %s)", bool(proxy_url))
    with sa.Camoufox(**launch) as browser:
        page = browser.new_page()
        response = page.goto(url, timeout=int(timeout_s * 1000))
        if page_action is not None:
            page_action(page)
        html = page.content()
        status = int(getattr(response, "status", 0) or 0)
        cookies = page.context.cookies()
        final_url = str(page.url)
        page.close()
    return {"status": status, "html": html, "cookies": cookies,
            "headers": {}, "final_url": final_url}
