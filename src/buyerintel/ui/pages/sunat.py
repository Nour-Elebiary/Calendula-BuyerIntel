"""SUNAT page (the UI pivot, M10.9.27): the Peru customs availability
map and the leads pull, as normal UI - no terminal steps.

Top: the availability map (the last sweep's report, data/
sunat_availability.json): the partidas ranked by DUA count with the
FOB sums and the months of data, a bar chart, per-partida month
expanders, and the honesty note (the DUA/FOB sums cover the FIRST
results page - a lower bound; the marker's importers count is
exact). 'Run availability sweep' starts the full 5-year pass as a
subprocess (network work - never in the page thread).

Bottom: 'Pull leads' - pick a partida (default: the map's top one),
the window (default: the last 30 days, SUNAT's contract), the
grouping; the pull is ONE consulta through the tc=5 leads library
(the match-or-create is idempotent; a non-results state creates
NOTHING) and renders its honest result.

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box

st.subheader("SUNAT - Peru customs")
st.caption(
    "Which partidas Peru actually imports (DUAs + FOB per month, the "
    "tc=5 partida view), and the importer leads pull. The sweep and "
    "the weekly job write the map; the pull creates the companies."
)

# button order on the page (AppTest buttons expose no label):
# [0] Run availability sweep | [1] Pull leads

try:
    report = queries.sunat_availability()
except Exception as e:
    error_box("Could not load the availability map", exception=e)
    report = None

# --------------------------------------------------------- the map view

st.markdown("**Availability map** - partidas ranked by DUA count")

if not report:
    st.caption(
        "No map yet - the sweep has not run on this machine. Run it "
        "below (about an hour, polite 1.2 s pacing), or wait for the "
        "weekly Monday 02:30 UTC job."
    )
else:
    rows = []
    for doc, info in (report.get("partidas") or {}).items():
        rows.append({
            "partida": doc,
            "DUAs": info.get("total_duas", 0),
            "FOB (US$)": round(info.get("total_fob_usd", 0.0)),
            "months with data": info.get("months_with_rows", 0),
        })
    ranked = sorted(rows, key=lambda r: -r["DUAs"])
    df = pd.DataFrame(ranked)
    st.dataframe(df, hide_index=True, key="sunat_map_table")
    nonzero = df[df["DUAs"] > 0]
    if not nonzero.empty:
        st.bar_chart(nonzero.set_index("partida")["DUAs"])
    st.caption(
        f"Swept {report.get('generated', '?')[:10]} - "
        f"{report.get('queries', '?')} consultas, states "
        f"{report.get('states', {})}. HONESTY: the DUA/FOB sums cover "
        "the FIRST results page per window - a LOWER bound when "
        "importers exceed one page."
    )
    for r in ranked:
        if r["DUAs"]:
            info = report["partidas"][r["partida"]]
            with st.expander(f"{r['partida']} - {r['DUAs']} DUAs, "
                             f"US$ {r['FOB (US$)']:,}"):
                months = info.get("months") or {}
                month_df = pd.DataFrame([
                    {"window": w, "importers": m.get("importers", 0),
                     "DUAs": m.get("duas", 0),
                     "FOB (US$)": round(m.get("fob_usd", 0.0))}
                    for w, m in months.items()])
                st.dataframe(month_df, hide_index=True,
                             key=f"sunat_months_{r['partida']}")

if st.button("Run availability sweep", key="sunat_sweep",
             help="The full 5-year pass (every catalog partida x 61 "
             "30-day windows, ~1,300 consultas) as a background "
             "process. The map refreshes when it lands."):
    pid = actions.run_sunat_availability()
    if pid is None:
        st.error("Could not start the sweep process - see the logs.")
    else:
        st.info(f"Sweep running in the background (pid {pid}) - "
                "reload this page in about an hour for the new map.")

# ------------------------------------------------------------ the leads

st.markdown("**Pull leads** - the tc=5 importer rows become companies")

partida_opts = []
if report:
    partida_opts = [d for d, i in (report.get("partidas") or {}).items()
                    if i.get("total_duas")]
default_partida = partida_opts[0] if partida_opts else "0909610000"

col_p, col_g = st.columns([2, 1])
with col_p:
    partida = st.text_input(
        "Partida arancelaria", value=default_partida, key="sunat_partida",
        help="6-10 digits; the pull zero-pads to 10 (the live-verified "
        "contract).")
with col_g:
    grupo = st.selectbox(
        "Grouping", ["1", "4", "6"], key="sunat_grupo",
        format_func=lambda g: {"1": "Importador (the leads)",
                               "4": "Aduana", "6": "País"}[g])

now = datetime.now(UTC)
col_a, col_b = st.columns(2)
with col_a:
    start_date = st.date_input(
        "From", value=(now - timedelta(days=30)).date(), key="sunat_from")
with col_b:
    end_date = st.date_input(
        "To", value=now.date(), key="sunat_to",
        help="SUNAT's windows are <= 30 days and within one year.")

if st.button("Pull leads", key="sunat_pull",
             help="ONE consulta through the tc=5 partida view; the "
             "importer rows become Company candidates + Shipment "
             "evidence (match-or-create, idempotent)."):
    if not partida.strip().isdigit() or len(partida.strip()) < 6:
        st.error("The partida is 6-10 digits - fix it first.")
    else:
        try:
            out = actions.pull_sunat_leads(
                partida.strip(),
                start_date.strftime("%d/%m/%Y"),
                end_date.strftime("%d/%m/%Y"),
                grupo=grupo)
        except Exception as e:
            error_box("The pull failed", exception=e)
        else:
            if out.get("state") == "results":
                st.success(
                    f"Importers: {out.get('importers', 0)} - companies "
                    f"created: {out.get('companies_created', 0)} - "
                    f"shipment evidence rows: "
                    f"{out.get('shipments_created', 0)}.")
                for name in out.get("names") or []:
                    st.caption(f"- {name}")
            else:
                st.info(
                    f"SUNAT state: {out.get('state', '?')} - "
                    f"{out.get('note', 'nothing created')}")
