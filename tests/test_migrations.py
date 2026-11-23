"""Migration tests (04_M9 s4.2, tasks M9.0.4+; bugs B4, B5).

- `upgrade_head` on an empty database produces exactly the tables of s2.2.
- A pre-existing (pre-alembic) database is stamped `0001_baseline`, its data
  survives, and `upgrade head` is idempotent.
- `init_db` runs the same logic and keeps the legacy `schema_version` table.
- Every new sqlite connection gets `PRAGMA busy_timeout=30000` (bug B4).
"""
from __future__ import annotations

from sqlalchemy import inspect, text

from buyerintel.db.engine import (
    current_revision,
    init_db,
    make_engine,
    pending_revisions,
    upgrade_head,
)
from buyerintel.db.models import Base, Company

BASELINE = "0001_baseline"

# Exactly the tables of 04_M9 s2.2 (the schema at commit b569d13).
SPEC_2_2_TABLES = {
    "company", "company_alias", "contact_point", "person", "source_record",
    "expo", "expo_edition", "expo_appearance", "enrich_checkpoint", "score_run",
    "search_cache", "archive_snapshot", "audit_log", "job", "job_run",
    "llm_cache", "llm_call_log", "market_signal", "trade_flow", "shipment",
    "forecast", "product", "product_name", "product_match", "hs_candidate",
    "persona", "company_persona", "outreach_event", "sample", "quote",
    "content_item", "content_suggestion", "paid_tool_call",
}


def _company(session, name="Boundary Co"):
    row = Company(canonical_name=name)
    session.add(row)
    session.commit()
    return row


def test_upgrade_head_on_empty_db_produces_exactly_spec_2_2(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    assert current_revision(url) is None
    upgrade_head(url)
    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert tables == SPEC_2_2_TABLES | {"alembic_version"}, tables ^ (
        SPEC_2_2_TABLES | {"alembic_version"})
    assert current_revision(url) == BASELINE


def test_upgrade_preserves_data_and_is_idempotent(tmp_path):
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    upgrade_head(url)
    engine = make_engine(url)
    Base.metadata.create_all(engine)  # no-op, tables already exist
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine)()
    company = _company(session)
    company_id = company.id
    session.close()

    upgrade_head(url)
    upgrade_head(url)                      # twice: no error (s4.2.5)
    session = sessionmaker(bind=engine)()
    got = session.get(Company, company_id)
    assert got is not None and got.canonical_name == "Boundary Co"
    # every column the models declare exists in the migrated table
    db_cols = {c["name"] for c in inspect(engine).get_columns("company")}
    assert db_cols == {c.name for c in Company.__table__.columns}
    session.close()


def test_init_db_upgrades_an_empty_database(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'fresh.db'}")
    init_db(engine)
    tables = set(inspect(engine).get_table_names())
    assert current_revision(f"sqlite:///{tmp_path / 'fresh.db'}") == BASELINE
    assert SPEC_2_2_TABLES | {"alembic_version"} <= tables
    assert "schema_version" in tables      # legacy marker still created


def test_init_db_stamps_a_pre_alembic_database(tmp_path):
    """A database created before M9 (create_all, no alembic_version) is adopted."""
    engine = make_engine(f"sqlite:///{tmp_path / 'old.db'}")
    Base.metadata.create_all(engine)       # the old init_db behaviour
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            "version INTEGER NOT NULL, applied_at TEXT NOT NULL "
            "DEFAULT (datetime('now')))"
        ))
        conn.execute(text("INSERT INTO schema_version (version) VALUES (1)"))
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine)()
    company = _company(session)
    company_id = company.id
    session.close()

    init_db(engine)                        # must stamp 0001_baseline, keep data

    url = f"sqlite:///{tmp_path / 'old.db'}"
    assert current_revision(url) == BASELINE
    assert pending_revisions(url) == []
    session = sessionmaker(bind=engine)()
    assert session.get(Company, company_id) is not None
    version = session.execute(text("SELECT MAX(version) FROM schema_version")).scalar()
    assert version == 1                    # legacy table untouched
    session.close()


def test_init_db_twice_changes_nothing(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'idem.db'}")
    init_db(engine)
    first = current_revision(f"sqlite:///{tmp_path / 'idem.db'}")
    init_db(engine)
    assert current_revision(f"sqlite:///{tmp_path / 'idem.db'}") == first
    assert pending_revisions(f"sqlite:///{tmp_path / 'idem.db'}") == []


def test_busy_timeout_pragma_is_set(tmp_path):
    """Bug B4: every new sqlite connection waits 30s before 'database is locked'."""
    engine = make_engine(f"sqlite:///{tmp_path / 'pragma.db'}")
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA busy_timeout").scalar() == 30000


def test_db_status_and_db_upgrade_commands(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    import buyerintel.db.engine as db_engine
    from buyerintel.cli import app

    url = f"sqlite:///{tmp_path / 'cli.db'}"
    monkeypatch.setenv("BUYERINTEL_DB_URL", url)
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    runner = CliRunner()

    result = runner.invoke(app, ["db-status"])
    assert result.exit_code == 0, result.output
    assert "current: (none)" in result.output
    assert BASELINE in result.output       # listed as pending

    result = runner.invoke(app, ["db-upgrade"])
    assert result.exit_code == 0, result.output
    assert BASELINE in result.output

    result = runner.invoke(app, ["db-status"])
    assert result.exit_code == 0, result.output
    assert f"current: {BASELINE}" in result.output
    assert "pending: 0" in result.output

    result = runner.invoke(app, ["db-upgrade"])   # idempotent
    assert result.exit_code == 0, result.output


def test_pending_revisions_lists_everything_from_none(tmp_path):
    url = f"sqlite:///{tmp_path / 'pend.db'}"
    assert pending_revisions(url) == [BASELINE]
    upgrade_head(url)
    assert pending_revisions(url) == []
