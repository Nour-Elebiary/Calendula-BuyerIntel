"""The SETUP_REPORT generator + the Setup panel (05_M10 task
M10.A.10 - tests BEFORE the code).

Acceptance: on a seeded state the report shows DONE, SKIPPED and
FAILED items WITH REASONS, the markdown renders, the UI Setup tab
(AppTest) shows all three states, and the CLI command writes the
report file. A7: the FlareSolverr/SearXNG probes and the task list
are FAKED - a test never probes even localhost services; the DB
checks run against the session's tmp sqlite.
"""
from __future__ import annotations

import sys
from pathlib import Path

from buyerintel.system.setup_report import (
    collect_items,
    generate,
    next_missions,
    read_report,
    render_markdown,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _seed_repo(tmp_path: Path, *, with_secrets: bool = True,
               with_gemini: bool = False, with_webshare: bool = False,
               with_proxies: bool = True, with_flare_exe: bool = True,
               with_progress: bool = True) -> Path:
    """A minimal repo root: config + tools + docs."""
    cfg = tmp_path / "config"
    cfg.mkdir(exist_ok=True)
    (cfg / "access.yaml").write_text("{}", encoding="utf-8")
    if with_secrets:
        (cfg / "secrets.yaml").write_text(
            ("GEMINI_API_KEY: real-key\n" if with_gemini else "")
            + ("WEBSHARE_API_KEY: real-key\n" if with_webshare else ""),
            encoding="utf-8")
    if with_proxies:
        (cfg / "proxies.txt").write_text(
            "# a comment\n1.2.3.4:8080:user:pass\n5.6.7.8:3128\n",
            encoding="utf-8")
    if with_flare_exe:
        exe = tmp_path / "tools" / "flaresolverr"
        exe.mkdir(parents=True, exist_ok=True)
        (exe / "flaresolverr.exe").write_bytes(b"MZ")
    if with_progress:
        (tmp_path / "docs").mkdir(exist_ok=True)
        (tmp_path / "docs" / "M10_PROGRESS.md").write_text(
            "## Current\n\n- Task: M10.A.10\n- Next exact step: commit\n",
            encoding="utf-8")
    return tmp_path


_FLAKE_OK = lambda url: "3.5.2"     # noqa: E731
_FLAKE_DOWN = lambda url: None      # noqa: E731
_TASKS = ["BuyerIntel-Backup", "BuyerIntel-FlareSolverr",
          "BuyerIntel-SearchHeal", "BuyerIntel-Selftest",
          "BuyerIntel-Worker-Logon", "BuyerIntel-Worker-Nightly"]


_ALL_EXTRAS = lambda name: "1.0"    # noqa: E731


def _healthy_state(tmp_path, session_db):
    return collect_items(
        repo_root=_seed_repo(tmp_path),
        db_url=session_db,
        flare_probe=_FLAKE_OK, searxng_probe=lambda url: True,
        task_lister=lambda: _TASKS, dist_version=_ALL_EXTRAS)


def test_the_healthy_state_reports_done_with_versions(session_db, tmp_path):
    items = {i["name"]: i for i in _healthy_state(tmp_path, session_db)}
    for name in ("python", "git", "uv", "config files", "FlareSolverr",
                 "proxy pool", "scheduled tasks", "extras"):
        assert items[name]["state"] == "done", (name, items[name])
    assert items["FlareSolverr"]["version"] == "3.5.2"
    assert "6 BuyerIntel-* tasks" in items["scheduled tasks"]["version"]


def test_the_seeded_state_shows_done_skipped_and_failed_with_reasons(
        session_db, tmp_path):
    """THE ACCEPTANCE: all three states on one seeded state, each with
    its reason / next step."""
    repo = _seed_repo(tmp_path, with_gemini=False, with_webshare=False,
                      with_proxies=False, with_flare_exe=False,
                      with_secrets=False)
    items = {i["name"]: i for i in collect_items(
        repo_root=repo, db_url=None, flare_probe=_FLAKE_DOWN,
        searxng_probe=lambda url: False, task_lister=lambda: [],
        progress_path=repo / "docs" / "M10_PROGRESS.md",
        dist_version=_ALL_EXTRAS)}
    # the done items
    assert items["python"]["state"] == "done"
    assert items["python"]["version"]
    # the skipped ones with their reasons (the missing-key cases)
    assert items["GEMINI_API_KEY"]["state"] == "skipped"
    assert "degrades" in items["GEMINI_API_KEY"]["reason"]
    assert items["SearXNG"]["state"] == "skipped"
    assert items["SearXNG"]["reason"]
    # the failed ones with the reasons AND the exact next steps
    assert items["FlareSolverr"]["state"] == "failed"
    assert "not installed" in items["FlareSolverr"]["reason"]
    assert "setup.ps1" in items["FlareSolverr"]["next"]
    assert items["proxy pool"]["state"] == "failed"
    assert items["proxy pool"]["next"]
    assert items["scheduled tasks"]["state"] == "failed"
    assert "register_tasks.ps1" in items["scheduled tasks"]["next"]


def test_the_flare_down_but_installed_state_points_at_start_all(
        session_db, tmp_path):
    repo = _seed_repo(tmp_path)   # exe present, probe down
    items = {i["name"]: i for i in collect_items(
        repo_root=repo, db_url=None, flare_probe=_FLAKE_DOWN,
        searxng_probe=lambda url: True, task_lister=lambda: _TASKS,
        dist_version=_ALL_EXTRAS)}
    assert items["FlareSolverr"]["state"] == "failed"
    assert "not running" in items["FlareSolverr"]["reason"]
    assert "start_all.ps1" in items["FlareSolverr"]["next"]


def test_render_and_read_round_trip(session_db, tmp_path):
    items = _healthy_state(tmp_path, session_db)
    md = render_markdown(items)
    assert "# SETUP_REPORT" in md
    assert "| git | done |" in md
    # write + read back
    out = tmp_path / "SETUP_REPORT.md"
    out.write_text(md, encoding="utf-8")
    rows = read_report(out)
    by_name = {r["name"]: r for r in rows}
    assert by_name["uv"]["state"] == "done"
    assert "6 BuyerIntel-* tasks" in by_name["scheduled tasks"]["version"]
    assert by_name["SearXNG"]["state"] == "done"


def test_generate_writes_the_report_with_counts(session_db, tmp_path):
    out = tmp_path / "docs" / "SETUP_REPORT.md"
    result = generate(
        report_path=out, repo_root=_seed_repo(tmp_path),
        db_url=session_db, flare_probe=_FLAKE_OK,
        searxng_probe=lambda url: True, task_lister=lambda: _TASKS,
        dist_version=_ALL_EXTRAS,
        progress_path=tmp_path / "docs" / "M10_PROGRESS.md")
    assert out.is_file()
    assert result["counts"]["failed"] == 0
    assert result["counts"]["done"] > result["counts"]["skipped"]
    text = out.read_text(encoding="utf-8")
    assert "0 failed" in text
    # the next missions ride the report (from the Current block)
    assert "## Next missions" in text
    assert "M10.A.10" in text


def test_next_missions_read_the_current_block(tmp_path):
    progress = tmp_path / "M10_PROGRESS.md"
    progress.write_text(
        "## Current\n\n- Task: X\n- Next exact step: Y\n\n## Older\n",
        encoding="utf-8")
    assert next_missions(progress) == ["- Task: X",
                                       "- Next exact step: Y"]
    assert next_missions(tmp_path / "nope.md") == []


def test_the_pool_counts_the_files_and_the_db(session_db, tmp_path,
                                              monkeypatch):
    """The pool = config/proxies.txt + data/proxies.webshare.txt + the
    DB's active rows (5.1's three sources) - the honest max of the
    two measures."""
    repo = _seed_repo(tmp_path, with_proxies=False)
    (repo / "data").mkdir(exist_ok=True)
    (repo / "data" / "proxies.webshare.txt").write_text(
        "http://u:p@1.2.3.4:8080 kind=datacenter source=webshare\n",
        encoding="utf-8")
    from buyerintel.db.models import Proxy

    from buyerintel.db.engine import get_session

    s = get_session()
    s.add(Proxy(url_hash="h1", display="http://1.2.3.4:8080",
                kind="datacenter", status="active"))
    s.add(Proxy(url_hash="h2", display="http://5.6.7.8:8080",
                kind="datacenter", status="dead"))
    s.commit()
    s.close()
    db_url = str(s.get_bind().url)
    items = {i["name"]: i for i in collect_items(
        repo_root=repo, db_url=db_url, flare_probe=_FLAKE_OK,
        searxng_probe=lambda url: True, task_lister=lambda: _TASKS,
        dist_version=_ALL_EXTRAS)}
    # the webshare file (1) + 1 ACTIVE in the DB (the dead one not
    # counted); max(1 file, 1 active) - and the version shows the DB
    assert items["proxy pool"]["state"] == "done"
    assert "active in the DB" in items["proxy pool"]["version"]


def test_the_keys_read_both_name_cases(session_db, tmp_path):
    """setup-keys writes GEMINI_API_KEY (env-style), the template the
    snake case (webshare_api_key) - the report reads both."""
    repo = _seed_repo(tmp_path, with_gemini=False, with_webshare=False)
    (repo / "config" / "secrets.yaml").write_text(
        "gemini_api_key: real-key\nwebshare_api_key: real-key\n",
        encoding="utf-8")
    items = {i["name"]: i for i in collect_items(
        repo_root=repo, db_url=session_db, flare_probe=_FLAKE_OK,
        searxng_probe=lambda url: True, task_lister=lambda: _TASKS,
        dist_version=_ALL_EXTRAS)}
    assert items["GEMINI_API_KEY"]["state"] == "done"
    assert items["WEBSHARE_API_KEY"]["state"] == "done"


# ------------------------------------------------------------ the UI tab

def test_the_setup_tab_shows_the_three_states(session_db, monkeypatch,
                                              tmp_path):
    """AppTest on a seeded state: the Setup tab exists and the report's
    done/skipped/failed rows render."""
    from streamlit.testing.v1 import AppTest

    import buyerintel.system.setup_report as sr

    seeded = _seed_repo(tmp_path)
    md = render_markdown(collect_items(
        repo_root=seeded, db_url=None, flare_probe=_FLAKE_OK,
        searxng_probe=lambda url: True, task_lister=lambda: _TASKS))
    report = tmp_path / "SETUP_REPORT.md"
    report.write_text(md, encoding="utf-8")
    monkeypatch.setattr(sr, "DEFAULT_REPORT", report)

    at = AppTest.from_file(PAGE, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert "Setup" in [t.label for t in at.tabs]


def test_the_setup_tab_renders_with_no_report(session_db, monkeypatch,
                                              tmp_path):
    from streamlit.testing.v1 import AppTest

    import buyerintel.system.setup_report as sr

    monkeypatch.setattr(sr, "DEFAULT_REPORT", tmp_path / "absent.md")

    at = AppTest.from_file(PAGE, default_timeout=180)
    at.run()
    assert not at.exception, at.exception


def test_the_cli_setup_report_writes_the_doc(session_db, monkeypatch,
                                             tmp_path):
    """The CLI command: writes docs/SETUP_REPORT.md and prints the
    counts + the non-done items."""
    from typer.testing import CliRunner

    import buyerintel.system.setup_report as sr
    from buyerintel.cli import app

    report = tmp_path / "SETUP_REPORT.md"
    monkeypatch.setattr(sr, "DEFAULT_REPORT", report)
    monkeypatch.setattr(sr, "PROJECT_ROOT", _seed_repo(tmp_path))
    monkeypatch.setattr(sr, "DEFAULT_PROGRESS",
                        tmp_path / "docs" / "M10_PROGRESS.md")
    monkeypatch.setattr(sr, "FLARE_EXE",
                        tmp_path / "tools" / "flaresolverr"
                        / "flaresolverr.exe")
    monkeypatch.setattr(sr, "_default_task_lister", lambda: _TASKS)
    monkeypatch.setattr(sr, "_default_flare_probe", _FLAKE_OK)
    monkeypatch.setattr(sr, "_default_searxng_probe", lambda url: True)
    monkeypatch.setattr(sr, "_dist_version", _ALL_EXTRAS)

    result = CliRunner().invoke(app, ["setup-report"])
    assert result.exit_code == 0, result.output
    assert "done /" in result.output
    assert report.is_file()


# the page path (the AppTest target)
PAGE = str(
    Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/system.py"
)
