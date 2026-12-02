"""DOMAIN_FIND for thin data (04_M9 s5.5, task M9.4.3).

`find_domain(session, company, *, search, llm, config) -> DomainResult`:

1. queries from the display name (+ legal name variant), stop early when
   a candidate reaches the accept threshold;
2. up to `max_candidates` results per query, non-company hosts dropped,
   reduced to registrable domains;
3. each candidate scored (sum, cap 1.0) from name similarity, title
   token coverage, snippet location, ccTLD, multi-source sightings,
   rank and phone/address fragments;
4. the top two candidates verified by fetching the homepage;
5. decision: >= accept -> accept; >= review -> one LLM tie-break;
   below review (or on any LLM error) -> the best candidate is stored
   as a `contact_point(kind='website')` and `domain_unverified` is
   added to `needs`.

A directory, marketplace or social host is NEVER accepted, and an
existing domain is NEVER overwritten (the function returns early).
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from buyerintel.access.types import Deferred
from buyerintel.db.models import ContactPoint, ExpoAppearance
from buyerintel.discover import domain_of
from buyerintel.enrich.crawl import strip_tags
from buyerintel.intake.config import load_intake_config

log = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-zäöüß0-9]+")
_NON_DIGIT_RE = re.compile(r"\D+")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_H1_RE = re.compile(r"<h1[^>]*>(.*?)</h1>", re.I | re.S)

# name tokens that carry no company identity (dropped before matching)
_LEGAL_SUFFIXES = {
    "gmbh",
    "mbh",
    "ag",
    "ug",
    "kg",
    "ohg",
    "e.k.",
    "ltd",
    "limited",
    "llc",
    "inc",
    "corp",
    "co",
    "nv",
    "bv",
    "sa",
    "srl",
    "oy",
    "ab",
    "as",
}


@dataclass
class DomainResult:
    """Score components for the job result (s5.5 item 6)."""

    domain: str | None
    score: float
    accepted: bool
    method: str  # accept | llm | llm_rejected | llm_error | below_review \
    #             | no_candidates | domain_exists
    url: str | None = None
    components: dict = field(default_factory=dict)


def _tokens(name: str | None) -> list[str]:
    return [t for t in _TOKEN_RE.findall((name or "").lower()) if t not in _LEGAL_SUFFIXES]


def _domain_label(domain: str) -> str:
    return domain.rsplit(".", 1)[0]


def _token_coverage(tokens: list[str], text: str | None) -> float:
    if not tokens:
        return 0.0
    text = (text or "").lower()
    return sum(1 for t in tokens if t in text) / len(tokens)


def _cc_tld(country: str | None) -> str | None:
    if not country:
        return None
    from buyerintel.intake.normalize import country_to_iso2

    iso2 = country_to_iso2(country)
    return iso2.lower() if iso2 else None


def _company_fragments(session: Session, company) -> tuple[list[str], list[str]]:
    """(phone digit fragments, street tokens) from the stored row."""
    phones = session.scalars(
        select(ContactPoint.value).where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == company.id,
            ContactPoint.kind == "phone",
        )
    ).all()
    fragments = []
    for phone in phones:
        digits = _NON_DIGIT_RE.sub("", phone or "")
        if len(digits) >= 6:
            fragments.append(digits[-6:])
    street = []
    for token in _TOKEN_RE.findall((company.address or "").lower()):
        if len(token) >= 4 and not token.isdigit():
            street.append(token)
    return fragments, street[:1]


def _queries(session: Session, company) -> list[str]:
    """s5.5 item 1; a missing city degrades query 2 to name + country."""
    name = company.display_name or company.canonical_name
    country = company.country or ""
    queries = [f'"{name}" {country} official website'.strip()]
    if company.city:
        queries.append(f'"{name}" {company.city} {country}'.strip())
    else:
        queries.append(f'"{name}" {country}'.strip())
    hint = session.scalar(
        select(ExpoAppearance.listed_products).where(
            ExpoAppearance.company_id == company.id, ExpoAppearance.listed_products.is_not(None)
        )
    )
    terms: list[str] = []
    if hint and hint.strip():
        from buyerintel.search.querygen import product_terms

        first = hint.split(",")[0].strip()
        terms = [t for t, _lang in product_terms(session, first) if t][:3]
    if terms:
        queries.append(f'"{name}" {" ".join(terms)}')
    else:
        queries.append(f'"{name}" herbs spices')
    legal = company.legal_name
    if legal and legal.strip() and _tokens(legal) != _tokens(name):
        queries.append(f'"{legal}" {country} official website'.strip())
    return queries


def _score_sighting(
    company,
    tokens: list[str],
    normalized_name: str,
    cc_tld: str | None,
    phone_fragments: list[str],
    street_token: str | None,
    result,
    rank: int,
    label: str,
    domain: str,
) -> dict:
    """Score components for ONE sighting of a candidate (s5.5 item 3)."""
    from rapidfuzz import fuzz

    components: dict = {}
    components["name_label"] = round(fuzz.partial_ratio(normalized_name, label) / 100 * 0.35, 4)
    components["title_tokens"] = 0.20 if _token_coverage(tokens, result.title) >= 0.6 else 0.0
    snippet = (result.snippet or "").lower()
    loc = bool(
        (company.city and company.city.lower() in snippet)
        or (company.country and company.country.lower() in snippet)
    )
    components["snippet_location"] = 0.10 if loc else 0.0
    tld = domain.rsplit(".", 1)[-1]
    tld_ok = (cc_tld is not None and tld == cc_tld) or tld == "com"
    components["tld"] = 0.05 if tld_ok else 0.0
    phone_hit = any(f in _NON_DIGIT_RE.sub("", snippet) for f in phone_fragments)
    street_hit = bool(street_token and street_token in snippet)
    components["phone_address"] = 0.10 if (phone_hit or street_hit) else 0.0
    components["rank"] = round(min(0.10, max(0, (6 - rank)) * 0.02), 4)
    return components


def _verify_page(
    company, tokens: list[str], phone_fragments: list[str], street_token: str | None, html: str
) -> dict:
    """s5.5 item 4: what the homepage fetch adds (never subtracts)."""
    components: dict = {"fetched": True}
    text = strip_tags(html)
    title = _TITLE_RE.search(html)
    h1 = _H1_RE.search(html)
    head = (title.group(1) if title else "") + " " + (h1.group(1) if h1 else "")
    components["head_tokens"] = 0.15 if _token_coverage(tokens, head) >= 0.6 else 0.0
    digits = _NON_DIGIT_RE.sub("", text)
    hit = any(f in digits for f in phone_fragments) or (
        street_token and street_token in text.lower()
    )
    components["page_phone_address"] = 0.20 if hit else 0.0
    legal = (company.legal_name or "").strip().lower()
    components["legal_name"] = 0.10 if legal and legal in text.lower() else 0.0
    return components


def find_domain(session: Session, company, *, search, llm, config=None) -> DomainResult:
    """s5.5. Returns a DomainResult; on accept the company carries the
    domain, otherwise the best candidate is kept as a website contact."""
    cfg = config or load_intake_config()
    thresholds = cfg.domain_find
    if company.domain:
        # s5.5 item 7: never overwrite an existing non-empty domain
        return DomainResult(
            domain=company.domain, score=0.0, accepted=False, method="domain_exists"
        )

    name = company.display_name or company.canonical_name
    tokens = _tokens(name)
    normalized_name = " ".join(tokens)
    cc_tld = _cc_tld(company.country)
    phone_fragments, street_tokens = _company_fragments(session, company)
    street_token = street_tokens[0] if street_tokens else None

    candidates: dict[str, dict] = {}
    accept = float(thresholds.accept)

    def _best() -> tuple[str | None, float]:
        best_domain, best_score = None, -1.0
        for domain, cand in candidates.items():
            if cand["score"] > best_score:
                best_domain, best_score = domain, cand["score"]
        return best_domain, max(best_score, 0.0)

    for query in _queries(session, company):
        try:
            results, _stats = search.search(
                query,
                query_type="general",
                country=company.country,
                max_results=int(thresholds.max_candidates),
            )
        except Exception as exc:  # noqa: BLE001 - a failed query never stops
            log.warning("domain find search failed for %s: %s", query, exc)
            continue
        for rank, result in enumerate(results, start=1):
            url = result.url or ""
            if not url:
                continue
            domain = domain_of(url)
            if not domain or domain in set(cfg.non_company_hosts):
                continue  # s5.5 item 2 / item 7
            label = _domain_label(domain)
            components = _score_sighting(
                company,
                tokens,
                normalized_name,
                cc_tld,
                phone_fragments,
                street_token,
                result,
                rank,
                label,
                domain,
            )
            cand = candidates.setdefault(
                domain,
                {
                    "url": url,
                    "title": result.title,
                    "snippet": result.snippet,
                    "engines": set(),
                    "queries": set(),
                    "score": 0.0,
                    "components": {},
                },
            )
            cand["engines"].add(getattr(result, "engine", "") or "")
            cand["queries"].add(query)
            score = sum(components.values())
            if score > cand["score"]:
                cand["score"] = score
                cand["url"] = url
                cand["title"] = result.title
                cand["components"] = components
        # s5.5 item 1: stop early when a candidate reaches accept
        _best_domain, best_score = _best()
        if best_score >= accept:
            break

    if not candidates:
        _needs_add_unverified(session, company)
        return DomainResult(domain=None, score=0.0, accepted=False, method="no_candidates")

    # multi-source bonus (two engines or two queries), then the cap
    for cand in candidates.values():
        if len(cand["engines"]) >= 2 or len(cand["queries"]) >= 2:
            cand["components"]["multi_source"] = 0.10
            cand["score"] += 0.10
        cand["score"] = round(min(1.0, cand["score"]), 4)

    ranked = sorted(candidates.items(), key=lambda kv: -kv[1]["score"])
    # s5.5 item 4: verify the top two candidates (failures add nothing)
    from buyerintel.enrich.fetch import FetchLadder

    ladder = FetchLadder(session)
    for domain, cand in ranked[:2]:
        try:
            page = ladder.fetch(f"https://{domain}")
        except Deferred:
            raise   # 'not now' - the job handler defers (10.1, M10.5.5)
        except Exception as exc:  # noqa: BLE001 - a fetch failure adds nothing
            log.info("domain find verify fetch failed for %s: %s", domain, exc)
            continue
        extra = _verify_page(company, tokens, phone_fragments, street_token, page.html or "")
        cand["page_text"] = strip_tags(page.html or "")[:600]
        cand["components"].update({f"verify_{k}": v for k, v in extra.items()})
        bonus = extra["head_tokens"] + extra["page_phone_address"] + extra["legal_name"]
        cand["score"] = round(min(1.0, cand["score"] + bonus), 4)
        ranked = sorted(candidates.items(), key=lambda kv: -kv[1]["score"])

    best_domain, best = ranked[0][0], ranked[0][1]
    if best_domain in set(cfg.non_company_hosts):  # item 7, defense in depth
        _needs_add_unverified(session, company)
        return DomainResult(
            domain=None,
            score=best["score"],
            accepted=False,
            method="below_review",
            url=best["url"],
            components=best["components"],
        )

    if best["score"] >= accept:
        return _accept(session, company, best_domain, best)
    if best["score"] >= float(thresholds.review):
        ok, method = _llm_decide(llm, company, best, thresholds)
        if ok:
            return _accept(session, company, best_domain, best, method)
        _store_website_contact(session, company, best["url"], best["score"])
        _needs_add_unverified(session, company)
        return DomainResult(
            domain=None,
            score=best["score"],
            accepted=False,
            method=method,
            url=best["url"],
            components=best["components"],
        )
    _store_website_contact(session, company, best["url"], best["score"])
    _needs_add_unverified(session, company)
    return DomainResult(
        domain=None,
        score=best["score"],
        accepted=False,
        method="below_review",
        url=best["url"],
        components=best["components"],
    )


def _accept(
    session: Session, company, domain: str, best: dict, method: str = "accept"
) -> DomainResult:
    """s5.5 item 6: set domain + website_url, drop the need."""
    company.domain = domain
    company.website_url = f"https://{domain}"
    needs = list(company.needs or [])
    if "domain" in needs:
        needs.remove("domain")
        company.needs = needs
    return DomainResult(
        domain=domain,
        score=best["score"],
        accepted=True,
        method=method,
        url=best["url"],
        components=best["components"],
    )


def _store_website_contact(session: Session, company, url: str, score: float) -> None:
    """s5.5 item 5: keep the best candidate as a website contact point."""
    if not url:
        return
    exists = session.scalar(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == company.id,
            ContactPoint.kind == "website",
            ContactPoint.value == url,
        )
    )
    if exists is None:
        session.add(
            ContactPoint(
                owner_type="company",
                owner_id=company.id,
                kind="website",
                value=url,
                confidence=round(float(score), 4),
            )
        )


def _needs_add_unverified(session: Session, company) -> None:
    needs = list(company.needs or [])
    if "domain_unverified" not in needs:
        needs.append("domain_unverified")
        company.needs = needs


def _llm_decide(llm, company, best: dict, thresholds) -> tuple[bool, str]:
    """s5.5 item 5: ONE judging call for the review band."""
    from buyerintel.enrich.crawl import strip_tags as _strip

    prompt = (
        f"Company: {company.display_name or company.canonical_name} "
        f"({company.country or '?'}, {company.city or '?'})\n"
        f"Candidate website: {best['url']}\n"
        f"Page title: {best.get('title') or ''}\n"
        f"Excerpt: {(_strip(best.get('page_text') or ''))[:600]}"
    )
    try:
        answer = llm.complete_json(
            prompt,
            schema={"same_company": bool, "confidence": float, "reason": str},
            task="judging",
            data_class="public",
        )
    except Exception as exc:  # noqa: BLE001 - an LLM error never accepts
        log.info("domain find llm error: %s", exc)
        return False, "llm_error"
    if (answer or {}).get("same_company") is True and float(
        (answer or {}).get("confidence") or 0
    ) >= float(thresholds.llm_min_confidence):
        return True, "llm"
    return False, "llm_rejected"
