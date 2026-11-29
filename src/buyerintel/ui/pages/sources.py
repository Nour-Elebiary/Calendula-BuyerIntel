"""Sources page (Door A) (04_M9 s10.4 page 2, task M9.6.5).

Tabs: Sources (the registry table - name, kind, host, country, status
pill, last mined in Cairo time, rows last run, total rows, fail count;
a run-inspector dialog with the scrape_run history and Probe now /
Mine now / Disable buttons; the 'Add sources' text area), Expos
(upcoming and past tables with an 'Update now' action that enqueues
EXPO_REFRESH), Discover (the SOURCE_SEED form).

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5). The inspector opens from a selectbox (a normal keyboard-
friendly widget; AppTest cannot drive st.dataframe row selection -
DECISIONS M9.6.5) and stays open while a source is selected, so the
dialog's action buttons show fresh state on their rerun.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box
from buyerintel.ui.components.run_inspector import run_inspector

st.subheader("Sources")
st.caption("Door A: the source registry, expos and discovery.")

tab_sources, tab_expos, tab_discover = st.tabs(["Sources", "Expos", "Discover"])

SOURCE_KINDS = ("expo", "directory", "association")


def _cairo(dt) -> str:
    """Naive-UTC timestamps display in Cairo time (s10.5)."""
    if dt is None:
        return "-"
    from buyerintel.timeutil import to_local

    return to_local(dt).strftime("%Y-%m-%d %H:%M")


# ============================================================= Sources tab

with tab_sources:
    try:
        sources = queries.sources_table()
    except Exception as e:
        error_box("Could not load the sources", exception=e)
        sources = []

    if not sources:
        st.caption("No sources yet. Add website URLs below (one per line) or use the Discover tab.")
    else:
        rows = [
            {
                "name": s["name"] or s["host"] or s["url"],
                "kind": s["kind"] or "-",
                "host": s["host"] or "-",
                "country": s["country"] or "-",
                "status": s["status"] or "-",
                "last mined (Cairo)": _cairo(s["last_mined_at"]),
                "rows last run": s["rows_last"] if s["rows_last"] is not None else "-",
                "total rows": s["total_rows"] if s["total_rows"] is not None else "-",
                "fail count": s["fail_count"] or 0,
            }
            for s in sources
        ]
        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            key="sources_table",
            column_config={"status": st.column_config.TextColumn("status", width="small")},
        )

    # ---- run inspector: pick a source, the dialog shows its run history
    if sources:
        labels = {f"{s['name'] or s['host'] or s['url']} (#{s['id']})": s["id"] for s in sources}
        choice = st.selectbox(
            "Inspect a source",
            options=list(labels),
            index=None,
            placeholder="Choose a source ...",
            key="sources_inspect",
        )
        if choice is not None:
            selected_id = labels[choice]
            try:
                runs = queries.source_runs(selected_id)
            except Exception as e:
                error_box("Could not load the run history", exception=e)
                runs = []
            _actions_feedback = st.session_state.pop("sources_feedback", None)
            if _actions_feedback:
                st.success(_actions_feedback)

            @st.dialog(f"Run inspector - {choice}", width="large")
            def _inspector_dialog() -> None:
                run_inspector(runs)
                b_probe, b_mine, b_disable, b_close = st.columns(4)
                with b_probe:
                    if st.button("Probe now", key="ri_probe"):
                        item = actions.enqueue_job(
                            "SOURCE_PROBE",
                            entity_type="source",
                            entity_id=selected_id,
                            dedupe_key=f"probe:{selected_id}",
                        )
                        st.session_state["sources_feedback"] = (
                            "Probe queued." if item else "A probe is already queued."
                        )
                        st.rerun()
                with b_mine:
                    if st.button("Mine now", key="ri_mine"):
                        item = actions.enqueue_job(
                            "MINE_SOURCE",
                            entity_type="source",
                            entity_id=selected_id,
                            dedupe_key=f"mine:{selected_id}",
                        )
                        st.session_state["sources_feedback"] = (
                            "Mine queued." if item else "A mine is already queued."
                        )
                        st.rerun()
                with b_disable:
                    disabled = st.session_state.get("sources_selected_disabled")
                    label = "Re-enable" if disabled else "Disable"
                    if st.button(label, key="ri_disable"):
                        target = "active" if disabled else "disabled"
                        if actions.set_source_status(selected_id, target):
                            st.session_state["sources_selected_disabled"] = not disabled
                            st.session_state["sources_feedback"] = f"Source set to {target}."
                            st.rerun()
                with b_close:
                    if st.button("Close", key="ri_close"):
                        st.session_state["sources_inspect"] = None
                        st.rerun()

            _inspector_dialog()
            # track the selected source's current status for the
            # Disable/Re-enable label
            _sel = next((s for s in sources if s["id"] == selected_id), None)
            st.session_state["sources_selected_disabled"] = bool(
                _sel and _sel["status"] == "disabled"
            )

    # ------------------------------------------------------- add sources
    st.divider()
    st.markdown("**Add sources**")
    new_urls = st.text_area(
        "One URL per line",
        height=80,
        key="sources_add",
        help="Each line becomes a registry row; duplicates are kept as-is.",
    )
    if st.button("Add sources", key="sources_add_btn"):
        urls = [u for u in (new_urls or "").splitlines()]
        try:
            counts = actions.add_sources(urls)
        except Exception as e:
            error_box("Could not add the sources", exception=e)
        else:
            parts = [f"added {counts['added']}", f"existing {counts['existing']}"]
            if counts["invalid"]:
                parts.append(f"could not read {counts['invalid']} line(s) (not URLs)")
            st.success(", ".join(parts) + ".")

# =============================================================== Expos tab

with tab_expos:
    try:
        expos = queries.expo_tables()
    except Exception as e:
        error_box("Could not load the expos", exception=e)
        expos = {"upcoming": [], "past": []}

    if not expos["upcoming"] and not expos["past"]:
        st.caption("No expos yet. Use the Discover tab (kind: expo) to find upcoming fairs.")
    for title, key in (("Upcoming", "upcoming"), ("Past", "past")):
        rows = expos[key]
        if not rows:
            continue
        st.markdown(f"**{title}**")
        for e_row in rows:
            with st.container(border=True):
                left, right = st.columns([4, 1])
                with left:
                    st.markdown(
                        f"**{e_row['name']}** - {e_row['dates']}"
                        + (f" - {e_row['venue']}" if e_row["venue"] else "")
                    )
                    st.caption(
                        f"{e_row['country'] or '-'} - list: "
                        f"{e_row['list_url'] or '-'} - last mined "
                        f"{_cairo(e_row['last_mined_at'])} - count "
                        f"{e_row['count'] if e_row['count'] is not None else '-'}"
                        f" - next check: {e_row['next_check']}"
                    )
                with right:
                    if st.button("Update now", key=f"expo_upd_{e_row['id']}"):
                        item = actions.enqueue_job(
                            "EXPO_REFRESH",
                            entity_type="expo",
                            entity_id=e_row["id"],
                            dedupe_key=f"expo:{e_row['id']}",
                        )
                        if item:
                            st.success("Expo refresh queued.")
                        else:
                            st.info("Already queued.")

# ============================================================ Discover tab

with tab_discover:
    st.caption(
        "Find new sources: the scheduler sweeps the expo calendar "
        "automatically; a query below makes one targeted search."
    )
    with st.form("discover_form"):
        kind = st.selectbox("Kind of source", options=list(SOURCE_KINDS))
        country = st.text_input("Country (optional)", key="discover_country")
        query = st.text_input(
            "Query (optional)",
            key="discover_query",
            help="Without a query, the calendar sweep runs for the kind+country.",
        )
        go = st.form_submit_button("Discover", type="primary")
    if go:
        payload: dict = {"kind": kind}
        if country.strip():
            payload["country"] = country.strip()
        if query.strip():
            payload["query"] = query.strip()
        item = actions.enqueue_job("SOURCE_SEED", payload=payload, priority=60, dedupe_key=None)
        if item:
            st.success("Discovery queued - new sources appear in the table above.")
        else:
            st.info("An identical discovery is already queued.")
