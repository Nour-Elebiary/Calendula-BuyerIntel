"""OSM maps adapter (04_M9 s8.6, task M9.5.5).

Free, no key: Nominatim resolves the place to an area, then one Overpass
query for features with `website`/`contact:website`/`phone`/`contact:phone`
AND one of the documented shop tags. The tags were chosen AFTER reading the
current OSM wiki (Key:shop) and saving real responses as fixtures
(2026-11-28, Hamburg bbox, 30 elements) - per the spec, never guessed:

    shop=wholesale|food|herbalist|spices|tea|health_food

Usage rules honored: requests identify with the engines.yaml politeness
`user_agent`, at most 1 request per second between the two calls, and the
parsed results are cached in `search_cache` (when the caller passes a
session). Each element becomes a `SearchResult` (map fields in `extra`,
s8.1) and - the s8.6 deliverable - an `IntakeRow` (`rows()`/`to_intake_rows`)
with name, address (addr:*), phone, website and city.
"""

from __future__ import annotations

import time

import httpx

from buyerintel.search.adapters.base import (
    EngineError,
    EngineQuery,
    SearchResult,
    SelftestResult,
)

# the documented values (OSM wiki Key:shop, read 2026-11-28)
SHOP_TAGS = ("wholesale", "food", "herbalist", "spices", "tea", "health_food")
CONTACT_FILTERS = ("website", "contact:website", "phone", "contact:phone")

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_URL = "https://overpass-api.de/api/interpreter"
MIN_INTERVAL_S = 1.0  # at most 1 request per second (s8.6)


def _user_agent() -> str:
    from buyerintel.config import load_yaml

    return (load_yaml("engines.yaml").get("politeness") or {}).get("user_agent") or "buyerintel"


def build_overpass_query(bbox: tuple[float, float, float, float]) -> str:
    """One union query: the shop tags x the four contact-tag filters."""
    south, west, north, east = bbox
    box = f"({south},{west},{north},{east})"
    regex = "^(" + "|".join(SHOP_TAGS) + ")$"
    statements = "".join(f"nwr['shop'~'{regex}']['{tag}']{box};" for tag in CONTACT_FILTERS)
    return f"[out:json][timeout:60];({statements});out center tags 30;"


def parse_nominatim(data: dict) -> dict:
    """The first hit -> {name, bbox (south, west, north, east), osm_type, osm_id}."""
    rows = data.get("results") if isinstance(data, dict) else None
    hits = rows if isinstance(rows, list) and rows else (data if isinstance(data, list) else [])
    if not hits:
        raise EngineError("osm", "nominatim: no area found")
    hit = hits[0]
    bb = [float(x) for x in hit["boundingbox"]]  # south, north, west, east
    return {
        "name": hit.get("display_name") or "",
        "bbox": (bb[0], bb[2], bb[1], bb[3]),
        "osm_type": hit.get("osm_type"),
        "osm_id": hit.get("osm_id"),
    }


def parse_overpass(data: dict) -> list[SearchResult]:
    """Elements -> SearchResults; map fields live in `extra` (s8.1)."""
    out: list[SearchResult] = []
    for element in data.get("elements") or []:
        tags = element.get("tags") or {}
        name = (tags.get("name") or "").strip()
        if not name:
            continue
        website = tags.get("website") or tags.get("contact:website") or ""
        extra = {
            "website": website,
            "phone": tags.get("phone") or tags.get("contact:phone") or "",
            "city": tags.get("addr:city") or "",
            "postcode": tags.get("addr:postcode") or "",
            "address_street": tags.get("addr:street") or "",
            "address_housenumber": tags.get("addr:housenumber") or "",
            "category": tags.get("shop") or "",
            "osm_type": element.get("type"),
            "osm_id": element.get("id"),
        }
        out.append(
            SearchResult(
                engine="osm", title=name, url=website or "", extra=extra, rank=len(out) + 1
            )
        )
    return out


def to_intake_rows(results: list[SearchResult]) -> list:
    """Map results -> IntakeRows (s8.6): name, address (addr:*), phone,
    website and city."""
    from buyerintel.intake.core import IntakeRow

    rows = []
    for result in results:
        extra = result.extra or {}
        parts = [p for p in (extra.get("address_street"), extra.get("address_housenumber")) if p]
        address = " ".join(parts)
        tail = [p for p in (extra.get("postcode"), extra.get("city")) if p]
        if tail:
            address = ", ".join([address, " ".join(tail)]) if address else " ".join(tail)
        rows.append(
            IntakeRow(
                name=result.title,
                website=extra.get("website") or None,
                phones=[extra["phone"]] if extra.get("phone") else [],
                city=extra.get("city") or None,
                address=address or None,
                category=extra.get("category") or None,
                source_url=result.url or None,
                extra={
                    "osm_type": extra.get("osm_type"),
                    "osm_id": extra.get("osm_id"),
                    "adapter": "osm",
                },
            )
        )
    return rows


def _cache_key(query: str) -> str:
    from buyerintel.search.router import cache_key

    return cache_key("osm", f"maps:{query}")


def _cache_get(session, key: str) -> list[SearchResult] | None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select

    from buyerintel.db.models import SearchCache

    row = session.scalar(select(SearchCache).where(SearchCache.cache_key == key))
    if row is None or not row.results_json:
        return None
    fetched = row.fetched_at
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=UTC)
    if datetime.now(UTC) - fetched > timedelta(hours=24):
        return None
    return [SearchResult(**item) for item in row.results_json]


def _cache_put(session, key: str, results: list[SearchResult]) -> None:
    from buyerintel.db.models import SearchCache

    session.add(
        SearchCache(engine="osm", cache_key=key, results_json=[r.as_dict() for r in results])
    )


def _get_json(url: str, *, params=None, data=None) -> dict:
    headers = {"User-Agent": _user_agent()}
    try:
        response = (
            httpx.get(url, params=params, headers=headers, timeout=30)
            if data is None
            else httpx.post(url, data=data, headers=headers, timeout=120)
        )
    except httpx.HTTPError as exc:
        raise EngineError("osm", f"network error: {exc}") from exc
    if response.status_code != 200:
        raise EngineError("osm", f"status {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise EngineError("osm", f"non-JSON response: {exc}") from exc


def search_rows(q: EngineQuery, *, session=None) -> list:
    """Nominatim -> Overpass -> parse -> IntakeRows (the s8.6 path)."""
    results = search(q, session=session)
    return to_intake_rows(results)


def search(q: EngineQuery, *, session=None) -> list[SearchResult]:
    """The s8.1 contract: the same results as SearchResult objects.

    THE LIVE FIND (2026-12-06): the maps phrase ("herbs wholesaler in
    Cairo") is no Nominatim area - the geocode retries the tail after
    the last ' in ' (the Tile.query's shape: '<keyword> in <city>').
    """
    key = _cache_key(q.text)
    if session is not None:
        cached = _cache_get(session, key)
        if cached is not None:
            return cached
    area = None
    try:
        area = parse_nominatim(
            _get_json(NOMINATIM_URL, params={"q": q.text, "format": "json", "limit": 1})
        )
    except EngineError:
        # the phrase is not a place: the tail after the last ' in '
        # (the maps job's '<keyword> in <city>' shape)
        if " in " in q.text:
            tail = q.text.rsplit(" in ", 1)[1].strip()
            if tail and tail != q.text:
                area = parse_nominatim(
                    _get_json(NOMINATIM_URL, params={"q": tail, "format": "json", "limit": 1})
                )
        else:
            raise
    time.sleep(MIN_INTERVAL_S)  # at most 1 request per second
    data = _get_json(OVERPASS_URL, data={"data": build_overpass_query(area["bbox"])})
    results = parse_overpass(data)
    if session is not None:
        _cache_put(session, key, results)
    return results


class OsmAdapter:
    """s8.1 contract object for the osm engine (free, no key)."""

    name = "osm"

    def search(self, q: EngineQuery, *, session=None) -> list[SearchResult]:
        return search(q, session=session)

    def rows(self, q: EngineQuery, *, session=None) -> list:
        """The s8.6 deliverable: IntakeRows for the maps purpose."""
        return search_rows(q, session=session)

    def selftest(self) -> SelftestResult:
        """One real Nominatim + Overpass round trip: features -> ok; a
        network/HTTP block -> blocked (s8.7 vocabulary)."""
        try:
            area = parse_nominatim(
                _get_json(NOMINATIM_URL, params={"q": "Hamburg", "format": "json", "limit": 1})
            )
            time.sleep(MIN_INTERVAL_S)
            data = _get_json(OVERPASS_URL, data={"data": build_overpass_query(area["bbox"])})
        except EngineError as exc:
            return SelftestResult(
                engine=self.name, ok=False, detail=f"blocked: {exc}", status="blocked"
            )
        except Exception as exc:  # noqa: BLE001
            return SelftestResult(
                engine=self.name, ok=False, detail=str(exc)[:200], status="blocked"
            )
        rows = parse_overpass(data)
        return SelftestResult(
            engine=self.name,
            ok=True,
            detail=f"live: {len(rows)} features",
            status="ok",
            result_count=len(rows),
        )
