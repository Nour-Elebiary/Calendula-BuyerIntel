"""PROXY-SYNC-WEBSHARE tests (05_M10 section 17.4, task M10.A.4 -
tests BEFORE the code, in access/webshare.py + cli
proxy-sync-webshare + the daily scheduler task).

The task: with `webshare_api_key`, page through the proxy list
endpoint (mode `direct`), build
`http://username:password@proxy_address:port` entries for VALID
proxies, write them to `data/proxies.webshare.txt` (git-ignored,
read as ONE MORE FILE by the proxy loader), tag
`kind=datacenter source=webshare` and the bandwidth budget tag,
sync into the proxy table, and a daily scheduler task.

The acceptance: a FAKE Webshare server test covers pagination,
invalid proxies skipped, a 401 giving a clear message, and a
credential never reaching a log or the database.

A4: the endpoint, the `Authorization: Token <key>` header and the
response schema CONFIRMED from the Webshare API docs
(apidocs.webshare.io/proxy-list/list, opened 2026-12-03; the
unauthenticated 401 captured live 2026-12-03 in M10.A.2's row). A7:
no test touches the network - the fake server is 127.0.0.1.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from buyerintel.access.webshare import (
    WEBSHARE_LINE_TAGS,
    WebshareError,
    build_webshare_entry,
    fetch_webshare_proxies,
    sync_webshare,
    write_webshare_file,
)

PAGE1 = {
    "count": 3, "next": None, "previous": None,
    "results": [
        {"id": "d-1", "username": "u1", "password": "pSECRET-1",
         "proxy_address": "10.1.0.1", "port": 8168, "valid": True,
         "country_code": "US", "city_name": "NYC"},
        {"id": "d-2", "username": "u2", "password": "pSECRET-2",
         "proxy_address": "10.1.0.2", "port": 8168, "valid": False,
         "country_code": "DE", "city_name": "Berlin"},
        {"id": "d-3", "username": "u3", "password": "pSECRET-3",
         "proxy_address": "10.1.0.3", "port": 8168, "valid": True,
         "country_code": "FR", "city_name": "Paris"},
    ],
}
PAGE2 = {
    "count": 3, "next": None, "previous": "page-1",
    "results": [
        {"id": "d-4", "username": "u4", "password": "pSECRET-4",
         "proxy_address": "10.1.0.4", "port": 8168, "valid": True,
         "country_code": "US", "city_name": "LA"},
    ],
}


class _Handler(BaseHTTPRequestHandler):
    calls: list = []

    def do_GET(self):  # noqa: N802 - http.server API
        _Handler.calls.append((self.path,
                               self.headers.get("Authorization")))
        auth = self.headers.get("Authorization") or ""
        if auth != "Token good":
            data = json.dumps({"detail": "Authentication credentials "
                                         "were not provided."}).encode()
            self.send_response(401)
            self._body(data)
            return
        if "page=2" in self.path:
            data = json.dumps(PAGE2).encode()
        else:
            page1 = dict(PAGE1)
            page1["next"] = self.headers.get("Host", "") + "page2-marker"
            data = json.dumps(page1).encode()   # the modified copy!
        self.send_response(200)
        self._body(data)

    def _body(self, data):
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


@pytest.fixture()
def fake_webshare():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Handler.calls = []
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield {"base": base, "calls": _Handler.calls}
    server.shutdown()
    server.server_close()


def _fetch(fake_webshare, **kw):
    """The real fetcher against the fake server (the pagination loop
    driven by the `next` marker)."""
    return fetch_webshare_proxies(key="good", base=fake_webshare["base"],
                                  page_size=25, **kw)


# ---------------------------------------------------------------- fetch

def test_pagination_follows_the_next_marker(fake_webshare):
    import httpx as _hx

    def get(url, headers, timeout):
        if "page2-marker" in url:
            url = url.replace(
                "page2-marker",
                fake_webshare["base"] + "/api/v2/proxy/list/"
                "?mode=direct&page=2&page_size=25")
        return _hx.get(url, headers=headers, timeout=timeout)

    results = fetch_webshare_proxies(key="good", base=fake_webshare["base"],
                                     get=get, page_size=25)
    paths = [p for p, _ in fake_webshare["calls"]]
    assert any("page=2" in p for p in paths)      # pagination happened
    assert all("mode=direct" in p for p in paths)
    assert all(a == "Token good" for _, a in fake_webshare["calls"])
    valid = [r for r in results if r["valid"]]
    assert len(valid) == 3 and len(results) == 4


def test_invalid_proxies_are_skipped_in_the_entries(fake_webshare):
    def get(url, headers, timeout):
        return httpx.get(url, headers=headers, timeout=timeout)

    results = fetch_webshare_proxies(key="good", base=fake_webshare["base"],
                                     get=get, page_size=25,
                                     max_pages=1)
    entries = [build_webshare_entry(r) for r in results]
    built = [e for e in entries if e is not None]
    assert len(built) == 2               # the valid=False proxy skipped
    for e in built:
        assert e.kind == "datacenter" and e.tags.get("source") == "webshare"
        assert e.tags.get("budget") == "webshare"


def test_401_gives_a_clear_message(fake_webshare):
    def get(url, headers, timeout):
        return httpx.get(url, headers=headers, timeout=timeout)

    with pytest.raises(WebshareError) as exc:
        fetch_webshare_proxies(key="WRONG", base=fake_webshare["base"],
                               get=get, page_size=25)
    msg = str(exc.value)
    assert "401" in msg and "webshare_api_key" in msg
    assert "WRONG" not in msg            # the key never echoed (A3)


def test_the_line_format_and_round_trip():
    entry = build_webshare_entry(PAGE1["results"][0])
    assert entry is not None
    line = (f"http://{entry.username}:{entry.password}"
            f"@{entry.host}:{entry.port} country=US "
            f"{' '.join(f'{k}={v}' for k, v in WEBSHARE_LINE_TAGS.items())}")
    assert "pSECRET-1" in line           # the FILE carries credentials
    assert "kind=datacenter source=webshare budget=webshare" in line


# ----------------------------------------------------------------- write

def test_write_webshare_file_is_lf_one_line_each(tmp_path):
    entries = [e for e in (build_webshare_entry(r)
                           for r in PAGE1["results"]) if e is not None]
    p = tmp_path / "proxies.webshare.txt"
    write_webshare_file(p, entries)
    text = p.read_bytes().decode("utf-8")
    assert "\r" not in text
    assert text.count("http://") == 2    # the invalid one is not written
    assert "source=webshare" in text


# ----------------------------------------------------------------- sync

def test_sync_writes_the_file_and_the_db_holds_no_credential(
        fake_webshare, tmp_path, caplog):
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.engine import get_engine, init_db
    from buyerintel.db.models import Proxy

    def get(url, headers, timeout):
        return httpx.get(url, headers=headers, timeout=timeout)

    url = f"sqlite:///{tmp_path / 'ws.db'}"
    init_db(get_engine(url))
    session = sessionmaker(bind=get_engine(url))()
    try:
        out = sync_webshare(
            session, key="good", dest=tmp_path / "proxies.webshare.txt",
            base=fake_webshare["base"], get=get, page_size=25,
            max_pages=1)
        assert out["written"] == 2 and out["sync"]["added"] == 2
        rows = session.query(Proxy).all()
        blob = " ".join(str(vars(r)) for r in rows)
        assert "pSECRET-1" not in blob and "pSECRET-3" not in blob
        assert all(r.display.count("***") == 1 for r in rows)
        assert all(r.url_hash for r in rows)
    finally:
        session.close()
    # a credential never reached a log either
    blob = " ".join(str(r.getMessage()) for r in caplog.records)
    assert "pSECRET-1" not in blob and "Token good" not in blob


def test_sync_is_idempotent(fake_webshare, tmp_path):
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.engine import get_engine, init_db

    def get(url, headers, timeout):
        return httpx.get(url, headers=headers, timeout=timeout)

    url = f"sqlite:///{tmp_path / 'ws2.db'}"
    init_db(get_engine(url))
    factory = sessionmaker(bind=get_engine(url))
    session = factory()
    try:
        sync_webshare(session, key="good",
                      dest=tmp_path / "proxies.webshare.txt",
                      base=fake_webshare["base"], get=get, page_size=25,
                      max_pages=1)
        out = sync_webshare(session, key="good",
                            dest=tmp_path / "proxies.webshare.txt",
                            base=fake_webshare["base"], get=get,
                            page_size=25, max_pages=1)
        assert out["sync"]["added"] == 0    # upserted, not duplicated
    finally:
        session.close()


def test_sync_combines_the_other_files_no_proxy_killed(fake_webshare,
                                                       tmp_path):
    """The task's dead-marks: sync_file_proxies kills file rows absent
    from the given entries - so the webshare sync combines the OTHER
    files' entries (config/proxies.txt) before syncing."""
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.engine import get_engine, init_db
    from buyerintel.db.models import Proxy

    def get(url, headers, timeout):
        return httpx.get(url, headers=headers, timeout=timeout)

    other = tmp_path / "proxies.txt"
    other.write_bytes(b"http://bob:s3cret-pw@10.2.0.1:8080 country=DE\n")
    url = f"sqlite:///{tmp_path / 'ws3.db'}"
    init_db(get_engine(url))
    session = sessionmaker(bind=get_engine(url))()
    try:
        out = sync_webshare(
            session, key="good", dest=tmp_path / "proxies.webshare.txt",
            base=fake_webshare["base"], get=get, page_size=25,
            max_pages=1, other_files=[other])
        rows = session.query(Proxy).all()
        assert len(rows) == 3               # 2 webshare + 1 file proxy
        assert all(r.status == "active" for r in rows)   # none killed
        assert out["sync"]["added"] == 3
    finally:
        session.close()


# ------------------------------------------------------------ the config

def test_the_webshare_file_is_one_more_loader_file():
    from buyerintel.access.config import load_access_config

    files = load_access_config().proxies.files
    assert "data/proxies.webshare.txt" in files
    assert "config/proxies.txt" in files


# ------------------------------------------------------------- CLI + job

def test_cli_sync_without_a_key_is_honest(monkeypatch, tmp_path):
    from typer.testing import CliRunner

    import buyerintel.access.webshare as ws
    from buyerintel.cli import app

    monkeypatch.setattr(ws, "get_webshare_key", lambda: None)
    result = CliRunner().invoke(app, ["proxy-sync-webshare"])
    assert result.exit_code == 0, result.output
    assert "webshare_api_key" in result.output
    assert "setup-keys" in result.output


def test_cli_sync_with_the_fake_server(fake_webshare, monkeypatch, tmp_path,
                                       session_db):
    """The sync goes to the TMP database (session_db) - never the dev
    DB (this test's first run polluted the dev DB with the fake
    server's proxies; fixed)."""
    from typer.testing import CliRunner

    import buyerintel.access.webshare as ws
    from buyerintel.cli import app

    monkeypatch.setattr(ws, "WEBSHARE_DEST",
                        tmp_path / "proxies.webshare.txt")
    monkeypatch.setattr(ws, "WEBSHARE_BASE", fake_webshare["base"])
    monkeypatch.setattr(ws, "get_webshare_key", lambda: "good")
    result = CliRunner().invoke(app, ["proxy-sync-webshare"])
    assert result.exit_code == 0, result.output
    assert "pSECRET" not in result.output        # A3: masked only
    assert "webshare" in result.output
    assert (tmp_path / "proxies.webshare.txt").is_file()
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Proxy

    s = get_session()
    hosts = [r.display or "" for r in s.query(Proxy).all()]
    s.close()
    assert any("10.1.0." in h for h in hosts)


def test_the_daily_scheduler_task_enqueues(tmp_path):
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.engine import get_engine, init_db
    from buyerintel.sched.tasks import TASKS

    url = f"sqlite:///{tmp_path / 'sched.db'}"
    init_db(get_engine(url))
    session = sessionmaker(bind=get_engine(url))()
    try:
        note = TASKS["proxy_sync_webshare"](session)
        assert "enqueued" in note
        from buyerintel.db.models import WorkItem

        items = session.query(WorkItem).all()
        assert [i.job_type for i in items] == ["PROXY_SYNC_WEBSHARE"]
    finally:
        session.close()


def test_cli_proxy_refresh_runs_the_job_logic_synchronously(session_db,
                                                            monkeypatch):
    """setup.ps1 step 8 calls `buyerintel proxy-refresh` (M10.9.20):
    the PROXY_REFRESH job's logic run NOW in the CLI - the file/gateway/
    public/Tor sync - printing the honest per-source counts."""
    from typer.testing import CliRunner

    import buyerintel.pipeline.jobs.access as access_jobs
    from buyerintel.cli import app
    from buyerintel.pipeline.worker import JobOutcome

    called = {}

    def fake_job(session, item):
        called["item"] = item
        return JobOutcome(result={"file_added": 0, "gateway_added": 0,
                                  "public_added": 0, "public_fetched": 0,
                                  "tor": "absent"})

    monkeypatch.setattr(access_jobs, "proxy_refresh_job", fake_job)
    result = CliRunner().invoke(app, ["proxy-refresh"])
    assert result.exit_code == 0, result.output
    assert "file_added" in result.output
    assert "tor" in result.output
    assert called["item"] is None        # the handler never uses it
