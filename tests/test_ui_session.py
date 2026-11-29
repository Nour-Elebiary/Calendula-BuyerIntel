"""ui/session.py (04_M9 s10.2, task M9.6.2 - tests BEFORE implementation).

Fixes B3 (the UI never called install_audit - UI writes were missing
from audit_log) and B7 (one Session shared via @st.cache_resource across
all tabs and threads): ui_session() returns a NEW session per page run
with the audit layer installed and audit_source='ui'.
"""

from __future__ import annotations

from sqlalchemy import select

from buyerintel.db.models import AuditLog, Company

# ------------------------------------------------------------------ B7


def test_ui_session_returns_a_new_session_per_call(session_db):
    import buyerintel.ui.session as sm

    a = sm.ui_session()
    b = sm.ui_session()
    try:
        assert a is not b  # never shared (B7)
        assert not isinstance(a, sm.__dict__.get("_cached", type(None)))
    finally:
        a.close()
        b.close()


def test_ui_session_uses_the_settings_db(session_db):
    import buyerintel.ui.session as sm

    s = sm.ui_session()
    try:
        s.add(Company(canonical_name="Persisted", display_name="Persisted"))
        s.commit()
    finally:
        s.close()
    s2 = sm.ui_session()
    try:
        names = [c.canonical_name for c in s2.scalars(select(Company)).all()]
        assert names == ["Persisted"]  # same DB the settings point at
    finally:
        s2.close()


# ------------------------------------------------------------------ B3


def test_ui_session_installs_the_audit_layer(session_db):
    import buyerintel.ui.session as sm

    s = sm.ui_session()
    try:
        s.add(Company(canonical_name="Audited", display_name="Audited"))
        s.commit()
        s2 = sm.ui_session()
        rows = s2.scalars(select(AuditLog)).all()
        s2.close()
        assert rows, "a write through ui_session must be audited"
        assert {r.source for r in rows} == {"ui"}
    finally:
        s.close()


def test_audit_install_is_guarded_against_double_capture(session_db):
    """Repeated ui_session() calls must not stack duplicate audit
    listeners (a duplicate would record every change twice); install_audit
    deduplicates the same listener + target (verified)."""
    import buyerintel.ui.session as sm

    s = sm.ui_session()
    try:
        s.add(Company(canonical_name="Once", display_name="Once"))
        s.commit()
        s2 = sm.ui_session()
        rows = s2.scalars(select(AuditLog).where(AuditLog.field == "canonical_name")).all()
        s2.close()
        assert len(rows) == 1  # captured exactly once
    finally:
        s.close()


def test_audit_source_is_ui_not_unknown(session_db):
    import buyerintel.ui.session as sm

    s = sm.ui_session()
    try:
        assert s.info.get("audit_source") == "ui"
    finally:
        s.close()
