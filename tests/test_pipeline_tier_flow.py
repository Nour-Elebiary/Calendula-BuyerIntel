"""The tier flow through the pipeline (04_M9 s6.3 + s6.2, task M9.4.2).

The s6.3 acceptance: a company with no tier goes light, then score
assigns Tier 1, then a PEOPLE job is created and runs with a fake search
router; re-scored to Tier 3, no further jobs appear.
"""

from __future__ import annotations

import pytest
from sqlalchemy import select

import buyerintel.pipeline.jobs  # noqa: F401 - register handlers
import buyerintel.pipeline.jobs.enrich as enrich_mod
from buyerintel.catalog import seed_products
from buyerintel.db.models import Company, CompanyStage, WorkItem
from buyerintel.enrich.engine import EnrichEngine
from buyerintel.intake.core import IntakeRow, intake_rows
from buyerintel.pipeline.queue import enqueue
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.pipeline.worker import run_worker
from buyerintel.score.personas import sync_personas
from buyerintel.score.rules import load_context
from buyerintel.timeutil import utcnow

ENGINE_CFG = {
    "stages": {"prescore_threshold": 3.0},
    "crawl": {"discover_paths": [""], "max_pages": 6},
    "tags": {"organic": ["organic"], "halal": ["halal"], "iso": ["iso 9001"]},
    "ladder": {
        "rung2_scrapling_stealth": False,
        "rung3_scrapling_dynamic": False,
        "rung4_botasaurus": False,
        "rung5_flaresolverr": False,
        "rung6_captcha": False,
    },
    "social": {"platforms": {}, "max_results_per_platform": 3},
    "jobs": {"role_keywords": ["purchasing"], "max_results": 5},
    "people": {},
}

# a linkedin contact keeps the liveness rule (checkpoint-era signal) happy
HOME_PAGE = """
<html><head><title>Herbhandel GmbH - Kräuter und Gewürze</title></head>
<body>
<h1>Herbhandel GmbH</h1>
<p>Leading importer of organic herbs and spices.</p>
<a href="mailto:info@herbhandel.example">info@herbhandel.example</a>
<a href="https://www.linkedin.com/company/herbhandel-gmbh">LinkedIn</a>
</body></html>
"""

TIER1_THRESHOLDS = {
    "tier1": {"min_total": 0, "min_product_fit": 0},
    "tier2": {"min_total": 45, "max_total": 69},
    "tier3": {"max_total": 44},
}
TIER3_THRESHOLDS = {
    "tier1": {"min_total": 999, "min_product_fit": 999},
    "tier2": {"min_total": 999},
}


class FakeSearch:
    def __init__(self):
        self.queries: list[str] = []

    def search(self, query, *, query_type=None, country=None, max_results=5, language=None):
        self.queries.append(query)
        return [], {"engines": []}


def _wire_engine(session, monkeypatch, *, search=None):
    """Route every handler's engine onto ITS OWN session (the worker uses
    a different connection than the test fixture - one engine per call),
    with the ladder fetch and archive faked."""

    def fake_fetch(self, url):
        from buyerintel.enrich.fetch import BlockedError, FetchResult

        if url.rstrip("/") == "https://herbhandel.example":
            return FetchResult(url=url, html=HOME_PAGE, rung=1)
        raise BlockedError(1, "404")

    from buyerintel.enrich.fetch import FetchLadder

    monkeypatch.setattr(FetchLadder, "fetch", fake_fetch)
    monkeypatch.setattr("buyerintel.enrich.engine.fetch_archive_snapshots", lambda domain, **kw: [])
    monkeypatch.setattr(
        enrich_mod,
        "_make_engine",
        lambda s: EnrichEngine(s, llm=None, search=search, config=ENGINE_CFG),
    )


def _ctx_with(thresholds):
    ctx = load_context()
    ctx.thresholds = thresholds
    return ctx


@pytest.fixture(autouse=True)
def ontology_and_personas(session):
    seed_products(session)
    sync_personas(session)
    session.commit()


# ------------------------------------------------- the s6.3 acceptance flow


def test_no_tier_company_light_score_tier1_people_then_tier3_stops(
    session, session_factory, monkeypatch
):
    fake = FakeSearch()
    _wire_engine(session, monkeypatch, search=fake)
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER1_THRESHOLDS))

    # intake (door A) creates the company + five pending company_stage
    # rows and enqueues ENRICH_LIGHT for the site_only class
    result = intake_rows(
        session,
        [
            IntakeRow(
                name="Herbhandel Gewürze Import GmbH",
                website="https://herbhandel.example",
                country="DEU",
            )
        ],
        source="test",
        door="A",
    )
    session.commit()
    company_id = result.created[0]
    # persona-rich signals so the rule chain reaches the scoring rule
    comp = session.get(Company, company_id)
    comp.tags = ["spice importer", "bulk", "hibiscus", "organic herbs"]
    session.commit()

    run_worker(session_factory, worker_id="w-tier", once=True)

    s = session_factory()
    company = s.get(Company, company_id)
    stages = {
        st.stage: st.status for st in s.query(CompanyStage).filter_by(company_id=company_id).all()
    }
    # the full chain ran: light -> score(tier 1) -> deep + people(deep)
    # -> score again + paid gate; nothing left in the queue
    assert company.tier == 1
    assert stages == {
        "light": "done",
        "score": "done",
        "deep": "done",
        "people": "done",
        "paid": "done",
    }
    active = s.scalars(select(WorkItem).where(WorkItem.status.in_(["queued", "running"]))).all()
    assert active == []
    s.close()

    # re-score to Tier 3: the same company, harsh thresholds
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER3_THRESHOLDS))
    enqueue(
        session,
        "SCORE",
        entity_type="company",
        entity_id=company_id,
        payload={"reason": "rescore"},
        dedupe_key=f"company:{company_id}",
    )
    session.commit()
    run_worker(session_factory, worker_id="w-tier", once=True)

    s = session_factory()
    company = s.get(Company, company_id)
    assert company.tier == 3
    active = s.scalars(select(WorkItem).where(WorkItem.status.in_(["queued", "running"]))).all()
    assert active == []  # no further jobs appear
    # deep/people/paid stay done - demotion unlocks nothing new
    stages = {
        st.stage: st.status for st in s.query(CompanyStage).filter_by(company_id=company_id).all()
    }
    assert stages == {
        "light": "done",
        "score": "done",
        "deep": "done",
        "people": "done",
        "paid": "done",
    }
    s.close()


# ----------------------------------------------------- SCORE routing rules


def test_score_job_enqueues_deep_and_people_per_tier(session, monkeypatch):
    t1 = Company(canonical_name="Tier One Co", tier=1)
    t2 = Company(canonical_name="Tier Two Co", tier=2)
    t3 = Company(canonical_name="Tier Three Co", tier=3)
    session.add_all([t1, t2, t3])
    session.flush()  # ids before the stage rows
    for c in (t1, t2, t3):
        for stage in ("light", "score", "deep", "people", "paid"):
            session.add(CompanyStage(company_id=c.id, stage=stage, status="pending"))
    session.commit()
    _wire_engine(session, monkeypatch)
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER1_THRESHOLDS))

    out1 = REGISTRY["SCORE"](session, _item(t1.id))
    assert [j.job_type for j in out1.next_jobs] == ["ENRICH_DEEP", "PEOPLE"]
    deep, people = out1.next_jobs
    assert deep.priority == 60  # 40 + 20 (tier 1)
    assert people.priority == 65  # 45 + 20 (tier 1)
    assert people.payload == {"deep": True}  # deep is true for tier 1

    out2 = REGISTRY["SCORE"](session, _item(t2.id))
    assert [j.job_type for j in out2.next_jobs] == ["ENRICH_DEEP", "PEOPLE"]
    assert out2.next_jobs[0].priority == 40
    assert out2.next_jobs[1].payload == {"deep": False}

    out3 = REGISTRY["SCORE"](session, _item(t3.id))
    assert [j.job_type for j in out3.next_jobs] == ["ENRICH_DEEP"]


def test_score_job_promotion_requeues_skipped_people(session, monkeypatch):
    company = Company(canonical_name="Promoted Co", tier=2)
    session.add(company)
    session.flush()
    for stage, status in (
        ("light", "done"),
        ("score", "done"),
        ("deep", "done"),
        ("people", "skipped"),
        ("paid", "done"),
    ):
        session.add(
            CompanyStage(
                company_id=company.id,
                stage=stage,
                status=status,
                detail={"reason": "tier 3"} if stage == "people" else None,
            )
        )
    session.commit()
    _wire_engine(session, monkeypatch)
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER1_THRESHOLDS))

    outcome = REGISTRY["SCORE"](session, _item(company.id))
    # promoted tier 3 -> 2: the skipped people stage re-enters the queue
    assert [j.job_type for j in outcome.next_jobs] == ["PEOPLE"]
    assert outcome.next_jobs[0].payload == {"deep": False}


def test_score_job_does_not_requeue_done_stages(session, monkeypatch):
    company = Company(canonical_name="Settled Co", tier=2)
    session.add(company)
    session.flush()
    for stage in ("light", "score", "deep", "people", "paid"):
        session.add(CompanyStage(company_id=company.id, stage=stage, status="done"))
    session.commit()
    _wire_engine(session, monkeypatch)
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER1_THRESHOLDS))

    outcome = REGISTRY["SCORE"](session, _item(company.id))
    assert outcome.next_jobs == []


def test_score_job_marks_the_score_stage(session, monkeypatch):
    from buyerintel.db.models import ContactPoint

    company = Company(
        canonical_name="Herbhandel Gewürze Import GmbH",
        domain="herbhandel.example",
        tier=2,
        tags=["spice importer", "bulk", "hibiscus"],
    )
    session.add(company)
    session.flush()
    # a social contact so the liveness rule (checkpoint-era signal) passes
    session.add(
        ContactPoint(
            owner_type="company",
            owner_id=company.id,
            kind="linkedin",
            confidence=0.6,
            value="https://www.linkedin.com/company/herbhandel",
        )
    )
    session.commit()
    _wire_engine(session, monkeypatch)
    monkeypatch.setattr(enrich_mod, "_load_context", lambda s: _ctx_with(TIER1_THRESHOLDS))

    outcome = REGISTRY["SCORE"](session, _item(company.id, payload={"reason": "light"}))
    session.flush()

    stage = session.query(CompanyStage).filter_by(company_id=company.id, stage="score").one()
    assert stage.status == "done"
    assert stage.detail["tier"] == 1
    assert stage.detail["reason_requested"] == "light"
    assert outcome.result["ok"] is True
    assert company.score is not None


def _item(entity_id: int, job_type: str = "SCORE", payload: dict | None = None):
    from buyerintel.db.models import WorkItem

    return WorkItem(
        job_type=job_type,
        entity_type="company",
        entity_id=entity_id,
        payload=payload or {},
        created_at=utcnow(),
    )
