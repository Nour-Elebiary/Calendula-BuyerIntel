"""RUNGS 1-3 tests (05_M10 section 10.3 + section 8.2's mapping + the
page-action pipeline of 10.3 rung 3, task M10.5.2 - tests BEFORE the
code, in access/rungs.py).

- rung 1 httpx: `headers=profile.headers`, the proxy in httpx's form,
  `timeout`, `follow_redirects=True` (verified on httpx 0.28.1 by
  inspect - the M10.2.4 plumbing emitted the same shape).
- rung 2 scrapling `Fetcher.get`: `impersonate`, `stealthy_headers`,
  headers, the session cookies as a dict, the proxy SPLIT into
  `proxy` + `proxy_auth` (GetRequestParams), `follow_redirects`.
- rung 3 scrapling `StealthyFetcher.fetch`: the 8.2 key set through
  plumbing.rung3_kwargs, plus `page_action` = THE PIPELINE: accept
  consent, detect and solve a challenge (the solver chain; the token
  injection itself is access/inject.py - task M10.4.7, absent here, so
  the stage records that in a note and continues), then the caller's
  named actions. Scrapling's contract (verified by reading its source,
  2026-12-02): page_action(page) runs AFTER navigation, its exceptions
  are swallowed and logged, and the Response is built afterwards - so
  the pipeline communicates through a closed-over NOTES list, which
  lands on the RungResponse.

Acceptance (10.6): tests per rung with FAKE transports (the transport
callables replace httpx.get / Fetcher.get / StealthyFetcher.fetch - no
network, A7); a BROWSER test (-m browser) runs the real pipeline on a
local http.server page (localhost only).
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import httpx
import pytest

from buyerintel.access.client import RungContext, RungResponse
from buyerintel.access.config import AccessConfig, BrowserConfig
from buyerintel.access.types import Solution

PROFILE = {"id": 7, "user_agent": "UA/1", "impersonate": "chrome131",
           "locale": "en-US", "timezone_id": "UTC",
           "headers": {"User-Agent": "UA/1", "Accept-Language": "en-US"},
           "webgl": True, "canvas_noise": True, "webrtc_block": True}
PROXY = "http://1.2.3.4:8080"


class FakeTransport:
    """Records (url, kwargs); returns the canned response."""

    def __init__(self, response):
        self.response = response
        self.calls = []

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.response


def _ctx(**kw):
    kw.setdefault("proxy_url", PROXY)
    return RungContext(proxy_url=kw.pop("proxy_url"), proxy_id=1,
                       profile=PROFILE, **kw)


def _httpx_response(url="https://shop.example/"):
    return httpx.Response(
        200, text="<html><body>shop page body</body></html>",
        headers={"server": "fake", "set-cookie": "sid=abc; Path=/"},
        request=httpx.Request("GET", url))


def _scrapling_response(url="https://shop.example/", status=200,
                        html="<html><body>page</body></html>",
                        cookies=({"name": "c", "value": "v"},)):
    from scrapling.engines.toolbelt.custom import Response

    return Response(url=url, content=html, status=status, reason="OK",
                    cookies=cookies, headers={"server": "fake"},
                    request_headers={})


# ------------------------------------------------------------------ rung 1

def test_rung1_sends_the_profile_headers_proxy_and_redirects():
    from buyerintel.access.rungs import rung1

    transport = FakeTransport(_httpx_response())
    rung1("https://shop.example/", _ctx(), transport=transport,
          timeout_s=17.0)
    url, kwargs = transport.calls[0]
    assert url == "https://shop.example/"
    assert kwargs["headers"] == PROFILE["headers"]
    assert kwargs["proxy"] == PROXY          # httpx 0.28.1: the raw form
    assert kwargs["timeout"] == 17.0
    assert kwargs["follow_redirects"] is True


def test_rung1_extracts_the_response_fields():
    from buyerintel.access.rungs import rung1

    out = rung1("https://shop.example/", _ctx(),
                transport=FakeTransport(_httpx_response()))
    assert isinstance(out, RungResponse)
    assert out.status == 200 and "shop page body" in out.html
    assert out.final_url == "https://shop.example/"
    assert {"name": "sid", "value": "abc"} in [
        {"name": c["name"], "value": c["value"]} for c in out.cookies]


def test_rung1_without_a_proxy_uses_no_proxy_key():
    from buyerintel.access.rungs import rung1

    transport = FakeTransport(_httpx_response())
    rung1("https://shop.example/", RungContext(profile=PROFILE),
          transport=transport)
    _, kwargs = transport.calls[0]
    assert "proxy" not in kwargs


# ------------------------------------------------------------------ rung 2

def test_rung2_sends_impersonation_stealth_and_the_split_proxy():
    from buyerintel.access.rungs import rung2

    transport = FakeTransport(_scrapling_response())
    cred_proxy = "http://user:pw@1.2.3.4:8080"
    out = rung2("https://shop.example/",
                _ctx(cookies=[{"name": "sid", "value": "abc"}],
                     proxy_url=cred_proxy),
                transport=transport, timeout_s=17.0)
    url, kwargs = transport.calls[0]
    assert kwargs["impersonate"] == "chrome131"
    assert kwargs["stealthy_headers"] is True
    assert kwargs["headers"] == PROFILE["headers"]
    assert kwargs["cookies"] == {"sid": "abc"}   # 8.4 -> the dict form
    assert kwargs["proxy"] == "http://1.2.3.4:8080"   # the server, no creds
    assert kwargs["proxy_auth"] == ("user", "pw")     # the split form
    assert kwargs["follow_redirects"] is True
    assert out.status == 200 and out.final_url == "https://shop.example/"


def test_rung2_extracts_a_scrapling_response():
    from buyerintel.access.rungs import rung2

    response = _scrapling_response(url="https://shop.example/final",
                                   cookies=({"name": "c", "value": "v"},))
    out = rung2("https://shop.example/", _ctx(), transport=FakeTransport(
        response))
    assert out.status == 200 and out.final_url == "https://shop.example/final"
    assert out.cookies == [{"name": "c", "value": "v"}]
    assert "page" in out.html


def test_rung2_plain_dict_cookies_are_normalized():
    from buyerintel.access.rungs import rung2

    response = _scrapling_response(cookies={"sid": "abc"})
    out = rung2("https://shop.example/", _ctx(),
                transport=FakeTransport(response))
    assert out.cookies == [{"name": "sid", "value": "abc"}]


# ------------------------------------------------------------------ rung 3

def _rung3(transport, **kw):
    from buyerintel.access.rungs import rung3

    return rung3("https://shop.example/", _ctx(**kw.pop("ctx_kw", {})),
                 transport=transport,
                 browser=kw.pop("browser", BrowserConfig()),
                 **kw)


def test_rung3_sends_the_browser_kwargs_and_the_pipeline():
    transport = FakeTransport(_scrapling_response())
    _rung3(transport, browser=BrowserConfig(solve_cloudflare=True))
    url, kwargs = transport.calls[0]
    assert kwargs["headless"] is True
    assert kwargs["network_idle"] is True
    assert kwargs["locale"] == "en-US" and kwargs["timezone_id"] == "UTC"
    assert kwargs["useragent"] == "UA/1"
    assert kwargs["user_data_dir"].endswith("7")   # 8.4: data/profiles/<id>
    assert kwargs["proxy"] == {"server": "http://1.2.3.4:8080"}
    assert kwargs["solve_cloudflare"] is True
    assert callable(kwargs["page_action"])          # THE PIPELINE


def test_rung3_pipeline_clicks_the_consent_button():
    from buyerintel.access.rungs import page_action_pipeline

    class FakePage:
        url = "https://consent.google.de/m"
        body = ("<html><body><form>"
                "<button>Alle akzeptieren</button></form></body></html>")

        def __init__(self):
            self.clicks = []

        def content(self):
            return self.body

        def locator(self, sel):
            return FakeLocator(self, sel)

    class FakeLocator:
        """has_text must MATCH the page's button (like a real Playwright
        filter) - count() checks the page body."""

        def __init__(self, page, sel):
            self.page, self.sel = page, sel
            self.text = None

        def filter(self, *, has_text=None):
            self.text = has_text
            return self

        @property
        def first(self):
            return self

        def count(self):
            if self.text is None:
                return 1
            return 1 if self.text.lower() in self.page.body.lower() else 0

        def click(self, **kw):
            self.page.clicks.append((self.sel, self.text))

    notes: list = []
    pipeline = page_action_pipeline(notes=notes)
    page = FakePage()
    pipeline(page)
    assert len(page.clicks) == 1
    sel, text = page.clicks[0]
    assert "button" in sel and "alle akzeptieren" in (text or "").lower()
    assert any("consent" in n for n in notes)


def test_rung3_pipeline_runs_the_caller_actions():
    from buyerintel.access.rungs import page_action_pipeline

    class FakePage:
        url = "https://app.example/feed"

        def __init__(self):
            self.clicks = []
            self.wheels = []
            self.mouse = SimpleNamespace(
                wheel=lambda dx, dy: self.wheels.append((dx, dy)))

        def content(self):
            return "<html><body>feed</body></html>"

        def locator(self, sel):
            return FakeLocator(self, sel)

    class FakeLocator:
        def __init__(self, page, sel):
            self.page, self.sel = page, sel
            self.text = None

        def filter(self, *, has_text=None):
            self.text = has_text
            return self

        @property
        def first(self):
            return self

        def count(self):
            return 1 if self.text and "load more" in self.text.lower() \
                else 0

        def click(self, **kw):
            self.page.clicks.append((self.sel, self.text))

    notes: list = []
    pipeline = page_action_pipeline(
        notes=notes, actions=["scroll_feed", "click_load_more",
                              "dance_a_jig"])
    page = FakePage()
    pipeline(page)
    assert page.wheels == [(0, 4000)]
    assert len(page.clicks) == 1 and "load more" in \
        (page.clicks[0][1] or "").lower()
    assert any("dance_a_jig" in n for n in notes)   # unknown -> a note


def test_rung3_pipeline_detects_and_solves_the_challenge():
    from buyerintel.access.rungs import page_action_pipeline

    solved = []

    def solver(challenge):
        solved.append(challenge.kind)
        return Solution(kind="token", value="TOK", provider="fake")

    class FakePage:
        url = "https://www.google.com/sorry/search?q=x"

        def content(self):
            return "<html><body>sorry page</body></html>"

    notes: list = []
    pipeline = page_action_pipeline(notes=notes, solver=solver)
    pipeline(FakePage())
    assert solved == ["google_sorry"]
    # the injection is access/inject.py (task M10.4.7) - ABSENT here, so
    # the stage records it in a note and continues (never crashes)
    assert any("inject" in n.lower() for n in notes)


def test_rung3_pipeline_notes_land_on_the_response():
    from buyerintel.access.rungs import rung3

    class FakePage:
        url = "https://www.google.com/sorry/search?q=x"

        def content(self):
            return "<html><body>sorry page</body></html>"

    def solver(challenge):
        return Solution(kind="token", value="TOK", provider="fake")

    def transport(url, **kwargs):
        kwargs["page_action"](FakePage())
        return _scrapling_response()

    out = rung3("https://www.google.com/sorry/search?q=x", _ctx(),
                transport=transport, browser=BrowserConfig(),
                solver=solver)
    assert any("google_sorry" in n for n in out.notes)


# ------------------------------------------------------------ the builder

def test_build_rungs_respects_the_ladder_flags():
    from buyerintel.access.rungs import build_rungs

    off = build_rungs(cfg=AccessConfig(), ladder={})
    assert set(off) == {1}
    on = build_rungs(cfg=AccessConfig(), ladder={
        "rung2_scrapling_stealth": True, "rung3_scrapling_dynamic": True})
    assert set(on) == {1, 2, 3}


def test_built_rungs_satisfy_the_clients_contract():
    """The M10.5.1 client calls fn(url, ctx) -> RungResponse; the built
    rungs close over the config and need nothing else."""
    from buyerintel.access.rungs import build_rungs

    rungs = build_rungs(cfg=AccessConfig(), ladder={}, transports={
        1: FakeTransport(_httpx_response())})
    out = rungs[1]("https://shop.example/", _ctx())
    assert isinstance(out, RungResponse) and out.status == 200


# --------------------------------------------------- the BROWSER pipeline

BROWSER_HTML = """<html><head><title>pipeline test</title></head><body>
<div id="banner"><form><button id="ok">Accept all</button></form></div>
<div id="feed"><p class="item">item-1</p></div>
<button id="more" onclick="document.getElementById('feed').innerHTML
  += '<p class=item>item-2</p><p class=item>item-3</p>'">Load more</button>
<script>document.getElementById('banner').remove()</script>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        data = BROWSER_HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def page_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


@pytest.mark.browser
def test_the_real_pipeline_on_a_local_page(page_server):
    """10.6's browser test: the REAL rung 3 with the REAL pipeline on a
    local page - consent accepted, the caller's load-more clicked, and
    the response carries the post-action DOM."""
    from buyerintel.access.rungs import build_rungs

    rungs = build_rungs(cfg=AccessConfig(), ladder={
        "rung3_scrapling_dynamic": True},
        actions=["scroll_feed", "click_load_more"])
    out = rungs[3](page_server,
                   RungContext(profile={**PROFILE, "id": None}))
    text = out.html
    assert "item-3" in text          # the load-more ran after navigation
    assert out.status == 200
