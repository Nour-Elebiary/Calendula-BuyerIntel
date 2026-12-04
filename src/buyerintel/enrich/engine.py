"""Progressive enrichment pipeline (spec section 6, M4 scope S0-S4 + M6 S5-S7).

Every company enters at the cheap stage and goes deeper only if promising:
  S0 ingest/normalize/dedupe check (all)
  S1 cheap pre-score from name, domain, segment keywords, country, expo type (all)
  S2 website crawl + LLM-assisted extraction + tags (pre-score >= threshold)
  S3 multi-engine search passes in local languages (Tier 3 and up)
  S4 social discovery + job-post signals + archive snapshots (Tier 2 and up)
  S5 people and decision-maker discovery (Tier 2 and up; deep for Tier 1)
  S6 archive history + shipment data + news (archive done in S4; M7 adds
     the Tier-1 shipment fetch)
  S7 paid-tool gate, Apollo/Hunter (Tier 1 only, section 12)

The pipeline is a resumable queue: work is checkpointed per company in
`enrich_checkpoint`, so a forced stop resumes at the next stage, and the
coverage meter per tier (enriched / total) is derived from the checkpoints.
It never silently samples - the queue covers every matching company.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from buyerintel.access.types import Deferred
from buyerintel.config import load_yaml
from buyerintel.db.models import (
    Company,
    CompanyAlias,
    CompanyStage,
    ContactPoint,
    EnrichCheckpoint,
    ExpoAppearance,
    Person,
)
from buyerintel.enrich.crawl import SiteCrawler, strip_tags
from buyerintel.enrich.extract import extract_site, extract_tags, regex_contacts
from buyerintel.enrich.osint import fetch_archive_snapshots, job_post_signals, store_archive
from buyerintel.enrich.social import discover_socials, store_socials
from buyerintel.enrich.verify import verify_email

STAGES = ["s0", "s1", "s2", "s3", "s4", "s5", "s6", "s7"]

# Pipeline job -> stage functions (04_M9 s6.2, task M9.4.1). PEOPLE owns s5
# on its own (with the `deep` payload), so deep skips it here.
STAGE_JOB_STAGES = {
    "light": ["s0", "s1", "s2"],
    "deep": ["s3", "s4", "s6"],
    "people": ["s5"],
    "paid": ["s7"],
}

log = logging.getLogger(__name__)

# Cheap pre-score keyword seeds (name/domain hits). Segment words for herbs.
SEGMENT_KEYWORDS = [
    "herb",
    "herbs",
    "spice",
    "spices",
    "botanical",
    "botanicals",
    "seasoning",
    "tea",
    "infusion",
    "extract",
    "ingredient",
    "food",
    "kräuter",
    "gewürz",
    "épice",
    "especias",
    "香辛料",
    "herbal",
]
IMPORTER_KEYWORDS = [
    "import",
    "export",
    "trading",
    "trade",
    "handel",
    "comercio",
    "commercio",
    "групп",
    "impex",
    "impex",
]

PERSON_KIND_MAP = {
    "email": "email",
    "phone": "phone",
    "linkedin": "linkedin",
    "facebook": "facebook",
    "instagram": "instagram",
    "tiktok": "tiktok",
    "youtube": "youtube",
    "x": "x",
    "form": "form",
    "other": "other",
}


@dataclass
class EnrichStats:
    companies: int = 0
    s1_prescored: int = 0
    s2_crawled: int = 0
    s3_searched: int = 0
    s4_signals: int = 0
    s5_people: int = 0
    s7_paid: int = 0
    skipped_prescore: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (
            f"companies={self.companies} s1={self.s1_prescored} s2={self.s2_crawled} "
            f"s3={self.s3_searched} s4={self.s4_signals} s5={self.s5_people} "
            f"s7={self.s7_paid} "
            f"skipped(prescore)={self.skipped_prescore} errors={len(self.errors)}"
        )


def prescore(company: Company, *, expo_count: int = 0) -> float:
    """S1 cheap pre-score from name, domain, keywords, country, expo type.

    Deterministic 0-10; decides whether S2 (crawl) is worth the requests.
    """
    score = 0.0
    name = (company.canonical_name or "").lower()
    domain = (company.domain or "").lower()
    text = f"{name} {domain}"
    hits = sum(1 for kw in SEGMENT_KEYWORDS if kw in text)
    score += min(3.0, hits * 1.5)
    score += 1.0 if any(kw in text for kw in IMPORTER_KEYWORDS) else 0.0
    if domain:
        score += 1.0  # has its own domain: a real business
        tld = domain.rsplit(".", 1)[-1]
        score += 0.5 if tld in ("com", "net") else 1.0  # ccTLD = local presence
    if company.country:
        score += 0.5
    score += min(2.0, expo_count * 0.5)  # expo appearances = real trader signal
    return round(min(10.0, score), 2)


def coverage(session: Session) -> list[dict]:
    """Coverage meter per tier: enriched (reached S2 or deeper) / total."""
    rows = session.execute(
        select(Company.tier, func.count(Company.id)).group_by(Company.tier)
    ).all()
    enriched_rows = session.execute(
        select(Company.tier, func.count(Company.id))
        .join(EnrichCheckpoint, EnrichCheckpoint.company_id == Company.id)
        .where(EnrichCheckpoint.stage.in_(["s2", "s3", "s4", "s5", "s6", "s7"]))
        .where(EnrichCheckpoint.status == "done")
        .group_by(Company.tier)
    ).all()
    totals = {tier: count for tier, count in rows}
    enriched = {tier: count for tier, count in enriched_rows}
    out = []
    all_tiers = {t for t in totals if t is not None} | {t for t in enriched if t is not None}
    for tier in sorted(all_tiers):
        total = totals.get(tier, 0)
        done = enriched.get(tier, 0)
        out.append(
            {
                "tier": tier,
                "enriched": done,
                "total": total,
                "coverage": round(done / total, 3) if total else 0.0,
            }
        )
    return out


# company_stage -> enrich_checkpoint stage id (the shim, s4.3/M9.4.4);
# the reverse of the 0004 backfill's mapping
_STAGE_TO_CHECKPOINT = {"light": "s2", "score": "s1", "deep": "s6", "people": "s5", "paid": "s7"}


def sync_checkpoint(session: Session, company_id: int) -> EnrichCheckpoint | None:
    """Compatibility shim (s4.3, task M9.4.4): keep `enrich_checkpoint`
    updated FROM `company_stage` so the existing coverage meters
    (`coverage()`, `buyerintel enrich-status`) stay correct while the
    pipeline jobs write company_stage. The checkpoint is no longer used
    to decide what is pending.

    Rules: the deepest DONE stage wins (light->s2, score->s1, deep->s6,
    people->s5, paid->s7); pending/skipped/failed stages never advance
    it; the stage never moves backward (a CLI-era checkpoint may be
    deeper); no checkpoint row is created until at least one stage is
    done. The row's old detail keys survive; the observed stage statuses
    are recorded under 'company_stage'.
    """
    rows = session.scalars(select(CompanyStage).where(CompanyStage.company_id == company_id)).all()
    done = [_STAGE_TO_CHECKPOINT[r.stage] for r in rows if r.status == "done"]
    if not done:
        return None
    deepest = max(done, key=STAGES.index)
    detail_map = {r.stage: r.status for r in rows}
    checkpoint = session.scalar(
        select(EnrichCheckpoint).where(EnrichCheckpoint.company_id == company_id)
    )
    if checkpoint is None:
        checkpoint = EnrichCheckpoint(company_id=company_id, stage=deepest, status="done")
        session.add(checkpoint)
    elif STAGES.index(checkpoint.stage or "s0") > STAGES.index(deepest):
        # never move backward - annotate only
        checkpoint.detail = {**(checkpoint.detail or {}), "company_stage": detail_map}
        _promote_crawl_pages(checkpoint, rows)
        session.flush()
        return checkpoint
    else:
        checkpoint.stage = deepest
        checkpoint.status = "done"
    checkpoint.detail = {**(checkpoint.detail or {}), "company_stage": detail_map}
    _promote_crawl_pages(checkpoint, rows)
    session.flush()
    return checkpoint


def _promote_crawl_pages(checkpoint: EnrichCheckpoint, stage_rows) -> None:
    """The liveness rule (04_M9 14, rule 2) reads the crawl's page count
    from this detail's `pages` key - a CLI-era key (`run_company` wrote
    it directly). The pipeline path's crawl detail lives in the light
    stage's s2 detail; promote it so a reachable, social-less site is
    never `defunct`-excluded (the gap flagged in M10.9.4). The latest
    crawl wins - the count is the crawl's size, not a depth."""
    light = next((r for r in stage_rows if r.stage == "light" and r.status == "done"), None)
    pages = ((light.detail or {}).get("s2") or {}).get("pages") if light else None
    if pages is not None:
        checkpoint.detail = {**(checkpoint.detail or {}), "pages": pages}


def mark_stage(
    session: Session, company_id: int, stage: str, status: str, detail: dict | None = None
) -> CompanyStage:
    """Upsert one `company_stage` row (04_M9 s4.3, task M9.4.1).

    Intake creates the five pending rows only for NEW companies, so
    merged companies need the get-or-create. Stage names: light, score,
    deep, people, paid; status: pending|running|done|skipped|failed.
    Every write also syncs the enrich_checkpoint shim (M9.4.4).
    """
    row = session.scalar(
        select(CompanyStage).where(
            CompanyStage.company_id == company_id, CompanyStage.stage == stage
        )
    )
    if row is None:
        row = CompanyStage(company_id=company_id, stage=stage, status=status)
        session.add(row)
    row.status = status
    row.detail = detail
    session.flush()
    sync_checkpoint(session, company_id)
    return row


_LEGAL_NAME_RE = re.compile(
    r"\b([A-ZÄÖÜ][\wäöüß&.'\- ]{1,60}?"
    r"(?:GmbH|AG|UG|KG|OHG|e\.K\.|Ltd|Limited|LLC|Inc|Corp|BV|NV|"
    r"S\.A\.|S\.r\.l\.|Oy|AB|AS|A/S))\b"
)
_TITLE_SEPARATORS = re.compile(r"\s*(?:\||·|•|::|[-–—]{1,2})\s*")
_TITLE_JUNK = {
    "home",
    "startseite",
    "welcome",
    "willkommen",
    "start",
    "homepage",
    "home page",
    "official site",
}


def _site_name_from_html(html: str) -> str | None:
    """The company name from a page: og:site_name, then <title> (the
    longest non-generic separator part), then a legal-name pattern in
    the visible text (s8.5)."""
    og = re.search(
        r"<meta[^>]+(?:property|name)=[\"']og:site_name[\"'][^>]*"
        r"content=[\"']([^\"']+)[\"']",
        html,
        re.I,
    )
    if not og:
        og = re.search(
            r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]*"
            r"(?:property|name)=[\"']og:site_name[\"']",
            html,
            re.I,
        )
    if og and og.group(1).strip():
        return og.group(1).strip()[:200]
    title = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    if title:
        parts = [p.strip() for p in _TITLE_SEPARATORS.split(title.group(1).strip()) if p.strip()]
        parts = [p for p in parts if p.casefold() not in _TITLE_JUNK]
        if parts:
            return max(parts, key=len)[:200]
    text = strip_tags(html)
    m = _LEGAL_NAME_RE.search(text)
    if m:
        return m.group(1).strip()[:200]
    return None


def fix_name_guess(
    session: Session, company: Company, *, ladder_config: dict | None = None
) -> dict | None:
    """Correct a guessed company name from its own site (s8.5, M9.4.1).

    Runs only when intake flagged the row (``extra['name_guess']`` ->
    stored in `company.attributes`) and `display_name` is still empty.
    The name source order is og:site_name, then <title>, then a
    legal-name pattern; the corrected name becomes `display_name` and
    the guessed name is kept as an alias (kind trade). Returns the
    detail dict, or None (nothing flagged / no domain / no fetch / no
    name found).
    """
    flagged = any(
        (attrs or {}).get("name_guess")
        for attrs in (company.attributes or {}).values()
        if isinstance(attrs, dict)
    )
    if not flagged or company.display_name or not company.domain:
        return None
    from buyerintel.enrich.fetch import FetchLadder

    ladder = FetchLadder(session, config=ladder_config)
    try:
        page = ladder.fetch(f"https://{company.domain}")
    except Deferred:
        raise   # 'not now' - the job handler defers (10.1, M10.5.5)
    except Exception as exc:  # noqa: BLE001 - an unfetchable site keeps the guess
        log.info("name_guess fix fetch failed for %s: %s", company.domain, exc)
        return None
    corrected = _site_name_from_html(page.html or "")
    if not corrected:
        return None
    company.display_name = corrected
    guessed = company.canonical_name
    if guessed and guessed != corrected:
        exists = session.scalar(
            select(CompanyAlias).where(
                CompanyAlias.company_id == company.id,
                CompanyAlias.alias == guessed,
                CompanyAlias.kind == "trade",
            )
        )
        if exists is None:
            session.add(CompanyAlias(company_id=company.id, alias=guessed, kind="trade"))
    return {"guessed": guessed, "corrected": corrected}


class EnrichEngine:
    """Resumable, checkpointed enrichment over the company queue."""

    def __init__(self, session: Session, *, llm=None, search=None, config: dict | None = None):
        self.session = session
        self.cfg = config or load_yaml("enrich.yaml")
        self.llm = llm  # LLMRouter or None (S2 extraction degrades)
        self.search = search  # SearchRouter or None (S3/S4 search degrades)
        self.crawler = SiteCrawler(session, config=self.cfg)
        self.stats = EnrichStats()

    # ------------------------------------------------------------ checkpoint
    def _checkpoint(self, company_id: int) -> EnrichCheckpoint:
        row = self.session.scalar(
            select(EnrichCheckpoint).where(EnrichCheckpoint.company_id == company_id)
        )
        if row is None:
            row = EnrichCheckpoint(company_id=company_id, stage="", status="pending")
            self.session.add(row)
            self.session.flush()
        return row

    def _mark_done(self, checkpoint: EnrichCheckpoint, stage: str, detail: dict) -> None:
        checkpoint.stage = stage
        checkpoint.status = "done"
        checkpoint.detail = detail
        self.session.flush()

    # ------------------------------------------------------------------ queue
    def pending_companies(
        self, *, limit: int | None = None, tiers: list[int] | None = None
    ) -> list[Company]:
        """Every company still needing work - never silently sampled.

        A checkpoint with status 'done' means the company is fully processed
        for now (either finished S4 or stopped at S1 below threshold); it does
        not re-enter the queue.
        """
        query = select(Company).order_by(Company.id)
        if tiers:
            query = query.where(Company.tier.in_(tiers))
        companies = list(self.session.scalars(query).unique().all())
        checkpoints = {
            row.company_id: row for row in self.session.scalars(select(EnrichCheckpoint)).all()
        }
        pending = []
        for company in companies:
            checkpoint = checkpoints.get(company.id)
            if (
                checkpoint is not None
                and checkpoint.status == "done"
                and self._is_complete(checkpoint)
            ):
                continue  # finished S4 or stopped at S1 by design: not pending
            pending.append(company)
        return pending[:limit] if limit else pending

    @staticmethod
    def _is_complete(checkpoint: EnrichCheckpoint) -> bool:
        """Done means finished S7 or deliberately stopped (e.g. at S1).

        A crash can leave (stage=X, status=done) with no stop marker when the
        process died between the stage commit and the next running-flip
        commit - such a company is still pending and resumes.
        """
        detail = checkpoint.detail or {}
        return checkpoint.stage == "s7" or bool(detail.get("stop"))

    def run(self, *, limit: int | None = None, tiers: list[int] | None = None) -> EnrichStats:
        companies = self.pending_companies(limit=limit, tiers=tiers)
        for company in companies:
            try:
                self.run_company(company)
                self.session.commit()
            except Exception as exc:  # noqa: BLE001 - one company never stops the queue
                self.session.rollback()
                self.stats.errors.append(f"company {company.id}: {exc}")
        return self.stats

    # ------------------------------------------------------------ per company
    def run_company(self, company: Company) -> None:
        """Run all stages for one company, resuming at its checkpoint.

        A stage may return {"stop": True} - the pipeline then records the
        checkpoint as done at that stage and goes no deeper (e.g. S1
        pre-score below threshold).
        """
        checkpoint = self._checkpoint(company.id)
        if checkpoint.status == "done" and self._is_complete(checkpoint):
            return  # fully processed (or deliberately stopped) - resumable no-op
        done = set()
        if checkpoint.status in ("done", "running") and checkpoint.stage:
            # stage=X recorded means X completed; resume at the next stage.
            done = {STAGES[i] for i in range(STAGES.index(checkpoint.stage) + 1)}
        for stage in STAGES:
            if stage in done:
                continue
            checkpoint.status = "running"
            # Commit the running-flip BEFORE the stage: a crash during the
            # stage leaves (stage=last-done, status=running) on disk, so the
            # resume knows exactly where to continue.
            self.session.commit()
            handler = getattr(self, f"_stage_{stage}")
            try:
                detail = handler(company) or {}
            except Exception:
                log.exception(
                    "enrich stage %s failed for company %s (%s)",
                    stage,
                    company.id,
                    company.canonical_name,
                )
                raise
            if detail.get("stop"):
                checkpoint.stage = stage
                checkpoint.status = "done"
                checkpoint.detail = detail
                self.session.flush()
                return
            self._mark_done(checkpoint, stage, detail)
            # Per-stage commit: a forced stop loses at most the stage in flight.
            self.session.commit()

    # ----------------------------------------------------------------- stages
    def run_stages(self, company: Company, stages: list[str]) -> dict:
        """Run the named stage functions for one company (s6.2, M9.4.1).

        `stages` holds stage ids from STAGES ("s0".."s7"); an unknown one
        raises ValueError. Returns ``{stage: detail}``; a stage that
        returns ``{"stop": True}`` ends the run (later stages are not
        executed). The checkpoint engine (`run_company`) is untouched -
        the pipeline jobs write `company_stage` instead.
        """
        for stage in stages:
            if stage not in STAGES:
                raise ValueError(f"run_stages: unknown stage {stage!r}")
        details: dict = {}
        for stage in stages:
            detail = getattr(self, f"_stage_{stage}")(company) or {}
            details[stage] = detail
            if detail.get("stop"):
                break
        return details

    def _stage_s0(self, company: Company) -> dict:
        """Ingest/normalize/dedupe sanity: domain normalized, aliases intact."""
        if company.domain:
            company.domain = (
                company.domain.lower().removeprefix("http://").removeprefix("https://").strip("/")
            )
        return {"domain": company.domain}

    def _stage_s1(self, company: Company) -> dict:
        """Cheap pre-score; decides whether S2 runs (spec section 6)."""
        expo_count = (
            self.session.scalar(
                select(func.count(ExpoAppearance.id)).where(ExpoAppearance.company_id == company.id)
            )
            or 0
        )
        score = prescore(company, expo_count=expo_count)
        company.score = score
        self.stats.s1_prescored += 1
        threshold = float((self.cfg.get("stages") or {}).get("prescore_threshold", 3.0))
        if score < threshold:
            self.stats.skipped_prescore += 1
            return {"prescore": score, "s2": "skipped_below_threshold", "stop": True}
        return {"prescore": score, "s2": "queued"}

    def _stage_s2(self, company: Company) -> dict:
        """Website crawl, extraction, tags, people and contacts (spec 12.1-12.4)."""
        self.stats.s2_crawled += 1
        detail: dict = {"tags": [], "contacts": 0, "people": 0, "pages": 0}
        if not company.domain:
            return {"skipped": "no domain"}

        crawl = self.crawler.crawl(company.domain)
        detail["pages"] = len(crawl.pages)
        detail["blocked_urls"] = crawl.failed
        if not crawl.pages:
            detail["note"] = "no page fetched"
            return detail

        all_html = "\n".join(p.html for p in crawl.pages)
        plain_text = " ".join(strip_tags(p.html) for p in crawl.pages)

        # 1. Regex contacts from raw HTML -> contact_point rows (published).
        added = self._store_contacts(company, regex_contacts(all_html))
        detail["contacts"] = added

        # 2. Tags from site text (informational).
        tags = extract_tags(plain_text, config=self.cfg)
        if tags:
            company.tags = sorted(set((company.tags or []) + tags))
        detail["tags"] = tags

        # 3. LLM structured extraction (skips gracefully without providers).
        if self.llm is not None:
            try:
                extracted = extract_site(self.session, self.llm, plain_text)
                self._store_extraction(company, extracted, all_html)
                detail["extraction"] = "ok"
            except Exception as exc:  # noqa: BLE001 - extraction never kills the stage
                detail["extraction"] = f"failed: {exc}"

        company.last_enriched = datetime.now(UTC)
        return detail

    def _store_contacts(self, company: Company, contacts: list[dict]) -> int:
        added = 0
        for contact in contacts:
            kind = PERSON_KIND_MAP.get(contact["kind"], "other")
            value = contact["value"][:512]
            existing = self.session.scalar(
                select(ContactPoint).where(
                    ContactPoint.owner_type == "company",
                    ContactPoint.owner_id == company.id,
                    ContactPoint.kind == kind,
                    ContactPoint.value == value,
                )
            )
            if existing:
                continue
            status = "published"
            confidence = 0.7
            if kind == "email":
                verdict = verify_email(value, found_on_page=True)
                status = verdict["status"]
                confidence = verdict["confidence"]
            session_contact = ContactPoint(
                owner_type="company",
                owner_id=company.id,
                kind=kind,
                value=value,
                verified_status=status,
                confidence=confidence,
            )
            self.session.add(session_contact)
            added += 1
        self.session.flush()
        return added

    def _store_extraction(self, company: Company, extracted: dict, html: str) -> None:
        """Persist people + contacts from LLM extraction (tags already done)."""
        for person in extracted.get("people") or []:
            if not person.get("full_name"):
                continue
            existing = self.session.scalar(
                select(Person).where(
                    Person.company_id == company.id, Person.full_name == person["full_name"]
                )
            )
            if existing:
                continue
            session_person = Person(
                company_id=company.id,
                full_name=person["full_name"],
                title=person.get("title"),
                confidence=0.5,
            )
            self.session.add(session_person)
            self.session.flush()
            if person.get("email"):
                verdict = verify_email(person["email"])
                self.session.add(
                    ContactPoint(
                        owner_type="person",
                        owner_id=session_person.id,
                        kind="email",
                        value=person["email"].lower(),
                        verified_status=verdict["status"],
                        confidence=verdict["confidence"],
                    )
                )
        emails = {c["value"].lower() for c in regex_contacts(html)}
        extra = [
            c
            for c in (extracted.get("contacts") or [])
            if c.get("kind") == "email" and c.get("value", "").lower() not in emails
        ]
        self._store_contacts(company, extra)
        self.session.flush()

    def _stage_s3(self, company: Company) -> dict:
        """Multi-engine search passes in local languages (spec 12 / section 8)."""
        self.stats.s3_searched += 1
        if self.search is None:
            return {"skipped": "no search router"}
        from buyerintel.search.querygen import build_company_plan

        plan = build_company_plan(
            company.canonical_name,
            country=company.country,
            domain=company.domain,
        )
        run, hits = 0, 0
        for query in plan.queries:
            try:
                results, _stats = self.search.search(
                    query.text, query_type=query.query_type, country=company.country, max_results=5
                )
            except Exception as exc:  # noqa: BLE001 - a failed query never stops the plan
                log.warning(
                    "s3 search failed for company %s, query %r: %s", company.id, query.text, exc
                )
                continue
            run += 1
            hits += len(results)
        return {
            "queries": len(plan.queries),
            "run": run,
            "results": hits,
            "languages": plan.as_dicts() and sorted({q["language"] for q in plan.as_dicts()}),
        }

    def _stage_s4(self, company: Company) -> dict:
        """Social discovery, job-post signals, archive snapshots (spec 12.5-12.7)."""
        self.stats.s4_signals += 1
        detail: dict = {"socials": 0, "job_posts": 0, "archive": 0}
        if self.search is not None:
            try:
                socials = discover_socials(
                    self.session, self.search, company.canonical_name, config=self.cfg
                )
                detail["socials"] = store_socials(self.session, company.id, socials)
            except Exception as exc:  # noqa: BLE001
                detail["socials_error"] = str(exc)
            try:
                posts = job_post_signals(
                    self.session, self.search, company.canonical_name, config=self.cfg
                )
                detail["job_posts"] = len(posts)
            except Exception as exc:  # noqa: BLE001
                detail["jobs_error"] = str(exc)
        if company.domain:
            try:
                snapshots = fetch_archive_snapshots(company.domain)
                detail["archive"] = store_archive(self.session, company.domain, snapshots)
            except Exception as exc:  # noqa: BLE001 - archive.org down is not fatal
                detail["archive_error"] = str(exc)
        return detail

    def _stage_s5(self, company: Company) -> dict:
        """People and decision-maker discovery (spec 12.6-12.8).

        Tier 2 and up; deep for Tier 1. Tier 3 skips (per section 6);
        companies with no tier yet (not scored) skip without stopping, so a
        later score-run + re-enrich picks them up.
        """
        self.stats.s5_people += 1
        tier = company.tier
        if tier is None:
            # s6.3: an unscored company must NOT be marked complete here -
            # its people stage is still pending; the checkpoint stops so a
            # later score + re-enrich picks the company up again.
            return {"stop": True, "skipped": "awaiting tier (score-run first)"}
        if tier >= 3:
            return {"stop": False, "skipped": "tier 3: S5 applies to tier 2 and up"}
        deep = tier == 1
        from buyerintel.enrich.people.discovery import discover_people

        try:
            stats = discover_people(
                self.session, self.search, company, llm=self.llm, config=self.cfg, deep=deep
            )
        except Exception as exc:  # noqa: BLE001 - discovery never kills the stage
            return {"error": str(exc)[:200]}
        return {"people_stats": stats, "deep": deep}

    def _stage_s6(self, company: Company) -> dict:
        """Archive history + shipment data + news (Tier 1).

        Archive snapshots already ran in S4 (M4 decision). M7: shipment data
        via the enabled ShipmentSources (US BOL connector; the CSV importer
        stays user-driven). Non-Tier-1 skips - S6 is Tier 1 per section 6.
        News (GDELT) lands with the market module's schedule, not per company.
        """
        tier = company.tier
        if tier is None:
            return {"skipped": "awaiting tier (score-run first)"}
        if tier != 1:
            return {"skipped": "S6 applies to Tier 1"}
        from buyerintel.shipments.base import ShipmentSource
        from buyerintel.shipments.csv_import import ImportStats  # noqa: F401 (interface parity)
        from buyerintel.shipments.us_bol import ImportYetiPublicSource

        detail: dict = {"shipments": {}}
        sources = [ImportYetiPublicSource(self.session, config=self.cfg)]
        for source in sources:
            if isinstance(source, ShipmentSource) and source.enabled():
                detail["shipments"][source.name] = source.run_for_company(company)
        return detail

    def _stage_s7(self, company: Company) -> dict:
        """Paid-tool gate (spec 12.9): Tier 1 only, credit budget enforced."""
        self.stats.s7_paid += 1
        from buyerintel.enrich.paid import PaidToolGate

        try:
            return PaidToolGate(self.session, config=self.cfg).run(company)
        except Exception as exc:  # noqa: BLE001 - a paid API down is not fatal
            return {"fired": False, "error": str(exc)[:200]}
