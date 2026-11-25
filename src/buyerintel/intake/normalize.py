"""Intake row normalization (04_M9 s5.2 exact rules, task M9.1.7).

Pure functions - no database access, no network. `normalize_row` applies:
1. name cleaning + junk rejection data,
2. website -> host -> IDNA -> `normalize_domain`; non-company hosts are kept
   as contact points (kind 'social'/'profile' or the network name),
3. emails validated with email_validator, free-mail detection,
4. phones parsed with phonenumbers (E.164; country name -> ISO-2 region hint),
5. countries via `resolve.countries.normalize_country` (full English names),
6. extra data carried verbatim.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

import phonenumbers

from buyerintel.resolve.countries import country_to_iso2, normalize_country
from buyerintel.resolve.normalize import normalize_domain, normalize_name

# control characters (s5.2.1: strip them)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

# social networks whose hosts get their own contact kind (a SOCIAL_KINDS
# member where possible, so social matching keeps working); every other
# non-company host is a 'profile' contact (s5.2.2)
_SOCIAL_HOST_KINDS: dict[str, str] = {
    "linkedin.com": "linkedin",
    "facebook.com": "facebook",
    "instagram.com": "instagram",
    "tiktok.com": "tiktok",
    "twitter.com": "twitter",
    "x.com": "twitter",
    "youtube.com": "youtube",
}


@dataclass
class NormalizedRow:
    """A validated row after the s5.2 rules (or None if rejected)."""

    display_name: str
    canonical_name: str
    domain: str | None = None
    website_url: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)     # E.164 or raw fallback
    country: str | None = None                          # full name or raw value
    country_known: bool = False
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
    profile_url: str | None = None
    extra: dict = field(default_factory=dict)
    non_company_contacts: list[tuple[str, str]] = field(default_factory=list)
    domain_from_email: str | None = None                # used email domain
    flags: set[str] = field(default_factory=set)        # country_unrecognized ...


def clean_name(name: str) -> str:
    """Strip control characters and collapse whitespace (s5.2.1)."""
    return " ".join(_CONTROL.sub(" ", name or "").split())


def is_rejected_name(name: str, junk_names: list[str]) -> str | None:
    """Rejection reason for a cleaned name, or None when it is acceptable
    (s5.2.1: shorter than 2 characters, only digits, or a junk-list hit)."""
    if len(name) < 2:
        return "name too short"
    if name.isdigit():
        return "name is only digits"
    if name.casefold() in {j.casefold() for j in junk_names}:
        return "junk name"
    return None


def normalize_website(value: str | None,
                      non_company_hosts: list[str]) -> tuple[str | None, str | None,
                                                             tuple[str, str] | None]:
    """Website value -> (domain, full_url, non_company_contact).

    The host is lowercased, stripped of `www.`, IDNA-encoded and passed
    through `normalize_domain`. A host in `non_company_hosts` is NOT a
    company domain: it comes back as (kind, url) for a contact point.
    """
    if not value or not value.strip():
        return None, None, None
    text = value.strip()
    host = text
    if "://" in host:
        host = host.split("://", 1)[1]
    host = host.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    host = host.split("@")[-1].split(":", 1)[0]         # strip userinfo/port
    if not host:
        return None, None, None
    try:
        ascii_host = host.encode("idna").decode("ascii").lower()
    except UnicodeError:
        ascii_host = host.lower()
    domain = normalize_domain(ascii_host)
    if domain is None:
        return None, None, None
    for banned in non_company_hosts:
        if domain == banned.lower() or domain.endswith(f".{banned.lower()}"):
            return None, None, (_non_company_kind(domain), text)
    return domain, f"https://{domain}", None


def _non_company_kind(host: str) -> str:
    """'social' (or the network name) for social hosts, else 'profile'."""
    for banned, kind in _SOCIAL_HOST_KINDS.items():
        if host == banned or host.endswith(f".{banned}"):
            return kind
    return "social" if _looks_social(host) else "profile"


def _looks_social(host: str) -> bool:
    return any(word in host for word in ("social", "community", "forum"))


def normalize_email(value: str | None) -> str | None:
    """Lowercase, trim and syntax-validate (check_deliverability=False)."""
    import email_validator

    if not value or not value.strip():
        return None
    candidate = value.strip().lower()
    try:
        validated = email_validator.validate_email(candidate,
                                                   check_deliverability=False)
    except email_validator.EmailNotValidError:
        return None
    return validated.normalized or candidate


def email_domain(email: str) -> str | None:
    domain = email.rsplit("@", 1)[-1].strip().lower()
    return domain or None


def normalize_phone(value: str | None, country_name: str | None) -> str | None:
    """E.164 via phonenumbers using the row's country as region hint (s5.2.4).

    Returns None when parsing fails (the caller keeps the raw text with
    confidence 0.3).
    """
    if not value or not value.strip():
        return None
    region = country_to_iso2(country_name)
    try:
        parsed = phonenumbers.parse(value.strip(), region)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(parsed):
        return None
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def normalize_row(row, *, config) -> NormalizedRow:
    """Apply the s5.2 rules to one IntakeRow; `config` is an IntakeConfig."""
    display = clean_name(row.name)
    normalized = NormalizedRow(display_name=display, canonical_name=normalize_name(display))

    domain, url, non_company = normalize_website(row.website,
                                                 config.non_company_hosts)
    normalized.domain, normalized.website_url = domain, url
    if non_company is not None:
        normalized.non_company_contacts.append(non_company)

    for email in row.emails:
        cleaned = normalize_email(email)
        if cleaned:
            normalized.emails.append(cleaned)
    # s5.2.3: no website and a non-free-mail email -> use the email's domain
    free = {d.casefold() for d in config.free_mail_domains}
    if normalized.domain is None:
        for email in normalized.emails:
            candidate = email_domain(email)
            if candidate and candidate not in free:
                normalized.domain = candidate
                normalized.domain_from_email = candidate
                break
    for phone in row.phones:
        e164 = normalize_phone(phone, row.country)
        normalized.phones.append(e164 or phone.strip())

    normalized.country = normalize_country(row.country)
    normalized.country_known = normalized.country is not None
    if row.country and row.country.strip() and not normalized.country_known:
        normalized.country = row.country.strip()        # stored raw
        normalized.flags.add("country_unrecognized")

    normalized.city = (row.city or "").strip() or None
    normalized.address = (row.address or "").strip() or None
    normalized.legal_name = clean_name(row.legal_name) if row.legal_name else None
    normalized.person_name = clean_name(row.person_name) if row.person_name else None
    normalized.person_title = clean_name(row.person_title) if row.person_title else None
    normalized.booth = (row.booth or "").strip() or None
    normalized.products_text = (row.products_text or "").strip() or None
    normalized.category = (row.category or "").strip() or None

    # linkedin / socials / profile: non-company hosts by definition
    linkedin_domain, linkedin_url, linkedin_nc = normalize_website(
        row.linkedin_url, config.non_company_hosts)
    if linkedin_nc is not None:
        normalized.linkedin_url = linkedin_nc[1]
    elif linkedin_url is not None:
        normalized.linkedin_url = linkedin_url
    for social in row.social_urls:
        _, social_url, social_nc = normalize_website(social, config.non_company_hosts)
        if social_nc is not None:
            normalized.social_urls.append(social_nc[1])
        elif social_url is not None:
            normalized.social_urls.append(social_url)
    if row.profile_url and row.profile_url.strip():
        normalized.profile_url = row.profile_url.strip()

    normalized.extra = dict(row.extra)
    return normalized
