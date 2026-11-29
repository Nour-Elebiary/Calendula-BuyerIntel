"""Calendula BuyerIntel - the st.navigation app entry (04_M9 s10.2 +
s10.4, task M9.6.3).

Run with `buyerintel serve` (wraps `streamlit run src/buyerintel/ui/
app.py`, unchanged). The entry owns the page config and injects the
theme CSS (s10.3), then navigates:

- Mission Control (s10.4 page 1) - the new default page;
- the previous single-file app as the "Previous pages" entry, unchanged,
  until every page is ported (removal is M9.6.10).
"""

from __future__ import annotations

from pathlib import Path

import streamlit as st

st.set_page_config(page_title="Calendula BuyerIntel", page_icon="\U0001f33c", layout="wide")

from buyerintel.ui.theme import CSS  # noqa: E402 - after set_page_config

st.markdown(f"<style>{CSS}</style>", unsafe_allow_html=True)

st.sidebar.caption("Calendula BuyerIntel - logs and recommends, never sends.")

# worker status in the sidebar (s10.2 code-structure note)
with st.sidebar:
    from buyerintel.ui import queries  # noqa: E402
    from buyerintel.ui.components import status_pill  # noqa: E402

    heartbeats = queries.worker_status()
    if queries.worker_running():
        status_pill("worker running", "running")
    elif heartbeats:
        status_pill("worker stale (heartbeat stopped)", "failing")
    else:
        status_pill("worker stopped", "dormant")
    for hb in heartbeats[:1]:
        st.caption(
            f"pid {hb['pid']} - {hb['worker_id']}"
            f"{' - ' + hb['current_job'] if hb['current_job'] else ''}"
        )

_HERE = Path(__file__).resolve().parent

nav = st.navigation(
    {
        "Pipeline": [
            st.Page(
                str(_HERE / "pages" / "mission_control.py"),
                title="Mission Control",
                icon="\U0001f33c",
                default=True,
            ),
            st.Page(
                str(_HERE / "pages" / "import_data.py"),
                title="Import",
                icon="\U0001f4e5",
            ),
            st.Page(
                str(_HERE / "pages" / "sources.py"),
                title="Sources",
                icon="\U0001f5fa",
            ),
            st.Page(
                str(_HERE / "pages" / "search.py"),
                title="Search",
                icon="\U0001f50d",
            ),
            st.Page(
                str(_HERE / "pages" / "companies.py"),
                title="Companies",
                icon="\U0001f3e2",
            ),
            st.Page(
                str(_HERE / "pages" / "people.py"),
                title="People",
                icon="\U0001f465",
            ),
            st.Page(
                str(_HERE / "pages" / "outreach.py"),
                title="Outreach",
                icon="\U0001f4e3",
            ),
            st.Page(
                str(_HERE / "pages" / "market.py"),
                title="Market",
                icon="\U0001f4c8",
            ),
            st.Page(
                str(_HERE / "pages" / "system.py"),
                title="System",
                icon="\u2699\ufe0f",
            ),
        ],
        "Previous pages": [
            st.Page(
                str(_HERE / "legacy.py"),
                title="Dashboard, Companies, Outreach ... (M8 layout)",
                icon="\U0001f5c2\ufe0f",
            ),
        ],
    }
)
nav.run()
