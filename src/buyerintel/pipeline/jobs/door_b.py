"""Door B jobs: SEARCH_RUN and SOURCE_SEED (04_M9 s6.2 + s7.2 methods 2
and 4 + s8.5, task M9.5.7).

The worker owns the transaction (`_execute` marks done, enqueues the
next_jobs and commits) - handlers only flush; they never commit.

SEARCH_RUN payload: `{query: str, engines?: [str], country?: str,
language?: str, query_type?: str}`. A missing `query` raises ValueError
(dead, s6.2). The run's classified counts go to `search_run.classified`
(s8.5); companies route to intake (which enqueues the enrichment jobs),
source classes get a SOURCE_PROBE job each.

SOURCE_SEED payload: `{kind: 'expo' | 'directory' | 'association',
country?: str, query?: str}`. With a query: one find_sources query,
keeping only the kind's result class (s7.2). Without: the calendar sweep
(s7.2 method 4) - planner queries per target country and product family
(the product terms come from the ontology; a country must be given in the
payload or the sweep is a truthful no-op - no country list is configured
anywhere, DECISIONS).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.pipeline.jobs._defer import catches_deferred
from buyerintel.pipeline.registry import register
from buyerintel.search.run_query import SOURCE_CLASSES

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome

# s7.2 kinds -> the s8.5 class each keeps
KIND_TO_CLASS = {
    "expo": "expo_page",
    "directory": "directory_listing",
    "association": "association_page",
}


def _make_search(session: Session):
    """The real search router (region-routed, s8.3); tests replace this."""
    from buyerintel.search.router import SearchRouter

    return SearchRouter(session)


def _product_terms(session: Session) -> list[str]:
    """The ontology's product common names (s7.2 method 4: one query per
    target country and product family; never a hard-coded list, s8.4)."""
    from buyerintel.ontology import load_index

    return sorted(load_index(session))


@register("SEARCH_RUN")
@catches_deferred
def search_run_job(session: Session, item: WorkItem) -> JobOutcome:
    """Door B: one query on the routed engines, classified, routed
    (s6.2); the acceptance flow of task M9.5.7."""
    from buyerintel.pipeline.worker import JobOutcome, NextJob
    from buyerintel.search.run_query import run_query

    payload = item.payload or {}
    query = (payload.get("query") or "").strip()
    if not query:
        raise ValueError("SEARCH_RUN: payload requires a non-empty 'query'")
    report = run_query(
        session,
        query=query,
        query_type=payload.get("query_type") or "general",
        country=payload.get("country"),
        language=payload.get("language"),
        engines=payload.get("engines"),
        work_item_id=item.id,
        search=_make_search(session),
    )
    session.flush()
    next_jobs = [
        NextJob(job_type="SOURCE_PROBE", entity_type="source", entity_id=source.id, priority=60)
        for source in report.sources
    ]
    return JobOutcome(
        result={
            "ok": bool(report.results),
            "results": len(report.results),
            "classified": report.counts,
            "companies": report.companies,
            "sources": len(report.sources),
        },
        next_jobs=next_jobs,
    )


@register("SOURCE_SEED")
@catches_deferred
def source_seed_job(session: Session, item: WorkItem) -> JobOutcome:
    """s7.2 method 2 (with a query) and method 4 (the calendar sweep).
    Only the requested kind's result class becomes a source (s7.2 method
    4: 'keeps only classes expo_page'; conservative for the other kinds
    too - DECISIONS)."""
    from buyerintel.pipeline.worker import JobOutcome, NextJob
    from buyerintel.search.run_query import run_query

    payload = item.payload or {}
    kind = payload.get("kind")
    if kind not in KIND_TO_CLASS:
        raise ValueError(
            f"SOURCE_SEED: payload requires kind in {sorted(KIND_TO_CLASS)}, got {kind!r}"
        )
    keep = [KIND_TO_CLASS[kind]]
    country = payload.get("country")
    query = (payload.get("query") or "").strip()

    if query:
        queries = [query]
    elif country:
        # the calendar sweep (method 4): planner queries of purpose
        # find_sources for the target country and product families
        from buyerintel.search.planner import plan_queries

        queries = [
            eq.text
            for eq in plan_queries(
                country=country,
                product_terms=_product_terms(session),
                purpose="find_sources",
            )
        ]
    else:
        return JobOutcome(
            result={
                "ok": True,
                "summary": "no query and no target country configured "
                "(s7.2 method 4 needs a country) - nothing run",
                "queries": 0,
            }
        )

    total_sources: list = []
    counts: dict[str, int] = {}
    for text in queries:
        report = run_query(
            session,
            query=text,
            query_type="find_sources",
            country=country,
            keep=keep,
            work_item_id=item.id,
            search=_make_search(session),
        )
        total_sources.extend(report.sources)
        for name, n in report.counts.items():
            counts[name] = counts.get(name, 0) + n
    session.flush()
    next_jobs = [
        NextJob(job_type="SOURCE_PROBE", entity_type="source", entity_id=source.id, priority=60)
        for source in total_sources
    ]
    return JobOutcome(
        result={
            "ok": True,
            "kind": kind,
            "queries": len(queries),
            "classified": counts,
            "sources": len(total_sources),
        },
        next_jobs=next_jobs,
    )


# keep the import reference alive for readers (the kind->class mapping is
# the s7.2/s8.5 join; SOURCE_CLASSES documents the classifier's side)
assert set(KIND_TO_CLASS.values()) == set(SOURCE_CLASSES)
