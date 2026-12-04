"""The SHIPMENTS_SCAN job (M10.9.11b.4, the BOL build order's fourth
task).

Per tracked HS code, diff the importer set between the last two
shipment years:

- NEW ENTRANTS (importers in the latest year absent the prior) ->
  tagged `new_entrant:<year>` and enqueued into the SCORE flow as
  work items (the queue's partial-index dedupe makes the re-scan
  idempotent),
- DROPPED importers (the reverse direction - the churn context),
- SUPPLIER SWITCHES (an importer active in both years whose dominant
  shipper changed) - the competitor map's core event,
- THE COMPETITOR MAP (shipper-side): the exporter landscape per HS
  (the shipper ranking by shipment count), persisted as a
  market_signal row (source='shipments_scan').

The scan reads the shipment history the sources landed (us_bol, the
CSV importer, the disclosure portals as they come online); it never
fetches. A7: seeded sessions; no network.
"""

from __future__ import annotations

from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buyerintel.db.models import Company, Shipment
from buyerintel.market.common import upsert_market_signal
from buyerintel.timeutil import utcnow


def _years(session: Session, hs: str) -> list[int]:
    rows = session.execute(
        select(func.strftime("%Y", Shipment.date))
        .where(Shipment.hs_code == hs, Shipment.date.is_not(None))
        .distinct()
    ).all()
    return sorted(int(y) for (y,) in rows if y)


def _importer_map(session: Session, hs: str) -> dict[int, dict[int, Company]]:
    """year -> {company_id: Company} with shipment rows in that year."""
    out: dict[int, dict[int, Company]] = {}
    rows = session.execute(
        select(Shipment.company_id, Shipment.date)
        .where(Shipment.hs_code == hs, Shipment.company_id.is_not(None),
               Shipment.date.is_not(None))
    ).all()
    companies = {c.id: c for c in session.scalars(select(Company)).all()}
    for company_id, date in rows:
        year = date.year
        out.setdefault(year, {})[company_id] = companies.get(company_id)
    return out


def _shipper_counts(session: Session, hs: str) -> dict[int, Counter]:
    """year -> Counter(shipper -> shipments) for the HS."""
    out: dict[int, Counter] = {}
    rows = session.execute(
        select(Shipment.date, Shipment.shipper)
        .where(Shipment.hs_code == hs, Shipment.date.is_not(None),
               Shipment.shipper.is_not(None))
    ).all()
    for date, shipper in rows:
        out.setdefault(date.year, Counter())[shipper] += 1
    return out


def _dominant(counter: Counter) -> str | None:
    return counter.most_common(1)[0][0] if counter else None


def _tag(company: Company, tag: str) -> bool:
    tags = list(company.tags or [])
    if tag in tags:
        return False
    tags.append(tag)
    company.tags = tags
    return True


def _enqueue_score(session: Session, company: Company, hs: str,
                   year: int) -> bool:
    """The new entrant into the SCORE flow; the dedupe key makes the
    re-scan a no-op (the queue's partial unique index)."""
    from buyerintel.pipeline.queue import enqueue

    item_id = enqueue(
        session, "SCORE", entity_type="company", entity_id=company.id,
        payload={"trigger": "shipments_scan", "hs_code": hs,
                 "entrant_year": year},
        priority=45,
        dedupe_key=f"score:{company.id}:{hs}:{year}")
    return item_id is not None


def scan_hs(session: Session, hs: str, *,
            current_year: int | None = None) -> dict:
    """One HS code's diff: the new entrants (tagged + enqueued into
    the SCORE flow), the dropped importers, the supplier switches,
    and the competitor map persisted (market_signal). Idempotent."""
    year_map = _importer_map(session, hs)
    years = _years(session, hs)
    year = current_year or (years[-1] if years else utcnow().year)
    prior_years = [y for y in years if y < year]
    prior = prior_years[-1] if prior_years else None
    out: dict = {"hs": hs, "year": year, "prior_year": prior,
                 "new_entrants": [], "dropped": [], "switches": [],
                 "created_work": 0}
    if not year_map or prior is None:
        # nothing to diff (or only one year) - the competitor map still lands
        _persist_competitors(session, hs, year)
        return out
    current_ids = set(year_map.get(year, {}))
    prior_ids = set(year_map.get(prior, {}))
    for company_id in sorted(current_ids - prior_ids):
        company = year_map[year][company_id]
        if company is None:
            continue
        name = company.canonical_name
        out["new_entrants"].append(name)
        _tag(company, f"new_entrant:{year}")
        if _enqueue_score(session, company, hs, year):
            out["created_work"] += 1
    for company_id in sorted(prior_ids - current_ids):
        company = year_map[prior][company_id]
        if company is not None:
            out["dropped"].append(company.canonical_name)
    for company_id in sorted(current_ids & prior_ids):
        company = year_map[year][company_id]
        if company is None:
            continue
        prev_i = _dominant(_importer_shippers(session, hs, prior,
                                              company_id))
        now_i = _dominant(_importer_shippers(session, hs, year,
                                             company_id))
        if prev_i and now_i and prev_i != now_i:
            out["switches"].append({
                "name": company.canonical_name,
                "from_shipper": prev_i, "to_shipper": now_i})
    session.flush()
    _persist_competitors(session, hs, year)
    return out


def _importer_shippers(session: Session, hs: str, year: int,
                       company_id: int) -> Counter:
    """One importer's shipper counts for the HS in one year."""
    rows = session.execute(
        select(Shipment.shipper, Shipment.date)
        .where(Shipment.hs_code == hs, Shipment.company_id == company_id,
               Shipment.shipper.is_not(None),
               Shipment.date.is_not(None))
    ).all()
    counts: Counter = Counter()
    for shipper, date in rows:
        if date.year == year:
            counts[shipper] += 1
    return counts


def _persist_competitors(session: Session, hs: str, year: int) -> None:
    shippers = _shipper_counts(session, hs)
    counter = shippers.get(year) or Counter()
    ranked = [{"shipper": s, "shipments": n}
              for s, n in counter.most_common(25)]
    upsert_market_signal(
        session,
        source="shipments_scan",
        subject=f"HS:{hs}:competitors",
        period=str(year),
        value=float(sum(counter.values())),
        raw_json={"hs": hs, "year": year, "shippers": ranked},
    )
    session.flush()


def scan_all(session: Session, *, current_year: int | None = None) -> dict:
    """Every HS code that has shipment history; returns
    {hs: scan_hs(...)} keyed by code."""
    codes = session.execute(
        select(Shipment.hs_code)
        .where(Shipment.hs_code.is_not(None))
        .distinct()
    ).scalars().all()
    return {hs: scan_hs(session, hs, current_year=current_year)
            for hs in sorted(codes)}
