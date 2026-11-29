"""The Market page (04_M9 s10.4 page 8, task M9.6.8 - tests BEFORE
implementation): the existing Market Intelligence content, restyled -
plus the shipments and forecasts sections (so the old single-file
pages lose nothing when M9.6.10 removes them).
"""

from __future__ import annotations

import sys
from datetime import date

import pytest

import buyerintel.ui.queries as queries
from buyerintel.db.models import Company, Forecast, MarketSignal, Shipment, TradeFlow

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/market.py"
)


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _run_app():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=120)
    at.run()
    return at


def _text(at) -> str:
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.value for t in at.text]
    parts += [h.value for h in at.subheader]
    parts += [str(e.value) for e in at.error]
    parts += [str(s.value) for s in at.success]
    parts += [str(w.value) for w in at.warning]
    parts += [str(i.value) for i in at.info]
    return "\n".join(parts)


def _df_texts(at) -> str:
    parts = []
    for el in at.dataframe:
        if el.value is not None:
            parts.append(" ".join(str(v) for v in el.value.to_numpy().ravel()))
            parts.append(" ".join(str(c) for c in el.value.columns))
    return "\n".join(parts)


def _seed_market():
    s = _db()
    s.add(
        TradeFlow(
            reporter="EGY",
            partner="DEU",
            hs="0909.61",
            period="2025-01",
            value_usd=1000.0,
            qty=100.0,
            unit_value=10.0,
        )
    )
    s.add(
        TradeFlow(
            reporter="EU27",
            partner="EGY",
            hs="0909.61",
            period="2025-01",
            value_usd=5000.0,
            qty=400.0,
            unit_value=12.5,
        )
    )
    s.add(MarketSignal(source="trends", subject="caraway", period="2025-01", value=55.0))
    s.add(MarketSignal(source="fx", subject="EURUSD", period="2025-01", value=1.08))
    s.flush()
    c = Company(canonical_name="hamburg spices kg", display_name="Hamburg Spices KG", country="DE")
    s.add(c)
    s.flush()
    s.add(
        Shipment(
            source="comtrade",
            company_id=c.id,
            date=date(2025, 2, 1),
            hs_code="0909.61",
            qty=200.0,
            unit="kg",
            value_usd=2200.0,
            origin="EG",
            dest="DE",
            shipper="Alexandria Herbs",
            consignee="Hamburg Spices KG",
        )
    )
    s.add(
        Forecast(
            company_id=c.id,
            product_key="0909.61",
            n_shipments=3,
            window_start=date(2025, 4, 1),
            window_end=date(2025, 6, 30),
            qty_min=300.0,
            qty_max=600.0,
            value_min_usd=3000.0,
            value_max_usd=7000.0,
            unit_value_usd=11.0,
            uv_source="trade",
            confidence="medium",
        )
    )
    s.commit()
    s.close()
    return {"company": c.id}


def test_smoke(session_db, clear_cache):
    _seed_market()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "Market" in text
    assert "exports" in text.lower()  # the exports subheader
    metrics = {str(m.label): str(m.value) for m in at.metric}
    assert metrics.get("Trade flow rows") == "2"  # the digest metrics
    cells = _df_texts(at)
    assert "DEU" in cells  # the exports row
    assert "caraway" in cells  # the demand signals


def test_market_exports_query(session_db, clear_cache):
    _seed_market()
    exports = queries.market_exports(None)
    assert len(exports) == 1  # only the EGY-reporter flow
    assert exports[0]["partner"] == "DEU"
    assert exports[0]["value_usd"] == 1000.0
    imports = queries.market_imports(None)
    assert len(imports) == 1  # only the EU27 import flow
    assert imports[0]["value_usd"] == 5000.0


def test_market_digest_and_signals(session_db, clear_cache):
    _seed_market()
    digest = queries.market_digest()
    assert digest["trade_rows"] == 2
    assert digest["hs_codes"] == 1
    signals = queries.market_signals()
    assert {r["subject"] for r in signals} == {"caraway", "EURUSD"}


def test_shipments_and_forecasts(session_db, clear_cache):
    _seed_market()
    ships = queries.shipments_table()
    assert len(ships) == 1
    assert ships[0]["hs"] == "0909.61"
    assert "Hamburg Spices KG" in ships[0]["company"]
    assert ships[0]["shipper"] == "Alexandria Herbs"
    fc = queries.forecasts_table()
    assert len(fc) == 1
    assert fc[0]["product"] == "0909.61"
    assert fc[0]["confidence"] == "medium"


def test_shipment_filters(session_db, clear_cache):
    ids = _seed_market()
    ships = queries.shipments_table(company_id=ids["company"])
    assert len(ships) == 1
    ships = queries.shipments_table(hs_contains="0909")
    assert len(ships) == 1
    ships = queries.shipments_table(hs_contains="9999")
    assert ships == []


def test_page_shows_shipments_and_forecasts(session_db, clear_cache):
    _seed_market()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "Alexandria Herbs" in cells  # the shipments table
    assert "trade" in cells  # the forecast's uv source
