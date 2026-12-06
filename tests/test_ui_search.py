"""The Search page (Door B) + plan builder + engine health (04_M9 s10.4
page 3, task M9.6.6 - tests BEFORE implementation).

Left: a free query box or the plan builder (countries, product terms
from the ontology, languages, purpose, engines with health). A line
shows the plan's query count and today's budget usage. 'Run' enqueues
SEARCH_RUN jobs. Right: recent runs and the engine health panel with a
'Self-test' button.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import Company, SearchRun, WorkItem

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/search.py"
)

# button order on the page (AppTest Buttons expose no label):
# [0] Run | [1] Self-test


# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


@pytest.fixture()
def seeded_catalog(session_db):
    """The ontology products (seed_products seeds 42) + a country."""
    from buyerintel.catalog import seed_products
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Source

    s = get_session()
    seed_products(s)
    s.add(
        Company(
            canonical_name="test importer gmbh",
            display_name="Test Importer GmbH",
            country="Germany",
        )
    )
    s.add(
        Source(
            url="https://www.example-fair.de/list",
            kind="expo",
            name="Example Fair",
            host="example-fair.de",
            country="Germany",
        )
    )
    s.commit()
    s.close()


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


def _items(job_type: str):
    s = _db()
    rows = s.scalars(
        select(WorkItem).where(WorkItem.job_type == job_type).order_by(WorkItem.id)
    ).all()
    s.close()
    return rows


# --------------------------------------------------------------- the page


def test_smoke(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "Search" in _text(at)  # the subheader
    assert len(at.radio) == 1  # the mode radio
    assert at.radio[0].value == "Free query"  # the default mode
    assert len(at.button) == 3  # Run + Self-test (+ the Maps auto-plan
    # button when no plan exists yet - M10.9.27 replaced the CLI caption)
    assert "Engine health" in _text(at)  # the health panel
    assert "Recent runs" in _text(at)  # the runs panel


def test_free_query_enqueues_one_search_run(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    at.text_input[0].set_value("herbs importer Germany")
    at.button[0].set_value(True).run()  # 'Run'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    items = _items("SEARCH_RUN")
    assert len(items) == 1
    payload = items[0].payload or {}
    assert payload.get("query") == "herbs importer Germany"
    assert payload.get("query_type") == "general"


def test_empty_query_is_refused(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    at.button[0].set_value(True).run()  # 'Run' with no query
    assert len(at.exception) == 0
    assert _items("SEARCH_RUN") == []
    assert "query" in _text(at).lower()  # the refusal message


# --------------------------------------------------------- plan builder


def test_plan_builder_shows_the_plan_line_and_enqueues(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    at.radio[0].set_value("Plan builder").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    # multiselects: countries, product terms, languages, engines
    assert len(at.multiselect) >= 3
    at.multiselect[0].set_value(["Germany"])  # countries
    at.multiselect[1].set_value(["aniseed"])  # product terms (ontology)
    at.run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "queries" in text  # the plan line
    assert "budget" in text.lower()  # today's budget usage
    at.button[0].set_value(True).run()  # 'Run'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    items = _items("SEARCH_RUN")
    assert len(items) >= 1
    payload = items[0].payload or {}
    assert payload.get("country") == "Germany"
    assert payload.get("query_type") in ("find_companies", "find_sources")


def test_plan_without_terms_is_zero_and_refused(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    at.radio[0].set_value("Plan builder").run()
    at.multiselect[0].set_value(["Germany"])  # country, no product terms
    at.run()
    text = _text(at)
    assert "0 queries" in text
    at.button[0].set_value(True).run()
    assert len(at.exception) == 0
    assert _items("SEARCH_RUN") == []


def test_plan_builder_engines_hints_reach_the_payload(session_db, clear_cache, seeded_catalog):
    at = _run_app()
    at.radio[0].set_value("Plan builder").run()
    at.multiselect[0].set_value(["Germany"])
    at.multiselect[1].set_value(["aniseed"])
    # the engines multiselect is the last one; its options carry health
    engines_ms = at.multiselect[-1]
    options = list(engines_ms.options) if hasattr(engines_ms, "options") else []
    assert options, "no engine options"
    bing = [o for o in options if o.startswith("bing")]
    assert bing, options
    engines_ms.set_value(bing)
    at.run()
    at.button[0].set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    items = _items("SEARCH_RUN")
    assert len(items) >= 1
    payload = items[0].payload or {}
    assert payload.get("engines") == ["bing"]


# --------------------------------------------------------- engine health


def test_engine_health_shows_status_per_engine(session_db, clear_cache, seeded_catalog):
    s = _db()
    s.add(
        SearchRun(
            engine="bing", query="test", ok=True, started_at=datetime.now(UTC), result_count=5
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    text = _text(at)
    assert "bing" in text
    assert "google" in text  # the disabled engine listed
    assert "disabled" in text.lower()


def test_selftest_button_spawns_the_command(session_db, clear_cache, seeded_catalog, monkeypatch):
    import buyerintel.ui.actions as actions

    calls = []

    class _FakeProc:
        pid = 9999

    monkeypatch.setattr(actions, "_spawn", lambda args: calls.append(args) or _FakeProc())
    at = _run_app()
    # button order: [0] Run, [1] the Maps auto-plan (no plan yet in a
    # fresh DB - M10.9.27), [2] Self-test
    at.button[2].set_value(True).run()  # 'Self-test'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert calls == [["search-selftest"]]


def test_recent_runs_panel_shows_the_rows(session_db, clear_cache, seeded_catalog):
    s = _db()
    s.add(
        SearchRun(
            engine="bing",
            query="herbs importer Germany",
            ok=True,
            result_count=7,
            classified={"company_site": 4, "directory": 3},
            started_at=datetime.now(UTC),
        )
    )
    s.add(
        SearchRun(
            engine="duckduckgo",
            query="aniseed buyer",
            ok=False,
            error="timeout",
            started_at=datetime.now(UTC),
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    cells = "\n".join(
        " ".join(str(v) for v in (el.value.to_numpy().ravel() if el.value is not None else []))
        + " "
        + " ".join(str(c) for c in (el.value.columns if el.value is not None else []))
        for el in at.dataframe
    )
    text = _text(at) + "\n" + cells
    assert "bing" in text and "herbs importer Germany" in text
    assert "company_site" in text  # the classified counts
    assert "duckduckgo" in text and "timeout" in text


# ------------------------------------------------------------------ unit


def test_ontology_terms_lists_the_product_names(seeded_catalog, clear_cache):
    terms = queries.ontology_terms()
    assert "aniseed" in terms and "anise" in terms
    assert terms == sorted(terms)
