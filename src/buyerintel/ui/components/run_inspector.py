"""Run-inspector component (s10.2 components/, s10.4 page 2 dialog).

Renders one source's `scrape_run` history: per run the attempts as a
list (scenario, ok, rows, milliseconds, error), the sample rows, and
the error class with its plain-English meaning (s7.7 vocabulary).
Render-only: the dialog's buttons (Probe now, Mine now, Disable) are
the page's (they call ui.actions).
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import streamlit as st

# s7.7 error classes (first match wins in the fetch ladder) and what
# they mean for the user (plain English, no jargon)
ERROR_MEANINGS: dict[str, str] = {
    "network": "The site could not be reached (DNS or connection failure).",
    "timeout": "The site took too long to answer - it may be slow or down.",
    "blocked": (
        "The site refused the request (403 / bot challenge). The miner "
        "does not bypass protections; try a different source."
    ),
    "needs_js": (
        "The list is rendered by JavaScript and no browser rung was "
        "available - the page returned an empty shell."
    ),
    "no_list": "The page loaded but no exhibitor list was recognized on it.",
    "parse_empty": (
        "The page loaded and looked right, but no rows could be read - the layout may have changed."
    ),
    "unknown": "Something else went wrong - see the attempt errors below.",
}


def _fmt_ms(ms: Any) -> str:
    try:
        return f"{int(ms)} ms"
    except (TypeError, ValueError):
        return "-"


def run_inspector(runs: list[dict[str, Any]]) -> None:
    """The run history for one source, newest first (`queries.source_runs`)."""
    if not runs:
        st.caption("No runs recorded for this source yet - probe it first.")
        return

    latest = runs[0]
    if latest["error_class"]:
        st.error(
            f"**{latest['error_class']}** - "
            f"{ERROR_MEANINGS.get(latest['error_class'], 'Unknown problem.')}"
        )
    elif latest["ok"]:
        st.success("The latest run succeeded.")
    else:
        st.warning("The latest run failed without a classified error.")

    latest_run = latest
    st.markdown(
        f"Last run {latest_run['started_at_display']} - "
        f"{latest_run['rows_found'] or 0} rows found, "
        f"{latest_run['rows_new'] or 0} new, "
        f"{latest_run['pages'] or 0} pages, strategy "
        f"{latest_run['strategy'] or '-'} (rung {latest_run['rung'] or '-'})"
    )

    for run in runs:
        header = f"Run #{run['id']}"
        if run["ok"]:
            header += " - ok"
        elif run["error_class"]:
            header += f" - {run['error_class']}"
        else:
            header += " - failed"
        with st.expander(header, expanded=run["id"] == runs[0]["id"]):
            st.markdown(f"URL: {run['url'] or '-'}")
            attempts = [
                {
                    "scenario": a.get("scenario"),
                    "ok": bool(a.get("ok")),
                    "rows": a.get("rows"),
                    "milliseconds": _fmt_ms(a.get("ms")),
                    "error": a.get("error") or "",
                }
                for a in (run["attempts"] or [])
            ]
            if attempts:
                st.dataframe(pd.DataFrame(attempts), hide_index=True, key=f"ri_att_{run['id']}")
            if run["sample"]:
                st.caption("Sample rows (first 5):")
                st.dataframe(
                    pd.DataFrame(run["sample"][:5]),
                    hide_index=True,
                    key=f"ri_sample_{run['id']}",
                )
