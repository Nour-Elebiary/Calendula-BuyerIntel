"""TASK-API SOLVER tests (05_M10 section 9.3's paid-providers bullet,
task M10.4.5 - tests BEFORE the code, in access/solvers/task_api.py).

`TaskApiSolver` - ONE generic client for the services that use the JSON
`createTask` / `getTaskResult` protocol (2Captcha, CapSolver, CapMonster
Cloud, Anti-Captcha). Written against Anti-Captcha's CURRENT developer
documentation (anti-captcha.com/apidoc, opened 2026-12-02, logged in
docs/M10_CAPTURE_LOG.md):

- POST {base_url}/createTask {"clientKey": KEY, "task": {"type": ...,
  "websiteURL": ..., "websiteKey": ...}} -> {"errorId": 0, "taskId": N};
  errorId > 0 -> errorCode / errorDescription (SolverError).
- POST {base_url}/getTaskResult {"clientKey": KEY, "taskId": N} every
  poll_s seconds up to max_wait_s -> {"errorId", "status":
  "processing"|"ready", "solution": {...}}.
- The token from solution.gRecaptchaResponse, solution.token or
  solution.text - whichever the response contains (gRecaptchaResponse
  confirmed on the RecaptchaV2TaskProxyless page; text on the
  ImageToTextTask/getTaskResult example).
- A task_types map (challenge kind -> the provider's task type) is
  CONFIG DATA - names differ per provider, taken from each provider's
  documentation; a kind without a confirmed mapped name is unsupported
  (A4: no names from memory).

Disabled without a key; tested ONLY against a fake LOCAL server (A7);
nothing in the app depends on the paid providers.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from buyerintel.access.types import Solution, SolverError


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - http.server API
        body = json.loads(
            self.rfile.read(int(self.headers.get("Content-Length", 0))))
        self.server.requests.append((self.path, body))
        mode = self.server.mode
        if self.path == "/createTask":
            if mode == "create_error":
                self._json({"errorId": 22,
                            "errorCode": "ERROR_ZERO_BALANCE",
                            "errorDescription": "no funds"})
            else:
                self._json({"errorId": 0, "taskId": 4242})
        elif self.path == "/getTaskResult":
            count = self.server.polls
            self.server.polls += 1
            if mode == "always_processing" or count < self.server.processing:
                self._json({"errorId": 0, "status": "processing"})
            else:
                solution = self.server.solution
                self._json({"errorId": 0, "status": "ready",
                            "solution": solution})
        else:
            self._json({"errorId": 33, "errorCode": "ERROR_UNKNOWN_METHOD",
                        "errorDescription": "no such method"})

    def _json(self, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture()
def api_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.requests = []
    server.polls = 0
    server.mode = "ok"
    server.processing = 1          # the FIRST poll is 'processing'
    server.solution = {"gRecaptchaResponse": "03AGtok"}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()


def _solver(server, *, name="anticaptcha", key="test-key", task_types=None,
            **kwargs):
    from buyerintel.access.solvers.task_api import TaskApiSolver

    params = dict(poll_interval=0.0, max_wait_s=5.0)
    params.update(kwargs)
    return TaskApiSolver(
        name, base_url=f"http://127.0.0.1:{server.server_address[1]}",
        key=key,
        task_types=task_types if task_types is not None else {
            "recaptcha_v2": "RecaptchaV2TaskProxyless"},
        **params)


def _challenge(kind="recaptcha_v2", extra=None):
    from buyerintel.access.types import Challenge

    return Challenge(kind=kind, page_url="https://shop.example/login",
                     sitekey="SITE-KEY", extra=extra or {})


# ------------------------------------------------------------ THE ACCEPTANCE

def test_create_then_poll_returns_the_token(api_server):
    """THE ACCEPTANCE: createTask -> poll (processing, then ready) ->
    the token from solution.gRecaptchaResponse."""
    out = _solver(api_server).solve(_challenge(), ctx=None)
    assert isinstance(out, Solution) and out.value == "03AGtok"
    assert out.kind == "token" and out.provider == "anticaptcha"
    assert out.task_id == "4242"
    create_path, create_body = api_server.requests[0]
    assert create_path == "/createTask"
    assert create_body["clientKey"] == "test-key"
    assert create_body["task"] == {"type": "RecaptchaV2TaskProxyless",
                                   "websiteURL": "https://shop.example/login",
                                   "websiteKey": "SITE-KEY"}
    poll_path, poll_body = api_server.requests[-1]
    assert poll_path == "/getTaskResult"
    assert poll_body == {"clientKey": "test-key", "taskId": 4242}
    assert api_server.polls == 2   # processing, then ready


def test_token_read_from_token_or_text_fields(api_server):
    """The spec's union: solution.gRecaptchaResponse, solution.token or
    solution.text - whichever the response contains."""
    api_server.processing = 0
    api_server.solution = {"token": "0.xtok"}
    out = _solver(api_server).solve(_challenge(), ctx=None)
    assert out.value == "0.xtok" and out.kind == "token"

    api_server.solution = {"text": "deditur"}
    out = _solver(api_server, task_types={
        "generic_image_captcha": "ImageToTextTask"}).solve(
        _challenge("generic_image_captcha",
                   extra={"image_b64": "aWF3YXRl"}), ctx=None)
    assert out.value == "deditur" and out.kind == "text"


def test_create_error_is_a_solver_error(api_server):
    api_server.mode = "create_error"
    with pytest.raises(SolverError, match="ERROR_ZERO_BALANCE|22"):
        _solver(api_server).solve(_challenge(), ctx=None)


def test_poll_timeout_is_a_solver_error(api_server):
    api_server.mode = "always_processing"
    solver = _solver(api_server, max_wait_s=0.3)
    with pytest.raises(SolverError, match="timeout|max_wait"):
        solver.solve(_challenge(), ctx=None)
    assert api_server.polls >= 2   # it polled, then gave up on the deadline


def test_disabled_without_a_key(api_server):
    with pytest.raises(SolverError, match="key"):
        _solver(api_server, key=None).solve(_challenge(), ctx=None)
    assert api_server.requests == []   # NOTHING was sent


def test_supports_only_kinds_with_a_documented_task_type():
    from buyerintel.access.solvers.task_api import TaskApiSolver

    solver = TaskApiSolver("anticaptcha", base_url="http://127.0.0.1:1",
                           key="k", task_types={
        "recaptcha_v2": "RecaptchaV2TaskProxyless",
        "recaptcha_v3": "RecaptchaV3TaskProxyless",
        "cloudflare_turnstile": "TurnstileTaskProxyless",
        "generic_image_captcha": "ImageToTextTask"})
    for kind in ("recaptcha_v2", "recaptcha_v3", "cloudflare_turnstile",
                 "generic_image_captcha"):
        assert solver.supports(_challenge(kind)) is True, kind
    assert solver.supports(_challenge("hcaptcha")) is False
    # a provider with an EMPTY (unconfirmed) map supports NOTHING - inert
    empty = TaskApiSolver("twocaptcha", base_url="http://127.0.0.1:1",
                          key="k", task_types={})
    assert empty.supports(_challenge("recaptcha_v2")) is False


def test_image_task_carries_the_base64_body(api_server):
    """ImageToTextTask needs the image bytes (base64) - from the
    challenge's extra; without them the adapter refuses."""
    out = _solver(api_server, task_types={
        "generic_image_captcha": "ImageToTextTask"}).solve(
        _challenge("generic_image_captcha",
                   extra={"image_b64": "aWF3YXRl"}),
        ctx=None)
    assert out.kind == "text"
    _, create_body = api_server.requests[0]
    assert create_body["task"]["body"] == "aWF3YXRl"

    api_server.requests.clear()
    with pytest.raises(SolverError, match="image"):
        _solver(api_server, task_types={
            "generic_image_captcha": "ImageToTextTask"}).solve(
            _challenge("generic_image_captcha"), ctx=None)


# ------------------------------------------------- the chain integration

def test_chain_runs_a_task_api_provider_end_to_end(session, api_server,
                                                   monkeypatch):
    """cfg -> build_solvers(cfg) injects the key/base_url/poll params;
    the ledger row carries the PROVIDER's name."""
    from buyerintel.access.solvers import chain as chain_mod
    from buyerintel.access.solvers.chain import solve

    cfg = {"order": ["anticaptcha"], "providers": {
        "anticaptcha": {"kind": "task_api",
                        "base_url": f"http://127.0.0.1:"
                                    f"{api_server.server_address[1]}",
                        "key_secret": "anticaptcha_api_key",
                        "task_types": {"recaptcha_v2":
                                       "RecaptchaV2TaskProxyless"}}},
           "limits": {"poll_s": 0.0, "max_wait_s": 5.0}}
    monkeypatch.setattr(chain_mod, "get_secret",
                        lambda name, secrets=None: "test-key")
    out = solve(session, _challenge(), cfg=cfg, now=None)
    assert isinstance(out, Solution) and out.value == "03AGtok"
    assert out.provider == "anticaptcha"
    from buyerintel.db.models import CaptchaSolve
    rows = session.query(CaptchaSolve).all()
    assert len(rows) == 1 and rows[0].provider == "anticaptcha" and rows[0].ok


def test_task_api_provider_without_a_key_is_skipped(session, api_server,
                                                    monkeypatch):
    from buyerintel.access.solvers import chain as chain_mod
    from buyerintel.access.solvers.chain import solve

    cfg = {"order": ["anticaptcha"], "providers": {
        "anticaptcha": {"kind": "task_api",
                        "base_url": "http://127.0.0.1:1",
                        "key_secret": "anticaptcha_api_key",
                        "task_types": {"recaptcha_v2":
                                       "RecaptchaV2TaskProxyless"}}},
           "limits": {}}
    monkeypatch.setattr(chain_mod, "get_secret", lambda name, secrets=None:
                        None)
    out = solve(session, _challenge(), cfg=cfg)
    from buyerintel.access.types import Unsolved
    assert isinstance(out, Unsolved)
    assert out.details["anticaptcha"] == "no_key"
    assert api_server.requests == []   # the paid API was never touched
