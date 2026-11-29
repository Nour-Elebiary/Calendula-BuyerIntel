"""The Outreach page (04_M9 s10.4 page 7, task M9.6.8 - tests BEFORE
implementation): the existing log, samples and quotes - with outcome
and channel as dropdowns, sample status edited with st.data_editor on
the samples table, and forms opened prefilled via the 'company' query
parameter (the Mission Control / Companies link).
"""

from __future__ import annotations

import sys

import pytest
from sqlalchemy import select

import buyerintel.ui.queries as queries
from buyerintel.db.models import Company, OutreachEvent, Quote, Sample

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PAGE = str(
    __import__("pathlib").Path(__file__).resolve().parent.parent
    / "src/buyerintel/ui/pages/outreach.py"
)


@pytest.fixture()
def clear_cache():
    queries.clear_all()
    yield
    queries.clear_all()


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _run_app(**params):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(PAGE, default_timeout=120)
    for k, v in params.items():
        at.query_params[k] = v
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


def _seed_company(name="fresh importer gmbh", tier=1):
    s = _db()
    c = Company(canonical_name=name, display_name="Fresh Importer GmbH", country="DE", tier=tier)
    s.add(c)
    s.commit()
    cid = c.id
    s.close()
    return cid


# ---------------------------------------------------------------- the page


def test_smoke(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    _seed_company()
    actions.offer_sample(_seed_company("second gmbh", tier=2))
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    assert "Outreach" in _text(at)
    # outcome and channel are DROPDOWNS (the s10.4 page 7 change)
    labels = [str(sb.label) for sb in at.selectbox]
    assert any("Channel" in lab for lab in labels)
    assert any("Outcome" in lab for lab in labels)
    # the samples status table is a data_editor (not a typed id)
    assert len(at.data_editor) == 1
    # the next-actions log and the quotes table render
    cells = _df_texts(at)
    assert "Fresh Importer GmbH" in cells


def test_outcome_dropdown_has_the_known_values(session_db, clear_cache):
    _seed_company()
    at = _run_app()
    outcome = [sb for sb in at.selectbox if "Outcome" in str(sb.label)][0]
    for value in ("sent", "replied", "no_reply", "bounced"):
        assert value in list(outcome.options), value


def test_channel_dropdown_has_the_legacy_values(session_db, clear_cache):
    _seed_company()
    at = _run_app()
    channel = [sb for sb in at.selectbox if "Channel" in str(sb.label)][0]
    for value in ("email", "phone", "linkedin", "b2b_marketplace"):
        assert value in list(channel.options), value


def test_form_opens_prefilled_from_the_query_param(session_db, clear_cache):
    """'every form can be opened prefilled from Mission Control or
    Companies' - via the 'company' query parameter."""
    cid = _seed_company()
    at = _run_app(company=str(cid))
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    company = [sb for sb in at.selectbox if "Company" in str(sb.label)][0]
    assert "Fresh Importer GmbH" in str(company.value)


# ------------------------------------------------------------------ actions


def test_log_outreach_action(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    cid = _seed_company()
    actions.log_outreach(
        cid, channel="email", direction="out", outcome="replied", subject="hello", notes="note"
    )
    s = _db()
    ev = s.scalars(select(OutreachEvent).where(OutreachEvent.company_id == cid)).all()
    s.close()
    assert len(ev) == 1
    assert ev[0].channel == "email" and ev[0].outcome == "replied"
    assert ev[0].direction == "out" and ev[0].subject == "hello"


def test_log_quote_and_offer_sample_actions(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    cid = _seed_company()
    actions.log_quote(cid, price=12.5, currency="USD", incoterm="FOB", qty=500)
    actions.offer_sample(cid)
    s = _db()
    q = s.scalars(select(Quote).where(Quote.company_id == cid)).all()
    sm = s.scalars(select(Sample).where(Sample.company_id == cid)).all()
    s.close()
    assert len(q) == 1 and q[0].price == 12.5 and q[0].incoterm == "FOB"
    assert len(sm) == 1 and sm[0].status == "offered"


def test_set_sample_status_action(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    cid = _seed_company()
    actions.offer_sample(cid)
    s = _db()
    sample_id = s.scalars(select(Sample.id)).first()
    s.close()
    assert actions.set_sample_status(sample_id, "shipped") is True
    s = _db()
    status = s.scalar(select(Sample.status).where(Sample.id == sample_id))
    s.close()
    assert status == "shipped"
    # an unknown id or status returns False (no exception)
    assert actions.set_sample_status(999999, "shipped") is False
    assert actions.set_sample_status(sample_id, "not-a-status") is False


def test_samples_editor_shows_the_rows(session_db, clear_cache):
    import buyerintel.ui.actions as actions

    cid = _seed_company()
    actions.offer_sample(cid)
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    ed = at.data_editor[0]
    cols = list(ed.value.columns) if ed.value is not None else []
    assert "status" in cols and "company" in cols


def test_next_actions_table(session_db, clear_cache):
    _seed_company()
    at = _run_app()
    assert len(at.exception) == 0, [str(e.value) for e in at.exception]
    cells = _df_texts(at)
    assert "fresh importer gmbh" in cells.lower()
