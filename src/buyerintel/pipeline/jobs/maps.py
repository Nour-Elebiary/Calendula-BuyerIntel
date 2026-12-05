"""pipeline/jobs/maps.py - the Maps job handlers (M10.8.5, spec 12.3
+ 17.7): MAPS_PLAN expands one country into MAPS_SEARCH jobs (the
payload's keywords/city honored, the plan's stable dedupe keys,
priority below interactive), MAPS_SEARCH runs ONE Maps search
through the search router (query_type='maps' - the routing purposes
order: google_maps first (the A4 stub, skipped until a fixture
lands), then osm (working)) and sends the results to intake
(door='B', source='maps:<engine>', the place-id dedupe, the counts
in the result). A zero-result search is an HONEST zero (ok=False,
error=None - the health pass counts only rows WITH an error). A
Deferred (the breaker open, a challenge unsolved) defers the item
through the helper, so the plan resumes by itself (12.3)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.pipeline.jobs._defer import catches_deferred
from buyerintel.pipeline.registry import register

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome


@register("MAPS_PLAN")
@catches_deferred
def maps_plan_job(session: Session, item: WorkItem) -> JobOutcome:
    """MAPS_PLAN (spec 12.3's job catalog): payload {country,
    keywords?, min_pop?, grid?, city?} expands into MAPS_SEARCH jobs
    with dedupe_key='maps:<country>:<city>:<keyword>:<cell>' and
    priority below interactive. Re-running the same plan enqueues
    nothing (the active twins). A missing country is a ValueError
    (the worker dead-letters, s6.2)."""
    payload = item.payload or {}
    country = (payload.get("country") or "").strip()
    if not country:
        raise ValueError("MAPS_PLAN: payload requires a 'country'")
    from buyerintel.geo.plan import expand_plan
    from buyerintel.pipeline.worker import JobOutcome

    out = expand_plan(
        session, countries=[country],
        keyword_list=(payload.get("keywords") or None),
        min_pop=int(payload.get("min_pop") or 100_000),
        city=(payload.get("city") or None))
    session.commit()
    return JobOutcome(result={
        "ok": True, "country": out["countries"][0] if out["countries"]
        else country,
        "tiles": out["tiles"], "recent_skipped": out["recent_skipped"],
        "enqueued": out["enqueued"], "deduped": out["deduped"],
        "pending_geo_sync": out["pending_geo_sync"],
    })


# the answering engine's IntakeRow mapper (12.2): the OSM adapter's
# is built and live-verified; the google_maps one lands with its
# fixture (12.6's live-capture facts - no parser invented)
_TO_INTAKE = {}


def _router(session):
    """The router seam (the tests inject a fake)."""
    from buyerintel.search.router import SearchRouter

    return SearchRouter(session)


def _intake_mapper(engine: str):
    """The engine -> to_intake_rows mapper (loaded lazily so the
    module imports without the adapters' heavy imports)."""
    if engine not in _TO_INTAKE:
        if engine == "osm":
            from buyerintel.search.adapters import osm as osm_mod

            _TO_INTAKE["osm"] = osm_mod.to_intake_rows
    return _TO_INTAKE.get(engine)


@register("MAPS_SEARCH")
@catches_deferred
def maps_search_job(session: Session, item: WorkItem) -> JobOutcome:
    """MAPS_SEARCH (spec 12.3): payload {query, lat, lng, zoom,
    country, city, max_results, detail} - ONE Maps search through
    the router (the purpose order), the results -> IntakeRows ->
    intake_rows(door='B', source='maps:<engine>'), dedupe inside the
    run by the stable place id then name+address (12.2), a
    search_run recorded with the work_item link (the health pass's
    event source). The counts land in the result (12.3). A missing
    query is a ValueError (s6.2)."""
    payload = item.payload or {}
    query = (payload.get("query") or "").strip()
    if not query:
        raise ValueError("MAPS_SEARCH: payload requires a non-empty "
                         "'query'")
    from datetime import UTC, datetime

    from buyerintel.db.models import SearchRun
    from buyerintel.pipeline.worker import JobOutcome

    # THE LIVE FIND (2026-12-05): the router's osm adapter geocodes the
    # query text with Nominatim - a keyword phrase ("importer herbs in
    # Istanbul") is no area, and the ISO3 CODE ("Istanbul, TUR")
    # geocodes to a random company - only the CITY + the COUNTRY NAME
    # resolves (Istanbul, Turkiye -> the real bbox). The canonical
    # name comes from the resolve table; the keyword filtering stays
    # the shop tags' job (the adapter's contract).
    city = (payload.get("city") or "").strip()
    country = (payload.get("country") or "").strip()
    from buyerintel.resolve.countries import normalize_country

    canonical = normalize_country(country) or country
    anchor = f"{city}, {canonical}" if city and canonical else (city or query)

    router = _router(session)
    results, stats = router.search(
        anchor, query_type="maps",
        max_results=int(payload.get("max_results") or 100))
    engine = (stats.used or ["none"])[0]

    run = SearchRun(
        engine=engine, query=query, query_type="maps",
        country=country or None,
        started_at=datetime.now(UTC), ok=bool(results),
        result_count=len(results), work_item_id=item.id)
    session.add(run)
    session.flush()

    if not results:
        return JobOutcome(result={
            "ok": False, "error": None, "engine": engine,
            "results": 0, "intake_created": 0, "search_run_id": run.id})

    mapper = _intake_mapper(engine)
    if mapper is None:
        # the engine answered but has no IntakeRow mapper wired (the
        # google stub until 12.6) - the results are RECORDED (the
        # search_run row), the intake waits; never invented
        return JobOutcome(result={
            "ok": True, "engine": engine, "results": len(results),
            "intake_created": 0, "intake_skipped": "no mapper wired",
            "search_run_id": run.id})

    rows = mapper(results)
    # 12.2's dedupe: the stable place id (osm_type/osm_id) then
    # name+address - inside this run
    seen: set = set()
    deduped = []
    for r in rows:
        extra = r.extra or {}
        key = (extra.get("osm_id") and f"{extra.get('osm_type')}:"
               f"{extra.get('osm_id')}") or \
              ((r.name or "").lower(), (r.address or "").lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(r)

    from buyerintel.intake.core import intake_rows as store_intake

    outcome = store_intake(session, deduped, source=f"maps:{engine}",
                           door="B", run_id=run.id)
    return JobOutcome(result={
        "ok": True, "engine": engine, "results": len(results),
        "intake_created": len(outcome.created),
        "intake_merged": len(outcome.merged),
        "search_run_id": run.id,
    })
