"""Queue tests (04_M9 s6.1, task M9.1.5).

- enqueue: dedupe on (job_type, dedupe_key) while a job is active, None on
  duplicate; done jobs free the key.
- claim: highest priority first, FIFO within a priority, skips run_after in
  the future; two threads never claim the same row.
- fail: exponential backoff 60 s * 4**(attempts-1), then dead-letter.
- recover_stale_locks: running rows with an old locked_at return to queued.
"""
from __future__ import annotations

import threading
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from buyerintel.db.engine import init_db, make_engine
from buyerintel.db.models import WorkItem
from buyerintel.pipeline.queue import (
    backoff_delay,
    claim,
    complete,
    enqueue,
    fail,
    recover_stale_locks,
)
from buyerintel.timeutil import utcnow


def test_enqueue_returns_id_and_dedupes(session):
    first = enqueue(session, "ENRICH_LIGHT", entity_type="company", entity_id=7,
                    payload={"deep": True}, priority=50, dedupe_key="company:7",
                    parent_id=None, run_id=None)
    assert isinstance(first, int)

    assert enqueue(session, "ENRICH_LIGHT", dedupe_key="company:7") is None

    # a different job_type with the same key is a different job
    other = enqueue(session, "SCORE", entity_type="company", entity_id=7,
                    dedupe_key="company:7")
    assert isinstance(other, int) and other != first

    row = session.get(WorkItem, first)
    assert row.job_type == "ENRICH_LIGHT" and row.entity_id == 7
    assert row.payload == {"deep": True} and row.status == "queued"
    assert row.priority == 50 and row.attempts == 0
    assert row.max_attempts == 3


def test_enqueue_without_dedupe_key_inserts_every_time(session):
    a = enqueue(session, "MINE_SOURCE", payload={})
    b = enqueue(session, "MINE_SOURCE", payload={})
    assert a is not None and b is not None and a != b


def test_done_job_frees_the_dedupe_key(session):
    first = enqueue(session, "SOURCE_PROBE", entity_type="source", entity_id=3,
                    dedupe_key="source:3")
    item = session.get(WorkItem, first)
    complete(session, item, result={"ok": True})
    session.commit()

    again = enqueue(session, "SOURCE_PROBE", entity_type="source", entity_id=3,
                    dedupe_key="source:3")
    assert isinstance(again, int) and again != first


def test_claim_highest_priority_then_fifo(session):
    low = enqueue(session, "ENRICH_LIGHT", priority=50, dedupe_key="a")
    high = enqueue(session, "SCORE", priority=90, dedupe_key="b")
    mid = enqueue(session, "PEOPLE", priority=70, dedupe_key="c")
    fifo1 = enqueue(session, "SCORE", priority=70, dedupe_key="d")

    assert claim(session, "w1").id == high
    assert claim(session, "w1").id == mid          # priority 70, lower id
    assert claim(session, "w1").id == fifo1        # same priority: id ASC
    assert claim(session, "w1").id == low
    assert claim(session, "w1") is None


def test_claim_skips_future_run_after(session):
    future = enqueue(session, "ENRICH_LIGHT", priority=100, dedupe_key="future",
                     run_after=utcnow() + timedelta(hours=1))
    ready = enqueue(session, "ENRICH_LIGHT", priority=10, dedupe_key="ready",
                    run_after=utcnow() - timedelta(minutes=1))

    got = claim(session, "w1")
    assert got.id == ready                          # future row is skipped
    row = session.get(WorkItem, future)
    assert row.status == "queued"
    assert claim(session, "w1") is None             # still not claimable


def test_claim_marks_running_with_lock(session):
    enqueue(session, "ENRICH_LIGHT", dedupe_key="x")
    before = utcnow()
    item = claim(session, "w1")
    assert item.status == "running"
    assert item.locked_by == "w1"
    assert item.locked_at is not None and item.started_at is not None
    assert item.attempts == 1
    assert item.locked_at >= before - timedelta(seconds=5)


def test_backoff_delays_match_spec():
    """backoff = 60 s * 4**(attempts-1): 60 s, 4 min, 16 min."""
    assert backoff_delay(1) == timedelta(seconds=60)
    assert backoff_delay(2) == timedelta(seconds=240)
    assert backoff_delay(3) == timedelta(seconds=960)


def test_fail_backs_off_then_dead_letters(session):
    enqueue(session, "MINE_SOURCE", dedupe_key="dead-test")

    item = claim(session, "w1")                     # attempts = 1
    failed = fail(session, item, "network error")
    assert failed.status == "queued"
    assert failed.error == "network error"
    assert failed.attempts == 1
    assert failed.locked_by is None and failed.locked_at is None
    assert failed.run_after is not None
    assert abs((failed.run_after - (utcnow() + timedelta(seconds=60))).total_seconds()) < 5

    # simulate the backoff delay passing before the retry can be claimed
    failed.run_after = utcnow() - timedelta(seconds=1)
    session.commit()
    item = claim(session, "w2")                     # attempts = 2
    failed = fail(session, item, "still failing")
    assert failed.status == "queued"
    assert abs((failed.run_after - (utcnow() + timedelta(seconds=240))).total_seconds()) < 5

    failed.run_after = utcnow() - timedelta(seconds=1)
    session.commit()
    item = claim(session, "w2")                     # attempts = 3 == max
    failed = fail(session, item, "third failure")
    assert failed.status == "dead"
    assert failed.finished_at is not None
    assert failed.error == "third failure"
    assert claim(session, "w2") is None             # dead is never claimed


def test_recover_stale_locks(session):
    fresh = enqueue(session, "ENRICH_LIGHT", dedupe_key="fresh")
    stale = enqueue(session, "ENRICH_LIGHT", dedupe_key="stale")
    orphan = enqueue(session, "ENRICH_LIGHT", dedupe_key="orphan")

    for item, locked_at in ((fresh, utcnow() - timedelta(minutes=5)),
                            (stale, utcnow() - timedelta(minutes=31)),
                            (orphan, None)):
        row = session.get(WorkItem, item)
        row.status = "running"
        row.locked_by = "ghost"
        row.locked_at = locked_at
    session.commit()

    recovered = recover_stale_locks(session)
    assert recovered == 2                           # stale + NULL lock
    session.expire_all()   # bulk update; drop cached instances before checking
    assert session.get(WorkItem, stale).status == "queued"
    assert session.get(WorkItem, stale).locked_by is None
    assert session.get(WorkItem, orphan).status == "queued"
    assert session.get(WorkItem, fresh).status == "running"

    assert recover_stale_locks(session) == 0        # nothing left to recover


def test_complete_marks_done_with_result(session):
    key = enqueue(session, "SOURCE_PROBE", dedupe_key="done-test", payload={})
    item = claim(session, "w1")
    done = complete(session, item, result={"rows": 5})
    assert done.status == "done"
    assert done.finished_at is not None
    assert done.result == {"rows": 5}
    session.commit()

    engine = session.get_bind()
    fresh = sessionmaker(bind=engine)()
    row = fresh.get(WorkItem, key)
    assert row.status == "done" and row.result == {"rows": 5}
    fresh.close()


def test_two_threads_claim_each_item_once(tmp_path):
    """Two workers on one sqlite file: every row claimed exactly once."""
    url = f"sqlite:///{tmp_path / 'race.db'}"
    engine = make_engine(url)
    init_db(engine)
    with sessionmaker(bind=engine)() as seed:
        for i in range(20):
            assert enqueue(seed, "ENRICH_LIGHT", dedupe_key=f"company:{i}",
                           priority=i % 3) is not None
        seed.commit()

    claimed: list[int] = []
    lock = threading.Lock()
    errors: list[str] = []

    def worker(worker_id: str) -> None:
        eng = make_engine(url)
        s = sessionmaker(bind=eng)()
        try:
            while True:
                item = claim(s, worker_id)
                if item is None:
                    break
                with lock:
                    claimed.append(item.id)
                complete(s, item)
                s.commit()
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))
        finally:
            s.close()
            eng.dispose()

    threads = [threading.Thread(target=worker, args=(f"w{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert sorted(claimed) == list(range(1, 21))    # each exactly once
    engine.dispose()
    with sessionmaker(bind=make_engine(url))() as check:
        assert check.scalars(select(WorkItem.status)).all().count("done") == 20
