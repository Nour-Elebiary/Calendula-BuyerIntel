"""Recency filter tests (bug B2 in 04_M9 s2.7).

The bug: SQLite hands back naive datetimes while the Companies page compared
them with `datetime.now(timezone.utc)`, raising
`TypeError: can't compare offset-naive and offset-aware datetimes`.
Both helpers must accept naive and aware values in any combination.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

from buyerintel.crm.recency import is_recent, is_stale
from buyerintel.timeutil import utcnow

NAIVE_NOW = datetime(2026, 11, 23, 12, 0)
AWARE_NOW = datetime(2026, 11, 23, 12, 0, tzinfo=UTC)


def test_naive_value_against_aware_now_is_recent_without_crashing():
    ts = (AWARE_NOW - timedelta(days=5)).replace(tzinfo=None)
    assert is_recent(ts, 30, now=AWARE_NOW) is True
    assert is_stale(ts, 30, now=AWARE_NOW) is False


def test_aware_value_against_naive_now_is_recent_without_crashing():
    ts = AWARE_NOW - timedelta(days=5)
    assert is_recent(ts, 30, now=NAIVE_NOW) is True
    assert is_stale(ts, 30, now=NAIVE_NOW) is False


def test_both_naive_and_both_aware_agree():
    ts = NAIVE_NOW - timedelta(days=5)
    assert is_recent(ts, 30, now=NAIVE_NOW) is True
    assert is_stale(ts, 30, now=NAIVE_NOW) is False
    assert is_recent(ts.replace(tzinfo=UTC), 30, now=AWARE_NOW) is True


def test_exactly_at_the_cutoff_is_recent_not_stale():
    ts = NAIVE_NOW - timedelta(days=30)
    assert is_recent(ts, 30, now=NAIVE_NOW) is True
    assert is_stale(ts, 30, now=NAIVE_NOW) is False


def test_older_than_the_cutoff_is_stale():
    ts = NAIVE_NOW - timedelta(days=30, seconds=1)
    assert is_recent(ts, 30, now=NAIVE_NOW) is False
    assert is_stale(ts, 30, now=NAIVE_NOW) is True


def test_future_timestamp_is_recent():
    ts = NAIVE_NOW + timedelta(days=1)
    assert is_recent(ts, 30, now=NAIVE_NOW) is True
    assert is_stale(ts, 30, now=NAIVE_NOW) is False


def test_offsets_are_normalised_before_compare():
    ts = datetime(2026, 11, 23, 10, 0, tzinfo=timezone(timedelta(hours=3)))  # 07:00 UTC
    assert is_recent(ts, 1, now=datetime(2026, 11, 23, 8, 0)) is True
    assert is_stale(ts, 1, now=datetime(2026, 11, 23, 8, 0)) is False


def test_none_is_neither_recent_nor_stale():
    assert is_recent(None, 30) is False
    assert is_stale(None, 30) is False


def test_default_now_is_utcnow():
    assert is_recent(utcnow() - timedelta(days=1), 30) is True
    assert is_stale(utcnow() - timedelta(days=31), 30) is True
