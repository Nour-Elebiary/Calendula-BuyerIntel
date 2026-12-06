"""Search page (Door B) (04_M9 s10.4 page 3, task M9.6.6).

Left: a free query box OR the plan builder (countries, product terms
from the ontology, languages, purpose, engines multi-select showing
health and status); a line shows how many queries the plan has and how
much of today's budget it uses; 'Run' enqueues SEARCH_RUN jobs (the
queries themselves are network work - always jobs, s10.1). Right: the
recent runs (engine, query, results, classified counts) and the engine
health panel with a 'Self-test' button (spawns `buyerintel
search-selftest`).

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5). The plan is built with `search.planner.plan_queries` (the
s8.4 logic, reused - not reimplemented).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box, status_pill


def _engine_label(e: dict) -> str:
    """The engines multi-select's option label: name, status, health and
    the verified label in plain text (s10.4 page 3; M10.9.2 adds the
    status + verified labels)."""
    bits = []
    bits.append("enabled" if e["enabled"] else "disabled")
    if e["enabled"]:
        state = "healthy" if e["last_ok"] else ("failing" if e["last_ok"] is False else "no runs")
        bits.append(state)
    bits.append(f"status={e.get('status', '-')}")
    bits.append(f"verified={e.get('verified', '-')}")
    return f"{e['engine']} ({' - '.join(bits)})"


st.subheader("Search")
st.caption(
    "Door B: query the search engines through the router; "
    "the results are classified and routed into the pipeline."
)

left, right = st.columns([2, 3])

# ----------------------------------------------------------------- left

with left:
    mode = st.radio("Mode", ["Free query", "Plan builder"], key="search_mode")

    plan: list[dict] = []
    engines_chosen: tuple[str, ...] = ()

    if mode == "Free query":
        query_text = st.text_input("Query", key="search_query")
        country_text = st.text_input("Country (optional)", key="search_country")
        if query_text.strip():
            entry: dict = {
                "query": query_text.strip(),
                "query_type": "general",
            }
            if country_text.strip():
                entry["country"] = country_text.strip()
            plan = [entry]
    else:
        try:
            country_opts = queries.country_options()
            term_opts = queries.ontology_terms()
            health = queries.engine_health()
            from buyerintel.search.querygen import COUNTRY_LANG

            lang_opts = sorted(set(COUNTRY_LANG.values()) | {"en"})
        except Exception as e:  # s10.5: the page still works
            error_box("Could not load the plan-builder options", exception=e)
            country_opts, term_opts, health = [], [], []
            lang_opts = ["en"]

        countries = st.multiselect("Countries", options=country_opts, key="plan_countries")
        terms = st.multiselect("Product terms (ontology)", options=term_opts, key="plan_terms")
        purpose = st.selectbox(
            "Purpose",
            options=["find_companies", "find_sources", "maps"],
            key="plan_purpose",
            help="find_companies: role words x terms; find_sources: "
                "sourcing contexts x terms (s8.4); maps: a Google Maps "
                "plan (M10.9.2) - the rows come from the cards, door B.",
        )
        languages = st.multiselect(
            "Languages (translated variants)", options=lang_opts, default=["en"], key="plan_langs"
        )
        engine_labels = {_engine_label(e): e["engine"] for e in health}
        engines = st.multiselect(
            "Engines (health shown per engine)",
            options=list(engine_labels),
            key="plan_engines",
        )
        engines_chosen = tuple(engine_labels[e] for e in engines)
        if purpose == "maps":
            # 13.3's Maps purpose: country, city and keyword pickers
            # that enqueue one MAPS_PLAN (the handler lands in M10.8.5;
            # enqueue-only - DECISIONS M10.9.2)
            maps_country = st.text_input(
                "Country (ISO code)", value="EG", key="maps_country")
            maps_city = st.text_input("City", value="", key="maps_city")
            maps_keyword = st.text_input(
                "Keyword", value="", key="maps_keyword")
            if maps_keyword.strip() and maps_country.strip():
                plan = [{
                    "maps_plan": True,
                    "country": maps_country.strip().upper(),
                    "city": maps_city.strip() or None,
                    "keyword": maps_keyword.strip(),
                }]
        elif terms and countries:
            try:
                from buyerintel.search.planner import plan_queries

                usage = queries.budget_usage(engines_chosen)
                # one plan per chosen country (plan_queries builds one
                # country's queries; the multi-select covers all of them)
                planned = []
                for country in countries:
                    planned.extend(
                        plan_queries(
                            country=country,
                            product_terms=list(terms),
                            purpose=purpose,
                            languages=[lang for lang in languages if lang != "en"],
                            engine_hint=list(engines_chosen) or None,
                            used_today={e: v["used"] for e, v in usage["per_engine"].items()},
                        )
                    )
                plan = [
                    {
                        "query": q.text,
                        "engines": list(q.engine_hint) or None,
                        "country": q.country,
                        "language": q.language,
                        "query_type": q.purpose,
                    }
                    for q in planned
                ]
            except Exception as e:
                error_box("Could not build the plan", exception=e)

    # ------------------------------------------------- the plan line
    try:
        usage = queries.budget_usage(engines_chosen)
    except Exception:
        usage = {"used": 0, "budget": 0, "per_run": 60}
    st.caption(
        f"{len(plan)} queries - today's budget: "
        f"{usage['used']}/{usage['budget']} queries used today "
        f"(per-run cap {usage['per_run']})."
    )

    if st.button("Run", type="primary", key="search_run"):
        if not plan:
            st.info("Type a query (or pick product terms) first - nothing to run.")
        elif len(plan) == 1 and plan[0].get("maps_plan"):
            try:
                entry = plan[0]
                item = actions.enqueue_maps_plan(
                    country=entry["country"], city=entry["city"],
                    keyword=entry["keyword"])
            except Exception as e:
                error_box("Could not queue the Maps plan", exception=e)
            else:
                if item:
                    st.success(f"MAPS_PLAN queued (#{item}).")
                else:
                    st.info("This Maps plan is already active.")
        else:
            try:
                counts = actions.enqueue_queries(plan)
            except Exception as e:
                error_box("Could not queue the searches", exception=e)
            else:
                st.success(
                    f"{counts['enqueued']} search job(s) queued"
                    + (f", {counts['duplicates']} already active" if counts["duplicates"] else "")
                    + "."
                )

# ---------------------------------------------------------------- right

with right:
    st.markdown("**Recent runs**")
    try:
        runs = queries.recent_search_runs(limit=20)
    except Exception as e:
        error_box("Could not load the recent runs", exception=e)
        runs = []
    if not runs:
        st.caption("No search runs yet.")
    for r in runs:
        with st.container(border=True):
            head = f"**{r['engine']}** - {r['query']} - {r['started_at_display']}"
            if r["ok"]:
                head += f" - {r['result_count'] or 0} results"
            else:
                head += f" - failed: {r['error'] or 'unknown'}"
            st.markdown(head)
            if r["classified"]:
                st.caption(
                    "Classified: "
                    + ", ".join(f"{k} {v}" for k, v in sorted(r["classified"].items()))
                )

    # 17.7 (M10.A.9): the Maps plan's progress per country
    st.markdown("**Maps plan progress** (per country)")
    try:
        prog = queries.maps_plan_progress()
    except Exception as e:
        error_box("Could not load the Maps plan progress", exception=e)
        prog = []
    if not prog:
        st.caption("No Maps plan yet - the nightly maps_autoplan task "
                   "fills it (or start it now below).")
        if st.button("Fill the Maps plan now", key="maps_autoplan_now",
                     help="Runs the nightly auto plan once: the "
                     "countries (tier counts, then trade value), the "
                     "tiles, the refresh-window skip, the nightly cap "
                     "of MAPS_SEARCH jobs."):
            summary = actions.enqueue_maps_autoplan()
            if summary is None:
                st.error("Could not run the auto plan - see the logs.")
            else:
                st.success(f"Maps auto plan done: {summary}")
    else:
        st.dataframe(pd.DataFrame(prog), hide_index=True,
                     key="maps_progress")

    st.markdown("**Engine health**")
    try:
        health = queries.engine_health()
    except Exception as e:
        error_box("Could not load the engine health", exception=e)
        health = []
    for e in health:
        col_e, col_s = st.columns([1, 2])
        with col_e:
            st.caption(e["engine"])
        with col_s:
            if not e["enabled"]:
                status_pill("disabled", "dormant")
            elif e["last_ok"] is True:
                status_pill("healthy", "running")
            elif e["last_ok"] is False:
                status_pill("failing", "failing")
            else:
                status_pill("no runs", "dormant")
        # M10.9.2 (13.3): the status and verified labels in plain text
        st.caption(f"{e['engine']}: status={e['status']} - "
                   f"verified={e['verified']}")
    if st.button(
        "Self-test",
        key="search_selftest",
        help="Runs `buyerintel search-selftest` - one fixed "
        "harmless query per enabled engine (network).",
    ):
        pid = actions.run_selftest()
        if pid is None:
            st.error("Could not start the self-test process - see the logs.")
        else:
            st.success(
                f"Self-test running (pid {pid}) - the results appear "
                "here when the engines have been probed."
            )
