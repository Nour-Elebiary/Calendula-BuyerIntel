"""The SHIPMENTS_SCAN job (M10.9.11b.4, the BOL build order's fourth
task): per tracked HS code, diff the importer set between the last
two years - the NEW ENTRANTS become tagged leads into the SCORE flow
(work items, the queue's dedupe) - and detect the SUPPLIER SWITCHES
(an importer whose dominant shipper changed). The competitor map
(shipper-side: the exporter landscape per HS) persists as a
market_signal row. A7: seeded sessions; no network.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from sqlalchemy import select

from buyerintel.db.models import Company, MarketSignal, Shipment, WorkItem
from buyerintel.shipments.scan import scan_all, scan_hs


def _shipment(session, company, shipper, hs, year, n=1):
    for _ in range(n):
        session.add(Shipment(source="test", company_id=company.id,
                             shipper=shipper, consignee=company.canonical_name,
                             date=datetime(year, 6, 15), hs_code=hs))
    session.commit()


@pytest.fixture()
def seeded(session):
    """HS 0909: two incumbent importers (2024+2025), one new entrant
    (2025 only), one dropped (2024 only); one switcher (2024+2025, the
    dominant shipper changed). One unrelated-HS importer must not leak."""
    inc_a = Company(canonical_name="Incumbent A", tags=[])
    inc_b = Company(canonical_name="Incumbent B", tags=[])
    newcomer = Company(canonical_name="Newcomer Foods", tags=[])
    dropped = Company(canonical_name="Dropped Buyer", tags=[])
    switcher = Company(canonical_name="Switcher Co", tags=[])
    other = Company(canonical_name="Other HS Buyer", tags=[])
    session.add_all([inc_a, inc_b, newcomer, dropped, switcher, other])
    session.commit()

    _shipment(session, inc_a, "Maersk Supplier", "0909", 2024, 3)
    _shipment(session, inc_a, "Maersk Supplier", "0909", 2025, 4)
    _shipment(session, inc_b, "Hapag Supplier", "0909", 2024, 2)
    _shipment(session, inc_b, "Hapag Supplier", "0909", 2025, 2)
    _shipment(session, newcomer, "Evergreen Supplier", "0909", 2025, 1)
    _shipment(session, dropped, "Old Supplier", "0909", 2024, 2)
    # the switcher: CMA in 2024, Maersk in 2025 (the dominant changed)
    _shipment(session, switcher, "CMA Supplier", "0909", 2024, 3)
    _shipment(session, switcher, "CMA Supplier", "0909", 2024, 1)
    _shipment(session, switcher, "Maersk Supplier", "0909", 2025, 2)
    _shipment(session, switcher, "Hapag Supplier", "0909", 2025, 1)
    # the unrelated HS: never leaks
    _shipment(session, other, "X Supplier", "0802", 2025, 1)
    return session


def test_scan_hs_finds_the_new_entrant_and_dropped(seeded):
    out = scan_hs(seeded, "0909", current_year=2025)
    assert sorted(out["new_entrants"]) == ["Newcomer Foods"]
    assert sorted(out["dropped"]) == ["Dropped Buyer"]
    assert out["year"] == 2025 and out["prior_year"] == 2024


def test_scan_hs_flags_the_switcher(seeded):
    out = scan_hs(seeded, "0909", current_year=2025)
    switches = {s["name"]: s for s in out["switches"]}
    assert "Switcher Co" in switches
    sw = switches["Switcher Co"]
    assert "CMA Supplier" in sw["from_shipper"]
    assert "Maersk Supplier" in sw["to_shipper"]
    # the stable incumbents are NOT switches
    assert "Incumbent A" not in switches
    assert "Incumbent B" not in switches


def test_scan_hs_the_new_entrant_becomes_a_score_lead(seeded):
    out = scan_hs(seeded, "0909", current_year=2025)
    assert out["created_work"] == 1
    newcomer = seeded.scalar(
        select(Company).where(Company.canonical_name == "Newcomer Foods"))
    assert "new_entrant:2025" in (newcomer.tags or [])
    items = seeded.scalars(
        select(WorkItem).where(WorkItem.job_type == "SCORE")).all()
    assert len(items) == 1
    assert items[0].entity_id == newcomer.id
    assert items[0].payload["hs_code"] == "0909"
    # the second scan: the tag + the queue dedupe - nothing new
    out2 = scan_hs(seeded, "0909", current_year=2025)
    assert out2["created_work"] == 0
    assert len(seeded.scalars(
        select(WorkItem).where(WorkItem.job_type == "SCORE")).all()) == 1


def test_scan_hs_persists_the_competitor_map(seeded):
    scan_hs(seeded, "0909", current_year=2025)
    row = seeded.scalar(
        select(MarketSignal).where(MarketSignal.source == "shipments_scan"))
    assert row is not None
    assert row.subject == "HS:0909:competitors"
    assert row.period == "2025"
    ranked = row.raw_json["shippers"]
    assert ranked[0]["shipper"] == "Maersk Supplier"   # 6 shipments
    assert ranked[0]["shipments"] == 6


def test_scan_all_covers_the_shipped_hs_codes(seeded):
    out = scan_all(seeded, current_year=2025)
    assert sorted(out) == ["0802", "0909"]
    assert out["0909"]["hs"] == "0909"


def test_scan_hs_empty_is_honest(session):
    out = scan_hs(session, "0909", current_year=2025)
    assert out["new_entrants"] == []
    assert out["dropped"] == []
    assert out["switches"] == []
