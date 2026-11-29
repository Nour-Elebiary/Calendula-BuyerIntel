"""The Companies page (04_M9 s10.4 page 5, task M9.6.7 - tests BEFORE
implementation), plus THE B2 REGRESSION TEST (s10.6): the 'recent' and
'stale' last-outreach filters with a seeded outreach event must not
raise the naive-vs-aware TypeError (bug B2).
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import (
    Company,
    CompanyStage,
    ContactPoint,
    OutreachEvent,
    Person,
    SourceRecord,
    WorkItem,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/companies.py"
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
    parts = []
    for el in at.dataframe:
        if el.value is not None:
            parts.append(" ".join(str(v) for v in el.value.to_numpy().ravel()))
            parts.append(" ".join(str(c) for c in el.value.columns))
    return "\n".join(parts)


def _seed_companies():
    """3 companies: fresh contact (aware ts - the B2 crash input), old
    contact, never contacted. Returns (fresh, old, never) ids."""
    s = _db()
    fresh = Company(
        canonical_name="fresh importer gmbh",
        display_name="Fresh Importer GmbH",
        country="DE",
        tier=1,
        richness="rich",
        needs=["people"],
        tags=["organic"],
        score=90,
        first_source="csv:leads.csv",
    )
    old = Company(
        canonical_name="old trading ltd",
        display_name="Old Trading Ltd",
        country="GB",
        tier=2,
        richness="located",
        needs=["domain"],
        score=50,
    )
    never = Company(
        canonical_name="never kontakt llc",
        display_name="Never Kontakt LLC",
        country="DE",
        tier=3,
        richness="name_only",
        needs=["domain"],
    )
    s.add_all([fresh, old, never])
    s.flush()
    s.add(
        OutreachEvent(company_id=fresh.id, channel="email", ts=datetime.now(UTC))
    )  # AWARE - B2's input
    s.add(
        OutreachEvent(
            company_id=old.id,
            channel="email",
            ts=datetime.now(UTC).replace(tzinfo=None) - timedelta(days=40),
        )
    )  # naive 40 d old
    s.add(
        ContactPoint(
            owner_type="company", owner_id=fresh.id, kind="email", value="info@fresh.example"
        )
    )
    s.add(
        ContactPoint(owner_type="company", owner_id=fresh.id, kind="phone", value="+49 30 111222")
    )
    s.add(
        ContactPoint(
            owner_type="company",
            owner_id=fresh.id,
            kind="linkedin",
            value="https://linkedin.com/company/fresh",
        )
    )
    s.add(
        Person(
            company_id=fresh.id,
            full_name="Maria Muster",
            title="Head of Purchasing",
            seniority="senior",
            is_decision_maker=True,
        )
    )
    s.add(
        SourceRecord(company_id=fresh.id, source="csv:leads.csv", raw_hash="ab" * 32, raw_json={})
    )
    s.commit()
    ids = (fresh.id, old.id, never.id)
    s.close()
    return ids


# ---------------------------------------------------------------- the page


def test_smoke(session_db, clear_cache):
    """The page renders: the table, the count line, the filters panel."""
    _seed_companies()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "Companies" in text
    assert "shown" in text  # the count of matching rows
    assert len(at.expander) >= 1  # the collapsible Filters
    cells = _df_texts(at)
    for value in ("Fresh Importer GmbH", "rich", "DE"):
        assert value in cells, value


def test_b2_regression_recent_and_stale_filters(session_db, clear_cache):
    """BUG B2 REGRESSION (s10.6): the 'recent (30d)' and 'stale (>30d)'
    filters with a seeded outreach event (the fresh event's ts is AWARE,
    SQLite returns naive) must select correctly without raising
    TypeError: can't compare offset-naive and offset-aware datetimes."""
    fresh, old, never = _seed_companies()

    rows = queries.companies_table({"outreach": "recent"})["rows"]
    assert [r["id"] for r in rows] == [fresh]

    rows = queries.companies_table({"outreach": "stale"})["rows"]
    assert [r["id"] for r in rows] == [old]

    rows = queries.companies_table({"outreach": "never"})["rows"]
    assert [r["id"] for r in rows] == [never]


def test_b2_regression_through_the_page(session_db, clear_cache):
    """The same regression through the AppTest: set the last-outreach
    filter to 'recent (30d)' - the page must render without the
    TypeError and show only the fresh company."""
    fresh, old, never = _seed_companies()
    at = _run_app()
    outreach = [sb for sb in at.selectbox if any("30d" in str(o) for o in (sb.options or []))][0]
    outreach.set_value("recent (30d)").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "1 companies shown" in text
    cells = _df_texts(at)
    assert "Fresh Importer GmbH" in cells
    assert "Old Trading Ltd" not in cells


def test_contact_and_flag_filters(session_db, clear_cache):
    fresh, old, never = _seed_companies()
    # has_email -> only fresh has contact points
    rows = queries.companies_table({"has_email": True})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    rows = queries.companies_table({"has_phone": True})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    rows = queries.companies_table({"has_linkedin": True})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    # country + tier
    rows = queries.companies_table({"country": "DE"})["rows"]
    assert sorted(r["id"] for r in rows) == sorted([fresh, never])
    rows = queries.companies_table({"tier": 2})["rows"]
    assert [r["id"] for r in rows] == [old]
    # richness + needs
    rows = queries.companies_table({"richness": "rich"})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    rows = queries.companies_table({"needs": ["domain"]})["rows"]
    assert sorted(r["id"] for r in rows) == sorted([old, never])
    # tags
    rows = queries.companies_table({"tags": ["organic"]})["rows"]
    assert [r["id"] for r in rows] == [fresh]


def test_filter_by_source_and_batch(session_db, clear_cache):
    fresh, old, never = _seed_companies()
    rows = queries.companies_table({"source": "csv:leads.csv"})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    # the batch filter goes via the batch's 'csv:<filename>' source (the
    # s9.5 mechanism - source_record has no batch_id column)
    from buyerintel.db.models import ImportBatch

    s = _db()
    batch = ImportBatch(filename="leads.csv", sha256="ab" * 32, status="done")
    s.add(batch)
    s.commit()
    s.close()
    rows = queries.companies_table({"batch_id": batch.id})["rows"]
    assert [r["id"] for r in rows] == [fresh]
    rows = queries.companies_table({"batch_id": batch.id + 99})["rows"]
    assert rows == []


def test_contacts_flags_in_the_table(session_db, clear_cache):
    fresh, old, never = _seed_companies()
    rows = queries.companies_table({})["rows"]
    by_id = {r["id"]: r for r in rows}
    assert "email" in by_id[fresh]["contacts"]
    assert "phone" in by_id[fresh]["contacts"]
    assert "linkedin" in by_id[fresh]["contacts"]
    assert by_id[never]["contacts"] == "-"


# ------------------------------------------------------------ saved views


def test_saved_views_roundtrip(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    filters = {"country": "DE", "has_email": True}
    view_id = actions.save_view("German with email", filters)
    assert view_id is not None
    views = queries.saved_views()
    assert len(views) == 1
    assert views[0]["name"] == "German with email"
    assert views[0]["filters"] == filters


def test_saved_view_applies_from_the_page(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    fresh, old, never = _seed_companies()
    actions.save_view("Germans", {"country": "DE"})
    at = _run_app()
    views = [sb for sb in at.selectbox if any("Germans" in str(o) for o in (sb.options or []))]
    assert views, "no saved-view picker"
    option = [o for o in views[0].options if "Germans" in str(o)][0]
    views[0].set_value(option).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "2 companies shown" in _text(at)


# ---------------------------------------------------------- detail + rerun


def test_detail_tabs_render(session_db, clear_cache):
    fresh, old, never = _seed_companies()
    s = _db()
    s.add(CompanyStage(company_id=fresh, stage="light", status="done"))
    s.add(WorkItem(job_type="ENRICH_LIGHT", entity_type="company", entity_id=fresh, status="done"))
    s.commit()
    s.close()
    at = _run_app()
    opener = [
        sb
        for sb in at.selectbox
        if any("Fresh" in str(o) for o in (sb.options or []))
        and not any("30d" in str(o) or "German" in str(o) for o in (sb.options or []))
    ][0]
    opener.set_value(f"Fresh Importer GmbH (#{fresh})").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    # the tab LABELS are container labels (not text elements) - the tab
    # CONTENT is what asserts each tab rendered
    assert "Fresh Importer GmbH" in text  # Overview
    assert "info@fresh.example" in text  # Contacts
    assert "Maria Muster" in text  # People
    assert "decision maker" in text.lower()
    assert "csv:leads.csv" in text  # Evidence (first source)
    assert "intake door" in text.lower()


def test_pipeline_history_and_rerun(session_db, clear_cache):
    fresh, old, never = _seed_companies()
    s = _db()
    s.add(
        CompanyStage(company_id=fresh, stage="light", status="failed", detail={"error": "timeout"})
    )
    s.add(
        WorkItem(
            job_type="ENRICH_LIGHT",
            entity_type="company",
            entity_id=fresh,
            status="dead",
            error="boom",
        )
    )
    s.commit()
    s.close()
    at = _run_app()
    opener = [
        sb
        for sb in at.selectbox
        if any("Fresh" in str(o) for o in (sb.options or []))
        and not any("30d" in str(o) or "German" in str(o) for o in (sb.options or []))
    ][0]
    opener.set_value(f"Fresh Importer GmbH (#{fresh})").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    text = _text(at)
    assert "ENRICH_LIGHT" in text and "dead" in text.lower()  # the Jobs list
    # 'Re-run' enqueues ENRICH_LIGHT for this company (the LAST button
    # on the page when the detail is open; Save view is the first)
    at.button[-1].set_value(True).run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    s = _db()
    items = s.scalars(
        select(WorkItem).where(
            WorkItem.job_type == "ENRICH_LIGHT",
            WorkItem.entity_id == fresh,
            WorkItem.status == "queued",
        )
    ).all()
    s.close()
    assert len(items) == 1


def test_reenrich_refuses_an_active_job(session_db, clear_cache):
    """A company with an ACTIVE ENRICH_LIGHT (queued) does not get a
    second one (the intake dedupe key company:<id>)."""
    import buyerintel.ui.actions as actions

    fresh, old, never = _seed_companies()
    first = actions.reenrich(fresh)
    assert first is not None
    again = actions.reenrich(fresh)
    assert again is None
