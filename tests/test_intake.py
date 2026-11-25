"""Intake tests (04_M9 section 5, task M9.1.7).

Groups: normalize (s5.2), classify (s5.4), merge (s5.3), idempotency
(source_record raw_hash), host rules (non_company_hosts), phone (E.164 +
fallback), grey zone (similar names stay separate), expo (appearance), and
enqueue (first job by richness class). Intake never calls the network and
never commits - the caller owns the transaction.
"""
from __future__ import annotations

import json

import pytest

from buyerintel.db.models import (
    Company,
    CompanyStage,
    ContactPoint,
    Expo,
    ExpoAppearance,
    ExpoEdition,
    Person,
    SourceRecord,
    WorkItem,
)
from buyerintel.intake.classify import classify_richness, compute_needs
from buyerintel.intake.config import load_intake_config
from buyerintel.intake.core import IntakeResult, IntakeRow, intake_rows
from buyerintel.resolve.normalize import normalize_name

CFG = load_intake_config()


def _row(**kwargs) -> IntakeRow:
    return IntakeRow(**kwargs)


# --------------------------------------------------------------- normalize


def test_new_company_created_with_normalized_fields(session):
    row = _row(name="  Acme   Naturprodukte  GmbH  ", website="https://www.Acme.com/en/about",
               country="Deutschland", city="Köln", emails=["Sales@Acme.com"],
               phones=["+49 221 999887"])
    result = intake_rows(session, [row], source="test:unit", door="A")
    session.commit()

    company = session.get(Company, result.created[0])
    assert company.display_name == "Acme Naturprodukte GmbH"
    assert company.canonical_name == normalize_name("Acme Naturprodukte GmbH")
    assert company.domain == "acme.com"
    assert company.website_url == "https://acme.com"
    assert company.country == "Germany"              # stored format: full names
    assert company.city == "Köln"
    assert company.state == "active"                 # intake never touches state


def test_junk_and_short_names_rejected(session):
    rows = [
        _row(name="n/a"), _row(name="test"), _row(name="-"),
        _row(name="12345"), _row(name="x"), _row(name="   "),
    ]
    result = intake_rows(session, rows, source="test:unit", door="A")
    session.commit()
    assert len(result.errors) == 6
    assert result.created == [] and result.merged == []
    assert all("reason" in e for e in result.errors)
    assert session.query(Company).count() == 0


def test_idempotency_same_raw_hash_skipped(session):
    row = _row(name="Idem Co", website="idem.example")
    first = intake_rows(session, [row], source="test:idem", door="C")
    second = intake_rows(session, [_row(name="Idem Co", website="idem.example")],
                         source="test:idem", door="C")
    session.commit()
    assert len(first.created) == 1
    assert second.created == [] and second.merged == []
    assert second.skipped == 1
    assert session.query(SourceRecord).filter_by(source="test:idem").count() == 1
    # a different source label means a different record: it merges, not skips
    third = intake_rows(session, [_row(name="Idem Co", website="idem.example")],
                        source="test:other", door="C")
    assert third.merged == first.created


def test_country_unknown_stored_raw_and_flagged(session):
    result = intake_rows(session, [_row(name="Rawland Co", country="Middle Earth")],
                         source="test:unit", door="B")
    session.commit()
    company = session.get(Company, result.created[0])
    assert company.country == "Middle Earth"         # stored raw
    assert "country_unrecognized" in (company.needs or [])


# ------------------------------------------------------------------ merge


def test_merge_by_domain_fills_only_empty(session):
    first = intake_rows(session, [
        _row(name="Merge Co", website="merge.example", country="Germany",
             city="Bonn", emails=["info@merge.example"]),
    ], source="test:m1", door="A")
    second = intake_rows(session, [
        _row(name="Merge Co GmbH", website="merge.example", city="Köln",
             emails=["sales@merge.example"]),
    ], source="test:m2", door="A")
    session.commit()
    assert second.created == [] and second.merged == first.created
    company = session.get(Company, first.created[0])
    assert company.city == "Bonn"                    # fill only if empty
    kinds_values = {(c.kind, c.value) for c in session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=company.id)}
    assert ("email", "info@merge.example") in kinds_values
    assert ("email", "sales@merge.example") in kinds_values
    assert session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=company.id, kind="email",
        value="info@merge.example").count() == 1


def test_merge_by_registry_phone_and_email_domain(session):
    # registry id via extra
    first = intake_rows(session, [
        _row(name="Reg Co", extra={"registry_id": "HRB 12345"}),
    ], source="test:r1", door="C")
    again = intake_rows(session, [
        _row(name="Reg Company", extra={"registry_id": "HRB12345"}),
    ], source="test:r2", door="C")
    assert again.merged == first.created

    # phone match
    phone_row = intake_rows(session, [
        _row(name="Phone Co", phones=["+49 221 111222"], country="Germany"),
    ], source="test:p1", door="A")
    phone_again = intake_rows(session, [
        _row(name="Phone Company", phones=["0221 / 111222"], country="Germany"),
    ], source="test:p2", door="A")
    assert phone_again.merged == phone_row.created

    # email domain match (non-free mail)
    email_row = intake_rows(session, [
        _row(name="Mail Co", website="mailco.example"),
    ], source="test:e1", door="A")
    email_again = intake_rows(session, [
        _row(name="Mail Company", emails=["boss@mailco.example"]),
    ], source="test:e2", door="A")
    assert email_again.merged == email_row.created
    session.commit()


def test_merge_name_and_country(session):
    a = intake_rows(session, [_row(name="NaturCo Trading", country="Italy")],
                    source="test:n1", door="B")
    same = intake_rows(session, [_row(name="NaturCo Trading", country="Italy")],
                       source="test:n2", door="B")
    other = intake_rows(session, [_row(name="NaturCo Trading", country="Spain")],
                        source="test:n3", door="B")
    session.commit()
    assert same.merged == a.created                  # same name, same country
    assert other.created and other.merged == []      # different country: separate


def test_conflicting_website_kept_existing_as_contact_point(session):
    first = intake_rows(session, [
        _row(name="Conflict Co", website="first.example", country="Poland"),
    ], source="test:c1", door="A")
    second = intake_rows(session, [
        _row(name="Conflict Co", website="second.example", country="Poland"),
    ], source="test:c2", door="A")
    session.commit()
    assert second.merged == first.created
    company = session.get(Company, first.created[0])
    assert company.domain == "first.example"         # existing value wins
    website_cps = session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=company.id, kind="website").all()
    assert len(website_cps) == 1
    assert website_cps[0].value == "https://second.example"
    assert website_cps[0].confidence == pytest.approx(0.3)


def test_grey_zone_creates_new_company(session):
    """Names 0.85-0.92 similar, no other key: new company, left for
    dedupe_sweep - never force a merge on a weak signal (s5.3)."""
    a = intake_rows(session, [_row(name="Bio Handels GmbH", country="Austria")],
                    source="test:g1", door="A")
    b = intake_rows(session, [_row(name="Bio Handels GesmbH", country="Austria")],
                    source="test:g2", door="A")
    session.commit()
    assert len(a.created) == 1 and len(b.created) == 1
    assert a.created[0] != b.created[0]
    names = {c.canonical_name for c in session.query(Company).all()}
    assert len(names) == 2


# ------------------------------------------------------------------- hosts


def test_non_company_host_stored_as_contact_point(session):
    result = intake_rows(session, [
        _row(name="Social Seller", website="https://facebook.com/socialseller"),
        _row(name="Market Seller", website="alibaba.com/market-seller"),
    ], source="test:h1", door="B")
    session.commit()
    social = session.get(Company, result.created[0])
    market = session.get(Company, result.created[1])
    assert social.domain is None                     # NOT a company domain
    assert market.domain is None
    social_cps = {(c.kind, c.value) for c in session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=social.id)}
    market_cps = {(c.kind, c.value) for c in session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=market.id)}
    assert any(k == "social" or k in {"facebook"} for k, _ in social_cps)
    assert any(k == "profile" for k, _ in market_cps)


# ------------------------------------------------------------------- phone


def test_phone_parsed_to_e164_with_country_hint(session):
    result = intake_rows(session, [
        _row(name="Phone Co", country="Germany", phones=["0221 999 8877"]),
    ], source="test:ph1", door="A")
    session.commit()
    company = session.get(Company, result.created[0])
    cp = session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=company.id, kind="phone").one()
    assert cp.value == "+492219998877"
    assert cp.confidence == pytest.approx(0.6)


def test_phone_unparseable_kept_raw(session):
    result = intake_rows(session, [
        _row(name="Badphone Co", country="Germany", phones=["call us tomorrow"]),
    ], source="test:ph2", door="A")
    session.commit()
    company = session.get(Company, result.created[0])
    cp = session.query(ContactPoint).filter_by(
        owner_type="company", owner_id=company.id, kind="phone").one()
    assert cp.value == "call us tomorrow"            # raw text kept
    assert cp.confidence == pytest.approx(0.3)


# ------------------------------------------------------------------ people


def test_person_created_with_title_normalizer(session):
    result = intake_rows(session, [
        _row(name="People Co", emails=["ceo@peopleco.example"],
             person_name="Anna Chef", person_title="Managing Director"),
    ], source="test:pe1", door="A")
    session.commit()
    company = session.get(Company, result.created[0])
    person = session.query(Person).filter_by(company_id=company.id).one()
    assert person.full_name == "Anna Chef"
    assert person.title == "Managing Director"
    assert person.title_normalized                  # existing normalizer used
    assert person.seniority in {"owner", "owner_c_level", "management", "other"}
    assert person.confidence == pytest.approx(0.7)
    # the row's email is attached to the person as well
    person_cp = session.query(ContactPoint).filter_by(
        owner_type="person", owner_id=person.id, kind="email").one()
    assert person_cp.value == "ceo@peopleco.example"


# -------------------------------------------------------------------- expo


def test_expo_creates_edition_and_appearance(session):
    result = intake_rows(session, [
        _row(name="Expo Co", booth="A1", products_text="herbs, spices"),
    ], source="expo:biofach-2026", door="A", expo=("Biofach", 2026))
    session.commit()
    expo = session.query(Expo).filter_by(name="Biofach").one()
    edition = session.query(ExpoEdition).filter_by(expo_id=expo.id, year=2026).one()
    appearance = session.query(ExpoAppearance).filter_by(
        company_id=result.created[0], edition_id=edition.id).one()
    assert appearance.booth == "A1"
    assert appearance.listed_products == ["herbs", "spices"]

    # second intake for another company reuses the same expo/edition
    again = intake_rows(session, [_row(name="Expo Two", booth="B2")],
                        source="expo:biofach-2026", door="A", expo=("Biofach", 2026))
    session.commit()
    assert session.query(Expo).filter_by(name="Biofach").count() == 1
    assert session.query(ExpoEdition).count() == 1
    assert session.query(ExpoAppearance).filter_by(
        company_id=again.created[0]).count() == 1


# ----------------------------------------------------------------- enqueue


def test_enqueue_first_job_by_richness(session):
    rows = [
        _row(name="Rich Co", website="rich.example", country="Germany",
             emails=["a@rich.example"]),                 # rich -> ENRICH_LIGHT
        _row(name="Thin Co"),                            # name_only -> DOMAIN_FIND
        _row(name="Profile Co", profile_url="https://expo.example/p/1"),  # profile_link
    ]
    result = intake_rows(session, rows, source="test:q1", door="A")
    session.commit()
    jobs = {w.dedupe_key: (w.job_type, w.priority)
            for w in session.query(WorkItem).all()}
    rich_id = result.created[0]
    thin_id = result.created[1]
    profile_id = result.created[2]
    assert jobs[f"company:{rich_id}"] == ("ENRICH_LIGHT", 50)
    assert jobs[f"company:{thin_id}"] == ("DOMAIN_FIND", 60)
    assert jobs[f"company:{profile_id}"] == ("PROFILE_FOLLOW", 60)
    assert result.enqueued == 3


def test_enqueue_false_creates_no_jobs(session):
    result = intake_rows(session, [_row(name="Quiet Co", website="quiet.example")],
                         source="test:q2", door="A", enqueue=False)
    session.commit()
    assert result.enqueued == 0
    assert session.query(WorkItem).count() == 0


def test_new_company_gets_pending_stage_rows(session):
    result = intake_rows(session, [_row(name="Staged Co", website="staged.example")],
                         source="test:s1", door="A", enqueue=False)
    session.commit()
    stages = {s.stage: s.status for s in session.query(CompanyStage).filter_by(
        company_id=result.created[0])}
    assert stages == {"light": "pending", "score": "pending", "deep": "pending",
                      "people": "pending", "paid": "pending"}


# ----------------------------------------------------- attributes / result


def test_extra_stored_in_attributes_and_raw_json(session):
    row = _row(name="Attr Co", extra={"Hall": "3", "Certified": "yes"})
    result = intake_rows(session, [row], source="test:at1", door="C")
    session.commit()
    company = session.get(Company, result.created[0])
    assert company.attributes == {"test:at1": {"Hall": "3", "Certified": "yes"}}
    record = session.query(SourceRecord).filter_by(
        source="test:at1", company_id=company.id).one()
    raw = json.loads(json.dumps(record.raw_json))
    assert raw["extra"] == {"Hall": "3", "Certified": "yes"}


def test_intake_result_summary(session):
    result = intake_rows(session, [_row(name="Sum Co")], source="test:sm1", door="B")
    assert isinstance(result, IntakeResult)
    assert result.summary() == ("created=1 merged=0 skipped=0 errors=0 "
                                "enqueued=1")


def test_intake_never_commits(session):
    intake_rows(session, [_row(name="Tx Co", website="tx.example")],
                source="test:tx1", door="A")
    session.rollback()                               # caller owns the transaction
    assert session.query(Company).count() == 0


# ---------------------------------------------------------------- classify


def test_classify_richness_table():
    class FakeCompany:
        def __init__(self, domain=None, country=None, city=None, address=None,
                     website_url=None):
            self.domain, self.country = domain, country
            self.city, self.address = city, address
            self.website_url = website_url

    assert classify_richness(
        FakeCompany(domain="a.de", country="Germany"), ["email"]) == "rich"
    assert classify_richness(
        FakeCompany(domain="a.de", country="Germany"), []) == "site_only"
    assert classify_richness(
        FakeCompany(domain="a.de"), ["email"]) == "site_only"   # no country
    assert classify_richness(
        FakeCompany(country="Germany", city="Bonn"), []) == "located"
    assert classify_richness(FakeCompany(), [], profile_url="https://x/p/1") == "profile_link"
    assert classify_richness(FakeCompany(website_url="https://x.example"), []) == "url_only"
    assert classify_richness(FakeCompany(), []) == "name_only"


def test_compute_needs_from_fixed_vocabulary():
    assert compute_needs(has_domain=False, has_contacts=False,
                         country_known=True, country_present=False) == [
        "domain", "contacts", "country"]
    assert compute_needs(has_domain=False, has_contacts=True,
                         country_known=False, country_present=True,
                         domain_from_email=True) == [
        "domain", "domain_from_email", "country_unrecognized"]
    assert compute_needs(has_domain=True, has_contacts=True,
                         country_known=True, country_present=True) == []
