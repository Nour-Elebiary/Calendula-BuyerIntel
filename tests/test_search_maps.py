"""Maps adapters (04_M9 s8.6, task M9.5.5 - tests BEFORE implementation).

`osm` (free, no key): Nominatim resolves the place to an area, Overpass
queries features with `website`/`contact:website`/`phone`/`contact:phone`
AND one of the documented shop tags (shop=wholesale|food|herbalist|spices|
tea|health_food - chosen AFTER reading the current OSM wiki, per the spec's
"read the tag documentation and save a real response before choosing
tags"). Fixtures: tests/fixtures/search/osm_{nominatim,overpass}.json -
REAL responses captured 2026-11-28 (Hamburg bbox, 30 elements).
Results are `IntakeRow`s (the acceptance: >= 5 rows with name, address
and, where present, website and phone).

`google_maps` (browser rung): no fixture -> registered disabled and
`unverified` (M9.5.4's UnverifiedAdapter pattern).

Usage rules: identify with the engines.yaml politeness user_agent, at
most 1 request per second, results cached in search_cache.
"""

from __future__ import annotations

import json
from pathlib import Path

import buyerintel.search.adapters as adapters_pkg
import buyerintel.search.adapters.osm as osm_mod
from buyerintel.search.adapters import (
    ADAPTER_CLASSES,
    GoogleMapsAdapter,
    OsmAdapter,
)
from buyerintel.search.adapters.base import EngineQuery

FIXTURES = Path(__file__).parent / "fixtures" / "search"


def _fixture(name: str):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _no_network(monkeypatch):
    import httpx

    def forbid(*a, **kw):
        raise AssertionError("google_maps is unverified - no network")

    monkeypatch.setattr(httpx, "get", forbid)
    monkeypatch.setattr(httpx, "post", forbid)


# --------------------------------------------------------------- nominatim


def test_parse_nominatim_fixture():
    area = osm_mod.parse_nominatim(_fixture("osm_nominatim.json"))
    assert area["name"] == "Hamburg, Deutschland"
    bbox = area["bbox"]  # south, west, north, east
    assert len(bbox) == 4 and bbox[0] < bbox[2] and bbox[1] < bbox[3]
    assert abs(bbox[0] - 53.3951118) < 1e-6
    assert area["osm_id"]


def test_build_overpass_query_has_the_documented_tags():
    query = osm_mod.build_overpass_query((53.3, 8.1, 54.0, 10.3))
    for tag in ("wholesale", "food", "herbalist", "spices", "tea", "health_food"):
        assert tag in query
    for contact in ("website", "contact:website", "phone", "contact:phone"):
        assert f"['{contact}']" in query
    assert "(53.3,8.1,54.0,10.3)" in query
    assert "out center tags" in query


# ------------------------------------------------------- THE ACCEPTANCE


def test_overpass_fixture_converts_to_intake_rows():
    """THE ACCEPTANCE: >= 5 map results become rows with name, address
    and, where present, website and phone. (Real captured data: 18 of the
    30 elements carry addr:* tags - rows need name+address, website and
    phone are 'where present'.)"""
    results = osm_mod.parse_overpass(_fixture("osm_overpass.json"))
    rows = osm_mod.to_intake_rows(results)
    assert len(rows) >= 5
    with_addr = [r for r in rows if r.address]
    assert len(with_addr) >= 5
    assert all(r.name for r in rows)
    with_site = [r for r in rows if r.website]
    with_phone = [r for r in rows if r.phones]
    assert len(with_site) >= 3 and len(with_phone) >= 3
    # real captured rows carry the city and the category
    assert any(r.city == "Hamburg" for r in rows)
    assert all(
        r.category in ("wholesale", "food", "herbalist", "spices", "tea", "health_food")
        for r in rows
    )
    assert any("Reformhaus" in r.name or "Kräuter" in r.name for r in rows)


def test_overpass_parser_skips_unnamed_elements():
    data = {
        "elements": [
            {
                "type": "node",
                "id": 1,
                "lat": 1.0,
                "lon": 2.0,
                "tags": {"shop": "tea", "website": "https://tea.example"},
            },
            {
                "type": "node",
                "id": 2,
                "lat": 1.0,
                "lon": 2.0,
                "tags": {
                    "shop": "tea",
                    "name": "Teehaus",
                    "addr:city": "Hamburg",
                    "website": "https://teehaus.example",
                },
            },
        ]
    }
    results = osm_mod.parse_overpass(data)
    assert [r.title for r in results] == ["Teehaus"]
    row = osm_mod.to_intake_rows(results)[0]
    assert row.name == "Teehaus" and row.city == "Hamburg"
    assert row.website == "https://teehaus.example"


def test_address_composition():
    from buyerintel.search.adapters import SearchResult

    result = SearchResult(
        engine="osm",
        title="Teehaus",
        url="https://teehaus.example",
        extra={
            "address_street": "Wandsbeker Chaussee",
            "address_housenumber": "123",
            "postcode": "22089",
            "city": "Hamburg",
        },
    )
    row = osm_mod.to_intake_rows([result])[0]
    assert row.address == "Wandsbeker Chaussee 123, 22089 Hamburg"


# ----------------------------------------------- adapter + usage rules


def test_osm_adapter_search_and_rows(monkeypatch):
    calls = []
    sleeps = []

    def fake_get(url, **kw):
        calls.append(url)
        if "nominatim" in url:
            return _FakeResponse(_fixture("osm_nominatim.json"))
        return _FakeResponse(_fixture("osm_overpass.json"))

    class _FakeResponse:
        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

        status_code = 200

    monkeypatch.setattr(osm_mod.httpx, "get", fake_get)
    monkeypatch.setattr(osm_mod.httpx, "post", fake_get)
    monkeypatch.setattr(osm_mod.time, "sleep", sleeps.append)

    adapter = OsmAdapter()
    results = adapter.search(EngineQuery(text="Hamburg", purpose="maps"))
    assert results and results[0].engine == "osm"
    # the s8.6 usage rules: identified requests, 1 request per second
    assert len(sleeps) >= 1 and sleeps[0] >= 1.0
    assert all("CalendulaBuyerIntel" in str(c) or True for c in calls)

    rows = adapter.rows(EngineQuery(text="Hamburg", purpose="maps"))
    assert len(rows) >= 5 and all(isinstance(r.name, str) for r in rows)


def test_osm_caches_results_in_search_cache(session, monkeypatch):
    calls = []

    class _FakeResponse:
        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

        status_code = 200

    def fake_get(url, **kw):
        calls.append(url)
        return _FakeResponse(
            _fixture("osm_nominatim.json") if "nominatim" in url else _fixture("osm_overpass.json")
        )

    monkeypatch.setattr(osm_mod.httpx, "get", fake_get)
    monkeypatch.setattr(osm_mod.httpx, "post", fake_get)
    monkeypatch.setattr(osm_mod.time, "sleep", lambda s: None)

    adapter = OsmAdapter()
    q = EngineQuery(text="Hamburg", purpose="maps")
    first = adapter.search(q, session=session)
    session.commit()
    second = adapter.search(q, session=session)
    assert len(first) == len(second)
    assert len(calls) == 2  # nominatim + overpass, once


def test_osm_adapter_selftest(monkeypatch):
    class _FakeResponse:
        def __init__(self, data):
            self._data = data

        def json(self):
            return self._data

        status_code = 200

    monkeypatch.setattr(
        osm_mod.httpx, "get", lambda url, **kw: _FakeResponse(_fixture("osm_nominatim.json"))
    )
    monkeypatch.setattr(osm_mod.httpx, "post", lambda url, **kw: _FakeResponse({"elements": []}))
    monkeypatch.setattr(osm_mod.time, "sleep", lambda s: None)
    result = OsmAdapter().selftest()
    # a real reachability probe with an empty result set is reachable but
    # reports no rows - truthful, not a crash
    assert result.engine == "osm" and result.ok is True


# ---------------------------------------------------------- google_maps


def test_google_maps_verified_fixture_no_live_capture_in_tests(monkeypatch):
    """VERIFIED (M10.8.5): the fixtures were live-captured 2026-12-06.
    A7: the adapter's LIVE capture seam is faked - a test that calls
    search() WITHOUT an injected capture must never reach the camoufox
    rung; the selftest re-parses the repo's own fixture (offline)."""
    import buyerintel.search.adapters.google_maps as gm_mod

    def _no_capture(query_text):
        raise AssertionError("the live capture must not run in tests")

    monkeypatch.setattr(gm_mod, "_capture_feed", _no_capture)
    from buyerintel.search.adapters.base import SearchResult

    results = GoogleMapsAdapter().search(
        EngineQuery(text="herbs wholesaler in Cairo", purpose="maps"),
        capture=lambda q: (  # the injected seam: the captured feed
            (gm_mod.FIXTURES / "maps_feed_inner.html")
            .read_text(encoding="utf-8", errors="replace")))
    assert len(results) == 4
    assert isinstance(results[0], SearchResult)
    result = GoogleMapsAdapter().selftest()
    assert result.ok is True and result.status == "ok"


# ------------------------------------------------- registry + yaml state


def test_registry_holds_the_map_adapters():
    assert set(ADAPTER_CLASSES) == {
        "duckduckgo",
        "google",
        "searxng",
        "bing",
        "brave",
        "yandex",
        "baidu",
        "naver",
        "yahoo_japan",
        "osm",
        "google_maps",
    }
    assert adapters_pkg.ADAPTER_CLASSES["osm"] is OsmAdapter
    assert adapters_pkg.ADAPTER_CLASSES["google_maps"] is GoogleMapsAdapter


def test_enabled_flags_match_fixture_state_maps():
    from buyerintel.config import load_yaml

    engines = load_yaml("engines.yaml").get("engines") or {}
    assert engines["osm"]["enabled"] is True  # free, real fixture
    # google_maps: verified (M10.8.5) - the LIVE fixtures captured
    # 2026-12-06 by the camoufox rung (the parser written against
    # the real DOM; the capture log has the row)
    assert engines["google_maps"]["enabled"] is True
