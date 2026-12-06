"""The Google Maps adapter (M10.8.5's completion, 12.6's facts -
tests BEFORE the code, against the LIVE fixtures captured
2026-12-06 by the camoufox rung: the feed scrolled to the end
marker, 4 cards, two place pages). A7: the capture seam is faked -
no test touches the network."""
from __future__ import annotations

import sys

import pytest

from buyerintel.search.adapters.base import EngineQuery, SearchResult
from buyerintel.search.adapters.google_maps import (
    FIXTURES,
    GoogleMapsAdapter,
    parse_maps_cards,
    parse_maps_place,
    to_intake_rows,
)
from buyerintel.search.adapters.osm import search as osm_search

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _feed() -> str:
    return (FIXTURES / "maps_feed_inner.html").read_text(
        encoding="utf-8", errors="replace")


def _place() -> str:
    return (FIXTURES / "maps_place.html").read_text(
        encoding="utf-8", errors="replace")


@pytest.mark.skipif(not FIXTURES.is_dir() or
                    not (FIXTURES / "maps_feed_inner.html").is_file(),
                    reason="the live Maps fixtures are not on this machine")
class TestTheLiveFixtures:
    def test_parse_maps_cards_the_captured_feed(self):
        """THE LIVE CAPTURE (2026-12-06): 4 cards - the names, the
        ChIJ place ids, the lat/lng from the href, the rating/
        reviews (comma-safe), the category · address, THE PHONE."""
        cards = parse_maps_cards(_feed())
        assert cards[0]["name"] == "Khedr El Attar"
        assert cards[1]["name"] == "Heil-Herbs for import and Export"
        assert "Harraz" in cards[2]["name"]      # the bilingual label
        assert cards[3]["name"] == "HekaH"
        first = cards[0]
        assert first["place_id"].startswith("ChIJ")
        assert abs(first["lat"] - 30.0473353) < 1e-6
        assert abs(first["lng"] - 31.2603405) < 1e-6
        assert first["rating"] == 4.3
        assert first["reviews"] == 346
        assert first["category"] == "Organic shop"
        assert first["address"] == "13 Al Moez Ldin Allah Al Fatmi"
        assert first["phone"].replace(" ", "") == "01029040095"
        assert "Opens" in (first["hours"] or "")
        # Harraz's comma review count parses
        assert cards[2]["rating"] == 4.4
        assert cards[2]["reviews"] == 2647
        # HekaH: honestly no reviews
        assert cards[3]["rating"] is None and cards[3]["reviews"] is None
        assert cards[3]["category"] == "Herb shop"

    def test_parse_maps_place_the_captured_panel(self):
        """The place page (Khedr - the LIVE click): the address
        button, the phone button, the coordinates. THE NEIGHBOR
        RULE: the DOM preloads the neighbors' data - the only
        website anchor on this page is Heil-Herbs's (a DIFFERENT
        place); the parser takes a website only when the anchor's
        label names THIS place - so None here, never a neighbor's
        site."""
        p = parse_maps_place(_place())
        assert p["name"] == "Khedr El Attar"
        assert p["address"].startswith("13 Al Moez")
        assert p["phone"].replace(" ", "") == "01029040095"
        assert p["website"] is None
        assert abs(p["lat"] - 30.0473353) < 1e-6

    def test_to_intake_rows_the_google_host_is_never_a_website(self):
        """12.2: a Maps/Google host is never a company website - the
        cards' url (a google host) never lands in the IntakeRow's
        website; the phone rides the row's phones."""
        cards = parse_maps_cards(_feed())
        results = [
            SearchResult(engine="google_maps", title=c["name"],
                         url=c["url"],
                         extra={"place_id": c["place_id"],
                                "rating": c["rating"],
                                "reviews": c["reviews"],
                                "category": c["category"],
                                "address": c["address"],
                                "lat": c["lat"], "lng": c["lng"],
                                "phone": c["phone"]})
            for c in cards]
        rows = to_intake_rows(results)
        assert len(rows) == 4
        for row in rows:
            assert row.website is None        # the cards carry no
            # website; a google-host url never becomes one
        assert rows[0].name == "Khedr El Attar"
        assert rows[0].extra["place_id"].startswith("ChIJ")
        assert rows[0].category == "Organic shop"
        assert rows[0].phones == ["010 29040095"]

    def test_the_adapter_search_through_the_fake_capture(self):
        """The router contract: the adapter's search(q) -> the
        SearchResults - the CAPTURE SEAM is injected (A7: no network);
        the real capture runs only in the maps jobs."""
        adapter = GoogleMapsAdapter()

        def fake_capture(query_text):
            assert "herbs" in query_text
            return _feed()

        results = adapter.search(
            EngineQuery(text="herbs wholesaler in Cairo"),
            capture=fake_capture)
        assert len(results) == 4
        assert results[0].engine == "google_maps"
        assert results[0].title == "Khedr El Attar"
        assert results[0].extra["phone"] == "010 29040095"

    def test_selftest_is_the_fixture_reparse_offline(self):
        """The verified semantics: the selftest re-parses the repo's
        own fixture - offline, no live probe."""
        out = GoogleMapsAdapter().selftest()
        assert out.ok is True
        assert out.status == "ok"


class TestTheOsmTailRetry:
    def test_the_phrase_geocodes_the_tail(self, monkeypatch):
        """THE LIVE FIND: 'herbs wholesaler in Cairo' is no Nominatim
        area - the adapter retries the tail after the last ' in '."""
        import buyerintel.search.adapters.osm as osm_mod

        tried: list = []

        def fake_json(url, *, params=None, data=None):
            if "nominatim" in url:
                tried.append((params or {}).get("q"))
                if " in " in (params or {}).get("q", ""):
                    raise osm_mod.EngineError("osm",
                                              "nominatim: no area found")
                assert (params or {}).get("q") == "Cairo"
                return [{"name": "Cairo", "lat": 30.0, "lon": 31.0,
                         "boundingbox": ["29.9", "31.1", "30.2", "31.3"]}]
            return {"elements": []}     # overpass: empty (offline test)

        monkeypatch.setattr(osm_mod, "_get_json", fake_json)
        monkeypatch.setattr(osm_mod.time, "sleep", lambda s: None)
        results = osm_search(
            EngineQuery(text="herbs wholesaler in Cairo"), session=None)
        assert tried == ["herbs wholesaler in Cairo", "Cairo"]
        assert results == []
