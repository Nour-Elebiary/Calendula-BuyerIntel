"""EXPO_REFRESH tests (04_M9 s7.6, task M9.3.7).

Static fixtures (JSON-LD Event and plain-text dates) are served over a
local http.server; `today` is injected relative to the fixture dates so
the tests never rot. The worker test builds its page dynamically (the
real handler runs with the real today).
"""
from __future__ import annotations

import threading
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from buyerintel.db.models import Expo, ExpoEdition, Source, WorkItem
from buyerintel.sources.registry import upsert_source
from buyerintel.timeutil import utcnow

SITES = Path(__file__).parent / "fixtures" / "sites" / "expo_refresh"

LADDER_CFG = {"ladder": {"rung2_scrapling_stealth": False,
                         "rung3_scrapling_dynamic": False,
                         "rung4_botasaurus": False,
                         "rung5_flaresolverr": False,
                         "rung6_captcha": False}}

# the fixture dates (kept fixed in the files)
EVENT_START = date(2027, 2, 3)     # JSON-LD Event fixture
TEXT_START = date(2028, 10, 15)    # plain-text fixture
PAST_START = date(2026, 10, 5)     # past-dates fixture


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


def _load(name: str) -> str:
    return (SITES / name).read_text(encoding="utf-8")


@pytest.fixture()
def site_server():
    routes: dict[str, tuple[int, str, str]] = {
        "/event.html": (200, _load("event_jsonld.html"), "text/html"),
        "/text.html": (200, _load("text_dates.html"), "text/html"),
        "/past.html": (200, _load("past_dates.html"), "text/html"),
        "/changed.html": (200, _load("changed_list.html"), "text/html"),
        "/blocked": (403, "<html><body>forbidden</body></html>", "text/html"),
        # the mine test reuses the static L1 table fixture from tests/fixtures/sites
        "/L1/table.html": (
            200,
            (SITES.parent / "L1" / "table.html").read_text(encoding="utf-8"),
            "text/html"),
    }
    handler = type("BoundRoutesHandler", (_RoutesHandler,), {"routes": routes})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {"base": f"http://127.0.0.1:{server.server_address[1]}",
               "routes": routes}
    finally:
        server.shutdown()
        server.server_close()


def _expo(session, base: str, page: str, **kw) -> Expo:
    expo = Expo(name=kw.pop("name", "Test Expo"), website=f"{base}/{page}",
                **kw)
    session.add(expo)
    session.commit()
    return expo


def _source_for(session, url: str, recipe: str | None = None) -> Source:
    row = upsert_source(session, url, kind="expo", recipe=recipe)
    session.commit()
    return row


def _clear_cache(session) -> None:
    """The ladder caches pages for 7 days; tests that swap the served page
    must clear the cache to see the new content."""
    from buyerintel.db.models import SearchCache

    session.execute(delete(SearchCache))
    session.commit()


# ------------------------------------------------------------- the rungs


def test_jsonld_event_dates_venue_city_and_list_url(session, site_server):
    """JSON-LD Event first: dates, venue, city, list URL; 68 days ahead ->
    the soon window (+7d) and status upcoming; one edition per year."""
    from buyerintel.sources.expo_refresh import expo_refresh

    today = EVENT_START - timedelta(days=68)
    expo = _expo(session, site_server["base"], "event.html")

    summary = expo_refresh(session, expo, ladder_config=LADDER_CFG,
                           today=today)
    session.commit()

    assert summary["ok"]
    assert summary["years"] == [2027]
    session.refresh(expo)
    assert expo.next_start == EVENT_START
    assert expo.next_end == date(2027, 2, 7)
    assert expo.status == "upcoming"
    assert expo.venue == "Koelnmesse"
    assert expo.city == "Cologne"
    assert expo.exhibitor_list_url == \
        f"{site_server['base']}/exhibitors-a"
    assert expo.last_checked_at is not None
    assert summary["next_check_days"] == 7                    # soon window
    edition = session.scalar(select(ExpoEdition).where(
        ExpoEdition.expo_id == expo.id, ExpoEdition.year == 2027))
    assert edition is not None
    assert edition.start_date == EVENT_START
    assert edition.end_date == date(2027, 2, 7)
    assert "new edition year 2027" in " ".join(summary["changes"])


def test_text_dates_far_future_gets_the_later_window(session, site_server):
    from buyerintel.sources.expo_refresh import expo_refresh

    today = TEXT_START - timedelta(days=400)
    expo = _expo(session, site_server["base"], "text.html")

    summary = expo_refresh(session, expo, ladder_config=LADDER_CFG,
                           today=today)
    session.commit()

    assert summary["ok"] and summary["years"] == [2028]
    session.refresh(expo)
    assert expo.next_start == TEXT_START
    assert expo.next_end == date(2028, 10, 19)
    assert expo.status == "upcoming"
    assert expo.venue is None          # plain text: no JSON-LD, no invention
    assert summary["next_check_days"] == 30                   # later window


def test_past_dates_get_the_past_window(session, site_server):
    from buyerintel.sources.expo_refresh import expo_refresh

    today = PAST_START + timedelta(days=53)   # well after the event
    expo = _expo(session, site_server["base"], "past.html")

    summary = expo_refresh(session, expo, ladder_config=LADDER_CFG,
                           today=today)
    session.commit()

    assert summary["ok"] and summary["years"] == [2026]
    session.refresh(expo)
    assert expo.next_start == PAST_START
    assert expo.status == "past"
    assert summary["next_check_days"] == 90                   # past window


def test_changed_list_url_and_new_year_are_changes(session, site_server):
    """A changed exhibitor-list URL and a new edition year are both changes
    (s7.6 item 3); the trigger year prefers the new edition."""
    from buyerintel.sources.expo_refresh import expo_refresh

    today = EVENT_START - timedelta(days=68)
    expo = _expo(session, site_server["base"], "event.html")
    expo_refresh(session, expo, ladder_config=LADDER_CFG, today=today)
    session.commit()
    old_url = expo.exhibitor_list_url

    site_server["routes"]["/event.html"] = \
        (200, _load("changed_list.html"), "text/html")
    _clear_cache(session)

    summary = expo_refresh(session, expo, ladder_config=LADDER_CFG,
                           today=today)
    session.commit()

    text = " ".join(summary["changes"])
    assert "list URL changed" in text
    assert "new edition year 2028" in text
    assert summary["trigger_year"] == 2028
    assert expo.exhibitor_list_url != old_url


def test_refresh_without_website_or_blocked_is_reported(session, site_server):
    from buyerintel.sources.expo_refresh import expo_refresh

    bare = Expo(name="Bare Expo")
    session.add(bare)
    session.commit()
    summary = expo_refresh(session, bare, ladder_config=LADDER_CFG)
    assert not summary["ok"]
    assert "no website" in " ".join(summary["notes"])

    blocked = _expo(session, site_server["base"], "blocked")
    summary = expo_refresh(session, blocked, ladder_config=LADDER_CFG)
    assert not summary["ok"]
    assert any("blocked" in n for n in summary["notes"])
    session.refresh(blocked)
    assert blocked.next_start is None          # unchanged on failure


# ---------------------------------------------------------------- jobs


def test_worker_expo_refresh_enqueues_mine_source(session_factory, session,
                                                  site_server, tmp_path,
                                                  monkeypatch):
    """The EXPO_REFRESH job runs via the worker; a change + expo.source_id
    enqueues MINE_SOURCE with {expo_id, year}."""
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.pipeline.worker import run_worker
    from buyerintel.sources import recipes as recipes_mod

    monkeypatch.setattr(recipes_mod, "DEFAULT_SITES_DIR", tmp_path / "sites")
    # the handler runs with the real today: build the page dynamically
    start = utcnow().date() + timedelta(days=400)
    end = start + timedelta(days=4)
    page = (f"<html><head><title>Future Fair {start.year}</title></head>"
            f"<body><p>Dates: "
            f"{start.strftime('%d %B %Y').lstrip('0')} - "
            f"{end.strftime('%d %B %Y').lstrip('0')}. Don't miss it.</p>"
            f"<a href='/exhibitors'>Exhibitors</a></body></html>")
    site_server["routes"]["/future.html"] = (200, page, "text/html")

    source = upsert_source(session, f"{site_server['base']}/exhibitors",
                           kind="expo")
    expo = Expo(name="Future Fair", website=f"{site_server['base']}/future.html",
                source_id=source.id)
    session.add(expo)
    session.commit()
    assert enqueue(session, "EXPO_REFRESH", entity_type="expo",
                   entity_id=expo.id, payload={}) is not None
    session.commit()

    from buyerintel.pipeline import jobs  # noqa: F401 - register handlers

    run_worker(session_factory, worker_id="w-expo", once=True)

    s = session_factory()
    mine = s.scalars(select(WorkItem).where(
        WorkItem.job_type == "MINE_SOURCE")).all()
    assert len(mine) == 1
    assert mine[0].payload == {"expo_id": expo.id, "year": start.year}
    assert mine[0].entity_id == source.id
    s.close()


def test_mine_writes_edition_counts(session, site_server, tmp_path,
                                    monkeypatch):
    """s7.6 item 4: MINE_SOURCE with an expo writes the edition's
    exhibitor_count and mined_at."""
    from buyerintel.sources import recipes as recipes_mod
    from buyerintel.sources.probe import mine_source

    monkeypatch.setattr(recipes_mod, "DEFAULT_SITES_DIR", tmp_path / "sites")
    source = upsert_source(session, f"{site_server['base']}/L1/table.html",
                           kind="expo")
    # migration 0005 seeds the expo maps' rows in fresh databases - reuse
    expo = session.scalar(select(Expo).where(Expo.name == "BIOFACH"))
    if expo is None:
        expo = Expo(name="BIOFACH",
                    website=f"{site_server['base']}/L1/table.html")
        session.add(expo)
    expo.source_id = source.id
    expo.website = f"{site_server['base']}/L1/table.html"
    session.commit()

    summary = mine_source(session, source, expo_id=expo.id, year=2027,
                          render=None, ladder_config=LADDER_CFG,
                          sites_dir=tmp_path / "sites")
    session.commit()

    assert summary["ok"] and summary["rows_new"] >= 5
    session.refresh(expo)
    edition = session.scalar(select(ExpoEdition).where(
        ExpoEdition.expo_id == expo.id, ExpoEdition.year == 2027))
    assert edition is not None
    assert edition.exhibitor_count == summary["rows_found"]
    assert edition.mined_at is not None
    assert expo.rows_last == summary["rows_found"]


# ------------------------------------------------ gap paths (M9.7.4)


def test_mk_date_rejects_impossible_dates():
    from buyerintel.sources.expo_refresh import _mk_date

    assert _mk_date(2028, 2, 30) is None
    assert _mk_date(2028, 10, 15) is not None


def test_dates_from_text_kinds():
    """_parse_date and _dates_from_text: the ISO / dot / slash / us
    kinds (s7.6's date parsing)."""
    from datetime import date

    from buyerintel.sources.expo_refresh import _dates_from_text, _parse_date

    assert _parse_date(None) is None
    assert _parse_date("2028-10-15") == date(2028, 10, 15)
    assert _parse_date("15.10.2028") == date(2028, 10, 15)
    assert _parse_date("15/10/2028") == date(2028, 10, 15)
    assert _parse_date("2028-02-30") is None           # impossible date
    # the us_range / us_single / ymd / single kinds
    start, end = _dates_from_text("<p>Dates: October 15-19, 2028</p>")[0]
    assert (start, end) == (date(2028, 10, 15), date(2028, 10, 19))
    start, end = _dates_from_text("<p>Dates: October 15, 2028</p>")[0]
    assert (start, end) == (date(2028, 10, 15), None)
    start, end = _dates_from_text("<p>Dates: 15 October 2028</p>")[0]
    assert (start, end) == (date(2028, 10, 15), None)
    start, end = _dates_from_text("<p>Dates: 2028-10-15</p>")[0]
    assert (start, end) == (date(2028, 10, 15), None)
    start, end = _dates_from_text("<p>Dates: 15.10.2028</p>")[0]
    assert (start, end) == (date(2028, 10, 15), None)


def test_events_from_jsonld_walks_graphs_and_skips_bad_blocks():
    from buyerintel.sources.expo_refresh import _event_candidate, _events_from_jsonld

    html = (
        "<script type='application/ld+json'>{not json}</script>"
        "<script type='application/ld+json'>{\"@graph\": [{\"@type\": \"Event\","
        " \"startDate\": \"2028-10-15\", \"endDate\": \"2028-10-19\","
        " \"location\": {\"name\": \"Koelnmesse\", \"address\":"
        " {\"addressLocality\": \"Cologne\"}}}]}</script>"
        "<script type='application/ld+json'>[{\"@type\": \"Event\","
        " \"startDate\": \"2029-01-10\", \"location\": \"Berlin fair\"}]</script>"
    )
    events = _events_from_jsonld(html)
    assert len(events) == 2
    start, end, venue, city = _event_candidate(events[0])
    assert (start, end) == (_date(2028, 10, 15), _date(2028, 10, 19))
    assert venue == "Koelnmesse" and city == "Cologne"
    start, end, venue, city = _event_candidate(events[1])
    assert venue == "Berlin fair" and city is None
    assert _event_candidate({"startDate": None}) is None


def _date(y, m, d):
    from datetime import date

    return date(y, m, d)


def test_find_expo_sites_fetch_failed_and_empty_page(session, monkeypatch):
    """s7.2: a blocked/unreachable top page is NOT verified (a reason,
    not an exception); an empty page likewise."""
    import buyerintel.search.run_query as rq_mod
    import buyerintel.sources.expo_sites as expo_sites
    from buyerintel.db.models import Expo
    from buyerintel.sources.expo_sites import find_expo_sites

    s = session
    s.add(Expo(name="Anuga Novermber", website=None))
    s.commit()

    class _Report:
        kept = [type("K", (), {"url": "https://anuga.example/"})()]

    monkeypatch.setattr(rq_mod, "run_query", lambda *a, **kw: _Report())

    class _DeadFetch:
        def fetch(self, url):
            raise RuntimeError("blocked: 403")

    monkeypatch.setattr(expo_sites, "_make_fetch_ladder", lambda s2: _DeadFetch())
    report = find_expo_sites(s, search=object())
    assert report["verified"] == 0
    assert report["unverified"] >= 1                     # the 8 seed expos too
    assert any("fetch failed" in r for r in report["reasons"])

    class _EmptyFetch:
        def fetch(self, url):
            return type("R", (), {"html": ""})()

    monkeypatch.setattr(expo_sites, "_make_fetch_ladder", lambda s2: _EmptyFetch())
    report = find_expo_sites(s, search=object())
    assert report["unverified"] >= 1
    assert any("empty page" in r for r in report["reasons"])


def test_verify_without_tokens_is_false():
    from buyerintel.sources.expo_sites import _verify

    assert _verify("<h1>Fair</h1>", "!!") is False      # no name tokens
