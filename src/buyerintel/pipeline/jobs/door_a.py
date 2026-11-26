"""Door A jobs: SOURCE_PROBE and MINE_SOURCE (04_M9 s6.2, task M9.3.5).

The worker owns the transaction (`_execute` marks done, enqueues the
next_jobs and commits) - handlers only flush; they never commit.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.pipeline.registry import register

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome


def _make_render():
    """The real browser render, or None without a browser stack (s7.8)."""
    from buyerintel.sources.scenarios import make_render

    return make_render()


@register("SOURCE_PROBE")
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
        next_jobs.append(NextJob(
            job_type="MINE_SOURCE", entity_type="source",
            entity_id=source.id, payload={}, priority=60))
    return JobOutcome(
        result={"ok": report.ok, "status": report.status,
                "error_class": report.error_class,
                "rows_found": report.rows_found,
                "strategy": report.strategy},
        next_jobs=next_jobs)


@register("MINE_SOURCE")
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
        session, source, expo_id=payload.get("expo_id"),
        year=payload.get("year"), render=_make_render())
    return JobOutcome(result=summary)
