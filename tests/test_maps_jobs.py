"""The Maps job handlers (M10.8.5 - tests BEFORE the code): MAPS_PLAN
expands the tiles into MAPS_SEARCH jobs (the payload's keywords and
city honored; the dedupe keys are the plan's stable keys; re-running
creates none), MAPS_SEARCH runs ONE Maps search through the router
(query_type=maps -> the purpose order: google_maps (the A4 stub,
skipped) then osm (working)), the results -> IntakeRows -> intake
(door B, source 'maps:<engine>'), the counts in the result, a
search_run recorded with the work_item link (the health pass's
event source; ok=False with error=None is an honest ZERO, never a
parse failure). A7: fakes; no test touches the network."""
from __future__ import annotations

import sys

import pytest

from buyerintel.db.models import Company, SearchRun, WorkItem
from buyerintel.pipeline.jobs.maps import maps_plan_job, maps_search_job
from buyerintel.pipeline.queue import enqueue
from buyerintel.search.adapters.base import SearchResult
from buyerintel.search.router import RouterStats

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _item(session, job_type, payload, **kw) -> WorkItem:
    item_id = enqueue(session, job_type, payload=payload, **kw)
    assert item_id is not None
    session.flush()
    return session.get(WorkItem, item_id)


def _osm_result(title="Cairo Herbs Trading", rank=1) -> SearchResult:
    return SearchResult(
        engine="osm", title=title,
        url="https://cairo-herbs.example.com",
        extra={"website": "https://cairo-herbs.example.com",
               "phone": "+20 2 1234 5678", "city": "Cairo",
               "address_street": "El Tahrir St", "category": "wholesale",
               "osm_type": "node", "osm_id": 12345 + rank},
        rank=rank)


class _FakeRouter:
    used = ["osm"]

    def __init__(self, results):
        self.results = results

    def search(self, query, **kwargs):
        return list(self.results), RouterStats(used=["osm"])


def test_maps_search_creates_companies_via_intake(session, monkeypatch):
    """THE ACCEPTANCE: one MAPS_SEARCH job - the router's results ->
    IntakeRows -> intake (door B, source maps:osm) - the company row
    exists, the search_run is linked to the work item."""
    import buyerintel.pipeline.jobs.maps as maps_mod

    session.info["audit_source"] = "test"
    item = _item(session, "MAPS_SEARCH",
                 {"query": "importer herbs in Cairo", "lat": 30.04,
                  "lng": 31.23, "zoom": None, "country": "EGY",
                  "city": "Cairo", "max_results": 100, "detail": False})
    monkeypatch.setattr(maps_mod, "_router",
                        lambda s: _FakeRouter([_osm_result()]))
    out = maps_search_job(session, item)
    assert out.status == "done"
    assert out.result["ok"] is True
    assert out.result["engine"] == "osm"
    assert out.result["intake_created"] == 1

    co = session.query(Company).one()
    assert co.canonical_name == "cairo herbs trading"   # the intake's
    # normalized canonical name
    run = session.query(SearchRun).one()
    assert run.work_item_id == item.id
    assert run.query_type == "maps" and run.ok is True


def test_maps_search_zero_results_is_honest(session, monkeypatch):
    """0 results: nothing created, ok=False with error=None (an honest
    ZERO - the health pass counts only rows WITH an error)."""
    import buyerintel.pipeline.jobs.maps as maps_mod

    session.info["audit_source"] = "test"
    item = _item(session, "MAPS_SEARCH",
                 {"query": "importer herbs in Nowhere", "lat": 0.0,
                  "lng": 0.0, "zoom": None, "country": "EGY",
                  "city": "Nowhere", "max_results": 100, "detail": False})
    monkeypatch.setattr(maps_mod, "_router", lambda s: _FakeRouter([]))
    out = maps_search_job(session, item)
    assert out.status == "done"
    assert out.result["ok"] is False and out.result["error"] is None
    assert session.query(Company).all() == []
    run = session.query(SearchRun).one()
    assert run.ok is False and run.error is None


def test_maps_search_anchor_is_the_city(monkeypatch):
    """THE LIVE FIND: the keyword phrase is no Nominatim area - the
    CITY (+ country) is the geocode anchor sent to the router; the
    search_run still records the tile's ORIGINAL query."""
    from buyerintel.pipeline.jobs.maps import maps_search_job

    seen: dict = {}

    class _Router:
        used = ["osm"]

        def search(self, anchor, **kwargs):
            seen["anchor"] = anchor
            return [], RouterStats(used=["osm"])

    import buyerintel.pipeline.jobs.maps as maps_mod

    item = _SimpleItem({"query": "importer herbs in Istanbul",
                        "lat": 41.01, "lng": 28.97, "zoom": None,
                        "country": "TUR", "city": "Istanbul",
                        "max_results": 30, "detail": False})
    monkeypatch.setattr(maps_mod, "_router", lambda s: _Router())
    maps_search_job(_MemSession(), item)
    assert seen["anchor"] == "Istanbul, Turkiye"   # THE LIVE FIND: the
    # ISO3 'TUR' geocodes to a company - the canonical NAME is the anchor


class _MemSession:
    """A session stand-in: SearchRun rows collected, flush no-op."""
    def __init__(self):
        self.adds = []

    def add(self, row):
        self.adds.append(row)

    def flush(self):
        pass


class _SimpleItem:
    def __init__(self, payload):
        self.payload = payload
        self.id = 1


def test_maps_search_anchor_falls_back_to_the_query(monkeypatch):
    """No city in the payload: the query itself is the anchor."""
    from buyerintel.pipeline.jobs.maps import maps_search_job

    seen: dict = {}

    class _Router:
        used = ["osm"]

        def search(self, anchor, **kwargs):
            seen["anchor"] = anchor
            return [], RouterStats(used=["osm"])

    import buyerintel.pipeline.jobs.maps as maps_mod

    monkeypatch.setattr(maps_mod, "_router", lambda s: _Router())
    maps_search_job(_MemSession(),
                    _SimpleItem({"query": "wholesale in Cairo"}))
    assert seen["anchor"] == "wholesale in Cairo"


def test_maps_search_without_query_dead_letters(session):
    """s6.2: a missing payload key is a ValueError - the worker
    dead-letters the item."""
    session.info["audit_source"] = "test"
    item = _item(session, "MAPS_SEARCH", {"country": "EGY"})
    with pytest.raises(ValueError):
        maps_search_job(session, item)


def test_maps_plan_expands_the_country_with_the_payload_keywords(session):
    """MAPS_PLAN {country, keywords}: the MAPS_SEARCH jobs carry the
    payload's keyword (not the default cross product), the stable
    dedupe keys, priority below interactive."""
    session.info["audit_source"] = "test"
    item = _item(session, "MAPS_PLAN",
                 {"country": "TUR", "keywords": ["importer herbs"],
                  "min_pop": 1000000})     # Istanbul/Ankara class cities
    out = maps_plan_job(session, item)
    assert out.status == "done"
    assert out.result["enqueued"] > 0
    jobs = session.query(WorkItem).filter(
        WorkItem.job_type == "MAPS_SEARCH").all()
    assert jobs
    for j in jobs:
        assert "importer herbs" in (j.payload or {})["query"]
        assert (j.payload or {})["country"] == "TUR"
        assert (j.dedupe_key or "").startswith("maps:TUR:")
        assert j.priority == 60


def test_maps_plan_rerun_creates_nothing(session):
    """The dedupe: re-running the SAME completed plan enqueues nothing
    (the active twins) - a min_pop=3M plan (Istanbul+Ankara, 18
    tiles) sits under the 30/night cap, so the first run completes
    the plan."""
    session.info["audit_source"] = "test"
    payload = {"country": "TUR", "keywords": ["importer herbs"],
               "min_pop": 3000000}
    first = maps_plan_job(session, _item(session, "MAPS_PLAN", dict(payload)))
    session.flush()
    second = maps_plan_job(session, _item(session, "MAPS_PLAN",
                                          dict(payload)))
    assert first.result["enqueued"] == first.result["tiles"]
    assert first.result["enqueued"] > 0
    # the SECOND plan: the tiles were created within refresh_days ->
    # the refresh-window SKIP catches them (recent_skipped), no new
    # jobs, no twin collisions needed
    assert second.result["enqueued"] == 0
    assert second.result["recent_skipped"] == first.result["enqueued"]


def test_maps_plan_without_country_dead_letters(session):
    session.info["audit_source"] = "test"
    item = _item(session, "MAPS_PLAN", {"keywords": ["importer herbs"]})
    with pytest.raises(ValueError):
        maps_plan_job(session, item)


def test_maps_plan_pending_geo_sync_is_honest(session, monkeypatch):
    """A country without a cities file: the honest 'pending geo-sync'
    (no city invented, no jobs)."""

    session.info["audit_source"] = "test"

    def fake_expand(session_, **kwargs):
        return {"countries": ["ZZZ"], "pending_geo_sync": ["ZZZ"],
                "tiles": 0, "recent_skipped": 0, "enqueued": 0,
                "deduped": 0}

    monkeypatch.setattr("buyerintel.geo.plan.expand_plan", fake_expand)
    item = _item(session, "MAPS_PLAN", {"country": "ZZZ"})
    out = maps_plan_job(session, item)
    assert out.status == "done"
    assert out.result["pending_geo_sync"] == ["ZZZ"]
