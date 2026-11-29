"""The People page (04_M9 s10.4 page 6, task M9.6.8 - tests BEFORE
implementation): a table of people with company, title, seniority, the
decision-maker flag and the channels available; filters; a reference
to the company.
"""

from __future__ import annotations

import sys

import pytest

import buyerintel.ui.queries as queries
from buyerintel.db.models import Company, ContactPoint, Person

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/people.py"
)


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


def _seed_people():
    """One DM with channels at Fresh GmbH, one junior with none at Old Ltd."""
    s = _db()
    fresh = Company(
        canonical_name="fresh importer gmbh", display_name="Fresh Importer GmbH", country="DE"
    )
    old = Company(canonical_name="old trading ltd", display_name="Old Trading Ltd", country="GB")
    s.add_all([fresh, old])
    s.flush()
    dm = Person(
        company_id=fresh.id,
        full_name="Maria Muster",
        title="Head of Purchasing",
        seniority="senior",
        is_decision_maker=True,
    )
    jr = Person(
        company_id=old.id,
        full_name="Jonas Klein",
        title="Analyst",
        seniority="junior",
        is_decision_maker=False,
    )
    s.add_all([dm, jr])
    s.flush()
    s.add(
        ContactPoint(owner_type="person", owner_id=dm.id, kind="email", value="maria@fresh.example")
    )
    s.add(
        ContactPoint(
            owner_type="person",
            owner_id=dm.id,
            kind="linkedin",
            value="https://linkedin.com/in/maria",
        )
    )
    s.commit()
    s.close()
    return {"fresh": fresh.id, "old": old.id, "dm": dm.id, "jr": jr.id}


def test_smoke(session_db, clear_cache):
    _seed_people()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "People" in _text(at)
    cells = _df_texts(at)
    assert "Maria Muster" in cells
    assert "Head of Purchasing" in cells
    assert "senior" in cells
    assert "decision_maker" in cells.lower()  # the DM flag column


def test_people_table_rows_and_channels(session_db, clear_cache):
    ids = _seed_people()
    rows = queries.people_table()["rows"]
    assert len(rows) == 2
    by_name = {r["name"]: r for r in rows}
    assert by_name["Maria Muster"]["company_id"] == ids["fresh"]
    assert "Fresh Importer GmbH" in by_name["Maria Muster"]["company"]
    assert by_name["Maria Muster"]["decision_maker"] is True
    assert "email" in by_name["Maria Muster"]["channels"]
    assert "linkedin" in by_name["Maria Muster"]["channels"]
    assert by_name["Jonas Klein"]["channels"] == "-"


def test_people_filters(session_db, clear_cache):
    ids = _seed_people()
    rows = queries.people_table({"seniority": "senior"})["rows"]
    assert [r["name"] for r in rows] == ["Maria Muster"]
    rows = queries.people_table({"decision_maker_only": True})["rows"]
    assert [r["name"] for r in rows] == ["Maria Muster"]
    rows = queries.people_table({"company_id": ids["old"]})["rows"]
    assert [r["name"] for r in rows] == ["Jonas Klein"]


def test_dm_only_filter_through_the_page(session_db, clear_cache):
    _seed_people()
    at = _run_app()
    at.checkbox[0].set_value(True).run()  # 'Decision makers only'
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "Maria Muster" in cells
    assert "Jonas Klein" not in cells


def test_seniority_filter_through_the_page(session_db, clear_cache):
    _seed_people()
    at = _run_app()
    sb = [sb for sb in at.selectbox if "Seniority" in str(sb.label)][0]
    sb.set_value("junior").run()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "Jonas Klein" in cells
    assert "Maria Muster" not in cells
