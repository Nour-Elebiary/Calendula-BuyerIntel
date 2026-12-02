"""access/plumbing.py - per-rung proxy argument assembly (05_M10 section
7.5, task M10.2.4).

Each function turns the RAW proxy URL (the memory-registry form, with
credentials) into the argument form the target library accepts - every
form confirmed by `inspect` on the installed versions and, for
FlareSolverr, by the README opened 2026-12-02:

- rung 1 httpx: `httpx.get(url, proxy=<url>, ...)` - httpx 0.28.1 takes
  the credentials inside the URL string.
- rung 2 scrapling `Fetcher.get`: the GetRequestParams TypedDict types
  `proxy: str | None` and `proxy_auth: tuple[str, str] | None` - the
  credentials are SPLIT out of the URL into the tuple.
- rung 3 scrapling `StealthyFetcher.fetch`: the StealthSession TypedDict
  types `proxy: str | dict | tuple` - the dict form is
  `{server, username, password}` (the browser-driver form; the server
  key never carries credentials).
- rung 5 FlareSolverr `request.get`: `"proxy": {"url": scheme://host:
  port}` - the README (opened 2026-12-02) says request.get does NOT
  support username/password (only sessions.create does), so a
  credential-bearing proxy is REFUSED and the note says so (7.5: 'the
  rung uses only proxies without credentials and says so in the attempt
  note').

scrapling's `ProxyRotator` exists but is deliberately NOT used here -
selection, health, cooling and stickiness are ours (7.5's last bullet;
access/selection.py).

Nothing in this module logs the raw URL or its credentials (rule A3).
"""
from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

FLARESOLVERR_CREDENTIAL_NOTE = (
    "flaresolverr request.get does not support proxy credentials "
    "(README opened 2026-12-02) - the credential-bearing proxy was not used")


def _split(raw_url: str) -> tuple:
    """(scheme, host:port, username, password) of a raw proxy URL."""
    parts = urlsplit(raw_url)
    host_port = parts.hostname or ""
    if parts.port:
        host_port = f"{host_port}:{parts.port}"
    return (parts.scheme.lower(), host_port,
            parts.username, parts.password)


def httpx_kwargs(raw_url: str) -> dict:
    """Rung 1's proxy argument: httpx takes the credentials inside the
    URL string (0.28.1)."""
    return {"proxy": raw_url}


def scrapling_fetcher_kwargs(raw_url: str) -> dict:
    """Rung 2's proxy arguments for `Fetcher.get`: `proxy` is a str and
    `proxy_auth` a tuple - the credentials are split out of the URL."""
    scheme, host_port, user, password = _split(raw_url)
    base = f"{scheme}://{host_port}"
    if user is None:
        return {"proxy": base}
    return {"proxy": base, "proxy_auth": (user, password or "")}


def stealthy_fetcher_kwargs(raw_url: str) -> dict:
    """Rung 3's proxy argument for `StealthyFetcher.fetch`: the dict form
    `{server, username, password}` (the browser-driver form)."""
    scheme, host_port, user, password = _split(raw_url)
    proxy: dict = {"server": f"{scheme}://{host_port}"}
    if user is not None:
        proxy["username"] = user
        proxy["password"] = password or ""
    return {"proxy": proxy}


def flaresolverr_proxy_object(raw_url: str) -> tuple[dict | None, str]:
    """Rung 5: the `proxy` object of FlareSolverr's `request.get` -
    `{'url': scheme://host:port}`, the scheme mandatory. A proxy WITH
    credentials is refused: the README opened 2026-12-02 documents that
    request.get does not support username/password. Returns
    (proxy_object_or_None, note) - the note is meant for the attempt
    record."""
    scheme, host_port, user, _password = _split(raw_url)
    if user is not None:
        return None, FLARESOLVERR_CREDENTIAL_NOTE
    return {"url": f"{scheme}://{host_port}"}, ""


def flaresolverr_session_proxy_object(raw_url: str | None) -> dict | None:
    """sessions.create's proxy object (the FlareSolverr README opened
    2026-12-02): `{'url': scheme://host:port}` WITH optional
    'username'/'password' fields - sessions.create DOES support
    authorization (unlike request.get, whose refusal is
    flaresolverr_proxy_object's). The proxy rides on the session
    create because request.get IGNORES its proxy when `session` is
    set. None for a direct (proxy-less) call. The object travels only
    inside the request payload - never logged (A3)."""
    if not raw_url:
        return None
    scheme, host_port, user, password = _split(raw_url)
    obj: dict = {"url": f"{scheme}://{host_port}"}
    if user is not None:
        obj["username"] = user
    if password is not None:
        obj["password"] = password
    return obj


# ------------------------------------------------ section 8.2's mapping
#
# The profile-driven per-rung kwargs (05_M10 section 8.2, task
# M10.3.2). Every key the mapping can emit is verified against the
# library's OWN list - rung 1 against httpx.get's signature, rung 2
# against the GetRequestParams TypedDict, rung 3 against the
# StealthSession TypedDict (introspected: rung 2's cookies take a
# dict[str, str], rung 3's a Sequence of SetCookieParam - each rung
# receives its OWN shape and passes it through; converting the session
# store's cookies into a rung's shape is the session store's business,
# M10.3.3). Rung 5 (FlareSolverr) takes no userAgent from us (8.2).
# Rung 4 (botasaurus): UPDATED by M10.5.3 - the library IS installed
# (the `stealth` optional dependency) and its API IS verified (the
# README opened 2026-12-02 + the decorator signature inspected): the
# proxy takes the FULL credential URL form and user_agent the profile's
# UA - rung4_kwargs now emits them.


def user_data_dir(profile: dict, *, persist_dir: str = "data/profiles") -> str:
    """8.4: the browser rung's user_data_dir = data/profiles/<profile
    id>, so consent and other session cookies persist between runs."""
    return str(Path(persist_dir) / str(profile.get("id") or ""))


def rung1_kwargs(profile: dict, *, proxy_url: str | None = None,
                 timeout_s: float | None = None) -> dict:
    """8.2 rung 1 (httpx): `headers=profile.headers`, proxy. The proxy
    keeps the raw form (httpx takes the credentials inside the URL)."""
    kwargs: dict = {"headers": dict(profile["headers"])}
    if proxy_url:
        kwargs["proxy"] = proxy_url
    if timeout_s is not None:
        kwargs["timeout"] = timeout_s
    return kwargs


def rung2_kwargs(profile: dict, *, proxy_url: str | None = None,
                 cookies: dict[str, str] | None = None,
                 timeout_s: float | None = None) -> dict:
    """8.2 rung 2 (`Fetcher.get`): `impersonate=profile.impersonate`,
    `stealthy_headers=True`, `headers=profile.headers`, cookies,
    proxy (split-credentials form from M10.2.4), timeout,
    `follow_redirects=True`. Optional keys stay ABSENT when not given
    (a test pins the key sets)."""
    kwargs: dict = {"impersonate": profile["impersonate"],
                    "stealthy_headers": True,
                    "headers": dict(profile["headers"]),
                    "follow_redirects": True}
    if cookies:
        kwargs["cookies"] = dict(cookies)
    if proxy_url:
        kwargs.update(scrapling_fetcher_kwargs(proxy_url))
    if timeout_s is not None:
        kwargs["timeout"] = timeout_s
    return kwargs


def rung3_kwargs(profile: dict, *, browser, target: str | None = None,
                 proxy_url: str | None = None,
                 cookies: list[dict] | None = None,
                 page_action=None,
                 persist_dir: str = "data/profiles") -> dict:
    """8.2 rung 3 (`StealthyFetcher.fetch`), every key verbatim from the
    section: headless, network_idle, locale, timezone_id, useragent,
    allow_webgl, hide_canvas, block_webrtc, real_chrome,
    google_search (`<browser.google_search_referer and target is not
    google>` - an UNKNOWN target conservatively gets False), 
    solve_cloudflare (ONLY when the flag is on), user_data_dir (8.4's
    data/profiles/<id>), proxy (the {server, username, password} dict
    form), disable_resources, cookies, page_action."""
    kwargs: dict = {
        "headless": browser.headless,
        "network_idle": True,
        "locale": profile["locale"],
        "timezone_id": profile["timezone_id"],
        "useragent": profile["user_agent"],
        "allow_webgl": profile["webgl"],
        "hide_canvas": profile["canvas_noise"],
        "block_webrtc": profile["webrtc_block"],
        "real_chrome": browser.real_chrome,
        "disable_resources": browser.disable_resources,
        "user_data_dir": user_data_dir(profile, persist_dir=persist_dir),
    }
    if browser.solve_cloudflare:
        kwargs["solve_cloudflare"] = True
    # 8.2's expression verbatim: '<browser.google_search_referer and
    # target is not google>' - the key is ALWAYS emitted (False for a
    # google target, the flag off, or an UNKNOWN target); only
    # solve_cloudflare is conditional (the forbidden-key rule)
    kwargs["google_search"] = bool(
        browser.google_search_referer and target
        and "google" not in target.lower())
    if proxy_url:
        kwargs.update(stealthy_fetcher_kwargs(proxy_url))
    if cookies:
        kwargs["cookies"] = list(cookies)
    if page_action is not None:
        kwargs["page_action"] = page_action
    return kwargs


def rung4_kwargs(profile: dict, *,
                 proxy_url: str | None = None) -> tuple[dict, str]:
    """8.2 rung 4 (botasaurus): 'uses its own browser; pass the proxy
    and user agent where its API allows (read its documentation; if it
    cannot take them, record that in the attempt note)'.

    UPDATED by M10.5.3: botasaurus 4.0.97 is installed (the `stealth`
    optional dependency) and its API IS verified - the README (opened
    2026-12-02) documents the proxy in the FULL credential URL form
    ("http://username:password@host:port") and the decorator's
    signature (inspected the same day) has `proxy`/`user_agent`
    (defaults None = the option off). The kwargs carry the raw URL for
    the factory call only - never logged (rule A3); the note is empty
    (nothing unverifiable left)."""
    kwargs: dict = {}
    if proxy_url:
        kwargs["proxy"] = proxy_url
    user_agent = profile.get("user_agent")
    if user_agent:
        kwargs["user_agent"] = user_agent
    return kwargs, ""
