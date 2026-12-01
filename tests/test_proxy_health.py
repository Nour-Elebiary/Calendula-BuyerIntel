"""PROXY HEALTH tests (05_M10 section 7.2, task M10.2.2 - tests BEFORE the
module).

`access/proxy_health.py`: `check_proxy` (one check through one proxy,
httpx `proxy=` - the kwarg name verified by inspect for 0.28.1),
`check_all` (the loop the daily job and `proxy-test` call). Rules per
7.2 + 7.4: status 200/204 within timeout_s is ok; `latency_ms_ema` and
`last_checked` updated; ok raises success_ema by 0.1*(1-ema) and clears
fail_streak; a network failure lowers ema by 0.2*ema and increments
fail_streak; 3 consecutive network failures quarantine 30 minutes
(reason 'network'); TLS verification error quarantines immediately
(reason 'tls_untrusted'); never `verify=False`; a passing check REVIVES
a quarantined or dead proxy.

THE ACCEPTANCE: a local stub forward proxy proves the plumbing (a plain
HTTP request through the proxy returns 204); a stub that raises a
simulated TLS-verification error quarantines with 'tls_untrusted'
(`cryptography` is not installed, so a real self-cert stub is impossible
- the task explicitly allows the simulated error).

Country: by tag only - `geo_check_url` is NOT defined in access.yaml and
its response format has no live capture (A4), so the geo hook is a
documented no-op until a capture exists.
"""
from __future__ import annotations

import ssl
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from buyerintel.access.proxies import parse_proxy_line, sync_file_proxies
from buyerintel.db.models import Proxy
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)     # safely after the seeded added_at

CHECK_URL = "http://stub.invalid/generate_204"   # never fetched directly


class _StubProxyHandler(BaseHTTPRequestHandler):
    """A forward-proxy stub: any request (absolute-URI form, as a proxy
    receives it) is answered 204 - the health check's success signal."""

    def do_GET(self):  # noqa: N802 - http.server API
        self.send_response(204)
        self.end_headers()

    def do_CONNECT(self):  # noqa: N802 - not used for plain-HTTP checks
        self.send_response(403)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def stub_proxy():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubProxyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _seed_proxy(session, url, **kw):
    entry = parse_proxy_line(url)
    sync_file_proxies(session, [entry], now=None)
    row = session.query(Proxy).filter_by(url_hash=entry.url_hash).one()
    for key, value in kw.items():
        setattr(row, key, value)
    session.commit()
    return row


# ----------------------------------------------------------------- plumbing

def test_health_check_through_the_local_stub_proxy(session, stub_proxy):
    """THE ACCEPTANCE (half 1): the request goes THROUGH the stub proxy
    (httpx proxy= plumbing) and the 204 marks the proxy healthy."""
    from buyerintel.access.proxy_health import check_proxy

    row = _seed_proxy(session, stub_proxy)          # the stub proxy itself
    result = check_proxy(session, row, check_url=CHECK_URL, timeout_s=10,
                         now=NOW)
    assert result.ok is True and result.outcome == "ok"
    assert result.status_code == 204
    session.refresh(row)
    assert row.status == "active"
    assert row.last_ok == NOW and row.last_checked == NOW
    assert row.fail_streak == 0
    assert row.latency_ms_ema is not None and row.latency_ms_ema >= 0
    assert row.success_ema > 0.5                    # the ema rose from 0.5


def test_success_ema_rises_and_never_exceeds_one(session):

    row = _seed_proxy(session, "http://never-actually-called.example:1",
                      success_ema=0.99)
    # a failing transport (unroutable) would LOWER it; instead simulate ok
    class _FakeResponse:
        status_code = 200

    session.refresh(row)
    from buyerintel.access.proxy_health import _apply_ok

    _apply_ok(session, row, latency_ms=100, now=NOW)
    assert row.success_ema <= 1.0
    assert row.success_ema == pytest.approx(0.99 + 0.1 * (1 - 0.99), abs=1e-9)


def test_network_failure_lowers_ema_and_fails_after_three(session):
    """A proxy that cannot connect: ema down, fail_streak up; the THIRD
    consecutive failure quarantines for 30 minutes (reason 'network')."""
    from buyerintel.access.proxy_health import check_proxy

    row = _seed_proxy(session, "http://127.0.0.1:1/x",       # nothing listens
                      success_ema=0.5)
    before = row.success_ema
    for i in range(1, 4):
        result = check_proxy(session, row, check_url=CHECK_URL,
                             timeout_s=2, now=NOW + timedelta(minutes=i))
        assert result.ok is False and result.outcome == "network"
    session.refresh(row)
    assert row.fail_streak == 3
    assert row.status == "quarantined"
    assert row.quarantine_reason == "network"
    assert row.success_ema < before


def test_ten_network_failures_mark_dead(session):
    from buyerintel.access.proxy_health import check_proxy

    row = _seed_proxy(session, "http://127.0.0.1:1/y")
    for i in range(10):
        check_proxy(session, row, check_url=CHECK_URL, timeout_s=2,
                    now=NOW + timedelta(minutes=i))
    session.refresh(row)
    assert row.status == "dead"
    assert row.fail_streak == 10


def test_tls_verification_error_quarantines_tls_untrusted(session, monkeypatch):
    """THE ACCEPTANCE (half 2): a simulated TLS-verification failure (the
    real-cause shape httpx surfaces for an untrusted certificate)
    quarantines immediately with reason 'tls_untrusted'."""
    from buyerintel.access.proxy_health import check_proxy

    row = _seed_proxy(session, "http://evil-intercept.example:8080",
                      status="active")

    def _tls_boom(url, **kwargs):
        try:
            raise ssl.SSLCertVerificationError(
                1, "certificate verify failed: self-signed certificate")
        except ssl.SSLCertVerificationError as cause:
            raise httpx.ConnectError(str(cause)) from cause

    monkeypatch.setattr("buyerintel.access.proxy_health._http_get", _tls_boom)
    result = check_proxy(session, row, check_url="https://target.example/",
                         timeout_s=5, now=NOW)
    assert result.ok is False and result.outcome == "tls_untrusted"
    session.refresh(row)
    assert row.status == "quarantined"
    assert row.quarantine_reason == "tls_untrusted"


def test_never_verify_false():
    """7.2: 'never pass verify=False through a proxy' - the module must
    not contain it (a TLS error quarantines, it never disables trust)."""

    from buyerintel.config import PROJECT_ROOT

    source = (PROJECT_ROOT / "src" / "buyerintel" / "access"
              / "proxy_health.py").read_text(encoding="utf-8")
    assert "verify=False" not in source
    assert "verify = False" not in source


def test_passing_check_revives_quarantined_and_dead(session, stub_proxy):
    """7.4: 'Quarantined proxies are re-tested by the health loop'; 'ten
    mark it dead until the file or health check revives it'."""
    from buyerintel.access.proxy_health import check_proxy

    port = stub_proxy.rsplit(":", 1)[-1]
    for i, start_status in enumerate(("quarantined", "dead"), 1):
        row = _seed_proxy(session, f"http://revive{i}:p@127.0.0.1:{port}",
                          status=start_status, fail_streak=5,
                          quarantine_reason="network")
        result = check_proxy(session, row, check_url=CHECK_URL,
                             timeout_s=10, now=NOW)
        assert result.ok is True
        session.refresh(row)
        assert row.status == "active"
        assert row.quarantine_reason is None
        assert row.fail_streak == 0


def test_check_all_sweeps_every_proxy_and_counts(session, stub_proxy, monkeypatch):
    from buyerintel.access.proxy_health import check_all

    port = stub_proxy.rsplit(":", 1)[-1]
    _seed_proxy(session, f"http://sweep-ok:p@127.0.0.1:{port}")
    _seed_proxy(session, "http://sweep-dead:p@127.0.0.1:1")   # nothing listens

    stats = check_all(session, check_url=CHECK_URL, timeout_s=10, now=NOW)
    assert stats["checked"] == 2
    assert stats["ok"] == 1
    assert stats["network"] == 1


def test_country_by_tag_only_geo_hook_is_a_noop(session):
    """7.2's country detection: by tag (the country column from the
    file's country= tag). access.yaml defines no geo_check_url, and its
    response format has no live capture (A4) - the geo hook must be a
    no-op that never calls the network."""
    from buyerintel.access.proxy_health import resolve_country

    row = _seed_proxy(session, "http://tagged.example:1", country="DE")
    assert resolve_country(session, row, geo_check_url=None, now=NOW) == "DE"

    bare = _seed_proxy(session, "http://untagged.example:1", country=None)
    assert resolve_country(session, bare, geo_check_url=None, now=NOW) is None
