"""GEO PROFILES + GENERATOR + VALIDATOR tests (05_M10 section 8.1,
task M10.3.1 - tests BEFORE the module).

`access/profiles.py`: `geo_profiles()` / `geo_profile(country)` (the
config/geo_profiles.yaml table - country -> locale, Accept-Language
list, IANA timezone; the 20 countries section 8.1 names),
`generate_profile(country, *, platform=...)` (browserforge's
FingerprintGenerator - class names + arguments confirmed by inspect on
the installed version - with the curl_cffi impersonate target matching
the generated user agent), and `validate(profile)` enforcing section
8.1's consistency rules:

V1  the user agent's browser and major version equal the impersonate
    target's
V2  the platform in the user agent equals the platform in the
    client-hint headers (and the profile's platform field)
V3  timezone_id and locale follow the proxy's country from
    config/geo_profiles.yaml
V4  a profile never mixes a Windows user agent with macOS fonts or an
    Android viewport

Section 8.5: validator tests for every rule (deliberately bad profiles
assert the SPECIFIC error); a test that the generated profile's
impersonate target exists in BrowserType. No external network.
"""
from __future__ import annotations

import pytest

from buyerintel.access.profiles import (
    generate_profile,
    geo_profile,
    geo_profiles,
    impersonate_targets,
    parse_user_agent,
    pick_impersonate,
    validate,
)

GOOD = generate_profile("DE")

REQUIRED_COUNTRIES = {
    "EG": ("Africa/Cairo", "ar-EG"),
    "AE": ("Asia/Dubai", "ar-AE"),
    "SA": ("Asia/Riyadh", "ar-SA"),
    "TR": ("Europe/Istanbul", "tr-TR"),
    "DE": ("Europe/Berlin", "de-DE"),
    "FR": ("Europe/Paris", "fr-FR"),
    "IT": ("Europe/Rome", "it-IT"),
    "ES": ("Europe/Madrid", "es-ES"),
    "NL": ("Europe/Amsterdam", "nl-NL"),
    "BE": ("Europe/Brussels", "nl-BE"),
    "GB": ("Europe/London", "en-GB"),
    "US": ("America/New_York", "en-US"),
    "CA": ("America/Toronto", "en-CA"),
    "RU": ("Europe/Moscow", "ru-RU"),
    "CN": ("Asia/Shanghai", "zh-CN"),
    "KR": ("Asia/Seoul", "ko-KR"),
    "JP": ("Asia/Tokyo", "ja-JP"),
    "IN": ("Asia/Kolkata", "en-IN"),
    "BR": ("America/Sao_Paulo", "pt-BR"),
    "AU": ("Australia/Sydney", "en-AU"),
}


# ---------------------------------------------------------------- the yaml

def test_geo_profiles_yaml_has_all_required_countries():
    """8.1: 'fill at least' the 20 named countries with locale,
    Accept-Language list and IANA time zone."""
    table = geo_profiles()
    missing = set(REQUIRED_COUNTRIES) - set(table)
    assert not missing, f"missing countries: {sorted(missing)}"
    for code, (tz, locale) in REQUIRED_COUNTRIES.items():
        entry = geo_profile(code)
        assert entry["timezone"] == tz, code
        assert entry["locale"] == locale, code
        assert isinstance(entry["languages"], list) and entry["languages"], code


def test_geo_profile_unknown_country_is_none():
    assert geo_profile("XX") is None


# ------------------------------------------------------- the UA parser (R2)

def test_parse_user_agent_browser_and_major():
    assert parse_user_agent(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36") == (
        "chrome", 156)
    assert parse_user_agent(
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0") == (
        "edge", 150)
    assert parse_user_agent("Mozilla/5.0 (X11; Linux x86_64; rv:147.0) "
                            "Gecko/20100101 Firefox/147.0") == ("firefox", 147)


def test_pick_impersonate_matches_the_major_when_present():
    # a Chrome 150 UA gets chrome150 (the spec's own example) - it exists
    ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36")
    assert pick_impersonate(ua) == "chrome150"
    # a major absent from BrowserType (156): None - the GENERATOR must not
    # produce such a UA, the validator must reject it
    ua = ua.replace("Chrome/150", "Chrome/156")
    assert pick_impersonate(ua) is None


def test_impersonate_targets_exist_in_browsertype():
    """8.5: the generated profile's impersonate target exists in
    BrowserType (the installed curl_cffi list)."""
    targets = impersonate_targets()
    assert "chrome150" in targets          # the spec's example target
    for country in ("DE", "US", "JP", "BR", "EG"):
        spec = generate_profile(country)
        assert spec["impersonate"] in targets


# ----------------------------------------------------------- the generator

def test_generator_produces_a_valid_profile_for_every_country():
    for code in REQUIRED_COUNTRIES:
        spec = generate_profile(code)
        validate(spec)                      # must not raise
        assert spec["country"] == code
        assert spec["impersonate"] in impersonate_targets()
        assert spec["user_agent"] and spec["headers"]
        assert spec["viewport"]["width"] > 0 and spec["viewport"]["height"] > 0


def test_generator_profile_shape_has_every_section_81_field():
    for field in ("id", "country", "locale", "languages", "timezone_id",
                  "viewport", "platform", "impersonate", "user_agent",
                  "headers", "webgl", "canvas_noise", "webrtc_block",
                  "device_scale_factor", "color_scheme"):
        assert field in GOOD, field
    assert GOOD["platform"] in ("windows", "macos", "linux")
    assert isinstance(GOOD["headers"], dict) and GOOD["headers"]
    assert "User-Agent" in GOOD["headers"]
    assert GOOD["user_agent"] == GOOD["headers"]["User-Agent"]


def test_generator_platform_choices():
    for platform in ("windows", "macos", "linux"):
        spec = generate_profile("JP", platform=platform)
        validate(spec)
        assert spec["platform"] == platform


# --------------------------------------------------- the validator (8.1/8.5)

def test_validate_accepts_the_generated_profile():
    validate(GOOD)                          # must not raise


def test_v1_ua_major_must_equal_the_impersonate_target():
    """8.1 V1: the UA's browser and major version equal the impersonate
    target's - a Chrome 156 UA with chrome150 is REJECTED."""
    bad = dict(GOOD)
    bad["user_agent"] = GOOD["user_agent"].replace("Chrome/", "Chrome/156")
    bad["headers"] = {**GOOD["headers"], "User-Agent": bad["user_agent"]}
    bad["impersonate"] = "chrome150"
    with pytest.raises(ValueError, match="impersonate"):
        validate(bad)


def test_v1_ua_browser_must_equal_the_impersonate_target():
    """A Firefox UA (same platform token as GOOD) against a chrome
    impersonate target is REJECTED."""
    bad = dict(GOOD)
    if GOOD["platform"] == "windows":
        ff_ua = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:147.0) "
                 "Gecko/20100101 Firefox/147.0")
    elif GOOD["platform"] == "macos":
        ff_ua = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 14.7; rv:147.0) "
                 "Gecko/20100101 Firefox/147.0")
    else:
        ff_ua = ("Mozilla/5.0 (X11; Linux x86_64; rv:147.0) "
                 "Gecko/20100101 Firefox/147.0")
    bad["user_agent"] = ff_ua
    bad["headers"] = {**GOOD["headers"], "User-Agent": ff_ua}
    with pytest.raises(ValueError, match="impersonate"):
        validate(bad)


def test_v2_ua_platform_must_equal_the_client_hint():
    """8.1 V2: the platform in the UA equals the platform in the
    client-hint headers - macOS client hints under a Windows UA are
    REJECTED."""
    bad = dict(GOOD)
    bad["headers"] = {**GOOD["headers"],
                      "sec-ch-ua-platform": '"macOS"',
                      "sec-ch-ua-mobile": "?0"}
    with pytest.raises(ValueError, match="platform"):
        validate(bad)


def test_v2_ua_token_must_equal_the_profile_platform():
    """The mixing rule: a Windows UA under a macOS platform is REJECTED."""
    bad = dict(GOOD)
    if GOOD["platform"] != "macos":
        bad["platform"] = "macos"
    else:
        bad["platform"] = "windows"
    with pytest.raises(ValueError, match="platform"):
        validate(bad)


def test_v4_android_user_agents_are_rejected():
    """8.1: 'a profile never mixes a Windows user agent with macOS fonts
    or an Android viewport' - the generator only makes desktop profiles,
    so an Android UA is rejected outright."""
    bad = dict(GOOD)
    bad["user_agent"] = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) "
                         "AppleWebKit/537.36 (KHTML, like Gecko) "
                         "Chrome/131.0.0.0 Mobile Safari/537.36")
    bad["headers"] = {**GOOD["headers"], "User-Agent": bad["user_agent"]}
    with pytest.raises(ValueError, match="android"):
        validate(bad)


def test_v3_locale_languages_timezone_follow_the_country():
    """8.1 V3: timezone_id and locale follow the proxy's country from
    geo_profiles.yaml - a DE profile with US locale, Japanese languages
    and the Tokyo time zone is REJECTED (each rule named)."""
    bad = dict(GOOD)
    bad["locale"] = "en-US"
    with pytest.raises(ValueError, match="locale"):
        validate(bad)
    bad = dict(GOOD)
    bad["languages"] = ["ja-JP", "ja"]
    with pytest.raises(ValueError, match="languages"):
        validate(bad)
    bad = dict(GOOD)
    bad["timezone_id"] = "Asia/Tokyo"
    with pytest.raises(ValueError, match="timezone"):
        validate(bad)


def test_v3_unknown_country_is_rejected():
    bad = dict(GOOD)
    bad["country"] = "XX"
    with pytest.raises(ValueError, match="country"):
        validate(bad)
