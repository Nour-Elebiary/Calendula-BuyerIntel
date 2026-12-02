"""access/selection.py - proxy selection (05_M10 section 7.3, task
M10.2.3).

`ProxySelector(session, config).choose(host, *, country=None,
exclude=(), session_key=None, now=)` - section 7.3's signature exactly.

1. Policy. `mode: direct` returns None. `per_host[host]` of `pool`
   forces a proxy, `direct` forces None. In `auto`, return None for
   hosts that have had no block in the last 24 hours and are not listed
   in `per_host`; otherwise use the pool. If the pool is empty, return
   None and log `no_proxy_available` (a technical skip shown in the UI).
2. Candidates. `status = 'active'`, not cooling for this host
   (`proxy_host_state.cooling_until`), not in `exclude`, and matching
   `country` when one is requested (if none match, take any and log
   `country_fallback`).
3. Stickiness. If `session_key` has an active binding (fewer than
   `sticky.requests` requests and younger than `sticky.minutes`), return
   the bound proxy. Searches and Maps scrolling must pass a
   `session_key` so the whole operation keeps one exit IP.
4. Weighted pick. Weight = `max(0.05, success_ema) ** 2` divided by
   `max(1, latency_s)`, ties broken by least recently used. Record the
   binding.

'Had a block in the last 24 hours': an access_attempt row for the host
with a blocking outcome class (rate_limited, geo_block, js_shell,
challenge_*, hard_block) within the window - the conservative reading;
the access client (section 10) writes those rows after every attempt.

The sticky bindings live in an in-memory registry keyed by session_key
(section 6 defines NO binding table; migrations are add-tables-only per
04_M9 section 4, and a binding younger than `sticky.minutes` = 10 with
at most `sticky.requests` = 25 uses is worth no schema). Logged in
docs/DECISIONS.md. Nothing here ever logs a proxy URL - ids and the
masked display only.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buyerintel.access.config import AccessConfig
from buyerintel.access.proxy_health import (
    DEAD_STREAK,
    EMA_DOWN,
    EMA_UP,
    NETWORK_QUARANTINE_STREAK,
)
from buyerintel.db.models import AccessAttempt, Proxy, ProxyHostState
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

BLOCK_WINDOW_HOURS = 24     # 7.3.1: no block in the last 24 hours

# 7.3.1's "had a block": the blocking outcome classes of section 4.2's
# table (ok, network, not_found and consent_wall are not blocks; consent
# walls are solved, network is transient, not_found is permanent)
BLOCKING_OUTCOMES = (
    "rate_limited", "geo_block", "js_shell", "challenge_cloudflare",
    "challenge_captcha", "challenge_unknown", "hard_block",
)

# 7.4: 'hard_block and challenge outcomes set cooldown_s.hard_block'
CHALLENGE_OUTCOMES = ("challenge_cloudflare", "challenge_captcha",
                      "challenge_unknown")

# S6: monthly megabytes per tag; decimal megabytes (1 MB = 1,000,000
# bytes - the provider-style unit; a bigger unit would silently overspend)
BYTES_PER_MB = 1_000_000

# the in-memory sticky-binding registry (7.3.3/7.3.4); section 6 defines
# no binding table, so a process restart drops the bindings - they are
# worth at most sticky.minutes = 10 of continuity
_BINDINGS: dict[str, dict] = {}


def clear_bindings() -> None:
    """Drop every in-memory sticky binding (tests; a process restart has
    the same effect)."""
    _BINDINGS.clear()


def get_binding(session_key: str) -> dict | None:
    """The raw binding dict for one session_key (or None) - the public
    read so tests can assert the binding was recorded."""
    return _BINDINGS.get(session_key)


def _had_block(session: Session, host: str, *, now: datetime) -> bool:
    """7.3.1's 'had a block in the last 24 hours': a blocking outcome for
    this host on any access_attempt within the window."""
    since = now - timedelta(hours=BLOCK_WINDOW_HOURS)
    row = session.scalars(
        select(AccessAttempt.id).where(
            AccessAttempt.host == host,
            AccessAttempt.ts >= since,
            AccessAttempt.outcome.in_(BLOCKING_OUTCOMES),
        ).limit(1)).first()
    return row is not None


def _upsert_host_state(session: Session, proxy_id: int, host: str) -> ProxyHostState:
    """The (proxy, host) counter row (7.4's oks / fails / cooling_until)."""
    row = session.query(ProxyHostState).filter_by(proxy_id=proxy_id,
                                                  host=host).one_or_none()
    if row is None:
        row = ProxyHostState(proxy_id=proxy_id, host=host, oks=0, fails=0)
        session.add(row)
    return row


def report(session: Session, proxy: Proxy, host: str, outcome,
           *, cooldown_s: dict | None, now: datetime | None = None) -> str:
    """7.4's feedback after every attempt: `report(proxy, host, outcome)`.
    ok raises success_ema by 0.1*(1-ema), clears fail_streak, increments
    oks; rate_limited sets cooling_until = now + cooldown_s.rate_limited
    for THAT host and increments fails; hard_block and challenge outcomes
    set cooldown_s.hard_block; network lowers success_ema by 0.2*ema and
    increments fail_streak. Three network failures in a row quarantine
    the proxy for 30 minutes (reason 'network'); ten mark it dead until
    the file or health check revives it. The ema numbers are imported
    from access.proxy_health - one source for section 7.4's constants.
    Outcomes that say nothing about the proxy (geo_block, js_shell,
    consent_wall, not_found) are ignored. Returns the applied feedback
    name ('ok', 'rate_limited', the outcome, 'network' or 'ignored').
    Never logs a proxy URL."""
    now = now if now is not None else utcnow()
    cooldown_s = cooldown_s or {}
    outcome = outcome if isinstance(outcome, str) else str(outcome.value)

    if outcome == "ok":
        ema = proxy.success_ema if proxy.success_ema is not None else 0.5
        proxy.success_ema = min(1.0, ema + EMA_UP * (1.0 - ema))
        proxy.fail_streak = 0
        proxy.last_ok = now
        hs = _upsert_host_state(session, proxy.id, host)
        hs.oks = (hs.oks or 0) + 1
        session.commit()
        return "ok"
    if outcome == "rate_limited":
        hs = _upsert_host_state(session, proxy.id, host)
        hs.cooling_until = now + timedelta(
            seconds=cooldown_s.get("rate_limited", 600))
        hs.fails = (hs.fails or 0) + 1
        session.commit()
        log.info("proxy %s rate_limited on host %s - cooling until %s",
                 proxy.url_hash[:8], host, hs.cooling_until)
        return "rate_limited"
    if outcome == "hard_block" or outcome in CHALLENGE_OUTCOMES:
        hs = _upsert_host_state(session, proxy.id, host)
        hs.cooling_until = now + timedelta(
            seconds=cooldown_s.get("hard_block", 1800))
        hs.fails = (hs.fails or 0) + 1
        session.commit()
        log.info("proxy %s %s on host %s - cooling until %s",
                 proxy.url_hash[:8], outcome, host, hs.cooling_until)
        return outcome
    if outcome == "network":
        ema = proxy.success_ema if proxy.success_ema is not None else 0.5
        proxy.success_ema = max(0.0, ema - EMA_DOWN * ema)
        proxy.fail_streak = (proxy.fail_streak or 0) + 1
        if proxy.fail_streak >= DEAD_STREAK:
            proxy.status = "dead"
            proxy.quarantine_reason = "network"
        elif proxy.fail_streak >= NETWORK_QUARANTINE_STREAK:
            proxy.status = "quarantined"
            proxy.quarantine_reason = "network"
            # 7.4: quarantined 'for 30 minutes' - the re-test that lifts
            # the quarantine is the health loop's (there is no
            # quarantine_until column in section 6's table)
        session.commit()
        return "network"
    log.debug("outcome %s on host %s says nothing about proxy %s - ignored",
              outcome, host, proxy.url_hash[:8])
    return "ignored"


def spent_budget_tags(session: Session, budgets: dict, *,
                      now: datetime) -> set[str]:
    """S6: the tags whose monthly megabytes are spent. The attempt record
    carries `bytes`; the proxy layer sums bytes per tag and CALENDAR
    month (UTC) over the proxies carrying the tag. A cap of 0 means
    unlimited. Spent means >= the cap (inclusive - the conservative
    reading; logged in docs/DECISIONS.md)."""
    caps = {tag: b.mb_per_month for tag, b in (budgets or {}).items()
            if b.mb_per_month and b.mb_per_month > 0}
    if not caps:
        return set()
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if month_start.month == 12:
        month_end = datetime(month_start.year + 1, 1, 1)
    else:
        month_end = datetime(month_start.year, month_start.month + 1, 1)
    per_proxy = dict(session.execute(
        select(AccessAttempt.proxy_id,
               func.coalesce(func.sum(AccessAttempt.bytes), 0))
        .where(AccessAttempt.ts >= month_start,
               AccessAttempt.ts < month_end,
               AccessAttempt.proxy_id.is_not(None))
        .group_by(AccessAttempt.proxy_id)).all())
    carriers: dict[int, set[str]] = {}
    for row in session.scalars(select(Proxy)).all():
        tags = row.tags or {}
        carried = {tag for tag in caps if tag in tags}
        if carried:
            carriers[row.id] = carried
    spent = set()
    for tag, cap_mb in caps.items():
        total = sum(bytes_spent
                    for pid, bytes_spent in per_proxy.items()
                    if pid in carriers and tag in carriers[pid])
        if total >= cap_mb * BYTES_PER_MB:
            spent.add(tag)
            log.info("budget_spent tag=%s %d bytes >= %d MB this month",
                     tag, total, cap_mb)
    return spent


def _pool(session: Session, *, host: str, country: str | None,
          exclude: tuple, now: datetime,
          spent_tags: set[str] | None = None) -> list[Proxy]:
    """7.3.2's candidates: active, not cooling for THIS host, not in
    exclude; S6: not carrying a tag whose budget is spent."""
    rows = session.scalars(select(Proxy).where(Proxy.status == "active")).all()
    since = now - timedelta(seconds=1)
    cooling_ids = set(session.scalars(
        select(ProxyHostState.proxy_id).where(
            ProxyHostState.host == host,
            ProxyHostState.cooling_until > since,
        )).all())
    spent_tags = spent_tags or set()
    out = []
    for row in rows:
        if row.id in cooling_ids or row.id in exclude:
            continue
        if spent_tags and any(tag in (row.tags or {}) for tag in spent_tags):
            continue
        out.append(row)
    if country and out:
        matched = [r for r in out if r.country == country]
        if matched:
            return matched
        log.info("country_fallback host=%s country=%s no matching proxy - "
                 "taking any", host, country)
    return out


def _weight(row: Proxy) -> float:
    """7.3.4's weight: max(0.05, success_ema) ** 2 / max(1, latency_s)."""
    ema = row.success_ema if row.success_ema is not None else 0.5
    latency_ms = row.latency_ms_ema if row.latency_ms_ema is not None else 0
    latency_s = latency_ms / 1000.0
    return max(0.05, ema) ** 2 / max(1, latency_s)


def _pick(rows: list[Proxy]) -> Proxy:
    """7.3.4's weighted pick, deterministically: the greatest weight
    wins, ties broken by least recently used (a None last_used counts as
    least recently used). The spec fixes the weight and the tie-break but
    does not name a sampling scheme, so a pure argmax keeps the fake-clock
    tests exact; logged in docs/DECISIONS.md."""
    return max(rows,
               key=lambda r: (_weight(r),
                              -(r.last_used.timestamp() if r.last_used else 0)))


class ProxySelector:
    """7.3's chooser over one session and one AccessConfig."""

    def __init__(self, session: Session, config: AccessConfig) -> None:
        self.session = session
        self.config = config

    # ------------------------------------------------------------ policy

    def choose(self, host: str, *, country: str | None = None,
               exclude: tuple = (), session_key: str | None = None,
               now: datetime | None = None) -> Proxy | None:
        """One selection decision (7.3). Returns None when no proxy may
        be used (the caller goes direct). Never logs a proxy URL."""
        now = now if now is not None else utcnow()
        sticky = self.config.proxies.sticky

        # 7.3.1 policy ---------------------------------------------------
        mode = self.config.mode
        per_host = self.config.proxies.per_host.get(host)
        if mode == "direct" or per_host == "direct":
            return None
        if mode == "auto":
            listed = per_host is not None
            blocked = self._had_block(host, now=now)
            # 7.3.1 verbatim: no block in 24h and not listed -> None;
            # otherwise the pool. A direct_then_pool host obeys its name:
            # direct until a block in the window, then the pool (the
            # literal rule reads 'listed -> pool', which would make the
            # value's 'direct then' half dead letters - logged in
            # docs/DECISIONS.md).
            if not blocked and not listed:
                return None
            if listed and per_host != "direct_then_pool":
                pass                      # pool / per-host forced -> pool
            elif listed and not blocked and per_host == "direct_then_pool":
                return None               # direct first, pool after a block
        # S6 budgets: the tags whose monthly megabytes are spent are out
        spent = spent_budget_tags(self.session,
                                  self.config.proxies.budgets, now=now)
        # sticky (7.3.3) before the weighted pick -----------------------
        bound = self._sticky_proxy(session_key, exclude=exclude, now=now,
                                   sticky_requests=sticky.requests,
                                   sticky_minutes=sticky.minutes,
                                   spent_tags=spent)
        if bound is not None:
            self._record(bound, session_key=session_key, now=now)
            return bound
        # candidates (7.3.2) + weighted pick (7.3.4) --------------------
        rows = _pool(self.session, host=host, country=country,
                     exclude=tuple(exclude), now=now, spent_tags=spent)
        if not rows:
            log.info("no_proxy_available host=%s mode=%s - going direct",
                     host, mode)
            return None
        chosen = _pick(rows)
        self._record(chosen, session_key=session_key, now=now)
        return chosen

    # ----------------------------------------------------------- helpers

    def _had_block(self, host: str, *, now: datetime) -> bool:
        return _had_block(self.session, host, now=now)

    def _sticky_proxy(self, session_key: str | None, *, exclude: tuple,
                      now: datetime, sticky_requests: int,
                      sticky_minutes: float,
                      spent_tags: set[str] | None = None) -> Proxy | None:
        """7.3.3: the bound proxy while the binding is active (fewer than
        sticky.requests uses, younger than sticky.minutes) AND the proxy
        is still usable (active, not excluded, S6: not carrying a tag
        whose budget is spent). A binding to a proxy that died or burned
        its budget is dropped; logged in docs/DECISIONS.md."""
        if session_key is None:
            return None
        binding = _BINDINGS.get(session_key)
        if binding is None:
            return None
        age = now - binding["made_at"]
        if (binding["uses"] >= sticky_requests
                or age >= timedelta(minutes=sticky_minutes)):
            _BINDINGS.pop(session_key, None)
            return None
        row = self.session.get(Proxy, binding["proxy_id"])
        spent_tags = spent_tags or set()
        if (row is None or row.status != "active" or row.id in exclude
                or any(tag in (row.tags or {}) for tag in spent_tags)):
            _BINDINGS.pop(session_key, None)
            return None
        return row

    def report(self, proxy: Proxy, host: str, outcome, *,
               now: datetime | None = None) -> str:
        """7.4's feedback with THIS selector's cooldowns (the method form
        the access client calls after every attempt)."""
        return report(self.session, proxy, host, outcome,
                      cooldown_s=dict(self.config.proxies.cooldown_s),
                      now=now)

    def _record(self, row: Proxy, *, session_key: str | None,
                now: datetime) -> None:
        """7.3.4's 'record the binding' + the counters the row carries:
        uses and last_used (last_used also feeds the LRU tie-break)."""
        row.uses = (row.uses or 0) + 1
        row.last_used = now
        self.session.commit()
        if session_key is not None:
            binding = _BINDINGS.get(session_key)
            if binding is not None and binding["proxy_id"] == row.id:
                binding["uses"] += 1
            else:
                _BINDINGS[session_key] = {"proxy_id": row.id,
                                          "made_at": now, "uses": 1}


# ---------------------------------------------- the real assembly (10.1)
def make_pick_context(session: Session, config: AccessConfig):
    """The real pick_context for the access client (10.2 step 3, task
    M10.5.5): the proxy from ProxySelector.choose (7.3's policy, the
    sticky binding, the weighted pick) and the profile from the pool
    (8.3's take_profile) - both per call. The sticky proxy binding
    lives in the selector's in-memory _BINDINGS."""
    selector = ProxySelector(session, config)

    def pick(url: str, host: str, *, country: str | None = None,
             session_key: str | None = None, exclude: tuple = (),
             now=None):
        from buyerintel.access.profiles import record_use, take_profile

        proxy = selector.choose(host, country=country, exclude=exclude,
                                session_key=session_key, now=now)
        row = take_profile(session, country, profiles=config.profiles,
                           now=now)
        record_use(session, row, profiles=config.profiles, now=now)
        # the client's contract: the profile is the SPEC dict keyed by
        # the DB row's id (the records' profile_id, the session store's
        # FK and 8.4's data/profiles/<id> are all the ROW id; the
        # generated spec carries a browserforge uuid instead)
        profile = dict(row.spec or {})
        profile["id"] = row.id
        return proxy, profile

    return pick


def make_report(session: Session, config: AccessConfig):
    """The proxy feedback callable (the access client's _report
    signature: (proxy, host, outcome) - 7.4, after every attempt)."""
    return ProxySelector(session, config).report
