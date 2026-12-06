"""ACCESS-SELFTEST + CAPTCHA-QUOTA + ENGINES-VERIFY tests (05_M10
section 13.1 + 17.4, task M10.9.1 - tests BEFORE the code, in
access/selftest.py + access/verify.py + the four CLI commands).

- `access-selftest [--rung N] [--engines] [--challenges]`: the table
  component | state | detail - rungs 1-6 (ok / unavailable with a
  named reason / flaresolverr_down), the proxies (listed or 'none
  configured'), the engines (verified=live / parser_pending with a
  reason), the challenge kinds (captured / pending_fixture).
- `captcha-quota`: solves used and left today and this month per
  provider (the ledger's windows).
- `engines-verify [--all] [--engine NAME]`: the repo's fixtures
  re-parsed through the adapters (17.6.4) - ok/fail/pending.
- `captcha-test`: a LIVE command, NEVER run by tests (05_M10 line
  422) - only its --help/argument surface is tested here.

A7: the rung probes are INJECTED in every test (the real probes hit
the live web and belong to the command alone).
"""
from __future__ import annotations

import datetime as dt

import pytest
from typer.testing import CliRunner

from buyerintel.timeutil import utcnow

runner = CliRunner()
NOW = utcnow()


# --------------------------------------------------------- selftest rows

def _fake_probes():
    def probe(rung: int):
        return {1: (True, "200, 1256 bytes"), 2: (True, "200 (impersonate)"),
                3: (True, "browser page fetched"),
                4: (False, "unavailable: botasaurus not installed"),
                5: (False, "flaresolverr_down: not running"),
                6: (True, "solvers with a key or configured: nopecha")}[rung]
    return probe


def test_selftest_rows_cover_the_six_rungs_and_proxies(session_db):
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.db.engine import get_session

    session = get_session()
    rows = selftest_rows(session, probes=_fake_probes())
    names = [r["component"] for r in rows]
    for i in range(1, 7):
        assert f"rung {i}" in names
    assert "proxies" in names
    by = {r["component"]: r for r in rows}
    assert by["rung 1"]["state"] == "ok"
    assert by["rung 4"]["state"] == "unavailable"
    assert "botasaurus" in by["rung 4"]["detail"]
    assert by["rung 5"]["state"] == "flaresolverr_down"
    assert by["rung 6"]["state"] == "ok"
    # an empty DB: none configured (the acceptance's phrase)
    assert by["proxies"]["state"] == "none configured"


def test_selftest_rung_filter(session_db):
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.db.engine import get_session

    session = get_session()
    rows = selftest_rows(session, rung=5, probes=_fake_probes())
    assert [r["component"] for r in rows] == ["rung 5"]


def test_selftest_proxies_row_lists_the_pool(session_db):
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Proxy

    session = get_session()
    session.add(Proxy(url_hash="h1", display="http://1.2.3.4:80",
                      kind="datacenter", status="active"))
    session.add(Proxy(url_hash="h2", display="http://5.6.7.8:80",
                      status="dead"))
    session.commit()
    rows = selftest_rows(session, probes=_fake_probes())
    proxies = next(r for r in rows if r["component"] == "proxies")
    assert proxies["state"] == "ok"
    assert "1 active" in proxies["detail"]   # the dead one not counted


def test_selftest_engines_rows_verified_vs_parser_pending(session_db):
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.db.engine import get_session
    from buyerintel.search.adapters import VERIFIED

    session = get_session()
    rows = selftest_rows(session, engines=True, probes=_fake_probes())
    by = {r["component"]: r for r in rows if r["component"].startswith(
        "engine ")}
    assert by, "no engine rows"
    for engine in VERIFIED:
        row = by[f"engine {engine}"]
        assert row["state"] == "ok" and "verified=live" in row["detail"]
    # google_maps left the pending family (M10.8.5's live fixtures,
    # 2026-12-06 - it is in VERIFIED now)
    for engine in ("brave", "yandex", "baidu"):
        row = by[f"engine {engine}"]
        assert row["state"] == "parser_pending"
        assert row["detail"]                # a WRITTEN reason


def test_selftest_challenges_rows(session_db):
    from buyerintel.access.selftest import selftest_rows
    from buyerintel.db.engine import get_session

    session = get_session()
    rows = selftest_rows(session, challenges=True, probes=_fake_probes())
    ch = [r for r in rows if r["component"].startswith("challenge ")]
    assert ch, "no challenge rows"
    by = {r["component"]: r for r in rows}
    # the M10.4.2 captured kinds have fixtures
    assert by["challenge recaptcha_v2"]["state"] == "ok"
    # the pending kinds are honest
    pending = [r for r in ch if r["state"] == "pending_fixture"]
    assert pending


def test_cli_access_selftest_prints_the_table(session_db, monkeypatch):
    import buyerintel.access.selftest as st
    from buyerintel.cli import app

    monkeypatch.setattr(st, "_default_probes", _fake_probes)
    result = runner.invoke(app, ["access-selftest"])
    assert result.exit_code == 0, result.output
    for name in ("rung 1", "rung 6", "proxies"):
        assert name in result.output
    assert "unavailable" in result.output


# ---------------------------------------------------------- captcha-quota

def _seed_solves(session):
    from buyerintel.access.ledger import record_solve

    earlier_this_month = NOW - dt.timedelta(days=2)   # not today
    record_solve(session, "nopecha", "recaptcha_v2", "shop.example",
                 ok=True, now=NOW)
    record_solve(session, "nopecha", "recaptcha_v2", "shop.example",
                 ok=True, now=NOW)
    record_solve(session, "nopecha", "recaptcha_v2", "shop.example",
                 ok=True, now=earlier_this_month)


def test_quota_rows_used_and_left_per_provider(session_db):
    from buyerintel.access.selftest import quota_rows
    from buyerintel.db.engine import get_session

    session = get_session()
    _seed_solves(session)
    rows = quota_rows(session)
    by = {r["provider"]: r for r in rows}
    assert "nopecha" in by
    row = by["nopecha"]
    assert row["used_today"] == 2 and row["used_month"] == 3
    # OWNER OVERRIDE 2026-12-04: daily_solves is 0 = unlimited - the
    # ledger reports left_today None (no self-imposed cap)
    assert row["left_today"] is None


def test_cli_captcha_quota_prints_the_ledger(session_db):
    from buyerintel.cli import app
    from buyerintel.db.engine import get_session

    session = get_session()
    _seed_solves(session)
    session.close()
    result = runner.invoke(app, ["captcha-quota"])
    assert result.exit_code == 0, result.output
    assert "nopecha" in result.output
    # OWNER OVERRIDE 2026-12-04: unlimited caps - the used count prints,
    # the left column prints the unlimited marker
    assert "2" in result.output
    assert "-" in result.output


# --------------------------------------------------------- engines-verify

def test_verify_rows_parses_the_repo_fixtures():
    """17.6.4: the adapters re-parse their saved fixtures - the
    repo's bing/naver/yahoo_japan fixtures are REAL files."""
    from buyerintel.access.verify import verify_rows

    rows = verify_rows()
    by = {r["engine"]: r for r in rows}
    for engine in ("bing", "naver", "yahoo_japan"):
        row = by[engine]
        assert row["state"] == "ok", row
        assert row["fixtures"] >= 1
        assert row["verified"] == "live"
    # the engines without parsers/fixtures are honest
    assert by["brave"]["state"] in ("pending", "no_fixtures")
    assert by["brave"]["detail"]


def test_verify_rows_engine_filter():
    from buyerintel.access.verify import verify_rows

    rows = verify_rows(engine="bing")
    assert [r["engine"] for r in rows] == ["bing"]


def test_verify_rows_fails_on_a_garbage_fixture(tmp_path):
    from buyerintel.access.verify import verify_rows

    d = tmp_path
    (d / "bing.html").write_bytes(
        b"<html><body>totally not a bing page</body></html>")
    rows = verify_rows(fixtures_dir=tmp_path)
    by = {r["engine"]: r for r in rows}
    assert by["bing"]["state"] == "fail"       # 0 results = a fail
    assert by["bing"]["detail"]


def test_verify_rows_unknown_engine_is_honest():
    from buyerintel.access.verify import verify_rows

    with pytest.raises(ValueError):
        verify_rows(engine="not-an-engine")


def test_cli_engines_verify_exit_0_and_table(session_db):
    from buyerintel.cli import app

    result = runner.invoke(app, ["engines-verify", "--all"])
    assert result.exit_code == 0, result.output
    assert "bing" in result.output and "ok" in result.output


def test_cli_engines_verify_fails_on_a_broken_fixture(tmp_path,
                                                      monkeypatch):
    import buyerintel.access.verify as vr
    from buyerintel.cli import app

    (tmp_path / "bing.html").write_bytes(
        b"<html><body>totally not a bing page</body></html>")
    monkeypatch.setattr(vr, "FIXTURES_DIR", tmp_path)
    result = runner.invoke(app, ["engines-verify", "--all"])
    assert result.exit_code == 1               # an honest fail signal
    assert "FAIL" in result.output


# ------------------------------------------------------------- captcha-test

def test_captcha_test_is_registered_and_never_run_here():
    """Line 422: a LIVE command, never run by tests - the smoke
    (app --help) covers the surface."""

    from buyerintel.cli import app

    result = runner.invoke(app, ["captcha-test", "--help"])
    assert result.exit_code == 0, result.output
    assert "--kind" in result.output
    assert "live" in result.output.lower()
    # without --kind it fails fast (an argument error, no network)
    result = runner.invoke(app, ["captcha-test"])
    assert result.exit_code != 0
