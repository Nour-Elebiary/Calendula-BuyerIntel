"""UI actions (04_M9 s10.2, task M9.6.2).

ALL database writes and job enqueues triggered by UI buttons go through
this module - page files contain no SQL (s10.5). Every action is
self-contained: it opens its own `ui_session()` (audit installed,
audit_source='ui' - the B3 fix), commits on success, rolls back on
failure, and always clears the query cache afterwards (s10.5: after a
write call queries.clear_all()).

NOTE: enqueue-only actions leave NO audit_log rows by design - s4.1
excludes work_item (high-volume log) from auditing; the enqueue result
is visible in the queue itself. Writes on tracked tables (sources,
companies, views) carry the UI audit trail.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, TypeVar

from buyerintel.db.models import Source, WorkItem
from buyerintel.pipeline.queue import enqueue
from buyerintel.ui.queries import clear_all
from buyerintel.ui.session import ui_session

T = TypeVar("T")

# the WorkItem status vocabulary (models.py); only these are retryable
RETRYABLE_STATUSES = ("failed", "dead")
CANCELLABLE_STATUSES = ("queued",)


def _run[T](write_fn: Callable[[Any], T]) -> T:
    """One action = one session = one commit = one cache clear."""
    session = ui_session()
    try:
        result = write_fn(session)
        session.commit()
        return result
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
        clear_all()


# ---------------------------------------------------------------- enqueue


def enqueue_job(
    job_type: str,
    *,
    entity_type: str | None = None,
    entity_id: int | None = None,
    payload: dict | None = None,
    priority: int = 50,
    dedupe_key: str | None = None,
    parent_id: int | None = None,
) -> int | None:
    """Enqueue one work item from a button (Probe now, Mine now, Run, ...).
    Returns the item id, or None for a duplicate active item."""
    return _run(
        lambda s: enqueue(
            s,
            job_type,
            entity_type=entity_type,
            entity_id=entity_id,
            payload=payload,
            priority=priority,
            dedupe_key=dedupe_key,
            parent_id=parent_id,
        )
    )


# ----------------------------------------------------------- work items


def retry_item(item_id: int | None) -> bool:
    """Re-queue a failed or dead work item (System page, s10.4). Running
    or finished items are not retryable."""
    if item_id is None:
        raise ValueError("retry_item: item_id is required")

    def run(session) -> bool:
        item = session.get(WorkItem, item_id)
        if item is None or item.status not in RETRYABLE_STATUSES:
            return False
        item.status = "queued"
        item.run_after = None
        return True

    return _run(run)


def cancel_item(item_id: int | None) -> bool:
    """Cancel a queued work item (System page, s10.4); running items keep
    running (the worker owns their transaction), finished items are
    history."""
    if item_id is None:
        raise ValueError("cancel_item: item_id is required")

    def run(session) -> bool:
        item = session.get(WorkItem, item_id)
        if item is None or item.status not in CANCELLABLE_STATUSES:
            return False
        item.status = "cancelled"
        return True

    return _run(run)


# --------------------------------------------------------------- sources


SOURCE_STATUSES = ("new", "unknown", "active", "dormant", "failing", "disabled")


def set_source_status(source_id: int, status: str) -> bool:
    """Set a source's status from a button (Disable / re-enable, s10.4)."""
    if status not in SOURCE_STATUSES:
        raise ValueError(
            f"set_source_status: status must be one of {SOURCE_STATUSES}, got {status!r}"
        )

    def run(session) -> bool:
        source = session.get(Source, source_id)
        if source is None:
            return False
        source.status = status
        return True

    return _run(run)
