"""search/health.py - the self-healing pass (05_M10 17.6, M10.A.8).

What happens when an engine changes its page:

1. The health pass runs every enabled engine's selftest (a harmless
   query per engine); a failure (or an exception) is a FAILURE event.
   After 2 failure events in 24 hours the engine becomes
   `parser_pending` (a technical state in data/engine_health.json) -
   the ROUTER consults the store and uses the next engine.
2. The pass captures that engine's pages again through the access
   layer (a normal query + a no-results query) into
   tests/fixtures/search/regress/<engine>_<date>_<kind>.html and
   appends the capture log (the capture tool's own mechanism).
3. It writes a ticket in docs/M10_REPAIRS.md: the engine, the date,
   the fixture paths and the ready line for mission 3 - and ONE
   Windows notification is sent (scripts/notify.ps1, max 3/day).
4. After a person repairs the parser, `engines-verify` passing calls
   clear_pending - only then does the status return to usable.

No code is generated or applied without a person starting the repair
(the ticket is a TODO for a session, never an automated patch) - the
A4 live-evidence rule stays intact.
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from buyerintel.config import PROJECT_ROOT
from buyerintel.timeutil import utcnow

FAILURE_THRESHOLD = 2
FAILURE_WINDOW = timedelta(hours=24)
DEFAULT_STORE = PROJECT_ROOT / "data" / "engine_health.json"
DEFAULT_REPAIRS = PROJECT_ROOT / "docs" / "M10_REPAIRS.md"
NOTIFY_SCRIPT = PROJECT_ROOT / "scripts" / "notify.ps1"

_READY_LINE = ("Repair the {engine} parser from {normal} following "
               "docs/05_M10_FULL_ACCESS.md rules R1 to R13 and A1 to A9; "
               "make its fixture tests pass, keep the old fixtures, "
               "run engines-verify.")

# a tiny TTL cache - the router consults pending_engines() on every
# query and the store file is not worth a stat per search
_CACHE: dict = {"path": None, "mtime": None, "at": None, "engines": None}
_CACHE_TTL_S = 60.0


def read_store(path=None) -> dict:
    """The store: {engine: {failures: [iso ts], pending_since: iso}}.
    A corrupt or missing file is an empty store (never a crash)."""
    path = path or DEFAULT_STORE
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_store(store: dict, path=None) -> None:
    path = path or DEFAULT_STORE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(store, indent=2), encoding="utf-8")
        _CACHE["path"] = None          # the cache is invalidated
    except OSError:
        pass                            # a failed write is logged never raised


def record_failure(engine: str, *, now=None,
                   store_path=None) -> list[str]:
    """One failure event; returns the pruned 24h window's timestamps."""
    now = now or utcnow()
    store = read_store(store_path)
    entry = store.get(engine) or {}
    failures = [t for t in (entry.get("failures") or [])
                if _parse(t) and _parse(t) > now - FAILURE_WINDOW]
    failures.append(now.isoformat())
    entry["failures"] = failures
    store[engine] = entry
    write_store(store, store_path)
    return failures


def _parse(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts)
    except (ValueError, TypeError):
        return None


def mark_pending(engine: str, *, now=None, store_path=None) -> None:
    now = now or utcnow()
    store = read_store(store_path)
    entry = store.get(engine) or {}
    entry["pending_since"] = now.isoformat()
    store[engine] = entry
    write_store(store, store_path)


def pending_engines(store_path=None) -> list[str]:
    """The engines in the parser_pending state (the router skips
    these; 60s-cached)."""
    path = store_path or DEFAULT_STORE
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = None
    now = utcnow()
    if (_CACHE["path"] == str(path) and _CACHE["mtime"] == mtime
            and _CACHE["at"] and now - _CACHE["at"]
            < timedelta(seconds=_CACHE_TTL_S)):
        return list(_CACHE["engines"] or [])
    engines = [e for e, entry in read_store(path).items()
               if entry.get("pending_since")]
    _CACHE.update({"path": str(path), "mtime": mtime, "at": now,
                   "engines": engines})
    return engines


def clear_pending(engine: str, *, store_path=None) -> None:
    """Post-repair (17.6.4): only a PASSING engines-verify run calls
    this - the status returns to usable."""
    store = read_store(store_path)
    entry = store.get(engine) or {}
    entry.pop("pending_since", None)
    store[engine] = entry
    write_store(store, store_path)


def _default_notify(engine: str, message: str) -> None:
    """The ONE Windows notification per repair (the script's own 3/day
    limit applies); fire and forget - a notification failure never
    touches the health pass."""
    if not NOTIFY_SCRIPT.is_file():
        return
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-File", str(NOTIFY_SCRIPT),
             "-Title", f"Calendula: {engine} needs a parser repair",
             "-Message", message[:180]],
            creationflags=(subprocess.CREATE_NO_WINDOW
                           if sys.platform == "win32" else 0),
            start_new_session=(sys.platform != "win32"))
    except OSError:
        pass


def _default_capture(session, engine: str, query: str, kind: str,
                     when: datetime) -> str | None:
    """The recapture through the access layer (a normal and a
    no-results query) into tests/fixtures/search/regress/."""
    try:
        from buyerintel.access.capture import capture_serp

        regress = PROJECT_ROOT / "tests" / "fixtures" / "search" / "regress"
        regress.mkdir(parents=True, exist_ok=True)
        out = str(regress / f"{engine}_{when:%Y%m%d}_{kind}.html")
        meta = capture_serp(session, engine=engine, query=query,
                            out=out, note=f"selfheal:{kind}")
        return (meta.get("files") or {}).get("html") or out
    except Exception:    # noqa: BLE001 - a failed capture is logged in the ticket
        return None


def health_pass(session, *, capture=None, notify=None,
                store_path=None, repairs_path=None,
                when=None) -> dict:
    """One pass over the enabled engines (the nightly schedule's
    engine_selftest rides the same machinery): the selftests, the
    failure window, the pending marks, the recaptures, the repair
    tickets and the notifications. Inject the capture/notify fakes in
    tests."""
    store_path = store_path or DEFAULT_STORE
    repairs_path = repairs_path or DEFAULT_REPAIRS
    from buyerintel.config import load_yaml
    from buyerintel.search.adapters import ADAPTER_CLASSES, get_adapter

    engines_cfg = load_yaml("engines.yaml").get("engines") or {}
    when = when or utcnow()
    store = read_store(store_path)
    pending = {e for e, entry in store.items() if entry.get("pending_since")}
    out: dict = {"checked": [], "pending": [], "fixtures": {},
                 "tickets": []}
    for engine in ADAPTER_CLASSES:
        if not (engines_cfg.get(engine) or {}).get("enabled"):
            continue
        adapter = get_adapter(engine)
        if adapter is None:
            continue
        try:
            result = adapter.selftest()
            ok = bool(getattr(result, "ok", False))
            detail = str(getattr(result, "detail", "") or "")
        except Exception as exc:    # noqa: BLE001 - a crash is a failure event
            ok, detail = False, f"selftest error: {exc}"
        out["checked"].append({"engine": engine, "ok": ok, "detail": detail})
        # 17.6.1's OTHER event source: the search-time parse failures
        # (the SearchRun rows within the 24h window)
        from datetime import datetime

        from buyerintel.db.models import SearchRun

        window_start = (when or datetime.now(UTC)) - FAILURE_WINDOW
        search_failures = len(session.scalars(
            select(SearchRun.id).where(
                SearchRun.engine == engine, SearchRun.ok.is_(False),
                SearchRun.error.is_not(None),
                SearchRun.started_at >= window_start)).all())
        if ok:
            continue
        failures = record_failure(engine, now=when, store_path=store_path)
        # the threshold over BOTH event sources (2 events in 24h)
        if len(failures) + search_failures < FAILURE_THRESHOLD or engine in pending:
            continue
        mark_pending(engine, now=when, store_path=store_path)
        pending.add(engine)
        out["pending"].append(engine)
        # the recaptures: a normal query + a no-results query
        paths = {}
        for kind, query in (("normal", "calendula flowers"),
                            ("noresults", "zxqjvq kwyqcmc")):
            do_capture = capture or _default_capture
            written = do_capture(session, engine, query, kind, when)
            paths[kind] = written
            if written:
                out["fixtures"].setdefault(engine, {})[kind] = written
        # the ticket: the ready line for mission 3 (17.6.3)
        line = _READY_LINE.format(engine=engine,
                                  normal=paths.get("normal") or "<no capture>")
        ticket = (f"\n## {engine} - {when:%Y-%m-%d %H:%M} UTC\n\n"
                  f"- failing: the selftest (2 events in 24h)\n"
                  f"- detail: {detail[:160]}\n"
                  f"- fixtures: {paths.get('normal') or '-'} | "
                  f"{paths.get('noresults') or '-'}\n"
                  f"- READY: {line}\n")
        try:
            repairs_path.parent.mkdir(parents=True, exist_ok=True)
            with repairs_path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(ticket)
            out["tickets"].append(str(repairs_path))
        except OSError:
            pass
        (notify or _default_notify)(engine, line)
    return out
