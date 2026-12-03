"""buyerintel/setup.py - the environment prerequisites (05_M10 section
17.3, task M10.A.1).

`prerequisites()` returns one row per prerequisite
({name, state: 'ok'|'missing'|'unknown', detail}); `buyerintel
setup-check` prints them; `scripts/setup.ps1` is the thin wrapper the
spec demands ("all logic worth testing lives in Python commands").

States: ok (present and working), missing (with the remedy in the
detail), unknown (cannot be checked offline - e.g. the scrapling
browser downloads; the remedy is the command). A3: secret VALUES are
NEVER read into the rows - only which key NAMES are set.
"""
from __future__ import annotations

import datetime as dt
import logging
import shutil
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]

log = logging.getLogger(__name__)

# the known key names (config/secrets.example.yaml, section 5) - the
# NAMES are reported; never the values (A3)
KNOWN_KEYS = ["twocaptcha_api_key", "capsolver_api_key",
              "capmonster_api_key", "anticaptcha_api_key",
              "nopecha_api_key", "brave_api_key", "google_cse_api_key",
              "google_cse_id"]

GITIGNORE_NEEDS = ["tools/", "config/secrets.yaml", "config/proxies.txt",
                   ".env", "data/"]


def _config_state(path: Path, *, required: bool,
                  remedy: str) -> dict:
    if path.is_file():
        return {"name": f"config {path.name}", "state": "ok",
                "detail": str(path.relative_to(PROJECT_ROOT))}
    if not required:
        return {"name": f"config {path.name}", "state": "missing",
                "detail": f"optional; {remedy}"}
    return {"name": f"config {path.name}", "state": "missing",
            "detail": remedy}


def _flaresolverr_state() -> dict:
    exe = PROJECT_ROOT / "tools" / "flaresolverr" / "flaresolverr.exe"
    if not exe.is_file():
        return {"name": "FlareSolverr", "state": "missing",
                "detail": ("not installed; setup downloads it to "
                           "tools/flaresolverr/ (or: buyerintel "
                           "flaresolverr-install, M10.A.3)")}
    import httpx

    try:
        resp = httpx.get("http://localhost:8191/", timeout=2.0)
        msg = str(resp.json().get("msg") or "")
        version = str(resp.json().get("version") or "?")
        if "ready" in msg.lower() or str(
                resp.json().get("status") or "").lower() == "ok":
            return {"name": "FlareSolverr", "state": "ok",
                    "detail": f"installed; ready (version {version})"}
    except Exception as exc:   # noqa: BLE001 - down is a state, not a crash
        log.info("flaresolverr health probe failed: %s", exc)
    return {"name": "FlareSolverr", "state": "unknown",
            "detail": ("installed but not answering on "
                       "http://localhost:8191 - start it (M10.A.3)")}


def _keys_state() -> dict:
    """Which key NAMES are set (secrets.yaml or env) - never the
    values (A3)."""
    from buyerintel.config import load_secrets

    try:
        secrets = load_secrets() or {}
    except Exception:   # noqa: BLE001 - a malformed secrets file
        secrets = {}
    import os

    set_names = [k for k in KNOWN_KEYS
                 if (secrets.get(k) or os.environ.get(k.upper()))]
    missing = [k for k in KNOWN_KEYS if k not in set_names]
    if not set_names:
        return {"name": "solver keys", "state": "missing",
                "detail": ("no keys set yet - buyerintel setup-keys "
                           f"opens the sign-up pages (M10.A.2); optional: "
                           f"{', '.join(missing[:4])}...")}
    return {"name": "solver keys", "state": "ok",
            "detail": (f"set: {', '.join(set_names)}; missing: "
                       f"{', '.join(missing) if missing else 'none'}")}


def _gitignore_state() -> dict:
    gi = PROJECT_ROOT / ".gitignore"
    if not gi.is_file():
        return {"name": ".gitignore", "state": "missing",
                "detail": "the repo's .gitignore is gone"}
    text = gi.read_text(encoding="utf-8", errors="ignore")
    missing = [line for line in GITIGNORE_NEEDS
               if line not in text]
    if missing:
        return {"name": ".gitignore", "state": "missing",
                "detail": ("not ignored: " + ", ".join(missing)
                           + " - setup appends them")}
    return {"name": ".gitignore", "state": "ok",
            "detail": "the local state files are ignored"}


def _db_state() -> dict:
    try:
        from buyerintel.config import load_settings
        from buyerintel.db.engine import (
            current_revision,
            pending_revisions,
        )

        url = load_settings().db_url
        current = current_revision(url)
        pending = pending_revisions(url)
        if not current:
            return {"name": "database revision", "state": "missing",
                    "detail": "no revision applied - run buyerintel "
                              "db-upgrade"}
        if pending:
            return {"name": "database revision", "state": "missing",
                    "detail": f"{len(pending)} pending - run buyerintel "
                              "db-upgrade"}
        return {"name": "database revision", "state": "ok",
                "detail": f"current at {current}"}
    except Exception as exc:   # noqa: BLE001 - a state, not a crash
        return {"name": "database revision", "state": "unknown",
                "detail": f"could not check: {type(exc).__name__}"}


def prerequisites() -> list[dict]:
    """Each prerequisite and its state - the setup-check output and
    scripts/setup.ps1's step (0)."""
    rows: list[dict] = []
    for tool, remedy in (("git", "install git (https://git-scm.com)"),
                         ("uv", "install uv (https://docs.astral.sh/uv/)")):
        found = shutil.which(tool)
        rows.append({"name": tool,
                     "state": "ok" if found else "missing",
                     "detail": found or remedy})
    try:
        import buyerintel  # noqa: F401 - the sync state

        rows.append({"name": "python dependencies", "state": "ok",
                     "detail": "the project imports (uv sync done)"})
    except ImportError:
        rows.append({"name": "python dependencies", "state": "missing",
                     "detail": "run uv sync"})
    try:
        import scrapling  # noqa: F401

        rows.append({"name": "scrapling browsers", "state": "unknown",
                     "detail": "the library imports; the browser "
                               "downloads cannot be checked offline - "
                               "run uv run scrapling install"})
    except ImportError:
        rows.append({"name": "scrapling browsers", "state": "missing",
                     "detail": "run uv sync + uv run scrapling install"})
    rows.append(_config_state(
        PROJECT_ROOT / "config" / "access.yaml", required=True,
        remedy="tracked in git - restore with git checkout"))
    rows.append(_config_state(
        PROJECT_ROOT / "config" / "secrets.yaml", required=True,
        remedy="copy from config/secrets.example.yaml (or run "
               "buyerintel setup-keys, M10.A.2)"))
    rows.append(_config_state(
        PROJECT_ROOT / "config" / "proxies.txt", required=False,
        remedy="setup creates a commented template"))
    env = PROJECT_ROOT / ".env"
    if env.is_file():
        rows.append({"name": ".env", "state": "ok",
                     "detail": str(env.relative_to(PROJECT_ROOT))})
    else:
        rows.append({"name": ".env", "state": "missing",
                     "detail": "copy from .env.example"})
    rows.append(_gitignore_state())
    rows.append(_db_state())
    rows.append(_flaresolverr_state())
    rows.append(_keys_state())
    return rows


# ------------------------------------------------------------- -Reset

LOG_GLOB = "setup-*.log"


def reset_created(*, tools_dir: Path | None = None,
                  logs_dir: Path | None = None,
                  config_extras: dict | None = None,
                  dry_run: bool = False) -> list[Path]:
    """-Reset: remove ONLY what setup created (M10.A.1). Returns the
    removed paths (or the would-remove list under dry_run).

    - the FlareSolverr folder (tools/flaresolverr/) - always;
    - the setup logs (data/logs/setup-*.log) - always;
    - the config files the script creates - ONLY when byte-identical
      to their template (an owner-edited file is KEPT); proxies.txt
      (whose template is written inline by the script) only when it
      contains nothing but blank and comment lines. The tracked files
      (config/access.yaml) are never touched.
    """
    tools_dir = tools_dir or (PROJECT_ROOT / "tools")
    logs_dir = logs_dir or (PROJECT_ROOT / "data" / "logs")
    config_extras = config_extras or {
        "secrets.yaml": (PROJECT_ROOT / "config" / "secrets.yaml",
                         PROJECT_ROOT / "config"
                         / "secrets.example.yaml"),
        "proxies.txt": (PROJECT_ROOT / "config" / "proxies.txt", None),
        ".env": (PROJECT_ROOT / ".env",
                 PROJECT_ROOT / ".env.example"),
    }
    removed: list[Path] = []

    flare = tools_dir / "flaresolverr"
    if flare.is_dir():
        if not dry_run:
            shutil.rmtree(flare)
        removed.append(flare)
    if logs_dir.is_dir():
        for log in sorted(logs_dir.glob(LOG_GLOB)):
            if not dry_run:
                log.unlink()
            removed.append(log)
    for _name, (path, tmpl) in config_extras.items():
        if not path.is_file():
            continue
        if tmpl is not None:
            is_setup = (tmpl.is_file()
                        and path.read_bytes() == tmpl.read_bytes())
        else:
            is_setup = all(
                line.strip() == "" or line.strip().startswith("#")
                for line in path.read_text(encoding="utf-8",
                                           errors="ignore").splitlines())
        if is_setup:
            if not dry_run:
                path.unlink()
            removed.append(path)
    return removed


def append_gitignore_needs(*, dry_run: bool = False) -> list[str]:
    """The .gitignore check (17.2's Environment row): append the
    missing ignore lines (the local state files are never committed,
    A3). Returns the appended lines."""
    gi = PROJECT_ROOT / ".gitignore"
    text = gi.read_text(encoding="utf-8", errors="ignore") \
        if gi.is_file() else ""
    missing = [line for line in GITIGNORE_NEEDS if line not in text]
    if missing and not dry_run:
        with gi.open("a", encoding="utf-8") as fh:
            fh.write("\n# setup (M10.A.1): the local state files\n")
            for line in missing:
                fh.write(f"{line}\n")
    return missing


def setup_log_path(now: dt.datetime | None = None) -> Path:
    """data/logs/setup-<stamp>.log - the script's log file (created on
    demand; -DryRun logs nothing)."""
    now = now or dt.datetime.now(dt.UTC)
    log_dir = PROJECT_ROOT / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    return log_dir / f"setup-{now.strftime('%Y%m%d-%H%M%S')}.log"
