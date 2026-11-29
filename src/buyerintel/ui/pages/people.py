"""People page (04_M9 s10.4 page 6, task M9.6.8).

A table of people with company, title, seniority, the decision-maker
flag and the channels available (the person's contact-point kinds);
filters (seniority, decision makers only, company); a reference to the
company (the same 'Name (#id)' format the Companies page's picker
opens, so the link is one selection away).

All reads via ui.queries - no SQL here (s10.5).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import queries

st.subheader("People")
st.caption("Who to talk to, and through which channel.")

filters: dict = {}

fcol1, fcol2, fcol3 = st.columns(3)
with fcol1:
    seniority_f = st.selectbox(
        "Seniority", ["(any)"] + queries.seniority_options(), key="pp_seniority"
    )
with fcol2:
    dm_only = st.checkbox("Decision makers only", key="pp_dm")
with fcol3:
    copts = queries.company_options()
    company_f = st.selectbox(
        "Company",
        ["(any)"] + [c["label"] for c in copts],
        key="pp_company",
    )

if seniority_f != "(any)":
    filters["seniority"] = seniority_f
if dm_only:
    filters["decision_maker_only"] = True
if company_f != "(any)":
    filters["company_id"] = next(c["id"] for c in copts if c["label"] == company_f)

try:
    result = queries.people_table(filters)
except Exception as e:
    from buyerintel.ui.components import error_box

    error_box("Could not load the people", exception=e)
    result = {"rows": [], "count": 0}

st.caption(f"{result['count']} people shown.")
if not result["rows"]:
    st.caption("No people yet - the People gate fills this from the sources.")
else:
    st.dataframe(pd.DataFrame(result["rows"]), hide_index=True, key="people_table")
