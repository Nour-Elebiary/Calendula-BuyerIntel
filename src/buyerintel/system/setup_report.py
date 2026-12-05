"""system/setup_report.py - the SETUP_REPORT generator (05_M10 task
M10.A.10): each prerequisite, version, state and the next missions.

States are HONEST, never optimistic:

- `done`    - the prerequisite is present and working (with version).
- `skipped` - optional and deliberately not configured, with the
              reason and what is lost (never a failure).
- `failed`  - required and missing/broken, with the reason and the
              exact next step (a mission line).

The checks touch ONLY the local machine: the filesystem, the config
files, the localhost services (FlareSolverr, SearXNG) and the
Windows task list. No web calls (A7); every probe is injectable so
the tests fake them.

Relation to buyerintel/setup.py's `prerequisites()` (M10.A.1): that
is the quick setup-check output; this is the REPORT artifact - its
own state vocabulary (done/skipped/failed with reasons + next steps),
its own item set (the tasks, the extras, SearXNG, the proxies count,
the next missions) and full injectability for the seeded tests. The
deliberate overlap (git/uv/config/FlareSolverr) is recorded in
DECISIONS.
"""
from __future__ import annotations

import importlib.metadata
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

from buyerintel.config import PROJECT_ROOT

DEFAULT_REPORT = PROJECT_ROOT / "docs" / "SETUP_REPORT.md"
DEFAULT_PROGRESS = PROJECT_ROOT / "docs" / "M10_PROGRESS.md"
FLARE_URL = "http://localhost:8191"
SEARXNG_URL = "http://localhost:8888"
FLARE_EXE = PROJECT_ROOT / "tools" / "flaresolverr" / "flaresolverr.exe"

# the optional extras (setup.ps1 syncs --all-extras; a missing one is
# a FAILED item with the exact re-sync step) - the DIST names
_EXTRAS = ("holehe", "ddddocr", "argostranslate", "pdfplumber",
           "playwright")


def _dist_version(name: str) -> str | None:
    """The installed dist's version, None when absent (the injectable
    seam - the tests fake it, the real one reads the environment)."""
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None

_STATES = ("done", "skipped", "failed")


def _item(name: str, state: str, *, version: str = "",
          reason: str = "", next_step: str = "") -> dict:
    assert state in _STATES, state
    return {"name": name, "state": state, "version": version,
            "reason": reason, "next": next_step}


def _default_flare_probe(url: str = FLARE_URL) -> str | None:
    """The version string when ready, None otherwise (never raises;
    the localhost contract mirrors flaresolverr_admin._up)."""
    try:
        data = httpx.get(f"{url.rstrip('/')}/", timeout=2.0).json()
    except Exception:    # noqa: BLE001 - down is a state
        return None
    msg = str(data.get("msg") or data.get("message") or "")
    if "ready" in msg.lower() or str(data.get("status") or "").lower() == "ok":
        return str(data.get("version") or "ready")
    return None


def _default_searxng_probe(url: str = SEARXNG_URL) -> bool:
    try:
        return httpx.get(url.rstrip("/") + "/healthz",
                         timeout=2.0).status_code == 200
    except Exception:    # noqa: BLE001 - down is a state
        return False


def _default_task_lister() -> list[str]:
    """The BuyerIntel-* task names (schtasks; never raises - an error
    is an empty list, reported as failed). The CSV rows carry the
    folder path ('\BuyerIntel-Backup') - strip it."""
    try:
        out = subprocess.run(
            ["schtasks", "/Query", "/FO", "CSV"],
            capture_output=True, text=True, timeout=60).stdout
    except Exception:    # noqa: BLE001 - no tasks is a state
        return []
    return sorted({ln.split(",")[0].strip('"').lstrip("\\")
                   for ln in out.splitlines()
                   if ln.lstrip('"\\').startswith("BuyerIntel-")})


def collect_items(*, repo_root: Path | None = None,
                  db_url: str | None = None,
                  flare_probe=None, searxng_probe=None,
                  task_lister=None, progress_path=None,
                  dist_version=None) -> list[dict]:
    """One pass over every prerequisite -> the item dicts."""
    root = repo_root or PROJECT_ROOT
    cfg = root / "config"
    flare_probe = flare_probe or _default_flare_probe
    searxng_probe = searxng_probe or _default_searxng_probe
    task_lister = task_lister or _default_task_lister
    progress_path = progress_path or DEFAULT_PROGRESS
    dist_version = dist_version or _dist_version
    items: list[dict] = []

    # 1-3 the toolchain
    items.append(_item(
        "python", "done", version=sys.version.split()[0]))
    git = shutil.which("git")
    items.append(_item(
        "git", "done" if git else "failed", version=_exe_ver(git),
        reason="" if git else "git is not on PATH",
        next_step="" if git else "install git for Windows"))
    uv = shutil.which("uv")
    items.append(_item(
        "uv", "done" if uv else "failed", version=_exe_ver(uv),
        reason="" if uv else "uv is not on PATH",
        next_step="" if uv else "run scripts/setup.ps1 (installs uv)"))

    # 4 the config files
    missing = [f for f in ("access.yaml", "secrets.yaml", "proxies.txt")
               if not (cfg / f).is_file()]
    items.append(_item(
        "config files", "done" if not missing else "failed",
        version=", ".join(sorted(p.name for p in cfg.glob("*")
                                 if p.is_file()))[:80],
        reason="" if not missing else "missing: " + ", ".join(missing),
        next_step="" if not missing
        else "run scripts/setup.ps1 (creates the templates)"))

    # 5 the keys - the SEEDED repo's files (both name cases: setup-keys
    # writes the env-style name, the template the snake name); the env
    # only counts on the real root (a test machine's env must not leak
    # into a seeded report). The NAMES only, never the values (A3).
    import os

    secrets_path = cfg / "secrets.yaml"
    env = root / ".env"

    def _file_has(text: str, *names: str) -> bool:
        lowered = text.lower()
        return any(n.lower() in lowered and "your-" not in lowered
                   for n in names)

    secrets_text = (secrets_path.read_text(encoding="utf-8",
                                           errors="replace")
                    if secrets_path.is_file() else "")
    env_text = (env.read_text(encoding="utf-8", errors="replace")
                if env.is_file() else "")
    gemini = (_file_has(secrets_text, "GEMINI_API_KEY", "gemini_api_key")
              or _file_has(env_text, "GEMINI_API_KEY"))
    if not gemini and root == PROJECT_ROOT:
        gemini = bool(str(os.environ.get("GEMINI_API_KEY") or "").strip())
    items.append(_item(
        "GEMINI_API_KEY", "done" if gemini else "skipped",
        reason="" if gemini
        else "the key is not set - the LLM enrichment degrades to the "
             "keyword-only path",
        next_step="" if gemini
        else "buyerintel setup-keys (or paste into .env)"))

    # 6 FlareSolverr
    flare_ok = flare_probe(FLARE_URL)
    exe = _flare_exe(root)
    items.append(_item(
        "FlareSolverr", "done" if flare_ok else "failed",
        version=str(flare_ok or ""),
        reason="" if flare_ok
        else ("not running on :8191" if exe.is_file()
              else "not installed (the exe is missing)"),
        next_step="" if flare_ok
        else ("scripts/start_all.ps1 (starts it detached)"
              if exe.is_file()
              else "scripts/setup.ps1 (downloads and installs it)")))

    # 7 the Webshare key (optional) - the same seeded-file check
    webshare = _file_has(secrets_text, "webshare_api_key",
                         "WEBSHARE_API_KEY")
    if not webshare and root == PROJECT_ROOT:
        webshare = bool(str(os.environ.get("WEBSHARE_API_KEY") or "").strip())
    items.append(_item(
        "WEBSHARE_API_KEY", "done" if webshare else "skipped",
        reason="" if webshare
        else "absent - the proxy pool fills from the public lists only",
        next_step="" if webshare
        else "buyerintel setup-keys (paste the Webshare key)"))

    # 8 the proxy pool: the FILES (proxies.txt + the synced webshare
    # file) AND the DB's active rows - the pool is all three (5.1)
    n_proxies = 0
    pool_files = [cfg / "proxies.txt", root / "data" / "proxies.webshare.txt"]
    for src in pool_files:
        if src.is_file():
            n_proxies += sum(1 for ln in src.read_text(
                encoding="utf-8", errors="replace").splitlines()
                if ln.strip() and not ln.lstrip().startswith("#"))
    try:
        from buyerintel.config import load_settings
        from buyerintel.db.engine import get_session
        from buyerintel.db.models import Proxy

        url = db_url or load_settings().db_url
        s = get_session(url)
        try:
            n_db = s.query(Proxy).filter(Proxy.status == "active").count()
        finally:
            s.close()
        n_proxies = max(n_proxies, n_db)
        pool_detail = f"{n_db} active in the DB"
    except Exception:    # noqa: BLE001 - no DB yet: the files carry it
        pool_detail = ""
    items.append(_item(
        "proxy pool", "done" if n_proxies else "failed",
        version=f"{n_proxies} proxies" + (f" ({pool_detail})"
                                          if pool_detail else ""),
        reason="" if n_proxies else "no proxies anywhere "
              "(config/proxies.txt, data/proxies.webshare.txt, the DB)",
        next_step="" if n_proxies
        else "buyerintel proxy-sync-webshare / proxy-refresh"))

    # 9 the database
    rev, db_reason = _db_state(db_url)
    items.append(_item(
        "database", "done" if rev else "failed", version=rev,
        reason=db_reason,
        next_step="" if rev else "buyerintel db-upgrade"))

    # 10 the extras (each dist installed)
    failed_extras = [e for e in _EXTRAS if dist_version(e) is None]
    items.append(_item(
        "extras", "done" if not failed_extras else "failed",
        version=f"{len(_EXTRAS) - len(failed_extras)}/{len(_EXTRAS)}",
        reason="" if not failed_extras
        else "missing: " + ", ".join(failed_extras),
        next_step="" if not failed_extras
        else "uv sync --all-extras (a partial sync PRUNES the extras)"))

    # 11 the scheduled tasks
    tasks = task_lister()
    items.append(_item(
        "scheduled tasks", "done" if tasks else "failed",
        version=f"{len(tasks)} BuyerIntel-* tasks",
        reason="" if tasks
        else "none registered",
        next_step="" if tasks
        else "powershell -File scripts\\register_tasks.ps1"))

    # 12 SearXNG (optional)
    searxng_up = searxng_probe(SEARXNG_URL)
    items.append(_item(
        "SearXNG", "done" if searxng_up else "skipped",
        reason="" if searxng_up
        else "optional - the meta engine; not running",
        next_step="" if searxng_up
        else "start Docker Desktop (the container auto-starts with it)"))

    return items


def _flare_exe(root: Path) -> Path:
    if root == PROJECT_ROOT:
        return FLARE_EXE
    return root / "tools" / "flaresolverr" / "flaresolverr.exe"


def _exe_ver(path: str | None) -> str:
    if not path:
        return ""
    try:
        out = subprocess.run([path, "--version"], capture_output=True,
                             text=True, timeout=30)
        return (out.stdout or out.stderr).strip().splitlines()[0][:40]
    except Exception:    # noqa: BLE001 - an unknown version is fine
        return "present"


def _db_state(db_url: str | None) -> tuple[str, str]:
    try:
        from buyerintel.db.engine import current_revision
        url = db_url
        if url is None:
            from buyerintel.config import load_settings
            url = load_settings().db_url
        rev = current_revision(url)
        return (rev or "", "" if rev else "no revision - run db-upgrade")
    except Exception as exc:    # noqa: BLE001 - down is a state
        return ("", f"the database is unreachable: {exc}"[:140])


def next_missions(progress_path: Path | None = None,
                  limit: int = 6) -> list[str]:
    """The next missions: the Current block of M10_PROGRESS.md (the
    honest, self-updating source - no duplicated task list here)."""
    path = progress_path or DEFAULT_PROGRESS
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    if "## Current" not in text:
        return []
    block = text.split("## Current", 1)[1].splitlines()
    lines: list[str] = []
    for ln in block:
        if lines and ln.strip() and not ln.startswith((" ", "-", "  ", "\t")):
            break
        s = ln.strip()
        if s.startswith("-"):
            lines.append(s)
    return lines[:limit]


def render_markdown(items: list[dict], *, missions=None,
                    progress_path=None) -> str:
    """The SETUP_REPORT.md document (the table + the next missions)."""
    from buyerintel.timeutil import utcnow

    counts = {s: sum(1 for i in items if i["state"] == s)
              for s in _STATES}
    out = [
        "# SETUP_REPORT", "",
        f"Generated {utcnow():%Y-%m-%d %H:%M} UTC by "
        "`buyerintel setup-report`.", "",
        f"**{counts['done']} done / {counts['skipped']} skipped / "
        f"{counts['failed']} failed.**", "",
        "| prerequisite | state | version | reason | next step |",
        "|---|---|---|---|---|",
    ]
    for i in items:
        out.append(
            f"| {i['name']} | {i['state']} | {i['version'] or '-'} | "
            f"{i['reason'] or '-'} | {i['next'] or '-'} |")
    missions = (next_missions(progress_path)
                if missions is None else missions)
    if missions:
        out += ["", "## Next missions", ""]
        out += [f"{m}" for m in missions]
    out.append("")
    return "\n".join(out)


def generate(*, report_path: Path | None = None, **kw) -> dict:
    """Collect + write; returns {items, path, counts}."""
    path = report_path or DEFAULT_REPORT
    progress_path = kw.pop("progress_path", None)
    items = collect_items(**kw)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_markdown(items,
                                    progress_path=progress_path),
                    encoding="utf-8")
    counts = {s: sum(1 for i in items if i["state"] == s)
              for s in _STATES}
    return {"items": items, "path": path, "counts": counts}


def read_report(report_path: Path | None = None) -> list[dict]:
    """The UI's read: the table rows of an existing report ([] when
    absent - the tab says so and offers the button)."""
    path = report_path or DEFAULT_REPORT
    try:
        lines = path.read_text(encoding="utf-8",
                               errors="replace").splitlines()
    except OSError:
        return []
    rows: list[dict] = []
    for ln in lines:
        if ln.startswith("| ") and "---" not in ln \
                and not ln.startswith("| prerequisite"):
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if len(cells) >= 5:
                rows.append(dict(zip(
                    ("name", "state", "version", "reason", "next"),
                    cells, strict=False)))
    return rows
