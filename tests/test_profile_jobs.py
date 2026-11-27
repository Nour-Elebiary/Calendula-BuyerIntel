"""PROFILE_FOLLOW / URL_CLASSIFY tests (04_M9 s5.6 + s5.4, task M9.3.8).

- A profile-only row (name and profile link) becomes a company with
  website and email after PROFILE_FOLLOW runs against a fixture profile
  page (THE ACCEPTANCE, whole path through the worker).
- follow_profile: no profile contact / blocked fetch -> [].
- URL_CLASSIFY: a company site becomes site_only; a non-company host
  becomes a contact + profile_link; a marketplace host also upserts a
  source; an existing domain is never overwritten.
"""

from __future__ import annotations

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from sqlalchemy import select

from buyerintel.db.models import Company, ContactPoint, Source, WorkItem
from buyerintel.intake.core import IntakeRow, intake_rows
from buyerintel.pipeline.worker import run_worker
from buyerintel.timeutil import utcnow

SITES = Path(__file__).parent / "fixtures" / "sites"

LADDER_CFG = {
    "ladder": {
        "rung2_scrapling_stealth": False,
        "rung3_scrapling_dynamic": False,
        "rung4_botasaurus": False,
        "rung5_flaresolverr": False,
        "rung6_captcha": False,
    }
}


class _RoutesHandler(BaseHTTPRequestHandler):
    routes: dict[str, tuple[int, str, str]] = {}

    def do_GET(self):
        entry = self.routes.get(self.path)
        if entry is None:
            self.send_error(404)
            return
        status, body, ctype = entry
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):  # keep the test output clean
        pass


@pytest.fixture()
def site_server():
    routes: dict[str, tuple[int, str, str]] = {}
    for path in sorted(SITES.rglob("*.html")):
        rel = path.relative_to(SITES).as_posix()
        routes[f"/{rel}"] = (200, path.read_text(encoding="utf-8"), "text/html")
    handler = type("BoundRoutesHandler", (_RoutesHandler,), {"routes": routes})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()


def _item(entity_id: int, job_type: str = "PROFILE_FOLLOW") -> WorkItem:
    """A transient work item - the handlers only read entity_id/payload."""
    return WorkItem(
        job_type=job_type,
        entity_type="company",
        entity_id=entity_id,
        payload={},
        created_at=utcnow(),
    )


# ---------------------------------------------------------- PROFILE_FOLLOW


def test_profile_only_row_becomes_company_with_website_and_email(
    session_factory, session, site_server
):
    """THE ACCEPTANCE: a profile-only row becomes a company with website
    and email after PROFILE_FOLLOW runs against the fixture profile page."""
    result = intake_rows(
        session,
        [IntakeRow(name="Acme Natur GmbH", profile_url=f"{site_server}/D1/profile.html")],
        source="test",
        door="A",
    )
    session.commit()
    assert len(result.created) == 1
    company_id = result.created[0]

    from buyerintel.pipeline import jobs  # noqa: F401 - register handlers

    run_worker(session_factory, worker_id="w-profile", once=True)

    s = session_factory()
    company = s.get(Company, company_id)
    assert company is not None
    assert company.domain == "acme-natur.example"
    contacts = s.scalars(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company", ContactPoint.owner_id == company_id
        )
    ).all()
    kinds = {c.kind for c in contacts}
    values = {c.value for c in contacts}
    assert "email" in kinds and "info@acme-natur.example" in values
    # the same company - merged, not duplicated
    assert len(s.scalars(select(Company).where(Company.domain == "acme-natur.example")).all()) == 1
    # the enriched re-feed re-classified the company (no longer profile_link)
    assert company.richness != "profile_link"
    s.close()


def test_follow_profile_without_profile_contact_returns_empty(session):
    from buyerintel.intake.profile_follow import follow_profile

    company = Company(canonical_name="No Profile Co")
    session.add(company)
    session.commit()
    assert follow_profile(session, company) == []


def test_follow_profile_blocked_fetch_returns_empty(session, site_server, monkeypatch):
    from buyerintel.intake.profile_follow import follow_profile

    company = Company(canonical_name="Blocked Co")
    session.add(company)
    session.flush()
    session.add(
        ContactPoint(
            owner_type="company",
            owner_id=company.id,
            kind="profile",
            value=f"{site_server}/blocked",
            confidence=0.6,
        )
    )
    session.commit()
    assert follow_profile(session, company, ladder_config=LADDER_CFG) == []


# ----------------------------------------------------------- URL_CLASSIFY


def test_url_classify_company_site_becomes_site_only(session):
    from buyerintel.intake.classify import classify_company_url

    company = Company(canonical_name="Site Co", website_url="https://www.acme.example/about")
    session.add(company)
    session.commit()

    route = classify_company_url(session, company)
    session.commit()

    assert route["route"] == "site_only"
    assert company.domain == "acme.example"
    assert "domain" not in (company.needs or [])


def test_url_classify_non_company_host_becomes_profile(session):
    from buyerintel.intake.classify import classify_company_url

    company = Company(canonical_name="Social Co", website_url="https://www.facebook.com/acmefoods")
    session.add(company)
    session.commit()

    route = classify_company_url(session, company)
    session.commit()

    assert route["route"] == "profile_link"
    assert company.domain is None
    assert company.website_url is None  # not a company site (s5.2.2)
    contact = session.scalar(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company", ContactPoint.owner_id == company.id
        )
    )
    assert contact is not None
    assert contact.kind == "facebook"  # network-name kind, as intake stores it
    assert contact.value == "https://www.facebook.com/acmefoods"
    assert route.get("source_id") is None  # social hosts get no source row


def test_url_classify_marketplace_host_upserts_source(session):
    from buyerintel.intake.classify import classify_company_url

    company = Company(
        canonical_name="Market Co", website_url="https://www.alibaba.com/supplier/acme"
    )
    session.add(company)
    session.commit()

    route = classify_company_url(session, company)
    session.commit()

    assert route["route"] == "profile_link"
    assert route["source_id"] is not None
    src = session.get(Source, route["source_id"])
    assert src is not None and src.kind == "marketplace"


def test_url_classify_never_overwrites_a_domain(session):
    from buyerintel.intake.classify import classify_company_url

    company = Company(
        canonical_name="Keep Co", domain="keep.example", website_url="https://www.acme.example/"
    )
    session.add(company)
    session.commit()

    classify_company_url(session, company)
    session.commit()
    assert company.domain == "keep.example"


def test_url_classify_and_profile_follow_handlers_route_next_jobs(session, site_server):
    from buyerintel.pipeline.registry import REGISTRY
    from buyerintel.pipeline.worker import JobOutcome

    # the handlers are registered by importing the jobs package
    assert "URL_CLASSIFY" in REGISTRY
    assert "PROFILE_FOLLOW" in REGISTRY

    # URL_CLASSIFY on a company site -> ENRICH_LIGHT next
    company = Company(canonical_name="Route Co", website_url="https://www.acme.example/")
    session.add(company)
    session.commit()
    outcome = REGISTRY["URL_CLASSIFY"](session, _item(company.id, "URL_CLASSIFY"))
    assert isinstance(outcome, JobOutcome)
    assert [j.job_type for j in outcome.next_jobs] == ["ENRICH_LIGHT"]

    # PROFILE_FOLLOW with no profile contact -> DOMAIN_FIND next (s5.4)
    outcome = REGISTRY["PROFILE_FOLLOW"](session, _item(company.id))
    assert [j.job_type for j in outcome.next_jobs] == ["DOMAIN_FIND"]
    assert outcome.result["ok"] is False
