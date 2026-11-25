"""Job registry: maps job_type to its handler (04_M9 s6.1, task M9.1.6).

Handlers have the signature `fn(session, item) -> JobOutcome` and are
registered with the `register` decorator. The M9.4.x tasks register the real
job types (ENRICH_LIGHT, SCORE, ...); tests register fakes.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.worker import JobOutcome

JobFn = Callable[["Session", "WorkItem"], "JobOutcome"]

REGISTRY: dict[str, JobFn] = {}


def register(job_type: str) -> Callable[[JobFn], JobFn]:
    """Register a handler for `job_type` (one handler per type)."""

    def decorator(fn: JobFn) -> JobFn:
        REGISTRY[job_type] = fn
        return fn

    return decorator
