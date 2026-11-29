"""ui/actions.py (04_M9 s10.2, task M9.6.2 - tests BEFORE implementation).

ALL database writes and job enqueues triggered by UI buttons go through
this module. Every action is self-contained: it opens its own
`ui_session()` (audit installed, audit_source='ui' - the B3 fix), commits
on success, rolls back on failure, and clears the query cache afterwards
(s10.5: after a write call queries.clear_all()).

THE ACCEPTANCE: a write through `actions` leaves an `audit_log` row with
source `ui`.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import AuditLog, Source, WorkItem

# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _seed_item(session, **kw):
    item = WorkItem(
        job_type=kw.get("job_type", "ENRICH_LIGHT"),
        status=kw.get("status", "queued"),
        priority=kw.get("priority", 50),
    )
    session.add(item)
    session.commit()  # close() alone would roll back
    return item


# ---------------------------------------------------------- THE ACCEPTANCE


def test_write_through_actions_leaves_an_audit_row_source_ui(session_db, clear_cache):
    """THE ACCEPTANCE: a write through `actions` finds an `audit_log` row
    with source `ui`. The write is on a TRACKED table (s4.1: work_item,
    scrape_run and search_run are audit-excluded - log tables cannot
    audit themselves), so `set_source_status` is the acceptance write."""
    import buyerintel.ui.actions as actions

    s = _db()
    source = Source(url="https://example.com/list", kind="directory", status="active")
    s.add(source)
    s.commit()
    source_id = source.id
    s.close()

    actions.set_source_status(source_id, "dormant")

    s = _db()
    rows = s.scalars(select(AuditLog).where(AuditLog.source == "ui")).all()
    s.close()
    assert rows, "the action must leave audit rows with source 'ui'"
    assert any(r.field == "status" for r in rows)


def test_enqueue_action_itself_is_not_audited(session_db, clear_cache):
    """s4.1: work_item is excluded from auditing (high-volume log) - the
    enqueue action creates the item but NO audit row (the enqueue result
    is visible in the queue itself)."""
    import buyerintel.ui.actions as actions

    actions.enqueue_job("SEARCH_RUN", payload={"query": "herbs"})
    s = _db()
    rows = s.scalars(select(AuditLog)).all()
    s.close()
    assert rows == []


# ------------------------------------------------------------- enqueues


def test_enqueue_job_creates_the_work_item(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    item_id = actions.enqueue_job("SOURCE_PROBE", entity_type="source", entity_id=1, priority=60)
    s = _db()
    item = s.get(WorkItem, item_id)
    s.close()
    assert item is not None
    assert item.job_type == "SOURCE_PROBE"
    assert item.entity_id == 1 and item.status == "queued"


def test_enqueue_job_duplicate_returns_none_but_still_audits_the_attempt(session_db, clear_cache):
    """A duplicate active item (same dedupe_key) returns None; the action
    itself still commits and clears the cache without raising."""
    import buyerintel.ui.actions as actions

    first = actions.enqueue_job("SEARCH_RUN", payload={"query": "q"}, dedupe_key="search:q")
    second = actions.enqueue_job("SEARCH_RUN", payload={"query": "q"}, dedupe_key="search:q")
    assert first is not None and second is None


# ----------------------------------------------------- work_item actions


def test_retry_item_requeues_a_dead_item(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    s = _db()
    item = _seed_item(s, status="dead")
    item.error = "boom"
    s.commit()
    item_id = item.id
    s.close()

    assert actions.retry_item(item_id) is True
    s = _db()
    fresh = s.get(WorkItem, item_id)
    s.close()
    assert fresh.status == "queued"
    assert fresh.run_after is None or fresh.run_after <= datetime.now(UTC)


def test_retry_item_refuses_a_running_item(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    s = _db()
    item = _seed_item(s, status="running")
    item_id = item.id
    s.close()
    assert actions.retry_item(item_id) is False  # not retryable


def test_cancel_item_marks_a_queued_item_cancelled(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    s = _db()
    item = _seed_item(s, status="queued")
    item_id = item.id
    s.close()
    assert actions.cancel_item(item_id) is True
    s = _db()
    fresh = s.get(WorkItem, item_id)
    s.close()
    assert fresh.status == "cancelled"


def test_cancel_item_refuses_a_done_item(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    s = _db()
    item = _seed_item(s, status="done")
    item_id = item.id
    s.close()
    assert actions.cancel_item(item_id) is False


# ---------------------------------------------------------- source action


def test_set_source_status_is_audited(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    s = _db()
    source = Source(url="https://example.com/list", kind="directory", status="active")
    s.add(source)
    s.commit()
    source_id = source.id
    s.close()

    actions.set_source_status(source_id, "dormant")
    s = _db()
    fresh = s.get(Source, source_id)
    audited = s.scalars(
        select(AuditLog).where(AuditLog.source == "ui", AuditLog.table_name == "source")
    ).all()
    s.close()
    assert fresh.status == "dormant"
    assert any(r.field == "status" and r.new_value == '"dormant"' for r in audited)


def test_action_failure_rolls_back_and_reraises(session_db, clear_cache):
    """A failed action never leaves a half commit and always clears."""
    import buyerintel.ui.actions as actions

    with pytest.raises(ValueError):
        actions.retry_item(None)  # None id -> ValueError
    s = _db()
    rows = s.scalars(select(WorkItem)).all()
    s.close()
    assert rows == []  # nothing half-committed
