"""Companies page (04_M9 s10.4 page 5, task M9.6.7).

The table (display name, country, tier, score, richness, needs, last
enriched, last outreach, the contact flags, source), the filters in a
collapsible panel (country, tier, tags, richness, needs, has email /
phone / LinkedIn, last outreach window, source or batch), saved views
(ui_view), a count of matching rows, and the detail - opened on the
same page with tabs Overview, Contacts, People, Evidence, Outreach and
Pipeline (the stage + job history with a 'Re-run' button that enqueues
ENRICH_LIGHT).

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5). The row picker is a selectbox (AppTest cannot drive
dataframe row selection - DECISIONS M9.6.5, same pattern as Sources).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box, status_pill, tier_chip

st.subheader("Companies")
st.caption("The funnel: who we know, how rich the record is, what is missing.")


def _current_filters() -> dict:
    """The filter widgets -> the queries.companies_table filters dict
    (reads the widget values; defined before the expander uses it)."""
    filters: dict = {}
    if country_f != "(any)":
        filters["country"] = country_f
    if tier_f != "(any)":
        filters["tier"] = tier_f
    if tags_f:
        filters["tags"] = list(tags_f)
    if richness_f != "(any)":
        filters["richness"] = richness_f
    if needs_f:
        filters["needs"] = list(needs_f)
    if has_email:
        filters["has_email"] = True
    if has_phone:
        filters["has_phone"] = True
    if has_linkedin:
        filters["has_linkedin"] = True
    if outreach_f == "never contacted":
        filters["outreach"] = "never"
    elif outreach_f == "recent (30d)":
        filters["outreach"] = "recent"
    elif outreach_f == "stale (>30d)":
        filters["outreach"] = "stale"
    if source_f != "(any)":
        filters["source"] = source_f
    if batch_text.strip().isdigit():
        filters["batch_id"] = int(batch_text.strip())
    return filters


# --------------------------------------------------------------- filters

with st.expander("Filters", expanded=False):
    fcol1, fcol2, fcol3, fcol4 = st.columns(4)
    with fcol1:
        country_f = st.selectbox(
            "Country", ["(any)"] + queries.country_options(), key="cmp_country"
        )
        richness_f = st.selectbox(
            "Richness",
            ["(any)", "rich", "site_only", "located", "name_only", "profile_link", "url_only"],
            key="cmp_richness",
        )
    with fcol2:
        tier_f = st.selectbox("Tier", ["(any)", 1, 2, 3], key="cmp_tier")
        outreach_f = st.selectbox(
            "Last outreach",
            ["(any)", "never contacted", "recent (30d)", "stale (>30d)"],
            key="cmp_outreach",
        )
    with fcol3:
        tags_f = st.multiselect("Tags", queries.tag_options(), key="cmp_tags")
        needs_f = st.multiselect(
            "Needs", ["domain", "contacts", "people", "location"], key="cmp_needs"
        )
    with fcol4:
        has_email = st.checkbox("Has email", key="cmp_email")
        has_phone = st.checkbox("Has phone", key="cmp_phone")
        has_linkedin = st.checkbox("Has LinkedIn", key="cmp_linkedin")
    scol, bcol = st.columns(2)
    with scol:
        source_f = st.selectbox(
            "Source (import/source string)",
            ["(any)"] + queries.source_filter_options(),
            key="cmp_source",
        )
    with bcol:
        batch_text = st.text_input("Batch id (import batch number)", key="cmp_batch")

    # -------------------------------------------------- saved views
    views = queries.saved_views()
    view_labels = {f"{v['name']} (#{v['id']})": v for v in views}
    vcol, ncol, sbtn = st.columns([2, 2, 1])
    with vcol:
        picked = st.selectbox("Saved views", ["(none)"] + list(view_labels), key="cmp_views")
    with ncol:
        view_name = st.text_input("Save the current filters as", key="cmp_view_name")
    with sbtn:
        if st.button("Save view", key="cmp_save_view"):
            if view_name.strip():
                actions.save_view(view_name.strip(), _current_filters())
                st.success(f"View '{view_name.strip()}' saved.")
            else:
                st.info("Give the view a name first.")

    if picked != "(none)":
        filters = dict(view_labels[picked]["filters"])
    else:
        filters = _current_filters()

try:
    result = queries.companies_table(filters)
except Exception as e:
    error_box("Could not load the companies", exception=e)
    result = {"rows": [], "count": 0}

st.caption(f"{result['count']} companies shown.")
if not result["rows"]:
    st.caption(
        "No companies match. Import a file (Import page) or run "
        "a search (Search page) to fill the funnel."
    )
else:
    st.dataframe(pd.DataFrame(result["rows"]), hide_index=True, key="companies_table")

# ------------------------------------------------------- detail (picker)

detail_ids = {f"{r['name']} (#{r['id']})": r["id"] for r in result["rows"]}
picked_company = st.selectbox("Open a company", ["(none)"] + list(detail_ids), key="cmp_open")

if picked_company != "(none)":
    company_id = detail_ids[picked_company]
    try:
        detail = queries.company_detail(company_id)
    except Exception as e:
        error_box("Could not load the company", exception=e)
        detail = None
    if detail is not None:
        tab_over, tab_cont, tab_people, tab_evid, tab_pipe = st.tabs(
            ["Overview", "Contacts", "People", "Evidence", "Outreach and Pipeline"]
        )
        o = detail["overview"]
        with tab_over:
            left, right = st.columns(2)
            with left:
                st.markdown(f"**{o['name']}**")
                st.caption(
                    f"legal: {o['legal_name']} - domain: {o['domain']} - website: {o['website']}"
                )
                st.caption(f"{o['country']} - {o['city']} - {o['address']}")
                st.caption(f"state: {o['state']} ({o['state_reason']}) - size: {o['size_band']}")
            with right:
                if o["tier"]:
                    tier_chip(o["tier"])
                else:
                    st.caption("tier: -")
                score_s = f"{o['score']:.1f}" if isinstance(o["score"], (int, float)) else "-"
                st.caption(f"score: {score_s} - richness: {o['richness']}")
                st.caption("needs: " + (", ".join(o["needs"]) or "-"))
                st.caption("tags: " + (", ".join(o["tags"]) or "-"))
        with tab_cont:
            if not detail["contacts"]:
                st.caption("No contact points yet.")
            for k in detail["contacts"]:
                st.caption(f"{k['kind']}: {k['value']} ({k['verified']}, {k['confidence']:.2f})")
        with tab_people:
            if not detail["people"]:
                st.caption("No people yet - the People gate fills this.")
            for p in detail["people"]:
                dm = " - decision maker" if p["decision_maker"] else ""
                st.caption(f"{p['name']} - {p['title']} ({p['seniority']}){dm}")
        with tab_evid:
            ev = detail["evidence"]
            st.caption(f"first source: {ev['first_source']} - intake door: {ev['intake_door']}")
            st.caption(f"state reason: {ev['state_reason']}")
            if ev["attributes"]:
                st.caption("attributes: " + str(ev["attributes"]))
        with tab_pipe:
            st.markdown("**Stages**")
            if not detail["pipeline"]["stages"]:
                st.caption("No stage rows yet.")
            for s_row in detail["pipeline"]["stages"]:
                status_pill(
                    f"{s_row['stage']}: {s_row['status']}",
                    "done"
                    if s_row["status"] == "done"
                    else ("failing" if s_row["status"] == "failed" else "dormant"),
                )
            st.markdown("**Jobs**")
            if not detail["pipeline"]["items"]:
                st.caption("No pipeline jobs yet.")
            for w in detail["pipeline"]["items"]:
                kind = (
                    "done"
                    if w["status"] == "done"
                    else ("failing" if w["status"] in ("failed", "dead") else "dormant")
                )
                status_pill(f"{w['job_type']}: {w['status']}", kind)
                if w["error"]:
                    st.caption(f"#{w['id']}: {w['error']}")
            if st.button("Re-run", key="cmp_rerun", help="Enqueues ENRICH_LIGHT for this company."):
                item = actions.reenrich(company_id)
                if item:
                    st.success("ENRICH_LIGHT queued.")
                else:
                    st.info("An enrichment is already active for this company.")
