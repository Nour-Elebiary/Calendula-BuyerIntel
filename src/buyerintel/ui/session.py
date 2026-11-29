"""UI session factory (04_M9 s10.2, task M9.6.2).

`ui_session()` returns a NEW SQLAlchemy session per page run with the
audit layer installed and `audit_source='ui'`:

- fixes B7: the old app shared ONE session via `@st.cache_resource`
  across all browser tabs and threads - every page run now gets its own;
- fixes B3: the old app never called `install_audit`, so UI writes were
  missing from `audit_log` (and the export Changelog) - every write
  through a `ui_session()` is recorded with source `ui`.

`install_audit` is called on EVERY ui_session() (verified idempotent:
SQLAlchemy deduplicates the same listener on the same target, so the
audit captures a change exactly once). A module-level "installed once"
guard was tried and REMOVED: the class-level listener registry does not
survive the test fixtures' engine rebuilds, and re-installing is free.

Reads do NOT need audit; they use plain `get_session()` inside
`ui.queries` (cached).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from buyerintel.db.audit import install_audit
from buyerintel.db.engine import get_session

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


def ui_session() -> Session:
    """A new session per page run, audit installed, audit_source='ui'."""
    session = get_session()
    install_audit(type(session))  # idempotent (same listener + target)
    session.info["audit_source"] = "ui"
    return session
