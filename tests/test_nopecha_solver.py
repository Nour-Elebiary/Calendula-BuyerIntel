"""NopeCHA ADAPTER tests (05_M10 sections 9.2/9.3, task M10.4.4 - tests
BEFORE the code, in access/solvers/nopecha.py).

The adapter was written against NopeCHA's CURRENT developer
documentation (nopecha.com/api-reference + developers.nopecha.com,
opened 2026-12-02, logged in docs/M10_CAPTURE_LOG.md):

- ENDPOINTS MOVED TO /v1/: POST https://api.nopecha.com/v1/token/<kind>
  (submit; response 200 {"data": "<job id>"}) then GET the same URL with
  ?id= (retrieve; 200 {"data": "<TOKEN>"}; HTTP 409 {"error": 14,
  "message": "Incomplete job"} = poll again after ~500 ms). The repo's
  old adapter posts to https://api.nopecha.com/token/ - outdated (the
  quickstart page still shows the legacy endpoint; the API Reference is
  authoritative).
- AUTH: Authorization: Bearer <key> (header, not Base64); the key never
  rides the URL or the body (A3).
- TYPE NAMES in the v1 path: recaptcha2, recaptcha3, hcaptcha,
  turnstile. Turnstile REQUIRES a proxy object (the solver's exit IP
  must match the client's) - without one the adapter refuses.

THE ACCEPTANCE: adapter tests against a fake LOCAL server (A7: the
server is 127.0.0.1 only; no test touches the real network).
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from buyerintel.access.types import Challenge, Solution, SolverError


def _challenge(kind="hcaptcha", sitekey="SITE-KEY", extra=None):
    return Challenge(kind=kind, page_url="https://shop.example/login",
                     sitekey=sitekey, extra=extra or {})


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server API
        body = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))))
        self.server.submissions.append((self.path, dict(self.headers),
                                        body))
        self._json(200, {"data": "job-1"})

    def do_GET(self):  # noqa: N802 - http.server API
        mode = self.server.mode
        base_path = self.path.split("?")[0]
        if mode == "invalid_key":
            self._json(401, {"error": 15, "message": "Invalid key"})
        elif mode == "out_of_credit":
            self._json(403, {"error": 16, "message": "Out of credit"})
        elif mode == "always_incomplete":
            self.server.poll_counts[base_path] = \
                self.server.poll_counts.get(base_path, 0) + 1
            self._json(409, {"error": 14, "message": "Incomplete job"})
        else:
            count = self.server.poll_counts.get(base_path, 0)
            self.server.poll_counts[base_path] = count + 1
            if count == 0:      # the FIRST poll: still incomplete (409/14)
                self._json(409, {"error": 14, "message": "Incomplete job"})
            else:
                self._json(200, {"data": "P0_SOLVED_TOKEN"})

    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def solver_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.submissions = []
    server.poll_counts = {}
    server.mode = "ok"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def _solver(server, *, key="test-key", **kwargs):
    from buyerintel.access.solvers.nopecha import NopeChaSolver

    return NopeChaSolver(
        base_url=f"http://127.0.0.1:{server.server_address[1]}",
        key=key, poll_interval=0.0, **kwargs)


# ------------------------------------------------------------ THE ACCEPTANCE

def test_solve_against_the_fake_local_server(solver_server):
    """THE ACCEPTANCE: POST then poll (first 409/14, then the token) -
    returns the Solution; the fake server saw the v1 path, the Bearer
    header and the sitekey/url body."""
    solver = _solver(solver_server)
    out = solver.solve(_challenge(), ctx=None)
    assert isinstance(out, Solution) and out.value == "P0_SOLVED_TOKEN"
    assert out.kind == "token" and out.provider == "nopecha"
    path, headers, body = solver_server.submissions[0]
    assert path == "/v1/token/hcaptcha"          # the v1 endpoint
    assert headers.get("Authorization") == "Bearer test-key"
    assert body["sitekey"] == "SITE-KEY"
    assert body["url"] == "https://shop.example/login"
    assert "key" not in body     # the key rides the header, not the body
    assert solver_server.poll_counts[path] == 2   # 409 then the token


def test_supports_only_the_documented_kinds():
    from buyerintel.access.solvers.nopecha import NopeChaSolver

    solver = NopeChaSolver(key="k")
    for kind in ("recaptcha_v2", "recaptcha_v3", "hcaptcha",
                 "cloudflare_turnstile"):
        assert solver.supports(_challenge(kind)) is True, kind
    for kind in ("generic_image_captcha", "consent_wall",
                 "rate_limit_page", "yandex_smartcaptcha"):
        assert solver.supports(_challenge(kind)) is False, kind


def test_no_key_raises(solver_server):
    solver = _solver(solver_server, key=None)
    with pytest.raises(SolverError, match="key"):
        solver.solve(_challenge(), ctx=None)


def test_invalid_key_is_a_solver_error(solver_server):
    solver_server.mode = "invalid_key"
    solver = _solver(solver_server)
    with pytest.raises(SolverError, match="401|invalid"):
        solver.solve(_challenge(), ctx=None)


def test_out_of_credit_is_a_solver_error(solver_server):
    solver_server.mode = "out_of_credit"
    solver = _solver(solver_server)
    with pytest.raises(SolverError, match="403|credit"):
        solver.solve(_challenge(), ctx=None)


def test_poll_timeout_is_a_solver_error(solver_server):
    solver_server.mode = "always_incomplete"
    solver = _solver(solver_server, max_polls=3)
    with pytest.raises(SolverError, match="incomplete|409|poll"):
        solver.solve(_challenge(), ctx=None)
    assert solver_server.poll_counts["/v1/token/hcaptcha"] == 3


def test_turnstile_requires_a_proxy(solver_server):
    """NopeCHA's docs: 'a proxy is required for Turnstile token jobs' -
    without proxy info the adapter refuses; with challenge.extra['proxy']
    it sends the proxy object."""
    solver = _solver(solver_server)
    with pytest.raises(SolverError, match="proxy"):
        solver.solve(_challenge("cloudflare_turnstile"), ctx=None)
    solver.solve(_challenge("cloudflare_turnstile",
                            extra={"proxy": {"scheme": "http",
                                             "host": "proxy.example.com",
                                             "port": 8080}}), ctx=None)
    _, _, body = solver_server.submissions[-1]
    assert body["proxy"]["host"] == "proxy.example.com"
    assert body["sitekey"] == "SITE-KEY"


def test_the_chain_builds_the_nopecha_solver_from_the_default_registry():
    """The default registry maps the config's 'nopecha' name to the
    adapter (the chain's order names the provider, the registry the
    class)."""
    from buyerintel.access.solvers.chain import build_solvers

    registry = build_solvers()
    assert registry["nopecha"].name == "nopecha"
