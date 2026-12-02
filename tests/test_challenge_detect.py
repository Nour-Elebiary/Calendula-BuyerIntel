"""CHALLENGE DETECTOR tests (05_M10 section 9.1, task M10.4.3 - tests
BEFORE the code, in access/challenge.py per the task line).

- `detect(url, status=None, headers=None, html="") -> Challenge | None`:
  cheap string/tag checks, NO network. Positive tests per FIXTURE (the
  M10.4.2 captures - the four widget kinds with the vendors'
  documented TEST sitekeys) and negative tests on ordinary pages.
- The extraction functions per kind (9.1: 'a function per kind
  (extract_recaptcha_v2(html) -> sitekey, data_s, and so on), tested on
  the fixtures').
- The coarse `looks_blocked` fallback maps to kind `challenge_unknown`.
- THE 9.1 CACHE RULE: a page with a challenge is never cached - the
  ladder runs detect() on every rung result BEFORE _cache_put, and a
  detected challenge raises BlockedError (escalates / propagates under
  only_rung) so the page is never stored.

A7: file reads + monkeypatched rungs only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from buyerintel.access.types import Challenge
from buyerintel.timeutil import utcnow

FIXTURES = Path("tests/fixtures/challenges")

# the vendors' DOCUMENTED TEST sitekeys (same pins as test_challenge_fixtures)
SITEKEYS = {
    "recaptcha_v2": "6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI",
    "recaptcha_v3": "6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI",
    "hcaptcha": "10000000-ffff-ffff-ffff-000000000001",
    "cloudflare_turnstile": "1x00000000000000000000AA",
}

ORDINARY_PAGE = """<html><head><title>Acme GmbH - Contact</title></head>
<body><nav><a href="/">Home</a></nav>
<h1>Contact us</h1>
<form action="/contact" method="POST">
<input type="text" name="name"><input type="email" name="email">
<textarea name="message"></textarea>
<img src="/logo.png" alt="logo">
<button type="submit">Send message</button>
</form>
<p>We may ask you to complete a captcha to protect the form.</p>
</body></html>"""


# ------------------------------------------------- positive per fixture

@pytest.mark.parametrize("kind", sorted(SITEKEYS))
def test_detect_positive_per_fixture(kind):
    """THE ACCEPTANCE: a positive test per fixture - each M10.4.2 capture
    detects as its kind with the vendor-documented TEST sitekey."""
    from buyerintel.access.challenge import detect

    meta = json.loads((FIXTURES / kind / "metadata.json").read_text(
        encoding="utf-8"))
    html = (FIXTURES / kind / "page.html").read_text(encoding="utf-8")
    found = detect(meta["url"], status=200, headers={}, html=html)
    assert found is not None, kind
    assert found.kind == kind
    assert found.sitekey == SITEKEYS[kind]
    assert found.page_url == meta["url"]
    assert found.evidence and found.confidence >= 0.75


# ------------------------------------------------- negative, ordinary

def test_ordinary_pages_detect_nothing():
    from buyerintel.access.challenge import detect

    url = "https://acme.example.com/contact"
    assert detect(url, status=200, headers={}, html=ORDINARY_PAGE) is None
    assert detect(url, status=200, headers={}, html="") is None
    # a 404 is not a challenge (looks_blocked's rule: a real miss)
    assert detect(url, status=404, headers={}, html="<html></html>") is None
    # the WORD captcha in prose without a widget or input is nothing
    assert detect(url, status=200, headers={}, html=ORDINARY_PAGE) is None


# ------------------------------------------ the non-fixture kinds (9.1)

def test_cloudflare_interstitial_by_status_title_and_headers():
    from buyerintel.access.challenge import detect

    url = "https://protected.example.com/"
    page = ("<html><head><title>Just a moment...</title></head>"
            "<body>Checking if the request is secure. cf_chl_opt=1"
            " /cdn-cgi/challenge-platform/h/g/orchestrate</body></html>")
    found = detect(url, status=403, headers={}, html=page)
    assert found and found.kind == "cloudflare_interstitial"
    assert found.confidence >= 0.9
    # the response header alone (a 503 with nothing else)
    found = detect(url, status=503, headers={"cf-mitigated": "challenge"},
                   html="")
    assert found and found.kind == "cloudflare_interstitial"
    found = detect(url, status=200, headers={"server": "cloudflare"},
                   html="<html></html>")
    assert found is None      # server header alone is not a challenge


def test_google_sorry_by_url_path():
    from buyerintel.access.challenge import detect

    found = detect("https://www.google.com/sorry/index?continue=x",
                   status=200, headers={}, html="<html></html>")
    assert found and found.kind == "google_sorry"
    # a google host WITHOUT /sorry/ is nothing
    assert detect("https://www.google.com/search?q=x", status=200,
                  headers={}, html="<html></html>") is None


def test_yandex_smartcaptcha_markers():
    from buyerintel.access.challenge import detect

    page = ('<div class="smart-captcha" data-sitekey="YAN-KEY"></div>')
    found = detect("https://yandex.example/", status=200, headers={},
                   html=page)
    assert found and found.kind == "yandex_smartcaptcha"
    assert found.sitekey == "YAN-KEY"
    # the spec's URL signal
    found = detect("https://yandex.example/showcaptcha", status=200,
                   headers={}, html="<html></html>")
    assert found and found.kind == "yandex_smartcaptcha"


def test_rate_limit_page_by_status_and_text():
    from buyerintel.access.challenge import detect

    found = detect("https://e.example/", status=429, headers={},
                   html="<html></html>")
    assert found and found.kind == "rate_limit_page"
    page = "<html><body><p>Unusual traffic from your computer network. " \
           "Too many requests.</p></body></html>"
    found = detect("https://e.example/", status=200, headers={}, html=page)
    assert found and found.kind == "rate_limit_page"


def test_consent_wall_by_host_and_button_text():
    from buyerintel.access.challenge import detect

    found = detect("https://consent.google.com/m?continue=x", status=200,
                   headers={}, html="<html><body><form></form></body></html>")
    assert found and found.kind == "consent_wall" and found.confidence >= 0.9
    # the accept list (German) in a form button - lower confidence
    page = ('<html><body><form action="/consent">'
            '<button>Alle akzeptieren</button></form></body></html>')
    found = detect("https://www.example.de/", status=200, headers={},
                   html=page)
    assert found and found.kind == "consent_wall" and found.confidence < 0.9


def test_generic_image_captcha_needs_input_and_img():
    from buyerintel.access.challenge import detect

    page = ('<form><img src="/captcha.png" alt="captcha">'
            '<input type="text" name="captcha_code"></form>')
    found = detect("https://old.example/login", status=200, headers={},
                   html=page)
    assert found and found.kind == "generic_image_captcha"
    # the input alone (no img) is not the kind
    assert detect("https://old.example/login", status=200, headers={},
                  html='<input type="text" name="captcha_code">') is None


def test_baidu_verify_has_no_detector_until_a_capture():
    """DECISIONS: 9.1 names no concrete marker for baidu_verify ('a
    redirect to a Baidu verification host or a slider or rotation
    widget') - inventing one from memory would break A4; the kind stays
    pending_fixture and unknown-looking pages fall through to
    challenge_unknown via looks_blocked's markers."""
    from buyerintel.access.challenge import detect

    assert detect("https://www.baidu.com/s?wd=x", status=200, headers={},
                  html="<html></html>") is None


def test_unknown_fallback_from_looks_blocked_markers():
    """9.1: 'the coarse looks_blocked(status, html) stays as a fallback
    and maps to challenge_unknown'."""
    from buyerintel.access.challenge import detect

    page = "<html><body>Attention Required! | Checking your browser " \
           "before accessing.</body></html>"
    found = detect("https://old.example/", status=200, headers={}, html=page)
    assert found and found.kind == "challenge_unknown" and found.confidence < 0.6


# ----------------------------------------------- the extraction functions

def test_extract_recaptcha_v2_sitekey_and_data_s():
    from buyerintel.access.challenge import extract_recaptcha_v2

    html = (FIXTURES / "recaptcha_v2" / "page.html").read_text(
        encoding="utf-8")
    sitekey, data_s = extract_recaptcha_v2(html)
    assert sitekey == SITEKEYS["recaptcha_v2"] and data_s is None
    # the data-s hidden field (9.1: 'sometimes a data-s value')
    sitekey, data_s = extract_recaptcha_v2(
        '<div class="g-recaptcha" data-sitekey="K1"></div>'
        '<input type="hidden" name="data-s" value="DS42">')
    assert sitekey == "K1" and data_s == "DS42"
    # the anchor-iframe route (9.1: an iframe recaptcha/api2/anchor with k=)
    sitekey, data_s = extract_recaptcha_v2(
        '<iframe src="https://www.google.com/recaptcha/api2/anchor?ar=1&k=K2"></iframe>')
    assert sitekey == "K2"


def test_extract_recaptcha_v3_sitekey_and_action():
    from buyerintel.access.challenge import extract_recaptcha_v3

    html = (FIXTURES / "recaptcha_v3" / "page.html").read_text(
        encoding="utf-8")
    sitekey, action = extract_recaptcha_v3(html)
    assert sitekey == SITEKEYS["recaptcha_v3"]
    assert action == "submit"      # data-action on the doc's example button


def test_extract_hcaptcha_and_turnstile_sitekeys():
    from buyerintel.access.challenge import extract_hcaptcha, extract_turnstile

    h = (FIXTURES / "hcaptcha" / "page.html").read_text(encoding="utf-8")
    t = (FIXTURES / "cloudflare_turnstile" / "page.html").read_text(
        encoding="utf-8")
    assert extract_hcaptcha(h) == SITEKEYS["hcaptcha"]
    assert extract_turnstile(t) == SITEKEYS["cloudflare_turnstile"]
    assert extract_hcaptcha("no widget") is None
    assert extract_turnstile("no widget") is None


# ------------------------------------------------- the 9.1 cache rule

def test_ladder_never_caches_a_challenge_page(session, monkeypatch):
    """9.1: detection runs on every response BEFORE it is cached; a page
    with a challenge is never cached. A rung-1 result carrying the v2
    fixture's widget raises BlockedError (escalation proceeds) and the
    cache stays empty."""
    from buyerintel.db.models import SearchCache
    from buyerintel.enrich import fetch as fetch_mod
    from buyerintel.enrich.fetch import BlockedError, FetchLadder

    widget_html = (FIXTURES / "recaptcha_v2" / "page.html").read_text(
        encoding="utf-8")

    def fake_rung1(url, timeout):
        return widget_html

    monkeypatch.setattr(fetch_mod, "_rung1_direct", fake_rung1)
    ladder = FetchLadder(session, config={"ladder": {
        "rung2_scrapling_stealth": False, "rung3_scrapling_dynamic": True,
        "rung4_botasaurus": False, "rung5_flaresolverr": False,
        "rung6_captcha": False}})

    with pytest.raises(BlockedError):
        ladder.fetch("https://shop.example/checkout")
    # every rung was blocked by the detected challenge - nothing cached
    count = session.query(SearchCache).filter(
        SearchCache.engine == "ladder").count()
    assert count == 0


def test_ladder_escalates_past_a_widget_page_to_a_clean_rung(
        session, monkeypatch):
    """Rung 1 returns a widget page (challenge -> blocked, NOT cached);
    rung 3 returns a clean page (no challenge) which IS cached."""
    from buyerintel.db.models import SearchCache
    from buyerintel.enrich import fetch as fetch_mod
    from buyerintel.enrich.fetch import FetchLadder

    widget_html = (FIXTURES / "hcaptcha" / "page.html").read_text(
        encoding="utf-8")

    def fake_rung1(url, timeout):
        return widget_html

    def fake_rung3(url, page_action=None):
        return "<html><body>clean rendered content</body></html>"

    monkeypatch.setattr(fetch_mod, "_rung1_direct", fake_rung1)
    monkeypatch.setattr(fetch_mod, "_rung3_scrapling_dynamic", fake_rung3)
    ladder = FetchLadder(session, config={"ladder": {
        "rung2_scrapling_stealth": False, "rung3_scrapling_dynamic": True,
        "rung4_botasaurus": False, "rung5_flaresolverr": False,
        "rung6_captcha": False}})
    now = utcnow()
    result = ladder.fetch(f"https://shop.example/x?{now.timestamp()}")
    assert result.rung == 3
    cached = session.query(SearchCache).filter(
        SearchCache.engine == "ladder").all()
    assert len(cached) == 1
    assert "clean rendered content" in (cached[0].results_json or {}).get(
        "html", "")


def test_ladder_only_rung_with_a_challenge_propagates_and_stays_uncached(
        session, monkeypatch):
    """only_rung + a challenge: the rung's own BlockedError propagates
    (the capture tools' path) and nothing is cached."""
    from buyerintel.db.models import SearchCache
    from buyerintel.enrich import fetch as fetch_mod
    from buyerintel.enrich.fetch import BlockedError, FetchLadder

    widget_html = (FIXTURES / "cloudflare_turnstile" / "page.html").read_text(
        encoding="utf-8")

    def fake_rung1(url, timeout):
        return widget_html

    monkeypatch.setattr(fetch_mod, "_rung1_direct", fake_rung1)
    ladder = FetchLadder(session)
    with pytest.raises(BlockedError):
        ladder.fetch("https://shop.example/y", only_rung=1)
    assert session.query(SearchCache).filter(
        SearchCache.engine == "ladder").count() == 0


def test_challenge_to_dict_roundtrip():
    """The Challenge dataclass carries kind/page_url/sitekey/extra/
    evidence/confidence (types.py:82) - a dict roundtrip for attempt
    notes."""
    c = Challenge(kind="recaptcha_v2", page_url="https://x/",
                  sitekey="K", extra={"data_s": "S"},
                  evidence=["g-recaptcha"], confidence=0.9)
    d = c.to_dict() if hasattr(c, "to_dict") else vars(c)
    assert d["kind"] == "recaptcha_v2" and d["sitekey"] == "K"
