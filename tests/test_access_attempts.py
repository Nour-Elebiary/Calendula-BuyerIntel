"""ACCESS ATTEMPT tests (05_M10 section 10.8, task M10.1.4 - tests BEFORE
the module).

`access/attempts.py`: `record_attempt` (one access_attempt row per fetch
attempt; the note passes through `buyerintel.redact.redact` - rule A3 -
and is trimmed to the column's 200) and `prune_attempts` (the daily job's
function: delete rows older than 30 days, return the count). THE
ACCEPTANCE: write 3 rows, age 2 of them past 30 days, prune leaves 1.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from buyerintel.access.types import Attempt, OutcomeClass
from buyerintel.db.models import AccessAttempt

NOW = datetime(2026, 12, 2, 14, 0, 0)          # fake clock (naive UTC)


def _attempt(outcome=OutcomeClass.OK, note="", rung=2):
    return Attempt(rung=rung, outcome=outcome, proxy_id=3, profile_id=5,
                   http_status=200, ms=1400, bytes=42000, note=note)


def test_record_attempt_writes_a_redacted_row(session):
    from buyerintel.access.attempts import record_attempt

    row = record_attempt(
        session, _attempt(note="proxy http://u:sekret@h1:9 key=K1234567890"),
        host="google.com", host_class="google_serp", now=NOW)
    stored = session.get(AccessAttempt, row.id)
    assert stored.host == "google.com"
    assert stored.host_class == "google_serp"
    assert stored.outcome == "ok"                # the enum's string value
    assert stored.rung == 2 and stored.proxy_id == 3 and stored.profile_id == 5
    assert stored.http_status == 200 and stored.ms == 1400 and stored.bytes == 42000
    assert "sekret" not in (stored.note or "")   # A3: redacted
    assert "K1234567890" not in (stored.note or "")
    assert "u:***@h1:9" in (stored.note or "")
    assert stored.ts == NOW                      # the fake clock, not utcnow()


def test_record_attempt_trims_to_200(session):
    from buyerintel.access.attempts import record_attempt

    row = record_attempt(session, _attempt(note="x" * 500),
                         host="example.com", now=NOW)
    assert len(session.get(AccessAttempt, row.id).note) == 200


def test_record_attempt_without_note_and_ids(session):
    from buyerintel.access.attempts import record_attempt

    row = record_attempt(
        session, Attempt(rung=1, outcome="network"),
        host="gone.example", now=NOW)
    stored = session.get(AccessAttempt, row.id)
    assert stored.note is None
    assert stored.proxy_id is None and stored.profile_id is None
    assert stored.outcome == "network"


def test_prune_ages_two_of_three_leaves_one(session):
    """THE ACCEPTANCE: 3 rows, 2 aged past 30 days, prune leaves 1."""
    from buyerintel.access.attempts import prune_attempts, record_attempt

    record_attempt(session, _attempt(note="old one"),
                   host="a.example", now=NOW - timedelta(days=31))
    record_attempt(session, _attempt(note="old two"),
                   host="b.example", now=NOW - timedelta(days=40))
    record_attempt(session, _attempt(note="fresh"),
                   host="c.example", now=NOW - timedelta(days=1))

    deleted = prune_attempts(session, days=30, now=NOW)
    assert deleted == 2
    rows = session.query(AccessAttempt).all()
    assert len(rows) == 1
    assert rows[0].note == "fresh"


def test_prune_keeps_a_row_exactly_30_days_old(session):
    """'older than 30 days' deletes ts < now - 30d only."""
    from buyerintel.access.attempts import prune_attempts, record_attempt

    record_attempt(session, _attempt(), host="a.example",
                   now=NOW - timedelta(days=30))          # exactly 30d: kept
    record_attempt(session, _attempt(), host="b.example",
                   now=NOW - timedelta(days=30, seconds=1))  # older: deleted
    deleted = prune_attempts(session, days=30, now=NOW)
    assert deleted == 1
    assert session.query(AccessAttempt).count() == 1


def test_prune_is_idempotent(session):
    from buyerintel.access.attempts import prune_attempts, record_attempt

    record_attempt(session, _attempt(), host="a.example",
                   now=NOW - timedelta(days=31))
    assert prune_attempts(session, days=30, now=NOW) == 1
    assert prune_attempts(session, days=30, now=NOW) == 0    # nothing left to prune
    assert session.query(AccessAttempt).count() == 0
