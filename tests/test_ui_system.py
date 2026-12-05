"""The System page (04_M9 s10.4 page 9, task M9.6.9 - tests BEFORE
implementation): the Queue (filterable work_item explorer with retry
and cancel), Scheduler (jobs, cron in UTC and the next run in Cairo
time, enable or disable), Engines (self-tests), Canary (a placeholder
- the canary lands in M9.7.1), Audit (read-only with filters),
Backups ('Back up now', keep the newest 14), Logs (the last 200 lines)
and Database (the alembic revision + table row counts).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path as _Path

import pytest
from sqlalchemy import select

import buyerintel.sources.canary as canary
import buyerintel.ui.queries as queries
from buyerintel.db.models import AuditLog, Company, Job, JobRun, WorkItem

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/system.py"
)


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _run_app():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=120)
    at.run()
    return at


def _text(at) -> str:
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.value for t in at.text]
    parts += [h.value for h in at.subheader]
    parts += [str(e.value) for e in at.error]
    parts += [str(s.value) for s in at.success]
    parts += [str(w.value) for w in at.warning]
    parts += [str(i.value) for i in at.info]
    return "\n".join(parts)


def _df_texts(at) -> str:
    parts = []
    for el in at.dataframe:
        if el.value is not None:
            parts.append(" ".join(str(v) for v in el.value.to_numpy().ravel()))
            parts.append(" ".join(str(c) for c in el.value.columns))
    return "\n".join(parts)


# button order on the page (AppTest buttons expose no label):
# [0] Retry | [1] Cancel | [2] Pause | [3] Resume | [4] Self-test
# | [5] Run canary | [6] Back up now


def _seed():
    """One dead work item, one scheduler job with a run, one audit row,
    one company (for the Database tab's row counts)."""
    s = _db()
    s.add(
        WorkItem(
            job_type="ENRICH_LIGHT", entity_type="company", entity_id=1, status="dead", error="boom"
        )
    )
    s.add(WorkItem(job_type="SEARCH_RUN", status="queued"))
    s.add(
        Job(
            job_id="pipeline-sweep",
            cron="0 3 * * *",
            enabled=True,
            params={"_task": "pipeline_sweep"},
        )
    )
    s.add(JobRun(job_id="pipeline-sweep", status="done", started_at=datetime.now(UTC)))
    s.add(
        AuditLog(
            table_name="company",
            row_id="1",
            field="tier",
            old_value="3",
            new_value="1",
            source="ui",
        )
    )
    s.add(
        AuditLog(
            table_name="source",
            row_id="2",
            field="status",
            old_value=None,
            new_value="paused",
            source="worker",
        )
    )
    s.add(Company(canonical_name="counted company"))
    s.commit()
    s.close()


# ---------------------------------------------------------------- the page


def test_smoke(session_db, clear_cache):
    _seed()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "System" in _text(at)
    # the 8 spec tabs + Access (M10.9.2) + Setup (M10.A.10) + Maintenance (M10.A.12)
    assert len(at.tabs) == 11
    assert len(at.button) == 13  # +3: Access; +1: Setup; +2: Maintenance
    text = _text(at) + "\n" + _df_texts(at)
    assert "ENRICH_LIGHT" in text  # the Queue explorer
    assert "pipeline-sweep" in text  # the Scheduler
    assert "bing" in text  # the Engines tab
    assert "canary" in text.lower()  # the Canary placeholder
    assert "company" in text and "tier" in text  # the Audit log
    assert "Back up" in _text(at) or len(at.button) >= 6
    assert "alembic" in text.lower() or "revision" in text.lower()


# ------------------------------------------------------------------ Queue


def test_work_items_table_filters(session_db, clear_cache):
    _seed()
    rows = queries.work_items_table()["rows"]
    assert len(rows) == 2
    rows = queries.work_items_table({"status": "dead"})["rows"]
    assert [r["job_type"] for r in rows] == ["ENRICH_LIGHT"]
    rows = queries.work_items_table({"job_type": "SEARCH_RUN"})["rows"]
    assert [r["status"] for r in rows] == ["queued"]


def test_queue_tab_renders_the_explorer(session_db, clear_cache):
    _seed()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "ENRICH_LIGHT" in cells and "dead" in cells
    assert "boom" in cells  # the error column


# -------------------------------------------------------------- Scheduler


def test_scheduler_jobs_with_next_run(session_db, clear_cache):
    _seed()
    jobs = queries.scheduler_jobs()
    assert len(jobs) == 1
    j = jobs[0]
    assert j["job_id"] == "pipeline-sweep"
    assert j["cron"] == "0 3 * * *"
    assert j["enabled"] is True
    assert j["next_run_utc"] is not None  # computed from the cron
    assert j["next_run_cairo"].endswith("+02:00") or ":" in j["next_run_cairo"]
    assert j["last_status"] == "done"


def test_pause_and_resume_actions(session_db, clear_cache):
    _seed()
    import buyerintel.ui.actions as actions

    assert actions.pause_job("pipeline-sweep") is True
    s = _db()
    enabled = s.scalar(select(Job.enabled).where(Job.job_id == "pipeline-sweep"))
    s.close()
    assert enabled is False
    assert actions.resume_job("pipeline-sweep") is True
    s = _db()
    enabled = s.scalar(select(Job.enabled).where(Job.job_id == "pipeline-sweep"))
    s.close()
    assert enabled is True
    assert actions.pause_job("no-such-job") is False


def test_pause_and_resume_through_the_page(session_db, clear_cache):
    _seed()

    at = _run_app()
    picker = [
        sb
        for sb in at.selectbox
        if "job" in str(sb.label).lower() and "pipeline-sweep" in str(sb.options)
    ][0]
    picker.set_value("pipeline-sweep").run()
    at.button[2].set_value(True).run()  # Pause
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    enabled = s.scalar(select(Job.enabled).where(Job.job_id == "pipeline-sweep"))
    s.close()
    assert enabled is False
    at.button[3].set_value(True).run()  # Resume
    s = _db()
    enabled = s.scalar(select(Job.enabled).where(Job.job_id == "pipeline-sweep"))
    s.close()
    assert enabled is True


# ---------------------------------------------------------------- Engines


def test_selftest_button_spawns_the_command(session_db, clear_cache, monkeypatch):
    import buyerintel.ui.actions as actions

    calls = []

    class _FakeProc:
        pid = 4242

    monkeypatch.setattr(actions, "_spawn", lambda args: calls.append(args) or _FakeProc())
    _seed()
    at = _run_app()
    at.button[4].set_value(True).run()  # Self-test
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert calls == [["search-selftest"]]


# ------------------------------------------------------------------ Audit


def test_audit_log_filters(session_db, clear_cache):
    _seed()
    rows = queries.audit_log_table()["rows"]
    assert len(rows) == 2
    rows = queries.audit_log_table({"table_name": "source"})["rows"]
    assert [r["field"] for r in rows] == ["status"]
    rows = queries.audit_log_table({"source": "ui"})["rows"]
    assert [r["field"] for r in rows] == ["tier"]
    # read-only: the query layer offers no mutators
    assert not hasattr(queries, "delete_audit") and not hasattr(queries, "clear_audit")


# ---------------------------------------------------------------- Backups


def test_backup_now_action_keeps_newest_14(session_db, clear_cache, tmp_path):
    import buyerintel.ui.actions as actions

    backups = tmp_path / "backups"  # NOT tmp_path itself: the session_db
    backups.mkdir()  # fixture's sqlite file lives there
    # 14 stale fake backups with old mtimes
    old = datetime.now(UTC) - timedelta(days=30)
    for i in range(14):
        f = backups / f"2025010{i // 10}{i % 10}-0000.db"
        f.write_bytes(b"old")
        import os

        os.utime(f, (old.timestamp(), old.timestamp()))
    target = actions.backup_now(backups_dir=backups)
    assert target is not None
    files = sorted(backups.glob("*.db"))
    assert len(files) == 14  # the newest 14 kept
    assert str(target) in [str(f) for f in files]
    assert files[-1] == backups / _Path(target).name  # the new one is newest


# ------------------------------------------------------------------- Logs


def test_logs_tab_shows_the_last_200_lines(session_db, clear_cache, tmp_path, monkeypatch):
    import buyerintel.logging_setup as logging_setup

    log = tmp_path / "buyerintel.log"
    log.write_text("".join(f"line {i}\n" for i in range(1, 251)), encoding="utf-8")
    monkeypatch.setattr(logging_setup, "LOG_FILE", log)
    lines = queries.log_tail()
    assert len(lines) == 200
    assert lines[0] == "line 51"
    assert lines[-1] == "line 250"


# --------------------------------------------------------------- Database


def test_database_info_revision_and_counts(session_db, clear_cache):
    _seed()
    info = queries.database_info()
    assert info["revision"] is not None and info["revision"] != ""
    tables = {name: n for name, n in info["tables"]}
    assert tables.get("company") == 1
    assert tables.get("work_item") == 2


# ------------------------------------------------------------- Canary tab


def test_canary_tab_lists_failures(session_db, clear_cache, tmp_path, monkeypatch):
    """M9.7.1: the Canary tab lists the canary's failures from
    data/canary.json (ok=False recipes), with text labels."""
    import buyerintel.config as config

    report = {
        "ran_at": "2026-11-29 20:00",
        "checked": 2,
        "passed": 1,
        "results": [
            {
                "recipe": "example_com",
                "host": "example.com",
                "fixture": "f.html",
                "ok": True,
                "rows": 5,
                "winner": "L1",
                "error_class": None,
                "notes": [],
            },
            {
                "recipe": "gone_com",
                "host": "gone.example",
                "fixture": "nope.html",
                "ok": False,
                "rows": 0,
                "winner": None,
                "error_class": "no_list",
                "notes": ["fixture missing: nope.html"],
            },
        ],
        "online": [],
        "skipped": [],
    }
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    canary.save_report(report)
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "gone_com" in text  # the failing recipe
    assert "FAIL" in text  # the text label
    assert "example_com" in text  # the passing one
    assert "2026-11-29 20:00" in text  # the last ran_at


def test_canary_tab_honest_when_nothing_ran(session_db, clear_cache, tmp_path, monkeypatch):
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "No canary" in _text(at)


def test_canary_tab_run_button_spawns_offline(session_db, clear_cache, monkeypatch):
    import buyerintel.ui.actions as actions

    _seed()
    calls = []

    class _FakeProc:
        pid = 7777

    monkeypatch.setattr(actions, "_spawn", lambda args: calls.append(args) or _FakeProc())
    at = _run_app()
    # +1: 'Run canary'; +3: the Access tab (M10.9.2); +1: Setup (M10.A.10)
    # +3: the Access tab (M10.9.2); +1: Setup's Re-generate (M10.A.10); +2: Maintenance's (M10.A.12)
    assert len(at.button) == 13
    at.button[5].set_value(True).run()  # Run canary
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert calls == [["canary", "--offline"]]
