"""access/verify.py - `buyerintel engines-verify` (05_M10 section
17.6.4 + 13.1 via M10.A.5's capture-all, task M10.9.1).

The engines' verification: the repo's SAVED FIXTURES re-parsed
through the adapters - never the live web (A7 for the tests; the
command itself is offline by design: "runs the old and the new
fixtures; only if all pass does the status return to ok").

Rows: {engine, state: ok|fail|pending|no_fixtures, fixtures: n,
verified: live|unverified, detail}. exit 1 when any fixture parse
FAILS (the honest fail signal 17.6.4 acts on).
"""
from __future__ import annotations

import logging
from pathlib import Path

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

FIXTURES_DIR = PROJECT_ROOT / "tests" / "fixtures" / "search"

# the module-level parse functions (written from the saved fixtures only)
PARSE_FNS = {
    "bing": "buyerintel.search.adapters.bing:parse_results",
    "naver": "buyerintel.search.adapters.naver:parse_results",
    "yahoo_japan": "buyerintel.search.adapters.yahoo_japan:parse_results",
}

# the JSON fixtures (the osm adapter's sources)
_JSON_FIXTURES = {"osm": ["osm_overpass.json"]}


def _load_parse_fn(path: str):
    import importlib

    module_name, _, fn_name = path.partition(":")
    return getattr(importlib.import_module(module_name), fn_name)


def _fixtures_for(engine: str, fixtures_dir: Path) -> list[Path]:
    files: list[Path] = []
    direct = fixtures_dir / f"{engine}.html"
    if direct.is_file():
        files.append(direct)
    live = fixtures_dir / "live" / engine
    if live.is_dir():
        files.extend(sorted(live.glob("*.html")))
    for name in _JSON_FIXTURES.get(engine, []):
        p = fixtures_dir / name
        if p.is_file():
            files.append(p)
    return files


def verify_rows(*, engine: str | None = None,
                fixtures_dir: Path | None = None) -> list[dict]:
    """One row per engine: the fixtures re-parsed through the adapter
    (ok when every fixture parses to at least one result; a parse
    error OR zero results = fail - a clean no-results page is not a
    fixture's job). No fixtures + not VERIFIED = pending (with the
    adapter's written reason)."""
    from buyerintel.search.adapters import (
        ADAPTER_CLASSES,
        VERIFIED,
        get_adapter,
    )

    fixtures_dir = fixtures_dir or FIXTURES_DIR
    if engine is not None and engine not in ADAPTER_CLASSES:
        raise ValueError(
            f"engine {engine!r} is not registered (registered: "
            f"{sorted(ADAPTER_CLASSES)})")
    engines = [engine] if engine is not None else sorted(ADAPTER_CLASSES)
    rows: list[dict] = []
    for name in engines:
        files = _fixtures_for(name, fixtures_dir)
        verified = "live" if name in VERIFIED else "unverified"
        if name in PARSE_FNS and files:
            parse = _load_parse_fn(PARSE_FNS[name])
            parsed, failures = 0, []
            for path in files:
                try:
                    if name in _JSON_FIXTURES:
                        import json

                        results = parse(json.loads(
                            path.read_text(encoding="utf-8")))
                    else:
                        results = parse(
                            path.read_text(encoding="utf-8",
                                           errors="replace"))
                    if not results:
                        failures.append(
                            f"{path.name}: 0 results")
                    else:
                        parsed += len(results)
                except Exception as exc:    # noqa: BLE001 - the fail IS the signal
                    failures.append(f"{path.name}: "
                                    f"{type(exc).__name__}: {exc}"[:120])
            if failures:
                rows.append({"engine": name, "state": "fail",
                             "fixtures": len(files), "verified": verified,
                             "detail": "; ".join(failures)[:200]})
            else:
                rows.append({"engine": name, "state": "ok",
                             "fixtures": len(files), "verified": verified,
                             "detail": f"{parsed} results parsed"})
        elif name in VERIFIED:
            rows.append({"engine": name,
                         "state": "ok" if files else "no_fixtures",
                         "fixtures": len(files), "verified": verified,
                         "detail": ("verified=live; the fixtures are "
                                    "not in a parse-checkable format")
                         if not files else "fixtures present"})
        else:
            adapter = get_adapter(name)
            detail = (getattr(adapter, "_detail", None)
                      or "no response fixture (R3) - the parser is "
                         "written from a live capture (M10.7)")
            rows.append({"engine": name, "state": "pending",
                         "fixtures": len(files), "verified": verified,
                         "detail": detail})
    return rows
