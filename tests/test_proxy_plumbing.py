"""PROXY PLUMBING tests (05_M10 sections 7.5 + 7.6, task M10.2.4 - tests
BEFORE the module).

`access/plumbing.py`: one function per rung that turns the RAW proxy URL
(the memory-registry form with credentials) into that library's accepted
proxy argument:

- rung 1 httpx: `proxy=<url str>` (0.28.1's kwarg, re-confirmed by
  inspect HERE in a test).
- rung 2 scrapling `Fetcher.get`: `proxy: str | None` +
  `proxy_auth: tuple | None` (the TypedDict says str - credentials are
  SPLIT out of the URL).
- rung 3 scrapling `StealthyFetcher.fetch`: `proxy: str | dict | tuple`;
  the dict form is `{server, username, password}`.
- rung 5 FlareSolverr `request.get`: `proxy: {'url': scheme://host:port}`
  - the README opened 2026-12-02 says request.get does NOT support
  username/password (sessions.create does), so a credential-bearing
  proxy is refused with a note (7.5's exact requirement).

THE ACCEPTANCE: a tiny local FORWARD proxy (relays to a local plain-HTTP
target and records that the target saw the proxy, not the client) proves
run 1 and rung 2's plumbing. scrapling's ProxyRotator exists but is NOT
used (selection is ours); captcha tasks stay Proxyless via
captcha.proxyless (access.yaml). No external network (A7) - everything
is 127.0.0.1.
"""
from __future__ import annotations

import json
import logging
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from buyerintel.access.plumbing import (
    flaresolverr_proxy_object,
    httpx_kwargs,
    scrapling_fetcher_kwargs,
    stealthy_fetcher_kwargs,
)

BODY = "plumbing-plain-http-target-ok"

RAW_WITH_CREDS = "http://bob:s3cret-pw@127.0.0.1:8899"
RAW_PLAIN = "http://127.0.0.1:8899"


# ------------------------------------------------------------- local servers

class _TargetHandler(BaseHTTPRequestHandler):
    """The plain-HTTP target: serves BODY and records who connected."""

    seen_ports: list[int] = []
    lock = threading.Lock()

    def do_GET(self):  # noqa: N802 - http.server API
        with _TargetHandler.lock:
            _TargetHandler.seen_ports.append(self.client_address[1])
        data = BODY.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class _ForwardProxyHandler(BaseHTTPRequestHandler):
    """A tiny FORWARD proxy: any absolute-URI GET is relayed to the real
    target over urllib (localhost only). The handler RECORDS what it
    relayed - the proof the client really went through it (the target
    sees the proxy's ephemeral outgoing port, never the listening one)."""

    relayed: list[str] = []
    lock = threading.Lock()

    def do_GET(self):  # noqa: N802 - http.server API
        with _ForwardProxyHandler.lock:
            _ForwardProxyHandler.relayed.append(self.path)
        with urllib.request.urlopen(self.path, timeout=10) as upstream:
            data = upstream.read()
            self.send_response(upstream.status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def target():
    _TargetHandler.seen_ports.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _TargetHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/page"
    server.shutdown()


@pytest.fixture(scope="module")
def proxy_url():
    _ForwardProxyHandler.relayed.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ForwardProxyHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


def _went_through_the_proxy(expected_path: str) -> bool:
    """The forward proxy RELAYED this request (and only such a relay can
    produce the target's 200)."""
    with _ForwardProxyHandler.lock:
        return any(expected_path in r for r in _ForwardProxyHandler.relayed)


# -------------------------------------------------- the inspect evidence (R2)

def test_rung1_httpx_proxy_kwarg_confirmed_by_inspect():
    """7.5: 'confirm each library's accepted proxy forms with inspect'."""
    import inspect

    import httpx

    assert "proxy" in inspect.signature(httpx.get).parameters
    from scrapling.engines._browsers._types import GetRequestParams, StealthSession
    assert str(GetRequestParams.__annotations__["proxy"]) == (
        "typing.Optional[str]")
    assert str(GetRequestParams.__annotations__["proxy_auth"]) == (
        "typing.Optional[typing.Tuple[str, str]]")
    assert str(StealthSession.__annotations__["proxy"]) == (
        "typing.Union[str, typing.Dict[str, str], typing.Tuple, NoneType]")


# ------------------------------------------------------------------- rung 1

def test_rung1_httpx_goes_through_the_local_forward_proxy(target, proxy_url):
    """THE ACCEPTANCE (rung 1): httpx.get(target, proxy=<stub>) returns the
    target's body AND the proxy recorded the relay."""
    httpx = pytest.importorskip("httpx")
    kwargs = httpx_kwargs(proxy_url)
    assert kwargs == {"proxy": proxy_url}
    response = httpx.get(target, timeout=10, **kwargs)
    assert response.status_code == 200
    assert response.text == BODY
    assert _went_through_the_proxy("/page")


def test_rung1_httpx_kwargs_keep_the_raw_url_as_is():
    """httpx takes the credentials inside the URL - the raw form passes
    straight through."""
    assert httpx_kwargs(RAW_WITH_CREDS) == {"proxy": RAW_WITH_CREDS}


# ------------------------------------------------------------------- rung 2

def test_rung2_kwargs_split_credentials_out_of_the_url():
    """Fetcher.get's TypedDict: proxy is a str and proxy_auth is the
    tuple - the credentials must be SPLIT, never left in the URL."""
    kwargs = scrapling_fetcher_kwargs(RAW_WITH_CREDS)
    assert kwargs == {"proxy": RAW_PLAIN, "proxy_auth": ("bob", "s3cret-pw")}
    kwargs = scrapling_fetcher_kwargs(RAW_PLAIN)
    assert kwargs == {"proxy": RAW_PLAIN}          # no proxy_auth key


def test_rung2_scrapling_fetcher_goes_through_the_local_forward_proxy(
        target, proxy_url):
    """THE ACCEPTANCE (rung 2): Fetcher.get(target, proxy=<stub>) returns
    the target's body through the proxy (the proxy recorded the relay -
    a direct fetch that ignored the proxy would leave the log empty)."""
    scrapling = pytest.importorskip("scrapling.fetchers")
    kwargs = scrapling_fetcher_kwargs(proxy_url)
    page = scrapling.Fetcher.get(target, timeout=10, **kwargs)
    assert page.status == 200
    assert BODY in page.html_content
    assert _went_through_the_proxy("/page")


def test_rung2_scrapling_fetcher_accepts_the_split_auth_form(target, proxy_url):
    """7.5: 'check which forms are accepted' - the proxy_auth tuple form
    is accepted by the real Fetcher.get."""
    scrapling = pytest.importorskip("scrapling.fetchers")
    page = scrapling.Fetcher.get(target, timeout=10, proxy=RAW_PLAIN,
                                 proxy_auth=("u", "p"))
    assert page.status == 200
    assert BODY in page.html_content


# ------------------------------------------------------------------- rung 3

def test_rung3_stealthy_kwargs_build_the_server_dict_form():
    """StealthSession: proxy is str | dict | tuple - the dict form carries
    server (+ username/password when the raw URL has them)."""
    kwargs = stealthy_fetcher_kwargs(RAW_WITH_CREDS)
    assert kwargs == {"proxy": {"server": RAW_PLAIN, "username": "bob",
                                "password": "s3cret-pw"}}
    kwargs = stealthy_fetcher_kwargs(RAW_PLAIN)
    assert kwargs == {"proxy": {"server": RAW_PLAIN}}


@pytest.mark.browser
def test_rung3_stealthy_fetcher_accepts_the_server_dict_form(target, proxy_url):
    """7.5 rung 3 'test with a stub': the real StealthyFetcher accepts the
    dict form against the local target (auto-skipped without a browser;
    Chromium may bypass the proxy for loopback - this test proves the
    FORM is accepted, the routed proof is rungs 1 and 2)."""
    scrapling = pytest.importorskip("scrapling.fetchers")
    kwargs = stealthy_fetcher_kwargs(proxy_url)
    page = scrapling.StealthyFetcher.fetch(target, headless=True, **kwargs)
    assert page.status == 200
    assert BODY in page.html_content


# ------------------------------------------------------------------- rung 5

def test_rung5_proxy_object_is_url_only_for_credentialless():
    """request.get's proxy: {'url': scheme://host:port} (README opened
    2026-12-02); the schema is mandatory and kept."""
    obj, note = flaresolverr_proxy_object(RAW_PLAIN)
    assert obj == {"url": RAW_PLAIN}
    assert note == ""


def test_rung5_credentials_are_refused_with_a_note():
    """7.5: 'if the installed FlareSolverr version lacks credential
    support, the rung uses only proxies without credentials and says so
    in the attempt note' - the README (opened 2026-12-02) says
    request.get does not support username/password."""
    obj, note = flaresolverr_proxy_object(RAW_WITH_CREDS)
    assert obj is None
    assert "credential" in note.lower()
    # socks5 also keeps its mandatory scheme
    obj, _ = flaresolverr_proxy_object("socks5://127.0.0.1:1080")
    assert obj == {"url": "socks5://127.0.0.1:1080"}


def test_rung5_flaresolverr_fetch_sends_the_proxy_object(target, monkeypatch):
    """The wired rung: flaresolverr_fetch(url, proxy_url=...) includes the
    proxy object in the POST json, proven against a LOCAL stub service
    that captures the payload (no external network)."""
    from buyerintel.enrich import challenges

    captured = {}

    class _StubFlareHandler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            length = int(self.headers.get("Content-Length", 0))
            captured.update(json.loads(self.rfile.read(length)))
            payload = json.dumps({
                "status": "ok", "message": "",
                "solution": {"url": target, "status": 200, "response": BODY,
                             "cookies": [], "userAgent": "stub-ua"},
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), _StubFlareHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        monkeypatch.setattr(
            challenges, "load_yaml",
            lambda name, base=None: {"escalation": {"flaresolverr": {
                "enabled": True,
                "url": f"http://127.0.0.1:{server.server_address[1]}"}}})
        solution = challenges.flaresolverr_fetch(
            target, proxy_url="http://127.0.0.1:8899")
        assert solution["response"] == BODY
        assert captured["cmd"] == "request.get"
        assert captured["proxy"] == {"url": "http://127.0.0.1:8899"}
    finally:
        server.shutdown()


# ------------------------------------------------------------------- A3/A7

def test_the_plumbing_never_logs_credentials(target, caplog):
    """A3: the argument-assembly helpers must not log the raw URL."""
    with caplog.at_level(logging.DEBUG, logger="buyerintel"):
        httpx_kwargs(RAW_WITH_CREDS)
        scrapling_fetcher_kwargs(RAW_WITH_CREDS)
        stealthy_fetcher_kwargs(RAW_WITH_CREDS)
        flaresolverr_proxy_object(RAW_WITH_CREDS)
    joined = " ".join(r.getMessage() for r in caplog.records)
    assert "s3cret-pw" not in joined and "bob" not in joined
