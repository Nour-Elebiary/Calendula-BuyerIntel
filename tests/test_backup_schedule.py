"""The nightly backup job (04_M9 s10.4 page 9, task M9.7.2 - tests
BEFORE implementation): the `backup` job in config/schedules.yaml (UTC
cron, nightly), its task registered in sched/tasks.py, and run_job
executing it (a backup file written, a JobRun recorded; failures are
recorded, never raised).
"""

from __future__ import annotations

import sys
from datetime import UTC

import yaml
from apscheduler.triggers.cron import CronTrigger

from buyerintel.sched.tasks import TASKS

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _load_yaml() -> dict:
    return yaml.safe_load(
        __import__("pathlib").Path("config/schedules.yaml").read_text(encoding="utf-8")
    )


def test_schedules_yaml_has_a_nightly_backup_job():
    specs = [j for j in (_load_yaml().get("jobs") or []) if j.get("id") == "backup"]
    assert len(specs) == 1
    spec = specs[0]
    assert spec["task"] == "backup"
    assert spec["enabled"] is True
    # nightly: the cron fires exactly once per day (24h between fires)
    trigger = CronTrigger.from_crontab(spec["cron"], timezone=UTC)
    f1 = trigger.get_next_fire_time(None, __import__("datetime").datetime.now(UTC))
    f2 = trigger.get_next_fire_time(f1, f1)
    assert f1 is not None and f2 is not None
    assert (f2 - f1).total_seconds() == 24 * 3600


def test_backup_task_is_registered():
    assert "backup" in TASKS


def test_run_backup_job_writes_a_backup(session_db, tmp_path, monkeypatch):
    import buyerintel.config as config
    from buyerintel.db.engine import get_engine, get_session, init_db
    from buyerintel.sched.runner import run_job

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    init_db(get_engine(config.load_settings().db_url))
    session = get_session(config.load_settings().db_url)
    session.info["audit_source"] = "test"
    job = __import__("buyerintel.db.models", fromlist=["Job"]).Job(
        job_id="backup", params={"_task": "backup"}
    )
    try:
        run = run_job(session, job)
        session.commit()
        assert run.status == "ok", run.error
    finally:
        session.close()
    backups = list((tmp_path / "backups").glob("*.db"))
    assert len(backups) == 1  # the backup file written


def test_backup_task_failure_is_recorded(session_db, tmp_path, monkeypatch):
    import buyerintel.config as config
    from buyerintel.sched.runner import run_job

    def _boom(db_url, **kwargs):
        raise RuntimeError("disk full")

    import buyerintel.db.engine as db_engine

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db_engine, "backup_database", _boom)
    init_db = db_engine.init_db
    init_db(db_engine.get_engine(config.load_settings().db_url))
    session = db_engine.get_session(config.load_settings().db_url)
    session.info["audit_source"] = "test"
    job = __import__("buyerintel.db.models", fromlist=["Job"]).Job(
        job_id="backup", params={"_task": "backup"}
    )
    try:
        run = run_job(session, job)  # never raises
        session.commit()
        assert run.status == "error"
        assert "disk full" in run.error
    finally:
        session.close()


def test_seed_jobs_seeds_the_backup_job(session):
    from sqlalchemy import select

    from buyerintel.db.models import Job
    from buyerintel.sched.runner import seed_jobs

    result = seed_jobs(session)
    assert result["total"] >= 10  # the 9 + backup
    row = session.scalar(select(Job).where(Job.job_id == "backup"))
    assert row is not None
    assert row.params["_task"] == "backup"
    assert row.cron  # a cron from the yaml
