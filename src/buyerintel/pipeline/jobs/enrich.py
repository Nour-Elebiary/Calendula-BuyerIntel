"""Enrichment and scoring jobs: ENRICH_LIGHT, ENRICH_DEEP, PEOPLE,
PAID_GATE and SCORE (04_M9 s6.2 + s6.3, task M9.4.1 / M9.4.2).

Each job runs the mapped stage functions for one company via
`EnrichEngine.run_stages` and writes its `company_stage` row; SCORE
wraps the existing rule chain. The worker owns the transaction -
handlers only flush; they never commit.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.pipeline.jobs._defer import catches_deferred
from buyerintel.pipeline.registry import register

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome


def _make_engine(session: Session):
    """The real engine (LLM + search routers); tests replace this."""
    from buyerintel.enrich.engine import EnrichEngine
    from buyerintel.llm.router import LLMRouter
    from buyerintel.search.router import SearchRouter

    return EnrichEngine(session, llm=LLMRouter(session), search=SearchRouter(session))


@register("ENRICH_LIGHT")
@catches_deferred
def enrich_light_job(session: Session, item: WorkItem) -> JobOutcome:
    """Stage functions s0, s1, s2 (s6.2): normalize, pre-score, website
    crawl and extraction, contacts. Also fixes `name_guess` names (s8.5)
    and recomputes `needs`. Next: SCORE.

    Payload: `{}`; entity: company. An unknown company is a ValueError."""
    from buyerintel.db.models import Company
    from buyerintel.enrich.engine import STAGE_JOB_STAGES, fix_name_guess, mark_stage
    from buyerintel.pipeline.jobs.door_a import _priority
    from buyerintel.pipeline.worker import JobOutcome, NextJob

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"ENRICH_LIGHT: company {item.entity_id} does not exist")
    engine = _make_engine(session)
    details = engine.run_stages(company, STAGE_JOB_STAGES["light"])
    name_fix = fix_name_guess(session, company)
    _set_needs(session, company)

    detail = dict(details)
    if name_fix:
        detail["name_fix"] = name_fix
    mark_stage(session, company.id, "light", "done", detail=detail)
    return JobOutcome(
        result={"ok": True, "stages": details, "name_fix": name_fix},
        next_jobs=[
            NextJob(
                job_type="SCORE",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(70, company),
                dedupe_key=f"company:{company.id}",
            )
        ],
    )


def _holehe_check(email: str, **kw) -> dict:
    """The holehe sweep's seam (monkeypatched in the tests; the real
    call is ~120 outbound requests per email - never in the suite)."""
    from buyerintel.enrich.holehe_check import check_email_services

    return check_email_services(email, **kw)


def _holehe_cfg() -> dict:
    from buyerintel.config import load_yaml

    return ((load_yaml("enrich.yaml") or {}).get("osint") or {}).get(
        "holehe") or {}


def _holehe_limit() -> int:
    cfg = _holehe_cfg()
    if not cfg.get("enabled", True):
        return 0
    return int(cfg.get("emails_per_run", 3))


def _holehe_sweep(session: Session, company) -> dict | None:
    """The holehe email-registration sweep (the owner's override
    2026-12-04): the company's UNVERIFIED emails (unverified /
    pattern-guessed only - published/verified need no evidence), capped
    by emails_per_run (a budget guard for the ~120-requests-per-email
    cost, NOT a cap on one email's check). A `registered` hit raises
    the contact's confidence; a miss changes NOTHING. Returns None
    when there was nothing to check (no rows spent)."""
    from sqlalchemy import select

    from buyerintel.db.models import ContactPoint
    from buyerintel.enrich.holehe_check import apply_registration_evidence

    limit = _holehe_limit()
    if limit <= 0:
        return None
    candidates = session.scalars(
        select(ContactPoint)
        .where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == company.id,
            ContactPoint.kind == "email",
            ContactPoint.verified_status.in_(["unverified", "pattern-guessed"]),
        )
        .order_by(ContactPoint.confidence.asc(), ContactPoint.id.asc())
    ).all()
    if not candidates:
        return None
    checked, updated, exists_on, missing = 0, 0, set(), 0
    for contact in candidates[:limit]:
        summary = _holehe_check(contact.value)
        checked += 1
        if summary.get("missing_package"):
            missing += 1
            continue
        updated += apply_registration_evidence(session, company, summary,
                                               [contact])
        exists_on.update(summary.get("exists_on") or [])
    return {"emails_checked": checked, "contacts_registered": updated,
            "services": sorted(exists_on)[:12],
            "missing_package": missing}


def _set_needs(session: Session, company) -> None:
    """Recompute `company.needs` from the current stored state (s5.4)."""
    from sqlalchemy import select

    from buyerintel.db.models import ContactPoint
    from buyerintel.intake.classify import compute_needs

    kinds = set(
        session.scalars(
            select(ContactPoint.kind).where(
                ContactPoint.owner_type == "company", ContactPoint.owner_id == company.id
            )
        ).all()
    )
    needs = compute_needs(
        has_domain=bool(company.domain),
        has_contacts=bool(kinds & {"email", "phone"}),
        country_known=bool(company.country),
        country_present=bool(company.country),
        domain_from_email=False,  # cannot be re-derived later
        profile="profile" in kinds,
    )
    company.needs = needs or None


@register("ENRICH_DEEP")
@catches_deferred
def enrich_deep_job(session: Session, item: WorkItem) -> JobOutcome:
    """Stage functions s3, s4, s6 (s6.2): search passes, social/job/archive
    signals, shipments. Then the holehe email-registration sweep (the
    owner's override 2026-12-04) on the company's UNVERIFIED emails -
    a `registered` hit raises the contact's confidence (a real
    verification signal; a miss changes nothing).

    Next: `SCORE` again IF new evidence changed the profile text - the
    change signal is not defined yet, so no next job here (the M9.4.2
    tier flow re-scores on tier change).

    Payload: `{}`; entity: company. An unknown company is a ValueError -> dead."""
    from buyerintel.db.models import Company
    from buyerintel.enrich.engine import STAGE_JOB_STAGES, mark_stage
    from buyerintel.pipeline.worker import JobOutcome

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"ENRICH_DEEP: company {item.entity_id} does not exist")
    engine = _make_engine(session)
    details = engine.run_stages(company, STAGE_JOB_STAGES["deep"])
    osint = _holehe_sweep(session, company)
    if osint is not None:
        details["osint"] = osint
    mark_stage(session, company.id, "deep", "done", detail=details)
    return JobOutcome(result={"ok": True, "stages": details})


@register("PEOPLE")
@catches_deferred
def people_job(session: Session, item: WorkItem) -> JobOutcome:
    """People and decision-maker discovery (s6.2):
    `discover_people(session, search, company, llm, config, deep)`.

    Payload: `{deep: bool}` (payload keys are exact - a missing key is a
    ValueError -> dead). Tier 3 or no tier: `company_stage(people)`
    becomes `skipped` with detail 'tier 3' and nothing is enqueued
    (s6.3). Next: SCORE (people count is a scoring signal) and PAID_GATE
    for tier 1."""
    from buyerintel.db.models import Company
    from buyerintel.enrich.engine import mark_stage
    from buyerintel.pipeline.jobs.door_a import _priority
    from buyerintel.pipeline.worker import JobOutcome, NextJob

    payload = item.payload or {}
    if "deep" not in payload:
        raise ValueError("PEOPLE: missing required payload key 'deep'")
    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"PEOPLE: company {item.entity_id} does not exist")

    tier = company.tier
    if tier is None or tier >= 3:
        mark_stage(session, company.id, "people", "skipped", detail={"reason": "tier 3"})
        return JobOutcome(result={"ok": True, "skipped": "tier 3"})

    engine = _make_engine(session)
    from buyerintel.enrich.people.discovery import discover_people

    try:
        stats = discover_people(
            session,
            engine.search,
            company,
            llm=engine.llm,
            config=engine.cfg,
            deep=bool(payload["deep"]),
        )
        detail = {"people_stats": stats, "deep": bool(payload["deep"])}
    except Exception as exc:  # noqa: BLE001 - discovery never kills the stage
        detail = {"error": str(exc)[:200]}
    mark_stage(session, company.id, "people", "done", detail=detail)

    next_jobs = [
        NextJob(
            job_type="SCORE",
            entity_type="company",
            entity_id=company.id,
            priority=_priority(70, company),
            dedupe_key=f"company:{company.id}",
        )
    ]
    if tier == 1:
        next_jobs.append(
            NextJob(
                job_type="PAID_GATE",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(50, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    return JobOutcome(result={"ok": True, "deep": bool(payload["deep"])}, next_jobs=next_jobs)


@register("PAID_GATE")
def paid_gate_job(session: Session, item: WorkItem) -> JobOutcome:
    """Existing stage s7 logic and budget checks, unchanged (s6.2).

    Payload: `{}`; entity: company. An unknown company is a ValueError."""
    from buyerintel.db.models import Company
    from buyerintel.enrich.engine import STAGE_JOB_STAGES, mark_stage
    from buyerintel.pipeline.worker import JobOutcome

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"PAID_GATE: company {item.entity_id} does not exist")
    engine = _make_engine(session)
    details = engine.run_stages(company, STAGE_JOB_STAGES["paid"])
    mark_stage(session, company.id, "paid", "done", detail=details)
    return JobOutcome(result={"ok": True, "stages": details})


def _load_context(session: Session):
    """The rule-chain context (mirrors `buyerintel score-run`: LLMRouter);
    tests replace this seam."""
    from buyerintel.llm.router import LLMRouter
    from buyerintel.score import rules as score_rules

    return score_rules.load_context(llm=LLMRouter(session))


def _stage_status(session: Session, company_id: int, stage: str) -> str | None:
    from sqlalchemy import select

    from buyerintel.db.models import CompanyStage

    return session.scalar(
        select(CompanyStage.status).where(
            CompanyStage.company_id == company_id, CompanyStage.stage == stage
        )
    )


@register("SCORE")
def score_job(session: Session, item: WorkItem) -> JobOutcome:
    """Runs the existing rule chain for one company (s6.2, M9.4.2 - the
    code behind `buyerintel score-run`, reused) and writes `company.tier`.

    Next (s6.2 + s6.3): `ENRICH_DEEP` for any tier whose deep stage is
    not done; `PEOPLE` (payload `deep` true for tier 1) for tiers 1-2
    whose people stage is not done - a `skipped` people stage re-enters
    the queue on promotion (a tier change re-queues the stages the new
    tier unlocks). Done stages are never re-enqueued.

    Payload: `{reason?: str}`; entity: company. An unknown company is a
    ValueError."""
    from buyerintel.db.models import Company
    from buyerintel.enrich.engine import mark_stage
    from buyerintel.pipeline.jobs.door_a import _priority
    from buyerintel.pipeline.worker import JobOutcome, NextJob
    from buyerintel.score import rules as score_rules

    company = session.get(Company, item.entity_id)
    if company is None:
        raise ValueError(f"SCORE: company {item.entity_id} does not exist")
    old_tier = company.tier
    ctx = _load_context(session)
    result = score_rules.run_rule_chain(session, company, ctx)
    tier = company.tier

    detail: dict = {
        "rule": result.name,
        "verdict": result.verdict,
        "state": result.state,
        "reason": result.reason,
        "score": company.score,
        "tier": tier,
        "previous_tier": old_tier,
        "tier_changed": old_tier != tier,
    }
    reason = (item.payload or {}).get("reason")
    if reason:
        detail["reason_requested"] = reason
    mark_stage(session, company.id, "score", "done", detail=detail)

    next_jobs = []
    deep_status = _stage_status(session, company.id, "deep")
    people_status = _stage_status(session, company.id, "people")
    if tier is not None and deep_status in ("pending", "failed"):
        next_jobs.append(
            NextJob(
                job_type="ENRICH_DEEP",
                entity_type="company",
                entity_id=company.id,
                priority=_priority(40, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    if tier in (1, 2) and people_status in ("pending", "failed", "skipped"):
        next_jobs.append(
            NextJob(
                job_type="PEOPLE",
                entity_type="company",
                entity_id=company.id,
                payload={"deep": tier == 1},
                priority=_priority(45, company),
                dedupe_key=f"company:{company.id}",
            )
        )
    return JobOutcome(
        result={
            "ok": True,
            "state": result.state,
            "score": company.score,
            "tier": tier,
            "tier_changed": old_tier != tier,
        },
        next_jobs=next_jobs,
    )
