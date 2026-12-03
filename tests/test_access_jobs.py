"""M10.9.3 (05_M10 section 13.2, tests BEFORE the code): the remaining
job types and the scheduler tasks.

- `ACCESS_SELFTEST` (payload {engines: bool} - a missing key is a
  ValueError per 04_M9 6.2's catalog rule; the result rows land in the
  job's result). The probes hit the live web AT RUNTIME in the worker -
  every test monkeypatches `_default_probes` (A7).
- `ACCESS_PRUNE` (deletes the access_attempt rows older than 30 days
  and the expired session_state rows).
- The gate mapping: MAPS_* -> the Discover gate; the system jobs
  (ACCESS_*/PROXY_*) in NO gate (13.2) - they show on the System page.
- The scheduler tasks: `access_prune` daily and `engine_selftest`
  weekly (enqueues ACCESS_SELFTEST with engines=true) - only enqueue
  (04_M9 6.4), dedupe keys.

MAPS_PLAN/MAPS_SEARCH handlers are M10.8.5's (the Maps machinery does
not exist yet) - not invented here (DECISIONS M10.9.3).
"""
from __future__ import annotations

import sys
from datetime import timedelta

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import AccessAttempt, SessionState, WorkItem
from buyerintel.timeutil import utcnow

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _fake_probes():
    def probe(rung: int):
        return {1: (True, "200, 1256 bytes"),
                2: (True, "200 (impersonate)"),
                3: (True, "browser page fetched"),
                4: (False, "unavailable: botasaurus not installed"),
                5: (False, "flaresolverr_down: not running"),
                6: (True, "solvers available: nopecha")}[rung]
    return probe


# -------------------------------------------------------- ACCESS_SELFTEST

def test_access_selftest_job_stores_the_rows(session, monkeypatch):
    import buyerintel.access.selftest as st
    from buyerintel.pipeline.jobs.access import access_selftest_job
    from buyerintel.pipeline.queue import enqueue

    monkeypatch.setattr(st, "_default_probes", _fake_probes)
    enqueue(session, "ACCESS_SELFTEST", payload={"engines": True})
    item = session.query(WorkItem).filter_by(
        job_type="ACCESS_SELFTEST").one()
    outcome = access_selftest_job(session, item)
    assert outcome.status == "done"
    assert outcome.result["engines"] is True
    names = [r["component"] for r in outcome.result["rows"]]
    assert "rung 1" in names and "proxies" in names
    assert any(n.startswith("engine ") for n in names)   # engines=true


def test_access_selftest_job_requires_the_payload_key(session):
    """04_M9 6.2: a missing payload key raises ValueError - the job
    goes to dead with a clear error (the worker's path)."""
    from buyerintel.pipeline.jobs.access import access_selftest_job
    from buyerintel.pipeline.queue import enqueue

    enqueue(session, "ACCESS_SELFTEST", payload={})
    item = session.query(WorkItem).filter_by(
        job_type="ACCESS_SELFTEST").one()
    with pytest.raises(ValueError):
        access_selftest_job(session, item)


# ---------------------------------------------------------- ACCESS_PRUNE

def test_prune_sessions_deletes_only_expired(session):
    from buyerintel.access.sessions import prune_sessions

    now = utcnow().replace(tzinfo=None)
    session.add(SessionState(host="live.example", cookies={"a": "b"},
                             expires_at=now + timedelta(hours=1)))
    session.add(SessionState(host="dead.example", cookies={"c": "d"},
                             expires_at=now - timedelta(minutes=5)))
    session.add(SessionState(host="noexp.example", cookies={"e": "f"},
                             expires_at=None))
    session.commit()

    deleted = prune_sessions(session)
    assert deleted == 1
    hosts = [r.host for r in session.query(SessionState).all()]
    assert "dead.example" not in hosts
    assert "live.example" in hosts and "noexp.example" in hosts


def test_access_prune_job_counts(session):
    from buyerintel.pipeline.jobs.access import access_prune_job
    from buyerintel.pipeline.queue import enqueue

    now = utcnow().replace(tzinfo=None)
    session.add(AccessAttempt(host="old.example", rung=1, outcome="ok",
                              ts=now - timedelta(days=31)))
    session.add(AccessAttempt(host="new.example", rung=1, outcome="ok",
                              ts=now - timedelta(days=2)))
    session.add(SessionState(host="dead.example", cookies={},
                             expires_at=now - timedelta(minutes=1)))
    session.commit()

    enqueue(session, "ACCESS_PRUNE", payload={})
    item = session.query(WorkItem).filter_by(
        job_type="ACCESS_PRUNE").one()
    outcome = access_prune_job(session, item)
    assert outcome.status == "done"
    assert outcome.result["attempts_deleted"] == 1
    assert outcome.result["sessions_deleted"] == 1
    # idempotent: a second run deletes nothing
    outcome2 = access_prune_job(session, item)
    assert outcome2.result["attempts_deleted"] == 0
    assert outcome2.result["sessions_deleted"] == 0


# ---------------------------------------------------------- the gate map

def test_gates_map_maps_to_discover_and_system_jobs_to_none(clear_cache):
    assert "MAPS_PLAN" in queries.GATES["Discover"]
    assert "MAPS_SEARCH" in queries.GATES["Discover"]
    all_mapped = {t for types in queries.GATES.values() for t in types}
    for system in ("ACCESS_SELFTEST", "ACCESS_PRUNE", "PROXY_HEALTH",
                   "PROXY_REFRESH", "PROXY_SYNC_WEBSHARE"):
        assert system not in all_mapped   # system jobs: no gate card


def test_gate_counts_show_maps_under_discover(session_db, clear_cache):
    from buyerintel.db.engine import get_session
    from buyerintel.pipeline.queue import enqueue

    s = get_session()
    enqueue(s, "MAPS_PLAN", payload={"country": "EG"})
    s.commit()
    s.close()

    counts = queries.gate_counts()
    assert counts["Discover"]["queued"] >= 1


# ------------------------------------------------------- the sched tasks

def test_access_prune_task_enqueues_once(session):
    from buyerintel.sched.tasks import TASKS

    assert "access_prune" in TASKS
    message = TASKS["access_prune"](session)
    assert "enqueued=1" in message
    items = session.scalars(select(WorkItem).where(
        WorkItem.job_type == "ACCESS_PRUNE")).all()
    assert len(items) == 1
    assert items[0].dedupe_key == "ACCESS_PRUNE"
    # a second run: skipped (the dedupe key)
    message2 = TASKS["access_prune"](session)
    assert "skipped" in message2


def test_engine_selftest_task_enqueues_engines_true(session):
    from buyerintel.sched.tasks import TASKS

    assert "engine_selftest" in TASKS
    message = TASKS["engine_selftest"](session)
    assert "enqueued=1" in message
    item = session.query(WorkItem).filter_by(
        job_type="ACCESS_SELFTEST").one()
    assert item.payload == {"engines": True}
    assert item.dedupe_key == "ACCESS_SELFTEST"


def test_schedules_yaml_declares_the_two_tasks():
    """13.2: access_prune daily, engine_selftest weekly - the YAML's
    crons and the TASKS registry agree."""
    from buyerintel.config import load_yaml
    from buyerintel.sched.tasks import TASKS

    jobs = (load_yaml("schedules.yaml") or {}).get("jobs") or []
    by_id = {j["id"]: j for j in jobs}
    assert by_id["access_prune"]["task"] == "access_prune"
    assert by_id["access_prune"]["enabled"] is True
    # daily: the cron's day-of-month field is a plain '*'
    assert by_id["access_prune"]["cron"].split()[2] == "*"
    assert by_id["engine_selftest"]["task"] == "engine_selftest"
    assert by_id["engine_selftest"]["enabled"] is True
    # weekly: the day-of-week field is restricted (not '*')
    assert by_id["engine_selftest"]["cron"].split()[4] != "*"
    for job_id in ("access_prune", "engine_selftest"):
        assert by_id[job_id]["task"] in TASKS
