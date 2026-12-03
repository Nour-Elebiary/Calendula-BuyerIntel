"""PACING/BUCKETS + BREAKER THRESHOLD + ACCESS-STATS tests (05_M10
section 5's config, section 10.2's step 2, section 10.8 + S9, task
M10.5.6 - tests BEFORE the code, in access/stats.py + cli.py).

The shipped config (config/access.yaml, M10.0.3) carries the pacing
table ([min, max] seconds per (exit IP, host class)) and the breaker
{challenges, window_minutes, breaker_minutes}; the client's
_pace/_breaker_* implement them (M10.5.1). This task pins the WIRING:

- the shipped table matches the spec's (section 5) verbatim and is
  well formed;
- the bucket hands rand() exactly the configured [min, max] bounds;
- the breaker's threshold counts only the challenges WITHIN
  window_minutes, opens for breaker_minutes, per (exit, host);
- access-stats aggregates the access_attempt rows over --days and the
  deferred jobs are summarized (S9).

A7: no network - every rung is a fake.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from typer.testing import CliRunner

from buyerintel.access.config import load_access_config
from buyerintel.access.types import Deferred
from buyerintel.cli import app
from buyerintel.timeutil import utcnow

NOW = utcnow()

runner = CliRunner()


# ------------------------------------------------- the shipped config (5)

def test_the_shipped_pacing_table_matches_the_spec():
    """Section 5's table verbatim ([min, max] seconds per exit IP and
    host class) + 'default' - the tuning baseline access-stats refines."""
    pacing = load_access_config().pacing
    assert pacing == {
        "google_serp": (25, 45),
        "google_maps_action": (5, 10),
        "bing": (8, 15),
        "brave": (5, 10),
        "duckduckgo": (5, 10),
        "yandex": (20, 40),
        "baidu": (12, 25),
        "naver": (12, 25),
        "yahoo_japan": (10, 20),
        "default": (2, 5),
    }
    for bounds in pacing.values():
        assert len(bounds) == 2 and 0 <= bounds[0] <= bounds[1]


def test_the_shipped_breaker_config_matches_the_spec():
    from buyerintel.access.config import BreakerConfig

    assert load_access_config().breaker == BreakerConfig(
        challenges=3, window_minutes=10, breaker_minutes=60)


# --------------------------------------------------- the buckets (10.2.2)

def test_the_bucket_hands_rand_the_configured_bounds(session):
    """S4: the (exit, host class) bucket waits [min, max] seconds of
    ITS OWN configured range - rand receives exactly those bounds."""
    from buyerintel.access.client import AccessClient
    from buyerintel.access.config import AccessConfig

    seen = []

    def rung1(url, ctx):
        from buyerintel.access.client import RungResponse

        return RungResponse(html=("<html><body>" + "page " * 200
                                  + "</body></html>"), status=200)

    config = AccessConfig(pacing={"google_serp": [25, 45],
                                  "default": [2, 5]})
    client = AccessClient(session, config=config, rungs={1: rung1},
                          rand=lambda a, b: seen.append((a, b)) or a)
    client.get("https://www.google.com/search?q=x", purpose="serp",
               host_class="google_serp")
    client.get("https://shop.example/", purpose="page")
    assert seen == [(25, 45), (2, 5)]   # the bucket's own bounds


# -------------------------------------------- the breaker threshold (10.2.2)

def _breaker_client(session):
    from buyerintel.access.client import AccessClient
    from buyerintel.access.config import AccessConfig, BreakerConfig

    return AccessClient(
        session,
        config=AccessConfig(breaker=BreakerConfig(
            challenges=2, window_minutes=10, breaker_minutes=60)),
        rungs={})


def test_the_breaker_window_forgets_old_challenges(session):
    """The threshold counts only the challenges WITHIN window_minutes:
    two hits 11 minutes apart never open (challenges=2); two within 10
    do."""
    client = _breaker_client(session)
    key = ("direct", "shop.example")
    client._breaker_hit(key, NOW)
    later = NOW + timedelta(minutes=11)          # the first hit is out
    client._breaker_hit(key, later)
    client._breaker_check(key, later)            # not open - no raise

    client2 = _breaker_client(session)
    client2._breaker_hit(key, NOW)
    soon = NOW + timedelta(minutes=5)            # both hits in the window
    client2._breaker_hit(key, soon)
    with pytest.raises(Deferred) as exc:
        client2._breaker_check(key, soon)
    # the open duration is breaker_minutes
    assert abs((exc.value.until - (soon + timedelta(minutes=60)))
               .total_seconds()) < 2


def test_the_breaker_is_per_exit_and_host(session):
    client = _breaker_client(session)
    client._breaker_hit(("direct", "shop.example"), NOW)
    client._breaker_hit(("direct", "shop.example"), NOW)
    # the same host on ANOTHER exit, and another host on THIS exit: open
    client._breaker_check(("exit-2", "shop.example"), NOW)
    client._breaker_check(("direct", "other.example"), NOW)
    with pytest.raises(Deferred):
        client._breaker_check(("direct", "shop.example"), NOW)


# --------------------------------------------- the stats query (10.8, S9)

def _seed_attempt(session, *, host, rung=1, outcome="ok", challenge=None,
                  solver=None, bytes_=0, age_days=0):
    from buyerintel.db.models import AccessAttempt

    session.add(AccessAttempt(
        ts=NOW - timedelta(days=age_days), host=host, host_class="page",
        rung=rung, outcome=outcome, challenge=challenge, solver=solver,
        bytes=bytes_, ms=100))
    session.commit()


def test_access_stats_aggregates_seeded_rows(session):
    """S9/10.8: per host and rung - attempts, successes, challenges,
    solves used, bytes - over the last `days` days (an older row is
    out)."""
    from buyerintel.access.stats import access_stats

    _seed_attempt(session, host="shop.example", rung=1, outcome="ok",
                  bytes_=100)
    _seed_attempt(session, host="shop.example", rung=1,
                  outcome="challenge_captcha", challenge="hcaptcha",
                  solver="nopecha", bytes_=50)
    _seed_attempt(session, host="shop.example", rung=3, outcome="ok",
                  bytes_=200)
    _seed_attempt(session, host="other.example", rung=1, outcome="network")
    _seed_attempt(session, host="old.example", rung=1, outcome="ok",
                  age_days=8)                # outside the 7-day window

    rows = {(r["host"], r["rung"]): r
            for r in access_stats(session, days=7)}
    assert ("old.example", 1) not in rows
    shop1 = rows[("shop.example", 1)]
    assert shop1["attempts"] == 2 and shop1["successes"] == 1
    assert shop1["challenges"] == 1 and shop1["solves"] == 1
    assert shop1["bytes"] == 150
    assert rows[("shop.example", 3)]["successes"] == 1
    assert rows[("other.example", 1)]["successes"] == 0


def test_access_stats_wider_window_includes_the_old_row(session):
    from buyerintel.access.stats import access_stats

    _seed_attempt(session, host="old.example", rung=1, outcome="ok",
                  age_days=8)
    assert any(r["host"] == "old.example"
               for r in access_stats(session, days=30))


def test_deferred_jobs_summary(session):
    """S9's deferrals line (and the UI's Mission Control need): the
    jobs currently re-queued by a deferral - the count, the earliest
    resume, the reasons - plus the total deferral count."""
    from buyerintel.db.models import WorkItem

    session.add(WorkItem(job_type="SOURCE_PROBE", status="queued",
                         deferrals=2, run_after=NOW + timedelta(minutes=30),
                         error="breaker open for shop.example"))
    session.add(WorkItem(job_type="SEARCH_RUN", status="queued",
                         deferrals=1, run_after=NOW + timedelta(minutes=5),
                         error="quota exhausted"))
    session.add(WorkItem(job_type="SCORE", status="done", deferrals=1))
    session.commit()

    from buyerintel.access.stats import deferred_jobs

    summary = deferred_jobs(session)
    assert summary["deferred_now"] == 2
    assert summary["total_deferrals"] == 4
    assert summary["earliest_resume"] is not None
    assert summary["earliest_resume"] > NOW
    reasons = " | ".join(summary["reasons"])
    assert "breaker open" in reasons and "quota exhausted" in reasons


# ------------------------------------------------------------ the CLI (13.1)

def test_access_stats_cli_prints_the_table(session_db):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import WorkItem

    s = get_session()
    _seed_attempt(s, host="shop.example", rung=1, outcome="ok", bytes_=100)
    _seed_attempt(s, host="shop.example", rung=1, outcome="challenge_captcha",
                  challenge="hcaptcha", solver="nopecha", bytes_=50)
    s.add(WorkItem(job_type="SOURCE_PROBE", status="queued", deferrals=2,
                   run_after=NOW + timedelta(minutes=30),
                   error="breaker open"))
    s.commit()
    s.close()

    result = runner.invoke(app, ["access-stats", "--days", "7"])
    assert result.exit_code == 0, result.output
    assert "shop.example" in result.output
    assert "2" in result.output                # the attempts
    assert "deferrals" in result.output.lower()


def test_access_stats_cli_empty_db_is_honest(session_db):
    result = runner.invoke(app, ["access-stats"])
    assert result.exit_code == 0, result.output
    assert "no attempts" in result.output.lower()
