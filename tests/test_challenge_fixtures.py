"""CHALLENGE FIXTURE tests (05_M10 task M10.4.2, section 9.1's kind table -
tests BEFORE the fixtures/config exist).

- `config/challenge_kinds.yaml` lists EVERY kind from 9.1's table (pinned
  here verbatim) with a status: `captured` (a fixture exists under
  tests/fixtures/challenges/<kind>/) or `pending_fixture` (no
  vendor-documented or captured demo page exists yet; listed under
  Unverified).
- Every captured kind's fixture is page.html + metadata.json (written by
  the M10.4.1 capture tools), outcome ok, and the page.html carries the
  kind's 9.1 signal markers.
- The widget fixtures use the VENDORS' DOCUMENTED TEST SITEKEYS (rule A4:
  the sources are the vendor documents opened on 2026-12-02 - the
  reCAPTCHA FAQ's automated-testing key pair, hCaptcha's test key set,
  Cloudflare's Turnstile testing sitekeys; no URL or key from memory).

A7: the tests only read committed files - no network.
"""
from __future__ import annotations

from pathlib import Path

import yaml

FIXTURES = Path("tests/fixtures/challenges")
CONFIG = Path("config/challenge_kinds.yaml")

# 9.1's kind names, verbatim from the table (read 2026-12-02)
SPEC_KINDS = [
    "cloudflare_interstitial",
    "cloudflare_turnstile",
    "recaptcha_v2",
    "recaptcha_v3",
    "hcaptcha",
    "google_sorry",
    "yandex_smartcaptcha",
    "baidu_verify",
    "generic_image_captcha",
    "consent_wall",
    "rate_limit_page",
]

# 9.1's signal column, pinned per kind (the markers a fixture must carry)
MARKERS = {
    "cloudflare_turnstile": ["cf-turnstile", "data-sitekey",
                             "challenges.cloudflare.com/turnstile"],
    "recaptcha_v2": ["g-recaptcha", "data-sitekey", "recaptcha/api.js"],
    "recaptcha_v3": ["recaptcha/api.js?render=", "grecaptcha.execute",
                     "data-action"],     # the v3 doc's own example page
    "hcaptcha": ["h-captcha", "data-sitekey", "js.hcaptcha.com"],
}

# the vendors' DOCUMENTED TEST sitekeys (the doc pages opened 2026-12-02;
# logged in docs/M10_CAPTURE_LOG.md)
TEST_SITEKEYS = {
    "recaptcha_v2": "6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI",
    "recaptcha_v3": "6LeIxAcTAAAAAJcZVRqyHh71UMIEGNQ_MXjiZKhI",
    "hcaptcha": "10000000-ffff-ffff-ffff-000000000001",
    "cloudflare_turnstile": "1x00000000000000000000AA",
}

VALID_STATUSES = {"captured", "pending_fixture"}


def _config() -> dict:
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def test_config_lists_every_kind_from_91():
    cfg = _config()
    kinds = cfg["challenge_kinds"]
    assert sorted(kinds) == sorted(SPEC_KINDS)
    for name, entry in kinds.items():
        assert entry["status"] in VALID_STATUSES, name
        assert entry.get("source"), name           # where the kind's signals come from
        assert entry.get("signals"), name          # 9.1's signal column, carried forward


def test_captured_kinds_have_fixtures_with_the_91_markers():
    cfg = _config()["challenge_kinds"]
    captured = [k for k, v in cfg.items() if v["status"] == "captured"]
    assert captured, "no kinds captured yet - the acceptance needs one per AVAILABLE kind"
    for name in captured:
        page = FIXTURES / name / "page.html"
        meta = FIXTURES / name / "metadata.json"
        assert page.is_file(), name
        assert meta.is_file(), name
        html = page.read_text(encoding="utf-8")
        for marker in MARKERS[name]:
            assert marker in html, f"{name}: marker {marker!r} missing"
        if name in TEST_SITEKEYS:
            assert TEST_SITEKEYS[name] in html, \
                f"{name}: the vendor-documented TEST sitekey is not in the fixture"


def test_captured_metadata_records_the_capture():
    """The metadata.json is the capture tool's own output: url, time,
    outcome ok, rung 1."""
    import json

    cfg = _config()["challenge_kinds"]
    for name, entry in cfg.items():
        if entry["status"] != "captured":
            continue
        meta = json.loads((FIXTURES / name / "metadata.json").read_text(
            encoding="utf-8"))
        assert meta["outcome"] == "ok", name
        assert meta["rung"] == 1, name
        assert meta["url"].startswith("http://127.0.0.1:"), (
            f"{name}: the fixture page must be a LOCAL capture "
            "(the vendor markup is served and captured, not fetched from "
            "memory)")
        assert meta["captured_at"].startswith("2026-12-02"), name


def test_pending_fixture_kinds_declare_what_is_missing():
    cfg = _config()["challenge_kinds"]
    pending = [k for k, v in cfg.items() if v["status"] == "pending_fixture"]
    assert "cloudflare_interstitial" in pending   # no vendor-documented demo exists
    for name in pending:
        entry = cfg[name]
        assert entry.get("note"), f"{name}: say WHY there is no fixture yet"
