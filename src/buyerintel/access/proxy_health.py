"""access/proxy_health.py - proxy health checks (05_M10 section 7.2, task
M10.2.2).

On load, every `health.interval_s`, and on demand through `proxy-test`,
each proxy is checked: `httpx.get(check_url, proxy=<raw url>,
timeout=<health.timeout_s>)` - the `proxy=` kwarg name verified by
inspect for httpx 0.28.1. Expecting status 200 or 204.

- ok: `latency_ms_ema` + `last_checked`/`last_ok` updated, success_ema
  rises by 0.1 * (1 - ema), fail_streak cleared. A passing check REVIVES
  a quarantined or dead proxy (7.4: they are re-tested by the health
  loop).
- network failure: success_ema lowered by 0.2 * ema, fail_streak up;
  THREE consecutive failures quarantine the proxy for 30 minutes (reason
  'network'); TEN mark it `dead` (until the file or health check
  revives it).
- TLS verification error (an ssl.SSLCertVerificationError anywhere in
  the cause chain - a proxy that intercepts HTTPS): quarantine
  IMMEDIATELY with reason 'tls_untrusted'.
- `verify` is NEVER disabled (never set to False through a proxy; a TLS
  error quarantines, it never removes trust) - gated by a test that
  greps the source.

Country (7.2): by tag only (the `country` column the file's `country=`
tag fills). `geo_check_url` is NOT defined in config/access.yaml and its
response format has no live capture (rule A4) - `resolve_country` is a
documented no-op for untagged proxies until a capture exists.

The raw URL comes from `access.proxies.get_raw_url` (memory only - rule
A3); nothing here logs it.
"""
from __future__ import annotations

import logging
import ssl
from dataclasses import dataclass
from datetime import datetime

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.access.proxies import get_raw_url
from buyerintel.db.models import Proxy
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

NETWORK_QUARANTINE_STREAK = 3   # 7.4: three network failures in a row
DEAD_STREAK = 10                # 7.4: ten mark it dead
NETWORK_QUARANTINE_MINUTES = 30
EMA_UP = 0.1                    # ok: ema += 0.1 * (1 - ema)
EMA_DOWN = 0.2                  # network failure: ema -= 0.2 * ema


@dataclass
class HealthResult:
    url_hash: str
    ok: bool
    outcome: str          # ok | network | tls_untrusted
    status_code: int | None
    latency_ms: int | None
    note: str


def _http_get(url: str, *, proxy: str, timeout: float) -> httpx.Response:
    """One indirection point so tests can simulate a TLS failure. NEVER
    disables certificate verification through a proxy (7.2)."""
    return httpx.get(url, proxy=proxy, timeout=timeout)


def _is_tls_verification_error(exc: BaseException) -> bool:
    """A certificate-verification failure anywhere in the cause chain:
    a proxy that intercepts HTTPS presents a certificate this system does
    not trust."""
    seen = 0
    current: BaseException | None = exc
    while current is not None and seen < 5:
        if isinstance(current, ssl.SSLCertVerificationError):
            return True
        if "certificate verify failed" in str(current).lower():
            return True
        current = current.__cause__ or current.__context__
        seen += 1
    return False


def _apply_ok(session: Session, row: Proxy, *, latency_ms: int,
              now: datetime) -> None:
    """7.4's ok feedback: ema up, streak cleared, counters refreshed. A
    passing check revives a quarantined or dead proxy."""
    old = row.success_ema if row.success_ema is not None else 0.5
    row.success_ema = min(1.0, old + EMA_UP * (1.0 - old))
    row.fail_streak = 0
    old_ms = row.latency_ms_ema
    row.latency_ms_ema = (latency_ms if old_ms is None
                          else int(0.7 * old_ms + 0.3 * latency_ms))
    row.last_ok = now
    row.last_checked = now
    row.last_used = now
    if row.status in ("quarantined", "dead"):
        row.status = "active"
        row.quarantine_reason = None
        log.info("proxy %s revived by a passing health check", row.url_hash[:8])


def _apply_network_failure(session: Session, row: Proxy, *,
                           now: datetime) -> None:
    """7.4's network feedback: ema down, fail_streak up; three in a row
    quarantine 30 minutes (reason 'network'), ten mark it dead."""
    old = row.success_ema if row.success_ema is not None else 0.5
    row.success_ema = max(0.0, old - EMA_DOWN * old)
    row.fail_streak = (row.fail_streak or 0) + 1
    row.last_checked = now
    if row.fail_streak >= DEAD_STREAK:
        row.status = "dead"
        row.quarantine_reason = "network"
    elif row.fail_streak >= NETWORK_QUARANTINE_STREAK:
        row.status = "quarantined"
        row.quarantine_reason = "network"
        row.last_checked = now


def check_proxy(session: Session, row: Proxy, *, check_url: str,
                timeout_s: float = 15.0, tls_check: bool = True,
                now: datetime | None = None) -> HealthResult:
    """One health check through one proxy (7.2). Status 200/204 within
    timeout_s is ok. Commits."""
    now = now if now is not None else utcnow()
    raw = get_raw_url(row.url_hash)
    if raw is None:
        # no raw URL in memory (a restart before the file was re-read):
        # a technical skip, logged - the check cannot run
        log.warning("proxy %s has no raw URL in memory - health check skipped",
                    row.url_hash[:8])
        return HealthResult(url_hash=row.url_hash, ok=False,
                            outcome="network", status_code=None,
                            latency_ms=None, note="no raw url in memory")
    started = utcnow()
    try:
        response = _http_get(check_url, proxy=raw, timeout=timeout_s)
    except httpx.HTTPError as exc:
        latency = int((utcnow() - started).total_seconds() * 1000)
        if tls_check and _is_tls_verification_error(exc):
            row.status = "quarantined"
            row.quarantine_reason = "tls_untrusted"
            row.last_checked = now
            session.commit()
            log.warning("proxy %s quarantined: TLS verification failed (%s)",
                        row.url_hash[:8], type(exc).__name__)
            return HealthResult(url_hash=row.url_hash, ok=False,
                                outcome="tls_untrusted", status_code=None,
                                latency_ms=latency,
                                note=f"tls: {type(exc).__name__}")
        _apply_network_failure(session, row, now=now)
        session.commit()
        return HealthResult(url_hash=row.url_hash, ok=False,
                            outcome="network", status_code=None,
                            latency_ms=latency,
                            note=f"{type(exc).__name__}")
    latency = int((utcnow() - started).total_seconds() * 1000)
    if response.status_code in (200, 204):
        _apply_ok(session, row, latency_ms=latency, now=now)
        session.commit()
        return HealthResult(url_hash=row.url_hash, ok=True, outcome="ok",
                            status_code=response.status_code,
                            latency_ms=latency, note="")
    # a non-200/204 answer is a failed check (7.2: expecting 200 or 204)
    _apply_network_failure(session, row, now=now)
    session.commit()
    return HealthResult(url_hash=row.url_hash, ok=False, outcome="network",
                        status_code=response.status_code, latency_ms=latency,
                        note=f"status {response.status_code}")


def check_all(session: Session, *, check_url: str, timeout_s: float = 15.0,
              tls_check: bool = True, limit: int | None = None,
              now: datetime | None = None) -> dict:
    """Sweep every proxy (active, quarantined and dead - the loop
    revives); return {'checked': n, 'ok': n, 'network': n,
    'tls_untrusted': n}. Commits via check_proxy."""
    rows = session.scalars(select(Proxy).order_by(Proxy.id)).all()
    if limit is not None:
        rows = rows[:limit]
    stats = {"checked": 0, "ok": 0, "network": 0, "tls_untrusted": 0}
    for row in rows:
        result = check_proxy(session, row, check_url=check_url,
                             timeout_s=timeout_s, tls_check=tls_check,
                             now=now)
        stats["checked"] += 1
        stats[result.outcome] = stats.get(result.outcome, 0) + 1
    return stats


def resolve_country(session: Session, row: Proxy, *, geo_check_url: str | None,
                    now: datetime | None = None) -> str | None:
    """The exit country: by TAG only (the `country` column the file's
    `country=` tag fills). `geo_check_url` (section 7.2's optional
    through-the-proxy lookup) is NOT defined in config/access.yaml and
    its response format has no live capture (rule A4) - an untagged
    proxy with a configured geo_check_url is logged and left untagged
    until a capture exists; nothing calls the network here."""
    if row.country:
        return row.country
    if geo_check_url:
        log.info("proxy %s has no country tag; geo_check_url is configured "
                 "but has no live-captured response format (rule A4) - "
                 "left untagged", row.url_hash[:8])
    return None
