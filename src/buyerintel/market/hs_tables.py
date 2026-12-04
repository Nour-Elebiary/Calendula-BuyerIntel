"""The HS-code market tables (M10.9.11b.3, the BOL build order's third
task).

The aggregate connectors (Comtrade/Comext/USITC - market/comtrade.py,
market/comext.py, market/bulk.py) land the country-level flows in
trade_flow; THIS module computes the per-HS market tables over them:

- the market size per year (the value/qty sum across the partners),
- the value-weighted unit value (the price benchmarking the pipeline's
  default_unit_value_usd fallback is the honest floor for),
- the year-over-year growth,
- the seasonality (the monthly value profile from the monthly rows).

Persisted as market_signal rows (source='hs_market', one row per
(hs, year), the whole table in raw_json) - the market_signal home was
designed as one row per (source, subject, period); the forecast + the
SCORE's timing component consume the rows without re-computing.

A7: pure computation over the session; no network.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.db.models import TradeFlow
from buyerintel.market.common import upsert_market_signal

ANNUAL_PERIOD_LEN = 4  # "2025" vs the monthly "2025-07"


def hs_market_table(
    session: Session, hs: str, *, reporter: str = "EGY",
) -> list[dict]:
    """Per-year market table for one HS code, latest year last:
    {year, size_usd, size_kg, unit_value, growth_pct}.

    The size sums across the partners (the Comtrade/Comext rows are
    per-partner); the unit value is value-weighted (sum value / sum
    qty over the rows carrying both); the growth compares the total
    sizes; the first year in the window has growth_pct None (honest -
    no prior year to compare against).
    """
    rows = session.scalars(
        select(TradeFlow).where(TradeFlow.reporter == reporter,
                                TradeFlow.hs == hs)
    ).all()
    years: dict[str, dict] = {}
    for row in rows:
        if "-" in row.period:
            continue  # the monthly rows - the seasonality source only
        bucket = years.setdefault(row.period, {"value": 0.0, "qty": 0.0})
        if row.value_usd is not None:
            bucket["value"] += row.value_usd
        if row.qty is not None:
            bucket["qty"] += row.qty
    table: list[dict] = []
    prev_size: float | None = None
    for year in sorted(years):
        size, kg = years[year]["value"], years[year]["qty"]
        unit_value = (size / kg) if (size and kg) else None
        growth = None
        if prev_size:
            growth = (size - prev_size) / prev_size * 100
        table.append({
            "year": year,
            "size_usd": round(size, 2) if size else None,
            "size_kg": round(kg, 2) if kg else None,
            "unit_value": round(unit_value, 4) if unit_value else None,
            "growth_pct": round(growth, 2) if growth is not None else None,
        })
        prev_size = size
    return table


def hs_seasonality(
    session: Session, hs: str, *, reporter: str = "EGY",
    year: str | None = None,
) -> dict[str, float | None]:
    """The monthly value profile {month "1".."12": usd | None} from the
    monthly (period "YYYY-MM") rows; the months with no rows are None
    (honest - no invented seasonal shape)."""
    rows = session.scalars(
        select(TradeFlow).where(TradeFlow.reporter == reporter,
                                TradeFlow.hs == hs,
                                TradeFlow.period.like("%-%"))
    ).all()
    months: dict[str, float] = {}
    for row in rows:
        if year and not row.period.startswith(f"{year}-"):
            continue
        try:
            month = int(row.period.split("-", 1)[1])
        except (IndexError, ValueError):
            continue  # a non-monthly period shape
        if row.value_usd is not None:
            months[str(month)] = months.get(str(month), 0.0) + row.value_usd
    return {str(m): months.get(str(m)) for m in range(1, 13)}


def persist_hs_market(
    session: Session, hs: str, *, reporter: str = "EGY",
) -> int:
    """Compute + persist the market table as market_signal rows
    (source='hs_market', subject='HS:<hs>:market', period=year). The
    seasonality rides in raw_json. Idempotent (the upsert dedupes).
    Returns the created-row count."""
    table = hs_market_table(session, hs, reporter=reporter)
    season = hs_seasonality(session, hs, reporter=reporter)
    created = 0
    for entry in table:
        raw = dict(entry)
        raw["hs"] = hs
        raw["seasonality"] = season
        if upsert_market_signal(
            session,
            source="hs_market",
            subject=f"HS:{hs}:market",
            period=entry["year"],
            value=entry["size_usd"],
            raw_json=raw,
        ):
            created += 1
    session.flush()
    return created
