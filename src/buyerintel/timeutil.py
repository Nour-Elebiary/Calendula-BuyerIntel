"""One clock for the whole system (04_M9 s4.1, s10.5, hard rule 10).

The database stores **naive UTC** datetimes (existing convention, DECISIONS
2026-11-16). This module is the only place allowed to produce or convert one:

- ``utcnow()`` is the only "now" in new code; always naive UTC.
- ``as_utc()`` accepts naive (assumed UTC) or aware values and returns naive
  UTC, so callers never compare a naive value with an aware one (bug B2).
- ``to_local()`` turns a stored value into Cairo wall-clock time for display;
  it returns an aware datetime in the requested zone.
"""
from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

DEFAULT_TZ = "Africa/Cairo"


def utcnow() -> datetime:
    """Current UTC time, naive (the representation SQLite stores)."""
    return datetime.now(UTC).replace(tzinfo=None)


def as_utc(dt: datetime | None) -> datetime | None:
    """Return ``dt`` as naive UTC; a naive input is assumed to already be UTC."""
    if dt is None:
        return None
    if not isinstance(dt, datetime):
        raise TypeError(f"as_utc expected datetime or None, got {type(dt).__name__}")
    if dt.tzinfo is None or dt.utcoffset() is None:
        return dt
    return dt.astimezone(UTC).replace(tzinfo=None)


def to_local(dt: datetime, tz: str = DEFAULT_TZ) -> datetime:
    """Convert a stored (naive UTC) or aware datetime to ``tz``; returns aware."""
    utc = as_utc(dt)
    if utc is None:
        raise TypeError("to_local expected a datetime, got None")
    return utc.replace(tzinfo=UTC).astimezone(ZoneInfo(tz))
