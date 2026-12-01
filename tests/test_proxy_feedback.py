"""PROXY FEEDBACK + BUDGETS tests (05_M10 sections 7.4 + S6, the M10.2.3
acceptance remainder - tests BEFORE the code).

`access/selection.py`: `report(session, proxy, host, outcome, *,
cooldown_s, now=)` - section 7.4 verbatim: ok raises success_ema by
0.1*(1-ema), clears fail_streak, increments oks; rate_limited sets
cooling_until = now + cooldown_s.rate_limited for THAT host and
increments fails; hard_block and challenge outcomes set
cooldown_s.hard_block; network lowers success_ema by 0.2*ema and
increments fail_streak; three network failures in a row quarantine 30
minutes (reason 'network'), ten mark dead.

S6 budgets: `proxies.budgets` caps monthly megabytes per proxy TAG; the
proxy layer sums bytes per tag and calendar month and stops choosing a
tag whose budget is spent. The bytes live on access_attempt (the
attempt record gained `bytes`), summed per UTC calendar month over the
proxies carrying the tag.

Section 7.6: pure unit tests, fake clock, no external network.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

import pytest

from buyerintel.access.config import AccessConfig
from buyerintel.access.proxies import parse_proxy_line
from buyerintel.db.models import AccessAttempt, Proxy, ProxyHostState
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)      # safely after any seeded added_at


def _seed(session, url, **kw):
    entry = parse_proxy_line(url)
    row = session.query(Proxy).filter_by(url_hash=entry.url_hash).one_or_none()
    if row is None:
        row = Proxy(url_hash=entry.url_hash, display=entry.display,
                    scheme=entry.scheme, kind=entry.kind,
                    source=entry.source, status="active",
                    added_at=NOW - timedelta(hours=1))
        session.add(row)
    for key, value in kw.items():
        setattr(row, key, value)
    session.commit()
    return row


def _hs(session, proxy_id, host):
    """The ProxyHostState row for (proxy, host), created lazily."""
    row = session.query(ProxyHostState).filter_by(proxy_id=proxy_id,
                                                  host=host).one_or_none()
    if row is None:
        row = ProxyHostState(proxy_id=proxy_id, host=host, oks=0, fails=0)
        session.add(row)
        session.commit()
    return row


def _cfg(mode="pool", cooldown_s=None, budgets=None, per_host=None):
    proxies = {"cooldown_s": cooldown_s or {"rate_limited": 600,
                                            "hard_block": 1800}}
    if budgets is not None:
        proxies["budgets"] = budgets
    if per_host is not None:
        proxies["per_host"] = per_host
    return AccessConfig(mode=mode, proxies=proxies)


# ------------------------------------------------------------------- report

def test_ok_raises_ema_clears_streak_and_increments_oks(session):
    from buyerintel.access.selection import report

    p = _seed(session, "http://f1:p@10.1.0.1:8080", success_ema=0.5,
              fail_streak=2)
    hs = _hs(session, p.id, "h1.example")
    hs.fails = 3
    session.commit()
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    result = report(session, p, "h1.example", "ok", cooldown_s=cooldown,
                    now=NOW)
    assert result == "ok"
    session.refresh(p)
    session.refresh(hs)
    assert p.success_ema == pytest.approx(0.5 + 0.1 * (1 - 0.5))
    assert p.fail_streak == 0
    assert p.last_ok == NOW
    assert hs.oks == 1 and hs.fails == 3          # oks up, fails untouched


def test_rate_limited_sets_cooling_for_that_host_only(session):
    from buyerintel.access.selection import ProxySelector, report

    p = _seed(session, "http://f2:p@10.1.0.2:8080")
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    report(session, p, "h1.example", "rate_limited", cooldown_s=cooldown,
           now=NOW)
    session.refresh(p)
    hs = _hs(session, p.id, "h1.example")
    assert hs.cooling_until == NOW + timedelta(seconds=600)
    assert hs.fails == 1
    # selection must exclude the (proxy, host) pair - but not other hosts
    sel = ProxySelector(session, _cfg(cooldown_s=cooldown))
    assert sel.choose("h1.example", now=NOW) is None
    assert sel.choose("other.example", now=NOW) is not None


def test_hard_block_and_challenge_outcomes_set_hard_block_cooldown(session):
    from buyerintel.access.selection import report

    p = _seed(session, "http://f3:p@10.1.0.3:8080")
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    for outcome in ("hard_block", "challenge_cloudflare", "challenge_captcha",
                    "challenge_unknown"):
        report(session, p, "h1.example", outcome, cooldown_s=cooldown,
               now=NOW)
        session.refresh(p)
        hs = _hs(session, p.id, "h1.example")
        assert hs.cooling_until == NOW + timedelta(seconds=1800), outcome


def test_network_lowers_ema_three_quarantine_ten_dead(session):
    from buyerintel.access.selection import report

    p = _seed(session, "http://f4:p@10.1.0.4:8080", success_ema=0.5)
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    before = p.success_ema
    for i in range(1, 4):
        result = report(session, p, "h1.example", "network",
                        cooldown_s=cooldown, now=NOW + timedelta(minutes=i))
        assert result == "network"
    session.refresh(p)
    assert p.success_ema < before
    assert p.fail_streak == 3
    assert p.status == "quarantined"
    assert p.quarantine_reason == "network"
    # five MORE network reports (8 total) do not overshoot into dead
    for i in range(4, 9):
        report(session, p, "h1.example", "network", cooldown_s=cooldown,
               now=NOW + timedelta(minutes=i))
    session.refresh(p)
    assert p.status == "quarantined"
    # reports 9 and 10 -> dead
    for i in (9, 10):
        report(session, p, "h1.example", "network", cooldown_s=cooldown,
               now=NOW + timedelta(minutes=i))
    session.refresh(p)
    assert p.status == "dead"
    assert p.fail_streak == 10


def test_ok_after_failures_clears_the_streak_before_quarantine(session):
    from buyerintel.access.selection import report

    p = _seed(session, "http://f5:p@10.1.0.5:8080", success_ema=0.5)
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    for i in range(1, 3):
        report(session, p, "h1.example", "network", cooldown_s=cooldown,
               now=NOW + timedelta(minutes=i))
    report(session, p, "h1.example", "ok", cooldown_s=cooldown,
           now=NOW + timedelta(minutes=3))
    session.refresh(p)
    assert p.fail_streak == 0 and p.status == "active"
    # a fresh run of three network failures quarantines again (the streak
    # was really cleared, not just paused)
    for i in range(4, 7):
        report(session, p, "h1.example", "network", cooldown_s=cooldown,
               now=NOW + timedelta(minutes=i))
    session.refresh(p)
    assert p.status == "quarantined" and p.fail_streak == 3


def test_unhandled_outcomes_change_nothing(session):
    """7.4 names ok / rate_limited / hard_block+challenges / network only.
    geo_block, js_shell, consent_wall and not_found say nothing about the
    PROXY (they are host/URL/rung problems) - conservatively a no-op."""
    from buyerintel.access.selection import report

    p = _seed(session, "http://f6:p@10.1.0.6:8080", success_ema=0.5)
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    for outcome in ("geo_block", "js_shell", "consent_wall", "not_found"):
        result = report(session, p, "h1.example", outcome,
                        cooldown_s=cooldown, now=NOW)
        assert result == "ignored"
    session.refresh(p)
    assert p.success_ema == 0.5 and p.fail_streak == 0
    assert p.status == "active"
    hs = _hs(session, p.id, "h1.example")
    assert hs.oks == 0 and hs.fails == 0 and hs.cooling_until is None


def test_report_never_logs_a_proxy_url(session, caplog):
    """A3: the feedback path must never emit the raw URL or credentials."""
    from buyerintel.access.selection import report

    p = _seed(session, "http://sekret-user:s3cret-pw@10.1.0.7:8080")
    cooldown = {"rate_limited": 600, "hard_block": 1800}
    with caplog.at_level(logging.DEBUG, logger="buyerintel"):
        report(session, p, "h1.example", "rate_limited",
               cooldown_s=cooldown, now=NOW)
        report(session, p, "h1.example", "ok", cooldown_s=cooldown,
               now=NOW)
    joined = " ".join(r.getMessage() for r in caplog.records).lower()
    assert "s3cret-pw" not in joined and "sekret-user" not in joined
    assert "10.1.0.7" not in joined


def test_selector_report_method_binds_the_config_cooldowns(session):
    from buyerintel.access.selection import ProxySelector

    p = _seed(session, "http://f7:p@10.1.0.8:8080")
    sel = ProxySelector(session, _cfg(
        cooldown_s={"rate_limited": 60, "hard_block": 120}))
    sel.report(p, "h1.example", "rate_limited", now=NOW)
    hs = _hs(session, p.id, "h1.example")
    assert hs.cooling_until == NOW + timedelta(seconds=60)


# ------------------------------------------------------------------ S6

def test_budget_spent_tag_is_not_chosen(session):
    """S6: the proxy layer sums bytes per tag and calendar month and stops
    choosing a tag whose budget is spent. bytes come from access_attempt."""
    from buyerintel.access.selection import ProxySelector

    tagged = _seed(session, "http://f8:p@10.1.0.9:8080", tags={"webshare": "1"})
    bare = _seed(session, "http://f9:p@10.1.0.10:8080")   # carries no tag
    # 9 MB of this month's traffic through the tagged proxy, cap 10 MB
    session.add(AccessAttempt(ts=NOW - timedelta(days=1), host="h1.example",
                              proxy_id=tagged.id, bytes=9_000_000))
    session.commit()
    sel = ProxySelector(session, _cfg(budgets={"webshare": {"mb_per_month": 10}}))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == tagged.id      # under the cap
    # 2 MB more -> 11 MB spent -> the tag is out; the bare proxy answers
    session.add(AccessAttempt(ts=NOW - timedelta(days=1), host="h1.example",
                              proxy_id=tagged.id, bytes=2_000_000))
    session.commit()
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == bare.id


def test_budget_is_calendar_month_scoped_and_cap_is_inclusive(session):
    """S6: bytes are summed per CALENDAR month (UTC); last month's traffic
    does not count. A tag whose sum is EXACTLY the cap is spent."""
    from buyerintel.access.selection import ProxySelector

    tagged = _seed(session, "http://fa:p@10.1.0.11:8080", tags={"gw": "1"})
    other = _seed(session, "http://fb:p@10.1.0.12:8080")
    first_of_month = datetime(NOW.year, NOW.month, 1) + timedelta(microseconds=1)
    prev_month_end = datetime(NOW.year, NOW.month, 1) - timedelta(seconds=1)
    session.add(AccessAttempt(ts=prev_month_end, host="h1.example",
                              proxy_id=tagged.id, bytes=999_999_999))
    session.commit()
    sel = ProxySelector(session, _cfg(budgets={"gw": {"mb_per_month": 100}}))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == tagged.id  # last month ignored
    # exactly 100 MB THIS month -> spent (>= cap)
    session.add(AccessAttempt(ts=first_of_month, host="h1.example",
                              proxy_id=tagged.id, bytes=100_000_000))
    session.commit()
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == other.id


def test_budget_mb_is_decimal_megabytes(session):
    """1 MB = 1,000,000 bytes (provider-style decimal megabytes, the
    conservative reading - a bigger unit would silently overspend)."""
    from buyerintel.access.selection import ProxySelector

    tagged = _seed(session, "http://fc:p@10.1.0.13:8080", tags={"t": "1"})
    other = _seed(session, "http://fd:p@10.1.0.14:8080")
    # 2,000,000 bytes = 2 MB of a 2 MB cap -> spent; if MB meant 1,048,576
    # the tag would still be under and the assert would fail
    session.add(AccessAttempt(ts=NOW - timedelta(hours=1), host="h1.example",
                              proxy_id=tagged.id, bytes=2_000_000))
    session.commit()
    sel = ProxySelector(session, _cfg(budgets={"t": {"mb_per_month": 2}}))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == other.id


def test_budget_exhausted_pool_returns_none_and_logs(session, caplog):
    from buyerintel.access.selection import ProxySelector

    tagged = _seed(session, "http://fe:p@10.1.0.15:8080", tags={"t": "1"})
    session.add(AccessAttempt(ts=NOW - timedelta(hours=1), host="h1.example",
                              proxy_id=tagged.id, bytes=5_000_000))
    session.commit()
    sel = ProxySelector(session, _cfg(budgets={"t": {"mb_per_month": 1}}))
    with caplog.at_level(logging.INFO, logger="buyerintel"):
        result = sel.choose("h1.example", now=NOW)
    assert result is None
    assert any("no_proxy_available" in r.getMessage() for r in caplog.records)


def test_sticky_binding_to_a_budget_spent_proxy_is_dropped(session):
    from buyerintel.access.selection import ProxySelector, clear_bindings

    clear_bindings()
    tagged = _seed(session, "http://ff:p@10.1.0.16:8080", tags={"t": "1"})
    other = _seed(session, "http://fg:p@10.1.0.17:8080")
    sel = ProxySelector(session, _cfg(budgets={"t": {"mb_per_month": 100}}))
    first = sel.choose("h1.example", session_key="s9", now=NOW)
    assert first is not None
    # spend the tagged proxy's budget; the binding must not survive
    session.add(AccessAttempt(ts=NOW - timedelta(hours=1), host="h1.example",
                              proxy_id=tagged.id, bytes=100_000_000))
    session.commit()
    result = sel.choose("h1.example", session_key="s9", now=NOW)
    assert result is not None and result.id == other.id


def test_zero_budget_means_unlimited(session):
    """BudgetConfig.mb_per_month: 0 = unlimited (config.py:79)."""
    from buyerintel.access.selection import ProxySelector

    tagged = _seed(session, "http://fh:p@10.1.0.18:8080", tags={"t": "1"})
    session.add(AccessAttempt(ts=NOW - timedelta(hours=1), host="h1.example",
                              proxy_id=tagged.id, bytes=10_000_000_000))
    session.commit()
    sel = ProxySelector(session, _cfg(budgets={"t": {"mb_per_month": 0}}))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == tagged.id
