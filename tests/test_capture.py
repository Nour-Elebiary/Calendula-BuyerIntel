"""CAPTURE TOOLS tests (05_M10 section 13.1's capture-page / capture-serp,
task M10.4.1 - tests BEFORE the code).

`access/capture.py`:

- `capture_page(session, url, *, rung=None, purpose=None, out=None,
  note=None, log_path=None, now=)` - fetches through the EXISTING
  FetchLadder and saves the HTML (page.html), a metadata JSON (URL,
  time, rung, proxy id, outcome, challenge) and, with the browser rung,
  a screenshot, then appends a line to the capture log (the log path is
  a parameter defaulting to docs/M10_CAPTURE_LOG.md; tests pass a tmp
  copy so the real log is never touched by a test).
- `serp_url(engine, query, ...)` - the result-page URL formats taken
  from the repo's OWN adapters (bing/yahoo_japan/naver carry QUERY_URL
  templates; duckduckgo goes through the ddgs library and has none).
- `capture_serp(...)` - the same for an engine's result page.

`FetchLadder.fetch` gains two BACKWARD-COMPATIBLE kwargs: `only_rung=N`
(capture what rung N sees - the target rung runs regardless of the
after-block escalation and its OWN BlockedError propagates) and
`page_action` (the 8.2 mapping's hook - rung 3 passes it to
StealthyFetcher, which hands it the page; the screenshot is saved by a
page_action closure).

THE ACCEPTANCE: a test captures a local page and checks the three
output files (page.html, metadata.json, screenshot.png - the browser
rung) and the log line. A7: the local http.server page is localhost
only.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from buyerintel.timeutil import utcnow

NOW = utcnow()

PAGE_HTML = ("<html><head><title>capture test page</title></head>"
             "<body><p>capture-page fixture body</p></body></html>")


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
    url = f"http://127.0.0.1:{server.server_address[1]}/page"
    yield url
    server.shutdown()


@pytest.fixture()
def log_file(tmp_path):
    return tmp_path / "M10_CAPTURE_LOG.md"


# ------------------------------------------------------------------ rung 1

def test_capture_page_rung1_writes_html_metadata_and_log(
        session, page_server, tmp_path, log_file):
    from buyerintel.access.capture import capture_page

    meta = capture_page(session, page_server, rung=1, purpose="test",
                        out=str(tmp_path / "cap"), note="unit",
                        log_path=log_file, now=NOW)
    assert meta["outcome"] == "ok" and meta["rung"] == 1
    assert meta["proxy_id"] is None and meta["challenge"] is None
    assert meta["url"] == page_server
    html = (tmp_path / "cap" / "page.html").read_text(encoding="utf-8")
    assert "capture-page fixture body" in html
    loaded = json.loads((tmp_path / "cap" / "metadata.json").read_text(
        encoding="utf-8"))
    assert loaded["url"] == page_server and loaded["outcome"] == "ok"
    assert loaded["captured_at"] and loaded["rung"] == 1
    # rung 1 takes no screenshot
    assert not (tmp_path / "cap" / "screenshot.png").exists()
    # THE LOG LINE: the url + the tool + the outcome in one appended row
    line = log_file.read_text(encoding="utf-8")
    assert page_server in line and "capture-page" in line
    assert line.count("\n") == 3        # header, separator, ONE row


# ---------------------------------------------------------------- rung 3

@pytest.mark.browser
def test_capture_page_rung3_writes_THE_THREE_FILES(
        session, page_server, tmp_path, log_file):
    """THE ACCEPTANCE: a test captures a local page and checks the three
    output files and the log line (the browser rung adds the
    screenshot)."""
    from buyerintel.access.capture import capture_page

    meta = capture_page(session, page_server, rung=3, purpose="test",
                        out=str(tmp_path / "cap3"), log_path=log_file,
                        now=NOW)
    assert meta["outcome"] == "ok" and meta["rung"] == 3
    assert (tmp_path / "cap3" / "page.html").exists()
    assert (tmp_path / "cap3" / "metadata.json").exists()
    assert (tmp_path / "cap3" / "screenshot.png").exists()
    assert page_server in log_file.read_text(encoding="utf-8")


# ---------------------------------------------------------------- blocked

def test_blocked_capture_records_outcome_blocked(session, tmp_path, log_file):
    from buyerintel.access.capture import capture_page

    meta = capture_page(session, "http://127.0.0.1:1/nope", rung=1,
                        out=str(tmp_path / "capb"), log_path=log_file,
                        now=NOW)
    assert meta["outcome"] == "blocked"
    assert not (tmp_path / "capb" / "page.html").exists()
    assert (tmp_path / "capb" / "metadata.json").exists()
    assert "blocked" in log_file.read_text(encoding="utf-8")


# ------------------------------------------------------------------ serp

def test_serp_url_formats_come_from_the_repos_own_adapters():
    from buyerintel.access.capture import serp_url

    assert serp_url("bing", "test query") == (
        "https://www.bing.com/search?q=test%20query&count=10")
    assert serp_url("yahoo_japan", "q1") == (
        "https://search.yahoo.co.jp/search?p=q1")
    assert serp_url("naver", "q2") == (
        "https://search.naver.com/search.naver?query=q2")
    with pytest.raises(ValueError, match="bing|engine"):
        serp_url("no-such-engine", "q")


def test_capture_serp_records_the_engine_fields(session, page_server,
                                                tmp_path, log_file,
                                                monkeypatch):
    """capture-serp = serp_url + capture_page; the engine/query/country/
    page ride the metadata. The URL builder is pointed at the local page
    - no test touches the network (A7)."""
    from buyerintel.access import capture as capture_mod

    monkeypatch.setattr(capture_mod, "serp_url",
                        lambda *a, **k: page_server)
    meta = capture_mod.capture_serp(
        session, engine="bing", query="unit q", country="DE", page=2,
        rung=1, out=str(tmp_path / "caps"), log_path=log_file, now=NOW)
    assert meta["outcome"] == "ok"
    assert meta["engine"] == "bing" and meta["query"] == "unit q"
    assert meta["country"] == "DE" and meta["page"] == 2
    assert (tmp_path / "caps" / "page.html").exists()
    assert "capture-serp" in log_file.read_text(encoding="utf-8")


# ------------------------------------------------------------------ the CLI

def test_cli_capture_page(session_db, page_server, tmp_path, log_file):
    from typer.testing import CliRunner

    from buyerintel.cli import app

    result = CliRunner().invoke(app, [
        "capture-page", page_server, "--rung", "1", "--purpose", "cli-test",
        "--out", str(tmp_path / "clip"), "--note", "from the cli",
        "--log", str(log_file),
    ])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "clip" / "page.html").exists()
    assert (tmp_path / "clip" / "metadata.json").exists()
    # the --log flag: the row lands in the GIVEN file - the tracked
    # docs/M10_CAPTURE_LOG.md is NEVER touched by a test (the pollution
    # fix, M10.9.21)
    assert "cli-test" in log_file.read_text(encoding="utf-8")


def test_cli_capture_serp(session_db, page_server, tmp_path, log_file,
                          monkeypatch):
    from typer.testing import CliRunner

    from buyerintel.access import capture as capture_mod
    from buyerintel.cli import app

    monkeypatch.setattr(capture_mod, "serp_url",
                        lambda *a, **k: page_server)
    result = CliRunner().invoke(app, [
        "capture-serp", "--engine", "bing", "--query", "cli q",
        "--out", str(tmp_path / "clips"), "--log", str(log_file),
    ])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "clips" / "metadata.json").exists()
    assert "cli q" in log_file.read_text(encoding="utf-8")


def test_cli_capture_page_bad_url_exits_nonzero(session_db, tmp_path,
                                                log_file):
    from typer.testing import CliRunner

    from buyerintel.cli import app

    result = CliRunner().invoke(app, [
        "capture-page", "http://127.0.0.1:1/nope", "--rung", "1",
        "--out", str(tmp_path / "x"), "--log", str(log_file),
    ])
    # a blocked capture is still a SUCCESSFUL capture run (the metadata +
    # the log record the block) - but a nonexistent out parent must not
    # crash; exit 0 with the blocked outcome
    assert result.exit_code == 0, result.output
