"""ui/app.py + Mission Control (04_M9 s10.2 + s10.4 page 1, task M9.6.3
- tests BEFORE implementation).

app.py becomes the st.navigation entry: page config, the theme CSS, the
new Mission Control page (default) and - until M9.6.10 ports every page -
the previous single-file app as a legacy page, so `buyerintel serve`
keeps serving everything it serves today.

THE ACCEPTANCE: `AppTest` passes on a DB seeded with queued, running and
dead jobs - no exception and the gate cards show the counts.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import (
    Company,
    Source,
    WorkerHeartbeat,
    WorkItem,
)

APP = str(Path(__file__).resolve().parent.parent / "src/buyerintel/ui/app.py")

GATE_NAMES = ("Discover", "Mine", "Intake", "Enrich", "People", "Score and act")


# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _seed_jobs(session, jobs):
    """jobs: (job_type, status, finished_seconds_ago|None)."""
    for job_type, status, age_s in jobs:
        item = WorkItem(job_type=job_type, status=status, priority=50)
        if age_s is not None:
            item.finished_at = datetime.now(UTC) - timedelta(seconds=age_s)
        session.add(item)
    session.commit()


def _page_text(at) -> str:
    """All rendered text: markdown, captions and text elements (the page
    uses captions for the needs-attention lines)."""
    parts = [m.value for m in at.markdown]
    parts += [c.value for c in at.caption]
    parts += [t.value for t in at.text]
    return "\n".join(parts)


def _run_app():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    return at


# ---------------------------------------------------------- THE ACCEPTANCE


def test_apptest_passes_on_a_seeded_queue(session_db, clear_cache):
    """THE ACCEPTANCE: AppTest on a DB seeded with queued, running and
    dead jobs - no exception, and the six gate cards render."""
    _seed_jobs(
        _db(),
        [
            ("SOURCE_PROBE", "queued", None),
            ("MINE_SOURCE", "running", None),
            ("ENRICH_LIGHT", "dead", 7200),
            ("SCORE", "done", 600),
        ],
    )
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    markdown = "\n".join(m.value for m in at.markdown)
    for name in GATE_NAMES:
        assert name in markdown, name
    for label in ("queued", "running", "failed"):  # the small counts
        assert label in markdown, label


def test_gate_cards_show_danger_for_dead_jobs(session_db, clear_cache):
    """s10.4: a gate card with dead jobs is `danger` - with a TEXT label
    (color is never the only signal)."""
    _seed_jobs(_db(), [("ENRICH_LIGHT", "dead", 3600)])
    at = _run_app()
    assert len(at.exception) == 0
    markdown = "\n".join(m.value for m in at.markdown)
    assert "DEAD JOBS" in markdown


def test_sidebar_shows_the_worker_status(session_db, clear_cache):
    """s10.2: worker status in the sidebar (running/stopped + heartbeat)."""
    s = _db()
    s.add(
        WorkerHeartbeat(
            worker_id="worker-1",
            pid=4321,
            started_at=datetime.now(UTC) - timedelta(hours=1),
            last_beat_at=datetime.now(UTC) - timedelta(seconds=5),
            current_job="ENRICH_LIGHT",
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    sidebar = str(at.sidebar) + "\n".join(c.value for c in at.sidebar.caption)
    assert "worker-1" in sidebar


def test_recent_jobs_fragment_renders(session_db, clear_cache):
    _seed_jobs(
        _db(),
        [
            ("MINE_SOURCE", "done", 600),
            ("SCORE", "failed", 60),
        ],
    )
    at = _run_app()
    assert len(at.exception) == 0
    markdown = "\n".join(m.value for m in at.markdown)
    assert "MINE_SOURCE" in markdown and "SCORE" in markdown


def test_funnel_shows_richness_and_tier_counts(session_db, clear_cache):
    s = _db()
    s.add(Company(canonical_name="A", display_name="A", tier=1, richness=3))
    s.add(Company(canonical_name="B", display_name="B", tier=2, richness=1))
    s.commit()
    s.close()
    at = _run_app()
    assert len(at.exception) == 0
    markdown = "\n".join(m.value for m in at.markdown)
    assert "Funnel" in markdown and "T1" in markdown


def test_needs_attention_lists_dead_jobs_and_failing_sources(session_db, clear_cache):
    s = _db()
    s.add(Source(url="https://example.com/list", kind="directory", status="failing"))
    s.commit()
    s.close()
    _seed_jobs(_db(), [("ENRICH_LIGHT", "dead", 7200)])
    at = _run_app()
    assert len(at.exception) == 0
    text = _page_text(at)
    assert "Needs attention" in text
    assert "dead" in text.lower() and "failing" in text.lower()


def test_today_shows_outreach_suggestions(session_db, clear_cache):
    at = _run_app()
    assert len(at.exception) == 0
    markdown = "\n".join(m.value for m in at.markdown)
    assert "Today" in markdown


def test_legacy_pages_are_removed(session_db, clear_cache):
    """M9.6.10: the old single-file pages are gone - legacy.py does not
    exist, app.py references it nowhere, and the app (the serve path)
    starts without a legacy navigation group."""
    from pathlib import Path

    app = Path(__file__).resolve().parent.parent / "src/buyerintel/ui/app.py"
    legacy = app.parent / "legacy.py"
    assert not legacy.exists(), "legacy.py still exists"
    assert "legacy" not in app.read_text(encoding="utf-8").lower()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]


def test_every_navigation_page_file_exists(session_db, clear_cache):
    """Every st.Page entry points at a file on disk (a missing file
    would only surface at click time)."""
    from pathlib import Path

    app_path = Path(__file__).resolve().parent.parent / "src/buyerintel/ui/app.py"
    app_src = app_path.read_text(encoding="utf-8")
    for page in (
        "mission_control.py",
        "sources.py",
        "search.py",
        "companies.py",
        "people.py",
        "outreach.py",
        "market.py",
        "system.py",
    ):
        assert (app_path.parent / "pages" / page).exists(), page
        assert page in app_src, page
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]


# ------------------------------------------------------- worker actions


def test_start_worker_records_the_pid(session_db, clear_cache, monkeypatch):
    import buyerintel.ui.actions as actions

    class _FakeProc:
        pid = 4321

    monkeypatch.setattr(actions, "_spawn", lambda args: _FakeProc())
    pid = actions.start_worker()
    assert pid == 4321
    s = _db()
    rows = s.scalars(select(WorkerHeartbeat)).all()
    s.close()
    assert len(rows) == 1 and rows[0].pid == 4321
    assert rows[0].worker_id.startswith("ui-")


def test_stop_worker_kills_and_clears_the_heartbeat(session_db, clear_cache, monkeypatch):
    import buyerintel.ui.actions as actions

    s = _db()
    s.add(
        WorkerHeartbeat(
            worker_id="ui-4321",
            pid=4321,
            started_at=datetime.now(UTC) - timedelta(hours=1),
            last_beat_at=datetime.now(UTC),
            current_job=None,
        )
    )
    s.commit()
    s.close()

    killed = []
    monkeypatch.setattr(actions, "_kill_pid", lambda pid: killed.append(pid))
    assert actions.stop_worker("ui-4321") is True
    assert killed == [4321]
    s = _db()
    rows = s.scalars(select(WorkerHeartbeat)).all()
    s.close()
    assert rows == []


def test_stop_worker_unknown_id_is_false(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    assert actions.stop_worker("no-such-worker") is False


# ---------------------------------------------------------- queries


def test_gate_counts_aggregate_the_gate_map(session_db, clear_cache):
    _seed_jobs(
        _db(),
        [
            ("SOURCE_PROBE", "queued", None),
            ("SOURCE_PROBE", "running", None),
            ("MINE_SOURCE", "done", 3600),  # inside 24 h
            ("MINE_SOURCE", "done", 48 * 3600),  # OUTSIDE 24 h - not counted
            ("ENRICH_LIGHT", "dead", 7200),
        ],
    )
    counts = queries.gate_counts()
    assert counts["Mine"]["queued"] == 1  # SOURCE_PROBE belongs to Mine
    assert counts["Mine"]["running"] == 1
    assert counts["Mine"]["done"] == 1  # only the last-24h one
    assert counts["Enrich"]["dead"] == 1
    assert counts["Discover"]["queued"] == 0


def test_needs_attention_reports_the_five_lines(session_db, clear_cache):

    s = _db()
    s.add(Source(url="https://example.com/a", kind="directory", status="failing"))
    s.commit()
    s.close()
    _seed_jobs(_db(), [("SCORE", "dead", 60)])
    report = queries.needs_attention()
    assert report["dead_jobs"] >= 1
    assert len(report["failing_sources"]) == 1
    assert report["stale_worker"] is False  # no heartbeat rows at all
    assert isinstance(report["blocked_engines"], list)


def test_stale_worker_detected(session_db, clear_cache):
    s = _db()
    s.add(
        WorkerHeartbeat(
            worker_id="old",
            pid=1,
            started_at=datetime.now(UTC) - timedelta(hours=2),
            last_beat_at=datetime.now(UTC) - timedelta(minutes=10),
            current_job=None,
        )
    )
    s.commit()
    s.close()
    assert queries.needs_attention()["stale_worker"] is True
