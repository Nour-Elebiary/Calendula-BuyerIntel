"""DEFERRAL tests (05_M10 S3, task M10.0.5 - tests BEFORE the wiring).

A job function may return `JobOutcome(status='retry', run_after=...)`;
the worker re-queues it at that time and does NOT count the deferral
toward `max_attempts` (the claim's attempts increment is undone; the
`deferrals` counter column itself is added in M10.1.1). Out-of-quota and
cooldown jobs are deferred, never failed (S3). The helper
`pipeline/jobs/_defer.py::deferred_outcome(exc)` converts a
`Deferred(until, reason)`-shaped exception into that outcome.
"""
from __future__ import annotations

from datetime import timedelta

import pytest

from buyerintel.db.models import WorkItem
from buyerintel.pipeline.queue import enqueue
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.pipeline.worker import JobOutcome, run_worker
from buyerintel.timeutil import utcnow


@pytest.fixture()
def fake_jobs():
    added: list[str] = []

    def _register(job_type: str, fn) -> None:
        REGISTRY[job_type] = fn
        added.append(job_type)

    yield _register
    for job_type in added:
        REGISTRY.pop(job_type, None)


def _seed(session, job_type: str) -> int:
    assert enqueue(session, job_type, dedupe_key=f"{job_type}:1") is not None
    session.commit()
    return session.query(WorkItem).filter_by(job_type=job_type).one().id


def _unexpire(session, item_id: int) -> None:
    """Make a deferred item claimable again (set its run_after to the past)."""
    row = session.get(WorkItem, item_id)
    row.run_after = utcnow() - timedelta(seconds=1)
    session.commit()


# ----------------------------------------------------------- the outcome


def test_deferred_outcome_requeues_at_run_after(session_factory, fake_jobs):
    """status='retry' WITH a run_after: the item is queued again at that
    time and attempts is NOT consumed (the claim's +1 is undone)."""
    defer_until = utcnow() + timedelta(minutes=30)

    def deferring(session, item) -> JobOutcome:
        return JobOutcome(status="retry", run_after=defer_until,
                          result={"error": "quota exhausted, back at reset"})

    fake_jobs("DEFER_ONCE", deferring)
    item_id = _seed(session_factory(), "DEFER_ONCE")

    stats = run_worker(session_factory, worker_id="w", once=True)
    assert stats["deferred"] == 1 and stats["dead"] == 0

    s = session_factory()
    row = s.get(WorkItem, item_id)
    assert row.status == "queued"                    # never dead
    assert row.attempts == 0                         # the +1 was undone
    assert row.run_after is not None
    assert abs((row.run_after - defer_until).total_seconds()) < 2
    assert "quota exhausted" in (row.error or "")
    s.close()


def test_defer_ten_times_stays_queued_never_dead(session_factory, fake_jobs):
    """THE ACCEPTANCE: one job deferred 10 times in a row stays `queued`,
    never `dead` - even though max_attempts is 3. A plain retry would have
    been dead-lettered at the third attempt."""
    calls = {"n": 0}

    def always_defers(session, item) -> JobOutcome:
        calls["n"] += 1
        return JobOutcome(status="retry", run_after=utcnow() + timedelta(seconds=1),
                          result={"error": f"deferred #{calls['n']}"})

    fake_jobs("DEFER_TEN", always_defers)
    item_id = _seed(session_factory(), "DEFER_TEN")

    for _ in range(10):
        _unexpire(session_factory(), item_id)
        stats = run_worker(session_factory, worker_id="w", once=True)
        assert stats["deferred"] == 1 and stats["dead"] == 0

    assert calls["n"] == 10                          # every deferral ran the job
    s = session_factory()
    row = s.get(WorkItem, item_id)
    assert row.status == "queued"                    # never dead
    assert row.attempts == 0
    assert "deferred #10" in (row.error or "")       # the last reason is visible
    s.close()


def test_deferred_outcome_helper_converts_the_exception():
    """`_defer.deferred_outcome(exc)` turns a `Deferred(until, reason)`-
    shaped exception (duck-typed until M10.1.2 defines the real class)
    into the retry outcome."""
    from buyerintel.pipeline.jobs._defer import deferred_outcome

    class Deferred(Exception):
        def __init__(self, until, reason):
            super().__init__(reason)
            self.until = until
            self.reason = reason

    until = utcnow() + timedelta(minutes=5)
    outcome = deferred_outcome(Deferred(until, "host cooling until reset"))
    assert outcome.status == "retry"
    assert outcome.run_after == until
    assert "host cooling" in outcome.result["error"]

    with pytest.raises(ValueError):                  # not a Deferred: dead-letter path
        deferred_outcome(RuntimeError("just broken"))


def test_plain_retry_still_counts_toward_max_attempts(session_factory, fake_jobs):
    """Regression guard: a retry outcome WITHOUT a run_after behaves
    exactly as before (backoff, dead at attempts == max_attempts)."""
    def retrier(session, item) -> JobOutcome:
        return JobOutcome(status="retry", result={"error": "temporary"})

    fake_jobs("PLAIN_RETRY", retrier)
    item_id = _seed(session_factory(), "PLAIN_RETRY")

    for _ in range(3):                               # max_attempts = 3
        _unexpire(session_factory(), item_id)
        run_worker(session_factory, worker_id="w", once=True)

    s = session_factory()
    row = s.get(WorkItem, item_id)
    assert row.status == "dead"                      # unchanged behavior
    assert row.attempts == 3
    s.close()


def test_deferred_stats_key_in_worker_summary(session_factory, fake_jobs):
    """run_worker's stats carry the deferrals separately from retries."""
    def deferring(session, item) -> JobOutcome:
        return JobOutcome(status="retry", run_after=utcnow() + timedelta(hours=1))

    fake_jobs("DEFER_STATS", deferring)
    _seed(session_factory(), "DEFER_STATS")
    stats = run_worker(session_factory, worker_id="w", once=True)
    assert set(stats) >= {"processed", "done", "retried", "dead", "deferred"}
    assert stats["processed"] == 1 and stats["deferred"] == 1
    assert stats["retried"] == 0
