"""SOURCE_PROBE / MINE_SOURCE tests (04_M9 s7.3 + s7.7, task M9.3.5).

The whole path runs over HTTP: a local ThreadingHTTPServer thread serves
the synthetic fixtures (tests/fixtures/sites) plus special routes
(403, empty page). Ladder config: rungs 2+ disabled - the tests exercise
rung 1 (httpx) only, deterministic and offline-safe.
"""
from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from sqlalchemy import select

from buyerintel.db.models import (
    Company,
    Expo,
    ExpoAppearance,
    ScrapeRun,
    Source,
    WorkItem,
)
from buyerintel.intake.core import IntakeRow
from buyerintel.pipeline.queue import enqueue
from buyerintel.pipeline.worker import run_worker
from buyerintel.sources.registry import upsert_source
from buyerintel.sources.scenarios import PageContext, ScenarioResult

SITES = Path(__file__).parent / "fixtures" / "sites"

# rungs 2+ off: tests exercise rung 1 (plain httpx) only
LADDER_CFG = {"ladder": {"rung2_scrapling_stealth": False,
                         "rung3_scrapling_dynamic": False,
                         "rung4_botasaurus": False,
                         "rung5_flaresolverr": False,
                         "rung6_captcha": False}}


class _RoutesHandler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, str, str]] = {}

    def do_GET(self):
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_error(404)
            return
        status, body, ctype = entry
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep the test output clean
        pass


@pytest.fixture()
def site_server():
    routes: dict[str, tuple[int, str, str]] = {}
    for path in sorted(SITES.rglob("*")):
        if path.suffix not in (".html", ".xml", ".csv"):
            continue
        rel = path.relative_to(SITES).as_posix()
        ctype = "text/html" if path.suffix == ".html" else "text/plain"
        routes[f"/{rel}"] = (200, path.read_text(encoding="utf-8"), ctype)
    routes["/blocked"] = (403, "<html><body>forbidden</body></html>", "text/html")
    routes["/empty.html"] = (200, "<html><body><p>nothing here</p></body></html>",
                             "text/html")
    # a list page whose URL carries expo keywords (s7.3 step 2 classification)
    routes["/expo/exhibitors.html"] = (
        200, (SITES / "L1" / "table.html").read_text(encoding="utf-8"),
        "text/html")
    handler = type("BoundRoutesHandler", (_RoutesHandler,), {"routes": routes})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _source_for(session, url: str, kind: str | None = "expo") -> Source:
    row = upsert_source(session, url, kind=kind)
    session.commit()
    return row


# ---------------------------------------------------------------- probe


def test_probe_good_list_becomes_active_and_enqueues_mine(session, site_server):
    from buyerintel.sources.probe import probe_source

    source = _source_for(session, f"{site_server}/L1/table.html")
    report = probe_source(session, source, render=None,
                          ladder_config=LADDER_CFG)
    session.commit()

    assert report.ok and report.mine
    assert report.status == "active"
    assert report.strategy == "L1"
    assert report.rows_found >= 5
    session.refresh(source)
    assert source.status == "active"
    assert source.next_check_at is not None
    # the dry-run scrape_run with the attempts and the sample
    run = session.scalars(select(ScrapeRun)).all()
    assert len(run) == 1
    assert run[0].ok is True
    assert run[0].strategy == "L1"
    assert run[0].rows_found >= 5
    assert run[0].sample and len(run[0].sample) <= 5
    assert any(a["scenario"] == "L1" and a["ok"] for a in run[0].attempts)
    # report.mine=True: the SOURCE_PROBE job handler turns this into a
    # MINE_SOURCE next_job (s6.1: gates never enqueue directly) - the
    # end-to-end worker test below proves the enqueue


def test_probe_classifies_kind_when_unset(session, site_server):
    from buyerintel.sources.probe import probe_source

    source = _source_for(session, f"{site_server}/expo/exhibitors.html",
                         kind=None)
    probe_source(session, source, render=None, ladder_config=LADDER_CFG)
    session.refresh(source)
    assert source.kind == "expo"


def test_probe_empty_page_gets_no_list(session, site_server):
    from buyerintel.sources.probe import probe_source

    source = _source_for(session, f"{site_server}/empty.html")
    report = probe_source(session, source, render=None,
                          ladder_config=LADDER_CFG)
    session.commit()

    assert not report.ok
    assert report.error_class == "no_list"
    session.refresh(source)
    assert source.status == "dormant"
    assert (source.fail_count or 0) == 1
    assert source.next_check_at is not None
    assert session.scalars(select(WorkItem).where(
        WorkItem.job_type == "MINE_SOURCE")).first() is None


def test_probe_shell_gets_needs_js_without_browser(session, site_server):
    from buyerintel.sources.probe import probe_source

    source = _source_for(session, f"{site_server}/D3/shell.html")
    report = probe_source(session, source, render=None,
                          ladder_config=LADDER_CFG)

    assert not report.ok
    assert report.error_class == "needs_js"
    assert any("scrapling install" in n for n in report.notes)
    session.refresh(source)
    assert source.status == "dormant"


def test_probe_403_gets_blocked(session, site_server):
    from buyerintel.sources.probe import probe_source

    source = _source_for(session, f"{site_server}/blocked")
    report = probe_source(session, source, render=None,
                          ladder_config=LADDER_CFG)

    assert not report.ok
    assert report.error_class == "blocked"
    session.refresh(source)
    assert source.status == "dormant"


# ---------------------------------------------------------------- mine


def _worker_run(session_factory, worker_id: str = "w-test") -> dict:
    from buyerintel.pipeline import jobs  # noqa: F401 - register the handlers

    return run_worker(session_factory, worker_id=worker_id, once=True)


def test_worker_runs_probe_then_mine_end_to_end(session_factory, session,
                                                site_server, tmp_path,
                                                monkeypatch):
    """THE ACCEPTANCE (part 1): probe -> mine -> intake door='A'.

    SOURCE_PROBE is enqueued by the test; the worker runs it, MINE_SOURCE
    is enqueued by the probe's next_jobs and runs, and the L1 table's rows
    reach intake (companies with door='A')."""
    # keep the learning out of the real config/sites (s7.5)
    from buyerintel.sources import recipes as recipes_mod

    monkeypatch.setattr(recipes_mod, "DEFAULT_SITES_DIR", tmp_path / "sites")
    source = _source_for(session, f"{site_server}/L1/table.html")
    assert enqueue(session, "SOURCE_PROBE", entity_type="source",
                   entity_id=source.id, payload={}, dedupe_key=None) is not None
    session.commit()

    stats = _worker_run(session_factory)

    assert stats["done"] >= 2           # SOURCE_PROBE + MINE_SOURCE
    assert stats["dead"] >= 0
    s = session_factory()
    src = s.get(Source, source.id)
    assert src.status == "active"
    runs = s.scalars(select(ScrapeRun).order_by(ScrapeRun.id)).all()
    assert len(runs) == 2               # one dry-run probe + one mine
    assert [r.ok for r in runs] == [True, True]
    companies = s.scalars(select(Company).where(
        Company.intake_door == "A")).all()
    assert len(companies) >= 5
    assert any(c.canonical_name for c in companies)
    s.close()


def test_mine_with_expo_creates_appearances(session_factory, session,
                                            site_server, tmp_path,
                                            monkeypatch):
    """THE ACCEPTANCE (part 2): MINE_SOURCE with an expo_id and year passes
    the rows to intake with the expo tuple -> editions + appearances."""
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.sources import recipes as recipes_mod

    monkeypatch.setattr(recipes_mod, "DEFAULT_SITES_DIR", tmp_path / "sites")

    source = _source_for(session, f"{site_server}/L1/table.html")
    expo = session.scalar(select(Expo).where(Expo.name == "BIOFACH"))
    assert expo is not None                      # seeded by migration 0005
    assert enqueue(session, "MINE_SOURCE", entity_type="source",
                   entity_id=source.id, payload={"expo_id": expo.id,
                                                 "year": 2026}) is not None
    session.commit()

    _worker_run(session_factory)

    s = session_factory()
    assert len(s.scalars(select(Company).where(
        Company.intake_door == "A")).all()) >= 5
    appearances = s.scalars(select(ExpoAppearance)).all()
    assert len(appearances) >= 5
    editions = s.scalars(select(ExpoAppearance.edition_id)).all()
    assert len(set(editions)) == 1               # one 2026 edition
    src = s.get(Source, source.id)
    assert src.last_mined_at is not None
    assert (src.last_rows or 0) >= 5
    mine_runs = s.scalars(select(ScrapeRun)).all()
    assert any(r.strategy == "L1" and r.ok for r in mine_runs)
    s.close()


# ------------------------------------------------------- run_ladder units


class _StubScenario:
    """A scenario stub with a fixed applies score and run result."""

    def __init__(self, sid: str, score: float, rows: int = 0,
                 error: str | None = None):
        self.id = sid
        self._score = score
        self._rows = rows
        self._error = error
        self.ran = False

    def applies(self, ctx) -> float:
        return self._score

    def run(self, ctx, *, max_pages: int) -> ScenarioResult:
        self.ran = True
        return ScenarioResult(
            ok=self._rows > 0 and self._error is None,
            rows=[IntakeRow(name=f"Stub Co {i}") for i in range(self._rows)],
            error_class=self._error)


def _ctx() -> PageContext:
    return PageContext(url="https://x.example/", html="<p>hi</p>")


def test_ladder_runs_in_score_order_and_stops_at_min_rows():
    from buyerintel.sources.scenarios import run_ladder

    first = _StubScenario("SA", 1.0, rows=2)      # applies most, runs first
    second = _StubScenario("SB", 0.5, rows=6)     # wins: 6 >= 5
    third = _StubScenario("SC", 0.4, rows=9)      # never runs: stopped at SB
    report = run_ladder(_ctx(), min_rows=5, scenarios=(first, second, third))
    assert report.winner == "SB"
    assert first.ran and second.ran and not third.ran
    assert [a["scenario"] for a in report.attempts] == ["SA", "SB"]
    assert [a["rows"] for a in report.attempts] == [2, 6]
    assert report.error_class is None


def test_ladder_recipe_overrides_order():
    from buyerintel.sources.scenarios import run_ladder

    a = _StubScenario("SA", 1.0, rows=6)
    b = _StubScenario("SB", 1.0, rows=6)
    default = run_ladder(_ctx(), min_rows=5, scenarios=(b, a))  # tie: stable
    assert default.winner in ("SA", "SB")
    report = run_ladder(_ctx(), min_rows=5, scenarios=(a, b),
                        recipe={"scenarios": ["SB"]})
    assert report.winner == "SB"                  # the recipe ran SB first


def test_ladder_error_precedence_blocked_beats_parse_empty():
    from buyerintel.sources.scenarios import run_ladder

    s = _StubScenario("SA", 1.0, rows=0, error="blocked")
    report = run_ladder(_ctx(), min_rows=5, scenarios=(s,))
    assert report.winner is None
    assert report.error_class == "blocked"


def test_ladder_nothing_applies_gets_no_list():
    from buyerintel.sources.scenarios import run_ladder

    s = _StubScenario("SA", 0.1, rows=6)          # at or below the 0.2 bar
    report = run_ladder(_ctx(), min_rows=5, scenarios=(s,))
    assert report.winner is None
    assert report.error_class == "no_list"
    assert report.applied == 0
    assert not report.attempts
