"""ui/queries.py (04_M9 s10.2, task M9.6.2 - tests BEFORE
implementation).

ALL database reads for the UI go through here, cached with
`st.cache_data(ttl=30)`; `clear_all()` drops every cache (called after
every write, s10.5). The module grows as pages are ported (M9.6.4+);
the foundational set covers Mission Control and System (s10.4 pages 1
and 9).

NOTE for tests: `st.cache_data` caches by arguments only, so every test
MUST clear the cache before and after - otherwise a later test with a
fresh database would read the earlier test's cached rows.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import buyerintel.ui.queries as queries
from buyerintel.db.models import (
    Source,
    WorkerHeartbeat,
    WorkItem,
)

# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


# --------------------------------------------------------------- helpers


def _seed_queue(session, jobs):
    """jobs: list of (job_type, status, finished_seconds_ago)."""
    for job_type, status, age_s in jobs:
        item = WorkItem(job_type=job_type, status=status, priority=50)
        if status in ("done", "failed", "dead") and age_s is not None:
            item.finished_at = datetime.now(UTC) - timedelta(seconds=age_s)
        session.add(item)
    session.commit()


def _heartbeat(session, worker_id, *, beat_age_s=5):
    row = WorkerHeartbeat(
        worker_id=worker_id,
        pid=1234,
        started_at=datetime.now(UTC) - timedelta(hours=1),
        last_beat_at=datetime.now(UTC) - timedelta(seconds=beat_age_s),
        current_job="ENRICH_LIGHT",
    )
    session.add(row)
    session.commit()
    return row


# ------------------------------------------------------------- the reads


def test_queue_counts_by_job_type_and_status(session_db, clear_cache):
    _seed_queue(
        _db(),
        [
            ("SOURCE_PROBE", "queued", None),
            ("SOURCE_PROBE", "running", None),
            ("MINE_SOURCE", "done", 3600),
            ("ENRICH_LIGHT", "done", 60),
            ("ENRICH_LIGHT", "dead", 7200),
        ],
    )
    counts = queries.queue_counts()
    probe = counts["SOURCE_PROBE"]
    assert probe["queued"] == 1 and probe["running"] == 1
    light = counts["ENRICH_LIGHT"]
    assert light["done"] == 1 and light["dead"] == 1


def test_recent_finished_jobs_newest_first(session_db, clear_cache):
    _seed_queue(
        _db(),
        [
            ("MINE_SOURCE", "done", 3600),
            ("ENRICH_LIGHT", "done", 60),
            ("SOURCE_PROBE", "failed", 30),
            ("SCORE", "queued", None),  # never finished - excluded
        ],
    )
    rows = queries.recent_finished_jobs(limit=10)
    assert len(rows) == 3
    assert rows[0]["job_type"] == "SOURCE_PROBE"  # the newest first
    assert all("job_type" in r and "status" in r for r in rows)


def test_worker_status_reads_the_heartbeat_table(session_db, clear_cache):
    _heartbeat(_db(), "worker-1", beat_age_s=5)
    status = queries.worker_status()
    assert status and status[0]["worker_id"] == "worker-1"
    assert status[0]["pid"] == 1234
    assert status[0]["current_job"] == "ENRICH_LIGHT"


def test_sources_table_for_the_sources_page(session_db, clear_cache):
    s = _db()
    s.add(Source(url="https://example.com/a", kind="directory", status="active"))
    s.add(Source(url="https://example.com/b", kind="expo", status="failing"))
    s.commit()
    s.close()
    rows = queries.sources_table()
    assert {r["status"] for r in rows} == {"active", "failing"}
    assert all("url" in r and "kind" in r for r in rows)


# ------------------------------------------------- the cache behaviour


def test_reads_are_cached_until_clear_all(session_db, clear_cache):
    """st.cache_data(ttl=30): the second read with no DB change comes from
    the cache; clear_all() makes the next read see the new row (the s10.5
    after-a-write rule)."""
    _seed_queue(_db(), [("ENRICH_LIGHT", "done", 60)])
    first = queries.recent_finished_jobs(limit=10)
    assert len(first) == 1

    _seed_queue(_db(), [("SCORE", "failed", 30)])
    cached = queries.recent_finished_jobs(limit=10)
    assert len(cached) == 1  # cached (30 s ttl)

    queries.clear_all()
    fresh = queries.recent_finished_jobs(limit=10)
    assert len(fresh) == 2  # cache cleared, DB re-read


def test_queue_counts_respect_clear_all(session_db, clear_cache):
    counts = queries.queue_counts()
    assert counts == {} or all(isinstance(v, dict) for v in counts.values())
    _seed_queue(_db(), [("PEOPLE", "queued", None)])
    queries.clear_all()
    assert queries.queue_counts()["PEOPLE"]["queued"] == 1
