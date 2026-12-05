"""system/maintenance.py - the maintenance checks (05_M10 task
M10.A.12):

1. A DAILY check that warns when data/ exceeds 5 GB, with the
   biggest folders listed.
2. A WEEKLY `scrapling install` (idempotent) - keeps the browsers
   matched to the library.
3. A WEEKLY 'updates available' list for the main libraries,
   shown in the UI - NEVER applied automatically (the owner reads
   the list and decides).

No auto-application of anything (the rule of 17.5/17.6's person-in-
the-loop is kept): the updates list is read-only.
"""
from __future__ import annotations

import json
import logging
import subprocess
from pathlib import Path

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

DATA_ROOT = PROJECT_ROOT / "data"
BUDGET_GB = 5.0

# the main libraries the weekly list watches (the pipeline's spine)
MAIN_DISTS = ("scrapling", "playwright", "httpx", "sqlalchemy",
              "pydantic", "streamlit", "typer", "alembic")


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} PB"


def folder_sizes(root=None, *, limit: int = 10) -> list[dict]:
    """The biggest folders/files under data/ (one level of the walk,
    the folder's TOTAL recursive size) - the warning's context."""
    root = root or DATA_ROOT
    root = Path(root)
    if not root.is_dir():
        return []
    entries: list[tuple[int, str]] = []
    try:
        children = list(root.iterdir())
    except OSError:
        return []
    for child in children:
        size = _tree_size(child)
        if size > 0:
            entries.append((size, child.name))
    entries.sort(reverse=True)
    return [{"path": f"data/{name}", "bytes": size,
             "human": human_bytes(size)}
            for size, name in entries[:limit]]


def _tree_size(path: Path) -> int:
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def check_data_size(root=None, *, budget_gb: float = BUDGET_GB) -> dict:
    """The 5 GB warning: the total, whether it is over, and the
    biggest folders (never a crash - a missing data/ is an empty
    report)."""
    root = Path(root or DATA_ROOT)
    total = _tree_size(root)
    budget = budget_gb * 1024 ** 3
    return {"total_bytes": total, "total_human": human_bytes(total),
            "budget_human": human_bytes(budget), "over": total > budget,
            "biggest": folder_sizes(root)}


def _pypi_latest(name: str, timeout: float = 10.0) -> str | None:
    """The latest version from PyPI's JSON API (never applied - the
    list is read-only; a network failure is None, not a crash)."""
    try:
        import httpx

        resp = httpx.get(f"https://pypi.org/pypi/{name}/json",
                         timeout=timeout)
        if resp.status_code != 200:
            return None
        return str(resp.json().get("info", {}).get("version") or "") or None
    except Exception:    # noqa: BLE001 - offline is a state
        return None


def _installed_version(name: str) -> str | None:
    try:
        import importlib.metadata

        return importlib.metadata.version(name)
    except Exception:    # noqa: BLE001 - not installed is a state
        return None


def updates_available(dists=MAIN_DISTS, fetch=None) -> list[dict]:
    """{name, installed, latest, update} per main library - the
    WEEKLY list the UI shows. `fetch` is the injectable latest-version
    source (the tests fake it; production is PyPI's JSON API)."""
    fetch = fetch or _pypi_latest
    rows = []
    for name in dists:
        installed = _installed_version(name)
        latest = fetch(name)
        rows.append({"name": name, "installed": installed,
                     "latest": latest,
                     "update": bool(installed and latest
                                    and installed != latest)})
    return rows


def format_updates(rows: list[dict]) -> list[str]:
    """The FORMATTING the UI shows: one line per library, the
    updates first, 'up to date' lines after."""
    updates = [r for r in rows if r["update"]]
    current = [r for r in rows if not r["update"]]
    lines = []
    for r in updates:
        lines.append(f"{r['name']}: {r['installed']} -> "
                     f"{r['latest']} (update available)")
    for r in current:
        v = r["installed"] or r["latest"] or "unknown"
        lines.append(f"{r['name']}: {v} (up to date)")
    return lines


def run_scrapling_install(*, runner=None) -> str:
    """The WEEKLY `uv run scrapling install` (idempotent - the same
    command the setup runs); injectable runner in tests."""
    if runner is not None:
        return runner(["uv", "run", "scrapling", "install"])
    try:
        out = subprocess.run(["uv", "run", "scrapling", "install"],
                             capture_output=True, text=True, timeout=1800)
        return ("ok" if out.returncode == 0
                else f"exit {out.returncode}: {out.stderr[-120:]}")
    except OSError as exc:
        return f"failed: {exc}"


def run_maintenance(*, root=None, fetch=None, runner=None,
                    budget_gb: float = BUDGET_GB,
                    report_path=None, install_browsers=False) -> dict:
    """One pass: the size check + the updates list; when
    install_browsers the WEEKLY `scrapling install` runs (idempotent)
    and its result rides the report. When report_path is given the
    JSON report is persisted (the UI reads the file - it never calls
    PyPI on render; the Refresh button regenerates)."""
    size = check_data_size(root, budget_gb=budget_gb)
    updates = updates_available(fetch=fetch)
    report = {"size": size, "updates": updates,
              "update_lines": format_updates(updates)}
    if install_browsers:
        report["scrapling_install"] = run_scrapling_install(runner=runner)
    path = Path(report_path or DEFAULT_REPORT_PATH)
    if path is not None:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(report, indent=2),
                            encoding="utf-8")
        except OSError:
            log.warning("maintenance report not saved to %s", path)
    return report


DEFAULT_REPORT_PATH = PROJECT_ROOT / "data" / "maintenance_report.json"


def read_report(path=None) -> dict | None:
    """The last persisted report (None when absent - the UI's read)."""
    path = Path(path or DEFAULT_REPORT_PATH)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def maintenance_summary(report: dict) -> str:
    """The one-line summary (the sched task's return, the CLI's
    headline)."""
    size = report["size"]
    n_updates = sum(1 for r in report["updates"] if r["update"])
    warn = "OVER 5 GB" if size["over"] else "ok"
    return (f"data {size['total_human']} / {size['budget_human']} ({warn}); "
            f"{n_updates} update(s) available")
