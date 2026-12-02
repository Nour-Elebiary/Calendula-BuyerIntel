"""access/profiles.py - fingerprint profiles (05_M10 sections 8.1 + 8.5,
task M10.3.1).

`config/geo_profiles.yaml` (section 8.1's table - country -> locale,
Accept-Language list, IANA time zone) is read by `geo_profiles()` /
`geo_profile(country)`; `generate_profile(country, *, platform=...)`
generates a consistent profile with browserforge's FingerprintGenerator
(the class names and arguments confirmed by inspect on the installed
version: `FingerprintGenerator(screen=None, strict=False,
mock_webrtc=False, slim=False, **header_kwargs)`, `.generate()`, the
`Browser(name, min_version, max_version)` version constraint) and picks
the curl_cffi `impersonate` target whose browser and major version
match the generated user agent (the BrowserType list introspected:
chrome99..chrome152 - a Chrome 150 user agent gets `chrome150`, the
spec's own example). `validate(profile)` enforces section 8.1's four
consistency rules; the generator calls it on its own output, so a
generated profile is always valid.

The pool, rotation and retirement (8.3) are M10.3.4; this module is the
generation + validation layer. The profile spec is stored as JSON in
`fingerprint_profile.spec` (the M10.1.1 model). Nothing here touches the
network (the fingerprint data files are local, installed with
browserforge).
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import TYPE_CHECKING

from buyerintel.config import load_yaml
from buyerintel.timeutil import utcnow

if TYPE_CHECKING:
    from buyerintel.db.models import FingerprintProfile

log = logging.getLogger(__name__)

# section 8.1's platform values - the generator makes DESKTOP profiles
# only (an Android viewport is the mixing rule's example of what never
# happens)
PLATFORMS = ("windows", "macos", "linux")

# the UA's platform token -> the client-hint header's value
CH_PLATFORM = {"windows": "Windows", "macos": "macOS", "linux": "Linux"}


def geo_profiles() -> dict:
    """The whole config/geo_profiles.yaml table (8.1)."""
    return load_yaml("geo_profiles.yaml") or {}


def geo_profile(country: str | None) -> dict | None:
    """One country's entry (locale / languages / timezone) - or None."""
    if not country:
        return None
    return geo_profiles().get(country.upper())


def impersonate_targets() -> list[str]:
    """The installed curl_cffi impersonate targets (8.5's BrowserType
    check)."""
    import typing

    from curl_cffi.requests.impersonate import BrowserTypeLiteral

    return list(typing.get_args(BrowserTypeLiteral))


_UA_BROWSER_RE = re.compile(
    r"(?P<name>Edg|Chrome|Firefox)/(?P<version>\d+)\.(\d+)")

# 8.1's parse: the browser token that names the impersonate prefix;
# Safari's real versions live in Version/ (its Safari/ token is fixed)
_UA_SAFARI_RE = re.compile(r"Version/(\d+)\.(\d+)")


def parse_user_agent(user_agent: str) -> tuple[str, int] | None:
    """(browser, major) of a user agent - ('chrome', 156) style; None
    when nothing parseable is found. The LAST token names the browser:
    an Edge UA carries Chrome/ first and Edg/ last, so Edg wins; a
    Safari UA's real version is Version/. Android/iOS markers are NOT a
    supported browser here (8.1: desktop profiles only) - `validate`
    rejects such profiles."""
    ua = user_agent or ""
    if "Safari" in ua and _UA_SAFARI_RE.search(ua):
        m = _UA_SAFARI_RE.search(ua)
        return "safari", int(m.group(1))
    # prefer the trailing brand: Edg > Firefox > Chrome
    for token in ("Edg", "Firefox", "Chrome"):
        m = re.search(rf"{token}/(\d+)\.\d+", ua)
        if m:
            prefix = {"edg": "edge"}.get(token.lower(), token.lower())
            return prefix, int(m.group(1))
    return None


def pick_impersonate(user_agent: str) -> str | None:
    """The curl_cffi impersonate target whose browser and major version
    MATCH the user agent (8.1: 'a Chrome 150 user agent gets chrome150,
    if present in BrowserType'). None when no exact match exists - the
    GENERATOR must not produce such a user agent and `validate` rejects
    it; the generator constrains browserforge's versions to the highest
    available target major and regenerates until one matches."""
    browser, major = parse_user_agent(user_agent) or (None, None)
    if browser is None:
        return None
    if browser in ("android", "ios"):
        return None
    exact = f"{browser}{major}"
    return exact if exact in impersonate_targets() else None


def _highest_chrome_major() -> int:
    """The largest desktop chrome target major (the generator's version
    ceiling; chrome152 on the installed list)."""
    majors = [int(m.group(1)) for t in impersonate_targets()
              if (m := re.fullmatch(r"chrome(\d+)", t))]
    return max(majors)


_GENERATORS: dict[str, object] = {}


def _generator(platform: str, *, pin_version: bool = False):
    """The cached FingerprintGenerator for one platform (8.1's class
    names, confirmed by inspect). The browser version is constrained to
    the highest available curl_cffi chrome major - a generated UA must
    always have an exact impersonate target; pinning forces it."""
    key = f"{platform}:{pin_version}"
    if key in _GENERATORS:
        return _GENERATORS[key]
    from browserforge.fingerprints import FingerprintGenerator
    from browserforge.headers import Browser

    top = _highest_chrome_major()
    if pin_version:
        browser_spec = Browser("chrome", min_version=top, max_version=top)
    else:
        browser_spec = Browser("chrome", max_version=top)
    generator = FingerprintGenerator(browser=browser_spec, os=platform)
    _GENERATORS[key] = generator
    return generator


def generate_profile(country: str, *, platform: str = "windows",
                     now=None) -> dict:
    """One consistent profile (8.1): browserforge's header set and screen
    size for a chosen browser and operating system, locale/languages/
    timezone_id following the proxy's country from geo_profiles.yaml,
    and the curl_cffi impersonate target matching the generated user
    agent. Returns the spec dict (stored as JSON in
    fingerprint_profile.spec); the pool task (M10.3.4) persists it."""
    geo = geo_profile(country)
    if geo is None:
        raise ValueError(f"generate_profile: unknown country {country!r} - "
                         "no geo profile in config/geo_profiles.yaml")
    if platform not in PLATFORMS:
        raise ValueError(f"generate_profile: platform {platform!r} is not "
                         f"one of {PLATFORMS}")

    # generate until the UA's major has an exact impersonate target (the
    # version ceiling makes that likely); a pinned generation forces it
    fingerprint = None
    impersonate = None
    for _ in range(30):
        fingerprint = _generator(platform).generate()
        headers = dict(fingerprint.headers)
        user_agent = (headers.get("User-Agent")
                      or fingerprint.navigator.userAgent)
        impersonate = pick_impersonate(user_agent)
        if impersonate is not None:
            break
    if fingerprint is None or impersonate is None:
        fingerprint = _generator(platform, pin_version=True).generate()
        headers = dict(fingerprint.headers)
        user_agent = (headers.get("User-Agent")
                      or fingerprint.navigator.userAgent)
        impersonate = pick_impersonate(user_agent)

    headers["User-Agent"] = user_agent       # force the UA/headers match
    spec = {
        "id": uuid.uuid4().hex,
        "country": country.upper(),
        "locale": geo["locale"],
        "languages": list(geo["languages"]),
        "timezone_id": geo["timezone"],
        "viewport": {"width": fingerprint.screen.width,
                     "height": fingerprint.screen.height},
        "platform": platform,
        "impersonate": impersonate,
        "user_agent": user_agent,
        "headers": headers,
        "webgl": True,
        "canvas_noise": True,
        "webrtc_block": True,
        "device_scale_factor": fingerprint.screen.devicePixelRatio,
        "color_scheme": "light",
    }
    validate(spec)        # the generator's own output must always pass
    return spec


# ------------------------------------------------- the consistency rules

def validate(profile: dict) -> None:
    """8.1's consistency rules; a violation raises ValueError with the
    rule named (8.5: deliberately bad profiles assert the specific
    error). V3+country, V4 mixing, V2 platform/client-hints, V1
    impersonate - all cheap, no network."""
    country = profile.get("country")
    geo = geo_profile(country)
    if geo is None:
        raise ValueError(f"country {country!r} has no geo profile in "
                         "config/geo_profiles.yaml")
    if profile.get("locale") != geo["locale"]:
        raise ValueError(f"locale {profile.get('locale')!r} does not follow "
                         f"country {country} (expected {geo['locale']})")
    if list(profile.get("languages") or []) != list(geo["languages"]):
        raise ValueError(f"languages {profile.get('languages')!r} do not "
                         f"follow country {country} (expected "
                         f"{geo['languages']})")
    if profile.get("timezone_id") != geo["timezone"]:
        raise ValueError(f"timezone_id {profile.get('timezone_id')!r} does "
                         f"not follow country {country} (expected "
                         f"{geo['timezone']})")

    user_agent = profile.get("user_agent") or ""
    if any(marker in user_agent for marker in ("Android", "iPhone", "iPad")):
        raise ValueError("android/ios user agents are not supported - a "
                         "profile never mixes platforms (8.1)")
    if "Windows NT" in user_agent:
        ua_platform = "windows"
    elif "Macintosh" in user_agent:
        ua_platform = "macos"
    elif "X11; Linux" in user_agent or "Linux x86_64" in user_agent:
        ua_platform = "linux"
    else:
        raise ValueError(f"user agent {user_agent[:60]!r} carries no "
                         "recognized platform")
    if profile.get("platform") != ua_platform:
        raise ValueError(f"platform mismatch: the user agent says "
                         f"{ua_platform} but the profile says "
                         f"{profile.get('platform')!r}")
    hint = (profile.get("headers") or {}).get("sec-ch-ua-platform")
    if hint and str(hint).strip('"') != CH_PLATFORM[ua_platform]:
        raise ValueError(f"platform mismatch: sec-ch-ua-platform {hint!r} "
                         f"vs the user agent's {CH_PLATFORM[ua_platform]!r}")

    expected = pick_impersonate(user_agent)
    if profile.get("impersonate") != expected:
        raise ValueError(f"impersonate target {profile.get('impersonate')!r} "
                         f"does not match the user agent (expected "
                         f"{expected!r})")


# ------------------------------------------------- the pool (8.3, M10.3.4)
#
# 'Keep profiles.pool_size active profiles, created lazily and
# persisted. A request takes a profile that fits the proxy's country
# (generating one if none fits). A profile stays bound to one proxy for
# a session. After rotate_after_requests requests, or after a block
# when rotate_after_block is true, the profile is retired and a new one
# is generated; retired profiles keep their rows for statistics
# (blocks, uses).'
#
# The stays-bound-to-one-proxy half is the ACCESS CLIENT's composition:
# the sticky session_key keeps the proxy (7.3.3) and the client keeps
# this profile for the same session's requests - the pool itself is
# country-fit + LRU + lazy generation + the cap (logged in DECISIONS).
# A countryless proxy (or a direct request) imposes no fit - any active
# profile answers; an EMPTY pool falls back to the geo table's first
# country (the owner's home, EG - logged in DECISIONS).


def _active_filter():
    from sqlalchemy import or_

    from buyerintel.db.models import FingerprintProfile

    return or_(FingerprintProfile.retired.is_(False),
               FingerprintProfile.retired.is_(None))


def take_profile(session, country: str | None, *, profiles,
                 now=None) -> FingerprintProfile:
    """One pool decision (8.3): the least-recently-used ACTIVE profile
    that fits `country` (None = any country), or a freshly generated and
    persisted one when none fits. The cap (`pool_size`) counts ACTIVE
    profiles only; at the cap the LRU active profile - any country - is
    retired to fit. The generated row carries the full spec JSON,
    created_at/last_used_at on the fake clock and the user_data_dir
    (8.4). Commits."""

    from buyerintel.access.sessions import ensure_user_data_dir
    from buyerintel.db.models import FingerprintProfile

    now = now if now is not None else utcnow()
    country = (country or "").upper() or None
    query = session.query(FingerprintProfile).filter(_active_filter())
    if country:
        query = query.filter(FingerprintProfile.country == country)
    row = (query.order_by(FingerprintProfile.last_used_at.asc().nulls_first(),
                          FingerprintProfile.id.asc()).first())
    if row is not None:
        return row

    # generate one (8.3: 'generating one if none fits')
    if country is None:
        # no fit imposed and the pool is empty: the geo table's first
        # country (the owner's home) - logged in DECISIONS
        country = next(iter(geo_profiles()))
    active = (session.query(FingerprintProfile)
              .filter(_active_filter()).count())
    if active >= profiles.pool_size:
        lru = (session.query(FingerprintProfile).filter(_active_filter())
               .order_by(FingerprintProfile.last_used_at.asc().nulls_first(),
                         FingerprintProfile.id.asc()).first())
        if lru is not None:
            retire(session, lru)
            log.info("profile %s retired by the pool cap (pool_size=%d) to "
                     "fit country %s", lru.id, profiles.pool_size, country)
    spec = generate_profile(country)
    new = FingerprintProfile(
        spec=spec, country=spec["country"], created_at=now,
        last_used_at=None, uses=0, blocks=0, retired=False,
        user_data_dir=str(ensure_user_data_dir(
            spec["id"], persist_dir=profiles.persist_dir)))
    session.add(new)
    session.commit()
    return new


def record_use(session, profile, *, profiles, now=None) -> bool:
    """8.3: after `rotate_after_requests` requests the profile is
    retired (and the next take generates a new one). uses += 1,
    last_used_at = now. Returns True when this use rotated the profile.
    Commits."""
    now = now if now is not None else utcnow()
    profile.uses = (profile.uses or 0) + 1
    profile.last_used_at = now
    rotated = False
    if (profiles.rotate_after_requests or 0) > 0 \
            and profile.uses >= profiles.rotate_after_requests:
        profile.retired = True
        rotated = True
        log.info("profile %s retired after %d requests", profile.id,
                 profile.uses)
    session.commit()
    return rotated


def record_block(session, profile, *, profiles, now=None) -> bool:
    """8.3: after a block, when `rotate_after_block` is true, the profile
    is retired immediately. blocks += 1. Returns True when retired.
    Commits."""
    now = now if now is not None else utcnow()
    profile.blocks = (profile.blocks or 0) + 1
    rotated = bool(profiles.rotate_after_block)
    if rotated:
        profile.retired = True
        log.info("profile %s retired after a block (blocks=%d)",
                 profile.id, profile.blocks)
    session.commit()
    return rotated


def retire(session, profile) -> None:
    """8.3: retired = True - the ROW IS KEPT for statistics (blocks,
    uses). Commits. The profile's FlareSolverr sessions are destroyed
    (10.4); a down service never breaks a retire."""
    profile.retired = True
    session.commit()
    try:
        from buyerintel.access.flaresolverr import destroy_profile_sessions

        destroy_profile_sessions(profile.id)
    except Exception as exc:   # noqa: BLE001 - the retire is done
        log.info("flaresolverr session cleanup skipped: %s", exc)
