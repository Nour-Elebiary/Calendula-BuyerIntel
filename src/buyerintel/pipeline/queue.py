"""Queue primitives for the pipeline engine (04_M9 s6.1, task M9.1.5).

- `enqueue`: dedupe on (job_type, dedupe_key) while a row is active (the
  partial unique index `uq_work_active` enforces it); duplicate -> None.
- `claim`: atomic single-statement claim (highest priority, then FIFO) -
  see the DECISIONS row for why this replaces `BEGIN IMMEDIATE`.
- `complete` / `fail`: mark outcomes; backoff is 60 s * 4**(attempts-1).
- `defer`: re-queue at a given time WITHOUT consuming an attempt
  (05_M10 S3, task M10.0.5; counts in work_item.deferrals, M10.1.1).
- `recover_stale_locks`: running rows with a locked_at older than 30 minutes
  (or with no lock at all) return to `queued`.

Commit policy (DECISIONS, task M9.1.5): `claim`, `fail` and
`recover_stale_locks` commit; `enqueue` and `complete` only flush, so the
worker can mark an item done and enqueue its `next_jobs` in ONE transaction
(s6.1 run step).
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import bindparam, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from buyerintel.db.models import WorkItem
from buyerintel.timeutil import utcnow

# status values of an unfinished job (the partial unique index's window)
ACTIVE_STATUSES = ("queued", "running")

# a running item whose lock is older than this is considered dead (s6.1)
STALE_LOCK_AFTER = timedelta(minutes=30)

_ERROR_MAX = 2000  # work_item.error column comment: last error, 2000 chars max


def backoff_delay(attempts: int) -> timedelta:
    """Exponential backoff after the Nth attempt: 60 s, 4 min, 16 min (s6.1)."""
    return timedelta(seconds=60 * 4 ** (attempts - 1))


def enqueue(
    session: Session,
    job_type: str,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    payload: dict | None = None,
    priority: int = 50,
    run_after=None,
    dedupe_key: str | None = None,
    parent_id: int | None = None,
    run_id: int | None = None,
) -> int | None:
    """Insert a work item and return its id, or None if a duplicate is active.

    A duplicate is an active (queued/running) item with the same
    (job_type, dedupe_key); the partial unique index rejects the INSERT and
    the savepoint is rolled back (s6.1). Items without a dedupe_key are
    never deduped.
    """
    item = WorkItem(
        job_type=job_type,
        entity_type=entity_type,
        entity_id=entity_id,
        payload=payload,
        priority=priority,
        run_after=run_after,
        dedupe_key=dedupe_key,
        parent_id=parent_id,
        run_id=run_id,
    )
    try:
        with session.begin_nested():
            session.add(item)
            session.flush()
    except IntegrityError:
        return None
    return item.id


def claim(session: Session, worker_id: str,
          types: list[str] | None = None) -> WorkItem | None:
    """Claim the highest-priority claimable row, or None if the queue is empty.

    One atomic UPDATE statement picks and flips the row (queued -> running,
    attempts + 1, lock recorded), so only one worker can claim it even with
    several threads/processes (s6.1; DECISIONS row for the BEGIN IMMEDIATE
    substitution). Order: priority DESC, id ASC; run_after in the future is
    skipped; `types` (the `--types` filter) restricts the job types. Commits
    before returning (s6.1: single transaction).
    """
    now = utcnow()
    sql = (
        "UPDATE work_item "
        "SET status = 'running', locked_by = :worker, locked_at = :now, "
        "    started_at = :now, attempts = attempts + 1 "
        "WHERE id = ("
        "  SELECT id FROM work_item "
        "  WHERE status = 'queued' "
        "    AND (run_after IS NULL OR run_after <= :now) "
    )
    params: dict = {"worker": worker_id, "now": now.isoformat(sep=" ")}
    if types:
        sql += "    AND job_type IN :types "
        params["types"] = list(types)
    sql += "  ORDER BY priority DESC, id ASC LIMIT 1) RETURNING id"
    stmt = text(sql)
    if types:
        stmt = stmt.bindparams(bindparam("types", expanding=True))
    claimed_id = session.execute(
        stmt,
        # bind the timestamp as TEXT in the exact format SQLAlchemy's DATETIME
        # type stores ("YYYY-MM-DD HH:MM:SS.ffffff"): a datetime object here
        # would go through sqlite3's deprecated default adapter
        params,
    ).scalar()
    session.commit()
    if claimed_id is None:
        return None
    # load fresh from the database: the identity map may still hold the
    # pre-claim state (the UPDATE above was raw SQL)
    return session.execute(
        select(WorkItem)
        .where(WorkItem.id == claimed_id)
        .execution_options(populate_existing=True)
    ).scalar_one()


def complete(session: Session, item: WorkItem, result: dict | None = None) -> WorkItem:
    """Mark an item done (flush only - the worker commits together with the
    next_jobs it enqueues, s6.1)."""
    item.status = "done"
    item.finished_at = utcnow()
    item.locked_by = None
    item.locked_at = None
    item.result = result
    session.flush()
    return item


def fail(session: Session, item: WorkItem, error: str) -> WorkItem:
    """Record a failed attempt: backoff to `queued`, or dead-letter (s6.1).

    The session is rolled back first (the job's partial work is discarded),
    the error is stored on the row, and the result is committed so it can
    never be lost.
    """
    item_id = item.id
    session.rollback()
    item = session.get(WorkItem, item_id)
    item.error = (error or "unknown error")[:_ERROR_MAX]
    if item.attempts < item.max_attempts:
        item.status = "queued"
        item.run_after = utcnow() + backoff_delay(item.attempts)
        item.locked_by = None
        item.locked_at = None
    else:
        item.status = "dead"
        item.finished_at = utcnow()
        item.locked_by = None
        item.locked_at = None
    session.commit()
    return item


def defer(session: Session, item: WorkItem, run_after,
          reason: str) -> WorkItem:
    """Re-queue an item for `run_after` WITHOUT counting the attempt
    (05_M10 S3, task M10.0.5).

    Out-of-quota, cooling-down and blocked-on-every-route jobs are
    deferred, never failed: the deferral must not push the item toward
    dead-lettering, so the claim's `attempts + 1` is undone (the
    `deferrals` counter column itself is added in M10.1.1 and incremented
    there). Like `fail`, the session is rolled back first (the job's
    partial work is discarded) and the reason is stored on the row.
    Commits.
    """
    item_id = item.id
    session.rollback()
    item = session.get(WorkItem, item_id)
    item.error = (reason or "deferred")[:_ERROR_MAX]
    item.status = "queued"
    item.run_after = run_after
    item.attempts = max(0, item.attempts - 1)
    item.deferrals = (item.deferrals or 0) + 1   # M10.1.1: the counter column
    item.locked_by = None
    item.locked_at = None
    session.commit()
    return item


def recover_stale_locks(
    session: Session,
    *,
    now=None,
    max_age: timedelta = STALE_LOCK_AFTER,
) -> int:
    """Return stale `running` rows to `queued`; return how many (s6.1).

    Stale means `locked_at` older than `max_age` (default 30 minutes) or
    missing entirely (a process died between the status flip and the lock).
    Commits.
    """
    now = now if now is not None else utcnow()
    result = session.execute(
        update(WorkItem)
        .where(
            WorkItem.status == "running",
            (WorkItem.locked_at.is_(None)) | (WorkItem.locked_at < now - max_age),
        )
        .values(status="queued", locked_by=None, locked_at=None)
        .execution_options(synchronize_session=False)
    )
    session.commit()
    return result.rowcount or 0
