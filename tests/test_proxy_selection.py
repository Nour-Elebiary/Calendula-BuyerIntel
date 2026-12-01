"""PROXY SELECTION tests (05_M10 sections 7.3 + 7.6, task M10.2.3 - tests
BEFORE the module).

`access/selection.py`: `ProxySelector(session, config).choose(host, *,
country=None, exclude=(), session_key=None, now=)` - section 7.3's
signature exactly. Rules:

1. POLICY: `mode: direct` returns None. `per_host[host]` of `pool` forces
   a proxy, `direct` forces None. In `auto`, None for hosts with no block
   in the last 24 hours and not listed in `per_host`; otherwise the pool.
   Pool empty -> None + log `no_proxy_available`.
2. CANDIDATES: active, not cooling for THIS host (proxy_host_state
   .cooling_until), not in `exclude`, matching `country` when requested
   (if none match, take any and log `country_fallback`).
3. STICKINESS: an active binding (fewer than `sticky.requests` uses and
   younger than `sticky.minutes`) returns the bound proxy.
4. WEIGHTED PICK: weight = max(0.05, success_ema) ** 2 / max(1,
   latency_s); ties broken by least recently used; the binding recorded.

Section 7.6: pure unit tests, a fake clock (`now=` everywhere), a table
test for the policy rules. No external network.
"""
from __future__ import annotations

import logging
from datetime import timedelta

import pytest

from buyerintel.access.config import AccessConfig
from buyerintel.access.proxies import parse_proxy_line
from buyerintel.db.models import AccessAttempt, Proxy, ProxyHostState
from buyerintel.timeutil import utcnow

NOW = utcnow() + timedelta(hours=1)      # safely after any seeded added_at

BLOCK_CLASSES = ("rate_limited", "geo_block", "challenge_captcha",
                 "hard_block")


def _cfg(**kw):
    proxies = kw.pop("proxies", None)
    if proxies is None:
        return AccessConfig(**kw)
    return AccessConfig(proxies=proxies, **kw)


def _seed(session, url, **kw):
    """Seed one proxy row directly (NOT through sync_file_proxies - each
    sync call would mark the earlier entries 'dead' as 'disappeared from
    the file'). Distinct url hashes come from userinfo variants."""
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


def _cooling(session, proxy_id, host, until):
    session.add(ProxyHostState(proxy_id=proxy_id, host=host, cooling_until=until))
    session.commit()


def _block(session, host, when, outcome="rate_limited"):
    session.add(AccessAttempt(ts=when, host=host, outcome=outcome))
    session.commit()


# ------------------------------------------------------- policy (table test)

@pytest.mark.parametrize(("mode", "per_host", "blocked", "expect"), [
    # mode direct: never a proxy, whatever else says
    ("direct", {}, False, None),
    ("direct", {"h1.example": "pool"}, True, None),
    # per_host forces: pool forces a proxy even in auto without blocks
    ("auto", {"h1.example": "pool"}, False, "p1"),
    ("pool", {}, False, "p1"),
    ("auto", {"h1.example": "direct"}, True, None),     # direct forces None
    # auto: no block in 24h and not listed -> None; with a block -> pool
    ("auto", {}, False, None),
    ("auto", {}, True, "p1"),
    # direct_then_pool: direct until a block in the last 24h, then pool;
    # in pool mode it is simply the pool
    ("auto", {"h1.example": "direct_then_pool"}, False, None),
    ("auto", {"h1.example": "direct_then_pool"}, True, "p1"),
    ("pool", {"h1.example": "direct_then_pool"}, False, "p1"),
])
def test_policy_table(session, mode, per_host, blocked, expect):
    """7.6's table test for the policy rules, on a fake clock."""
    from buyerintel.access.selection import ProxySelector

    p1 = _seed(session, "http://u1:p@10.0.0.1:8080")
    if blocked:
        _block(session, "h1.example", NOW - timedelta(hours=1))
    result = ProxySelector(session, _cfg(mode=mode, proxies={
        "per_host": per_host})).choose("h1.example", now=NOW)
    if expect is None:
        assert result is None
    else:
        assert result is not None and result.id == p1.id


def test_pool_empty_returns_none_and_logs_no_proxy_available(session, caplog):
    from buyerintel.access.selection import ProxySelector

    with caplog.at_level(logging.INFO, logger="buyerintel"):
        result = ProxySelector(session, _cfg(mode="pool")).choose(
            "h1.example", now=NOW)
    assert result is None
    assert any("no_proxy_available" in r.getMessage() for r in caplog.records)


def test_empty_pool_after_quarantining_everything(session, caplog):
    from buyerintel.access.selection import ProxySelector

    _seed(session, "http://u2:p@10.0.0.2:8080", status="quarantined")
    with caplog.at_level(logging.INFO, logger="buyerintel"):
        result = ProxySelector(session, _cfg(mode="pool")).choose(
            "h1.example", now=NOW)
    assert result is None
    assert any("no_proxy_available" in r.getMessage() for r in caplog.records)


# ----------------------------------------------------------------- candidates

def test_cooling_for_this_host_excluded_but_other_hosts_not(session):
    from buyerintel.access.selection import ProxySelector

    p1 = _seed(session, "http://u3:p@10.0.0.3:8080")
    sel = ProxySelector(session, _cfg(mode="pool"))
    _cooling(session, p1.id, "h1.example", NOW + timedelta(minutes=5))
    assert sel.choose("h1.example", now=NOW) is None
    # cooling until the PAST is not cooling any more
    p2 = _seed(session, "http://u4:p@10.0.0.4:8080")
    _cooling(session, p2.id, "h1.example", NOW - timedelta(minutes=5))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == p2.id
    # the same proxy cooling for ANOTHER host is still available here
    p3 = _seed(session, "http://u5:p@10.0.0.5:8080")
    _cooling(session, p3.id, "other.example", NOW + timedelta(minutes=5))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == p3.id


def test_exclude_and_quarantined_and_dead_removed(session):
    from buyerintel.access.selection import ProxySelector

    p1 = _seed(session, "http://u6:p@10.0.0.6:8080")
    _seed(session, "http://u7:p@10.0.0.7:8080", status="dead")
    _seed(session, "http://u8:p@10.0.0.8:8080", status="quarantined")
    sel = ProxySelector(session, _cfg(mode="pool"))
    assert sel.choose("h1.example", exclude=(p1.id,), now=NOW) is None
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == p1.id


def test_country_match_and_country_fallback(session, caplog):
    from buyerintel.access.selection import ProxySelector

    de = _seed(session, "http://u9:p@10.0.0.9:8080", country="DE")
    _seed(session, "http://ua:p@10.0.0.10:8080", country="FR")
    sel = ProxySelector(session, _cfg(mode="pool"))
    with caplog.at_level(logging.INFO, logger="buyerintel"):
        result = sel.choose("h1.example", country="DE", now=NOW)
        assert result is not None and result.id == de.id
        # no DE proxy: take any, log country_fallback
        session.query(Proxy).filter_by(id=de.id).update({"status": "dead"})
        session.commit()
        result = sel.choose("h1.example", country="DE", now=NOW)
        assert result is not None and result.country == "FR"
        assert any("country_fallback" in r.getMessage()
                   for r in caplog.records)
        # an untagged pool still answers a country request via the fallback
        untagged = _seed(session, "http://ub:p@10.0.0.11:8080", country=None)
        session.query(Proxy).filter_by(id=untagged.id).update({"country": None})
        session.commit()
        result = sel.choose("h1.example", country="DE", now=NOW)
        assert result is not None and result.id == untagged.id


# ------------------------------------------------------------------ sticky

def test_sticky_binding_reused_until_requests_exhausted(session):
    from buyerintel.access.selection import ProxySelector, clear_bindings

    clear_bindings()
    low = _seed(session, "http://uc:p@10.0.0.12:8080", success_ema=0.3)
    high = _seed(session, "http://ud:p@10.0.0.13:8080", success_ema=0.9)
    sel = ProxySelector(session, _cfg(mode="pool"))
    assert sel.choose("h1.example", session_key="s1", now=NOW).id == high.id
    # force the binding onto the lower-weight proxy: rebind by clearing and
    # making `low` the only candidate
    clear_bindings()
    session.query(Proxy).filter_by(id=high.id).update({"status": "dead"})
    session.commit()
    assert sel.choose("h1.example", session_key="s1", now=NOW).id == low.id
    # the next sticky.requests - 1 calls return the SAME bound proxy, even
    # though its weight is lower
    for i in range(2, 25):
        result = sel.choose("h1.example", session_key="s1",
                            now=NOW + timedelta(seconds=i))
        assert result is not None and result.id == low.id
    # the request AFTER the last allowed use re-picks (only `low` is left)
    result = sel.choose("h1.example", session_key="s1",
                        now=NOW + timedelta(seconds=99))
    assert result is not None and result.id == low.id


def test_sticky_binding_expires_after_minutes(session):
    from buyerintel.access.selection import ProxySelector, clear_bindings

    clear_bindings()
    p1 = _seed(session, "http://ue:p@10.0.0.14:8080")
    p2 = _seed(session, "http://uf:p@10.0.0.15:8080", success_ema=0.99,
               latency_ms_ema=1)
    sel = ProxySelector(session, _cfg(mode="pool"))
    first = sel.choose("h1.example", session_key="s2", now=NOW)
    bound_id = p2.id if first.id == p2.id else p1.id     # whichever won
    # the binding is alive one second before the window closes...
    result = sel.choose("h1.example", session_key="s2",
                        now=NOW + timedelta(minutes=10, seconds=-1))
    assert result is not None and result.id == bound_id
    # ...and expired one second after it
    result = sel.choose("h1.example", session_key="s2",
                        now=NOW + timedelta(minutes=10, seconds=1))
    assert result is not None and result.id == p2.id      # re-picked by weight


def test_sticky_binding_to_a_dead_proxy_is_dropped(session):
    from buyerintel.access.selection import ProxySelector, clear_bindings

    clear_bindings()
    p1 = _seed(session, "http://ug:p@10.0.0.16:8080")
    p2 = _seed(session, "http://uh:p@10.0.0.17:8080", success_ema=0.99,
               latency_ms_ema=1)
    sel = ProxySelector(session, _cfg(mode="pool"))
    first = sel.choose("h1.example", session_key="s3", now=NOW)
    assert first is not None
    # kill whichever proxy got bound; the pick must fall over to the other
    session.query(Proxy).filter_by(id=first.id).update({"status": "dead"})
    session.commit()
    result = sel.choose("h1.example", session_key="s3", now=NOW)
    assert result is not None
    assert result.id == (p2.id if first.id == p1.id else p1.id)


# ------------------------------------------------------------ weighted pick

def test_weighted_pick_prefers_higher_ema(session):
    from buyerintel.access.selection import ProxySelector

    weak = _seed(session, "http://ui:p@10.0.0.18:8080", success_ema=0.3)
    strong = _seed(session, "http://uj:p@10.0.0.19:8080", success_ema=0.95)
    sel = ProxySelector(session, _cfg(mode="pool"))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == strong.id
    # flip the weights and the winner flips (weight is computed, not
    # accidentally id order)
    session.query(Proxy).filter_by(id=weak.id).update({"success_ema": 0.95})
    session.query(Proxy).filter_by(id=strong.id).update({"success_ema": 0.3})
    session.commit()
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == weak.id


def test_weighted_pick_prefers_lower_latency_and_lru_tiebreak(session):
    from buyerintel.access.selection import ProxySelector

    slow = _seed(session, "http://uk:p@10.0.0.20:8080", success_ema=0.9,
                 latency_ms_ema=5000, last_used=NOW - timedelta(seconds=10))
    fast = _seed(session, "http://ul:p@10.0.0.21:8080", success_ema=0.9,
                 latency_ms_ema=500, last_used=NOW - timedelta(seconds=10))
    sel = ProxySelector(session, _cfg(mode="pool"))
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == fast.id
    # equal weight: least recently used wins
    session.query(Proxy).filter_by(id=slow.id).update({"latency_ms_ema": 500})
    session.commit()
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == slow.id
    # a fresh None last_used counts as least recently used too
    fresh = _seed(session, "http://um:p@10.0.0.22:8080", success_ema=0.9,
                  latency_ms_ema=500, last_used=None)
    result = sel.choose("h1.example", now=NOW)
    assert result is not None and result.id == fresh.id


def test_selection_records_uses_and_last_used_and_binding(session):
    from buyerintel.access.selection import ProxySelector, clear_bindings

    clear_bindings()
    p1 = _seed(session, "http://un:p@10.0.0.23:8080", uses=0, last_used=None)
    sel = ProxySelector(session, _cfg(mode="pool"))
    result = sel.choose("h1.example", session_key="s4", now=NOW)
    assert result is not None
    session.refresh(result)
    assert result.uses == 1 and result.last_used == NOW
    # the binding is recorded (a no-session_key call must not create one):
    # a direct query into the selector's registry via the public helper
    from buyerintel.access.selection import get_binding

    assert get_binding("s4") is not None
    assert get_binding("s4")["proxy_id"] == p1.id
    assert get_binding("no-such-key") is None
