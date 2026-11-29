"""Outreach page (04_M9 s10.4 page 7, task M9.6.8).

The existing log, samples and quotes - restyled: outcome and channel
are dropdowns; sample status is edited with st.data_editor on the
samples table (not by typing an id); every form can be opened
PREFILLED from Mission Control or Companies via the 'company' query
parameter (the detail pages' links carry ?company=<id>).

The system logs and recommends - it never sends. All reads via
ui.queries, all writes via ui.actions - no SQL here (s10.5).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box

st.subheader("Outreach and quotes")
st.caption("The system logs and recommends - it never sends.")

CHANNELS = (
    "email",
    "phone",
    "whatsapp",
    "contact_form",
    "linkedin",
    "facebook",
    "instagram",
    "wechat",
    "telegram",
    "b2b_marketplace",
    "rfq_board",
    "expo_matchmaking",
    "trade_association",
    "other",
)


def _apply_sample_edits(ids: list[int]) -> None:
    """The samples data_editor's on_change: apply the status edits via
    actions.set_sample_status (the page-7 change - no typed ids)."""
    edits = st.session_state.get("samples_editor", {}).get("edited_rows") or {}
    for row_index, change in edits.items():
        new_status = (change or {}).get("status")
        if new_status:
            actions.set_sample_status(ids[int(row_index)], new_status)


# ------------------------------------------------------------------ prefill

company_options = queries.company_options()
company_labels = [c["label"] for c in company_options]

# 'company=<id>' in the URL (from Mission Control's or the Companies
# detail's links) opens the forms prefilled with that company.
_prefill_label = company_labels[0] if company_labels else None
try:
    _prefill_id = int(st.query_params.get("company", ""))
    for c in company_options:
        if c["id"] == _prefill_id:
            _prefill_label = c["label"]
            break
except (TypeError, ValueError):
    pass

if not company_labels:
    st.info("No companies yet - import a file or run a search first.")
    st.stop()

# --------------------------------------------------------- next actions

st.markdown("**Next actions (next-action engine)**")
tier_f = st.selectbox("Tier scope", ["all", 1, 2, 3], key="oc_tier")
try:
    na_rows = queries.next_action_rows(tiers=None if tier_f == "all" else (int(tier_f),), limit=100)
except Exception as e:
    error_box("Could not load the next actions", exception=e)
    na_rows = []
if na_rows:
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "id": a["company_id"],
                    "company": a["name"],
                    "tier": a["tier"],
                    "action": a["action"],
                    "channel": a.get("channel", ""),
                    "reason": a["reason"],
                    "detail": a.get("detail", ""),
                }
                for a in na_rows
            ]
        ),
        hide_index=True,
        height=320,
        key="next_actions",
    )
else:
    st.caption("No next actions.")

# ----------------------------------------------------------- log outreach

st.markdown("**Log an outreach event**")
with st.form("log_outreach", clear_on_submit=True):
    c1, c2, c3 = st.columns(3)
    with c1:
        company_pick = st.selectbox(
            "Company",
            company_labels,
            index=company_labels.index(_prefill_label) if _prefill_label in company_labels else 0,
            key="oc_company",
        )
    with c2:
        channel = st.selectbox("Channel", CHANNELS, key="oc_channel")
    with c3:
        direction = st.selectbox("Direction", ["out", "in"], key="oc_direction")
    c4, c5 = st.columns(2)
    with c4:
        outcome = st.selectbox(
            "Outcome",
            list(actions.OUTCOME_OPTIONS),
            index=None,
            key="oc_outcome",
            help="sent / replied / no_reply / bounced / other.",
        )
    with c5:
        subject = st.text_input("Subject", key="oc_subject")
    notes = st.text_area("Notes", height=60, key="oc_notes")
    if st.form_submit_button("Log event"):
        cid = next(c["id"] for c in company_options if c["label"] == company_pick)
        actions.log_outreach(
            cid,
            channel=channel,
            direction=direction,
            outcome=outcome,
            subject=subject or None,
            notes=notes or None,
        )
        st.success("Outreach event logged.")

# ------------------------------------------------------------------ quotes

from buyerintel.crm.quotes import INCOTERMS, benchmark_unit_value  # noqa: E402
from buyerintel.crm.samples import STATUSES as SAMPLE_STATUSES  # noqa: E402

st.markdown("**Quotes**")
try:
    q_rows = queries.quotes_table()
except Exception as e:
    error_box("Could not load the quotes", exception=e)
    q_rows = []
if q_rows:
    st.dataframe(pd.DataFrame(q_rows), hide_index=True, key="quotes_table")
else:
    st.caption("No quotes yet.")
st.caption(
    "Calendula's own prices are the user's call - no stored price list. "
    "Trade-data unit values are a reference benchmark only."
)
with st.form("log_quote", clear_on_submit=True):
    c1, c2, c3, c4 = st.columns(4)
    with c1:
        q_company = st.selectbox(
            "Company ",
            company_labels,
            index=company_labels.index(_prefill_label) if _prefill_label in company_labels else 0,
            key="q_company",
        )
    with c2:
        q_price = st.number_input("Price", min_value=0.0, step=0.01, key="q_price")
    with c3:
        q_currency = st.text_input("Currency", "USD", key="q_currency")
    with c4:
        q_incoterm = st.selectbox("Incoterm", INCOTERMS, key="q_incoterm")
    c5, c6 = st.columns(2)
    with c5:
        q_qty = st.number_input("Quantity (kg)", min_value=0.0, step=1.0, key="q_qty")
    with c6:
        q_hs = st.text_input("HS (show benchmark, optional)", key="q_hs")
    if st.form_submit_button("Log quote"):
        cid = next(c["id"] for c in company_options if c["label"] == q_company)
        actions.log_quote(
            cid,
            price=q_price,
            currency=q_currency or "USD",
            incoterm=q_incoterm,
            qty=q_qty or None,
        )
        if q_hs:
            from buyerintel.db.engine import get_session

            bench_session = get_session()
            try:
                bench = benchmark_unit_value(bench_session, q_hs)
            finally:
                bench_session.close()
            if bench:
                st.info(f"Benchmark (reference only): {bench}")
        st.success("Quote logged.")

# ----------------------------------------------------------------- samples

st.markdown("**Samples**")
try:
    samples = queries.samples_table()
except Exception as e:
    error_box("Could not load the samples", exception=e)
    samples = {"rows": [], "ids": []}
if samples["ids"]:
    st.data_editor(
        pd.DataFrame(samples["rows"]),
        hide_index=True,
        key="samples_editor",
        disabled=("id", "company", "date", "terms"),
        column_config={
            "status": st.column_config.SelectboxColumn(
                "status",
                options=list(SAMPLE_STATUSES),
                required=True,
            )
        },
        on_change=_apply_sample_edits,
        args=(samples["ids"],),
    )
else:
    st.caption("No samples yet - log a sample offer below.")
with st.form("offer_sample", clear_on_submit=True):
    s_company = st.selectbox(
        "Company  ",
        company_labels,
        index=company_labels.index(_prefill_label) if _prefill_label in company_labels else 0,
        key="s_company",
    )
    if st.form_submit_button("Log sample offer"):
        cid = next(c["id"] for c in company_options if c["label"] == s_company)
        actions.offer_sample(cid)
        st.success("Sample offer logged with the fixed terms.")
