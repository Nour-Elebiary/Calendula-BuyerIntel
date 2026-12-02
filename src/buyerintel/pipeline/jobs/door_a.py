"""Door A jobs: SOURCE_PROBE, MINE_SOURCE, EXPO_REFRESH, URL_CLASSIFY and
PROFILE_FOLLOW (04_M9 s6.2, tasks M9.3.5-M9.3.8).

The worker owns the transaction (`_execute` marks done, enqueues the
next_jobs and commits) - handlers only flush; they never commit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.pipeline.jobs._defer import catches_deferred
from buyerintel.pipeline.registry import register

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome


def _make_render():
    """The real browser render, or None without a browser stack (s7.8)."""
    from buyerintel.sources.scenarios import make_render

    return make_render()


def _make_search(session: Session):
    """The real search router (region-routed, s8.3); tests replace this."""
    from buyerintel.search.router import SearchRouter

    return SearchRouter(session)


def _make_llm(session: Session):
    """The real LLM router; tests replace this."""
    from buyerintel.llm.router import LLMRouter

    return LLMRouter(session)


@register("SOURCE_PROBE")
@catches_deferred
def source_probe(session: Session, item: WorkItem) -> JobOutcome:
    """Fetch, classify, find the list page, dry-run the ladder (s7.3);
    MINE_SOURCE as the next job when a list was found."""
    from buyerintel.db.models import Source
    from buyerintel.pipeline.worker import JobOutcome, NextJob
    from buyerintel.sources.probe import probe_source

    source = session.get(Source, item.entity_id)
    if source is None:
        raise ValueError(f"SOURCE_PROBE: source {item.entity_id} does not exist")
    report = probe_source(session, source, render=_make_render())
    next_jobs = []
    if report.mine:
        next_jobs.append(
            NextJob(
                job_type="MINE_SOURCE",
                entity_type="source",
                entity_id=source.id,
                payload={},
                priority=60,
            )
        )
    return JobOutcome(
        result={
            "ok": report.ok,
            "status": report.status,
            "error_class": report.error_class,
            "rows_found": report.rows_found,
            "strategy": report.strategy,
        },
        next_jobs=next_jobs,
    )


@register("MINE_SOURCE")
@catches_deferred
def mine_source_job(session: Session, item: WorkItem) -> JobOutcome:
    """Run the scenario ladder for real; rows into intake door='A' (s6.2).

    Payload: `{expo_id?: int, year?: int}` - an unknown expo_id is a
    ValueError (dead, s6.2)."""
    from buyerintel.db.models import Source
    from buyerintel.pipeline.worker import JobOutcome
    from buyerintel.sources.probe import mine_source

    payload = item.payload or {}
    source = session.get(Source, item.entity_id)
    if source is None:
        raise ValueError(f"MINE_SOURCE: source {item.entity_id} does not exist")
    summary = mine_source(
        session,
        source,
        expo_id=payload.get("expo_id"),
        year=payload.get("year"),
        render=_make_render(),
    )
    return JobOutcome(result=summary)


@register("EXPO_REFRESH")
@catches_deferred
def expo_refresh_job(session: Session, item: WorkItem) -> JobOutcome:
    """Re-check one expo's website (s7.6); a change (new edition year,
    changed list URL) enqueues MINE_SOURCE when the expo has a source.

    Payload: `{}`; entity: expo. An unknown expo is a ValueError (dead)."""
    from buyerintel.db.models import Expo
    from buyerintel.pipeline.worker import JobOutcome, NextJob
    from buyerintel.sources.expo_refresh import expo_refresh

    expo = session.get(Expo, item.entity_id)
    if expo is None:
        raise ValueError(f"EXPO_REFRESH: expo {item.entity_id} does not exist")
    summary = expo_refresh(session, expo)
    next_jobs = []
    if summary.get("ok") and summary.get("changes") and expo.source_id:
        next_jobs.append(
            NextJob(
                job_type="MINE_SOURCE",
                entity_type="source",
                entity_id=expo.source_id,
                payload={"expo_id": expo.id, "year": summary.get("trigger_year")},
                priority=60,
            )
        )
    return JobOutcome(result=summary, next_jobs=next_jobs)


def _priority(base: int, company) -> int:
    """s5.4: add 20 to any job for a company whose tier is 1."""
    return base + 20 if getattr(company, "tier", None) == 1 else base


@register("URL_CLASSIFY")
def url_classify_job(session: Session, item: WorkItem) -> JobOutcome:
    """Classify the company's only URL (s5.4): a company site ->
    ENRICH_LIGHT; a non-company host -> PROFILE_FOLLOW; a marketplace
    host additionally upserts a source -> SOURCE_PROBE on it.

    Payload: `{}`; entity: company. An unknown company is a ValueError."""
    from buyerintel.db.models import Company
    from buyerintel.intake.classify import classify_company_url
    from buyerintel.pipeline.worker import JobOutcome, NextJob

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"URL_CLASSIFY: company {item.entity_id} does not exist")
    route = classify_company_url(session, company)
    session.flush()
    next_jobs = []
    if route["route"] == "site_only":
        next_jobs.append(
            NextJob(
                job_type="ENRICH_LIGHT",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(50, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    elif route.get("source_id"):
        next_jobs.append(
            NextJob(
                job_type="SOURCE_PROBE",
                entity_type="source",
                entity_id=route["source_id"],
                priority=60,
            )
        )
    else:
        next_jobs.append(
            NextJob(
                job_type="PROFILE_FOLLOW",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(60, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    return JobOutcome(
        result={"ok": True, "route": route["route"], "source_id": route.get("source_id")},
        next_jobs=next_jobs,
    )


@register("PROFILE_FOLLOW")
@catches_deferred
def profile_follow_job(session: Session, item: WorkItem) -> JobOutcome:
    """s5.6: follow the company's profile page and re-feed the enriched
    row to intake (door A) - intake_rows then enqueues the router's first
    job for the NEW richness class. Failure (no profile contact, blocked
    fetch, nothing extracted -> []) routes to DOMAIN_FIND (s5.4; it
    dead-letters until M9.4.3 implements it).

    Payload: `{}`; entity: company. An unknown company is a ValueError."""
    from urllib.parse import urlsplit

    from buyerintel.db.models import Company
    from buyerintel.intake.core import intake_rows
    from buyerintel.intake.profile_follow import follow_profile
    from buyerintel.pipeline.worker import JobOutcome, NextJob

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"PROFILE_FOLLOW: company {item.entity_id} does not exist")
    rows = follow_profile(session, company, render=_make_render())
    if not rows:
        return JobOutcome(
            result={"ok": False, "rows": 0},
            next_jobs=[
                NextJob(
                    job_type="DOMAIN_FIND",
                    entity_type="company",
                    entity_id=company.id,
                    priority=_priority(60, company),
                    dedupe_key=f"company:{company.id}",
                )
            ],
        )
    source = urlsplit(rows[0].profile_url or "").hostname or "profile"
    intake_rows(session, rows, source=source, door="A")
    return JobOutcome(result={"ok": True, "rows": len(rows)})


@register("DOMAIN_FIND")
@catches_deferred
def domain_find_job(session: Session, item: WorkItem) -> JobOutcome:
    """Find the company's domain from thin data (s5.5). On accept the
    company carries the domain and ENRICH_LIGHT is enqueued; otherwise
    the best candidate is stored as a website contact point and
    `domain_unverified` is added to needs (no next job - the s5.4
    'failure after 2 tries -> SCORE' attempt tracking is not defined).

    Payload: `{}`; entity: company. An unknown company is a ValueError."""
    from buyerintel.db.models import Company
    from buyerintel.intake.domain_find import find_domain
    from buyerintel.pipeline.jobs.door_a import _priority
    from buyerintel.pipeline.worker import JobOutcome, NextJob

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"DOMAIN_FIND: company {item.entity_id} does not exist")
    result = find_domain(session, company, search=_make_search(session), llm=_make_llm(session))
    session.flush()
    next_jobs = []
    if result.accepted:
        next_jobs.append(
            NextJob(
                job_type="ENRICH_LIGHT",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(50, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    return JobOutcome(
        result={
            "ok": True,
            "accepted": result.accepted,
            "domain": result.domain,
            "score": result.score,
            "method": result.method,
            "url": result.url,
            "components": result.components,
        },
        next_jobs=next_jobs,
    )
