"""The M9 scheduler: enqueue-only tasks (04_M9 s6.4, task M9.4.5).

- pipeline_sweep enqueues ENRICH_LIGHT / SCORE / PEOPLE for companies
  with PENDING company_stage rows (none for done/skipped ones), capped
  at 500 per run; PEOPLE only for tiers 1-2 (s6.3).
- expo_refresh_enqueue enqueues one EXPO_REFRESH per expo whose s7.6
  check window (7/30/90 days from next_start/status) has elapsed.
- source_refresh enqueues MINE_SOURCE for ACTIVE sources whose
  next_check_at <= now.
- run_job: exponential backoff between attempts and a final rollback
  after a failed last attempt (bug B6) - dirty state is discarded, the
  error record survives.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select

from buyerintel.db.models import (
    Company,
    CompanyStage,
    Expo,
    Source,
    WorkItem,
)
from buyerintel.sched import runner
from buyerintel.sched.tasks import TASKS
from buyerintel.timeutil import utcnow


def _stages(session, company, **statuses):
    for stage in ("light", "score", "deep", "people", "paid"):
        session.add(
            CompanyStage(company_id=company.id, stage=stage, status=statuses.get(stage, "pending"))
        )
    session.flush()


def _items(session):
    return session.scalars(select(WorkItem)).all()


# ------------------------------------------------------------ pipeline_sweep


def test_pipeline_sweep_enqueues_pending_stages_only(session):
    light = Company(canonical_name="Light Co")
    score = Company(canonical_name="Scored Co")
    people_t2 = Company(canonical_name="People Two Co", tier=2)
    people_t1 = Company(canonical_name="People One Co", tier=1)
    done = Company(canonical_name="Done Co", tier=2)
    skipped = Company(canonical_name="Skipped Co", tier=2)
    session.add_all([light, score, people_t2, people_t1, done, skipped])
    session.flush()
    _stages(session, light)  # all pending
    _stages(session, score, light="done")  # score pending
    _stages(session, people_t2, light="done", score="done")  # people pending
    _stages(session, people_t1, light="done", score="done")  # people pending
    _stages(session, done, light="done", score="done", deep="done", people="done", paid="done")
    _stages(session, skipped, light="done", score="done", people="skipped")
    session.commit()

    summary = TASKS["pipeline_sweep"](session)
    session.commit()

    items = {(i.job_type, i.entity_id): i for i in _items(session)}
    assert ("ENRICH_LIGHT", light.id) in items
    assert items[("ENRICH_LIGHT", light.id)].priority == 50
    assert ("SCORE", light.id) in items  # its score stage is pending too
    assert ("SCORE", score.id) in items
    assert items[("SCORE", score.id)].priority == 70
    assert ("PEOPLE", people_t2.id) in items
    assert items[("PEOPLE", people_t2.id)].payload == {"deep": False}
    assert ("PEOPLE", people_t1.id) in items
    assert items[("PEOPLE", people_t1.id)].payload == {"deep": True}
    assert items[("PEOPLE", people_t1.id)].priority == 65  # 45 + 20 tier-1
    # done / skipped companies: nothing enqueued
    assert all(i.entity_id not in (done.id, skipped.id) for i in items.values())
    assert "enqueued=5" in summary


def test_pipeline_sweep_is_idempotent_while_jobs_are_active(session):
    company = Company(canonical_name="Light Co")
    session.add(company)
    session.flush()
    _stages(session, company)
    session.commit()

    TASKS["pipeline_sweep"](session)
    TASKS["pipeline_sweep"](session)
    session.commit()

    lights = [i for i in _items(session) if i.job_type == "ENRICH_LIGHT"]
    assert len(lights) == 1  # the dedupe key blocks the second sweep


def test_pipeline_sweep_caps_at_500(session):
    for i in range(505):
        company = Company(canonical_name=f"Cap Co {i}")
        session.add(company)
    session.flush()
    for company in session.scalars(select(Company)).all():
        _stages(session, company)
    session.commit()

    summary = TASKS["pipeline_sweep"](session)
    session.commit()

    # the cap is on COMPANIES per run: 500 processed, each with light+score
    # pending -> 1000 enqueued jobs, 500 of them ENRICH_LIGHT; the other
    # 5 companies are left for the next run
    assert "cap=500" in summary
    lights = [i for i in _items(session) if i.job_type == "ENRICH_LIGHT"]
    scores = [i for i in _items(session) if i.job_type == "SCORE"]
    assert len(lights) == 500
    assert len(scores) == 500


# ------------------------------------------------------ expo_refresh_enqueue


def test_expo_refresh_enqueue_uses_the_s76_window(session):
    soon = Expo(
        name="Soon Expo",
        website="https://soon.example",
        next_start=date.today() + timedelta(days=10),
        last_checked_at=utcnow() - timedelta(days=8),
    )
    later = Expo(
        name="Later Expo",
        website="https://later.example",
        next_start=date.today() + timedelta(days=400),
        last_checked_at=utcnow() - timedelta(days=8),
    )
    past = Expo(
        name="Past Expo",
        website="https://past.example",
        next_start=date.today() - timedelta(days=30),
        last_checked_at=utcnow() - timedelta(days=100),
    )
    never = Expo(name="Never Expo", website="https://never.example")
    session.add_all([soon, later, past, never])
    session.commit()

    summary = TASKS["expo_refresh_enqueue"](session)
    session.commit()

    items = {i.entity_id: i for i in _items(session) if i.job_type == "EXPO_REFRESH"}
    # soon: 7-day window, checked 8 days ago -> due; later: 30-day window,
    # checked 8 days ago -> NOT due; past: 90-day window, checked 100 days
    # ago -> due; never checked -> due. (Migration 0005 also seeds one expo
    # per config/expo_maps stem - never checked, hence due as well.)
    assert soon.id in items and past.id in items and never.id in items
    assert later.id not in items
    assert "due=11" in summary


# ------------------------------------------------------------ source_refresh


def test_source_refresh_enqueues_mine_for_due_active_sources(session):
    due = Source(
        url="https://due.example/list",
        host="due.example",
        kind="directory",
        status="active",
        next_check_at=utcnow() - timedelta(hours=1),
    )
    dormant = Source(
        url="https://dormant.example/list",
        host="dormant.example",
        kind="directory",
        status="dormant",
        next_check_at=utcnow() - timedelta(hours=1),
    )
    future = Source(
        url="https://future.example/list",
        host="future.example",
        kind="directory",
        status="active",
        next_check_at=utcnow() + timedelta(days=3),
    )
    no_date = Source(
        url="https://nodate.example/list", host="nodate.example", kind="directory", status="active"
    )
    session.add_all([due, dormant, future, no_date])
    session.commit()

    TASKS["source_refresh"](session)
    session.commit()

    items = {i.entity_id: i for i in _items(session) if i.job_type == "MINE_SOURCE"}
    assert set(items) == {due.id}
    assert items[due.id].priority == 60

    TASKS["source_refresh"](session)  # idempotent while queued
    session.commit()
    assert len([i for i in _items(session) if i.job_type == "MINE_SOURCE"]) == 1


# ------------------------------------------------------- run_job (bug B6)


def test_run_job_backoff_and_final_rollback(session, monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr("buyerintel.sched.runner.time.sleep", lambda s: sleeps.append(s))

    def dirty_and_failing(session, **params):
        # dirty state that must NOT survive the failed run (bug B6)
        session.add(Company(canonical_name="Dirty Co"))
        session.flush()
        raise RuntimeError("boom")

    from buyerintel.sched.tasks import register_task

    register_task("dirty_failing", dirty_and_failing)
    try:
        from buyerintel.db.models import Job

        job = Job(
            job_id="dirty_job",
            cron="0 * * * *",
            enabled=True,
            retries=2,
            params={"_task": "dirty_failing"},
        )
        session.add(job)
        session.flush()

        run = runner.run_job(session, job)
        session.commit()
    finally:
        from buyerintel.sched.tasks import TASKS as _T

        _T.pop("dirty_failing", None)

    # exponential backoff between the three attempts (1 + 2 retries)
    assert sleeps == [2.0, 4.0]
    assert run.status == "error"
    assert "attempt 3" in run.error
    # the error record SURVIVES the final rollback; the dirty state does not
    assert session.query(type(run)).filter_by(job_id="dirty_job").count() == 1
    assert session.query(Company).filter_by(canonical_name="Dirty Co").count() == 0


def test_run_job_ok_path_unchanged(session):
    from buyerintel.sched.tasks import register_task

    register_task("ok_task", lambda session, **p: "fine")
    try:
        from buyerintel.db.models import Job

        job = Job(
            job_id="ok_job", cron="0 * * * *", enabled=True, retries=0, params={"_task": "ok_task"}
        )
        session.add(job)
        session.flush()
        run = runner.run_job(session, job)
    finally:
        from buyerintel.sched.tasks import TASKS as _T

        _T.pop("ok_task", None)
    assert run.status == "ok" and run.error is None


# --------------------------------------------------------------- the yaml


def test_schedules_yaml_only_enqueues_and_keeps_the_crons(session):
    result = runner.seed_jobs(session)  # the real config/schedules.yaml
    session.commit()

    ids = {j.job_id for j in session.query(runner.Job).all()}
    assert {"pipeline_sweep", "expo_refresh_enqueue", "source_refresh"} <= ids
    assert "enrich_queue" not in ids
    assert "expo_refresh" not in ids
    assert result["total"] == 17  # the 8 cron jobs + source_refresh + backup
    # (M9.7.2) + proxy_health + proxy_refresh (M10.2.5) +
    # proxy_sync_webshare (M10.A.4) + access_prune + engine_selftest (M10.9.3)
    # + maintenance (M10.A.12) + maps_autoplan (M10.A.9)
    # + sunat_availability (M10.9.24)
    # the deleted tasks are really gone from the registry
    assert "enrich_queue" not in TASKS
    assert "expo_refresh" not in TASKS
    assert {"pipeline_sweep", "expo_refresh_enqueue", "source_refresh"} <= set(TASKS)
