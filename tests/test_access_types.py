"""ACCESS TYPES tests (05_M10 task M10.1.2 - tests BEFORE the module).

`access/types.py` defines Attempt, Challenge, Solution, FingerprintProfile,
the eleven OutcomeClasses of section 4.2, and the exceptions AccessError
(A8: subclasses the ladder's BlockedError so existing handlers keep
working), Deferred (S3: 'not now') and QuotaExhausted (a routing signal,
not a failure). Serialization test: no secrets in any repr (A3) - a
solved CAPTCHA token in Solution.value is masked, an Attempt carries
proxy IDS, never proxy URLs.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from buyerintel.enrich.fetch import BlockedError

# ------------------------------------------------------- outcome classes

def test_eleven_outcome_classes_match_section_4_2():
    from buyerintel.access.types import OutcomeClass

    expected = {
        "ok", "network", "rate_limited", "geo_block", "js_shell",
        "consent_wall", "challenge_cloudflare", "challenge_captcha",
        "challenge_unknown", "hard_block", "not_found",
    }
    assert {m.value for m in OutcomeClass} == expected
    assert len(OutcomeClass) == 11


# ---------------------------------------------------------------- attempt

def test_attempt_construction_and_serialization():
    from buyerintel.access.types import Attempt, OutcomeClass

    a = Attempt(rung=3, outcome=OutcomeClass.RATE_LIMITED, proxy_id=7,
                profile_id=2, http_status=429, ms=1200, bytes=8192,
                challenge="rate_limit_page", solver=None, cost_usd=0.0,
                note="cooling google.com")
    d = a.to_dict()
    assert d["outcome"] == "rate_limited"        # the section-4.3 string value
    assert d["proxy_id"] == 7 and d["bytes"] == 8192
    assert Attempt(rung=1, outcome="ok").to_dict()["cost_usd"] == 0.0


def test_attempt_repr_has_ids_never_urls():
    from buyerintel.access.types import Attempt

    a = Attempt(rung=2, outcome="ok", proxy_id=7, profile_id=2)
    text = repr(a)
    assert "proxy_id=7" in text
    assert "://" not in text and "proxy.example" not in text   # never a proxy URL


# --------------------------------------------------------------- challenge

def test_challenge_construction():
    from buyerintel.access.types import Challenge

    c = Challenge(kind="recaptcha_v2", page_url="https://x/sorry/",
                  sitekey="6LcABC", extra={"data_s": "XYZ"},
                  evidence=["g-recaptcha"], confidence=0.9)
    assert c.sitekey == "6LcABC" and c.extra["data_s"] == "XYZ"
    bare = Challenge(kind="rate_limit_page", page_url="https://x/")
    assert bare.sitekey is None and bare.extra == {}


# ---------------------------------------------------------------- solution

def test_solution_repr_masks_the_token():
    from buyerintel.access.types import Solution

    s = Solution(kind="token", value="03AGdqAbcSECRET-TOKEN-VALUE",
                 provider="nopecha", task_id="t-1", ms=2100)
    text = repr(s) + str(s)
    assert "03AGdqAbcSECRET-TOKEN-VALUE" not in text     # A3: no token in a repr
    assert "nopecha" in text and "token" in text
    assert s.value == "03AGdqAbcSECRET-TOKEN-VALUE"      # the value itself survives


def test_solution_cookies_kind_repr_is_safe():
    from buyerintel.access.types import Solution

    s = Solution(kind="cookies", value={"cf_clearance": "secretcookievalue1"},
                 provider="flaresolverr", ms=400)
    assert "secretcookievalue1" not in repr(s)


# ------------------------------------------------------ fingerprint profile

def test_fingerprint_profile_construction_and_roundtrip():
    import dataclasses

    from buyerintel.access.types import FingerprintProfile

    p = FingerprintProfile(
        id=1, country="DE", locale="de-DE", languages=["de-DE", "de", "en"],
        timezone_id="Europe/Berlin", viewport=(1920, 1080), platform="windows",
        impersonate="chrome131", user_agent="Mozilla/5.0 ... Chrome/131",
        headers={"Accept-Language": "de-DE,de;q=0.9"}, webgl=True,
        canvas_noise=True, webrtc_block=True, device_scale_factor=1.0,
        color_scheme="light")
    d = dataclasses.asdict(p)
    assert d["viewport"] == (1920, 1080) and d["platform"] == "windows"
    assert d["headers"]["Accept-Language"].startswith("de-DE")


# -------------------------------------------------------------- exceptions

def test_access_error_subclasses_blocked_error():
    """A8: existing `except BlockedError` handlers keep catching it."""
    from buyerintel.access.types import AccessError, Attempt, OutcomeClass

    attempts = [Attempt(rung=1, outcome="hard_block"),
                Attempt(rung=3, outcome="hard_block")]
    err = AccessError(OutcomeClass.HARD_BLOCK, attempts)
    assert isinstance(err, BlockedError)
    assert err.outcome_class == OutcomeClass.HARD_BLOCK
    assert err.attempts == attempts
    assert err.rung == 3                            # the last attempt's rung


def test_access_error_accepts_a_plain_string_class():
    from buyerintel.access.types import AccessError

    err = AccessError("network", [])
    assert err.outcome_class == "network"
    assert "network" in str(err)


def test_access_error_repr_has_no_secrets():
    from buyerintel.access.types import AccessError, Attempt

    err = AccessError("hard_block", [Attempt(rung=2, outcome="hard_block",
                                             proxy_id=9, note="blocked")])
    text = repr(err) + str(err)
    assert "://" not in text and "proxy.example" not in text


def test_deferred_carries_until_and_reason():
    """The attributes deferred_outcome() duck-types on."""
    from buyerintel.access.types import Deferred
    from buyerintel.pipeline.jobs._defer import deferred_outcome
    from buyerintel.timeutil import utcnow

    until = utcnow() + timedelta(minutes=15)
    exc = Deferred(until, "google_serp breaker open")
    assert exc.until == until and exc.reason == "google_serp breaker open"

    outcome = deferred_outcome(exc)                 # the real class drops in
    assert outcome.status == "retry" and outcome.run_after == until
    assert "breaker" in outcome.result["error"]


def test_quota_exhausted_is_a_routing_signal():
    from buyerintel.access.types import QuotaExhausted

    resets = datetime(2026, 12, 2, 3, 0, 0)
    exc = QuotaExhausted("nopecha:day", used=100, cap=100, resets_at=resets)
    assert exc.scope == "nopecha:day"
    assert exc.used == 100 and exc.cap == 100 and exc.resets_at == resets
    assert isinstance(exc, Exception)               # raised, not a failure class
    assert "nopecha:day" in str(exc)
