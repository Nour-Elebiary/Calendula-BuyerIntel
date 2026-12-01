"""access/attempts.py - the access_attempt writer and prune (05_M10
section 10.8, task M10.1.4).

- `record_attempt`: one `access_attempt` row per fetch attempt. The note
  passes through `buyerintel.redact.redact` (rule A3: no secret reaches
  the database) and is trimmed to the column's 200 characters. Proxy and
  profile are stored as IDS - never URLs (rule A3/4.3). `cost_usd` stays
  in the in-memory Attempt/dict only: the table deliberately has no cost
  column (section 6).
- `prune_attempts`: the DAILY JOB's function - delete rows older than 30
  days (default), return how many. Idempotent.

Every function takes `now=` (default `timeutil.utcnow()`) so tests run a
fake clock. All datetimes are naive UTC (04_M9 rule 10).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING

from sqlalchemy import delete

from buyerintel.db.models import AccessAttempt
from buyerintel.redact import redact
from buyerintel.timeutil import utcnow

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_NOTE_MAX = 200   # access_attempt.note column: VARCHAR(200)


def record_attempt(session: Session, attempt, *, host: str | None = None,
                   host_class: str | None = None,
                   now: datetime | None = None) -> AccessAttempt:
    """Persist one `access.attempt.Attempt` as an access_attempt row.

    `outcome` may be an OutcomeClass or a plain string (stored as its
    string value); the note is redacted then trimmed to 200.
    Commits.
    """
    note = attempt.note or None
    if note:
        note = str(redact(note) or note)[:_NOTE_MAX]
    row = AccessAttempt(
        ts=now if now is not None else utcnow(),
        host=host, host_class=host_class, rung=attempt.rung,
        proxy_id=attempt.proxy_id, profile_id=attempt.profile_id,
        outcome=(attempt.outcome.value
                 if hasattr(attempt.outcome, "value") else
                 str(attempt.outcome) if attempt.outcome is not None else None),
        http_status=attempt.http_status, ms=attempt.ms, bytes=attempt.bytes,
        challenge=attempt.challenge, solver=attempt.solver, note=note)
    session.add(row)
    session.commit()
    return row


def prune_attempts(session: Session, *, days: int = 30,
                   now: datetime | None = None) -> int:
    """Delete access_attempt rows older than `days` (default 30); return
    the deleted count. Idempotent. Commits."""
    now = now if now is not None else utcnow()
    cutoff = now - timedelta(days=days)
    result = session.execute(
        delete(AccessAttempt).where(AccessAttempt.ts < cutoff))
    session.commit()
    return result.rowcount or 0
