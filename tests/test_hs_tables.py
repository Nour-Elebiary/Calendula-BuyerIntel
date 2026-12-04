"""The HS-code market tables (M10.9.11b.3, the BOL build order's
third task): per tracked HS code - the market size (the sum across
partners), the unit values (value/qty), the year-over-year growth and
the seasonality (the monthly share profile), computed from trade_flow
(the aggregate layer Comtrade/Comext/USITC feed) and PERSISTED as
market_signal rows (source='hs_market', one row per (hs, year)) so
the forecast + SCORE consume without re-computing.

A7: seed trade_flow in the session; no network.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from buyerintel.db.models import MarketSignal, TradeFlow
from buyerintel.market.hs_tables import hs_market_table, hs_seasonality, persist_hs_market


@pytest.fixture()
def seeded(session):
    """EGY HS 0909: 2024 + 2025 annual partner rows + monthly 2025 rows."""
    rows = [
        TradeFlow(reporter="EGY", partner="USA", hs="0909", period="2024",
                  value_usd=100_000.0, qty=10_000.0, unit_value=10.0),
        TradeFlow(reporter="EGY", partner="DEU", hs="0909", period="2024",
                  value_usd=50_000.0, qty=5_000.0, unit_value=10.0),
        TradeFlow(reporter="EGY", partner="USA", hs="0909", period="2025",
                  value_usd=132_000.0, qty=11_000.0, unit_value=12.0),
        TradeFlow(reporter="EGY", partner="DEU", hs="0909", period="2025",
                  value_usd=55_000.0, qty=5_500.0, unit_value=10.0),
        # the monthly rows (the Comtrade/Comext monthly periods) - the
        # seasonality source; a mild winter/summer pattern
        TradeFlow(reporter="EGY", partner="USA", hs="0909", period="2025-01",
                  value_usd=8_000.0, qty=800.0),
        TradeFlow(reporter="EGY", partner="USA", hs="0909", period="2025-07",
                  value_usd=16_000.0, qty=1_600.0),
        # another HS - must not leak into 0909's table
        TradeFlow(reporter="EGY", partner="USA", hs="0802", period="2025",
                  value_usd=999_999.0, qty=1.0),
    ]
    session.add_all(rows)
    session.commit()
    return session


def test_hs_market_table_sizes_and_unit_values(seeded):
    table = hs_market_table(seeded, "0909")
    by_year = {r["year"]: r for r in table}
    assert set(by_year) == {"2024", "2025"}
    assert by_year["2024"]["size_usd"] == pytest.approx(150_000.0)
    assert by_year["2025"]["size_usd"] == pytest.approx(187_000.0)
    assert by_year["2025"]["size_kg"] == pytest.approx(16_500.0)
    # the value-weighted unit value, the module rounds to 4dp
    assert by_year["2025"]["unit_value"] == pytest.approx(11.3333)


def test_hs_market_table_growth(seeded):
    table = hs_market_table(seeded, "0909")
    by_year = {r["year"]: r for r in table}
    assert by_year["2024"]["growth_pct"] is None   # no prior year
    # the module rounds to 2dp by design
    assert by_year["2025"]["growth_pct"] == pytest.approx(24.67)


def test_hs_seasonality_monthly_shares(seeded):
    season = hs_seasonality(seeded, "0909", year="2025")
    assert season["1"] == pytest.approx(8_000.0)
    assert season["7"] == pytest.approx(16_000.0)
    # the months with no rows are None, honestly
    assert season["3"] is None


def test_persist_creates_signal_rows(seeded):
    created = persist_hs_market(seeded, "0909")
    assert created == 2
    rows = seeded.scalars(
        select(MarketSignal).where(MarketSignal.source == "hs_market")
    ).all()
    by_period = {r.period: r for r in rows}
    assert by_period["2025"].value == pytest.approx(187_000.0)
    assert by_period["2025"].raw_json["growth_pct"] == pytest.approx(24.67)
    assert by_period["2025"].raw_json["unit_value"] == pytest.approx(11.3333)
    assert by_period["2024"].raw_json["growth_pct"] is None
    # idempotent: the second run adds nothing
    assert persist_hs_market(seeded, "0909") == 0
