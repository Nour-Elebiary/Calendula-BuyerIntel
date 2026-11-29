"""Import (Door C) page (04_M9 s10.4 page 4, task M9.6.4).

st.file_uploader (csv, tsv, txt, xlsx, xlsm); after the upload the page
shows the sheets, the detected header row, the mapping table
(st.data_editor with a role dropdown, confidence, method and three
sample values per column), the predicted richness distribution and how
many rows already match existing companies. Buttons: Import (queues the
IMPORT_FILE job - the heavy intake is a job, s10.1) and Save mapping
(the memo, s9.3.7). Below: the batch history with s9.5 result cards.
Expo name/year inputs prefill from the title rows (s9.2 notes).

All reads via ui.queries, all writes via ui.actions - no SQL here
(s10.5). The staging preview is computed in actions.stage_upload and
kept in st.session_state (the file_uploader value survives reruns).
"""

from __future__ import annotations

import csv
import io
import re

import streamlit as st

from buyerintel.ui import actions, queries
from buyerintel.ui.components import error_box, status_pill
from buyerintel.ui.theme import COLORS

UPLOADER_TYPES = ["csv", "tsv", "txt", "xlsx", "xlsm"]  # s10.4 page 4
# jobs queued by type for the result card (s9.5): the richness class ->
# first-job map from the s5.4 router
RICHNESS_JOB = {
    "rich": "ENRICH_LIGHT",
    "site_only": "ENRICH_LIGHT",
    "located": "ENRICH_LIGHT",
    "name_only": "DOMAIN_FIND",
    "profile_link": "PROFILE_FOLLOW",
    "url_only": "URL_CLASSIFY",
}

st.subheader("Import")
st.caption("Door C: import a CSV, TSV, TXT, XLSX or XLSM lead list.")

_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")


def _guess_expo_name(notes: list[str]) -> str:
    """The expo name guess from the title-row notes (s9.2: the notes
    often contain the expo name and year): the longest line with the
    year removed, else empty."""
    if not notes:
        return ""
    line = max(notes, key=len)
    return _YEAR_RE.sub("", line).strip(" -,") or ""


def _guess_expo_year(notes: list[str]) -> str:
    """The first plausible year in the title-row notes, as text."""
    for line in notes:
        match = _YEAR_RE.search(line)
        if match:
            return match.group(0)
    return ""


def _top_warnings(warnings: list[str], n: int = 3) -> list[tuple[str, int]]:
    """The n most common warnings with their counts (s9.5)."""
    from collections import Counter

    return Counter(warnings).most_common(n)


def error_rows_csv(rows: list[dict]) -> bytes:
    """The batch's error rows as CSV (s9.5: downloadable)."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=sorted({k for r in rows for k in r}))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue().encode("utf-8")


uploaded = st.file_uploader("Spreadsheet or CSV to import", type=UPLOADER_TYPES, key="import_file")

# ----------------------------------------------------------- stage + preview

preview = None
if uploaded is not None:
    stamp = f"{uploaded.name}:{uploaded.size}"
    if st.session_state.get("import_staged") != stamp:
        try:
            with st.spinner("Reading the file and detecting columns ..."):
                preview = actions.stage_upload(uploaded.getvalue(), uploaded.name)
            st.session_state["import_preview"] = preview
            st.session_state["import_staged"] = stamp
        except Exception as e:  # s10.5: one section's error box
            error_box("Could not read the file", exception=e)
            st.session_state["import_preview"] = None
            st.session_state["import_staged"] = None
    else:
        preview = st.session_state.get("import_preview")
else:
    st.session_state["import_preview"] = None
    st.session_state["import_staged"] = None

if preview is None and uploaded is None:
    st.markdown(
        '<div class="bi-card" style="color:'
        f'{COLORS["muted"]}">Nothing imported yet. Pick a spreadsheet or '
        "CSV above to start an import batch; the Import page queues the "
        "work, Mission Control shows the progress.</div>",
        unsafe_allow_html=True,
    )


def _roles_from_editor(editor_returns: dict[str, object]) -> dict[str, dict[str, str]]:
    """The roles as shown in the mapping editors (their rendered values,
    captured during this script run)."""
    out: dict[str, dict[str, str]] = {}
    for sheet, df in editor_returns.items():
        roles: dict[str, str] = {}
        for _, row in df.iterrows():
            role = str(row.get("role") or "").strip()
            if role:
                roles[str(row["column"])] = role
        out[sheet] = roles
    return out


def _roles_for_actions(editor_returns: dict[str, object]) -> dict[str, dict[str, str]]:
    """The roles the Import/Save actions apply: an explicit
    `import_map_overrides` session-state mapping (a programmatic hook -
    AppTest cannot simulate data_editor edits, its value is read-only)
    wins, otherwise the editors' rendered values."""
    overrides = st.session_state.get("import_map_overrides")
    if isinstance(overrides, dict) and overrides:
        return overrides
    return _roles_from_editor(editor_returns)


if preview is not None:
    try:
        editor_returns: dict[str, object] = {}
        if preview["auto_confirm"]:
            # s9.1.3: confidence >= threshold and a name column found -
            # the import proceeds WITHOUT a confirmation click; the expo
            # inputs prefill from the title notes and those values are
            # what the queued job carries.
            if not st.session_state.get(f"import_queued_{preview['batch_id']}"):
                item_id = actions.start_import(
                    preview,
                    _roles_for_actions(editor_returns),
                    expo_name=_guess_expo_name(preview["notes"]) or None,
                    expo_year=(
                        int(_guess_expo_year(preview["notes"]))
                        if _guess_expo_year(preview["notes"]).isdigit()
                        else None
                    ),
                )
                st.session_state[f"import_queued_{preview['batch_id']}"] = item_id is not None
            st.success(
                "High confidence - the import is queued already "
                f"(confidence {preview['confidence']:.2f})."
            )
        else:
            st.warning(
                "Confidence "
                f"{preview['confidence']:.2f} is low or no name column was "
                "found - review the mapping below, then press Import."
            )

        expo_col, year_col = st.columns(2)
        with expo_col:
            expo_name = st.text_input(
                "Expo name (optional)",
                value=_guess_expo_name(preview["notes"]),
                key="import_expo_name",
            )
        with year_col:
            expo_year_text = st.text_input(
                "Expo year (optional)",
                value=_guess_expo_year(preview["notes"]),
                key="import_expo_year",
            )

        for part in preview["parts"]:
            st.markdown(
                f"**{part['label'] or part['sheet'] or 'Sheet'}** - "
                f"header row {part['header_row']}: "
                f"{', '.join(part['headers'])} ({part['row_count']} rows)"
            )
            base = {
                "column": [c["column"] for c in part["columns"]],
                "role": [c["role"] for c in part["columns"]],
                "confidence": [c["confidence"] for c in part["columns"]],
                "method": [c["method"] for c in part["columns"]],
                "sample 1": [c["sample 1"] for c in part["columns"]],
                "sample 2": [c["sample 2"] for c in part["columns"]],
                "sample 3": [c["sample 3"] for c in part["columns"]],
            }
            import pandas as pd

            key = f"import_map_{part['sheet'] or 'main'}"
            edited = st.data_editor(
                pd.DataFrame(base),
                key=key,
                hide_index=True,
                disabled=("column", "confidence", "method", "sample 1", "sample 2", "sample 3"),
                column_config={
                    "role": st.column_config.SelectboxColumn(
                        "Role", options=list(actions.IMPORT_ROLES), required=True
                    )
                },
            )
            editor_returns[part["sheet"] or ""] = edited
            if part["richness_capped"]:
                st.caption(
                    "Richness estimated from the first "
                    f"{actions.PREVIEW_ROWS_CAP} rows (preview limit)."
                )
            if part["conversion_errors"]:
                st.caption(f"{part['conversion_errors']} row(s) skipped in preview.")

        # the predicted richness distribution + the existing-match count
        merged: dict[str, int] = {}
        for part in preview["parts"]:
            for cls, n in part["richness"].items():
                merged[cls] = merged.get(cls, 0) + n
        st.caption(
            "Predicted richness: "
            + (", ".join(f"{cls} {n}" for cls, n in sorted(merged.items())) or "none")
        )
        try:
            matches = queries.matches_existing(tuple(preview["names"]), tuple(preview["domains"]))
            st.caption(f"{matches} rows already match existing companies.")
        except Exception as e:  # s10.5: the page still works
            error_box("Could not count existing matches", exception=e)

        # ------------------------------------------------------- buttons
        go_col, save_col = st.columns(2)
        with go_col:
            if st.button("Import", type="primary", key="import_go"):
                try:
                    expo_year = int(expo_year_text) if expo_year_text.strip() else None
                except ValueError:
                    expo_year = None
                item_id = actions.start_import(
                    preview,
                    _roles_for_actions(editor_returns),
                    expo_name=expo_name.strip() or None,
                    expo_year=expo_year,
                )
                if item_id is None:
                    st.info("This batch is already queued for import.")
                else:
                    st.success("Import queued - progress in Mission Control.")
        with save_col:
            if st.button("Save mapping", key="import_save"):
                saved = actions.save_mapping(preview, _roles_for_actions(editor_returns))
                if saved:
                    st.success("Mapping saved for files with these columns.")
                else:
                    st.info("The batch is gone - upload the file again.")
    except Exception as e:
        error_box("The import preview failed", exception=e)


# ---------------------------------------------------------------- history

st.divider()
st.markdown("**Import history**")

try:
    batches = queries.import_batches()
except Exception as e:
    error_box("Could not load the import history", exception=e)
    batches = []

if not batches:
    st.caption("No import batches yet.")
for b in batches:
    try:
        with st.container(border=True):
            left, right = st.columns([3, 1])
            with left:
                st.markdown(
                    f"**{b['filename'] or 'batch'}**" + (f" - {b['label']}" if b["label"] else "")
                )
            with right:
                status_pill(
                    b["status"] or "unknown", "done" if b["status"] == "done" else "failing"
                )
            st.caption(
                f"{b['row_count'] or 0} rows - created {b['rows_new'] or 0} - "
                f"merged {b['rows_merged'] or 0} - skipped "
                f"{b['rows_skipped'] or 0} - errors {b['rows_error'] or 0}"
            )
            if b["richness_counts"]:
                st.caption(
                    "Richness: "
                    + ", ".join(f"{k} {v}" for k, v in sorted(b["richness_counts"].items()))
                )
            jobs: dict[str, int] = {}
            for cls, n in b["richness_counts"].items():
                jt = RICHNESS_JOB.get(cls)
                if jt:
                    jobs[jt] = jobs.get(jt, 0) + n
            if jobs:
                st.caption(
                    "Jobs queued: " + ", ".join(f"{jt} {n}" for jt, n in sorted(jobs.items()))
                )
            top = _top_warnings(b["warnings"])
            if top:
                st.caption("Warnings: " + "; ".join(f"{w} (x{n})" for w, n in top))
            if b["error_rows"]:
                st.download_button(
                    "Download error rows (CSV)",
                    data=error_rows_csv(b["error_rows"]),
                    file_name=f"batch_{b['id']}_errors.csv",
                    mime="text/csv",
                    key=f"import_errors_{b['id']}",
                )
            # 'Open Companies filtered to this batch' comes with the
            # Companies port (M9.6.7) - the page does not exist yet.
    except Exception as e:
        error_box(f"Could not render batch {b.get('id')}", exception=e)
