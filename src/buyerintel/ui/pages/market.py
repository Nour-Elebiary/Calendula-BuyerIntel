"""Market page (04_M9 s10.4 page 8, task M9.6.8).

The existing Market Intelligence content, restyled: Egypt exports by
partner (table + bar chart), destination imports per HS, unit values,
demand signals and the digest metrics - PLUS the shipments and order
forecasts sections (the old single-file 'Shipments and Forecast' page,
ported here so M9.6.10's legacy removal loses nothing).

All reads via ui.queries - no SQL here (s10.5). The trade data is a
reference benchmark only.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import queries
from buyerintel.ui.components import error_box

st.subheader("Market intelligence")
st.caption("Egypt herb exports and destination imports per HS code; a reference benchmark only.")

year_f = st.text_input("Year filter (blank = all)", key="mk_year")

# ------------------------------------------------------ exports / imports

try:
    exports = queries.market_exports(year_f or None)
except Exception as e:
    error_box("Could not load the exports", exception=e)
    exports = []
st.markdown("**Egypt exports by partner**")
df = pd.DataFrame(exports)
if not df.empty:
    st.dataframe(df, hide_index=True, key="exports_table")
    by_partner = (
        df.groupby("partner", as_index=False)["value_usd"]
        .sum()
        .sort_values("value_usd", ascending=False)
    )
    st.bar_chart(by_partner.set_index("partner")["value_usd"])
else:
    st.caption("No trade-flow rows yet (the ingest fills these).")

try:
    hs_codes = queries.hs_options()
except Exception as e:
    error_box("Could not load the HS codes", exception=e)
    hs_codes = []
hs_filter = st.selectbox("HS code", ["(all)"] + hs_codes, key="mk_hs")
try:
    imports = queries.market_imports(None if hs_filter == "(all)" else hs_filter)
except Exception as e:
    error_box("Could not load the imports", exception=e)
    imports = []
st.markdown("**Destination imports per HS**")
if imports:
    st.dataframe(pd.DataFrame(imports), hide_index=True, key="imports_table")
else:
    st.caption("No import flows for this filter.")

# ------------------------------------------------------------ unit values

try:
    uv = queries.market_unit_values(year_f or None)
except Exception as e:
    error_box("Could not load the unit values", exception=e)
    uv = []
st.markdown("**Unit values (USD/kg)**")
if uv:
    st.dataframe(
        pd.DataFrame(uv, columns=["period", "hs", "partner", "usd_per_kg"]),
        hide_index=True,
        key="uv_table",
    )
else:
    st.caption("No unit values for this filter.")

# ---------------------------------------------------------- demand signals

st.markdown("**Demand signals**")
try:
    signals = queries.market_signals()
except Exception as e:
    error_box("Could not load the demand signals", exception=e)
    signals = []
if signals:
    st.dataframe(
        pd.DataFrame(signals, columns=["source", "subject", "period", "value"]),
        hide_index=True,
        key="signals_table",
    )
else:
    st.caption("No demand signals yet.")

try:
    digest = queries.market_digest()
except Exception as e:
    error_box("Could not load the digest", exception=e)
    digest = {}
d1, d2, d3 = st.columns(3)
d1.metric("Trade flow rows", digest.get("trade_rows", 0))
d2.metric("HS codes covered", digest.get("hs_codes", 0))
d3.metric("EUR/USD (latest)", digest.get("latest_eur_usd") or "-")

# ------------------------------------------- shipments and order forecasts

st.markdown("**Shipments**")
copts = queries.company_options()
company_f = st.selectbox(
    "Company (shipments)", ["(any)"] + [c["label"] for c in copts], key="mk_company"
)
hs_text = st.text_input("HS code contains", key="mk_ship_hs")
company_id = None
if company_f != "(any)":
    company_id = next(c["id"] for c in copts if c["label"] == company_f)
try:
    ships = queries.shipments_table(company_id=company_id, hs_contains=hs_text or "")
except Exception as e:
    error_box("Could not load the shipments", exception=e)
    ships = []
st.caption(f"{len(ships)} shipments shown.")
if ships:
    st.dataframe(pd.DataFrame(ships), hide_index=True, key="shipments_table")

st.markdown("**Order forecasts**")
try:
    fc = queries.forecasts_table(company_id=company_id)
except Exception as e:
    error_box("Could not load the forecasts", exception=e)
    fc = []
if fc:
    st.dataframe(pd.DataFrame(fc), hide_index=True, key="forecasts_table")
else:
    st.caption("No order forecasts yet - the forecast job fills these.")
