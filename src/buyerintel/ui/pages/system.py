"""System page (04_M9 s10.4 page 9, task M9.6.9).

Eight tabs: Queue (a filterable work_item explorer with retry and
cancel), Scheduler (jobs, cron in UTC and the next run in Cairo time,
pause/resume), Engines (health + the self-test spawn), Canary (a
placeholder - the canary command and its tab land in M9.7.1), Audit
(read-only, filtered), Backups ('Back up now' via
sqlite3.Connection.backup, keep the newest 14), Logs (the last 200
lines of data/logs/buyerintel.log) and Database (the alembic revision
+ table row counts).

M10.9.2 (05_M10 s13.3) adds the 'Access' tab: rung status (from the
recorded attempts), the proxy pool, the profiles, the solver quota,
the breaker state per (exit, host), the last 50 attempts, the engine
table, and the three enqueue buttons (Run self-test / Re-test
proxies / Refresh public proxies).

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
    "audit trail, the backups, the database and the access layer."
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
    tab_acc,
    tab_setup,
    tab_maint,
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
        "Access",
        "Setup",
        "Maintenance",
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

# ---------------------------------------------------------------- Access

with tab_acc:
    st.markdown("**Access** - the fetch ladder's live machinery (13.3).")

    c_run, c_proxy, c_pub = st.columns(3)
    with c_run:
        if st.button("Run self-test", key="acc_selftest",
                     help="Enqueues ACCESS_SELFTEST {engines: true} - the "
                          "probes are network work, always a job."):
            item = actions.enqueue_access_selftest()
            if item:
                st.success(f"ACCESS_SELFTEST queued (#{item}).")
            else:
                st.info("A self-test job is already active.")
    with c_proxy:
        if st.button("Re-test proxies", key="acc_proxytest",
                     help="Enqueues PROXY_HEALTH (13.2)."):
            item = actions.retest_proxies()
            if item:
                st.success(f"PROXY_HEALTH queued (#{item}).")
            else:
                st.info("A proxy-health job is already active.")
    with c_pub:
        if st.button("Refresh public proxies", key="acc_pub",
                     help="Enqueues PROXY_REFRESH (13.2)."):
            item = actions.refresh_public_proxies()
            if item:
                st.success(f"PROXY_REFRESH queued (#{item}).")
            else:
                st.info("A proxy-refresh job is already active.")

    # ------------------------------------------------- rung status
    st.markdown("**Rung status** (from the recorded attempts, 7 days)")
    try:
        rung_rows = queries.access_rung_rows()
    except Exception as e:
        error_box("Could not read the rung stats", exception=e)
        rung_rows = []
    if rung_rows:
        st.dataframe(
            pd.DataFrame(rung_rows).rename(columns={
                "rung": "rung", "attempts": "attempts",
                "successes": "successes", "challenges": "challenges",
                "solves": "solves used", "bytes": "bytes"}),
            hide_index=True, key="acc_rungs",
        )

    # ------------------------------------------------- the proxy pool
    st.markdown("**Proxy pool**")
    try:
        pool = queries.access_proxy_pool()
    except Exception as e:
        error_box("Could not read the proxy pool", exception=e)
        pool = []
    if not pool:
        st.caption("No proxies configured.")
    else:
        st.dataframe(pd.DataFrame(pool), hide_index=True,
                     key="acc_pool")

    c_prof, c_break = st.columns(2)
    with c_prof:
        st.markdown("**Profiles**")
        try:
            prof = queries.access_profiles()
        except Exception as e:
            error_box("Could not read the profiles", exception=e)
            prof = {}
        st.caption(
            f"{prof.get('active', 0)} active - {prof.get('retired', 0)} "
            f"retired - {prof.get('blocks', 0)} blocks"
        )
    with c_break:
        st.markdown("**Breakers open** (per exit and host)")
        try:
            breakers = queries.access_breakers()
        except Exception as e:
            error_box("Could not read the breaker state", exception=e)
            breakers = []
        if not breakers:
            st.caption("No breaker is open.")
        for b in breakers:
            status_pill(
                f"exit {b['exit']} - {b['host']} until "
                f"{b['open_until'].strftime('%Y-%m-%d %H:%M')} (Cairo)",
                "failing",
            )

    # ------------------------------------------------- the solver quota
    st.markdown("**Solver quota** (the ledger's windows)")
    try:
        quota = queries.access_solver_quota()
    except Exception as e:
        error_box("Could not read the solver quota", exception=e)
        quota = []
    if quota:
        st.dataframe(
            pd.DataFrame([
                {"provider": r["provider"],
                 "used today": r["used_today"],
                 "left today": r["left_today"]
                 if r["left_today"] is not None else "-",
                 "used month": r["used_month"],
                 "left month": r["left_month"]
                 if r["left_month"] is not None else "-",
                 "bad answers": f"{r['bad_rate']:.0%}",
                 "demoted": str(r["demoted"]).lower()}
                for r in quota]),
            hide_index=True, key="acc_quota",
        )

    # ------------------------------------------------- the engine table
    st.markdown("**Engines**")
    try:
        engine_rows = queries.access_engine_table()
    except Exception as e:
        error_box("Could not read the engine table", exception=e)
        engine_rows = []
    if engine_rows:
        st.dataframe(pd.DataFrame(engine_rows), hide_index=True,
                     key="acc_engines")

    # ------------------------------------------------- the last attempts
    st.markdown("**Last 50 attempts** (outcome and challenge)")
    try:
        attempts = queries.access_attempts(limit=50)
    except Exception as e:
        error_box("Could not read the attempts", exception=e)
        attempts = []
    if not attempts:
        st.caption("No attempts recorded yet.")
    else:
        st.dataframe(pd.DataFrame(attempts), hide_index=True,
                     key="acc_attempts")

    # ------------------------------------------------- the adaptive pacing
    st.markdown("**Adaptive pacing** (current vs starting per pair, "
                "17.5 - the system learning)")
    try:
        pacing = queries.access_pacing()
    except Exception as e:
        error_box("Could not read the pacing state", exception=e)
        pacing = []
    if not pacing:
        st.caption("No learned pairs yet (the multiplier is 1.0 = the "
                   "starting delay everywhere).")
    else:
        st.dataframe(
            pd.DataFrame([{
                "exit": r["exit"], "host class": r["host class"],
                "starting s": f"{r['starting']:.1f}",
                "current s": f"{r['current']:.1f}",
                "multiplier": f"{r['multiplier']:.2f}x",
                "clean streak": r["clean streak"],
            } for r in pacing]),
            hide_index=True, key="acc_pacing")

# ------------------------------------------------------------------ Setup

with tab_setup:
    """The Setup panel (05_M10 task M10.A.10): each prerequisite, its
    version, its state and the next missions - read from
    docs/SETUP_REPORT.md (generated by `buyerintel setup-report` or
    the button below; the checks are local-only, no web calls)."""
    import buyerintel.system.setup_report as setup_report

    if st.button("Re-generate report now", key="setup_regen"):
        try:
            result = setup_report.generate()
            st.success(
                f"docs/SETUP_REPORT.md written: "
                f"{result['counts']['done']} done / "
                f"{result['counts']['skipped']} skipped / "
                f"{result['counts']['failed']} failed.")
        except Exception as e:
            error_box("Could not generate the report", exception=e)

    try:
        rows = setup_report.read_report()
    except Exception as e:
        error_box("Could not read the report", exception=e)
        rows = []
    if not rows:
        st.caption(
            "No report yet - run `buyerintel setup-report` (or "
            "scripts/setup.ps1, step 12) or the button above.")
    else:
        c_done = sum(1 for r in rows if r["state"] == "done")
        c_skip = sum(1 for r in rows if r["state"] == "skipped")
        c_fail = sum(1 for r in rows if r["state"] == "failed")
        st.markdown(
            f"**{c_done} done / {c_skip} skipped / {c_fail} failed**")
        st.dataframe(
            pd.DataFrame([{
                "prerequisite": r["name"], "state": r["state"],
                "version": r["version"], "reason": r["reason"],
                "next step": r["next"]} for r in rows]),
            hide_index=True, key="setup_rows")
        missions = setup_report.next_missions()
        if missions:
            st.markdown("**Next missions**")
            st.markdown("\n".join(missions))

# -------------------------------------------------------------- Maintenance

with tab_maint:
    """The Maintenance panel (05_M10 task M10.A.12): the data-size
    check (the 5 GB warning with the biggest folders), the weekly
    scrapling install (idempotent) and the updates-available list for
    the main libraries - read from data/maintenance_report.json
    (written by `buyerintel maintenance` or the nightly sched task);
    the button regenerates. The updates are NEVER applied
    automatically - the owner reads the list and decides."""
    import buyerintel.system.maintenance as maintenance

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Refresh report now", key="maint_refresh"):
            try:
                report = maintenance.run_maintenance()
                st.success(maintenance.maintenance_summary(report))
            except Exception as e:
                error_box("Could not run the maintenance pass",
                          exception=e)
    with c2:
        if st.button("Run scrapling install (weekly, idempotent)",
                     key="maint_install"):
            try:
                st.info(f"scrapling install: "
                        f"{maintenance.run_scrapling_install()}")
            except Exception as e:
                error_box("Could not run the install", exception=e)

    report = maintenance.read_report()
    if report is None:
        st.caption(
            "No report yet - run `buyerintel maintenance` (or the "
            "nightly sched task) or the button above.")
    else:
        size = report.get("size") or {}
        if size.get("over"):
            st.warning(
                f"**data/ is {size.get('total_human')} - over the "
                f"{size.get('budget_human')} budget.** The biggest "
                "folders are below; consider a prune or an archive.")
        else:
            st.info(
                f"data/ is {size.get('total_human')} of the "
                f"{size.get('budget_human')} budget.")
        biggest = size.get("biggest") or []
        if biggest:
            st.markdown("**The biggest folders**")
            st.dataframe(
                pd.DataFrame([{"path": f["path"],
                               "size": f["human"]}
                              for f in biggest]),
                hide_index=True, key="maint_biggest")
        st.markdown("**Updates available** (never applied "
                    "automatically)")
        for line in report.get("update_lines") or []:
            st.write(line)
