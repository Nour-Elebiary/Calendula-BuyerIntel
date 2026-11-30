"""BROWSER SETUP tests (05_M10 task M10.0.4 - tests BEFORE the wiring).

Two parts:

1. The pytest markers `live` and `browser` are REGISTERED in
   pyproject.toml (no PytestUnknownMarkWarning anywhere; the acceptance).
2. A `@pytest.mark.browser` SMOKE TEST: a local `http.server` page fetched
   with scrapling's `StealthyFetcher.fetch` (run 3's engine) and its text
   checked. Localhost only (A7: no test calls the internet); skipped when
   no browser is installed (tests/conftest.py).

The `live` marker itself is never used by a test here - A7: live checks
run only on request (`uv run pytest -m live`).
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

PAGE = (
    "<html><head><title>browser smoke</title></head>"
    "<body><h1 id=\"hit\">calendula browser smoke ok</h1></body></html>"
)


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        body = PAGE.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def page_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/smoke.html"
    server.shutdown()


# ------------------------------------------------- marker registration


def test_live_and_browser_markers_are_registered():
    """The acceptance's first half: no unknown-marker warnings means both
    markers are declared in pyproject's pytest ini_options."""
    import tomllib

    from buyerintel.config import PROJECT_ROOT

    data = tomllib.loads(
        (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    markers = (data["tool"]["pytest"]["ini_options"].get("markers") or [])
    names = {m.split(":")[0].strip() for m in markers}
    assert {"live", "browser"} <= names


def test_browser_tests_skip_without_a_browser():
    """A7: browser tests skip when no browser is installed - the conftest
    hook must exist and consult a real availability check."""
    from buyerintel.config import PROJECT_ROOT

    conftest = (PROJECT_ROOT / "tests" / "conftest.py").read_text(encoding="utf-8")
    assert "def pytest_collection_modifyitems" in conftest
    assert "_browser_available" in conftest
    assert "uv run scrapling install" in conftest   # the skip names the remedy


# --------------------------------------------------- the browser smoke


@pytest.mark.browser
def test_stealthy_fetcher_fetches_a_local_page(page_server):
    """Run 3's engine (scrapling StealthyFetcher over patchright Chromium)
    fetches a LOCAL page headlessly and reads its text."""
    from scrapling.fetchers import StealthyFetcher

    response = StealthyFetcher.fetch(page_server, headless=True,
                                     network_idle=False)
    text = response.get_all_text()
    assert "calendula browser smoke ok" in text
    assert response.status == 200
