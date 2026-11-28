"""Run one search query and route its classified results (04_M9 s8.5 +
s6.2 SEARCH_RUN, task M9.5.7).

The classifier (search/classify.py, s8.5) is pure: it hands every result
its routing (an IntakeRow for company/marketplace, a `source_kind` for
the source classes, a `profile_name` for socials, or `drop`). This module
is the caller the s8.5 docstring names: it runs the router, classifies,
routes:

- company_site / marketplace_listing -> IntakeRow -> intake_rows(door='B')
  (intake enqueues the enrichment router jobs itself)
- expo_page / association_page / directory_listing -> upsert_source(
  discovered_via='search') - the job layer enqueues SOURCE_PROBE
- social_profile -> a `contact_point(kind='social')` on a company created
  in THIS run whose name matches the profile (s8.5); otherwise dropped
- junk / article_news / pdf -> dropped (still counted)

Every run writes one `search_run` row (engine = the engines the router
attempted, ok, result_count, classified counts, work_item_id) so the UI
can show e.g. 'Google: 9 results: 3 company sites, 2 directories, 1 expo
page, 3 junk' (s8.5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import Source

# the classes that become sources (s8.5) and the kind each maps to
SOURCE_CLASSES = {
    "expo_page": "expo",
    "association_page": "association",
    "directory_listing": "directory",
}


@dataclass
class QueryRunReport:
    """What one routed query produced."""

    results: list = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    sources: list = field(default_factory=list)  # upserted Source rows
    kept: list = field(default_factory=list)  # results routed under `keep`
    companies: int = 0  # new companies via intake
    merged: int = 0
    search_run_id: int | None = None


def _norm_name(name: str) -> str:
    return "".join(ch for ch in (name or "").lower() if ch.isalnum())


def run_query(
    session: Session,
    *,
    query: str,
    query_type: str = "general",
    country: str | None = None,
    language: str | None = None,
    engines: list[str] | None = None,
    max_results: int = 10,
    search=None,
    llm=None,
    keep: list[str] | None = None,
    work_item_id: int | None = None,
) -> QueryRunReport:
    """One query: router -> classifier -> routing (s8.5). `keep` restricts
    the routed classes (SOURCE_SEED keeps only its kind's class, s7.2);
    everything else is still counted in `search_run.classified`.

    `search` is injectable (tests use fake engines); the default is the
    real SearchRouter. `llm=None` keeps the conservative heuristic for
    ambiguous results (s8.5's LLM call is optional - DECISIONS).
    """
    from buyerintel.search.classify import classify_results, count_classes

    router = search
    if router is None:
        from buyerintel.search.router import SearchRouter

        router = SearchRouter(session)
    results, stats = router.search(
        query,
        query_type=query_type,
        country=country,
        engines=engines,
        max_results=max_results,
    )
    classes = classify_results(results, llm=llm)
    counts = count_classes(classes)

    report = QueryRunReport(results=results, counts=counts)
    if not classes:
        _record(
            session,
            query=query,
            query_type=query_type,
            country=country,
            language=language,
            stats=stats,
            results=results,
            counts=counts,
            work_item_id=work_item_id,
            report=report,
        )
        return report

    # route the classified results: collect first, then store
    intake_rows: list = []
    socials: list = []
    for row in classes:
        if keep is not None and row.name not in keep:
            continue
        if row.source_kind:
            report.kept.append(row.result)
            report.sources.append(_upsert_source(session, row, country=country))
        elif row.intake is not None:
            report.kept.append(row.result)
            intake_rows.append(row.intake)
        elif row.name == "social_profile":
            socials.append(row)

    if intake_rows:
        from buyerintel.intake.core import intake_rows as store_intake

        first_host = next(
            (r.result.url for r in classes if r.intake is not None and r.result is not None), ""
        )
        outcome = store_intake(session, intake_rows, source=first_host or "search", door="B")
        report.companies = outcome.created
        report.merged = outcome.merged
        # s8.5: a social profile attaches only to a company created in
        # THIS run - intake has stored them now
        for social in socials:
            _attach_social(session, social, intake_rows)

    _record(
        session,
        query=query,
        query_type=query_type,
        country=country,
        language=language,
        stats=stats,
        results=results,
        counts=counts,
        work_item_id=work_item_id,
        report=report,
    )
    return report


def _upsert_source(session: Session, row, *, country) -> Source:
    from buyerintel.sources.registry import upsert_source

    return upsert_source(
        session,
        row.result.url,
        kind=row.source_kind or SOURCE_CLASSES.get(row.name),
        name=(row.result.title or None),
        country=country,
        discovered_via="search",
    )


def _attach_social(session: Session, row, intake_rows_list: list) -> None:
    """s8.5: attach as contact_point(kind='social') ONLY when the profile
    name matches a company created in this run; otherwise dropped. The
    company lookup uses the SAME name normalization intake applied."""
    from sqlalchemy import select

    from buyerintel.db.models import Company, ContactPoint
    from buyerintel.intake.normalize import normalize_name

    profile = _norm_name(row.profile_name or "")
    if not profile:
        return
    company = None
    for intake in intake_rows_list:
        norm = _norm_name(intake.name or "")
        if norm and (norm in profile or profile in norm):
            company = session.scalar(
                select(Company).where(Company.canonical_name == normalize_name(intake.name))
            )
            if company is not None:
                break
    if company is None or row.result is None:
        return
    existing = session.scalar(
        select(ContactPoint).where(
            ContactPoint.owner_type == "company",
            ContactPoint.owner_id == company.id,
            ContactPoint.kind == "social",
            ContactPoint.value == row.result.url,
        )
    )
    if existing is not None:
        return
    session.add(
        ContactPoint(
            owner_type="company",
            owner_id=company.id,
            kind="social",
            value=row.result.url,
            source_url=row.result.url,
            verified_status="published",
            confidence=0.5,
        )
    )


def _record(
    session: Session,
    *,
    query,
    query_type,
    country,
    language,
    stats,
    results,
    counts,
    work_item_id,
    report,
) -> None:
    from datetime import UTC, datetime

    from buyerintel.db.models import SearchRun

    run = SearchRun(
        engine=",".join(stats.used) or "none",
        query=query,
        query_type=query_type,
        country=country,
        language=language,
        started_at=datetime.now(UTC),
        ok=bool(results),
        result_count=len(results),
        classified=counts or None,
        work_item_id=work_item_id,
    )
    session.add(run)
    session.flush()
    report.search_run_id = run.id
