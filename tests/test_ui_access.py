"""The UI Access tab + the Mission Control access lines (05_M10
section 13.3, task M10.9.2 - tests BEFORE the code).

- System page, new tab 'Access': rung status (from the recorded
  attempts - the tab never probes the live web), the proxy pool (id,
  masked display, kind, country, status, success rate, latency, bytes
  this month against its budget, hosts it is cooling for), the
  profiles, the solver quota (used/left, bad-answer rate, demoted),
  the breaker state per (exit, host) with its open-until, the last 50
  attempts, the engine table, and the three enqueue buttons.
- Mission Control 'Needs attention' gains: the deferred jobs (count +
  earliest resume + reasons), a solver quota used up (+ reset), a
  breaker open for a host, FlareSolverr down, engines parser_pending,
  no usable proxy for a host that needs one.
- Search page: the engines' status and verified labels in plain text;
  the Maps purpose enqueueing MAPS_PLAN.
- Companies: the source label for maps:google / osm.

The breaker persistence (client.py) crosses the process boundary -
the UI process cannot see the worker's in-memory state - so the
client persists its OPEN breakers to a JSON file when given a path.
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import (
    AccessAttempt,
    Company,
    FingerprintProfile,
    Proxy,
    ProxyHostState,
    SearchRun,
    WorkItem,
)
from buyerintel.timeutil import utcnow

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/system.py"
)
SEARCH_PAGE = str(
    Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/search.py"
)


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


# ------------------------------------------------------------- proxy pool

def test_proxy_pool_rows_masked_with_bytes_vs_budget(session_db,
                                                     clear_cache):
    from buyerintel.db.engine import get_session

    s = get_session()
    now = utcnow()
    p1 = Proxy(url_hash="h1", display="http://1.2.3.4:8080",
               kind="datacenter", country="EG", status="active",
               success_ema=0.9, latency_ms_ema=420,
               tags={"budget": "webshare"})
    p2 = Proxy(url_hash="h2", display="http://5.6.7.8:8080",
               kind="datacenter", status="dead")
    s.add_all([p1, p2])
    s.flush()
    s.add(ProxyHostState(proxy_id=p1.id, host="shop.example",
                         cooling_until=now + timedelta(minutes=9),
                         fails=1, oks=2))
    s.add(AccessAttempt(host="a.example", rung=1, proxy_id=p1.id,
                        outcome="ok", bytes=600 * 1024 * 1024, ts=now))
    s.commit()
    s.close()

    rows = queries.access_proxy_pool()
    row = next(r for r in rows if r["id"] == p1.id)
    assert row["display"] == "http://1.2.3.4:8080"   # already masked
    assert row["kind"] == "datacenter" and row["country"] == "EG"
    assert row["status"] == "active"
    assert abs(row["success_rate"] - 0.9) < 1e-6
    assert row["latency_ms"] == 420
    assert row["bytes_month_mb"] == 600.0            # the attempt's bytes
    assert row["budget_mb"] == 900                   # the webshare budget
    assert "shop.example" in row["cooling_hosts"]
    dead = next(r for r in rows if r["id"] == p2.id)
    assert dead["status"] == "dead" and dead["budget_mb"] is None


def test_access_profiles_rows(session_db, clear_cache):
    from buyerintel.db.engine import get_session

    s = get_session()
    s.add(FingerprintProfile(spec={}, country="EG", blocks=2))
    s.add(FingerprintProfile(spec={}, country="US", blocks=5,
                             retired=True))
    s.commit()
    s.close()

    info = queries.access_profiles()
    assert info["total"] == 2 and info["active"] == 1
    assert info["retired"] == 1 and info["blocks"] == 7


def test_solver_quota_rows_carry_bad_rate_and_demotion(session_db,
                                                       clear_cache):
    from buyerintel.access.ledger import mark_reported_bad, record_solve
    from buyerintel.db.engine import get_session

    s = get_session()
    for _ in range(4):
        record_solve(s, "nopecha", "recaptcha_v2", "h.example", ok=True)
    from buyerintel.db.models import CaptchaSolve

    solves = s.query(CaptchaSolve).all()
    mark_reported_bad(s, solves[0].id)
    mark_reported_bad(s, solves[1].id)
    s.close()

    rows = queries.access_solver_quota()
    row = next(r for r in rows if r["provider"] == "nopecha")
    assert row["bad_rate"] == pytest.approx(2 / 4)
    assert "demoted" in row


# ---------------------------------------------------------- the breakers

def test_client_persists_open_breakers_and_a_new_client_sees_them(
        session_db, tmp_path):
    """The point of the persistence: a NEW client (the next fetch, the
    next job - any process) reads the open breaker and defers."""
    from buyerintel.access.client import AccessClient
    from buyerintel.access.config import AccessConfig, BreakerConfig
    from buyerintel.access.types import Deferred
    from buyerintel.db.engine import get_session

    session = get_session()
    path = tmp_path / "breaker.json"

    class Rung:
        calls = 0

        def __call__(self, url, ctx):
            Rung.calls += 1
            from buyerintel.access.client import RungResponse

            return RungResponse(html="<html>sorry</html>", status=200)

    class Ctx:
        def __call__(self, *a, **k):
            return (None, None)

    cfg = AccessConfig(
        max_rotations=1,
        breaker=BreakerConfig(challenges=2, window_minutes=10,
                              breaker_minutes=60),
        pacing={})
    c1 = AccessClient(session, config=cfg, rungs={1: Rung()},
                      pick_context=Ctx(), breaker_path=path)
    for _ in range(2):
        with pytest.raises(Exception) as exc_info:  # noqa: B017 - the
            c1.get("https://www.google.com/sorry/search?q=x",  # real
                   purpose="serp")                 # type varies by route
        assert type(exc_info.value).__name__ in ("AccessError", "Deferred")
    assert path.is_file()                      # the open persisted
    state = json.loads(path.read_text(encoding="utf-8"))
    assert any("www.google.com" in k for k in state)

    # a NEW client on the same path: the breaker is STILL open
    Rung.calls = 0
    c2 = AccessClient(session, config=cfg, rungs={1: Rung()},
                      pick_context=Ctx(), breaker_path=path)
    with pytest.raises(Deferred) as exc:
        c2.get("https://www.google.com/sorry/search?q=x",
               purpose="serp")
    assert "breaker" in exc.value.reason
    assert Rung.calls == 0                     # no rung ran
    session.close()


def test_access_breakers_rows(session_db, clear_cache, tmp_path):

    path = tmp_path / "breaker.json"
    until = (utcnow() + timedelta(minutes=30)).replace(microsecond=0)
    path.write_text(json.dumps(
        {"3|shop.example": until.isoformat()}), encoding="utf-8")
    rows = queries.access_breakers(path=path)
    assert rows == [{"exit": "3", "host": "shop.example",
                     "open_until": until.replace(tzinfo=UTC)}]


def test_access_attempts_rows_last_50(session_db, clear_cache):
    from buyerintel.db.engine import get_session

    s = get_session()
    now = utcnow()
    for i in range(55):
        s.add(AccessAttempt(host=f"h{i}.example", rung=1 + i % 3,
                            outcome="ok" if i % 2 else "challenge",
                            challenge="recaptcha_v2" if i % 2 else None,
                            http_status=200, ms=100 + i, ts=now))
    s.commit()
    s.close()

    rows = queries.access_attempts(limit=50)
    assert len(rows) == 50
    assert rows[0]["outcome"] in ("ok", "challenge")
    assert any(r["challenge"] == "recaptcha_v2" for r in rows)


# --------------------------------------------------------- the engines

def test_access_engine_table_enabled_verified_last_capture(session_db,
                                                            clear_cache):
    from buyerintel.db.engine import get_session

    s = get_session()
    s.add(SearchRun(engine="bing", query="q", ok=True, result_count=10,
                    started_at=utcnow()))
    s.commit()
    s.close()

    rows = queries.access_engine_table()
    by = {r["engine"]: r for r in rows}
    bing = by["bing"]
    assert bing["enabled"] is True
    assert bing["verified"] == "live"
    assert bing["status"] == "ok"
    assert bing["last_result"] == "ok"          # the SearchRun above
    brave = by["brave"]
    assert brave["verified"] == "unverified"
    assert brave["status"] == "parser_pending"  # with a reason
    assert brave["last_capture_reason"]


# ------------------------------------------------- needs attention lines

def test_needs_attention_access_lines(session_db, clear_cache,
                                      monkeypatch, tmp_path):
    from buyerintel.db.engine import get_session

    s = get_session()
    # a deferred job (queued, deferrals > 0, run_after in the future)
    s.add(WorkItem(job_type="SEARCH_RUN", status="queued", deferrals=1,
                   run_after=utcnow() + timedelta(minutes=5),
                   error="breaker open for shop.example"))
    # a host that needs a proxy (per_host, policy with a pool) - the
    # per-host config is patched below to this host
    s.commit()
    s.close()

    import buyerintel.ui.queries as q

    monkeypatch.setattr(
        q, "_per_host_needing_pool",
        lambda: {"shop.example": "direct_then_pool"})
    monkeypatch.setattr(
        q, "_flare_is_up", lambda: (False, "flaresolverr_down"))
    breaker = tmp_path / "breaker.json"
    until = (utcnow() + timedelta(minutes=30)).replace(microsecond=0)
    breaker.write_text(json.dumps(
        {"direct|shop.example": until.isoformat()}), encoding="utf-8")
    monkeypatch.setattr(q, "BREAKER_PATH", breaker)

    report = queries.needs_attention()
    assert report["deferred_jobs"]["deferred_now"] == 1
    assert report["deferred_jobs"]["earliest_resume"] is not None
    assert any("breaker open" in r for r in
               report["deferred_jobs"]["reasons"]) or \
        report["deferred_jobs"]["reasons"]
    assert report["breaker_open"] == [
        {"exit": "direct", "host": "shop.example",
         "open_until": until.replace(tzinfo=UTC)}]
    assert report["flaresolverr_down"] is True
    assert "brave" in report["parser_pending_engines"]
    assert any("shop.example" in h for h in report["no_proxy_hosts"])


def test_needs_attention_solver_quota_exhausted(session_db, clear_cache,
                                                monkeypatch):
    from buyerintel.access.ledger import record_solve
    from buyerintel.access.selftest import _captcha_cfg
    from buyerintel.db.engine import get_session

    cfg = _captcha_cfg() or {}
    providers = cfg.get("providers") or {}
    name = next(iter(providers)) if providers else None
    if not name:
        pytest.skip("no provider configured")
    s = get_session()
    record_solve(s, name, "recaptcha_v2", "h", ok=True)
    s.close()

    import buyerintel.ui.queries as q

    # push the provider over its cap with a patched quota read
    monkey_rows = [{"provider": name, "used_today": 100,
                    "left_today": 0, "used_month": 100,
                    "left_month": 0, "demoted": False}]
    monkeypatch.setattr(q, "access_solver_quota", lambda: monkey_rows)
    report = q.needs_attention()
    exhausted = report["quota_exhausted"]
    assert len(exhausted) == 1
    assert exhausted[0]["provider"] == name
    assert exhausted[0]["resets_at"] is not None


# ---------------------------------------------------------- the buttons

def test_actions_enqueue_the_three_access_jobs(session_db):
    from buyerintel.ui import actions

    item_id = actions.enqueue_access_selftest()
    assert item_id is not None
    item_id2 = actions.retest_proxies()
    assert item_id2 is not None
    item_id3 = actions.refresh_public_proxies()
    assert item_id3 is not None

    from buyerintel.db.engine import get_session

    s = get_session()
    types = [r for (r,) in s.execute(
        select(WorkItem.job_type).order_by(WorkItem.id)).all()]
    s.close()
    assert types == ["ACCESS_SELFTEST", "PROXY_HEALTH", "PROXY_REFRESH"]


# ------------------------------------------------------------ the pages

def test_system_page_has_the_access_tab(session_db, clear_cache):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    labels = [t.label for t in at.tabs]
    assert "Access" in labels


def test_search_page_engine_labels_and_maps_purpose(session_db,
                                                    clear_cache):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(SEARCH_PAGE, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    text = "\n".join(
        [m.value for m in at.markdown] + [c.value for c in at.caption]
        + [h.value for h in at.subheader])
    # the engines' status and verified labels in plain text
    assert "verified=live" in text or "verified" in text


def test_maps_purpose_enqueues_maps_plan(session_db, clear_cache):
    """The Search page's Maps purpose: one MAPS_PLAN with the speced
    payload (M10.8.5's shape + the city the picker chose)."""
    from buyerintel.ui import actions

    item_id = actions.enqueue_maps_plan(
        country="EG", city="Cairo", keyword="spice wholesaler")
    assert item_id is not None
    from buyerintel.db.engine import get_session

    s = get_session()
    item = s.get(WorkItem, item_id)
    s.close()
    assert item.job_type == "MAPS_PLAN"
    assert item.payload["country"] == "EG"
    assert item.payload["city"] == "Cairo"
    assert item.payload["keywords"] == ["spice wholesaler"]


# ------------------------------------------------------- the source label

def test_source_label_maps_and_osm(session_db, clear_cache):
    assert queries.source_label("maps:google") == "Google Maps"
    assert queries.source_label("osm") == "OpenStreetMap"
    assert queries.source_label("csv:file.csv") == "csv:file.csv"

    from buyerintel.db.engine import get_session

    s = get_session()
    s.add(Company(canonical_name="maps co", display_name="Maps Co",
                  first_source="maps:google"))
    s.add(Company(canonical_name="osm co", display_name="Osm Co",
                  first_source="osm"))
    s.commit()
    s.close()

    rows = queries.companies_table()["rows"]
    by_name = {r["name"]: r for r in rows}
    assert by_name["Maps Co"]["source"] == "Google Maps"
    assert by_name["Osm Co"]["source"] == "OpenStreetMap"
