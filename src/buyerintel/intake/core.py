"""Intake: the single entry point for all three doors (04_M9 section 5).

`intake_rows` is the only code allowed to create `company` rows from
external data. It normalizes (s5.2), matches and merges (s5.3), computes
richness and needs (s5.4), records a `source_record` per row (idempotency),
creates expo appearances (s5.1) and enqueues each company's first job (s5.4
router). It never calls the network and never commits - the caller owns the
transaction; the function flushes.
"""
from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.db.models import (
    Company,
    CompanyAlias,
    CompanyStage,
    ContactPoint,
    Expo,
    ExpoAppearance,
    ExpoEdition,
    Person,
    SourceRecord,
)
from buyerintel.intake.classify import classify_richness, compute_needs
from buyerintel.intake.normalize import (
    NormalizedRow,
    clean_name,
    email_domain,
    is_rejected_name,
    normalize_row,
)
from buyerintel.pipeline.queue import enqueue as queue_enqueue
from buyerintel.resolve.dedupe import decide_pair, find_candidates, load_keys
from buyerintel.resolve.matchers import MatchKeys, normalize_registry

log = logging.getLogger(__name__)

# first job per richness class (s5.4 router): (job_type, priority)
_FIRST_JOB: dict[str, tuple[str, int]] = {
    "rich": ("ENRICH_LIGHT", 50),
    "site_only": ("ENRICH_LIGHT", 50),
    "located": ("DOMAIN_FIND", 60),
    "name_only": ("DOMAIN_FIND", 60),
    "profile_link": ("PROFILE_FOLLOW", 60),
    "url_only": ("URL_CLASSIFY", 60),
}


@dataclass
class IntakeRow:
    """One row from any door (s5.1 contract)."""

    name: str                       # required, original casing
    website: str | None = None      # any URL or bare domain
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    country: str | None = None      # any name, ISO-2 or ISO-3
    city: str | None = None
    address: str | None = None
    legal_name: str | None = None
    person_name: str | None = None
    person_title: str | None = None
    booth: str | None = None
    products_text: str | None = None
    category: str | None = None
    linkedin_url: str | None = None
    social_urls: list[str] = field(default_factory=list)
    profile_url: str | None = None  # the company's page on the SOURCE site
    source_url: str | None = None   # the page this row was read from
    extra: dict = field(default_factory=dict)   # unmapped columns, verbatim


@dataclass
class IntakeResult:
    """Per-call outcome (s5.1 contract)."""

    created: list[int] = field(default_factory=list)
    merged: list[int] = field(default_factory=list)
    skipped: int = 0
    errors: list[dict] = field(default_factory=list)
    richness: dict[str, int] = field(default_factory=dict)
    enqueued: int = 0

    def summary(self) -> str:
        return (f"created={len(self.created)} merged={len(self.merged)} "
                f"skipped={self.skipped} errors={len(self.errors)} "
                f"enqueued={self.enqueued}")


def _raw_hash(row: IntakeRow) -> str:
    """sha256 of the canonical row JSON (idempotency key, s5.3)."""
    payload = json.dumps(asdict(row), sort_keys=True, ensure_ascii=False,
                         default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _registries_from_extra(extra: dict) -> dict[str, str]:
    """registry_id / vat_id / lei from the s5.3 extra keys."""
    found: dict[str, str] = {}
    for key, column in (("registry_id", "registry_id"), ("vat", "vat_id"),
                        ("vat_id", "vat_id"), ("lei", "lei")):
        value = extra.get(key)
        if value:
            normalized = normalize_registry(str(value))
            if normalized:
                found[column] = normalized
    return found


def _row_keys(normalized: NormalizedRow, extra_registries: dict[str, str]) -> MatchKeys:
    return MatchKeys(
        domain=normalized.domain,
        registries=list(extra_registries.values()),
        phones=[p for p in normalized.phones if p.startswith("+")],
        socials=[u for u in ([normalized.linkedin_url, *normalized.social_urls]) if u],
        name_key=normalized.canonical_name,
        country=normalized.country if normalized.country_known else None,
        address=normalized.address,
    )


def _find_match(session: Session, normalized: NormalizedRow,
                extra_registries: dict[str, str]) -> Company | None:
    """s5.3 match order; first hit wins. Fuzzy (step 6) only merges on a
    decide_pair 'merge' verdict - the grey zone and everything weaker stays
    separate for dedupe_sweep."""
    if normalized.domain:
        hit = session.scalars(
            select(Company).where(Company.domain == normalized.domain)
        ).first()
        if hit:
            return hit

    if extra_registries:
        for column, value in extra_registries.items():
            hit = session.scalars(
                select(Company).where(getattr(Company, column) == value)
            ).first()
            if hit:
                return hit

    for email in normalized.emails:
        domain = email_domain(email)
        if not domain or domain in _free_mail_domains(session):
            continue
        hit = session.scalars(
            select(Company).where(Company.domain == domain)
        ).first()
        if hit:
            return hit

    row_phones = [p for p in normalized.phones if p.startswith("+")]
    if row_phones:
        phone_contacts = session.scalars(
            select(ContactPoint).where(
                ContactPoint.owner_type == "company",
                ContactPoint.kind == "phone",
                ContactPoint.value.in_(row_phones))
        ).all()
        for contact in phone_contacts:
            hit = session.get(Company, contact.owner_id)
            if hit:
                return hit

    if normalized.canonical_name:
        country = normalized.country if normalized.country_known else None
        query = select(Company).where(
            Company.canonical_name == normalized.canonical_name)
        if country:
            query = query.where(
                (Company.country == country) | (Company.country.is_(None)))
        for candidate in session.scalars(query).all():
            if country is None or candidate.country in (None, country):
                return candidate

    # fuzzy: decide_pair on blocking-key candidates only
    row_keys = _row_keys(normalized, extra_registries)
    if row_keys.blocking_keys():
        all_keys = load_keys(session)
        row_marker = 0                      # no company has id 0
        all_keys[row_marker] = row_keys
        for left, right in find_candidates(all_keys):
            if left == row_marker or right == row_marker:
                other_id = right if left == row_marker else left
                candidate_keys = all_keys[other_id]
                decision = decide_pair(row_keys, candidate_keys)
                if decision.action == "merge":
                    return session.get(Company, other_id)
    return None


def _free_mail_domains(session: Session) -> set[str]:
    from buyerintel.intake.config import load_intake_config

    return set(load_intake_config().free_mail_domains)


def _apply_contacts(session: Session, company: Company,
                    normalized: NormalizedRow) -> None:
    """Add contact points that are not already present (same kind+value)."""
    existing = {
        (c.kind, c.value)
        for c in session.scalars(
            select(ContactPoint).where(
                ContactPoint.owner_type == "company",
                ContactPoint.owner_id == company.id)).all()
    }
    wanted: list[tuple[str, str, float]] = [
        *[("email", email, 0.6) for email in normalized.emails],
        *[(kind, url, 0.6) for kind, url in normalized.non_company_contacts],
    ]
    if normalized.linkedin_url:
        wanted.append(("linkedin", normalized.linkedin_url, 0.6))
    for social in normalized.social_urls:
        wanted.append(("social", social, 0.6))
    if normalized.profile_url:
        wanted.append(("profile", normalized.profile_url, 0.6))
    for phone in normalized.phones:
        confidence = 0.6 if phone.startswith("+") else 0.3
        wanted.append(("phone", phone, confidence))
    for kind, value, confidence in wanted:
        if (kind, value) in existing:
            continue
        session.add(ContactPoint(
            owner_type="company", owner_id=company.id, kind=kind, value=value,
            confidence=confidence,
            source_url=normalized.extra.get("_source_url")))
        existing.add((kind, value))


def _merge_company(session: Session, company: Company,
                   normalized: NormalizedRow,
                   extra_registries: dict[str, str]) -> None:
    """s5.3 merge policy: fill only if empty; conflicts become aliases or
    website contact points; contacts and people add; tags/attributes union;
    confidence takes the max; state/tier/score never touched."""
    for attr in ("domain", "country", "city", "address", "legal_name"):
        if attr == "country" and not normalized.country_known:
            continue                      # unknown raw country never overwrites
        new_value = getattr(normalized, attr)
        if getattr(company, attr) or not new_value:
            continue                      # fill only if empty
        setattr(company, attr, new_value)

    if not company.display_name and normalized.display_name:
        company.display_name = normalized.display_name
    elif (company.display_name
          and company.display_name.casefold() != normalized.display_name.casefold()):
        session.add(CompanyAlias(company_id=company.id,
                                 alias=normalized.display_name, kind="trade"))

    # website conflict: the new URL becomes a low-confidence contact point
    if normalized.domain and company.domain and normalized.domain != company.domain:
        url = normalized.website_url or f"https://{normalized.domain}"
        session.add(ContactPoint(owner_type="company", owner_id=company.id,
                                 kind="website", value=url, confidence=0.3))
    elif not company.domain and normalized.domain:
        company.domain = normalized.domain
        company.website_url = company.website_url or normalized.website_url

    if not company.website_url and normalized.website_url:
        company.website_url = normalized.website_url

    for column, value in extra_registries.items():
        if not getattr(company, column):
            setattr(company, column, value)

    _apply_contacts(session, company, normalized)

    if company.tags or normalized.extra:
        tags = set(company.tags or [])
        tags.update(normalized.extra.get("tags", []) or [])
        company.tags = sorted(tags) or None

    attributes = dict(company.attributes or {})
    source_label = normalized.extra.get("_source_label")
    if source_label and normalized.extra:
        columns = {k: v for k, v in normalized.extra.items()
                   if not k.startswith("_")}
        if columns:
            merged = dict(attributes.get(source_label, {}))
            merged.update(columns)
            attributes[source_label] = merged
            company.attributes = attributes


def _create_company(session: Session, normalized: NormalizedRow,
                    extra_registries: dict[str, str], source: str,
                    door: str) -> Company:
    company = Company(
        canonical_name=normalized.canonical_name,
        display_name=normalized.display_name,
        domain=normalized.domain,
        website_url=normalized.website_url,
        country=normalized.country,
        city=normalized.city,
        address=normalized.address,
        legal_name=normalized.legal_name,
        intake_door=door,
        confidence=0.5 if normalized.domain_from_email else 0.0,
    )
    for column, value in extra_registries.items():
        setattr(company, column, value)
    session.add(company)
    session.flush()                      # company.id for contacts/aliases/stages

    if normalized.display_name.casefold() != normalized.canonical_name.casefold():
        session.add(CompanyAlias(company_id=company.id,
                                 alias=normalized.display_name, kind="trade"))

    _apply_contacts(session, company, normalized)

    attributes: dict[str, dict] = {}
    columns = {k: v for k, v in normalized.extra.items() if not k.startswith("_")}
    if columns:
        attributes[source] = columns
        company.attributes = attributes
    needs = compute_needs(
        has_domain=company.domain is not None,
        has_contacts=bool(normalized.emails
                          or any(p.startswith("+") for p in normalized.phones)),
        country_known=normalized.country_known,
        country_present=bool(normalized.country),
        domain_from_email=normalized.domain_from_email is not None,
        profile=normalized.profile_url is not None,
    )
    company.needs = needs or None
    return company


def _create_person(session: Session, company: Company,
                   normalized: NormalizedRow) -> None:
    """s5.2 item 6: person row from person_name/person_title via the existing
    title normalizer (score/matching.normalize + seniority.classify_title)."""
    from buyerintel.enrich.people.seniority import classify_title, is_decision_maker
    from buyerintel.score.matching import normalize as normalize_title

    existing = session.scalars(
        select(Person).where(Person.company_id == company.id,
                             Person.full_name == normalized.person_name)
    ).first()
    if existing:
        return
    seniority, department = classify_title(normalized.person_title)
    person = Person(
        company_id=company.id,
        full_name=normalized.person_name,
        title=normalized.person_title,
        title_normalized=normalize_title(normalized.person_title or "") or None,
        seniority=seniority,
        department=department,
        is_decision_maker=is_decision_maker(normalized.person_title, None),
        confidence=0.7,
    )
    session.add(person)
    session.flush()                      # person.id for the email contact
    for email in normalized.emails:
        session.add(ContactPoint(owner_type="person", owner_id=person.id,
                                 kind="email", value=email, confidence=0.6))


def _ensure_expo(session: Session, expo: tuple[str, int | None]
                 ) -> tuple[Expo, ExpoEdition]:
    name, year = expo
    expo_row = session.scalars(select(Expo).where(Expo.name == name)).first()
    if expo_row is None:
        expo_row = Expo(name=name)
        session.add(expo_row)
        session.flush()
    edition = None
    if year is not None:
        edition = session.scalars(
            select(ExpoEdition).where(ExpoEdition.expo_id == expo_row.id,
                                      ExpoEdition.year == year)).first()
    if edition is None:
        edition = ExpoEdition(expo_id=expo_row.id, year=year)
        session.add(edition)
        session.flush()
    return expo_row, edition


def intake_rows(
    session: Session,
    rows,
    *,
    source: str,
    door: str,
    run_id: int | None = None,
    batch_id: int | None = None,
    expo: tuple[str, int | None] | None = None,
    enqueue: bool = True,
) -> IntakeResult:
    """Create and merge companies from intake rows (s5.1 contract)."""
    from buyerintel.intake.config import load_intake_config

    config = load_intake_config()
    edition = _ensure_expo(session, expo)[1] if expo else None
    result = IntakeResult()

    for index, row in enumerate(rows):
        display = clean_name(row.name)
        reason = is_rejected_name(display, config.junk_names)
        if reason is not None:
            result.errors.append({"row": index, "name": display, "reason": reason})
            continue

        normalized = normalize_row(row, config=config)
        if row.source_url:
            normalized.extra["_source_url"] = row.source_url
        normalized.extra["_source_label"] = source

        digest = _raw_hash(row)
        existing_record = session.scalars(
            select(SourceRecord).where(SourceRecord.source == source,
                                       SourceRecord.raw_hash == digest)
        ).first()
        if existing_record:
            result.skipped += 1          # idempotency (s5.3)
            continue

        extra_registries = _registries_from_extra(normalized.extra)
        match = _find_match(session, normalized, extra_registries)

        if match is not None:
            _merge_company(session, match, normalized, extra_registries)
            company = match
            result.merged.append(company.id)
        else:
            company = _create_company(session, normalized, extra_registries,
                                      source, door)
            for stage in ("light", "score", "deep", "people", "paid"):
                session.add(CompanyStage(company_id=company.id, stage=stage,
                                         status="pending"))
            if normalized.person_name:
                _create_person(session, company, normalized)
            result.created.append(company.id)

        products = ([p.strip() for p in normalized.products_text.split(",")
                     if p.strip()] if normalized.products_text else None)
        if edition is not None:
            session.add(ExpoAppearance(company_id=company.id, edition_id=edition.id,
                                       booth=normalized.booth,
                                       listed_products=products))

        session.add(SourceRecord(
            source=source, expo_edition_id=edition.id if edition else None,
            raw_hash=digest, raw_json=asdict(row), company_id=company.id))

        contacts = session.query(ContactPoint).filter_by(
            owner_type="company", owner_id=company.id).all()
        richness_class = classify_richness(company, contacts, normalized.profile_url)
        company.richness = richness_class
        result.richness[richness_class] = result.richness.get(richness_class, 0) + 1

        if enqueue:
            job_type, priority = _FIRST_JOB[richness_class]
            if queue_enqueue(session, job_type, entity_type="company",
                             entity_id=company.id, priority=priority,
                             dedupe_key=f"company:{company.id}",
                             run_id=run_id) is not None:
                result.enqueued += 1

    session.flush()
    return result
