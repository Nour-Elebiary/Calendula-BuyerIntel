"""One clock tests (04_M9 s4.1, s10.5): naive UTC in the database, Cairo time on screen.

`to_local` is exercised against both Cairo offsets because Egypt observes DST
again from 2023 on, and the `tzdata` wheel must work on Windows.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfoNotFoundError

import pytest

from buyerintel.timeutil import as_utc, to_local, utcnow


def test_utcnow_returns_naive_utc():
    before = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    value = utcnow()
    after = datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=1)
    assert value.tzinfo is None
    assert before <= value <= after


def test_as_utc_none_stays_none():
    assert as_utc(None) is None


def test_as_utc_keeps_naive_value_and_treats_it_as_utc():
    value = datetime(2026, 11, 23, 10, 30)
    assert as_utc(value) == datetime(2026, 11, 23, 10, 30)
    assert as_utc(value).tzinfo is None


def test_as_utc_strips_utc_tzinfo():
    value = datetime(2026, 11, 23, 10, 30, tzinfo=UTC)
    assert as_utc(value) == datetime(2026, 11, 23, 10, 30)
    assert as_utc(value).tzinfo is None


def test_as_utc_converts_positive_offset():
    value = datetime(2026, 11, 23, 10, 30, tzinfo=timezone(timedelta(hours=3)))
    assert as_utc(value) == datetime(2026, 11, 23, 7, 30)


def test_as_utc_converts_negative_offset():
    value = datetime(2026, 11, 23, 10, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert as_utc(value) == datetime(2026, 11, 23, 15, 30)


def test_as_utc_does_not_mutate_the_argument():
    value = datetime(2026, 11, 23, 10, 30, tzinfo=UTC)
    as_utc(value)
    assert value.tzinfo is UTC


def test_as_utc_rejects_a_non_datetime():
    with pytest.raises(TypeError):
        as_utc("2026-11-23T10:30:00")  # type: ignore[arg-type]


def test_to_local_naive_utc_winter_is_cairo_plus_two():
    got = to_local(datetime(2026, 1, 15, 0, 0))
    assert isinstance(got.tzinfo, object)
    assert got.utcoffset() == timedelta(hours=2)
    assert (got.year, got.month, got.day, got.hour) == (2026, 1, 15, 2)
    assert got.astimezone(UTC).replace(tzinfo=None) == datetime(2026, 1, 15, 0, 0)


def test_to_local_naive_utc_summer_is_cairo_plus_three():
    got = to_local(datetime(2026, 7, 15, 0, 0))
    assert got.utcoffset() == timedelta(hours=3)
    assert (got.year, got.month, got.day, got.hour) == (2026, 7, 15, 3)


def test_to_local_converts_an_aware_value_by_instant():
    value = datetime(2026, 1, 15, 10, 0, tzinfo=timezone(timedelta(hours=3)))  # 07:00 UTC
    got = to_local(value)
    assert got.utcoffset() == timedelta(hours=2)
    assert (got.hour, got.minute) == (9, 0)


def test_to_local_accepts_an_explicit_zone():
    got = to_local(datetime(2026, 1, 15, 0, 0), tz="UTC")
    assert got.utcoffset() == timedelta(0)
    assert got.hour == 0


def test_to_local_rejects_an_unknown_zone():
    with pytest.raises(ZoneInfoNotFoundError):
        to_local(datetime(2026, 1, 15, 0, 0), tz="Not/AZone")
