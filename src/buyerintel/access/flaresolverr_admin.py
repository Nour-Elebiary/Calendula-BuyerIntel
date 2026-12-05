"""access/flaresolverr_admin.py - the FlareSolverr lifecycle (05_M10
section 17.4, task M10.A.3): flaresolverr-install, flaresolverr-start,
flaresolverr-update and the worker's watchdog.

- latest_tag: the redirect of
  https://github.com/FlareSolverr/FlareSolverr/releases/latest (302 ->
  .../tag/<tag>) - no API token. CONFIRMED LIVE 2026-12-03 (302 ->
  tag/v3.5.2); the asset URL on 2026-12-03 (M10.A.1's capture row).
- install: download the release zip, extract to tools/flaresolverr/
  (replacing - never merging), record the version: the RELEASE TAG at
  install time; the version the RUNNING process REPORTS is recorded
  by start_process (DECISIONS row - starting the exe during install
  would need a Chrome it can find).
- start_process: spawn, poll the health JSON
  ({"status": "ok", "msg": "... ready", "version": ...}) until ready,
  record the reported version into version.txt; on timeout kill the
  process and raise FlareSolverrError - honest.
- maybe_update: replace the files only when the latest tag is
  DEFINITELY newer (a parsed vA.B.C compare; an unparseable pair is a
  no-op - never downgrade, never guess).
- FlareWatchdog: the worker's watchdog - health every 60 s, restart
  at most once per 10 min, only when the exe is installed.

All fetchers/subprocesses are injectable (A7: the tests use a fake
release server and a fake executable script; nothing touches the
real web).
"""
from __future__ import annotations

import io
import logging
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

import httpx

from buyerintel.access.flaresolverr import FlareSolverrError
from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

REPO_LATEST = ("https://github.com/FlareSolverr/FlareSolverr"
               "/releases/latest")
ASSET = "flaresolverr_windows_x64.zip"
VERSION_FILE = "version.txt"

WATCHDOG_EXE = PROJECT_ROOT / "tools" / "flaresolverr" / "flaresolverr.exe"
WATCHDOG_URL = "http://localhost:8191"
CHECK_INTERVAL_S = 60.0        # 17.4 A.3: health every 60 seconds
RESTART_INTERVAL_S = 600.0     # ... restart at most once per 10 minutes


def _version_path(dest: Path) -> Path:
    return dest / VERSION_FILE


def write_version(dest: Path, version: str) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    _version_path(dest).write_bytes(f"{version}\n".encode())


def read_recorded_version(dest: Path) -> str | None:
    p = _version_path(dest)
    if not p.is_file():
        return None
    text = p.read_text(encoding="utf-8").strip()
    return text or None


# ------------------------------------------------------------ latest_tag

def latest_tag(*, fetch=None) -> tuple[str, str]:
    """(tag, asset_url) from the releases/latest redirect - no API
    token (confirmed live 2026-12-03)."""
    if fetch is None:
        def fetch():
            resp = httpx.get(REPO_LATEST, follow_redirects=False,
                             timeout=30.0)
            return resp.headers.get("location") or ""
    location = fetch()
    match = re.search(r"/releases/tag/([^/?]+)", location or "")
    if not match:
        raise FlareSolverrError(
            f"flaresolverr_update: no tag in the redirect ({location!r})")
    tag = match.group(1)
    url = (f"https://github.com/FlareSolverr/FlareSolverr"
           f"/releases/download/{tag}/{ASSET}")
    return tag, url


# --------------------------------------------------------------- install

def _flatten_single_root(dest: Path) -> None:
    """Release zips often wrap everything in one root folder (the real
    flaresolverr_windows_x64.zip does). extractall then puts the exe a
    level DOWN - and every consumer (WATCHDOG_EXE, setup.ps1) checks
    the top level, so the install looks missing forever (the owner's
    repeated-download report, 2026-12-05). When dest holds exactly one
    directory child and no exe, hoist that child's contents up."""
    exe = dest / "flaresolverr.exe"
    if exe.exists():
        return
    children = [p for p in dest.iterdir()]
    if len(children) == 1 and children[0].is_dir():
        root = children[0]
        for item in root.iterdir():
            shutil.move(str(item), str(dest / item.name))
        root.rmdir()


def install(*, dest: Path | None = None, tag: str | None = None,
            fetch_bytes=None) -> dict:
    """Download the release zip, extract to dest (REPLACING the
    folder's content), record the release tag as the installed
    version."""
    dest = dest or (PROJECT_ROOT / "tools" / "flaresolverr")
    if tag is None:
        tag, asset_url = latest_tag()
    else:
        asset_url = (f"https://github.com/FlareSolverr/FlareSolverr"
                     f"/releases/download/{tag}/{ASSET}")
    if fetch_bytes is None:
        def fetch_bytes(url: str) -> bytes:
            return httpx.get(url, timeout=600.0,
                             follow_redirects=True).content
    data = fetch_bytes(asset_url)
    if dest.exists():
        shutil.rmtree(dest)          # replace, never merge
    dest.mkdir(parents=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(dest)
    _flatten_single_root(dest)
    write_version(dest, tag)
    log.info("flaresolverr installed: %s -> %s", tag, dest)
    return {"tag": tag, "dest": dest, "bytes": len(data)}


# ---------------------------------------------------------- start/health

def _up(url: str, timeout: float = 2.0) -> dict | None:
    """The readiness dict when the service answers ready; None
    otherwise (never raises)."""
    try:
        resp = httpx.get(f"{url.rstrip('/')}/", timeout=timeout)
        data = resp.json()
    except Exception:    # noqa: BLE001 - down is a state
        return None
    msg = str(data.get("msg") or data.get("message") or "")
    if ("ready" in msg.lower()
            or str(data.get("status") or "").lower() == "ok"):
        return data
    return None


def start_process(*, start_cmd: list[str] | None = None,
                  url: str | None = None,
                  dest: Path | None = None,
                  poll_s: float = 2.0,
                  max_wait_s: float = 60.0) -> dict:
    """Spawn the executable (default tools/flaresolverr/
    flaresolverr.exe, cwd = its folder) and poll the health JSON until
    ready; record the version it REPORTS (overrides the install tag).
    On timeout: kill the process, raise - honest."""
    dest = dest or (PROJECT_ROOT / "tools" / "flaresolverr")
    url = url or WATCHDOG_URL
    if start_cmd is None:
        exe = dest / "flaresolverr.exe"
        if not exe.is_file():
            raise FlareSolverrError(
                "flaresolverr_down: not installed - run buyerintel "
                "flaresolverr-install (M10.A.3)")
        start_cmd = [str(exe)]
    # DETACHED (the owner's finding, 2026-12-05): the child shared its
    # spawner's console, so when the console's owner died the SERVICE
    # died with it. On Windows CREATE_NO_WINDOW gives it its own
    # hidden console + a new process group; on POSIX start_new_session
    # (setsid) is the equivalent.
    if sys.platform == "win32":
        proc = subprocess.Popen(
            start_cmd, cwd=str(dest),
            creationflags=subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        proc = subprocess.Popen(start_cmd, cwd=str(dest),
                                start_new_session=True)
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        data = _up(url)
        if data is not None:
            version = str(data.get("version") or "?")
            write_version(dest, version)   # the version it REPORTS
            log.info("flaresolverr started: %s (version %s)",
                     start_cmd[0], version)
            return {"proc": proc, "version": version, "url": url}
        if proc.poll() is not None:
            break                          # the process died already
        time.sleep(poll_s)
    proc.kill()
    raise FlareSolverrError(
        f"flaresolverr_down: did not answer ready on {url} "
        f"within {max_wait_s:g}s")


# ---------------------------------------------------------------- update

def _parse_tag(tag: str) -> tuple | None:
    parts = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (tag or "").strip())
    if not parts:
        return None
    return tuple(int(g) for g in parts.groups())


def maybe_update(*, dest: Path | None = None, tag: str | None = None,
                 fetch_bytes=None) -> dict:
    """Replace the files only when the latest tag is DEFINITELY newer
    than the recorded one (a parsed vA.B.C compare - never downgrade,
    never guess on an unparseable version)."""
    dest = dest or (PROJECT_ROOT / "tools" / "flaresolverr")
    if tag is None:
        tag, _ = latest_tag()
    recorded = read_recorded_version(dest)
    if recorded == tag:
        return {"action": "none", "version": recorded}
    new = _parse_tag(tag)
    old = _parse_tag(recorded or "")
    if new is None or (recorded is not None and old is None):
        return {"action": "none", "version": recorded,
                "detail": "unparseable version - not guessing"}
    if recorded is not None and old is not None and new <= old:
        return {"action": "none", "version": recorded}
    install(dest=dest, tag=tag, fetch_bytes=fetch_bytes)
    return {"action": "updated", "from": recorded, "to": tag}


# -------------------------------------------------------------- watchdog

class FlareWatchdog:
    """The worker's watchdog (17.4 A.3): health every check_interval
    seconds; restart at most once per restart_interval (10 min); only
    when the executable is installed. tick(now) returns one of 'up' |
    'restarted' | 'restart_skipped' | 'down_no_exe' (now = monotonic
    seconds - injected so the rate limit is testable)."""

    def __init__(self, *, url: str = WATCHDOG_URL,
                 start_cmd: list[str] | None = None,
                 dest: Path | None = None,
                 check_interval: float = CHECK_INTERVAL_S,
                 restart_interval: float = RESTART_INTERVAL_S,
                 poll_s: float = 2.0, max_wait_s: float = 60.0):
        self.url = url
        self.start_cmd = start_cmd
        self.dest = dest or (PROJECT_ROOT / "tools" / "flaresolverr")
        self.check_interval = check_interval
        self.restart_interval = restart_interval
        self.poll_s = poll_s
        self.max_wait_s = max_wait_s
        self.restarts = 0
        self.last_restart: float | None = None

    def tick(self, now: float) -> str:
        if _up(self.url) is not None:
            return "up"
        exe = self.dest / "flaresolverr.exe"
        if self.start_cmd is None and not exe.is_file():
            return "down_no_exe"
        if (self.last_restart is not None
                and now - self.last_restart < self.restart_interval):
            return "restart_skipped"
        try:
            start_process(start_cmd=self.start_cmd, url=self.url,
                          dest=self.dest, poll_s=self.poll_s,
                          max_wait_s=self.max_wait_s)
        except FlareSolverrError as exc:
            log.warning("watchdog restart failed: %s", exc)
            return "restart_failed"
        self.restarts += 1
        self.last_restart = now
        log.info("watchdog: flaresolverr restarted (restart #%d)",
                 self.restarts)
        return "restarted"

    def run(self, stop: threading.Event) -> None:
        while not stop.wait(self.check_interval):
            try:
                self.tick(time.monotonic())
            except Exception as exc:    # noqa: BLE001 - never kill the worker
                log.warning("watchdog tick failed: %s",
                            type(exc).__name__)


def maybe_start_watchdog(stop: threading.Event, *, url: str | None = None,
                         check_interval: float = CHECK_INTERVAL_S,
                         restart_interval: float = RESTART_INTERVAL_S,
                         exe: Path | None = None) -> threading.Thread | None:
    """The worker's hook: a daemon watchdog thread WHEN the exe is
    installed; None (inert - no thread, no HTTP) otherwise."""
    exe = exe if exe is not None else WATCHDOG_EXE
    if not (exe if isinstance(exe, Path) else Path(exe)).is_file():
        log.info("watchdog inert: flaresolverr not installed")
        return None
    wd = FlareWatchdog(url=url or WATCHDOG_URL, dest=exe.parent,
                       check_interval=check_interval,
                       restart_interval=restart_interval)
    thread = threading.Thread(target=wd.run, args=(stop,),
                              daemon=True, name="flaresolverr-watchdog")
    thread.start()
    return thread


def run_worker_watchdog(stop: threading.Event) -> None:
    """Kept for clarity: the worker calls maybe_start_watchdog."""
    maybe_start_watchdog(stop)
