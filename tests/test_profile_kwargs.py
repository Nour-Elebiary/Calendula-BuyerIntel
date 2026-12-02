"""PER-RUNG KWARGS MAPPING tests (05_M10 section 8.2, task M10.3.2 - tests
BEFORE the code).

`access/plumbing.py` gains the profile-driven mapping per rung:

- rung 1 httpx: `headers=profile.headers`, `proxy=` (httpx.get's own
  params - the verified list is its inspect signature).
- rung 2 Fetcher.get: `impersonate=profile.impersonate`,
  `stealthy_headers=True`, `headers=profile.headers`, `cookies=`,
  `proxy=`, `timeout=`, `follow_redirects=True` - the verified list is
  the GetRequestParams TypedDict (introspected: cookies takes a
  dict[str, str] here).
- rung 3 StealthyFetcher.fetch: `headless=`, `network_idle=True`,
  `locale=`, `timezone_id=`, `useragent=`, `allow_webgl=`,
  `hide_canvas=`, `block_webrtc=`, `real_chrome=`,
  `google_search=<flag and target is not google>`,
  `solve_cloudflare=<flag>`, `user_data_dir=data/profiles/<id>` (8.4),
  `proxy=` (the {server, username, password} dict form from M10.2.4),
  `disable_resources=`, `cookies=` (a Sequence of SetCookieParam here),
  `page_action=` - the verified list is the StealthSession TypedDict.
- rung 4 botasaurus: NOT installed on this machine - its API cannot be
  verified (R2), so the mapping emits NO kwargs and the attempt note
  says so (8.2: 'if it cannot take them, record that in the attempt
  note').

THE ACCEPTANCE: a test asserting every key the mapping can emit is in
the verified key lists (GetRequestParams and StealthSession
annotations) and that `solve_cloudflare` appears only when its flag is
on.
"""
from __future__ import annotations

import inspect

from buyerintel.access.config import BrowserConfig
from buyerintel.access.plumbing import (
    rung1_kwargs,
    rung2_kwargs,
    rung3_kwargs,
    rung4_kwargs,
    user_data_dir,
)
from buyerintel.access.profiles import generate_profile

PROFILE = generate_profile("DE")

RAW_PROXY = "http://bob:s3cret-pw@10.5.0.1:8080"


# ------------------------------------------------------------- THE ACCEPTANCE

def test_rung2_every_emittable_key_is_in_GetRequestParams():
    """THE ACCEPTANCE (rung 2): every key the mapping CAN emit is in the
    verified GetRequestParams list."""
    from scrapling.engines._browsers._types import GetRequestParams

    kwargs = rung2_kwargs(PROFILE, proxy_url=RAW_PROXY, cookies={"a": "b"},
                          timeout_s=30)
    assert set(kwargs) <= set(GetRequestParams.__annotations__)


def test_rung3_every_emittable_key_is_in_StealthSession():
    """THE ACCEPTANCE (rung 3): every key the mapping CAN emit is in the
    verified StealthSession list - with every flag and optional on."""
    from scrapling.engines._browsers._types import StealthSession

    kwargs = rung3_kwargs(
        PROFILE, browser=BrowserConfig(), target="https://ddg.example/",
        proxy_url=RAW_PROXY, cookies=[{"name": "cf", "value": "x"}],
        page_action=lambda page: None)
    assert set(kwargs) <= set(StealthSession.__annotations__)
    # and the FULL section 8.2 key set appears with everything on
    expected = {"headless", "network_idle", "locale", "timezone_id",
                "useragent", "allow_webgl", "hide_canvas", "block_webrtc",
                "real_chrome", "google_search", "solve_cloudflare",
                "user_data_dir", "proxy", "disable_resources", "cookies",
                "page_action"}
    assert set(kwargs) == expected


def test_solve_cloudflare_only_when_the_flag_is_on():
    """THE ACCEPTANCE (the forbidden-key half of 8.5): solve_cloudflare
    appears ONLY when its flag is on."""
    off = BrowserConfig(solve_cloudflare=False)
    assert "solve_cloudflare" not in rung3_kwargs(PROFILE, browser=off)
    on = BrowserConfig(solve_cloudflare=True)
    assert rung3_kwargs(PROFILE, browser=on)["solve_cloudflare"] is True


# ------------------------------------------------------------------ rung 1

def test_rung1_keys_are_httpx_params_and_headers_come_from_the_profile():
    sig = inspect.signature(__import__("httpx").get)
    kwargs = rung1_kwargs(PROFILE, proxy_url=RAW_PROXY, timeout_s=30)
    assert set(kwargs) <= set(sig.parameters)
    assert kwargs["headers"] == PROFILE["headers"]
    assert kwargs["proxy"] == RAW_PROXY      # the raw form (M10.2.4)
    assert kwargs["timeout"] == 30
    # the minimal form: headers only
    assert rung1_kwargs(PROFILE) == {"headers": PROFILE["headers"]}


# ------------------------------------------------------------------ rung 2

def test_rung2_maps_the_profile_fields_verbatim():
    kwargs = rung2_kwargs(PROFILE)
    assert kwargs["impersonate"] == PROFILE["impersonate"]
    assert kwargs["headers"] == PROFILE["headers"]
    assert kwargs["stealthy_headers"] is True
    assert kwargs["follow_redirects"] is True
    assert "proxy" not in kwargs and "cookies" not in kwargs and \
        "timeout" not in kwargs          # optional keys stay absent


def test_rung2_cookies_are_the_dict_form():
    """Fetcher.get's cookies take dict[str, str] (the introspected
    annotation) - the dict passes through verbatim."""
    cookies = {"cf_clearance": "x"}
    assert rung2_kwargs(PROFILE, cookies=cookies)["cookies"] == cookies


# ------------------------------------------------------------------ rung 3

def test_rung3_maps_every_profile_field():
    kwargs = rung3_kwargs(PROFILE, browser=BrowserConfig())
    assert kwargs["locale"] == PROFILE["locale"]
    assert kwargs["timezone_id"] == PROFILE["timezone_id"]
    assert kwargs["useragent"] == PROFILE["user_agent"]
    assert kwargs["allow_webgl"] == PROFILE["webgl"]
    assert kwargs["hide_canvas"] == PROFILE["canvas_noise"]
    assert kwargs["block_webrtc"] == PROFILE["webrtc_block"]
    assert kwargs["network_idle"] is True
    assert kwargs["headless"] is True
    assert kwargs["real_chrome"] is False      # the config default
    assert kwargs["disable_resources"] is False
    assert "proxy" not in kwargs and "cookies" not in kwargs


def test_rung3_user_data_dir_follows_the_profile_id():
    """8.4: the browser rung uses user_data_dir = data/profiles/<id> so
    consent cookies persist."""
    kwargs = rung3_kwargs(PROFILE, browser=BrowserConfig())
    assert kwargs["user_data_dir"] == user_data_dir(PROFILE)
    assert PROFILE["id"] in kwargs["user_data_dir"]
    assert user_data_dir(PROFILE).replace("\\", "/").endswith(
        f"data/profiles/{PROFILE['id']}")
    # a custom persist_dir moves it
    kwargs = rung3_kwargs(PROFILE, browser=BrowserConfig(),
                          persist_dir="other/profiles")
    assert kwargs["user_data_dir"].replace("\\", "/").startswith(
        "other/profiles/")


def test_rung3_google_search_only_for_non_google_targets():
    """8.2: 'google_search=<browser.google_search_referer and target is
    not google>' - the first navigation must not pretend to come from
    Google when navigating Google."""
    cfg = BrowserConfig(google_search_referer=True)
    assert rung3_kwargs(PROFILE, browser=cfg,
                        target="https://www.google.com/search?q=x")[
                            "google_search"] is False
    assert rung3_kwargs(PROFILE, browser=cfg,
                        target="https://duckduckgo.com/")[
                            "google_search"] is True
    # the flag off: never, whatever the target
    cfg = BrowserConfig(google_search_referer=False)
    assert rung3_kwargs(PROFILE, browser=cfg,
                        target="https://duckduckgo.com/")[
                            "google_search"] is False
    # an UNKNOWN target: conservatively never
    assert rung3_kwargs(PROFILE, browser=cfg)["google_search"] is False


def test_rung3_proxy_uses_the_server_dict_form():
    kwargs = rung3_kwargs(PROFILE, browser=BrowserConfig(),
                          proxy_url=RAW_PROXY)
    assert kwargs["proxy"] == {"server": "http://10.5.0.1:8080",
                               "username": "bob", "password": "s3cret-pw"}


def test_rung3_headless_auto_passes_through():
    """8.4's headless: auto is handled by the rung's escalation logic; the
    mapping passes the configured value verbatim (8.2)."""
    kwargs = rung3_kwargs(PROFILE, browser=BrowserConfig(headless="auto"))
    assert kwargs["headless"] == "auto"


# ------------------------------------------------------------------ rung 4

def test_rung4_kwargs_carry_the_verified_mapping():
    """8.2 rung 4, UPDATED by M10.5.3: botasaurus IS installed now (the
    `stealth` optional dependency) and its API IS verified - the README
    (opened 2026-12-02) shows the proxy takes the FULL credential URL
    form and a `user_agent` option exists (the decorator's signature
    inspected: both default to None = the option off). So the mapping
    now emits them; the note is empty (nothing unverifiable left)."""
    kwargs, note = rung4_kwargs(PROFILE, proxy_url=RAW_PROXY)
    assert kwargs == {"proxy": RAW_PROXY,
                      "user_agent": PROFILE["user_agent"]}
    assert note == ""


def test_rung4_note_never_carries_the_proxy():
    """The note is for the attempt record (A3): no raw URL inside - the
    raw URL travels only inside the transport kwargs."""
    _kwargs, note = rung4_kwargs(PROFILE, proxy_url=RAW_PROXY)
    assert "s3cret-pw" not in note and "10.5.0.1" not in note
