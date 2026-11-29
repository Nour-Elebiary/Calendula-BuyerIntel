"""Error box component (s10.3): `st.error` with an expander holding the
details and a 'copy details' text area."""

from __future__ import annotations

import streamlit as st


def error_box(title: str, details: str = "", exception: Exception | None = None) -> None:
    """Render the error title; the expander (open only when the exception
    carries a traceback) holds the details and a text area the user can
    copy from."""
    if exception is not None:
        import traceback

        if details:
            details = f"{details}\n\n{traceback.format_exception(exception)}"
        else:
            details = "".join(traceback.format_exception(exception))
    st.error(title)
    with st.expander("Details"):
        st.text(details or "(no details)")
        st.text_area(
            "Copy details", value=details or "", height=160, key=f"copy_{abs(hash(title)) % 10_000}"
        )
