"""The pipeline worker loop (04_M9 s6.1, s10.4; task M9.1.6).

Claims work items through `pipeline.queue`, runs the handler from
`pipeline.registry.REGISTRY`, and records the outcome:

- done: the item is marked done and `outcome.next_jobs` are enqueued in the
  SAME transaction (s6.1 run step; gates never enqueue directly, P2).
- retry WITHOUT `run_after`: requeued with backoff via `queue.fail` (counts
  toward `max_attempts`).
- retry WITH `run_after`: DEFERRED (05_M10 S3, task M10.0.5) - requeued at
  that time, the attempt NOT counted, never dead-lettered for deferring.
- dead: dead-lettered immediately.
- ValueError (missing payload key, s6.2) dead-letters the job; any other
  exception retries via the normal backoff path and is logged.

The worker writes `worker_heartbeat` at start, beats every 10 seconds, and
deletes its row on clean exit; stale locks are recovered at start and every
5 minutes (s6.1, s10.4).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session, sessionmaker

from buyerintel.db.models import WorkerHeartbeat, WorkItem
from buyerintel.pipeline import jobs  # noqa: F401 - registers the real handlers
from buyerintel.pipeline.queue import (
    claim,
    complete,
    defer,
    enqueue,
    fail,
    recover_stale_locks,
)
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

_ERROR_MAX = 2000  # work_item.error column: last error, 2000 chars max

_BUDGET_LOCK = threading.Lock()


@dataclass
class NextJob:
    """A job the handler wants enqueued (s6.1 run step)."""

    job_type: str
    entity_type: str | None = None
    entity_id: int | None = None
    payload: dict | None = None
    priority: int = 50
    dedupe_key: str | None = None


@dataclass
class JobOutcome:
    """What a handler returns (s6.1): result, follow-up jobs, status.

    `run_after` (05_M10 S3, task M10.0.5): with `status='retry'`, defers
    the item to that naive-UTC time WITHOUT consuming an attempt (S3:
    out-of-quota and cooling-down jobs are deferred, not failed)."""
    result: dict = field(default_factory=dict)
    next_jobs: list[NextJob] = field(default_factory=list)
    status: str = "done"  # done|retry|dead
    run_after: datetime | None = None


def default_worker_id() -> str:
    return f"worker-{os.getpid()}"[:40]


def _beat(session: Session, worker_id: str, current_job: str | None) -> None:
    """Write/refresh the worker's heartbeat row (s10.4: every 10 seconds)."""
    now = utcnow()
    row = session.get(WorkerHeartbeat, worker_id)
    if row is None:
        session.add(WorkerHeartbeat(
            worker_id=worker_id, pid=os.getpid(),
            started_at=now, last_beat_at=now, current_job=current_job))
    else:
        row.last_beat_at = now
        if current_job is not None:
            row.current_job = current_job
    session.commit()


def _clear_heartbeat(session: Session, worker_id: str) -> None:
    row = session.get(WorkerHeartbeat, worker_id)
    if row is not None:
        session.delete(row)
        session.commit()


def _dead_letter(session: Session, item: WorkItem, error: str) -> None:
    item.status = "dead"
    item.error = (error or "unknown error")[:_ERROR_MAX]
    item.finished_at = utcnow()
    item.locked_by = None
    item.locked_at = None
    session.commit()


def _execute(session: Session, item: WorkItem) -> str:
    """Run one claimed item; return its final outcome
    ('done'|'retried'|'deferred'|'dead')."""
    handler = REGISTRY.get(item.job_type)
    if handler is None:
        _dead_letter(session, item,
                     f"no handler registered for job type {item.job_type!r}")
        return "dead"
    try:
        outcome = handler(session, item)
    except ValueError as exc:
        # s6.2: a missing payload key raises ValueError and the job goes dead
        log.error("job %s %s dead-lettered: %s", item.job_type, item.id, exc)
        _dead_letter(session, item, str(exc))
        return "dead"
    except Exception as exc:  # noqa: BLE001 - one job never stops the worker
        log.exception("job %s %s failed (attempt %s)",
                      item.job_type, item.id, item.attempts)
        fail(session, item, f"{type(exc).__name__}: {exc}")
        return "retried"
    if outcome.status == "dead":
        _dead_letter(session, item, str(outcome.result.get("error", "job reported dead")))
        return "dead"
    if outcome.status == "retry":
        if outcome.run_after is not None:
            # S3 deferral (05_M10, task M10.0.5): re-queue at that time,
            # do not consume an attempt, never dead-letter for deferring.
            defer(session, item, outcome.run_after,
                  str(outcome.result.get("error", "deferred")))
            return "deferred"
        fail(session, item, str(outcome.result.get("error", "retry requested")))
        return "retried"
    # done: mark + enqueue next_jobs in ONE transaction (s6.1)
    complete(session, item, result=outcome.result)
    for nxt in outcome.next_jobs:
        enqueue(session, nxt.job_type, entity_type=nxt.entity_type,
                entity_id=nxt.entity_id, payload=nxt.payload,
                priority=nxt.priority, dedupe_key=nxt.dedupe_key,
                parent_id=item.id)
    session.commit()
    return "done"


def _run_loop(
    factory,
    *,
    worker_id: str,
    once: bool,
    types: list[str] | None,
    budget: list[int] | None,   # shared remaining-jobs counter; None = unlimited
    poll_interval: float,
    beat_interval: float,
    recover_interval: float,
    max_idle: float | None,
) -> dict:
    """One worker thread's loop. `budget` is decremented before each claim
    and refunded when the claim finds nothing, so `max_jobs` is respected
    across threads without a claim/put-back race."""
    stats = {"processed": 0, "done": 0, "retried": 0, "deferred": 0, "dead": 0}
    session = factory()
    try:
        recover_stale_locks(session)          # s6.1: at worker start
        _beat(session, worker_id, None)
        next_recover = time.monotonic() + recover_interval
        last_beat = time.monotonic()
        idle_since: float | None = None
        while True:
            if budget is not None:
                with _BUDGET_LOCK:
                    if budget[0] <= 0:
                        break
                    budget[0] -= 1
            if time.monotonic() >= next_recover:
                recover_stale_locks(session)  # s6.1: every 5 minutes
                next_recover = time.monotonic() + recover_interval
            item = claim(session, worker_id, types=types)
            if item is None:
                if budget is not None:
                    with _BUDGET_LOCK:
                        budget[0] += 1        # nothing claimed: refund
                if once:
                    break
                now = time.monotonic()
                if max_idle is not None:
                    idle_since = idle_since if idle_since is not None else now
                    if now - idle_since >= max_idle:
                        break
                else:
                    idle_since = None
                if now - last_beat >= beat_interval:
                    _beat(session, worker_id, None)
                    last_beat = now
                time.sleep(poll_interval)
                continue
            idle_since = None
            _beat(session, worker_id, f"{item.job_type}#{item.id}")
            last_beat = time.monotonic()
            outcome = _execute(session, item)
            stats["processed"] += 1
            stats[outcome] += 1
        return stats
    finally:
        session.close()


def run_worker(
    factory: sessionmaker,
    *,
    worker_id: str | None = None,
    once: bool = False,
    max_jobs: int | None = None,
    types: list[str] | None = None,
    concurrency: int = 1,
    poll_interval: float = 2.0,
    beat_interval: float = 10.0,
    recover_interval: float = 300.0,
    max_idle: float | None = None,
) -> dict:
    """Run the worker until the queue is empty (`once`), the job budget is
    spent (`max_jobs`), the idle limit is hit (`max_idle`) - or forever.

    `concurrency` N runs N threads with one session each (s6.1). Returns
    {'processed': n, 'done': n, 'retried': n, 'deferred': n, 'dead': n}.
    """
    worker_id = worker_id or default_worker_id()
    budget = [max_jobs] if max_jobs is not None else None

    # M10.A.3: the FlareSolverr watchdog runs INSIDE the worker - a
    # daemon thread (health every 60 s, restart at most once per
    # 10 min) WHEN the exe is installed; None (inert) otherwise.
    wd_stop = threading.Event()
    try:
        from buyerintel.access.flaresolverr_admin import (
            maybe_start_watchdog,
        )

        watchdog_thread = maybe_start_watchdog(wd_stop)
    except Exception as exc:    # noqa: BLE001 - never kill the worker
        log.warning("watchdog start failed: %s", type(exc).__name__)
        watchdog_thread = None

    try:
        if concurrency <= 1:
            try:
                return _run_loop(
                    factory, worker_id=worker_id, once=once, types=types,
                    budget=budget, poll_interval=poll_interval,
                    beat_interval=beat_interval,
                    recover_interval=recover_interval, max_idle=max_idle)
            finally:
                session = factory()
                try:
                    _clear_heartbeat(session, worker_id)
                finally:
                    session.close()

        total = {"processed": 0, "done": 0, "retried": 0, "deferred": 0,
                 "dead": 0}
        lock = threading.Lock()
        thread_ids = [f"{worker_id}-t{i}"[:40] for i in range(concurrency)]

        threads = []
        for wid in thread_ids:
            def target(wid=wid) -> None:
                result = _run_loop(
                    factory, worker_id=wid, once=once, types=types,
                    budget=budget, poll_interval=poll_interval,
                    beat_interval=beat_interval,
                    recover_interval=recover_interval, max_idle=max_idle)
                with lock:
                    for key in total:
                        total[key] += result[key]
            threads.append(threading.Thread(target=target))

        for t in threads:
            t.start()
        for t in threads:
            t.join()

        session = factory()
        try:
            for wid in thread_ids:
                _clear_heartbeat(session, wid)
        finally:
            session.close()
        return total
    finally:
        wd_stop.set()
        if watchdog_thread is not None:
            watchdog_thread.join(timeout=2.0)
