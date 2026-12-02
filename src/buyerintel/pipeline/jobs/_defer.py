"""Deferral helper for job handlers (05_M10 S3, task M10.0.5).

When a fetch or search inside a job raises a `Deferred(until, reason)`
exception (the access layer's 'not now' signal: quota exhausted, host
cooling down, every route blocked), the job converts it with
`deferred_outcome(exc)` and returns the outcome instead of failing - the
item is re-queued at `until` and the attempt is not consumed.

Duck-typed on the `until` / `reason` attributes until M10.1.2 defines
the real `Deferred` in `access/types.py`; the real class drops straight
in (it will have exactly those attributes).
"""
from __future__ import annotations

from functools import wraps
from typing import TYPE_CHECKING

from buyerintel.access.types import Deferred

if TYPE_CHECKING:
    from buyerintel.pipeline.worker import JobOutcome


def deferred_outcome(exc: BaseException) -> JobOutcome:
    """Convert a `Deferred`-shaped exception into
    `JobOutcome(status='retry', run_after=until, result={'error': reason})`.

    Anything without an `until` attribute is not a deferral signal: it
    raises ValueError, which the worker's dead-letter path handles (s6.2)
    - the caller should only pass exceptions it actually caught as
    Deferred.
    """
    from buyerintel.pipeline.worker import JobOutcome

    until = getattr(exc, "until", None)
    if until is None:
        raise ValueError(
            f"deferred_outcome() needs a Deferred exception with an 'until' "
            f"attribute, got {type(exc).__name__}")
    reason = getattr(exc, "reason", None) or str(exc) or "deferred"
    return JobOutcome(status="retry", run_after=until,
                      result={"error": reason, "deferred": True})


def catches_deferred(handler):
    """The job-level catch (10.1, task M10.5.5): a `Deferred` raised by
    a fetch/search inside the handler becomes
    `JobOutcome(status='retry', run_after=until)` - the worker defers
    the item WITHOUT consuming an attempt (S3). Anything else
    propagates (the worker's dead-letter path). Applied to every
    fetching/searching handler."""
    @wraps(handler)
    def wrapped(session, item):
        try:
            return handler(session, item)
        except Deferred as exc:
            return deferred_outcome(exc)
    return wrapped
