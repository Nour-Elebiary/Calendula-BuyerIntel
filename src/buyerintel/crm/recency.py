"""Recency filters for the Companies page (04_M9 s2.7 B2).

SQLite returns naive datetimes while ``datetime.now(timezone.utc)`` is aware;
comparing the two raised ``TypeError: can't compare offset-naive and
offset-aware datetimes``. Both helpers normalise every input through
``timeutil.as_utc`` first, so any mix of naive and aware values is safe.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from buyerintel.timeutil import as_utc, utcnow


def _reference(now: datetime | None) -> datetime:
    """Return ``now`` as naive UTC, defaulting to the current UTC time."""
    value = as_utc(now)
    return utcnow() if value is None else value


def is_recent(ts: datetime | None, days: float, *, now: datetime | None = None) -> bool:
    """True when ``ts`` is inside the last ``days`` days (cutoff inclusive)."""
    value = as_utc(ts)
    if value is None:
        return False
    return value >= _reference(now) - timedelta(days=days)


def is_stale(ts: datetime | None, days: float, *, now: datetime | None = None) -> bool:
    """True when ``ts`` is older than ``days`` days (``is_recent`` complement)."""
    value = as_utc(ts)
    if value is None:
        return False
    return value < _reference(now) - timedelta(days=days)
