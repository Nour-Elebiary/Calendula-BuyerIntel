"""access/rungs.py - rungs 1 to 3 on profiles and proxies, with the
page-action pipeline (05_M10 section 10.3, task M10.5.2).

Each rung is `fn(url, ctx) -> RungResponse` - the contract the
M10.5.1 AccessClient's loop calls. The kwargs come from the section
8.2 mapping (plumbing.py, keys verified by inspect on the installed
libraries in M10.2.4/M10.3.2):

- rung 1: `httpx.get(url, headers=profile.headers, proxy=..., timeout=...,
  follow_redirects=True)` - httpx 0.28.1 (re-verified today).
- rung 2: `Fetcher.get(url, impersonate=..., stealthy_headers=True,
  headers=..., cookies=<dict>, proxy=<split form>, timeout=...,
  follow_redirects=True)` - the GetRequestParams TypedDict.
- rung 3: `StealthyFetcher.fetch(url, ...)` - the 8.2 key set, plus
  `page_action` = THE PIPELINE: accept consent, detect and solve a
  challenge (the solver chain of section 9; the token injection itself
  is `access/inject.py::apply`, task M10.4.7 - until that exists the
  stage records in a note that the token was NOT injected and
  continues), then the caller's named actions.

scrapling's page_action contract (verified by reading its Stealthy
session source, 2026-12-02): `page_action(page)` runs AFTER navigation,
its exceptions are swallowed and logged, and the Response is built
afterwards - so the pipeline communicates through a closed-over NOTES
list, which the rung puts on the RungResponse. The stages are each
wrapped: a stage's failure is a note, never a crash.

The transports are INJECTABLE (`build_rungs(transports={1: fake, ...})`)
- the tests run fake transports (A7: no network); the browser-marked
test runs the real rung 3 against a LOCAL http.server page (localhost
only). No secrets in any log (rule A3): the raw proxy URL exists only
inside the transport call.
"""
from __future__ import annotations

import logging
from functools import partial
from urllib.parse import urlsplit

from buyerintel.access.config import AccessConfig, BrowserConfig
from buyerintel.access.plumbing import (
    rung1_kwargs,
    rung2_kwargs,
    rung3_kwargs,
)
from buyerintel.access.sessions import cookies_as_dict
from buyerintel.access.types import Solution
from buyerintel.config import load_yaml

log = logging.getLogger(__name__)

# the load-more/scroll texts (the same spirit as challenge.py's
# _ACCEPT_TEXTS: the common English/German/French/Spanish phrases)
_LOAD_MORE_TEXTS = ["load more", "show more", "mehr laden",
                    "afficher plus", "cargar mas", "carica altri"]

SCROLL_PIXELS = 4000


# ------------------------------------------------------- the pipeline

def page_action_pipeline(*, solver=None, actions=None, notes=None,
                         detect=None):
    """10.3 rung 3's page_action: a callable(page) that runs the
    stages in order - accept consent, detect and solve a challenge
    (9.4's solve; the injection is M10.4.7's access/inject.py), then
    the caller's named actions. `notes` (a list) collects what
    happened; scrapling discards page_action's return value."""
    notes = notes if notes is not None else []
    from buyerintel.access.challenge import detect as _real_detect

    detect = detect or _real_detect

    def _click_first(page, selector, texts):
        """Click the first matching element; True when one was found."""
        for text in texts:
            try:
                loc = page.locator(selector).filter(has_text=text)
                if loc.count() > 0:
                    loc.first.click()
                    return text
            except Exception as exc:   # noqa: BLE001 - a stage never crashes
                notes.append(f"click {text!r} failed: {exc}")
        return None

    def _pipeline(page) -> list:
        try:
            url = page.url
            html = page.content() or ""
        except Exception as exc:   # noqa: BLE001
            notes.append(f"page unreadable: {exc}")
            return notes

        # stage 1 - accept consent (9.1's consent detection, or the
        # caller's explicit accept_consent action from the client loop)
        challenge = None
        try:
            challenge = detect(url, html=html)
        except Exception as exc:   # noqa: BLE001
            notes.append(f"detect failed: {exc}")
        accept_consent = "accept_consent" in (actions or [])
        if challenge is not None and challenge.kind == "consent_wall":
            accept_consent = True
        if accept_consent:
            clicked = _click_first(
                page, 'button, input[type="submit"], a', _ACCEPT_TEXTS)
            notes.append("consent: accepted" if clicked else
                         "consent: no accept button found")
            try:
                html = page.content() or ""
                challenge = detect(url, html=html)
            except Exception as exc:   # noqa: BLE001 - the re-read is
                notes.append(f"post-consent re-read failed: {exc}")

        # stage 2 - detect and solve a challenge (section 9)
        if challenge is not None and challenge.kind != "consent_wall" \
                and solver is not None:
            answer = solver(challenge)
            if isinstance(answer, Solution):
                try:
                    from buyerintel.access import inject  # M10.4.7

                    inject.apply(page, challenge, answer)
                    notes.append(f"challenge {challenge.kind}: solved by "
                                 f"{answer.provider}, token injected")
                except ImportError:
                    notes.append(
                        f"challenge {challenge.kind}: solved by "
                        f"{answer.provider}, token NOT injected "
                        f"(access/inject.py is task M10.4.7)")
            else:
                notes.append(f"challenge {challenge.kind}: unsolved")

        # stage 3 - the caller's named actions (10.1's list)
        for name in (actions or []):
            if name == "accept_consent":
                continue                      # done in stage 1
            try:
                if name == "scroll_feed":
                    page.mouse.wheel(0, SCROLL_PIXELS)
                    notes.append(f"action scroll_feed: wheel "
                                 f"{SCROLL_PIXELS}px")
                elif name == "click_load_more":
                    clicked = _click_first(
                        page, 'button, input[type="submit"], a, '
                        '[role="button"]', _LOAD_MORE_TEXTS)
                    notes.append("action click_load_more: clicked"
                                 if clicked else
                                 "action click_load_more: no button")
                else:
                    notes.append(f"action {name}: unknown - skipped")
            except Exception as exc:   # noqa: BLE001
                notes.append(f"action {name} failed: {exc}")
        return notes

    return _pipeline


# the consent texts live with the detector (9.1)
from buyerintel.access.challenge import _ACCEPT_TEXTS  # noqa: E402

# ------------------------------------------------------- response shapes

def _from_httpx(response) -> object:
    from buyerintel.access.client import RungResponse

    cookies = []
    jar = getattr(getattr(response, "cookies", None), "jar", None) or []
    for cookie in jar:
        cookies.append({"name": cookie.name, "value": cookie.value,
                        "domain": cookie.domain, "path": cookie.path})
    return RungResponse(
        html=response.text, status=response.status_code,
        headers=dict(response.headers), final_url=str(response.url),
        cookies=cookies)


def _normalize_scrapling_cookies(cookies) -> list[dict]:
    """scrapling's cookies: a dict {name: value} or a tuple of dicts
    with name/value keys (verified on the installed Response, today)."""
    if isinstance(cookies, dict):
        return [{"name": k, "value": v} for k, v in cookies.items()]
    out = []
    for cookie in cookies or ():
        if isinstance(cookie, dict) and cookie.get("name"):
            out.append(dict(cookie))
    return out


def _from_scrapling(response, notes=None):
    from buyerintel.access.client import RungResponse

    return RungResponse(
        html=response.html_content, status=response.status,
        headers=dict(response.headers or {}),
        final_url=str(response.url),
        cookies=_normalize_scrapling_cookies(response.cookies),
        notes=list(notes or []))


def _camoufox_fetch(url: str, **kw) -> dict:
    """The camoufox fetcher seam (rung 3's camoufox backend; lazy import
    inside - a missing package raises BlockedError there, the rung4
    pattern)."""
    from buyerintel.access.camoufox_backend import fetch_via_camoufox, require_camoufox

    require_camoufox()
    return fetch_via_camoufox(url, **kw)


def _from_camoufox(result: dict, notes=None) -> object:
    """The camoufox result dict -> RungResponse (the rung-3 contract)."""
    from buyerintel.access.client import RungResponse

    return RungResponse(
        html=result.get("html") or "",
        status=int(result.get("status") or 0),
        headers=dict(result.get("headers") or {}),
        final_url=str(result.get("final_url") or ""),
        cookies=[dict(c) for c in (result.get("cookies") or [])
                 if isinstance(c, dict) and c.get("name")],
        notes=list(notes or []))



# ------------------------------------------------------------- the rungs

def rung1(url: str, ctx, *, transport=None, timeout_s: float = 30.0):
    """10.3 rung 1: plain httpx with the profile's headers. Always on."""
    import httpx

    profile = ctx.profile or {}
    kwargs = rung1_kwargs(profile, proxy_url=ctx.proxy_url,
                          timeout_s=timeout_s)
    kwargs["follow_redirects"] = True
    response = (transport or httpx.get)(url, **kwargs)
    return _from_httpx(response)


def rung2(url: str, ctx, *, transport=None, timeout_s: float = 30.0):
    """10.3 rung 2: scrapling Fetcher (curl_cffi impersonation)."""
    profile = ctx.profile or {}

    def _real(url, **kwargs):
        from scrapling.fetchers import Fetcher

        return Fetcher.get(url, **kwargs)

    kwargs = rung2_kwargs(profile, proxy_url=ctx.proxy_url,
                          cookies=cookies_as_dict(ctx.cookies),
                          timeout_s=timeout_s)
    response = (transport or _real)(url, **kwargs)
    return _from_scrapling(response)


def rung3(url: str, ctx, *, transport=None, browser: BrowserConfig | None =
          None, solver=None, actions=None, persist_dir="data/profiles",
          timeout_s: float = 30.0):
    """10.3 rung 3: scrapling StealthyFetcher (patchright Chromium) with
    the page-action pipeline (consent -> challenge solve -> actions)."""
    profile = ctx.profile or {}
    browser = browser or BrowserConfig()
    notes: list = []
    # the caller's actions + the client loop's additions (e.g.
    # accept_consent from the consent_wall decision) - one merged list
    merged_actions = list(actions or []) + [
        a for a in (ctx.actions or []) if a not in (actions or [])]
    pipeline = page_action_pipeline(solver=solver, actions=merged_actions,
                                    notes=notes)

    def _real(url, **kwargs):
        from scrapling.fetchers import StealthyFetcher

        return StealthyFetcher.fetch(url, **kwargs)

    kwargs = rung3_kwargs(
        profile, browser=browser,
        target=urlsplit(url).hostname, proxy_url=ctx.proxy_url,
        cookies=list(ctx.cookies or []), page_action=pipeline,
        persist_dir=persist_dir)
    kwargs["timeout"] = timeout_s * 1000   # scrapling takes ms
    response = (transport or _real)(url, **kwargs)
    return _from_scrapling(response, notes=notes)


def rung3_camoufox(url: str, ctx, *, transport=None,
                   browser: BrowserConfig | None = None, solver=None,
                   actions=None, persist_dir="data/profiles",
                   timeout_s: float = 30.0):
    """10.3 rung 3, the camoufox backend (the owner's adoption,
    2026-12-04): the same contract as rung3 - the page-action pipeline,
    the RungResponse shape, the ladder key unchanged (3) - but the
    patched FIREFOX build instead of scrapling's Chromium. Why: camoufox
    is the only stealth browser that passes headless detection (the
    measured 2026-09 comparison); scrapling's StealthyFetcher already
    rides patchright, so this adds a clean-headless option without a
    new dependency for the Chromium path.

    Selected by enrich.yaml's ladder: `rung3_backend: scrapling|camoufox`
    (default scrapling - the rung names and the default behaviour are
    unchanged). Missing package/binary = BlockedError(3, ...) - the
    rung4 pattern, a technical skip the client escalates past."""
    notes: list = []
    merged_actions = list(actions or []) + [
        a for a in (ctx.actions or []) if a not in (actions or [])]
    pipeline = page_action_pipeline(solver=solver, actions=merged_actions,
                                    notes=notes)

    def _real(u, **kw):
        return _camoufox_fetch(u, proxy_url=ctx.proxy_url,
                               timeout_s=timeout_s, page_action=pipeline)

    result = (transport or _real)(url)
    return _from_camoufox(result, notes=notes)


# ------------------------------------------------------------- the builder

def build_rungs(*, cfg: AccessConfig | None = None, ladder=None,
                timeout_s: float = 30.0, transports=None, solver=None,
                actions=None, persist_dir="data/profiles") -> dict:
    """The rung dict for the M10.5.1 AccessClient: rung 1 always; rungs
    2 and 3 per the enrich.yaml ladder flags (`rung2_scrapling_stealth`,
    `rung3_scrapling_dynamic` - the names must not be renamed, section
    10.3). `transports` replaces the real libraries per rung (the fake
    transports of the tests)."""
    if ladder is None:
        ladder = (load_yaml("enrich.yaml").get("ladder") or {})
    transports = transports or {}
    browser = (cfg.browser if cfg is not None else None) or BrowserConfig()
    timeout_s = float(cfg.timeout_s) if cfg is not None else timeout_s

    rungs = {1: partial(rung1, transport=transports.get(1),
                        timeout_s=timeout_s)}
    if ladder.get("rung2_scrapling_stealth"):
        rungs[2] = partial(rung2, transport=transports.get(2),
                           timeout_s=timeout_s)
    if ladder.get("rung3_scrapling_dynamic"):
        # the owner's adoption (2026-12-04): rung3_backend picks the
        # browser - scrapling (patchright Chromium, the default) or
        # camoufox (the patched Firefox, clean headless); the key and
        # the names are unchanged either way
        fn = (rung3_camoufox if ladder.get("rung3_backend") == "camoufox"
              else rung3)
        rungs[3] = partial(fn, transport=transports.get(3),
                           browser=browser, solver=solver, actions=actions,
                           persist_dir=persist_dir, timeout_s=timeout_s)
    if ladder.get("rung4_botasaurus"):
        from buyerintel.access.rung4 import rung4  # lazy (10.5: the
        # optional extra - importing this module must never fail)

        rungs[4] = partial(rung4,
                           headless=(browser.headless in (True, "auto")))
    if ladder.get("rung5_flaresolverr"):
        from buyerintel.access.config import load_access_config
        from buyerintel.access.flaresolverr import rung5  # lazy (10.4)

        flare_cfg = ((cfg.flaresolverr if cfg is not None else None)
                     or load_access_config().flaresolverr)
        rungs[5] = partial(rung5, max_timeout_ms=int(
            flare_cfg.max_timeout_s * 1000))
    return rungs
