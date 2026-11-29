"""System page (04_M9 s10.4 page 9, task M9.6.9).

Eight tabs: Queue (a filterable work_item explorer with retry and
cancel), Scheduler (jobs, cron in UTC and the next run in Cairo time,
pause/resume), Engines (health + the self-test spawn), Canary (a
placeholder - the canary command and its tab land in M9.7.1), Audit
(read-only, filtered), Backups ('Back up now' via
sqlite3.Connection.backup, keep the newest 14), Logs (the last 200
lines of data/logs/buyerintel.log) and Database (the alembic revision
+ table row counts).

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5). Queue retry/cancel act on the dataframe's selected row
(one-click; AppTest cannot drive row selection - DECISIONS M9.6.5 - so
the actions' DB contracts are unit-tested elsewhere).
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box, status_pill

st.subheader("System")
st.caption(
    "The machinery: the queue, the scheduler, the engines, the "
    "audit trail, the backups and the database."
)

(
    tab_q,
    tab_s,
    tab_e,
    tab_c,
    tab_a,
    tab_b,
    tab_l,
    tab_d,
) = st.tabs(
    [
        "Queue",
        "Scheduler",
        "Engines",
        "Canary",
        "Audit",
        "Backups",
        "Logs",
        "Database",
    ]
)

# ------------------------------------------------------------------ Queue

with tab_q:
    c1, c2 = st.columns(2)
    with c1:
        status_f = st.selectbox(
            "Status",
            ["(any)", "queued", "running", "done", "failed", "dead", "cancelled"],
            key="sys_q_status",
        )
    with c2:
        type_f = st.selectbox(
            "Job type",
            ["(any)"] + queries.work_type_options(),
            key="sys_q_type",
        )
    q_filters: dict = {}
    if status_f != "(any)":
        q_filters["status"] = status_f
    if type_f != "(any)":
        q_filters["job_type"] = type_f
    try:
        queue = queries.work_items_table(q_filters)
    except Exception as e:
        error_box("Could not load the queue", exception=e)
        queue = {"rows": [], "count": 0}
    st.caption(f"{queue['count']} work items shown.")
    if not queue["rows"]:
        st.caption("No work items match.")
        picked_item = None
    else:
        event = st.dataframe(
            pd.DataFrame(queue["rows"]),
            hide_index=True,
            key="sys_queue",
            on_select="rerun",
            selection_mode="single-row",
        )
        picked_item = None
        if event.selection.rows:
            picked_item = queue["rows"][event.selection.rows[0]]["id"]
        c1, c2 = st.columns(2)
        with c1:
            if st.button("Retry", key="sys_retry", help="Requeue the selected item."):
                if picked_item is None:
                    st.info("Select a work item first.")
                elif actions.retry_item(picked_item):
                    st.success(f"Work item #{picked_item} requeued.")
                else:
                    st.info("Only a dead/failed item can be retried.")
        with c2:
            if st.button("Cancel", key="sys_cancel", help="Cancel the selected queued item."):
                if picked_item is None:
                    st.info("Select a work item first.")
                elif actions.cancel_item(picked_item):
                    st.success(f"Work item #{picked_item} cancelled.")
                else:
                    st.info("Only a queued/running item can be cancelled.")

# -------------------------------------------------------------- Scheduler

with tab_s:
    try:
        jobs = queries.scheduler_jobs()
    except Exception as e:
        error_box("Could not load the scheduler jobs", exception=e)
        jobs = []
    if not jobs:
        st.caption("No scheduler jobs (seed them with `buyerintel jobs-import`).")
    else:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "job": j["job_id"],
                        "cron (UTC)": j["cron"],
                        "task": j["task"],
                        "enabled": "yes" if j["enabled"] else "no",
                        "next run (Cairo)": j["next_run_cairo"] or "-",
                        "last run (Cairo)": j["last_run_cairo"],
                        "last status": j["last_status"],
                    }
                    for j in jobs
                ]
            ),
            hide_index=True,
            key="sys_jobs",
        )
        job_pick = st.selectbox("Job", [j["job_id"] for j in jobs], key="sys_job_pick")
        pc, rc = st.columns(2)
        with pc:
            if st.button("Pause", key="sys_pause"):
                if actions.pause_job(job_pick):
                    st.success(f"Job {job_pick} paused.")
                else:
                    st.info("Unknown job.")
        with rc:
            if st.button("Resume", key="sys_resume"):
                if actions.resume_job(job_pick):
                    st.success(f"Job {job_pick} resumed.")
                else:
                    st.info("Unknown job.")

# --------------------------------------------------------------- Engines

with tab_e:
    st.markdown("**Engine health**")
    try:
        health = queries.engine_health()
    except Exception as e:
        error_box("Could not load the engine health", exception=e)
        health = []
    for e in health:
        col_n, col_s = st.columns([1, 2])
        with col_n:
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
    if st.button(
        "Self-test",
        key="sys_selftest",
        help="Runs `buyerintel search-selftest` - one fixed "
        "harmless query per enabled engine (network).",
    ):
        pid = actions.run_selftest()
        if pid is None:
            st.error("Could not start the self-test process.")
        else:
            st.success(f"Self-test running (pid {pid}).")

# ---------------------------------------------------------------- Canary

with tab_c:
    st.markdown("**Canary**")
    st.caption(
        "The canary re-runs every hand recipe (config/sites/) against its "
        "saved fixture - offline, must always pass. With --online it also "
        "re-probes up to 3 active sources and reports rows dropped under "
        "half of last_rows."
    )
    try:
        report = queries.canary_results()
    except Exception as e:
        error_box("Could not read the canary report", exception=e)
        report = None
    if report is None:
        st.caption(
            "No canary run yet - use 'Run canary' below (or "
            "`buyerintel canary`; the nightly schedule is M9.7.2)."
        )
    else:
        st.caption(
            f"Last run {report.get('ran_at', '?')} - checked "
            f"{report.get('checked', 0)}, passed {report.get('passed', 0)}, "
            f"failed {report.get('failed', 0)}."
        )
        for r in report.get("results") or []:
            if r["ok"]:
                status_pill(
                    f"{r['recipe']}: {r['rows']} rows via {r['winner'] or '-'}",
                    "done",
                )
            else:
                status_pill(f"{r['recipe']}: FAIL", "failing")
                st.caption(
                    f"{r['host'] or '-'} - {r['error_class'] or 'error'} - "
                    + ("; ".join(r["notes"]) or "no notes")
                )
        for s_ in report.get("skipped") or []:
            st.caption(f"skip {s_['recipe']}: {s_['reason']}")
        for o in report.get("online") or []:
            if o["ok"] and not o["dropped"]:
                status_pill(
                    f"probe {o['name'] or o['url']}: {o['rows_found']} rows "
                    f"(last {o['last_rows']})",
                    "done",
                )
            else:
                status_pill(f"probe {o['name'] or o['url']}: FAIL", "failing")
                st.caption(
                    f"{o['rows_found']} rows vs last {o['last_rows']} - "
                    + ("; ".join(o["notes"]) or "no notes")
                )
    if st.button(
        "Run canary",
        key="sys_canary",
        help="Runs `buyerintel canary --offline` (every recipe vs its fixture; no network).",
    ):
        pid = actions.run_canary()
        if pid is None:
            st.error("Could not start the canary process - see the logs.")
        else:
            st.success(
                f"Canary running (pid {pid}) - the failures appear here "
                "when it has written data/canary.json."
            )

# ----------------------------------------------------------------- Audit

with tab_a:
    st.markdown("**Audit log** (read-only)")
    a1, a2 = st.columns(2)
    with a1:
        table_f = st.selectbox(
            "Table", ["(any)"] + queries.audit_table_options(), key="sys_a_table"
        )
    with a2:
        source_f = st.text_input("Source contains", key="sys_a_source")
    a_filters: dict = {}
    if table_f != "(any)":
        a_filters["table_name"] = table_f
    if source_f.strip():
        a_filters["source"] = source_f.strip()
    try:
        audit = queries.audit_log_table(a_filters)
    except Exception as e:
        error_box("Could not load the audit log", exception=e)
        audit = {"rows": [], "count": 0}
    st.caption(f"{audit['count']} audit rows shown.")
    if audit["rows"]:
        st.dataframe(pd.DataFrame(audit["rows"]), hide_index=True, key="sys_audit")
    else:
        st.caption("No audit rows match.")

# --------------------------------------------------------------- Backups

with tab_b:
    st.markdown("**Backups**")
    st.caption(
        "A consistent `sqlite3.Connection.backup` snapshot into "
        "data/backups/YYYYMMDD-HHMM.db; the newest 14 are kept (the "
        "scheduler also backs up nightly - M9.7.2)."
    )
    if st.button("Back up now", key="sys_backup"):
        target = actions.backup_now()
        if target:
            st.success(f"Backup written: {target}")
        else:
            st.error("The backup failed - see the logs.")

# ------------------------------------------------------------------ Logs

with tab_l:
    st.markdown("**Logs** - the last 200 lines of data/logs/buyerintel.log")
    try:
        tail = queries.log_tail(200)
    except Exception as e:
        error_box("Could not read the log", exception=e)
        tail = []
    if tail:
        st.code("\n".join(tail), language=None)
    else:
        st.caption("No log file yet.")

# -------------------------------------------------------------- Database

with tab_d:
    st.markdown("**Database**")
    try:
        info = queries.database_info()
    except Exception as e:
        error_box("Could not read the database info", exception=e)
        info = {"revision": None, "tables": []}
    st.caption(f"Schema revision (alembic_version): {info['revision'] or '-'}")
    if info["tables"]:
        st.dataframe(
            pd.DataFrame(info["tables"], columns=["table", "rows"]),
            hide_index=True,
            key="sys_tables",
        )
