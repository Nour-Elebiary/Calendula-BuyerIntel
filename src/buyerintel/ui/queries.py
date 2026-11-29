"""UI queries (04_M9 s10.2, task M9.6.2).

ALL database reads for the UI go through here - cached with
`st.cache_data(ttl=30)` - and every write path calls `clear_all()`
afterwards (s10.5: after a write call queries.clear_all()).

Reads use plain `get_session()` (audit is write-only machinery) and each
read opens and closes its own short-lived session (the B7 fix: no shared
session). Tables with more than 5,000 rows are paged in SQL (s10.5) -
the paging parameters are part of every row-reading query from the
start. The module grows as pages are ported (M9.6.4+); this is the
foundational set for Mission Control and System (s10.4 pages 1 and 9).
"""

from __future__ import annotations

from typing import Any

import streamlit as st
from sqlalchemy import func, select

from buyerintel.db.engine import get_session
from buyerintel.db.models import Source, WorkerHeartbeat, WorkItem

TTL_S = 30
PAGE_SIZE = 500  # s10.5: > 5,000 rows are paged in SQL - every table
# read takes limit/offset from the start


def clear_all() -> None:
    """Drop every cached read (called after every write, s10.5)."""
    st.cache_data.clear()


@st.cache_data(ttl=TTL_S)
def queue_counts() -> dict[str, dict[str, int]]:
    """Work-item counts per job_type and status (the gate cards' data)."""
    session = get_session()
    try:
        rows = session.execute(
            select(WorkItem.job_type, WorkItem.status, func.count()).group_by(
                WorkItem.job_type, WorkItem.status
            )
        ).all()
    finally:
        session.close()
    out: dict[str, dict[str, int]] = {}
    for job_type, status, n in rows:
        out.setdefault(job_type, {})[status] = n
    return out


@st.cache_data(ttl=TTL_S)
def recent_finished_jobs(limit: int = 15) -> list[dict[str, Any]]:
    """The `limit` most recent finished or failed work items (the Mission
    Control live area, s10.4)."""
    session = get_session()
    try:
        rows = session.scalars(
            select(WorkItem)
            .where(
                WorkItem.status.in_(("done", "failed", "dead", "cancelled")),
                WorkItem.finished_at.isnot(None),
            )
            .order_by(WorkItem.finished_at.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    return [
        {
            "id": r.id,
            "job_type": r.job_type,
            "status": r.status,
            "error": r.error,
            "finished_at": r.finished_at,
        }
        for r in rows
    ]


@st.cache_data(ttl=TTL_S)
def worker_status() -> list[dict[str, Any]]:
    """The worker_heartbeat rows, freshest first (Mission Control)."""
    session = get_session()
    try:
        rows = session.scalars(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_beat_at.desc())
        ).all()
    finally:
        session.close()
    return [
        {
            "worker_id": r.worker_id,
            "pid": r.pid,
            "started_at": r.started_at,
            "last_beat_at": r.last_beat_at,
            "current_job": r.current_job,
        }
        for r in rows
    ]


@st.cache_data(ttl=TTL_S)
def sources_table(limit: int = PAGE_SIZE, offset: int = 0) -> list[dict[str, Any]]:
    """The source rows for the Sources page (s10.4 page 2), paged in SQL."""
    session = get_session()
    try:
        rows = session.scalars(select(Source).order_by(Source.id).limit(limit).offset(offset)).all()
    finally:
        session.close()
    return [
        {
            "id": r.id,
            "name": r.name,
            "kind": r.kind,
            "host": r.host,
            "country": r.country,
            "status": r.status,
            "last_mined_at": r.last_mined_at,
            "rows_last": r.last_rows,
            "total_rows": r.total_rows,
            "fail_count": r.fail_count,
            "url": r.url,
        }
        for r in rows
    ]
