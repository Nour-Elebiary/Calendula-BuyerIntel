"""ENRICH_LIGHT / ENRICH_DEEP / PEOPLE / PAID_GATE jobs (04_M9 s6.2 + s6.3,
task M9.4.1).

- run_stages runs the named stage functions for one company and honors
  the stop marker (light below threshold stops before the crawl).
- Each job writes its company_stage row (light/deep/people/paid).
- ENRICH_LIGHT fixes name_guess names from og:site_name, then title,
  and recomputes needs.
- PEOPLE routes to SCORE (+ PAID_GATE for tier 1); tier 3 / no tier
  mark the people stage skipped with detail 'tier 3' and route nowhere.
"""

from __future__ import annotations

import pytest

from buyerintel.db.models import Company, CompanyAlias, CompanyStage
from buyerintel.enrich.engine import EnrichEngine
from buyerintel.pipeline.registry import REGISTRY
from buyerintel.score.personas import sync_personas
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

HOME_PAGE = """
<html><head>
<meta property="og:site_name" content="Herbhandel Kräuter GmbH">
<title>Willkommen - Herbhandel Kräuter GmbH</title></head>
<body>
<h1>Herbhandel Kräuter GmbH</h1>
<p>Importer of organic herbs and spices.</p>
<a href="mailto:info@herbhandel.example">info@herbhandel.example</a>
</body></html>
"""


class FakeSearch:
    """SearchRouter stand-in: records queries, returns no results."""

    def __init__(self):
        self.queries: list[str] = []

    def search(self, query, *, query_type=None, country=None, max_results=5, language=None):
        self.queries.append(query)
        return [], {"engines": []}


def _engine(session, monkeypatch, *, search=None):
    """A controlled engine, injected into the handlers via _make_engine."""
    engine = EnrichEngine(session, llm=None, search=search, config=ENGINE_CFG)

    def fake_fetch(self, url):
        from buyerintel.enrich.fetch import BlockedError, FetchResult

        if url.rstrip("/") in ("https://herbhandel.example", "https://thin-shop.example"):
            return FetchResult(url=url, html=HOME_PAGE, rung=1)
        raise BlockedError(1, "404")

    monkeypatch.setattr(type(engine.crawler.ladder), "fetch", fake_fetch)
    monkeypatch.setattr("buyerintel.enrich.engine.fetch_archive_snapshots", lambda domain, **kw: [])
    monkeypatch.setattr("buyerintel.pipeline.jobs.enrich._make_engine", lambda s: engine)
    return engine


def _item(entity_id: int, job_type: str, payload: dict | None = None):
    from buyerintel.db.models import WorkItem

    return WorkItem(
        job_type=job_type,
        entity_type="company",
        entity_id=entity_id,
        payload=payload or {},
        created_at=utcnow(),
    )


def _stage(session, company_id: int, stage: str) -> CompanyStage:
    return session.query(CompanyStage).filter_by(company_id=company_id, stage=stage).one()


@pytest.fixture(autouse=True)
def personas(session):
    sync_personas(session)
    session.commit()


# ------------------------------------------------------------ ENRICH_LIGHT


def test_enrich_light_runs_light_stages_and_enqueues_score(session, monkeypatch):
    from buyerintel.db.models import ContactPoint

    company = Company(canonical_name="Herbhandel GmbH", domain="herbhandel.example", country="DEU")
    session.add(company)
    session.commit()
    _engine(session, monkeypatch)

    outcome = REGISTRY["ENRICH_LIGHT"](session, _item(company.id, "ENRICH_LIGHT"))
    session.flush()

    stage = _stage(session, company.id, "light")
    assert stage.status == "done"
    assert stage.detail["s1"]["prescore"] >= 3.0  # s1 ran
    assert stage.detail["s2"]["pages"] >= 1  # s2 crawled
    assert outcome.next_jobs[0].job_type == "SCORE"
    assert outcome.next_jobs[0].priority == 70
    # s2 stored the fixture email as a contact point
    assert (
        session.query(ContactPoint)
        .filter_by(
            owner_type="company", owner_id=company.id, kind="email", value="info@herbhandel.example"
        )
        .one_or_none()
        is not None
    )


def test_enrich_light_fixes_a_name_guess_and_sets_needs(session, monkeypatch):
    company = Company(
        canonical_name="Herb Import GmbH",
        domain="herbhandel.example",
        country="DEU",
        attributes={"google": {"name_guess": True}},
    )
    session.add(company)
    session.commit()
    _engine(session, monkeypatch)

    outcome = REGISTRY["ENRICH_LIGHT"](session, _item(company.id, "ENRICH_LIGHT"))
    session.flush()

    # og:site_name corrected the guessed name (s8.5)
    assert company.display_name == "Herbhandel Kräuter GmbH"
    assert outcome.result["name_fix"]["guessed"] == "Herb Import GmbH"
    alias = (
        session.query(CompanyAlias)
        .filter_by(company_id=company.id, alias="Herb Import GmbH")
        .one_or_none()
    )
    assert alias is not None and alias.kind == "trade"
    # needs recomputed after the crawl found the email contact
    assert "contacts" not in (company.needs or [])
    assert "domain" not in (company.needs or [])


def test_enrich_light_below_threshold_stops_before_the_crawl(session, monkeypatch):
    company = Company(canonical_name="Random Shop")
    session.add(company)
    session.commit()
    _engine(session, monkeypatch)

    outcome = REGISTRY["ENRICH_LIGHT"](session, _item(company.id, "ENRICH_LIGHT"))
    session.flush()

    stage = _stage(session, company.id, "light")
    assert stage.status == "done"
    assert stage.detail["s1"]["stop"] is True  # s1 stopped the run
    assert "s2" not in stage.detail  # s2 never ran
    assert outcome.next_jobs[0].job_type == "SCORE"


# ------------------------------------------------------------ ENRICH_DEEP


def test_enrich_deep_runs_deep_stages_with_fake_search(session, monkeypatch):
    fake = FakeSearch()
    company = Company(
        canonical_name="Herbhandel GmbH", domain="herbhandel.example", country="DEU", tier=2
    )
    session.add(company)
    session.commit()
    _engine(session, monkeypatch, search=fake)

    outcome = REGISTRY["ENRICH_DEEP"](session, _item(company.id, "ENRICH_DEEP"))
    session.flush()

    stage = _stage(session, company.id, "deep")
    assert stage.status == "done"
    assert stage.detail["s3"]["queries"] > 0  # the plan was searched
    assert len(fake.queries) > 0
    assert stage.detail["s6"]["skipped"] == "S6 applies to Tier 1"
    assert outcome.next_jobs == []  # score-again signal: M9.4.2


# ------------------------------------------------------------------ PEOPLE


def test_people_job_runs_discovery_and_routes_by_tier(session, monkeypatch):
    fake = FakeSearch()
    t2 = Company(canonical_name="Herbhandel GmbH", tier=2)
    t1 = Company(canonical_name="Kräuter Import AG", tier=1)
    session.add_all([t2, t1])
    session.commit()
    _engine(session, monkeypatch, search=fake)

    outcome = REGISTRY["PEOPLE"](session, _item(t2.id, "PEOPLE", {"deep": False}))
    session.flush()
    assert _stage(session, t2.id, "people").status == "done"
    assert outcome.next_jobs[0].job_type == "SCORE"
    assert outcome.next_jobs[0].priority == 70  # s5.4: SCORE 70

    outcome = REGISTRY["PEOPLE"](session, _item(t1.id, "PEOPLE", {"deep": True}))
    session.flush()
    assert _stage(session, t1.id, "people").status == "done"
    assert [j.job_type for j in outcome.next_jobs] == ["SCORE", "PAID_GATE"]

    # payload keys are exact (s6.2): a missing 'deep' is a dead-lettering error
    with pytest.raises(ValueError):
        REGISTRY["PEOPLE"](session, _item(t1.id, "PEOPLE", {}))


def test_people_job_tier3_or_unscored_skips_with_detail(session, monkeypatch):
    fake = FakeSearch()
    t3 = Company(canonical_name="Tier Three Co", tier=3)
    unscored = Company(canonical_name="No Tier Yet")
    session.add_all([t3, unscored])
    session.commit()
    _engine(session, monkeypatch, search=fake)

    for company in (t3, unscored):
        outcome = REGISTRY["PEOPLE"](session, _item(company.id, "PEOPLE", {"deep": False}))
        session.flush()
        stage = _stage(session, company.id, "people")
        assert stage.status == "skipped"
        assert stage.detail["reason"] == "tier 3"
        assert outcome.next_jobs == []


# --------------------------------------------------------------- PAID_GATE


def test_paid_gate_job_writes_the_paid_stage(session, monkeypatch):
    company = Company(canonical_name="Tier Three Co", tier=3, score=90.0)
    session.add(company)
    session.commit()
    _engine(session, monkeypatch)

    outcome = REGISTRY["PAID_GATE"](session, _item(company.id, "PAID_GATE"))
    session.flush()

    stage = _stage(session, company.id, "paid")
    assert stage.status == "done"
    assert stage.detail["s7"]["fired"] is False
    assert outcome.next_jobs == []


# ------------------------------------------------------------- run_stages


def test_run_stages_runs_individual_stages_and_honors_stop(session, monkeypatch):
    company = Company(canonical_name="Random Shop")
    session.add(company)
    session.commit()
    engine = _engine(session, monkeypatch)

    details = engine.run_stages(company, ["s0", "s1"])
    assert set(details) == {"s0", "s1"}
    assert details["s1"]["stop"] is True

    with pytest.raises(ValueError):
        engine.run_stages(company, ["s9"])
