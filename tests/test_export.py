"""Workbook export tests (spec section 18, M8): the acceptance criterion is
'export workbook opens with all sheets' - generated from seeded fixture data,
loaded back with openpyxl."""
from __future__ import annotations

from datetime import datetime

from openpyxl import load_workbook

from buyerintel.catalog import seed_products
from buyerintel.crm.outreach import log_outreach
from buyerintel.crm.quotes import log_quote
from buyerintel.db.models import (
    Company,
    ContactPoint,
    Forecast,
    Person,
    Shipment,
    TradeFlow,
)
from buyerintel.export.workbook import expected_sheets, export_workbook
from buyerintel.score.personas import sync_personas
from buyerintel.score.scoring import score_company


def test_workbook_has_all_sheets(session):
    seed_products(session)
    sync_personas(session)
    session.commit()

    # minimal fixture data touching every sheet source
    company = Company(canonical_name="Export Fixture Co", country="DEU", tier=1,
                      tags=["herb importer"], size_band="large")
    session.add(company)
    session.flush()
    session.add(Person(company_id=company.id, full_name="Jane Buyer",
                       is_decision_maker=True))
    session.add(ContactPoint(owner_type="company", owner_id=company.id, kind="email",
                             value="jane@export.example", verified_status="verified"))
    session.add(Shipment(source="test", company_id=company.id,
                         date=datetime(2025, 6, 1), hs_code="0903", qty=1000,
                         value_usd=3000))
    session.add(TradeFlow(reporter="EGY", partner="DEU", hs="0903", period="2025-06",
                          value_usd=5000.0, qty=1800.0, unit_value=2.78))
    session.add(Forecast(company_id=company.id, product_key="0903", n_shipments=3,
                         confidence="medium"))
    log_outreach(session, company_id=company.id, channel="email", outcome="sent")
    log_quote(session, company_id=company.id, price=2.9, incoterm="CIF")
    score_company(session, company)
    session.commit()

    path = export_workbook(session, "data/test_workbook.xlsx")
    wb = load_workbook(path)
    names = set(wb.sheetnames)
    missing = set(expected_sheets()) - names
    assert missing == set(), f"missing sheets: {missing}"

    # the company's tier sheet has its row (tier may be re-assigned by the
    # scoring gates, so read it back from the object)
    tier_sheet = wb[f"Tier{company.tier}"]
    values = [row[0].value for row in tier_sheet.iter_rows(min_row=2)]
    assert company.id in values

    # contacts sheet carries the verified email
    contacts = [[c.value for c in row] for row in wb["Contacts"].iter_rows(min_row=2)]
    assert any("jane@export.example" in [str(v) for v in row] for row in contacts)

    # changelog reflects the audited changes (tier assignment, contact add...)
    changelog = list(wb["Changelog"].iter_rows(min_row=2, values_only=True))
    assert changelog, "changelog must be generated from the audit log"


def test_workbook_the_company_profile_doc_has_no_personal_data(session):
    """The owner's direction (2026-12-05): the exported workbook is
    the company profile doc - it must carry ONLY the important
    company profile data, NO personal information (full names, roles,
    direct emails, mobile numbers). The DB and the UI keep the people
    detail for outreach; the shareable doc is scrubbed."""
    seed_products(session)
    sync_personas(session)
    company = Company(canonical_name="Privacy Fixture Co", country="DEU",
                      tier=1, tags=["herb importer"])
    session.add(company)
    session.flush()
    # the company's GENERAL contact points stay (the important profile data)
    session.add(ContactPoint(owner_type="company", owner_id=company.id,
                             kind="email", value="info@privacyfixture.example",
                             verified_status="verified"))
    session.add(ContactPoint(owner_type="company", owner_id=company.id,
                             kind="phone", value="+201000000000",
                             verified_status="published"))
    # the PEOPLE detail - full names, roles, direct emails, mobiles
    person = Person(company_id=company.id, full_name="Jane Buyer",
                    title="Head of Procurement", is_decision_maker=True)
    session.add(person)
    session.flush()
    session.add(ContactPoint(owner_type="person", owner_id=person.id,
                             kind="email", value="jane.buyer@privacyfixture.example",
                             verified_status="verified"))
    session.add(ContactPoint(owner_type="person", owner_id=person.id,
                             kind="phone", value="+201111111111",
                             verified_status="published"))
    score_company(session, company)
    session.commit()

    path = export_workbook(session, "data/test_privacy_workbook.xlsx")
    wb = load_workbook(path)

    # NO sheet anywhere carries the person's name, direct email or mobile
    text = "\n".join(
        str(cell)
        for ws in wb.worksheets
        for row in ws.iter_rows(values_only=True)
        for cell in row)
    for leak in ("Jane Buyer", "jane.buyer@privacyfixture.example",
                 "+201111111111", "Head of Procurement"):
        assert leak not in text, leak
    assert "person:" not in text

    # the company-level profile data IS there
    contacts = list(wb["Contacts"].iter_rows(min_row=2, values_only=True))
    assert any("info@privacyfixture.example" in str(r) for r in contacts)
    assert any("+201000000000" in str(r) for r in contacts)

    # the changelog (the raw audit log) leaks person values too -
    # the personal tables' rows are excluded from the exported log
    changelog = list(wb["Changelog"].iter_rows(min_row=2, values_only=True))
    for row in changelog:
        assert str(row[1]) not in ("person", "contact_point"), row


def test_workbook_include_people_the_owners_option(session):
    """M10.9.18: the export decision is the OWNER'S -
    include_people=True brings the people detail back (the Contacts
    sheet's person rows with the full names + the direct emails +
    the mobiles, and the Changelog's person/contact rows) - the
    default stays scrubbed."""
    seed_products(session)
    sync_personas(session)
    company = Company(canonical_name="Opt In Co", country="DEU", tier=1,
                      tags=["herb importer"])
    session.add(company)
    session.flush()
    person = Person(company_id=company.id, full_name="Jane Buyer",
                    title="Head of Procurement", is_decision_maker=True)
    session.add(person)
    session.flush()
    session.add(ContactPoint(owner_type="company", owner_id=company.id,
                             kind="email", value="info@optin.example",
                             verified_status="verified"))
    session.add(ContactPoint(owner_type="person", owner_id=person.id,
                             kind="email", value="jane.buyer@optin.example",
                             verified_status="verified"))
    session.add(ContactPoint(owner_type="person", owner_id=person.id,
                             kind="phone", value="+201222222222",
                             verified_status="published"))
    score_company(session, company)
    session.commit()

    # WITH the option: the people detail IS in the file
    path = export_workbook(session, "data/test_people_workbook.xlsx",
                           include_people=True)
    wb = load_workbook(path)
    contacts = list(wb["Contacts"].iter_rows(min_row=2, values_only=True))
    assert any("person: Jane Buyer" in str(r) for r in contacts)
    assert any("jane.buyer@optin.example" in str(r) for r in contacts)
    assert any("+201222222222" in str(r) for r in contacts)
    assert any("info@optin.example" in str(r) for r in contacts)
    changelog = list(wb["Changelog"].iter_rows(min_row=2, values_only=True))
    assert any(str(r[1]) in ("person", "contact_point") for r in changelog)

    # WITHOUT it (the default): the same data, scrubbed
    path2 = export_workbook(session, "data/test_optout_workbook.xlsx")
    wb2 = load_workbook(path2)
    text = "\n".join(
        str(cell)
        for ws in wb2.worksheets
        for row in ws.iter_rows(values_only=True)
        for cell in row)
    for leak in ("Jane Buyer", "jane.buyer@optin.example",
                 "+201222222222"):
        assert leak not in text, leak


def test_workbook_empty_db_still_opens(session):
    """An empty system must still produce every sheet (all headers)."""
    path = export_workbook(session, "data/test_empty.xlsx")
    wb = load_workbook(path)
    assert set(expected_sheets()) <= set(wb.sheetnames)
    assert wb["Summary"].max_row >= 1
