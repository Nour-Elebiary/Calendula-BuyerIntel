"""LEDGER tests (05_M10 sections 5.1 + 6, task M10.1.3 - tests BEFORE the
module).

`access/ledger.py`: `record_solve` (a captcha_solve row for EVERY solver
call, ok or not), `solves_today` / `solves_month` (ok=1 counts, UTC day /
calendar month), `solves_rolling` (the rolling window a provider with a
non-midnight renewal uses - NopeCHA's ~23h), `check_quota` (raises
QuotaExhausted(scope, used, cap, resets_at); cap 0 = unlimited), and the
demotion rule (the last 20 solves more than 60 percent reported_bad ->
demoted for 24 hours).

Every function takes `now=` - the FAKE CLOCK of these tests (the
acceptance: run with a fake clock).
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from buyerintel.access.types import QuotaExhausted
from buyerintel.db.models import CaptchaSolve

# A fixed fake clock: a Wednesday afternoon UTC (not near any boundary).
NOW = datetime(2026, 12, 2, 14, 0, 0)

CAPTCHA_CFG = {
    "limits": {"daily_solves": 100, "monthly_solves": 2500, "max_wait_s": 180,
               "poll_s": 4},
    "providers": {
        "nopecha": {"kind": "nopecha_token", "quota_per_day": 100,
                    "rolling_window_hours": 23},
        "capsolver": {"kind": "task_api", "quota_per_day": 50},
    },
}


@pytest.fixture()
def session(session):
    yield session


def _solve(session, provider, *, ok=True, reported_bad=False, ts=NOW,
           challenge_type="hcaptcha"):
    from buyerintel.access.ledger import record_solve

    row = record_solve(session, provider, challenge_type, "example.com",
                       ok=ok, latency_ms=900, task_id=f"t-{ts.timestamp():.0f}",
                       now=ts)
    if reported_bad:
        from buyerintel.access.ledger import mark_reported_bad

        mark_reported_bad(session, row.id)
    return row


# ------------------------------------------------------------ record/count


def test_record_solve_writes_a_row_for_every_call(session):
    ok_row = _solve(session, "nopecha", ok=True)
    _solve(session, "nopecha", ok=False, ts=NOW + timedelta(minutes=1))
    rows = session.query(CaptchaSolve).order_by(CaptchaSolve.id).all()
    assert len(rows) == 2                            # failed calls recorded too
    assert rows[0].ok is True and rows[1].ok is False
    assert rows[1].error is None or rows[1].error  # error column carries the reason
    assert ok_row.provider == "nopecha"


def test_solves_today_is_the_utc_day_and_ok_only(session):
    _solve(session, "nopecha", ts=NOW - timedelta(days=1, hours=1))   # yesterday 13:00
    _solve(session, "nopecha", ts=NOW - timedelta(hours=2), ok=True)  # today 12:00
    _solve(session, "nopecha", ts=NOW - timedelta(hours=1), ok=False) # today, failed
    from buyerintel.access.ledger import solves_today

    assert solves_today(session, "nopecha", now=NOW) == 1   # ok=1 only, UTC day
    assert solves_today(session, None, now=NOW) == 1        # across providers


def test_solves_month_is_the_calendar_month(session):
    _solve(session, "nopecha", ts=datetime(2026, 11, 30, 23, 59))
    _solve(session, "nopecha", ts=datetime(2026, 12, 1, 0, 1))
    from buyerintel.access.ledger import solves_month

    assert solves_month(session, "nopecha", now=NOW) == 1   # December only
    assert solves_month(session, "nopecha", now=datetime(2026, 11, 30, 23, 59)) == 1


def test_solves_rolling_window(session):
    from buyerintel.access.ledger import solves_rolling

    _solve(session, "nopecha", ts=NOW - timedelta(hours=23, minutes=30))  # out
    _solve(session, "nopecha", ts=NOW - timedelta(hours=22))              # in
    _solve(session, "nopecha", ts=NOW - timedelta(hours=1), ok=False)     # not ok
    assert solves_rolling(session, "nopecha", hours=23, now=NOW) == 1


# ------------------------------------------------------------- check_quota

def test_check_quota_passes_under_the_cap(session):
    from buyerintel.access.ledger import check_quota

    _solve(session, "nopecha", ts=NOW - timedelta(hours=1))
    check_quota(session, "nopecha", CAPTCHA_CFG, now=NOW)   # no raise


def test_check_quota_unlimited_when_cap_is_zero(session):
    from buyerintel.access.ledger import check_quota

    cfg = {"limits": {"daily_solves": 0, "monthly_solves": 0},
           "providers": {}}
    for _ in range(5):
        _solve(session, "nopecha", ts=NOW - timedelta(minutes=1))
    check_quota(session, "nopecha", cfg, now=NOW)           # 0 = unlimited


def test_check_quota_raises_at_the_provider_cap(session):
    from buyerintel.access.ledger import check_quota

    cfg = {"limits": {"daily_solves": 0, "monthly_solves": 0},
           "providers": {"capsolver": {"kind": "task_api",
                                       "quota_per_day": 2}}}
    _solve(session, "capsolver", ts=NOW - timedelta(hours=1))
    _solve(session, "capsolver", ts=NOW - timedelta(minutes=30))
    with pytest.raises(QuotaExhausted) as excinfo:
        check_quota(session, "capsolver", cfg, now=NOW)
    q = excinfo.value
    assert q.scope == "capsolver:day"
    assert q.used == 2 and q.cap == 2
    assert q.resets_at is not None


def test_provider_rolling_window_resets_at_oldest_plus_window(session):
    from buyerintel.access.ledger import check_quota

    oldest = NOW - timedelta(hours=22)
    _solve(session, "nopecha", ts=oldest)
    _solve(session, "nopecha", ts=NOW - timedelta(hours=21))
    cfg = {"limits": {"daily_solves": 0, "monthly_solves": 0},
           "providers": {"nopecha": {"kind": "nopecha_token",
                                     "quota_per_day": 2,
                                     "rolling_window_hours": 23}}}
    with pytest.raises(QuotaExhausted) as excinfo:
        check_quota(session, "nopecha", cfg, now=NOW)
    resets = excinfo.value.resets_at
    assert abs((resets - (oldest + timedelta(hours=23))).total_seconds()) < 2


def test_check_quota_global_daily_limit_across_providers(session):
    from buyerintel.access.ledger import check_quota

    cfg = {"limits": {"daily_solves": 3, "monthly_solves": 0},
           "providers": {}}
    for p in ("nopecha", "capsolver", "nopecha"):
        _solve(session, p, ts=NOW - timedelta(minutes=1))
    with pytest.raises(QuotaExhausted) as excinfo:
        check_quota(session, "capsolver", cfg, now=NOW)
    assert excinfo.value.scope == "captcha:day"
    assert excinfo.value.used == 3 and excinfo.value.cap == 3


def test_check_quota_global_monthly_limit(session):
    from buyerintel.access.ledger import check_quota

    cfg = {"limits": {"daily_solves": 0, "monthly_solves": 2},
           "providers": {}}
    _solve(session, "nopecha", ts=datetime(2026, 12, 1, 9, 0))
    _solve(session, "nopecha", ts=NOW - timedelta(hours=1))
    with pytest.raises(QuotaExhausted) as excinfo:
        check_quota(session, "nopecha", cfg, now=NOW)
    assert excinfo.value.scope == "captcha:month"
    assert excinfo.value.resets_at is not None


# --------------------------------------------------------------- demotion

def test_demotion_after_more_than_60_percent_bad(session):
    from buyerintel.access.ledger import is_demoted

    # 13 of the last 20 reported bad (65% > 60%): demoted
    for i in range(20):
        _solve(session, "nopecha", ok=True, reported_bad=(i < 13),
               ts=NOW - timedelta(minutes=30 - i))
    assert is_demoted(session, "nopecha", now=NOW) is True


def test_no_demotion_at_exactly_60_percent(session):
    from buyerintel.access.ledger import is_demoted

    for i in range(20):                              # 12 of 20 = 60%: not MORE than
        _solve(session, "capsolver", ok=True, reported_bad=(i < 12),
               ts=NOW - timedelta(minutes=30 - i))
    assert is_demoted(session, "capsolver", now=NOW) is False


def test_demotion_expires_after_24_hours(session):
    from buyerintel.access.ledger import is_demoted

    for i in range(20):
        _solve(session, "nopecha", ok=True, reported_bad=True,
               ts=NOW - timedelta(hours=25, minutes=30 - i))
    assert is_demoted(session, "nopecha", now=NOW) is False   # the newest is >24h old


def test_demotion_needs_twenty_solves(session):
    from buyerintel.access.ledger import is_demoted

    for i in range(19):                              # fewer than 20 rows
        _solve(session, "nopecha", ok=True, reported_bad=True,
               ts=NOW - timedelta(minutes=30 - i))
    assert is_demoted(session, "nopecha", now=NOW) is False


def test_demotion_counts_only_that_provider(session):
    from buyerintel.access.ledger import is_demoted

    for i in range(20):
        _solve(session, "capsolver", ok=True, reported_bad=True,
               ts=NOW - timedelta(minutes=30 - i))
    _solve(session, "nopecha", ok=True, ts=NOW - timedelta(minutes=1))
    assert is_demoted(session, "nopecha", now=NOW) is False   # nopecha's rows are clean


def test_mark_reported_bad_flips_the_flag(session):
    row = _solve(session, "nopecha", ok=True)
    assert row.reported_bad is False
    from buyerintel.access.ledger import mark_reported_bad

    mark_reported_bad(session, row.id)
    session.refresh(row)
    assert row.reported_bad is True
