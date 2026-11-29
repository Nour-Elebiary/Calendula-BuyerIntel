"""The canary (04_M9 s7.7, task M9.7.1).

`run_offline` re-runs EVERY hand recipe (config/sites/*.yaml) against
its saved fixture - offline, must always pass (the s7.5 rule that a
recipe is written only from a saved fixture it passes). Learned files
carry no fixture and are skipped (a note, never a failure).

`run_online_probe` - when online - re-probes up to 3 ACTIVE sources
with the existing `probe_source` (s7.3; it writes the scrape_run and
updates last_rows) and reports any whose rows dropped under half of
`last_rows`.

The report is saved to `data/canary.json` (`save_report`) and its
failures are listed on the System page (`ui.queries.canary_results`).
Relative fixture paths in recipes resolve against the REPO ROOT
(CONFIG_DIR.parent), so the canary is CWD-independent.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from buyerintel.config import CONFIG_DIR
from buyerintel.sources.probe import probe_source
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

CANARY_FILE = "canary.json"
ONLINE_PROBE_LIMIT = 3  # s7.7: re-probe up to 3 active sources


def _fixture_path(fixture: str | Path) -> Path:
    p = Path(fixture)
    return p if p.is_absolute() else CONFIG_DIR.parent / p


def _check_recipe(path: Path, *, min_rows: int) -> dict:
    """One hand recipe against its fixture (the s7.5 rule 1 check)."""
    from buyerintel.sources.recipes import load_recipe
    from buyerintel.sources.scenarios import PageContext, run_ladder

    entry: dict = {
        "recipe": path.stem,
        "host": None,
        "fixture": None,
        "ok": False,
        "rows": 0,
        "winner": None,
        "error_class": None,
        "notes": [],
    }
    # load_recipe validates; an invalid hand recipe is IGNORED by the
    # loader - for the canary that is a FAILURE (recipes must pass)
    recipe, rpath = load_recipe(
        type("_Src", (), {"recipe": path.stem, "url": ""})(), sites_dir=path.parent
    )
    if recipe is None:
        entry["notes"].append(f"recipe invalid or ignored: {path.name}")
        return entry
    entry["host"] = recipe.get("host")
    entry["fixture"] = recipe.get("fixture")
    fixture = _fixture_path(recipe["fixture"])
    if not fixture.exists():
        entry["notes"].append(f"fixture missing: {fixture}")
        return entry
    try:
        html = fixture.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        entry["notes"].append(f"fixture unreadable: {exc}")
        return entry
    ctx = PageContext(
        url=recipe.get("list_url") or f"https://{recipe['host']}/",
        html=html,
        recipe=recipe,
    )
    report = run_ladder(ctx, min_rows=min_rows, recipe=recipe)
    entry["winner"] = report.winner
    entry["rows"] = len(report.result.rows)
    entry["error_class"] = report.error_class
    entry["ok"] = report.winner is not None and entry["rows"] >= min_rows
    if not entry["ok"]:
        entry["notes"].append(
            f"no scenario won (error_class={report.error_class})"
            if report.winner is None
            else f"only {entry['rows']} rows (< min_rows {min_rows})"
        )
    return entry


def run_offline(sites_dir: Path | None = None, min_rows: int | None = None) -> dict:
    """Re-run every hand recipe against its fixture; return the report
    dict (results, skipped, checked, passed, failures, ran_at)."""
    from buyerintel.sources.config import load_sources_config

    if min_rows is None:
        min_rows = load_sources_config().min_rows
    sites = Path(sites_dir) if sites_dir is not None else CONFIG_DIR / "sites"
    results: list[dict] = []
    skipped: list[dict] = []
    if sites.is_dir():
        for path in sorted(sites.rglob("*.yaml")):
            if "_learned" in path.relative_to(sites).parts:
                skipped.append({"recipe": path.stem, "reason": "learned file (no fixture)"})
                continue
            results.append(_check_recipe(path, min_rows=min_rows))
    failures = [r for r in results if not r["ok"]]
    return {
        "ran_at": utcnow().strftime("%Y-%m-%d %H:%M"),
        "checked": len(results),
        "passed": len(results) - len(failures),
        "failed": len(failures),
        "results": results,
        "skipped": skipped,
        "online": [],
    }


def run_online_probe(session, limit: int = ONLINE_PROBE_LIMIT) -> list[dict]:
    """Re-probe up to `limit` ACTIVE sources (oldest probe first) with
    the existing probe_source; a drop is ok=False or rows_found under
    half of last_rows."""
    from sqlalchemy import select

    from buyerintel.db.models import Source

    sources = session.scalars(
        select(Source)
        .where(Source.status == "active")
        .order_by(Source.last_probed_at.asc().nulls_first(), Source.id)
        .limit(limit)
    ).all()
    out = []
    for src in sources:
        try:
            report = probe_source(session, src)
        except Exception as exc:  # a probe crash is a failure, not a crash
            log.warning("canary probe of source %s crashed: %s", src.id, exc)
            out.append(
                {
                    "source_id": src.id,
                    "name": src.name or src.host,
                    "url": src.url,
                    "ok": False,
                    "rows_found": 0,
                    "last_rows": src.last_rows,
                    "dropped": True,
                    "notes": [f"probe crashed: {exc}"],
                }
            )
            continue
        dropped = (not report.ok) or (
            src.last_rows is not None
            and src.last_rows > 0
            and report.rows_found < src.last_rows / 2
        )
        out.append(
            {
                "source_id": src.id,
                "name": src.name or src.host,
                "url": src.url,
                "ok": bool(report.ok),
                "rows_found": report.rows_found,
                "last_rows": src.last_rows,
                "dropped": bool(dropped),
                "notes": [f"class={report.error_class}" if report.error_class else "rows hold"],
            }
        )
    return out


def save_report(report: dict) -> Path:
    """Write the report to data/canary.json (the System page reads it)."""
    from buyerintel.config import DATA_DIR  # at call time (tests patch it)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    target = DATA_DIR / CANARY_FILE
    target.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8", newline="\n")
    return target


def load_report() -> dict | None:
    """The last canary report, or None when the canary never ran."""
    from buyerintel.config import DATA_DIR  # at call time (tests patch it)

    try:
        return json.loads((DATA_DIR / CANARY_FILE).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def run_all(session, *, online: bool = False, sites_dir: Path | None = None) -> dict:
    """The full canary: the offline fixture check plus - with `online` -
    the active-source probe. The report is saved and returned."""
    report = run_offline(sites_dir=sites_dir)
    if online:
        report["online"] = run_online_probe(session)
    save_report(report)
    return report
