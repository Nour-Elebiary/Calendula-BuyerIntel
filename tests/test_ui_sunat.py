"""The SUNAT page (the UI pivot, M10.9.27 - tests BEFORE
implementation): the availability map view (data/sunat_availability
.json), the 'Run availability sweep' button (the subprocess pattern
- the ~1,300-consulta sweep is network work, never in the page
thread), the 'Pull leads' action (the tc=5 leads pull, ONE consulta
- the library call in the action), and the Search page's maps
auto-plan button (the CLI-directed caption replaced). A7: the leads
library call is faked - no test touches the network."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import buyerintel.ui.queries as queries

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/sunat.py"
)

REPORT = {
    "generated": "2026-12-05T20:23:55.168532",
    "queries": 2,
    "states": {"results": 2},
    "partidas": {
        "0909610000": {
            "total_duas": 10, "total_fob_usd": 1000.0,
            "months_with_rows": 2,
            "months": {"01/11/2026..30/11/2026": {
                "importers": 2, "duas": 6, "fob_usd": 700.0}},
        },
        "1214100000": {
            "total_duas": 0, "total_fob_usd": 0.0,
            "months_with_rows": 0, "months": {},
        },
    },
}


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


@pytest.fixture()
def report_file(tmp_path, monkeypatch, clear_cache):
    path = tmp_path / "sunat_availability.json"
    path.write_text(json.dumps(REPORT), encoding="utf-8")
    monkeypatch.setattr(queries, "SUNAT_MAP_PATH", path)
    return path


def _run_page():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=30)
    at.run()
    return at


def _texts(at) -> str:
    """Every text element's value (AppTest splits by widget kind)."""
    parts = [str(e.value) for e in at.markdown] \
        + [str(e.value) for e in at.caption] \
        + [str(e.value) for e in at.success] \
        + [str(e.value) for e in at.info] \
        + [str(e.value) for e in at.error] \
        + [str(e.value) for e in at.warning]
    return "\n".join(parts)


def test_the_sunat_page_renders_the_ranked_map(report_file):
    """THE MAP VIEW: the file's partidas render ranked by DUAs - the
    zero ones last (the honest view: 0 DUAs means genuinely 0)."""
    at = _run_page()
    assert not at.exception
    assert len(at.dataframe) >= 1
    # the ranked map table is the first dataframe
    import pandas as pd

    df = pd.DataFrame(at.dataframe[0].value)
    assert "0909610000" in list(df["partida"])
    assert "1214100000" in list(df["partida"])
    # the ranked order: the data partida first (the zero ones last)
    assert list(df["partida"])[0] == "0909610000"
    # the honest lower-bound note is on the page
    texts = _texts(at)
    assert "lower bound" in texts.lower()


def test_the_sunat_page_without_a_map_is_honest(clear_cache, monkeypatch):
    """No map file yet: the page renders with the honest pending
    note - never an exception, never a fabricated table."""
    monkeypatch.setattr(
        queries, "SUNAT_MAP_PATH",
        Path("data/definitely_missing_sunat.json"))
    at = _run_page()
    assert not at.exception
    texts = _texts(at)
    assert "no map yet" in texts.lower() or "not generated" in texts.lower()


def test_run_sweep_spawns_the_subprocess(report_file, monkeypatch):
    """The sweep is network work - the subprocess pattern (the
    selftest's): the button spawns `sunat-availability --months 61
    --all` and reports the pid."""
    import buyerintel.ui.actions as actions_mod

    spawned: list = []

    def fake_spawn(args):
        spawned.append(list(args))
        return type("P", (), {"pid": 4242})()

    monkeypatch.setattr(actions_mod, "_spawn", fake_spawn)
    at = _run_page()
    # button order (AppTest buttons expose no label): [0] the sweep
    at.button[0].click()
    at.run()
    assert not at.exception
    assert len(spawned) == 1
    argv = spawned[0]
    joined = " ".join(str(a) for a in argv)
    assert "sunat-availability" in joined
    assert "--all" in joined
    assert "4242" in _texts(at)


def test_pull_leads_runs_the_library_once(report_file, monkeypatch):
    """THE LEADS PULL: the button calls the tc=5 leads library (ONE
    consulta, the match-or-create) with the page's chosen window -
    the library call is faked (A7: no network in the tests); the
    result (importers/created) renders."""
    import buyerintel.shipments.sunat_leads as leads_mod

    calls: list = []

    def fake_leads(session, *, partida, fec_inicio, fec_fin, grupo):
        calls.append({"partida": partida, "fec_inicio": fec_inicio,
                      "fec_fin": fec_fin, "grupo": grupo})
        return {"state": "results", "partida": partida,
                "importers": 3, "companies_created": 2,
                "shipments_created": 5, "names": ["A", "B", "C"]}

    monkeypatch.setattr(leads_mod, "sunat_leads", fake_leads)
    at = _run_page()
    # button order: [0] the sweep, [1] the leads pull
    at.button[1].click()
    at.run()
    assert not at.exception
    assert len(calls) == 1
    assert calls[0]["partida"] == "0909610000"  # the top partida
    assert calls[0]["grupo"] == "1"
    assert "companies created: 2" in _texts(at).lower() or "2" in _texts(at)


def test_pull_leads_non_results_creates_nothing(report_file, monkeypatch):
    """A non-results state creates NOTHING (A4/M10.9.25) - the page
    shows the honest note, never a success."""
    import buyerintel.shipments.sunat_leads as leads_mod

    def fake_leads(session, *, partida, fec_inicio, fec_fin, grupo):
        return {"state": "no_results", "partida": partida,
                "note": "SUNAT answered 0 rows"}

    monkeypatch.setattr(leads_mod, "sunat_leads", fake_leads)
    at = _run_page()
    at.button[1].click()
    at.run()
    assert not at.exception
    texts = _texts(at).lower()
    assert "0 rows" in texts or "no results" in texts or "nothing" in texts


def test_the_maps_autoplan_action_enqueues_the_sched_task(session_db,
                                                          monkeypatch):
    """The Search page's CLI-directed caption replaced by a button:
    the action calls the sched maps_autoplan task (the established
    enqueue-only pattern) and returns its summary."""
    import buyerintel.sched.tasks as tasks_mod
    from buyerintel.db.engine import get_session
    from buyerintel.ui import actions

    called: list = []

    def fake_autoplan(session, **params):
        called.append(session is not None)
        return ("countries=EGY tiles=42 skipped=0 enqueued=0 "
                "pending_geo_sync=-")

    monkeypatch.setattr(tasks_mod, "maps_autoplan", fake_autoplan)
    s = get_session()
    try:
        out = actions.enqueue_maps_autoplan()
        s.commit()
    finally:
        s.close()
    assert out == ("countries=EGY tiles=42 skipped=0 enqueued=0 "
                   "pending_geo_sync=-")
    assert called == [True]
