"""RUNG 4 (botasaurus) tests (05_M10 section 10.5 + 10.3's rung-4 row,
task M10.5.3 - tests BEFORE the code, in access/rung4.py).

botasaurus 4.0.97 is installed as the `stealth` optional dependency
(pyproject: [project.optional-dependencies] stealth = ["botasaurus"])
and IMPORTS on this machine (Windows 10, Python 3.12) - verified
2026-12-02. Its browser API is taken from its OWN documentation (the
README opened today) + the decorator's signature inspected:

- `@browser(proxy=..., user_agent=..., headless=...)`: the proxy takes
  the FULL credential URL form verbatim ("http://user:pass@host:port"),
  the defaults are None (= the option off) for proxy/user_agent,
  output='default' (pass None to save no files), raise_exception=False
  (pass True so failures propagate), create_error_logs=True (pass
  False).
- the scrape function receives `driver: Driver, data`; the page HTML is
  the `Driver.page_html` property.
- botasaurus launches GOOGLE CHROME - without it the run cannot work,
  and the -m browser test skips (ChromeException).

A7: no network - the unit tests inject a FAKE browser factory; the
browser test fetches a LOCAL http.server page only.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from buyerintel.access.client import RungContext
from buyerintel.access.config import BrowserConfig
from buyerintel.enrich.fetch import BlockedError

PROFILE = {"id": 7, "user_agent": "UA/1",
           "headers": {"User-Agent": "UA/1"}}


class FakeFactory:
    """The injected botasaurus: records (url, kwargs), returns html."""

    def __init__(self, html="<html><body>rung4 page</body></html>"):
        self.calls = []
        self.html = html

    def __call__(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return self.html


def _ctx(**kw):
    return RungContext(proxy_url="http://bob:s3cret-pw@10.5.0.1:8080",
                       proxy_id=1, profile=PROFILE, **kw)


def test_rung4_passes_the_proxy_user_agent_and_headless():
    from buyerintel.access.rung4 import rung4

    factory = FakeFactory()
    rung4("https://shop.example/", _ctx(), browser_factory=factory,
          headless=True)
    url, kwargs = factory.calls[0]
    assert url == "https://shop.example/"
    # botasaurus's documented proxy form: the FULL credential URL
    assert kwargs["proxy"] == "http://bob:s3cret-pw@10.5.0.1:8080"
    assert kwargs["user_agent"] == "UA/1"     # 8.2: pass the user agent
    assert kwargs["headless"] is True


def test_rung4_honors_the_clients_headed_override():
    """8.4's auto semantics: the loop's headed retry (RungContext.headless
    False) reaches the browser."""
    from buyerintel.access.rung4 import rung4

    factory = FakeFactory()
    rung4("https://shop.example/", _ctx(headless=False),
          browser_factory=factory, headless=True)
    assert factory.calls[0][1]["headless"] is False


def test_rung4_returns_the_page_html():
    from buyerintel.access.client import RungResponse
    from buyerintel.access.rung4 import rung4

    out = rung4("https://shop.example/", _ctx(),
                browser_factory=FakeFactory())
    assert isinstance(out, RungResponse)
    assert "rung4 page" in out.html and out.status is None


def test_rung4_without_a_proxy_or_ua_omits_the_keys():
    from buyerintel.access.rung4 import rung4

    factory = FakeFactory()
    rung4("https://shop.example/", RungContext(profile={}),
          browser_factory=factory)
    kwargs = factory.calls[0][1]
    assert "proxy" not in kwargs and "user_agent" not in kwargs


def test_rung4_unavailable_reports_the_remedy(monkeypatch):
    """10.5: when the library cannot be imported the rung reports
    `unavailable: botasaurus not installed` (the attempt note carries
    it; the ladder is unaffected - the client escalates)."""
    import sys

    from buyerintel.access.rung4 import rung4

    monkeypatch.setitem(sys.modules, "botasaurus.browser", None)
    with pytest.raises(BlockedError, match="unavailable"):
        rung4("https://shop.example/", _ctx())


def test_rung4_library_is_actually_importable():
    """The premise of this task, pinned: botasaurus imports HERE
    (Windows 10, Python 3.12) - the stealth extra is real."""
    import botasaurus
    from botasaurus.browser import Driver, browser  # noqa: F401

    assert botasaurus.__file__ is not None


def test_build_rungs_includes_rung4_when_the_flag_is_on():
    from buyerintel.access.rungs import build_rungs

    on = build_rungs(cfg=BrowserConfig() and None, ladder={
        "rung2_scrapling_stealth": False, "rung3_scrapling_dynamic": False,
        "rung4_botasaurus": True})
    assert set(on) == {1, 4}
    off = build_rungs(cfg=None, ladder={"rung4_botasaurus": False})
    assert 4 not in off


# ------------------------------------------- the Brave fallback (10.5)

def test_no_chrome_falls_back_to_brave(monkeypatch):
    """botasaurus targets Google Chrome; when it is MISSING but Brave
    is installed, the run uses Brave via chrome_executable_path
    (verified LIVE on this machine, 2026-12-02: Brave launches,
    driver.get navigates, page_html carries the page)."""
    import buyerintel.access.rung4 as mod

    calls = []

    def fake_factory(url, *, proxy=None, user_agent=None, headless=True,
                     executable_path=None):
        calls.append(executable_path)
        if executable_path is None:      # the Chrome attempt
            raise FileNotFoundError(
                "You don't have Google Chrome installed on your Windows "
                "system.")
        return "brave page"

    monkeypatch.setattr(mod, "_real_factory", fake_factory)
    monkeypatch.setattr(mod, "_brave_executable",
                        lambda: "brave.exe")
    html = mod._chrome_then_brave("https://x/", proxy="http://p:1")
    assert html == "brave page"
    assert calls == [None, "brave.exe"]   # Chrome tried first, then Brave


def test_no_chrome_and_no_brave_reraises(monkeypatch):
    import pytest

    import buyerintel.access.rung4 as mod

    monkeypatch.setattr(mod, "_real_factory", lambda *a, **k: (_ for _ in
                                                               ()).throw(
        FileNotFoundError("You don't have Google Chrome installed.")))
    monkeypatch.setattr(mod, "_brave_executable", lambda: None)
    with pytest.raises(FileNotFoundError):
        mod._chrome_then_brave("https://x/")


def test_other_errors_never_trigger_the_brave_fallback(monkeypatch):
    import pytest

    import buyerintel.access.rung4 as mod

    def boom(*a, **k):
        raise FileNotFoundError("some other missing file")

    monkeypatch.setattr(mod, "_real_factory", boom)
    brave_seen = []
    monkeypatch.setattr(mod, "_brave_executable",
                        lambda: brave_seen.append(1) or "brave.exe")
    with pytest.raises(FileNotFoundError, match="other missing"):
        mod._chrome_then_brave("https://x/")
    assert brave_seen == []               # Brave was never tried


def test_brave_executable_resolves_the_standard_paths(monkeypatch):
    import buyerintel.access.rung4 as mod

    # the LocalAppData form (where THIS machine's Brave lives)
    assert "brave.exe" in (mod._brave_executable() or "").lower()
    monkeypatch.setattr(mod.os.path, "isfile", lambda p: False)
    assert mod._brave_executable() is None


# ------------------------------------------------ the real browser test

PAGE_HTML = ("<html><head><title>rung4 test</title></head>"
             "<body><p>calendula rung4 ok</p></body></html>")


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        data = PAGE_HTML.encode()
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
def test_the_real_rung4_on_a_local_page(page_server):
    """10.5's 'rung 4 ok' branch: the REAL botasaurus fetches a LOCAL
    page through the rung - on THIS machine via BRAVE (no Google
    Chrome here; the rung's own fallback resolves Brave and passes it
    as chrome_executable_path - verified live, 2026-12-02). Skipped
    only when NEITHER browser can launch."""
    from buyerintel.access.rung4 import rung4

    try:
        out = rung4(page_server,
                    RungContext(profile={"user_agent": None}))
    except Exception as exc:   # noqa: BLE001 - the launch failure is the
        msg = f"{type(exc).__name__}: {exc}"   # skip signal, not a bug
        if "chrome" in msg.lower():
            pytest.skip(f"botasaurus cannot run here: {msg[:200]}")
        raise
    assert "calendula rung4 ok" in out.html
