"""The self-healing pass (05_M10 17.6, M10.A.8) - the acceptance:
a BROKEN fixture-fed parser -> the health pass -> engine
`parser_pending`, a fresh capture saved, an entry in M10_REPAIRS.md
with the ready line, ONE notification call - and the router uses the
next engine. A7: the capture/notify are faked; the store + the
repairs doc live in tmp_path."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from buyerintel.db.models import SearchRun
from buyerintel.search import health as health_mod
from buyerintel.search.health import (
    clear_pending,
    health_pass,
    mark_pending,
    pending_engines,
    read_store,
    record_failure,
)


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """The store + the repairs doc + the notify script pointed OUT of
    the repo - never the repo's data/ or docs/."""
    monkeypatch.setattr(health_mod, "DEFAULT_STORE", tmp_path / "engine_health.json")
    return tmp_path


def _breaking_selftest(calls):
    def selftest(self):
        calls.append(1)
        return SimpleNamespace(ok=False, detail="parse_failed: 0 results "
                               "(page loaded, no no-results marker)")
    return selftest


def _fake_capture(files):
    def capture(session, engine, query, kind, when):
        path = str(files / f"{engine}_{kind}.html")
        files.mkdir(parents=True, exist_ok=True)
        (files / f"{engine}_{kind}.html").write_text(
            "<html>regress capture</html>", encoding="utf-8")
        return path
    return capture


def test_one_failure_is_not_pending(session, tmp_path):
    store_path = tmp_path / "store.json"
    failures = record_failure("duckduckgo", now=None, store_path=store_path)
    assert len(failures) == 1
    assert pending_engines(store_path) == []


def _all_selftests_faked(monkeypatch, broken: str):
    """EVERY adapter's selftest faked (the live selftests are the
    worker's runtime job - a test must never let them out, A7);
    `broken` fails, the rest pass."""
    from buyerintel.search.adapters import ADAPTER_CLASSES

    def fake_selftest(self, _broken=broken):
        if self.__class__.__name__ == ADAPTER_CLASSES[_broken].__name__:
            return SimpleNamespace(
                ok=False, detail="parse_failed: 0 results (page loaded, "
                                 "no no-results marker)")
        return SimpleNamespace(ok=True, detail="ok", result_count=3)

    for cls in set(ADAPTER_CLASSES.values()):
        monkeypatch.setattr(cls, "selftest", fake_selftest)


def test_the_broken_parser_becomes_pending_with_ticket_and_notification(
        session, tmp_path, monkeypatch):
    """THE ACCEPTANCE: the parser broken -> the health pass -> pending
    + a fresh capture + the M10_REPAIRS.md entry with the ready line +
    ONE notification call."""
    notified: list = []
    files = tmp_path / "regress"
    repairs = tmp_path / "M10_REPAIRS.md"
    store_path = tmp_path / "store.json"

    _all_selftests_faked(monkeypatch, broken="duckduckgo")
    # pass 1: the first broken selftest = event #1 - NOT yet pending
    out1 = health_pass(
        session, capture=_fake_capture(files), notify=lambda e, m: notified.append((e, m)),
        store_path=store_path, repairs_path=repairs)
    assert out1["pending"] == []
    assert len(notified) == 0
    assert pending_engines(store_path) == []
    # pass 2 (still broken): event #2 -> the 2-in-24h rule fires
    out2 = health_pass(
        session, capture=_fake_capture(files), notify=lambda e, m: notified.append((e, m)),
        store_path=store_path, repairs_path=repairs)

    assert "duckduckgo" in out2["pending"]
    assert pending_engines(store_path) == ["duckduckgo"]
    # a fresh capture saved (the normal + the no-results)
    assert (files / "duckduckgo_normal.html").is_file()
    assert (files / "duckduckgo_noresults.html").is_file()
    # the ticket with the ready line
    text = repairs.read_text(encoding="utf-8")
    assert "duckduckgo" in text
    assert "Repair the duckduckgo parser from" in text
    assert "engines-verify" in text
    assert "duckduckgo_normal.html" in text
    # ONE notification call (only the pass that marked it pending)
    assert len(notified) == 1
    assert "duckduckgo" in notified[0][0]


def test_searchrun_parse_failures_count_toward_the_threshold(
        session, tmp_path, monkeypatch):
    """17.6.1's OTHER event source: search-time EngineParseError hits
    (the SearchRun rows) count - one live search failure + one selftest
    failure = the 2 events in 24h -> pending, with the recapture +
    the ticket."""
    from datetime import UTC, datetime

    from buyerintel.db.models import SearchRun

    session.add(SearchRun(engine="duckduckgo", query="a live search",
                          ok=False, result_count=0,
                          error="EngineParseError: page loaded, no results, "
                                "no no-results marker",
                          started_at=datetime.now(UTC)))
    session.commit()
    notified: list = []
    files = tmp_path / "regress2"
    _all_selftests_faked(monkeypatch, broken="duckduckgo")
    out = health_pass(
        session, capture=_fake_capture(files),
        notify=lambda e, m: notified.append((e, m)),
        store_path=tmp_path / "store.json",
        repairs_path=tmp_path / "M10_REPAIRS.md")
    # the SearchRun failure (1) + the selftest failure (1) = the threshold
    assert "duckduckgo" in out["pending"]
    assert len(notified) == 1


def test_the_router_skips_a_pending_engine(session, tmp_path, monkeypatch):
    """17.6.1: the router uses the next engine - the pending engine is
    not usable, and clear_pending (a passing engines-verify) returns
    it to usable."""
    store_path = tmp_path / "engine_health.json"
    monkeypatch.setattr(health_mod, "DEFAULT_STORE", store_path)
    mark_pending("duckduckgo", store_path=store_path)
    assert pending_engines() == ["duckduckgo"]     # the DEFAULT reads it

    from buyerintel.search.router import SearchRouter

    router = SearchRouter(session, config={
        "engines": {"duckduckgo": {"enabled": True}},
        "politeness": {"default_delay_s": 0, "jitter_s": 0,
                       "cache_ttl_minutes": 60},
    })
    from datetime import UTC, datetime

    now = datetime.now(UTC)
    assert not router._usable("duckduckgo", now)   # pending -> skipped
    clear_pending("duckduckgo")
    health_mod._CACHE.update({"path": None, "mtime": None, "at": None})
    assert router._usable("duckduckgo", now)       # cleared -> usable


def test_the_store_survives_a_restart(tmp_path):
    """Persistence: the failures are on disk - a restart reads the same
    window (17.5's persistence shape for the health store)."""
    store_path = tmp_path / "store.json"
    record_failure("bing", store_path=store_path)
    record_failure("bing", store_path=store_path)
    assert len(read_store(store_path)["bing"]["failures"]) == 2
    assert pending_engines(store_path) == []     # pending needs mark_pending
    mark_pending("bing", store_path=store_path)
    assert read_store(store_path)["bing"]["pending_since"]


def test_searchrun_failures_are_the_events(session):
    """The SearchRun rows ARE failure events too (the router's
    unhealthy engines + the selftest writes) - the health pass reads
    its own selftest results, the store carries them."""
    session.add(SearchRun(engine="duckduckgo", query="selftest",
                          ok=False, result_count=0,
                          error="parse_failed: 0 results"))
    session.commit()
    rows = session.query(SearchRun).filter_by(engine="duckduckgo").all()
    assert len(rows) == 1 and not rows[0].ok


def test_cli_search_selftest_heal_runs_the_pass(session_db, monkeypatch):
    """The runtime trigger: `search-selftest --heal` runs the health
    pass after the selftest loop and reports the pending engines."""
    from typer.testing import CliRunner

    import buyerintel.search.health as health_mod
    from buyerintel.cli import app

    ran = {}

    def fake_pass(session, **kw):
        ran["called"] = True
        return {"checked": [], "pending": ["duckduckgo"],
                "fixtures": {}, "tickets": []}

    monkeypatch.setattr(health_mod, "health_pass", fake_pass)
    result = CliRunner().invoke(app, ["search-selftest", "--heal"])
    assert result.exit_code == 0, result.output
    assert ran.get("called")
    assert "duckduckgo marked parser_pending" in result.output
