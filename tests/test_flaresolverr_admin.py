"""FLARESOLVERR LIFECYCLE tests (05_M10 section 17.4, task M10.A.3 -
tests BEFORE the code, in access/flaresolverr_admin.py + cli
flaresolverr-install/-start/-update + the worker watchdog).

The acceptance: tests against a FAKE RELEASE SERVER (an http.server
serving the latest-tag redirect and the release zip) and a FAKE
flaresolverr EXECUTABLE (a small script that serves the health JSON)
cover install, start, health, crash, restart and update.

A4: the redirect `https://github.com/FlareSolverr/FlareSolverr/
releases/latest` was followed LIVE 2026-12-03 (302 -> tag/v3.5.2, no
API token) and the asset URL on 2026-12-03 (M10.A.1's row). A7: no
test touches the real web - the admin module's fetchers are
injected.
"""
from __future__ import annotations

import io
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import buyerintel.access.flaresolverr_admin as admin
from buyerintel.access.flaresolverr_admin import (
    FlareWatchdog,
    install,
    latest_tag,
    maybe_update,
    read_recorded_version,
    start_process,
    write_version,
)

FAKE_TAG = "v9.9.9"

# the fake executable: serves the health JSON, dies after argv[2] s
FAKE_EXE = """\
import json, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
port = int(sys.argv[1])
crash = float(sys.argv[2]) if len(sys.argv) > 2 and sys.argv[2] else None
class H(BaseHTTPRequestHandler):
    def do_GET(self):
        d = json.dumps({"status": "ok", "msg": "FlareSolverr is ready",
                        "version": "vTEST"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)
    def log_message(self, *a):
        pass
srv = ThreadingHTTPServer(("127.0.0.1", port), H)
if crash:
    threading.Timer(crash, srv.shutdown).start()
srv.serve_forever()
"""


def _zip_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("flaresolverr.exe", b"stub flaresolverr exe")
        z.writestr("README.txt", b"stub")
    return buf.getvalue()


class _ReleaseHandler(BaseHTTPRequestHandler):
    calls: list = []

    def do_GET(self):  # noqa: N802 - http.server API
        _ReleaseHandler.calls.append(self.path)
        if self.path == "/releases/latest":
            self.send_response(302)
            self.send_header(
                "Location",
                f"http://127.0.0.1/releases/tag/{FAKE_TAG}")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.endswith(".zip"):
            data = _zip_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        self.send_response(404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture()
def fake_release():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ReleaseHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _ReleaseHandler.calls = []
    base = f"http://127.0.0.1:{server.server_address[1]}"
    yield {"base": base, "calls": _ReleaseHandler.calls}
    server.shutdown()
    server.server_close()


@pytest.fixture()
def fake_exe(tmp_path):
    """The fake flaresolverr executable (a script serving the health
    JSON); (path, start_cmd_factory)."""
    script = tmp_path / "fake_flaresolverr.py"
    script.write_bytes(FAKE_EXE.encode("utf-8"))

    def cmd(port: int, crash_after: str = "") -> list[str]:
        return [subprocess.sys.executable, str(script), str(port),
                crash_after]

    return {"script": script, "cmd": cmd}


def _free_port() -> int:
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


# ------------------------------------------------------------ latest_tag

def test_latest_tag_parses_the_redirect(fake_release):
    import httpx

    tag, url = latest_tag(fetch=lambda: httpx.get(
        fake_release["base"] + "/releases/latest",
        follow_redirects=False, timeout=10.0).headers.get("location"))
    assert tag == FAKE_TAG
    assert f"/releases/download/{FAKE_TAG}/" in url
    assert _ReleaseHandler.calls[-1] == "/releases/latest"


# --------------------------------------------------------------- install

def test_install_downloads_extracts_and_records_the_tag(fake_release,
                                                        tmp_path):
    dest = tmp_path / "tools" / "flaresolverr"
    fetched = []
    out = install(dest=dest, tag=FAKE_TAG,
                  fetch_bytes=lambda url: (fetched.append(url)
                                           or _zip_bytes()))
    exe = dest / "flaresolverr.exe"
    assert exe.is_file() and exe.read_bytes() == b"stub flaresolverr exe"
    assert read_recorded_version(dest) == FAKE_TAG   # the tag recorded
    assert out["tag"] == FAKE_TAG and out["dest"] == dest
    # the zip came from the TAG's asset path (the real host is the
    # github releases CDN - the fake server serves the same path)
    assert fetched[0].endswith(
        f"/releases/download/{FAKE_TAG}/flaresolverr_windows_x64.zip")


def test_install_flattens_the_real_nested_root_zip(fake_release, tmp_path):
    """The REAL GitHub release zip (the owner's report 2026-12-05:
    FlareSolverr downloaded on every setup run) wraps everything in a
    root folder - extractall left tools/flaresolverr/flaresolverr/
    flaresolverr.exe and EVERY consumer checks the top level, so the
    exe was never found and setup.ps1 re-downloaded ~378 MB each run.
    install() must FLATTEN a single-root zip."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("flaresolverr/flaresolverr.exe", b"nested real exe")
        z.writestr("flaresolverr/_internal/x.txt", b"x")
        z.writestr("flaresolverr/README.txt", b"readme")
    dest = tmp_path / "tools" / "flaresolverr"
    install(dest=dest, tag=FAKE_TAG, fetch_bytes=lambda url: buf.getvalue())
    # the exe lands at the TOP level - the level every consumer checks
    assert (dest / "flaresolverr.exe").is_file()
    assert (dest / "flaresolverr.exe").read_bytes() == b"nested real exe"
    assert (dest / "_internal" / "x.txt").is_file()
    assert (dest / "README.txt").is_file()
    assert not (dest / "flaresolverr").exists()   # the root folder gone
    assert read_recorded_version(dest) == FAKE_TAG


def test_install_replaces_an_existing_install(fake_release, tmp_path):
    dest = tmp_path / "tools" / "flaresolverr"
    dest.mkdir(parents=True)
    stale = dest / "stale.txt"
    stale.write_bytes(b"old")
    install(dest=dest, tag=FAKE_TAG, fetch_bytes=lambda url: _zip_bytes())
    assert not stale.exists()           # replaced, not merged
    assert (dest / "flaresolverr.exe").is_file()


# ----------------------------------------------------------------- start

def test_start_polls_until_ready_and_records_the_reported_version(
        tmp_path, fake_exe):
    port = _free_port()
    proc = start_process(
        start_cmd=fake_exe["cmd"](port), url=f"http://127.0.0.1:{port}",
        dest=tmp_path, poll_s=0.1, max_wait_s=10.0)
    try:
        assert proc["version"] == "vTEST"    # the version it REPORTS
        assert read_recorded_version(tmp_path) == "vTEST"
    finally:
        proc["proc"].kill()


def test_start_times_out_honestly(tmp_path, fake_exe):
    port = _free_port()                  # nothing listens there
    from buyerintel.access.flaresolverr import FlareSolverrError

    with pytest.raises(FlareSolverrError):
        start_process(
            start_cmd=[subprocess.sys.executable, "-c", "import time; "
                       "time.sleep(30)"],
            url=f"http://127.0.0.1:{port}", dest=tmp_path,
            poll_s=0.1, max_wait_s=0.5)


def test_start_spawns_the_service_detached(tmp_path, fake_exe, monkeypatch):
    """The owner's finding (2026-12-05): the spawned service SHARED its
    spawner's console - when the console's owner died (a stuck shell
    wrapper cleaned up with taskkill), FlareSolverr died with it. The
    spawn must be DETACHED: CREATE_NO_WINDOW + a new process group on
    Windows (its own hidden console), start_new_session on POSIX."""
    port = _free_port()
    captured = {}

    class _FakeProc:
        def poll(self):
            return None

        def kill(self):
            pass

    def spy_popen(cmd, **kw):
        captured["kw"] = kw
        captured["cmd"] = cmd
        return _FakeProc()

    monkeypatch.setattr(admin.subprocess, "Popen", spy_popen)
    from buyerintel.access.flaresolverr import FlareSolverrError

    with pytest.raises(FlareSolverrError):
        # nothing answers on the port: the timeout path (fast) - the
        # spawn kwargs are what this test pins
        start_process(start_cmd=fake_exe["cmd"](port),
                      url=f"http://127.0.0.1:{port}", dest=tmp_path,
                      poll_s=0.05, max_wait_s=0.3)
    assert captured["cmd"], "Popen was not called"
    if sys.platform == "win32":
        flags = captured["kw"].get("creationflags", 0)
        assert flags & getattr(subprocess, "CREATE_NO_WINDOW", 0), flags
        assert flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0), \
            flags
    else:
        assert captured["kw"].get("start_new_session") is True


def test_write_and_read_recorded_version(tmp_path):
    write_version(tmp_path, "v1.2.3")
    assert read_recorded_version(tmp_path) == "v1.2.3"
    assert read_recorded_version(tmp_path / "nope") is None


# -------------------------------------------------------------- update

def test_update_replaces_when_a_newer_tag_exists(fake_release, tmp_path):
    dest = tmp_path / "tools" / "flaresolverr"
    write_version(dest, "v3.3.0")
    out = maybe_update(dest=dest, tag=FAKE_TAG,
                       fetch_bytes=lambda url: _zip_bytes())
    assert out["action"] == "updated"
    assert read_recorded_version(dest) == FAKE_TAG
    assert (dest / "flaresolverr.exe").is_file()


def test_update_is_a_noop_when_current(fake_release, tmp_path):
    dest = tmp_path / "tools" / "flaresolverr"
    write_version(dest, FAKE_TAG)
    out = maybe_update(dest=dest, tag=FAKE_TAG,
                       fetch_bytes=lambda url: pytest.fail(
                           "no download when current"))
    assert out["action"] == "none"


def test_update_never_downgrades(fake_release, tmp_path):
    dest = tmp_path / "tools" / "flaresolverr"
    write_version(dest, "v10.0.0")
    out = maybe_update(dest=dest, tag=FAKE_TAG,
                       fetch_bytes=lambda url: pytest.fail("no download"))
    assert out["action"] == "none"       # latest < recorded: keep ours


# ------------------------------------------------------------- watchdog

def test_watchdog_sees_health_and_restarts_after_a_crash(tmp_path,
                                                         fake_exe):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    first = subprocess.Popen(fake_exe["cmd"](port, "0.4"))
    try:
        wd = FlareWatchdog(url=url,
                           start_cmd=fake_exe["cmd"](port, "0.4"),
                           dest=tmp_path, check_interval=60.0,
                           restart_interval=600.0, poll_s=0.1,
                           max_wait_s=5.0)
        assert wd.tick(100.0) == "up"        # healthy: no restart
        time.sleep(1.0)                      # the fake crashed (0.4 s)
        assert wd.tick(700.0) == "restarted"   # last_restart was None
        assert wd.restarts == 1
        # the restart brought it back
        assert wd.tick(700.5) == "up"
    finally:
        first.kill()


def test_watchdog_restarts_at_most_once_per_10_minutes(tmp_path,
                                                       fake_exe):
    port = _free_port()
    url = f"http://127.0.0.1:{port}"
    first = subprocess.Popen(fake_exe["cmd"](port, "0.4"))
    try:
        wd = FlareWatchdog(url=url,
                           start_cmd=fake_exe["cmd"](port, "0.4"),
                           dest=tmp_path, check_interval=60.0,
                           restart_interval=600.0, poll_s=0.1,
                           max_wait_s=5.0)
        assert wd.tick(100.0) == "up"
        time.sleep(1.0)                      # crash
        assert wd.tick(700.0) == "restarted"   # first down: allowed
        time.sleep(1.0)                      # the restarted one crashes
        assert wd.tick(705.0) == "restart_skipped"   # 5 s < 600 s
        assert wd.restarts == 1
        assert wd.tick(1400.0) == "restarted"  # 700 s >= 600 s: allowed
        assert wd.restarts == 2
    finally:
        first.kill()


def test_watchdog_without_the_exe_makes_no_restart(tmp_path):
    wd = FlareWatchdog(url=f"http://127.0.0.1:{_free_port()}",
                       start_cmd=None, dest=tmp_path, poll_s=0.1,
                       max_wait_s=0.3)
    assert wd.tick(0.0) == "down_no_exe"
    assert wd.restarts == 0


def test_run_worker_hook_starts_the_watchdog_only_when_installed(
        monkeypatch, tmp_path, fake_exe):
    from sqlalchemy.orm import sessionmaker

    import buyerintel.access.flaresolverr_admin as admin
    from buyerintel.db.engine import get_engine, init_db
    from buyerintel.pipeline.worker import run_worker

    seen = []
    monkeypatch.setattr(admin, "maybe_start_watchdog",
                        lambda stop, **kw: seen.append(True) or None)
    monkeypatch.setattr(admin, "WATCHDOG_EXE", tmp_path / "no-exe.exe")
    url = f"sqlite:///{tmp_path / 'wd.db'}"
    init_db(get_engine(url))
    factory = sessionmaker(bind=get_engine(url))
    # the hook: run_worker consults maybe_start_watchdog, which decides
    # by the exe's presence; with no exe no thread spawns and the
    # worker is unaffected
    stats = run_worker(factory, once=True)
    assert stats["processed"] == 0
    assert seen == [True]                # the hook was consulted
