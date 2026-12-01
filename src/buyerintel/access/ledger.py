"""access/ledger.py - the quota ledger (05_M10 sections 5.1 + 6, task
M10.1.3).

The owner uses free tiers, so the ledger counts SOLVES, not dollars (no
cost column by design; if a paid provider is ever added, add a nullable
cost column in a NEW migration - 04_M9 s4).

- `record_solve`: a `captcha_solve` row for EVERY solver call, successful
  or not.
- `solves_today` / `solves_month`: ok=1 counts per UTC day / calendar
  month (per provider or across all).
- `solves_rolling`: ok=1 count in the last N hours - the window for a
  provider whose free credits renew on a non-midnight schedule (NopeCHA
  renews about every 23 hours; the window is the provider config's
  `rolling_window_hours`, seeded 23 in config/access.yaml and re-verified
  against NopeCHA's documentation in task M10.4.4).
- `check_quota`: raises `QuotaExhausted(scope, used, cap, resets_at)`
  when the NEXT solve would exceed a cap; cap 0 (or absent) = unlimited.
  Order: the global daily limit, the global monthly limit, then the
  provider's own. QuotaExhausted is a routing signal, not a failure (the
  chain moves to the next provider; the caller defers per S3 when none is
  left).
- `is_demoted` / `mark_reported_bad`: a provider whose last 20 solves
  were MORE than 60 percent reported_bad is demoted for 24 hours (from
  its newest solve).

Every function takes `now=` (default `timeutil.utcnow()`) so tests run a
fake clock. All datetimes are naive UTC (04_M9 rule 10).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import select

from buyerintel.access.types import QuotaExhausted
from buyerintel.db.models import CaptchaSolve
from buyerintel.timeutil import utcnow

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

DEMOTION_WINDOW = 20          # "whose LAST 20 solves"
DEMOTION_BAD_RATIO = 0.6      # "more than 60 percent bad"
DEMOTION_HOURS = 24           # "demoted for 24 hours"


def _utc_day_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def _utc_month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def record_solve(session: Session, provider: str, challenge_type: str,
                 host: str, *, ok: bool, latency_ms: int | None = None,
                 task_id: str | None = None, error: str | None = None,
                 now: datetime | None = None) -> CaptchaSolve:
    """Write a captcha_solve row for one solver call (every call, ok or
    not). Commits."""
    row = CaptchaSolve(
        ts=now if now is not None else utcnow(),
        provider=provider, challenge_type=challenge_type, host=host,
        ok=ok, latency_ms=latency_ms, task_id=task_id,
        error=(error[:300] if error else None), reported_bad=False)
    session.add(row)
    session.commit()
    return row


def mark_reported_bad(session: Session, solve_id: int) -> None:
    """The site rejected the token: set `reported_bad` on the solve row
    (feeds the demotion rule). Commits."""
    row = session.get(CaptchaSolve, solve_id)
    if row is not None:
        row.reported_bad = True
        session.commit()


def _ok_count(session, provider: str | None, *filters) -> int:
    stmt = select(CaptchaSolve).where(CaptchaSolve.ok.is_(True), *filters)
    if provider is not None:
        stmt = stmt.where(CaptchaSolve.provider == provider)
    return len(session.scalars(stmt).all())


def solves_today(session: Session, provider: str | None = None, *,
                 now: datetime | None = None) -> int:
    """Successful solves in the UTC day containing `now` (up to `now`)."""
    now = now if now is not None else utcnow()
    start, _ = _utc_day_bounds(now)
    return _ok_count(session, provider,
                     CaptchaSolve.ts >= start, CaptchaSolve.ts <= now)


def solves_month(session: Session, provider: str | None = None, *,
                 now: datetime | None = None) -> int:
    """Successful solves in the calendar month containing `now` (up to
    `now`)."""
    now = now if now is not None else utcnow()
    start = _utc_month_start(now)
    return _ok_count(session, provider,
                     CaptchaSolve.ts >= start, CaptchaSolve.ts <= now)


def solves_rolling(session: Session, provider: str, *, hours: float = 23,
                   now: datetime | None = None) -> int:
    """Successful solves in the last `hours` hours (a provider with a
    rolling renewal window - NopeCHA's ~23h)."""
    now = now if now is not None else utcnow()
    return _ok_count(session, provider,
                     CaptchaSolve.ts >= now - timedelta(hours=hours),
                     CaptchaSolve.ts <= now)


def _rolling_resets_at(session: Session, provider: str, cap_hours: float,
                       now: datetime) -> datetime:
    """The rolling window ends when its OLDEST successful solve ages out:
    oldest + window hours (now when the window is empty)."""
    oldest = session.scalar(
        select(CaptchaSolve.ts)
        .where(CaptchaSolve.provider == provider, CaptchaSolve.ok.is_(True),
               CaptchaSolve.ts >= now - timedelta(hours=cap_hours))
        .order_by(CaptchaSolve.ts)
        .limit(1))
    return (oldest + timedelta(hours=cap_hours)) if oldest is not None else now


def check_quota(session: Session, provider: str, captcha_cfg: dict, *,
                now: datetime | None = None) -> None:
    """Raise `QuotaExhausted` when the NEXT solve would exceed a cap.

    `captcha_cfg` is config/access.yaml's `captcha` block (a dict; the
    pydantic model's dump works too). Checks, in order: the global
    `limits.daily_solves` (scope 'captcha:day'), `limits.monthly_solves`
    (scope 'captcha:month'), then the provider's own `quota_per_day`
    (scope '<provider>:day') over its rolling window when
    `rolling_window_hours` is set, else the UTC day. A cap of 0 (or
    absent) means unlimited; a provider with no config entry is not
    provider-limited.
    """
    now = now if now is not None else utcnow()
    limits = captcha_cfg.get("limits") or {}
    providers = captcha_cfg.get("providers") or {}
    pcfg = providers.get(provider) or {}

    daily_cap = int(limits.get("daily_solves") or 0)
    if daily_cap > 0:
        used = solves_today(session, None, now=now)
        if used >= daily_cap:
            _, next_day = _utc_day_bounds(now)
            raise QuotaExhausted("captcha:day", used, daily_cap, next_day)

    monthly_cap = int(limits.get("monthly_solves") or 0)
    if monthly_cap > 0:
        used = solves_month(session, None, now=now)
        if used >= monthly_cap:
            next_month = (_utc_month_start(now) + timedelta(days=32)
                          ).replace(day=1)
            raise QuotaExhausted("captcha:month", used, monthly_cap, next_month)

    provider_cap = int(pcfg.get("quota_per_day") or 0)
    if provider_cap > 0:
        window = pcfg.get("rolling_window_hours")
        if window:
            used = solves_rolling(session, provider, hours=window, now=now)
            if used >= provider_cap:
                resets_at = _rolling_resets_at(session, provider, window, now)
                raise QuotaExhausted(f"{provider}:day", used, provider_cap,
                                     resets_at)
        else:
            used = solves_today(session, provider, now=now)
            if used >= provider_cap:
                _, next_day = _utc_day_bounds(now)
                raise QuotaExhausted(f"{provider}:day", used, provider_cap,
                                     next_day)


def is_demoted(session: Session, provider: str, *,
               window: int = DEMOTION_WINDOW,
               bad_ratio: float = DEMOTION_BAD_RATIO,
               demote_hours: float = DEMOTION_HOURS,
               now: datetime | None = None) -> bool:
    """True while the provider is demoted (section 6): its LAST `window`
    solves were MORE than `bad_ratio` reported_bad, and its newest solve
    is within `demote_hours` of `now` (the demotion runs 24 hours from
    the most recent evidence; a new solve shifts the window, so one
    accepted solve starts repairing the ratio)."""
    now = now if now is not None else utcnow()
    rows = session.scalars(
        select(CaptchaSolve)
        .where(CaptchaSolve.provider == provider)
        .order_by(CaptchaSolve.ts.desc(), CaptchaSolve.id.desc())
        .limit(window)).all()
    if len(rows) < window:
        return False
    if rows[0].ts is None or now - rows[0].ts > timedelta(hours=demote_hours):
        return False
    bad = sum(1 for r in rows if r.reported_bad)
    return bad > bad_ratio * window
