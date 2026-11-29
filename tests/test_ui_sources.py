"""The Sources page (Door A) + run-inspector dialog (04_M9 s10.4 page 2,
task M9.6.5 - tests BEFORE implementation).

Tabs: Sources (the registry table, the run-inspector dialog, the
'Add sources' text area), Expos (upcoming and past tables + 'Update
now'), Discover (the SOURCE_SEED form).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import (
    AuditLog,
    Expo,
    ScrapeRun,
    Source,
    WorkItem,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/sources.py"
)

# button order on the page (AppTest Buttons expose no label): [0] Add
# sources, then the expos tabs' 'Update now' buttons, then the Discover
# form submit - and when the dialog is open its buttons are the LAST
# four: Probe now, Mine now, Disable, Close (dialogs render after the
# main tree, verified empirically)


def _dialog_button(at, which: str):
    """The dialog's action button by position from the end."""
    last = {"probe": -4, "mine": -3, "disable": -2, "close": -1}[which]
    return at.button[last]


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


def _text(at) -> str:
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.value for t in at.text]
    parts += [h.value for h in at.subheader]
    parts += [str(e.value) for e in at.error]
    parts += [str(s.value) for s in at.success]
    parts += [str(w.value) for w in at.warning]
    parts += [str(i.value) for i in at.info]
    return "\n".join(parts)


def _df_texts(at) -> str:
    """All dataframe cell values as text (the tables' content)."""
    parts = []
    for el in at.dataframe:
        df = el.value
        if df is not None:
            parts.append(" ".join(str(v) for v in df.to_numpy().ravel()))
            parts.append(" ".join(str(c) for c in df.columns))
    return "\n".join(parts)


def _seed_source(**kw) -> int:
    s = _db()
    defaults = dict(
        url="https://www.example-fair.de/list",
        kind="expo",
        name="Example Fair",
        host="example-fair.de",
        country="Germany",
        status="active",
    )
    defaults.update(kw)
    src = Source(**defaults)
    s.add(src)
    s.commit()
    s.close()
    return src.id if src.id else _first_source_id()


def _first_source_id() -> int:
    s = _db()
    sid = s.scalars(select(Source.id)).first()
    s.close()
    return sid


def _seed_run(
    source_id: int,
    *,
    ok: bool = True,
    error_class: str | None = None,
    attempt_scenario: str = "ladder-r1",
) -> None:
    s = _db()
    s.add(
        ScrapeRun(
            source_id=source_id,
            url="https://www.example-fair.de/list",
            started_at=datetime.now(UTC) - timedelta(hours=1),
            finished_at=datetime.now(UTC) - timedelta(hours=1, minutes=-5),
            ok=ok,
            strategy="ladder",
            rung=1,
            pages=2,
            rows_found=12,
            rows_new=12,
            attempts=[
                {
                    "scenario": attempt_scenario,
                    "ok": ok,
                    "rows": 12,
                    "ms": 4321,
                    "error": None if ok else "403 challenge",
                }
            ],
            sample=[{"name": "A Ltd", "booth": "B12"}, {"name": "B Ltd", "booth": "C3"}],
            error_class=error_class,
        )
    )
    s.commit()
    s.close()


# ------------------------------------------------------------------- tabs


def test_smoke_tabs_render(session_db, clear_cache):
    """The page renders with the three tabs and the Sources table."""
    _seed_source()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "Sources" in text
    assert len(at.dataframe) >= 1  # the sources table
    assert "Add sources" in text  # the text area block
    assert "Find new sources" in text  # the discover form
    assert "Past" in text  # the expos tab (init_db seeds)


def test_sources_table_shows_the_spec_columns(session_db, clear_cache):
    """Columns: name, kind, host, country, status, last mined (Cairo
    time), rows last run, total rows, fail count."""
    s = _db()
    s.add(
        Source(
            url="https://www.example-fair.de/list",
            kind="expo",
            name="Example Fair",
            host="example-fair.de",
            country="Germany",
            status="active",
            last_mined_at=datetime(2026, 11, 29, 12, 0),  # naive UTC
            last_rows=12,
            total_rows=40,
            fail_count=1,
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    cells = _df_texts(at)
    for value in ("Example Fair", "expo", "example-fair.de", "Germany", "active", "12", "40", "1"):
        assert value in cells, value
    # Cairo time: 12:00 UTC = 14:00 Cairo (+02:00)
    assert "14:00" in cells, cells


def test_empty_sources_table_shows_one_next_action(session_db, clear_cache):
    at = _run_app()
    assert len(at.exception) == 0
    assert "No sources yet" in _text(at)


# ------------------------------------------------------- run inspector


def test_inspect_dialog_shows_history_and_error_meaning(session_db, clear_cache):
    """Row inspection opens a dialog with the scrape_run history: the
    attempts (scenario, ok, rows, ms, error), the sample rows, and the
    error class with its plain-English meaning."""
    sid = _seed_source()
    _seed_run(sid, ok=False, error_class="blocked")
    at = _run_app()
    assert len(at.exception) == 0
    at.selectbox[0].set_value(f"Example Fair (#{sid})").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "ladder-r1" in cells  # the attempt scenario
    assert "403 challenge" in cells  # the attempt error
    assert "A Ltd" in cells and "B12" in cells  # the sample rows
    text = _text(at)
    assert "blocked" in text.lower()
    assert "refused the request" in text.lower()  # the plain-English line


def test_probe_now_enqueues_from_the_dialog(session_db, clear_cache):
    sid = _seed_source()
    at = _run_app()
    at.selectbox[0].set_value(f"Example Fair (#{sid})").run()
    _dialog_button(at, "probe").set_value(True).run()  # 'Probe now'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "SOURCE_PROBE")).all()
    s.close()
    assert len(items) == 1 and items[0].entity_id == sid


def test_mine_now_enqueues_from_the_dialog(session_db, clear_cache):
    sid = _seed_source()
    at = _run_app()
    at.selectbox[0].set_value(f"Example Fair (#{sid})").run()
    _dialog_button(at, "mine").set_value(True).run()  # 'Mine now'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "MINE_SOURCE")).all()
    s.close()
    assert len(items) == 1 and items[0].entity_id == sid


def test_disable_button_sets_the_status(session_db, clear_cache):
    sid = _seed_source()
    at = _run_app()
    at.selectbox[0].set_value(f"Example Fair (#{sid})").run()
    _dialog_button(at, "disable").set_value(True).run()  # 'Disable'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    src = s.get(Source, sid)
    s.close()
    assert src.status == "disabled"


# ---------------------------------------------------------- add sources


def test_add_sources_from_the_text_area(session_db, clear_cache):
    """One URL per line; duplicates are no-ops; the writes are audited
    with source 'ui'."""
    _seed_source()  # https://www.example-fair.de/list already exists
    at = _run_app()
    at.text_area[0].set_value(
        "https://www.new-directory.com/members\nhttps://www.example-fair.de/list\n"
    )  # one new, one duplicate
    at.button[0].set_value(True).run()  # 'Add sources'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    urls = s.scalars(select(Source.url)).all()
    audits = s.scalars(select(AuditLog).where(AuditLog.table_name == "source")).all()
    s.close()
    assert len(urls) == 2
    assert any("new-directory.com" in u for u in urls)
    assert audits and all(a.source == "ui" for a in audits)
    assert "added 1" in _text(at).lower()


def test_add_sources_rejects_nothing_useful(session_db, clear_cache):
    """Blank lines and whitespace are ignored; a line without a URL is
    reported as invalid, not hidden and not inserted."""
    at = _run_app()
    at.text_area[0].set_value("https://www.ok.org/list\n\n   \nnot a url\n")
    at.button[0].set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    urls = s.scalars(select(Source.url)).all()
    s.close()
    assert len(urls) == 1  # only ok.org
    text = _text(at).lower()
    assert "added 1" in text
    assert "could not read" in text or "invalid" in text


# ------------------------------------------------------------------ expos


def test_expos_upcoming_and_past_with_update_now(session_db, clear_cache):
    """Upcoming and past tables with dates, venue, list URL, last mined,
    count, next check; 'Update now' enqueues EXPO_REFRESH."""
    s = _db()
    today = datetime.now(UTC).date()
    s.add(
        Expo(
            name="Future Fair",
            status="upcoming",
            next_start=today + timedelta(days=30),
            next_end=today + timedelta(days=34),
            venue="Messe K\u00f6ln",
            exhibitor_list_url="https://future.example/list",
            last_mined_at=datetime(2026, 11, 20, 10, 0),
            rows_last=310,
        )
    )
    s.add(
        Expo(
            name="Past Fair",
            status="past",
            next_start=today - timedelta(days=400),
            venue="Messe Hamburg",
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "Future Fair" in text and "Past Fair" in text
    assert "Messe K\u00f6ln" in text
    assert "https://future.example/list" in text
    assert "310" in text  # the count
    assert "due now" in text.lower()  # next check: never checked
    # 'Update now' for the upcoming expo (its button after the dialog-free
    # sources tab: [0] Add sources, then one Update now per expo row,
    # upcoming table first - init_db seeds known expos, so find the id
    # by name, not by row order)
    at.button[1].set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "EXPO_REFRESH")).all()
    s.close()
    assert len(items) == 1
    assert items[0].entity_id == _expo_id_by_name("Future Fair")


def _first_expo_id() -> int:
    s = _db()
    eid = s.scalars(select(Expo.id)).first()
    s.close()
    return eid


def _expo_id_by_name(name: str) -> int:
    s = _db()
    eid = s.scalars(select(Expo.id).where(Expo.name == name)).first()
    s.close()
    return eid


# --------------------------------------------------------------- discover


def test_discover_form_enqueues_source_seed(session_db, clear_cache):
    at = _run_app()
    # the discover form widgets (after the sources + expos tab widgets)
    kinds = [s for s in at.selectbox if s.value in ("expo", "directory", "association")]
    assert kinds, "no discover kind selectbox"
    kinds[0].set_value("directory")
    queries_clear = None  # noqa
    q = [t for t in at.text_input]
    # find the query input (the last text_input on the page)
    q[-1].set_value("herbs importer germany")
    # the form's submit button is the LAST button on the page
    at.button[-1].set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(select(WorkItem).where(WorkItem.job_type == "SOURCE_SEED")).all()
    s.close()
    assert len(items) == 1
    payload = items[0].payload or {}
    assert payload.get("kind") == "directory"
    assert payload.get("query") == "herbs importer germany"


# ------------------------------------------------------------------ unit


def test_error_meanings_cover_the_vocabulary():
    """Every s7.7 error class has a plain-English meaning."""
    from buyerintel.ui.components.run_inspector import ERROR_MEANINGS

    for cls in ("network", "timeout", "blocked", "needs_js", "no_list", "parse_empty", "unknown"):
        assert cls in ERROR_MEANINGS and ERROR_MEANINGS[cls].strip(), cls
