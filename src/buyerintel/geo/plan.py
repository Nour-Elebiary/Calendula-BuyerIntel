"""geo/plan.py - the Maps plan: the auto country choice, the tile
expansion and the nightly autoplan (05_M10 12.3 + 17.7, M10.A.9).

Country choice (17.7, IN ORDER):
1. the countries of existing Tier 1 and Tier 2 companies, by count;
2. the countries with the most trade value for the product families
   (the trade_flow table's partner + value_usd);
3. the target countries in config/personas.yaml (read-only, R8) -
   they FILL the remaining slots.
The plan keeps the top `maps_auto.countries` (default 8).

Tiles (12.3): for a city of population >= min_pop (default 100,000)
one CENTRE search; large cities add a grid of N x N cells (N=2 above
1 million people, N=3 above 3 million - 12.3's numbers) at a closer
zoom. The CELL SPAN is not in the spec and not yet learned from a
live capture (12.6 - the Maps capture is pending), so it is
CONFIGURABLE (maps_auto.cell_span_deg, default 0.05) and recorded in
DECISIONS.

Keywords (12.3): the cross product of the roles (wholesaler,
importer, distributor, packer, supplier) and the product categories
(herbs, spices, herbal tea, seeds, medicinal plants, essential oils)
- both lists are 12.3's.

Jobs: MAPS_SEARCH with dedupe_key = 'maps:<country>:<city>:<keyword>:<cell>'
- the handlers are M10.8.5's (not built); per DECISIONS M10.9.3 the
enqueued jobs sit honest on the queue until then. The nightly
autoplan enqueues at most maps_auto.nightly_searches (default 30),
skipping tiles searched within maps_auto.refresh_days (default 90).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.geo.cities import City, load_cities
from buyerintel.timeutil import utcnow

log = logging.getLogger(__name__)

# 12.3's lists (spec-given, not invented)
ROLES = ("wholesaler", "importer", "distributor", "packer", "supplier")
PRODUCT_CATEGORIES = ("herbs", "spices", "herbal tea", "seeds",
                      "medicinal plants", "essential oils")

DEFAULTS = {"countries": 8, "nightly_searches": 30, "refresh_days": 90,
            "min_pop": 100_000, "grid": 2, "cell_span_deg": 0.05}
# 12.3's grid: N=2 above 1 million, N=3 above 3 million
GRID_1M = 2
GRID_3M = 3

PRIORITY_BELOW_INTERACTIVE = 60   # expo_refresh uses 60 (below the
# interactive 50) - the plan's jobs ride the same convention


def maps_auto_config() -> dict:
    try:
        from buyerintel.config import load_yaml
        block = load_yaml("schedules.yaml").get("maps_auto") or {}
    except Exception:    # noqa: BLE001 - a missing block is the defaults
        block = {}
    return {**DEFAULTS, **block}


def keywords() -> list[str]:
    """12.3's cross product, roles x categories."""
    return [f"{role} {category}"
            for category in PRODUCT_CATEGORIES for role in ROLES]


@dataclass(frozen=True)
class Tile:
    country: str          # ISO3
    iso2: str
    city: str
    keyword: str
    cell: str             # 'centre' or 'r_c'
    lat: float
    lng: float
    zoom: float | None    # 12.6: the exact zoom is a live-capture fact
    dedupe_key: str

    @property
    def query(self) -> str:
        return f"{self.keyword} in {self.city}"


def grid_n(population: int) -> int:
    """12.3: 2 above 1 million, 3 above 3 million, else no grid (the
    centre search only)."""
    if population >= 3_000_000:
        return GRID_3M
    if population >= 1_000_000:
        return GRID_1M
    return 1


def tiles_for_city(city: City, country_iso3: str, iso2: str,
                   *, keyword_list: list[str] | None = None,
                   cell_span_deg: float = 0.05) -> list[Tile]:
    """One centre search + (N x N - 1) cells for large cities (12.3);
    the dedupe keys are stable."""
    keyword_list = keyword_list or keywords()
    n = grid_n(city.population)
    span = cell_span_deg
    offsets = [("centre", 0.0, 0.0)]
    if n > 1:
        for r in range(n):
            for c in range(n):
                offsets.append((f"{r}_{c}",
                                (r - (n - 1) / 2) * span,
                                (c - (n - 1) / 2) * span))
    tiles = []
    for kw in keyword_list:
        for cell, dlat, dlng in offsets:
            tiles.append(Tile(
                country=country_iso3, iso2=iso2, city=city.ascii_name,
                keyword=kw, cell=cell,
                lat=round(city.lat + dlat, 4),
                lng=round(city.lng + dlng, 4), zoom=None,
                dedupe_key=f"maps:{country_iso3}:{city.ascii_name}:"
                           f"{kw.replace(' ', '_')}:{cell}"))
    return tiles


def choose_countries(session: Session, *, top_n: int = 8) -> list[dict]:
    """17.7's country choice, IN ORDER: the tier counts (Tier 1 and
    Tier 2 companies), then the trade_flow value (the partner side),
    then personas.yaml's targets (read-only, R8). Returns the ranked
    list of {iso3, iso2, tier_companies, trade_usd, persona}."""
    from buyerintel.db.models import Company, TradeFlow
    from buyerintel.geo.cities import cities_path
    from buyerintel.resolve.countries import country_to_iso2

    counts: dict[str, int] = {}
    countries = session.execute(
        select(Company.country).where(Company.tier.in_((1, 2)))).all()
    for (code,) in countries:
        if code:
            counts[str(code).upper()] = counts.get(str(code).upper(), 0) + 1

    trade: dict[str, float] = {}
    for partner, value in session.execute(
            select(TradeFlow.partner, TradeFlow.value_usd)).all():
        if partner and value is not None:
            trade[str(partner).upper()] = trade.get(
                str(partner).upper(), 0.0) + float(value)

    persona_targets: list[str] = []
    try:
        from buyerintel.config import load_yaml
        personas = load_yaml("personas.yaml") or {}
        for entry in (personas.get("personas") or []):
            for c in (entry.get("target_countries") or []):
                persona_targets.append(str(c).upper())
    except Exception:    # noqa: BLE001 - R8: read-only, absence is fine
        persona_targets = []

    iso3s = sorted(set(counts) | set(trade) | set(persona_targets))
    rows = []
    for iso3 in iso3s:
        iso2 = country_to_iso2(iso3)
        if not iso2:
            continue     # an unresolvable code cannot load cities
        rows.append({
            "iso3": iso3, "iso2": iso2.upper(),
            "tier_companies": counts.get(iso3, 0),
            "trade_usd": trade.get(iso3, 0.0),
            "persona": iso3 in persona_targets,
            "cities_file": cities_path(iso2).is_file()})
    rows.sort(key=lambda r: (-r["tier_companies"], -r["trade_usd"],
                             not r["persona"]))
    return rows[:top_n]


def _recently_searched(session: Session, dedupe_keys: list[str],
                       *, refresh_days: int) -> set[str]:
    """The keys with a work_item created within the refresh window
    (any status - a queued or a done tile is not a NEW tile)."""
    from datetime import timedelta

    from buyerintel.db.models import WorkItem

    cutoff = utcnow() - timedelta(days=refresh_days)
    recent: set[str] = set()
    for i in range(0, len(dedupe_keys), 200):
        chunk = dedupe_keys[i:i + 200]
        for key, in session.execute(
                select(WorkItem.dedupe_key).where(
                    WorkItem.dedupe_key.in_(chunk),
                    WorkItem.created_at >= cutoff)).all():
            recent.add(key)
    return recent


def expand_plan(session: Session, *, countries: list[str] | None = None,
                iso2_by_iso3=None, top_n: int = 8, nightly: int = 30,
                refresh_days: int = 90, min_pop: int = 100_000,
                cell_span_deg: float = 0.05, dry_run: bool = False,
                keyword_list: list[str] | None = None,
                city: str | None = None) -> dict:
    """One plan expansion (the CLI's `maps-plan [--auto]` AND the
    nightly maps_autoplan task's engine AND the MAPS_PLAN handler's
    M10.8.5 engine): choose countries (or take the explicit list),
    load each country's cities, expand the tiles, skip the
    recently-searched ones, enqueue at most `nightly` MAPS_SEARCH
    jobs (nothing enqueued when dry_run - the counts still report
    what WOULD happen). `keyword_list` overrides the default role x
    category cross product (the MAPS_PLAN payload's keywords);
    `city` narrows the sweep to ONE city (the UI's plan form).
    Missing cities files are the honest 'pending geo-sync' (no city
    invented)."""
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.resolve.countries import country_to_iso2

    if countries:
        picks = []
        for iso3 in countries:
            iso2 = (iso2_by_iso3 or {}).get(iso3) or country_to_iso2(iso3)
            if iso2:
                picks.append({"iso3": iso3.upper(), "iso2": iso2.upper(),
                              "tier_companies": 0, "trade_usd": 0.0,
                              "persona": False, "cities_file": True})
    else:
        picks = choose_countries(session, top_n=top_n)
    kw = keyword_list or keywords()
    out: dict = {"countries": [p["iso3"] for p in picks],
                 "pending_geo_sync": [], "tiles": 0, "recent_skipped": 0,
                 "enqueued": 0, "deduped": 0}
    tiles: list[Tile] = []
    for pick in picks:
        cities = load_cities(pick["iso2"], min_population=min_pop)
        if city:
            wanted = city.strip().lower()
            cities = [c for c in cities
                      if c.name.strip().lower() == wanted
                      or c.ascii_name.strip().lower() == wanted]
        if not cities:
            out["pending_geo_sync"].append(pick["iso3"])
            continue
        for city in cities:
            tiles.extend(tiles_for_city(
                city, pick["iso3"], pick["iso2"],
                keyword_list=kw, cell_span_deg=cell_span_deg))
    out["tiles"] = len(tiles)
    if not tiles:
        return out
    recent = _recently_searched(session, [t.dedupe_key for t in tiles],
                                refresh_days=refresh_days)
    out["recent_skipped"] = len(recent)
    fresh = [t for t in tiles if t.dedupe_key not in recent]
    if dry_run:
        out["enqueued"] = 0
        out["would_enqueue"] = min(len(fresh), nightly)
        return out
    for t in fresh:
        if out["enqueued"] >= nightly:
            break
        item_id = enqueue(
            session, "MAPS_SEARCH",
            payload={"query": t.query, "lat": t.lat, "lng": t.lng,
                     "zoom": t.zoom, "country": t.country,
                     "city": t.city, "max_results": 100, "detail": False},
            priority=PRIORITY_BELOW_INTERACTIVE,
            dedupe_key=t.dedupe_key)
        if item_id is None:
            out["deduped"] += 1        # an active twin exists
        else:
            out["enqueued"] += 1
    session.commit()
    return out


def plan_progress(session: Session) -> list[dict]:
    """The plan progress per country (17.7's UI line): the MAPS_SEARCH
    work_items grouped by the payload's country and status."""
    from buyerintel.db.models import WorkItem

    rows = session.execute(
        select(WorkItem.payload, WorkItem.status).where(
            WorkItem.job_type == "MAPS_SEARCH")).all()
    agg: dict[str, dict[str, int]] = {}
    for payload, status in rows:
        country = ((payload or {}).get("country") or "?")
        c = agg.setdefault(country, {"done": 0, "queued_running": 0,
                                     "failed": 0, "total": 0})
        c["total"] += 1
        if status == "done":
            c["done"] += 1
        elif status in ("queued", "running"):
            c["queued_running"] += 1
        elif status in ("failed", "dead"):
            c["failed"] += 1
    return [{"country": k, **v} for k, v in sorted(agg.items())]
