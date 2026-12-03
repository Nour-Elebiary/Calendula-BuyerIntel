"""access/stats.py - S9's statistics (05_M10 section 10.8 + S9, task
M10.5.6).

`access_stats` aggregates the access_attempt table per (host, rung):
attempts, successes, challenges, solves used, bytes - over the last
`days` days. `deferred_jobs` summarizes the DEFERRED pipeline jobs
(S3): the count re-queued by a deferral (work_item.deferrals > 0,
still queued), the earliest resume and the reasons, plus the total
deferral count - the deferral is a JOB state (the access client raises
Deferred BEFORE any attempt, so no access_attempt row exists; the
per-host deferral data does not exist - DECISIONS).

Both feed `buyerintel access-stats` (13.1) and the UI Access tab
(M10.9.2). No secrets: hosts, rungs and counts only (A3).
"""
from __future__ import annotations

import datetime as dt

from sqlalchemy import case, func

from buyerintel.db.models import AccessAttempt, WorkItem
from buyerintel.timeutil import utcnow


def access_stats(session, *, days: int = 7) -> list[dict]:
    """Per (host, rung): attempts, successes (outcome 'ok'), challenges
    seen (a detected challenge kind), solves used (a solver ran) and
    bytes - over access_attempt rows newer than `days` days (10.8)."""
    cutoff = utcnow() - dt.timedelta(days=days)
    rows = session.query(
        AccessAttempt.host,
        AccessAttempt.rung,
        func.count().label("attempts"),
        func.sum(case((AccessAttempt.outcome == "ok", 1), else_=0))
        .label("successes"),
        func.sum(case((AccessAttempt.challenge.is_not(None), 1), else_=0))
        .label("challenges"),
        func.sum(case((AccessAttempt.solver.is_not(None), 1), else_=0))
        .label("solves"),
        func.coalesce(func.sum(AccessAttempt.bytes), 0).label("bytes"),
    ).filter(
        AccessAttempt.ts >= cutoff,
    ).group_by(
        AccessAttempt.host, AccessAttempt.rung,
    ).order_by(
        func.count().desc(), AccessAttempt.host,
    ).all()
    return [{"host": r.host, "rung": r.rung, "attempts": int(r.attempts),
             "successes": int(r.successes or 0),
             "challenges": int(r.challenges or 0),
             "solves": int(r.solves or 0), "bytes": int(r.bytes or 0)}
            for r in rows]


def deferred_jobs(session) -> dict:
    """The DEFERRED jobs (S3/S9): the count still queued after a
    deferral, the total deferral count, the earliest resume time and
    the reasons (the UI's Mission Control need)."""
    rows = (session.query(WorkItem)
            .filter(WorkItem.status == "queued",
                    WorkItem.deferrals > 0)
            .order_by(WorkItem.run_after.asc().nulls_last())
            .all())
    total = int(session.query(
        func.coalesce(func.sum(WorkItem.deferrals), 0)).scalar() or 0)
    resumes = [r.run_after for r in rows
               if r.run_after is not None and r.run_after > utcnow()]
    return {"deferred_now": len(rows),
            "total_deferrals": total,
            "earliest_resume": min(resumes) if resumes else None,
            "reasons": [(r.error or "deferred")[:120] for r in rows[:10]]}
