"""The Import page (04_M9 s10.4 page 4 - Door C, task M9.6.4 - tests
BEFORE implementation).

THE ACCEPTANCE: the page's AppTest smoke test - upload a file, the page
stages the batch, shows the sheets/header/mapping/richness preview, and
queues the IMPORT_FILE job without raising.
"""

from __future__ import annotations

import sys

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import AuditLog, ImportBatch, WorkItem

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/import_data.py"
)

GERMAN_CSV = (  # fixture 2 (s9.6): confidence 1.0 -> auto-confirm path
    b"Firma;Land;Webseite;Ansprechpartner;Telefon\n"
    b"Kraeuter Kuehne KG;Deutschland;kraeuter-kuehne.de;Frau Mueller;+49 30 111222\n"
    b"Gewuerz Mayer;Oesterreich;gewuerz-mayer.at;Herr Huber;+43 1 333444\n"
)

JUNK_CSV = (  # no detectable name column -> confidence 0 -> needs the click
    b"Thing A,Thing B\nx1,y1\nx2,y2\n"
)

TITLE_CSV = (  # title row above the header (expo name + year prefill)
    b"ANUGA 2027 Cologne\nName,Country\nAurora Bio,Germany\n"
)


# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _run_app():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=120)
    at.run()
    return at


def _upload(at, filename: str, content: bytes):
    at.file_uploader[0].upload(filename, content, "text/csv")
    at.run()


def _text(at) -> str:
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.value for t in at.text]
    return "\n".join(parts)


def _page_text(at) -> str:
    return _text(at)


# ------------------------------------------------------------- the page


def test_smoke_empty_page(session_db, clear_cache):
    """No file uploaded: no exception, the uploader renders, one next
    action is visible (s10.5 empty state)."""
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert len(at.file_uploader) == 1
    assert "Import" in _page_text(at)


def test_upload_stages_batch_and_shows_the_preview(session_db, clear_cache):
    """THE ACCEPTANCE (AppTest smoke): an upload stages a batch, shows the
    sheet, the header row, the mapping table, the predicted richness and
    the existing-match count - and the batch row is audited source 'ui'."""
    at = _run_app()
    _upload(at, "german.csv", GERMAN_CSV)
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _page_text(at)
    assert "Firma" in text  # the detected header
    assert "header row" in text.lower()  # the detected header row
    assert len(at.dataframe) >= 1  # the mapping table
    assert "Predicted richness" in text  # the richness distribution
    assert "already match" in text  # existing-match count
    s = _db()
    batches = s.scalars(select(ImportBatch)).all()
    s.close()
    assert len(batches) == 1
    assert batches[0].status == "parsed"
    assert batches[0].filename == "german.csv"  # the ORIGINAL name is kept
    audits = s.scalars(select(AuditLog).where(AuditLog.table_name == "import_batch")).all()
    s.close()
    # the audit is per field; every row must carry the UI source
    assert audits and all(a.source == "ui" for a in audits)


def test_auto_confirm_queues_import_file_without_a_click(session_db, clear_cache):
    """s9.1.3: confidence >= threshold and a name column found - the
    import is queued on upload (the owner wants no needless steps)."""
    at = _run_app()
    _upload(at, "german.csv", GERMAN_CSV)
    assert len(at.exception) == 0
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "IMPORT_FILE")).all()
    batches = s.scalars(select(ImportBatch)).all()
    s.close()
    assert len(items) == 1
    assert items[0].entity_id == batches[0].id
    assert items[0].status == "queued"


def _import_button(at):
    """The Import button (the first button on the page; AppTest Button
    elements expose no label)."""
    assert at.button, "no Import button rendered"
    return at.button[0]


def test_low_confidence_waits_for_the_import_click(session_db, clear_cache):
    """s9.1.3: otherwise the page waits for one confirmation - the Import
    button is that confirmation (nothing queued before the click)."""
    at = _run_app()
    _upload(at, "junk.csv", JUNK_CSV)
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "IMPORT_FILE")).all()
    s.close()
    assert items == []
    assert "review" in _page_text(at).lower()  # the mapping-needs-review note
    _import_button(at).set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "IMPORT_FILE")).all()
    s.close()
    assert len(items) == 1 and items[0].entity_id is not None


def test_import_click_dedupes_the_batch_job(session_db, clear_cache):
    """A second Import click does not queue the same batch twice."""
    at = _run_app()
    _upload(at, "junk.csv", JUNK_CSV)
    _import_button(at).set_value(True).run()
    _import_button(at).set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "IMPORT_FILE")).all()
    s.close()
    assert len(items) == 1


def test_edited_roles_reach_the_batch_and_the_memo(session_db, clear_cache):
    """Editing a role in the mapping table reaches the batch mapping via
    'Import' and the memo via 'Save mapping' (s9.3.7). AppTest cannot
    simulate data_editor edits (its value is read-only, verified), so the
    test uses the page's import_map_overrides session-state hook."""
    at = _run_app()
    _upload(at, "german.csv", GERMAN_CSV)
    at.session_state["import_map_overrides"] = {"": {"Telefon": "ignore"}}
    at.button[1].set_value(True).run()  # 'Save mapping'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    from buyerintel.db.models import ColumnMappingMemo

    s = _db()
    memo = s.scalars(select(ColumnMappingMemo)).all()
    s.close()
    assert len(memo) == 1 and memo[0].times_used == 1
    stored = memo[0].mapping
    assert stored["columns"]["Telefon"]["role"] == "ignore"
    _import_button(at).set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    batch = s.scalars(select(ImportBatch)).all()[0]
    s.close()
    cols = batch.mapping["parts"][0]["mapping"]["columns"]
    assert cols["Telefon"]["role"] == "ignore"
    assert cols["Firma"]["role"] == "name"  # untouched roles survive


def test_expo_inputs_prefilled_from_title_rows(session_db, clear_cache):
    """The title rows are kept as notes (s9.2) - the optional expo inputs
    prefill from them."""
    at = _run_app()
    _upload(at, "title.csv", TITLE_CSV)
    assert len(at.exception) == 0
    names = [t.value for t in at.text_input]
    assert any("ANUGA" in v for v in names), names
    assert any("2027" in v for v in names), names


# --------------------------------------------------------------- history


def test_history_shows_the_result_card(session_db, clear_cache):
    """s9.5: finished batches show counts, the richness distribution, the
    jobs queued by type, the most common warnings and the error download."""
    s = _db()
    s.add(
        ImportBatch(
            filename="expo_leads.xlsx",
            sha256="ab" * 32,
            status="done",
            row_count=10,
            rows_new=7,
            rows_merged=2,
            rows_skipped=1,
            rows_error=0,
            rows_done=10,
            richness_counts={"rich": 4, "site_only": 3, "name_only": 3},
            mapping={
                "parts": [
                    {
                        "sheet": "",
                        "mapping": {
                            "columns": {},
                            "unmapped": [],
                            "warnings": [
                                "no country column found",
                                "no country column found",
                                "2 title rows dropped",
                            ],
                        },
                    }
                ]
            },
            finished_at=__import__("datetime").datetime.now(__import__("datetime").UTC),
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _page_text(at)
    assert "expo_leads.xlsx" in text
    assert "created 7" in text and "merged 2" in text and "skipped 1" in text
    assert "rich" in text and "site_only" in text
    assert "ENRICH_LIGHT" in text  # jobs queued by type
    assert "no country column found" in text  # top warnings (deduped)
    assert "2 title rows dropped" in text
    assert len(at.download_button) == 0  # no error rows on this batch


def test_history_error_download_carries_the_rows(session_db, clear_cache):
    """The error rows are downloadable as CSV (s9.5). AppTest exposes the
    download button (its .value is the pressed state, not the data), so
    the CSV bytes come from the pure builder."""
    s = _db()
    s.add(
        ImportBatch(
            filename="bad.xlsx",
            sha256="cd" * 32,
            status="done",
            error_rows=[{"row": 4, "name": "Total", "reason": "junk name"}],
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    assert len(at.download_button) == 1
    assert at.download_button[0].value is False  # rendered, not pressed

    import csv
    import io

    from buyerintel.ui.pages.import_data import error_rows_csv

    rows = list(
        csv.DictReader(
            io.StringIO(
                error_rows_csv([{"row": 4, "name": "Total", "reason": "junk name"}]).decode("utf-8")
            )
        )
    )
    assert rows[0]["reason"] == "junk name" and rows[0]["row"] == "4"


def test_history_empty_state(session_db, clear_cache):
    at = _run_app()
    assert len(at.exception) == 0
    assert "No import batches yet" in _page_text(at)


# ------------------------------------------------------- unit: prediction


def test_predict_richness_mirrors_the_s54_precedence():
    """The preview estimator classifies converted rows like the intake
    classifier does (rich > site_only > profile_link > located >
    name_only)."""
    from buyerintel.imports.rows import predict_richness
    from buyerintel.intake.core import IntakeRow

    rows = [
        IntakeRow(name="A", website="https://a.example", country="DE", emails=["a@b.de"]),
        IntakeRow(name="B", website="https://b.example"),
        IntakeRow(name="C", profile_url="https://expo.example/c"),
        IntakeRow(name="D", country="FR"),
        IntakeRow(name="E"),
    ]
    assert predict_richness(rows) == {
        "rich": 1,
        "site_only": 1,
        "profile_link": 1,
        "located": 1,
        "name_only": 1,
    }
