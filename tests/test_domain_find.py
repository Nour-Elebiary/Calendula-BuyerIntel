"""DOMAIN_FIND (04_M9 s5.5, task M9.4.3).

- accept >= 0.75 (the verification fetch pushes a 0.7-ish candidate over)
- between 0.55 and 0.75: one LLM call decides; on accept the domain is
  set, otherwise the candidate is stored as a website contact point and
  `domain_unverified` is added to needs
- below 0.55: never an LLM call
- an LLM error degrades to the unverified path
- a directory / marketplace host is never accepted
- an existing domain is never overwritten
- the DOMAIN_FIND job routes ENRICH_LIGHT on accept, nothing otherwise
"""

from __future__ import annotations

from dataclasses import dataclass

import pytest
from sqlalchemy import select

import buyerintel.pipeline.jobs  # noqa: F401 - register handlers
import buyerintel.pipeline.jobs.door_a as door_a
from buyerintel.db.models import Company, ContactPoint, WorkItem
from buyerintel.intake.domain_find import DomainResult, find_domain
from buyerintel.timeutil import utcnow


@dataclass
class FakeResult:
    engine: str
    title: str
    url: str
    snippet: str


class FakeSearch:
    """Returns canned results per query substring; records the queries."""

    def __init__(self, results):
        self.results = results  # list[FakeResult] per query
        self.queries: list[str] = []

    def search(self, query, *, query_type="general", country=None, max_results=10):
        self.queries.append(query)
        return list(self.results), None


class FakeLLM:
    """complete_json stand-in; a raising LLM simulates an LLM error."""

    def __init__(self, answer=None, error=False):
        self.answer = answer or {"same_company": True, "confidence": 0.9, "reason": "same"}
        self.error = error
        self.prompts: list[str] = []

    def complete_json(
        self,
        prompt,
        *,
        schema,
        task="bulk_extraction",
        data_class="public",
        system=None,
        max_tokens=2048,
    ):
        self.prompts.append(prompt)
        if self.error:
            raise RuntimeError("llm down")
        return dict(self.answer)


GOOD = FakeResult(
    engine="ddg",
    title="Acme Natur GmbH - Herbal extracts",
    url="https://www.acme-natur.example/",
    snippet="Acme Natur GmbH in Berlin supplies herbal extracts to wholesalers",
)
WEAK = FakeResult(
    engine="ddg",
    title="Willkommen bei Acme Natur",
    url="https://acme-natur.example/ueber-uns",
    snippet="Acme Natur - herbal trading company",
)
NOISE = FakeResult(
    engine="ddg",
    title="Berlin Food Wholesale Ltd",
    url="https://berlin-food.example/shop",
    snippet="wholesale food distributor in Germany",
)
DIRECTORY = FakeResult(
    engine="ddg",
    title="Acme Natur GmbH - Europages",
    url="https://www.europages.com/acme-natur.html",
    snippet="Acme Natur GmbH - suppliers directory, Berlin, Germany",
)

GOOD_PAGE = """
<html><head><title>Acme Natur GmbH - Herbal extracts</title></head>
<body><h1>Acme Natur GmbH</h1>
<p>Herbal extracts and spices, Berlin. Phone +49 30 123456.</p>
</body></html>
"""


def _company(session, **kw):
    kw.setdefault("canonical_name", "Acme Natur GmbH")
    company = Company(country="Germany", **kw)
    session.add(company)
    session.commit()
    return company


def _fetch_pages(monkeypatch, pages: dict[str, str]):
    from buyerintel.enrich.fetch import BlockedError, FetchLadder, FetchResult

    def fake_fetch(self, url):
        if url in pages:
            return FetchResult(url=url, html=pages[url], rung=1)
        raise BlockedError(1, "404")

    monkeypatch.setattr(FetchLadder, "fetch", fake_fetch)


def test_accept_when_verification_pushes_over_the_threshold(session, monkeypatch):
    company = _company(session, city="Berlin")
    _fetch_pages(monkeypatch, {"https://acme-natur.example": GOOD_PAGE})
    search = FakeSearch([GOOD, NOISE])
    llm = FakeLLM()

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert isinstance(result, DomainResult)
    assert result.accepted is True
    assert result.domain == "acme-natur.example"
    assert result.score >= 0.75
    assert company.domain == "acme-natur.example"  # set (was empty)
    assert company.website_url == "https://acme-natur.example"
    assert "domain" not in (company.needs or [])
    assert llm.prompts == []  # never needed


def test_llm_tiebreak_accepts_between_review_and_accept(session, monkeypatch):
    company = _company(session)
    # rank 3, no city in the snippet, no verification match: ~0.6-0.7
    _fetch_pages(
        monkeypatch, {"https://acme-natur.example": "<html><title>Something else</title></html>"}
    )
    search = FakeSearch([WEAK])
    llm = FakeLLM({"same_company": True, "confidence": 0.9, "reason": "match"})

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is True
    assert result.method == "llm"
    assert len(llm.prompts) == 1  # asked ONCE
    assert company.domain == "acme-natur.example"


def test_llm_rejection_stores_website_contact_and_need(session, monkeypatch):
    company = _company(session)
    _fetch_pages(
        monkeypatch, {"https://acme-natur.example": "<html><title>Something else</title></html>"}
    )
    search = FakeSearch([WEAK])
    llm = FakeLLM({"same_company": False, "confidence": 0.9, "reason": "differs"})

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is False
    assert company.domain is None
    contact = session.scalar(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company",
            ContactPoint.kind == "website",
            ContactPoint.owner_id == company.id,
        )
    )
    assert contact is not None
    assert contact.value == "https://acme-natur.example/ueber-uns"
    assert contact.confidence == pytest.approx(result.score, abs=1e-6)
    assert "domain_unverified" in (company.needs or [])


def test_below_review_never_calls_the_llm(session, monkeypatch):
    company = _company(session)
    _fetch_pages(monkeypatch, {})
    search = FakeSearch([NOISE])
    llm = FakeLLM()

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is False
    assert result.method == "below_review"
    assert llm.prompts == []  # not asked
    assert "domain_unverified" in (company.needs or [])
    contact = session.scalar(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company",
            ContactPoint.kind == "website",
            ContactPoint.owner_id == company.id,
        )
    )
    assert contact is not None and contact.value == NOISE.url


def test_llm_error_degrades_to_the_unverified_path(session, monkeypatch):
    company = _company(session)
    _fetch_pages(
        monkeypatch, {"https://acme-natur.example": "<html><title>Something else</title></html>"}
    )
    search = FakeSearch([WEAK])
    llm = FakeLLM(error=True)

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is False
    assert company.domain is None
    assert "domain_unverified" in (company.needs or [])


def test_directory_host_is_never_accepted(session, monkeypatch):
    company = _company(session)
    _fetch_pages(monkeypatch, {})
    search = FakeSearch([DIRECTORY])
    llm = FakeLLM()

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is False
    assert company.domain is None  # never a directory
    assert "domain_unverified" in (company.needs or [])


def test_existing_domain_is_never_overwritten(session, monkeypatch):
    company = _company(session, domain="keep.example")
    search = FakeSearch([GOOD])
    llm = FakeLLM()

    result = find_domain(session, company, search=search, llm=llm)
    session.commit()

    assert result.accepted is False
    assert company.domain == "keep.example"
    assert search.queries == []  # not even searched


def test_domain_find_job_routes_next_jobs(session, monkeypatch):
    from buyerintel.pipeline.registry import REGISTRY

    accepted = _company(session, city="Berlin")
    unverified = _company(session, canonical_name="Thin Trade Co")
    _fetch_pages(monkeypatch, {"https://acme-natur.example": GOOD_PAGE})
    monkeypatch.setattr(door_a, "_make_search", lambda s: FakeSearch([GOOD, NOISE]))
    monkeypatch.setattr(door_a, "_make_llm", lambda s: FakeLLM())

    def _item(company_id):
        return WorkItem(
            job_type="DOMAIN_FIND",
            entity_type="company",
            entity_id=company_id,
            payload={},
            created_at=utcnow(),
        )

    outcome = REGISTRY["DOMAIN_FIND"](session, _item(accepted.id))
    assert outcome.result["accepted"] is True
    assert [j.job_type for j in outcome.next_jobs] == ["ENRICH_LIGHT"]

    # a company whose searches find nothing -> unverified, no next job
    monkeypatch.setattr(door_a, "_make_search", lambda s: FakeSearch([]))
    outcome = REGISTRY["DOMAIN_FIND"](session, _item(unverified.id))
    assert outcome.result["accepted"] is False
    assert outcome.next_jobs == []
    assert "domain_unverified" in (unverified.needs or [])
