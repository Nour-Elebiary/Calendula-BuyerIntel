"""FLARESOLVERR ADAPTER tests (05_M10 section 10.4, task M10.5.4 - bug
B9 - tests BEFORE the code, in access/flaresolverr.py).

The fake server below is a LOCAL http.server serving the DOCUMENTED
shapes (the FlareSolverr README, opened today 2026-12-02):

- health: `GET /` -> `{"status": "ok", "msg": "FlareSolverr is
  ready!", "version": ..., "userAgent": ...}` (the msg wording is a
  community report - the spec's own words; the adapter accepts either
  signal, see the DECISIONS row).
- `request.get` response: the page is `solution.response` (the README
  verbatim; the solution carries NO `html` key - the old code read
  `solution['html']` and returned NOTHING, which is bug B9).
- `sessions.create` / `sessions.destroy` carry the session id; create
  also supports a proxy WITH username/password (request.get does NOT,
  and its proxy is ignored when `session` is set - so the proxy rides
  on the session create).

A7: no network - everything runs against 127.0.0.1.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

PAGE = ("<!DOCTYPE html><html><head><title>shop</title></head>"
        "<body><p>real page content</p></body></html>")
CLEARANCE_COOKIE = {"name": "cf_clearance", "value": "c-1",
                    "domain": ".example.com", "path": "/",
                    "expires": 1900000000.0, "httpOnly": True,
                    "secure": True, "session": False,
                    "sameSite": "None"}
FLARE_UA = "Mozilla/5.0 flare-ua/1"

RAW_PLAIN = "http://10.5.0.1:8080"
RAW_WITH_CREDS = "http://bob:s3cret-pw@10.5.0.1:8080"


class FakeFlare:
    """The documented FlareSolverr, on 127.0.0.1. Records everything;
    `behavior` optionally replaces the request.get answer."""

    def __init__(self):
        self.lock = threading.Lock()
        self.gets = 0
        self.posts = []          # the parsed command payloads, in order
        self.created = []        # session ids handed to sessions.create
        self.destroyed = []      # session ids handed to sessions.destroy
        self.behavior = None     # fn(payload) -> body dict (or None)
        self.delay = 0.0
        self.spans = []          # (start, end) of each request.get serve

    def handler(self):
        fake = self

        class _H(BaseHTTPRequestHandler):
            def _json(self, body, code=200):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802 - http.server API
                with fake.lock:
                    fake.gets += 1
                self._json({"status": "ok",
                            "msg": "FlareSolverr is ready!",
                            "version": "v3.3.21",
                            "userAgent": FLARE_UA,
                            "started": 1700000000000})

            def do_POST(self):  # noqa: N802 - http.server API
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length))
                with fake.lock:
                    fake.posts.append(payload)
                cmd = payload.get("cmd")
                if cmd == "request.get":
                    started = time.monotonic()
                    if fake.delay:
                        time.sleep(fake.delay)
                    body = (fake.behavior(payload) if fake.behavior else {
                        "status": "ok", "message": "",
                        "startTimestamp": 1, "endTimestamp": 2,
                        "version": "v3.3.21",
                        "solution": {"url": payload.get("url"),
                                     "status": 200,
                                     "headers": {"content-type":
                                                 "text/html"},
                                     "response": PAGE,
                                     "cookies": [dict(CLEARANCE_COOKIE)],
                                     "userAgent": FLARE_UA}})
                    with fake.lock:
                        fake.spans.append((started, time.monotonic()))
                    self._json(body)
                    return
                if cmd == "sessions.create":
                    with fake.lock:
                        fake.created.append(payload.get("session"))
                    self._json({"status": "ok", "message": "",
                                "session": payload.get("session")
                                or "gen-1",
                                "sessions": [payload.get("session")
                                             or "gen-1"],
                                "version": "v3.3.21"})
                    return
                if cmd == "sessions.destroy":
                    with fake.lock:
                        fake.destroyed.append(payload.get("session"))
                    self._json({"status": "ok", "message": "",
                                "version": "v3.3.21"})
                    return
                self._json({"status": "error", "message": f"bad cmd"
                            f" {cmd}"}, 400)

            def log_message(self, *args):
                pass

        return _H

    def url(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.handler())
        threading.Thread(target=self.server.serve_forever,
                         daemon=True).start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self):
        server = getattr(self, "server", None)   # never started = nothing
        if server is not None:                   # to stop
            server.shutdown()


@pytest.fixture()
def flare():
    fake = FakeFlare()
    yield fake
    fake.stop()


@pytest.fixture()
def dead_port():
    # bind + close WITHOUT serving: shutdown() would block forever on a
    # server whose serve_forever never ran - only server_close() here
    server = ThreadingHTTPServer(("127.0.0.1", 0), FakeFlare().handler())
    port = server.server_address[1]
    server.server_close()
    return f"http://127.0.0.1:{port}"


def _adapter(flare, **kw):
    from buyerintel.access.flaresolverr import FlareSolverrAdapter

    return FlareSolverrAdapter(url=flare.url(), **kw)


# ------------------------------------------------------------- health (10.4)

def test_health_reports_the_version_and_user_agent(flare):
    adapter = _adapter(flare)
    data = adapter.health()
    assert data["msg"] == "FlareSolverr is ready!"
    assert data["version"] == "v3.3.21"
    assert data["userAgent"] == FLARE_UA


def test_health_down_is_flaresolverr_down(dead_port):
    from buyerintel.access.flaresolverr import (
        FlareSolverrAdapter,
        FlareSolverrError,
    )

    adapter = FlareSolverrAdapter(url=dead_port)
    with pytest.raises(FlareSolverrError, match="flaresolverr_down"):
        adapter.health()


def test_health_is_cached_for_60_seconds(flare):
    adapter = _adapter(flare)
    adapter.health()
    adapter.health()
    adapter.health()
    assert flare.gets == 1          # one GET, three answers
    adapter.health(force=True)
    assert flare.gets == 2


def test_health_cache_expires_when_the_ttl_passes(flare):
    adapter = _adapter(flare, health_ttl_s=0.0)
    adapter.health()
    adapter.health()
    assert flare.gets == 2


def test_a_json_without_the_ready_signal_is_not_ready(flare):
    from buyerintel.access.flaresolverr import FlareSolverrError

    adapter = _adapter(flare)

    class _Resp:                      # a service that answers but does
        def json(self):               # not say ready
            return {"status": "error", "msg": "still starting"}

    adapter._get = lambda url, timeout=None: _Resp()
    with pytest.raises(FlareSolverrError, match="flaresolverr_down"):
        adapter.health()


# ------------------------------------------- request.get + the B9 bug (10.4)

def test_request_get_returns_the_documented_solution(flare):
    adapter = _adapter(flare)
    solution = adapter.request_get("https://shop.example/")
    assert solution["response"] == PAGE        # the page is HERE
    assert solution["userAgent"] == FLARE_UA
    assert solution["cookies"] == [CLEARANCE_COOKIE]


def test_request_get_sends_cmd_url_and_max_timeout(flare):
    adapter = _adapter(flare, max_timeout_ms=45000)
    adapter.request_get("https://shop.example/")
    payload = flare.posts[0]
    assert payload["cmd"] == "request.get"
    assert payload["url"] == "https://shop.example/"
    assert payload["maxTimeout"] == 45000      # MILLISECONDS (10.4)


def test_request_get_error_status_raises_the_message(flare):
    from buyerintel.access.flaresolverr import FlareSolverrError

    flare.behavior = lambda payload: {
        "status": "error",
        "message": "Captcha detected but no automatic solver is "
                   "configured.", "version": "v3.3.21"}
    adapter = _adapter(flare)
    with pytest.raises(FlareSolverrError, match="Captcha detected"):
        adapter.request_get("https://shop.example/")


def test_request_get_proxy_parameter_credentialless(flare):
    adapter = _adapter(flare)
    adapter.request_get("https://shop.example/",
                        proxy={"url": "http://10.5.0.1:8080"})
    assert flare.posts[0]["proxy"] == {"url": "http://10.5.0.1:8080"}
    adapter.request_get("https://shop.example/", proxy=None)
    assert "proxy" not in flare.posts[1]


def test_request_get_sends_session_and_ttl_minutes(flare):
    adapter = _adapter(flare, session_ttl_min=10)
    adapter.request_get("https://shop.example/", session="sess-1",
                        session_ttl_min=10)
    payload = flare.posts[0]
    assert payload["session"] == "sess-1"
    assert payload["session_ttl_minutes"] == 10
    adapter.request_get("https://shop.example/")     # no session
    assert "session" not in flare.posts[1]


# ---------------------------------------------------- sessions (10.4 + 10.6)

def test_session_create_and_destroy(flare):
    adapter = _adapter(flare)
    sid = adapter.create_session("s-1")
    assert sid == "s-1"
    assert flare.created == ["s-1"]
    assert adapter.destroy_session("s-1") is True
    assert flare.destroyed == ["s-1"]


def test_one_session_per_host_profile_proxy(flare):
    """10.4: one FlareSolverr session per (host, profile); the key also
    carries the proxy because a session pins its exit IP (the spec's
    own clearance rule)."""
    adapter = _adapter(flare)
    a1 = adapter.session_for("shop.example", profile_key=7,
                             proxy_key=RAW_PLAIN)
    a2 = adapter.session_for("shop.example", profile_key=7,
                             proxy_key=RAW_PLAIN)
    assert a1 == a2 and len(flare.created) == 1
    adapter.session_for("shop.example", profile_key=7, proxy_key=None)
    adapter.session_for("other.example", profile_key=7, proxy_key=None)
    assert len(flare.created) == 3


def test_destroy_for_profile_destroys_and_clears(flare):
    adapter = _adapter(flare)
    adapter.session_for("a.example", profile_key=7, proxy_key=None)
    adapter.session_for("b.example", profile_key=7, proxy_key=None)
    adapter.session_for("a.example", profile_key=8, proxy_key=None)
    assert adapter.destroy_for_profile(7) == 2
    assert len(flare.destroyed) == 2
    adapter.session_for("a.example", profile_key=7, proxy_key=None)
    assert len(flare.created) == 4      # the map entry was cleared


def test_destroy_for_profile_survives_a_down_service(dead_port):
    """8.3: a retire must never fail because FlareSolverr is down."""
    from buyerintel.access.flaresolverr import FlareSolverrAdapter

    adapter = FlareSolverrAdapter(url=dead_port)
    adapter._sessions[("a.example", 7, None)] = "sess-x"
    assert adapter.destroy_for_profile(7) == 0
    assert adapter._sessions == {}


# -------------------------------------------------------- concurrency (10.4)

def test_calls_are_limited_to_one_at_a_time(flare):
    """FlareSolverr starts a browser per request (the README's warning):
    the adapter's concurrency limit is 1 by default - proven with two
    overlapping threaded calls against a slow fake."""
    flare.delay = 0.15
    adapter = _adapter(flare)
    threads = [threading.Thread(target=adapter.request_get,
                                args=("https://shop.example/",))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(flare.spans) == 2
    (s1, e1), (s2, e2) = sorted(flare.spans)
    assert e1 <= s2 + 0.01              # no overlap (10 ms slack)


# ------------------------------------------------------------ rung 5 (10.3)

def _ctx(proxy_url=None, cookies=None):
    from buyerintel.access.client import RungContext

    return RungContext(proxy_url=proxy_url, proxy_id=1,
                       profile={"id": 7, "user_agent": "UA/1",
                                "headers": {"User-Agent": "UA/1"}},
                       cookies=cookies)


def test_rung5_reads_the_response_field_not_html(flare):
    """BUG B9, the failing-test-first: the fake server's solution
    carries `response` and NO `html` key - the old code read
    solution['html'] and returned NOTHING."""
    from buyerintel.access.client import RungResponse
    from buyerintel.access.flaresolverr import rung5

    out = rung5("https://shop.example/", _ctx(),
                adapter=_adapter(flare, use_sessions=False))
    assert isinstance(out, RungResponse)
    assert out.html == PAGE
    assert out.status == 200
    assert out.cookies == [CLEARANCE_COOKIE]
    assert out.user_agent == FLARE_UA
    assert out.final_url == "https://shop.example/"


def test_rung5_down_is_a_technical_skip(dead_port):
    """10.4: down -> unavailable reason `flaresolverr_down`, never an
    exception that aborts the ladder (the M10.5.1 loop records the
    attempt and escalates - the raise is the recorded signal, as with
    rung 4's unavailability)."""
    from buyerintel.access.flaresolverr import FlareSolverrAdapter, rung5
    from buyerintel.enrich.fetch import BlockedError

    with pytest.raises(BlockedError, match="flaresolverr_down"):
        rung5("https://shop.example/", _ctx(),
              adapter=FlareSolverrAdapter(url=dead_port))


def test_rung5_credential_proxy_is_dropped_without_sessions(flare):
    """10.4: the request.get proxy only without credentials; a
    credential proxy is skipped WITH a note (7.5)."""
    from buyerintel.access.flaresolverr import rung5

    out = rung5("https://shop.example/", _ctx(proxy_url=RAW_WITH_CREDS),
                adapter=_adapter(flare, use_sessions=False))
    assert "proxy" not in flare.posts[0]
    assert any("credential" in n.lower() for n in out.notes)
    out = rung5("https://shop.example/", _ctx(proxy_url=RAW_PLAIN),
                adapter=_adapter(flare, use_sessions=False))
    assert flare.posts[1]["proxy"] == {"url": RAW_PLAIN}


def test_rung5_with_sessions_puts_the_proxy_in_the_create(flare):
    """The README (opened today): request.get's proxy is IGNORED when a
    session is set; sessions.create supports username/password. So the
    FULL credential form rides on the create, and request.get carries
    none."""
    from buyerintel.access.flaresolverr import rung5

    out = rung5("https://shop.example/", _ctx(proxy_url=RAW_WITH_CREDS),
                adapter=_adapter(flare, use_sessions=True))
    create = next(p for p in flare.posts
                  if p["cmd"] == "sessions.create")
    assert create["proxy"] == {"url": "http://10.5.0.1:8080",
                               "username": "bob",
                               "password": "s3cret-pw"}
    request = next(p for p in flare.posts if p["cmd"] == "request.get")
    assert "proxy" not in request
    assert request["session"]           # the request rode the session
    assert out.html == PAGE


def test_rung5_passes_the_stored_cookies(flare):
    """10.4 cookie reuse, the request side: ctx.cookies (the public
    site cookies of 8.4) ride on request.get as {name, value}."""
    from buyerintel.access.flaresolverr import rung5

    rung5("https://shop.example/",
          _ctx(cookies=[{"name": "cf_clearance", "value": "c-1",
                         "domain": ".example.com"}]),
          adapter=_adapter(flare, use_sessions=False))
    assert flare.posts[0]["cookies"] == [{"name": "cf_clearance",
                                          "value": "c-1"}]


def test_build_rungs_includes_rung5_when_the_flag_is_on():
    from buyerintel.access.rungs import build_rungs

    on = build_rungs(cfg=None, ladder={
        "rung2_scrapling_stealth": False, "rung3_scrapling_dynamic":
        False, "rung4_botasaurus": False, "rung5_flaresolverr": True})
    assert set(on) == {1, 5}
    off = build_rungs(cfg=None, ladder={"rung5_flaresolverr": False})
    assert 5 not in off


# --------------------------------------------- the client's store (8.4/10.4)

def test_the_client_stores_flaresolverr_cookies_and_user_agent(
        session, tmp_path, monkeypatch):
    """10.4: the returned cookies AND user agent land in session_state
    for (host, profile, proxy) - the earning UA is the returned one."""
    from types import SimpleNamespace

    from buyerintel.access import memory as memory_mod
    from buyerintel.access.client import AccessClient, RungResponse
    from buyerintel.access.config import AccessConfig, BreakerConfig
    from buyerintel.db.models import FingerprintProfile, Proxy, SessionState

    monkeypatch.setattr(memory_mod, "DEFAULT_PATH",
                        tmp_path / "memory.json")
    session.add(Proxy(id=1, url_hash="hash1", status="active"))
    session.add(FingerprintProfile(id=7, spec={"user_agent": "UA/1"}))
    session.commit()

    cf_html = ("<html><head><title>Just a moment...</title></head>"
               "<body>cf-chl</body></html>")

    def cf_rung(url, ctx):
        return RungResponse(html=cf_html, status=403)

    def flare_rung(url, ctx):
        return RungResponse(
            html=("<html><body>" + "real page content " * 50
                  + "</body></html>"),        # > the 500 visible minimum
            status=200,
            cookies=[dict(CLEARANCE_COOKIE)],
            user_agent=FLARE_UA)

    def pick(url, host, **kw):
        return (SimpleNamespace(id=1, url_hash="hash1"),
                {"id": 7, "user_agent": "UA/1"})

    client = AccessClient(
        session, config=AccessConfig(
            max_rotations=3,
            breaker=BreakerConfig(challenges=3, window_minutes=10,
                                  breaker_minutes=60)),
        rungs={1: cf_rung, 3: cf_rung, 5: flare_rung},
        pick_context=pick)
    out = client.get("https://shop.example/", purpose="page")
    assert out.rung == 5 and out.attempts[-1].outcome == "ok"
    row = session.query(SessionState).one()
    assert row.user_agent == FLARE_UA
    assert row.cookies == [CLEARANCE_COOKIE]


# ------------------------------------------------- the B9 fix in the legacy
# ------------------------------------------------------------- enrich path

def test_the_legacy_enrich_rung5_also_reads_response(monkeypatch):
    """The B9 fix covers the legacy enrich path too: solution.response,
    not solution.html."""
    from buyerintel.enrich import challenges, fetch

    monkeypatch.setattr(
        challenges, "flaresolverr_fetch",
        lambda url, **kw: {"response": PAGE, "cookies": [],
                           "userAgent": FLARE_UA})
    assert fetch._rung5_flaresolverr("https://shop.example/") == PAGE


# ------------------------------------------------- the CLI health check (13.1)

def test_flaresolverr_check_reports_the_version_and_agent(
        flare, monkeypatch):
    from typer.testing import CliRunner

    import buyerintel.access.flaresolverr as fl
    from buyerintel.cli import app

    runner = CliRunner()
    adapter = _adapter(flare)
    monkeypatch.setattr(fl, "get_adapter", lambda: adapter)
    result = runner.invoke(app, ["flaresolverr-check"])
    assert result.exit_code == 0, result.output
    assert "v3.3.21" in result.output and FLARE_UA in result.output


def test_flaresolverr_check_reports_down(monkeypatch, dead_port):
    from typer.testing import CliRunner

    import buyerintel.access.flaresolverr as fl
    from buyerintel.cli import app

    runner = CliRunner()

    class _Down:
        @staticmethod
        def health(*a, **k):
            raise fl.FlareSolverrError("flaresolverr_down: unreachable")

    monkeypatch.setattr(fl, "get_adapter", lambda: _Down())
    result = runner.invoke(app, ["flaresolverr-check"])
    assert result.exit_code != 0
    assert "flaresolverr_down" in result.output


# ----------------------------------------------------- plumbing's new helper

def test_the_create_proxy_object_carries_the_credential_form():
    """sessions.create DOES support username/password (the README,
    opened today) - unlike request.get. No secrets in the note (A3)."""
    from buyerintel.access.plumbing import flaresolverr_session_proxy_object

    assert flaresolverr_session_proxy_object(RAW_WITH_CREDS) == {
        "url": "http://10.5.0.1:8080", "username": "bob",
        "password": "s3cret-pw"}
    assert flaresolverr_session_proxy_object(RAW_PLAIN) == {
        "url": "http://10.5.0.1:8080"}
    assert flaresolverr_session_proxy_object(None) is None
