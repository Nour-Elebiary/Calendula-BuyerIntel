"""Richness classes and needs (04_M9 s5.4, task M9.1.7).

`classify_richness(company, contacts, profile_url)` assigns one of the six
classes; precedence when several definitions match: rich > site_only >
profile_link > located > url_only > name_only (a profile page should be
followed BEFORE a bare location search - the router line in s5.4 re-feeds
the followed row through intake, where it may become rich).

`compute_needs` builds `company.needs` from the fixed vocabulary of s5.4:
domain, domain_from_email, contacts, country, country_unrecognized,
profile_detail. (`domain_unverified` is set by DOMAIN_FIND failures and
`people` by the pipeline - never by intake.)
"""

from __future__ import annotations

_RICH = "rich"
_SITE_ONLY = "site_only"
_LOCATED = "located"
_NAME_ONLY = "name_only"
_PROFILE_LINK = "profile_link"
_URL_ONLY = "url_only"


def _kinds(contacts) -> set[str]:
    kinds = set()
    for contact in contacts or []:
        kinds.add(getattr(contact, "kind", contact) or "")
    return kinds


def classify_richness(company, contacts, profile_url: str | None = None) -> str:
    """One richness class per s5.4. `contacts` is an iterable of kinds or
    contact-point objects; `company` needs domain/country/city/address (and
    website_url for the url_only check)."""
    kinds = _kinds(contacts)
    has_domain = bool(getattr(company, "domain", None))
    has_contact = bool(kinds & {"email", "phone"})
    has_location = bool(
        getattr(company, "country", None)
        or getattr(company, "city", None)
        or getattr(company, "address", None)
    )
    has_website_url = bool(getattr(company, "website_url", None))

    if has_domain and getattr(company, "country", None) and has_contact:
        return _RICH
    if has_domain:
        return _SITE_ONLY
    if profile_url:
        return _PROFILE_LINK
    if has_website_url and not has_location and not has_contact:
        return _URL_ONLY  # the only usable field is an unclassified URL
    if has_location or has_contact:
        return _LOCATED
    return _NAME_ONLY


def compute_needs(
    *,
    has_domain: bool,
    has_contacts: bool,
    country_known: bool,
    country_present: bool,
    domain_from_email: bool = False,
    profile: bool = False,
) -> list[str]:
    """The needs list; values drawn only from the s5.4 vocabulary."""
    needs: list[str] = []
    if not has_domain:
        needs.append("domain")
    if domain_from_email:
        needs.append("domain_from_email")
    if not has_contacts:
        needs.append("contacts")
    if not country_present:
        needs.append("country")
    elif not country_known:
        needs.append("country_unrecognized")
    if profile:
        needs.append("profile_detail")
    return needs


def classify_company_url(session, company, *, config=None) -> dict:
    """URL_CLASSIFY (04_M9 s5.4, task M9.3.8): classify the company's only
    URL (website_url) and set the company up for the router.

    Returns ``{"route": "site_only" | "profile_link", "source_id": ...}``:
    - a company site -> `company.domain` (set only when empty - never
      overwrite) + website_url, 'domain' removed from needs, route
      site_only;
    - a non-company host (s5.2.2) -> a contact point ('social' or
      'profile'), website_url cleared, route profile_link. A marketplace
      host additionally upserts a `source` (kind marketplace) and
      includes its id.
    """
    from sqlalchemy import select

    from buyerintel.db.models import ContactPoint
    from buyerintel.discover import domain_of
    from buyerintel.intake.config import load_intake_config
    from buyerintel.intake.normalize import normalize_website

    cfg = config or load_intake_config()
    url = (company.website_url or "").strip()
    if not url:
        return {"route": "site_only", "source_id": None}

    domain, full_url, non_company = normalize_website(url, cfg.non_company_hosts)

    if non_company is not None:
        contact_kind, contact_url = non_company
        # the same kind intake itself stores for non-company contacts
        # (network name for social hosts, else 'social'/'profile')
        exists = session.scalars(
            select(ContactPoint).where(
                ContactPoint.owner_type == "company",
                ContactPoint.owner_id == company.id,
                ContactPoint.kind == contact_kind,
                ContactPoint.value == contact_url,
            )
        ).first()
        if exists is None:
            session.add(
                ContactPoint(
                    owner_type="company",
                    owner_id=company.id,
                    kind=contact_kind,
                    value=contact_url,
                    confidence=0.6,
                )
            )
        company.website_url = None
        source_id = None
        host = domain_of(contact_url) or ""
        if host in set(cfg.marketplace_hosts):
            from buyerintel.sources.registry import upsert_source

            source = upsert_source(session, contact_url, kind="marketplace", discovered_via="link")
            source_id = source.id
        return {"route": "profile_link", "source_id": source_id}

    # a company site (or a bare domain): set the domain when we can
    if domain is None and full_url:
        domain = domain_of(full_url)
    if domain and not company.domain:
        company.domain = domain
    if full_url:
        company.website_url = full_url
    needs = list(company.needs or [])
    if "domain" in needs:
        needs.remove("domain")
        company.needs = needs
    return {"route": "site_only", "source_id": None}
