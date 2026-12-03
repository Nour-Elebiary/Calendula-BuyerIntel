"""Mission Control (04_M9 s10.4 page 1, task M9.6.3).

Six gate cards (Discover, Mine, Intake, Enrich, People, Score and act)
mapped from `work_item.job_type`; worker status with the 'Process queue
now' and 'Stop' buttons; a live area (`st.fragment(run_every=3)`) with
the 15 most recent finished or failed jobs; 'Needs attention' with
one-click actions; 'Today' (the outreach suggestions); 'Funnel' (counts
by richness and tier). All reads via ui.queries, all writes via
ui.actions - page files contain no SQL (s10.5).
"""

from __future__ import annotations

import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import gate_card, status_pill
from buyerintel.ui.theme import COLORS

WORKER_STALE_AFTER_S = queries.WORKER_STALE_AFTER_S


def _worker_is_running() -> bool:
    return queries.worker_running()


def _gate_state(counts: dict[str, int], worker_running: bool) -> str:
    """s10.4: danger when the gate has dead jobs; warn when jobs are
    queued and nothing finished in 30 minutes while the worker is not
    running (nothing drains the queue); else ok."""
    if counts["dead"]:
        return "danger"
    if counts["queued"] and counts["done"] == 0 and not worker_running:
        return "warn"
    return "ok"


# ------------------------------------------------------------- the page

st.subheader("Mission Control")

counts = queries.gate_counts()
worker_running = _worker_is_running()

# the six gate cards in a row (s10.4)
cols = st.columns(6)
for col, (name, gate_counts) in zip(cols, counts.items(), strict=False):
    with col:
        state = _gate_state(gate_counts, worker_running)
        gate_card(
            name,
            done=gate_counts["done"],
            queued=gate_counts["queued"],
            running=gate_counts["running"],
            dead=gate_counts["dead"],
            state=state,
        )

# ------------------------------------------------- worker status + buttons

with st.container(border=True):
    left, right = st.columns([2, 1])
    with left:
        st.markdown("**Worker**")
        if worker_running:
            status_pill("running", "running")
        else:
            status_pill("not running", "dormant")
    with right:
        if st.button(
            "Process queue now",
            type="primary",
            disabled=worker_running,
            help="Starts `buyerintel work --max-idle 30`.",
        ):
            pid = actions.start_worker()
            if pid is None:
                st.error("Could not start the worker process - see the logs.")
            else:
                st.success(f"Worker started (pid {pid}).")
                st.rerun()
        if st.button("Stop"):
            stopped_any = False
            for hb in queries.worker_status():
                if hb["worker_id"].startswith("ui-"):
                    stopped_any = actions.stop_worker(hb["worker_id"]) or stopped_any
            if stopped_any:
                st.success("Worker stopped.")
                st.rerun()
            else:
                st.info("No worker was started from this UI.")

# ----------------------------------------------------- live area (fragment)


@st.fragment(run_every=3)
def _recent_jobs() -> None:
    rows = queries.recent_finished_jobs(limit=15)
    if not rows:
        st.caption("No finished jobs yet.")
        return
    for row in rows:
        kind = "done" if row["status"] == "done" else "failing"
        label = row["job_type"]
        text = f"{row['status']}"
        if row["error"]:
            text += f" - {str(row['error'])[:80]}"
        status_pill(f"{label} {text}", kind)


with st.container(border=True):
    st.markdown("**Recent jobs**")
    _recent_jobs()

# -------------------------------------------------------- needs attention

with st.container(border=True):
    st.markdown("**Needs attention**")
    report = queries.needs_attention()
    lines = False

    if report["dead_jobs"]:
        lines = True
        st.markdown(f"{report['dead_jobs']} dead job(s) - failed for good.")
        for row in queries.recent_finished_jobs(limit=50):
            if row["status"] != "dead":
                continue
            col_a, col_b = st.columns([3, 1])
            col_a.caption(f"#{row['id']} {row['job_type']}: {str(row['error'] or '')[:80]}")
            if col_b.button("Retry", key=f"retry_{row['id']}"):
                actions.retry_item(row["id"])
                st.rerun()

    for src in report["failing_sources"]:
        lines = True
        col_a, col_b = st.columns([3, 1])
        col_a.caption(f"Source failing: {src['name']}")
        if col_b.button("Probe again", key=f"probe_{src['id']}"):
            actions.enqueue_job(
                "SOURCE_PROBE", entity_type="source", entity_id=src["id"], priority=60
            )
            st.rerun()

    for engine in report["blocked_engines"]:
        lines = True
        st.caption(
            f"Engine blocked: {engine} (re-run `buyerintel search-selftest` on the System page)"
        )

    if report["stale_worker"]:
        lines = True
        st.caption("Worker heartbeat is stale - the worker may have died.")

    # the M10.9.2 access lines (13.3) ----------------------------------

    deferred = report.get("deferred_jobs") or {}
    if deferred.get("deferred_now"):
        lines = True
        resume = deferred.get("earliest_resume")
        from buyerintel.timeutil import to_local

        when = (f", earliest resumes {to_local(resume):%Y-%m-%d %H:%M} "
                "(Cairo)") if resume else ""
        st.caption(f"{deferred['deferred_now']} deferred job(s) waiting{when}.")
        for reason in (deferred.get("reasons") or [])[:5]:
            st.caption(f"- deferred: {reason}")

    for row in report.get("quota_exhausted") or []:
        lines = True
        resets = row.get("resets_at")
        when = f", resets {resets:%Y-%m-%d %H:%M} (UTC)" if resets else ""
        st.caption(f"Solver quota used up: {row['provider']}{when}.")

    for b in report.get("breaker_open") or []:
        lines = True
        from buyerintel.timeutil import to_local

        st.caption(
            f"Breaker open: host {b['host']} (exit {b['exit']}) until "
            f"{to_local(b['open_until']):%Y-%m-%d %H:%M} (Cairo)."
        )

    if report.get("flaresolverr_down"):
        lines = True
        st.caption(
            "FlareSolverr is down"
            + (f" - {report['flaresolverr_detail']}"
               if report.get("flaresolverr_detail") else "")
            + " - rung 5 is unavailable until it runs."
        )

    for engine in report.get("parser_pending_engines") or []:
        lines = True
        st.caption(
            f"Engine {engine} is parser_pending - its parser waits for "
            "a live capture (M10.7)."
        )

    for host in report.get("no_proxy_hosts") or []:
        lines = True
        st.caption(
            f"No usable proxy for {host} (its per_host policy needs the "
            "pool) - sync or add proxies."
        )

    if not lines:
        st.caption("Nothing needs attention.")

# ------------------------------------------------------------------ today

with st.container(border=True):
    st.markdown("**Today**")
    suggestions = queries.outreach_suggestions(limit=10)
    if not suggestions:
        st.caption("No outreach suggestions yet.")
    for row in suggestions:
        channel = f" via {row['channel']}" if row.get("channel") else ""
        st.caption(
            f"#{row['company_id']} {row['name']}: "
            f"{row['action']}{channel} ({row.get('reason', '')})"
        )

# ----------------------------------------------------------------- funnel

with st.container(border=True):
    st.markdown("**Funnel**")
    funnel = queries.funnel()
    col_r, col_t = st.columns(2)
    with col_r:
        st.caption("By richness class")
        if funnel["richness"]:
            for richness, n in sorted(funnel["richness"].items(), key=lambda kv: kv[0]):
                st.markdown(
                    f"<span class='bi-pill' style='color:{COLORS['ink']};"
                    f"background:{COLORS['surface']};"
                    f"border:1px solid {COLORS['border']}'>"
                    f"richness {richness}: {n}</span>",
                    unsafe_allow_html=True,
                )
        else:
            st.caption("No companies yet.")
    with col_t:
        st.caption("By tier")
        if funnel["tier"]:
            for tier, n in sorted(funnel["tier"].items()):
                st.markdown(
                    f"<span class='bi-pill' style='color:{COLORS['ink']};"
                    f"background:{COLORS['surface']};"
                    f"border:1px solid {COLORS['border']}'>"
                    f"{tier}: {n}</span>",
                    unsafe_allow_html=True,
                )
        else:
            st.caption("No companies yet.")
