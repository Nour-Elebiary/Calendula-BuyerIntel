"""Worker and registry tests (04_M9 s6.1 + s11 task M9.1.6).

- run_worker processes the queue until empty (`--once`), every item exactly
  once; fake job types registered in `pipeline/registry.py::REGISTRY`.
- JobOutcome.next_jobs are enqueued in the same transaction as the done mark.
- Unknown job types and ValueError (missing payload key, s6.2) dead-letter;
  other exceptions retry with backoff.
- The worker writes worker_heartbeat while running and clears it on exit.
- CLI: `work --once` and `pipeline-status`.
"""
from __future__ import annotations

import threading
from datetime import timedelta

import pytest
from sqlalchemy import select
from typer.testing import CliRunner

from buyerintel.db.engine import get_engine, init_db, make_engine
from buyerintel.db.models import WorkerHeartbeat, WorkItem
from buyerintel.pipeline.queue import enqueue
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.pipeline.worker import JobOutcome, NextJob, run_worker
from buyerintel.timeutil import utcnow


@pytest.fixture()
def fake_jobs():
    """Register fake job types and remove them after the test."""
    added: list[str] = []

    def _register(job_type: str, fn) -> None:
        REGISTRY[job_type] = fn
        added.append(job_type)

    yield _register
    for job_type in added:
        REGISTRY.pop(job_type, None)


def _seed(session, job_type: str, count: int, priority: int = 50) -> None:
    for i in range(count):
        assert enqueue(session, job_type, dedupe_key=f"{job_type}:{i}",
                       priority=priority) is not None
    session.commit()


def test_work_once_until_empty_all_done_none_twice(session_factory, fake_jobs):
    """Acceptance (M9.1.6): fake job type, 20 items, run until empty -
    all done, none run twice."""
    calls: list[int] = []

    def fake_job(session, item) -> JobOutcome:
        calls.append(item.id)
        return JobOutcome(result={"n": item.id})

    fake_jobs("FAKE_JOB", fake_job)
    _seed(session_factory(), "FAKE_JOB", 20)

    stats = run_worker(session_factory, worker_id="w-accept", once=True)

    assert stats["processed"] == 20 and stats["done"] == 20
    assert stats["retried"] == 0 and stats["dead"] == 0
    assert sorted(calls) == list(range(1, 21))       # none twice
    s = session_factory()
    assert s.scalars(
        select(WorkItem.status)).all().count("done") == 20
    assert s.scalars(
        select(WorkItem.status)).all().count("queued") == 0
    s.close()


def test_next_jobs_enqueued_in_done_transaction(session_factory, fake_jobs):
    def parent_job(session, item) -> JobOutcome:
        return JobOutcome(
            result={"spawned": 1},
            next_jobs=[NextJob(job_type="FAKE_CHILD", entity_type="company",
                               entity_id=9, priority=70)],
        )

    def child_job(session, item) -> JobOutcome:
        return JobOutcome(result={"child": True})

    fake_jobs("FAKE_PARENT", parent_job)
    fake_jobs("FAKE_CHILD", child_job)
    _seed(session_factory(), "FAKE_PARENT", 1)

    run_worker(session_factory, worker_id="w", once=True)

    s = session_factory()
    parent = s.query(WorkItem).filter_by(job_type="FAKE_PARENT").one()
    child = s.query(WorkItem).filter_by(job_type="FAKE_CHILD").one()
    assert parent.status == "done" and parent.result == {"spawned": 1}
    assert child.status == "done"                    # child ran in the same pass
    assert child.parent_id == parent.id
    assert child.entity_id == 9 and child.priority == 70
    s.close()


def test_unknown_job_type_dead_letters(session_factory, fake_jobs):
    _seed(session_factory(), "NO_SUCH_HANDLER", 1)
    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["dead"] == 1
    s = session_factory()
    row = s.query(WorkItem).one()
    assert row.status == "dead"
    assert "no handler" in (row.error or "")
    s.close()


def test_value_error_dead_letters_payload_contract(session_factory, fake_jobs):
    """s6.2: a missing payload key raises ValueError and the job goes dead."""
    def bad_payload(session, item) -> JobOutcome:
        payload = item.payload or {}
        return JobOutcome(result={"q": payload["query"]})   # KeyError not ValueError

    def missing_key(session, item) -> JobOutcome:
        raise ValueError("payload missing key 'query'")

    fake_jobs("FAKE_MISSING_KEY", missing_key)
    _seed(session_factory(), "FAKE_MISSING_KEY", 1)

    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["dead"] == 1
    s = session_factory()
    row = s.query(WorkItem).one()
    assert row.status == "dead"
    assert "payload missing key" in (row.error or "")
    s.close()


def test_runtime_error_retries_with_backoff(session_factory, fake_jobs):
    def broken(session, item) -> JobOutcome:
        raise RuntimeError("search engine down")

    fake_jobs("FAKE_BROKEN", broken)
    _seed(session_factory(), "FAKE_BROKEN", 1)

    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["retried"] == 1
    s = session_factory()
    row = s.query(WorkItem).one()
    assert row.status == "queued"                    # attempts 1 < max 3
    assert row.attempts == 1
    assert "search engine down" in (row.error or "")
    assert row.run_after is not None and row.run_after > utcnow()
    s.close()


def test_retry_and_dead_outcomes(session_factory, fake_jobs):
    def retrier(session, item) -> JobOutcome:
        return JobOutcome(status="retry", result={"error": "temporary"})

    def quitter(session, item) -> JobOutcome:
        return JobOutcome(status="dead", result={"error": "hopeless"})

    fake_jobs("FAKE_RETRY", retrier)
    fake_jobs("FAKE_DEAD", quitter)
    s = session_factory()
    _seed(s, "FAKE_RETRY", 1)
    _seed(s, "FAKE_DEAD", 1)

    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["retried"] == 1 and stats["dead"] == 1
    retry_row = s.query(WorkItem).filter_by(job_type="FAKE_RETRY").one()
    dead_row = s.query(WorkItem).filter_by(job_type="FAKE_DEAD").one()
    assert retry_row.status == "queued" and "temporary" in (retry_row.error or "")
    assert dead_row.status == "dead" and "hopeless" in (dead_row.error or "")
    s.close()


def test_types_filter_processes_only_matching(session_factory, fake_jobs):
    calls: list[str] = []
    fake_jobs("FAKE_A", lambda s, i: (calls.append("A"), JobOutcome())[1])
    fake_jobs("FAKE_B", lambda s, i: (calls.append("B"), JobOutcome())[1])
    s = session_factory()
    _seed(s, "FAKE_A", 3)
    _seed(s, "FAKE_B", 2)

    run_worker(session_factory, worker_id="w", once=True, types=["FAKE_A"])

    assert sorted(calls) == ["A", "A", "A"]
    s.expire_all()
    assert s.scalars(
        select(WorkItem.status)).all().count("queued") == 2
    s.close()


def test_max_jobs_cap(session_factory, fake_jobs):
    fake_jobs("FAKE_JOB", lambda s, i: JobOutcome())
    s = session_factory()
    _seed(s, "FAKE_JOB", 5)

    stats = run_worker(session_factory, worker_id="w", once=True, max_jobs=3)

    assert stats["processed"] == 3
    s.expire_all()
    assert s.scalars(
        select(WorkItem.status)).all().count("queued") == 2
    s.close()


def test_concurrency_two_threads_all_done_once(tmp_path, fake_jobs):
    calls: list[int] = []
    lock = threading.Lock()

    def fake_job(session, item) -> JobOutcome:
        with lock:
            calls.append(item.id)
        return JobOutcome()

    fake_jobs("FAKE_JOB", fake_job)
    url = f"sqlite:///{tmp_path / 'conc.db'}"
    init_db(make_engine(url))
    engine = make_engine(url)
    factory = __import__("sqlalchemy").orm.sessionmaker(bind=engine)
    with factory() as s:
        _seed(s, "FAKE_JOB", 20)

    stats = run_worker(factory, worker_id="w-conc", once=True, concurrency=2)

    assert stats["done"] == 20
    assert sorted(calls) == list(range(1, 21))       # none twice
    engine.dispose()


def test_heartbeat_written_during_run_and_cleared_on_exit(session_factory, fake_jobs):
    seen: dict = {}

    def observer(session, item) -> JobOutcome:
        row = session.get(WorkerHeartbeat, "w-beat")
        seen["during"] = (row is not None, row.started_at is not None,
                          row.last_beat_at is not None,
                          row.current_job is not None)
        return JobOutcome()

    fake_jobs("FAKE_OBSERVER", observer)
    s = session_factory()
    _seed(s, "FAKE_OBSERVER", 1)

    run_worker(session_factory, worker_id="w-beat", once=True)

    assert seen["during"] == (True, True, True, True)
    assert s.get(WorkerHeartbeat, "w-beat") is None   # cleared on clean exit
    s.close()


def test_stale_locks_recovered_at_worker_start(session_factory, fake_jobs):
    fake_jobs("FAKE_JOB", lambda s, i: JobOutcome())
    s = session_factory()
    _seed(s, "FAKE_JOB", 1)
    # a ghost from a crashed process: running with an old lock
    ghost = enqueue(s, "FAKE_JOB", dedupe_key="ghost")
    row = s.get(WorkItem, ghost)
    row.status = "running"
    row.locked_by = "ghost"
    row.locked_at = utcnow() - timedelta(minutes=40)
    s.commit()

    stats = run_worker(session_factory, worker_id="w", once=True)

    assert stats["processed"] == 2                    # ghost recovered and rerun
    assert sorted(s.scalars(
        select(WorkItem.status)).all()) == ["done", "done"]
    s.close()


def test_work_cli_once(tmp_path, monkeypatch, fake_jobs):
    """Acceptance through the CLI: `buyerintel work --once` drains the queue."""
    import buyerintel.db.engine as db_engine
    from buyerintel.cli import app

    fake_jobs("FAKE_CLI", lambda s, i: JobOutcome())
    url = f"sqlite:///{tmp_path / 'cli.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))

    s = db_engine.get_session()
    _seed(s, "FAKE_CLI", 20)
    s.close()

    runner = CliRunner()
    result = runner.invoke(app, ["work", "--once"])
    assert result.exit_code == 0, result.output
    assert "done" in result.output

    s = db_engine.get_session()
    statuses = s.scalars(
        select(WorkItem.status)).all()
    assert statuses.count("done") == 20
    assert statuses.count("queued") == 0
    s.close()


def test_pipeline_status_cli(tmp_path, monkeypatch):
    import buyerintel.db.engine as db_engine
    from buyerintel.cli import app

    url = f"sqlite:///{tmp_path / 'status.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    init_db(get_engine(url))

    s = db_engine.get_session()
    _seed(s, "ENRICH_LIGHT", 12)
    for row in s.query(WorkItem).limit(5):
        row.status = "done"
    s.add(WorkItem(job_type="SCORE", status="dead"))
    s.commit()
    s.close()

    runner = CliRunner()
    result = runner.invoke(app, ["pipeline-status"])
    assert result.exit_code == 0, result.output
    assert "ENRICH_LIGHT" in result.output
    assert "7" in result.output                       # 12 - 5 done
    assert "5" in result.output                       # done
    assert "SCORE" in result.output and "dead" in result.output
