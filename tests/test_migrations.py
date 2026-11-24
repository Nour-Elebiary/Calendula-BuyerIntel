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
    _alembic_config,
    current_revision,
    init_db,
    make_engine,
    pending_revisions,
    upgrade_head,
)
from buyerintel.db.models import Base, Company

BASELINE = "0001_baseline"
HEAD = "0002_pipeline_tables"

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
    """The BASELINE revision alone produces exactly the s2.2 tables."""
    url = f"sqlite:///{tmp_path / 'mig.db'}"
    assert current_revision(url) is None
    from alembic import command

    command.upgrade(_alembic_config(url), "0001_baseline")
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
    assert current_revision(f"sqlite:///{tmp_path / 'fresh.db'}") == HEAD
    assert SPEC_2_2_TABLES | {"alembic_version"} <= tables
    assert "schema_version" in tables      # legacy marker still created


def test_init_db_stamps_a_pre_alembic_database(tmp_path):
    """A database created before M9 (create_all, no alembic_version) is adopted."""
    from alembic import command

    url = f"sqlite:///{tmp_path / 'old.db'}"
    # Build the pre-M9 schema: 0001_baseline was generated from exactly that
    # metadata, so upgrading to it reproduces the old create_all schema.
    command.upgrade(_alembic_config(url), "0001_baseline")
    engine = make_engine(url)
    with engine.begin() as conn:           # strip alembic's own bookkeeping
        conn.execute(text("DROP TABLE alembic_version"))
    with engine.begin() as conn:
        conn.execute(text(
            "CREATE TABLE IF NOT EXISTS schema_version ("
            "version INTEGER NOT NULL, applied_at TEXT NOT NULL "
            "DEFAULT (datetime('now')))"
        ))
        conn.execute(text("INSERT INTO schema_version (version) VALUES (1)"))
    from sqlalchemy.orm import sessionmaker

    session = sessionmaker(bind=engine)()
    result = session.execute(text(
        "INSERT INTO company (canonical_name, state, first_seen, confidence) "
        "VALUES ('Boundary Co', 'active', CURRENT_TIMESTAMP, 0.0)"))
    company_id = result.lastrowid
    session.commit()
    session.close()

    init_db(engine)                        # must stamp 0001_baseline, upgrade to head

    assert current_revision(url) == HEAD   # stamped baseline, then upgraded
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
    assert HEAD in result.output

    result = runner.invoke(app, ["db-status"])
    assert result.exit_code == 0, result.output
    assert f"current: {HEAD}" in result.output
    assert "pending: 0" in result.output

    result = runner.invoke(app, ["db-upgrade"])   # idempotent
    assert result.exit_code == 0, result.output


def test_pending_revisions_lists_everything_from_none(tmp_path):
    url = f"sqlite:///{tmp_path / 'pend.db'}"
    assert pending_revisions(url) == [BASELINE, "0002_pipeline_tables"]
    upgrade_head(url)
    assert pending_revisions(url) == []


def test_populated_baseline_upgrades_to_head_and_keeps_data(tmp_path):
    """Acceptance (M9.1.1): a baseline database with data upgrades to head.

    Rows are inserted with raw SQL: the ORM emits every mapped column, and a
    database at `0001_baseline` predates the new columns.
    """
    from alembic import command
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.models import Company, Expo

    url = f"sqlite:///{tmp_path / 'up.db'}"
    command.upgrade(_alembic_config(url), "0001_baseline")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO company (canonical_name, domain, country, state, first_seen, confidence) "
            "VALUES ('Survivor Co', 'survivor.example', 'DEU', 'active', CURRENT_TIMESTAMP, 0.0)"))
        company_id = conn.execute(
            text("SELECT id FROM company WHERE canonical_name='Survivor Co'")
        ).scalar_one()
        conn.execute(text("INSERT INTO expo (name) VALUES ('Biofach')"))
        expo_id = conn.execute(
            text("SELECT id FROM expo WHERE name='Biofach'")).scalar_one()
        conn.execute(text("INSERT INTO expo_edition (expo_id, year) VALUES (:eid, 2026)"),
                     {"eid": expo_id})
    engine.dispose()

    assert upgrade_head(url) == HEAD

    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert {"work_item", "pipeline_run", "source", "scrape_run", "search_run",
            "import_batch", "column_mapping_memo", "worker_heartbeat",
            "ui_view"} <= tables
    assert "company_stage" not in tables           # 0003's table, not yet
    company_cols = {c["name"] for c in inspect(engine).get_columns("company")}
    assert {"display_name", "website_url", "richness", "needs", "intake_door",
            "attributes", "first_source"} <= company_cols
    expo_cols = {c["name"] for c in inspect(engine).get_columns("expo")}
    assert {"source_id", "website", "country", "city", "venue", "industry_tags",
            "status", "next_start", "next_end", "exhibitor_list_url",
            "list_strategy", "last_checked_at", "last_mined_at", "rows_last",
            "created_at"} <= expo_cols
    edition_cols = {c["name"] for c in inspect(engine).get_columns("expo_edition")}
    assert {"start_date", "end_date", "exhibitor_list_url", "exhibitor_count",
            "mined_at", "source_id"} <= edition_cols

    session = sessionmaker(bind=engine)()
    got = session.get(Company, company_id)
    assert got is not None and got.canonical_name == "Survivor Co"
    assert got.display_name is None                # new columns stay NULL for old rows
    assert session.get(Expo, expo_id).name == "Biofach"
    session.close()

    upgrade_head(url)                              # twice: no error
    upgrade_head(url)


def test_work_item_claim_index_and_partial_unique(tmp_path):
    from sqlalchemy.exc import IntegrityError
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.models import WorkItem

    url = f"sqlite:///{tmp_path / 'queue.db'}"
    upgrade_head(url)
    engine = make_engine(url)
    indexes = {ix["name"]: ix["column_names"] for ix in inspect(engine).get_indexes("work_item")}
    assert indexes.get("ix_work_claim") == ["status", "run_after", "priority"]
    assert "uq_work_active" in indexes             # the partial unique index

    session = sessionmaker(bind=engine)()
    session.add(WorkItem(job_type="ENRICH_LIGHT", dedupe_key="company:1"))
    session.commit()
    session.add(WorkItem(job_type="ENRICH_LIGHT", dedupe_key="company:1"))
    try:
        session.commit()
        raised = False
    except IntegrityError:
        raised = True
        session.rollback()
    assert raised, "two queued items with the same dedupe_key must collide"
    session.add(WorkItem(job_type="ENRICH_LIGHT", dedupe_key="company:1", status="done"))
    session.commit()                               # done rows are outside the partial index
    session.close()


def test_audit_excludes_high_volume_tables(session):
    """s4.1: work_item, scrape_run and search_run are never audited."""
    from buyerintel.db import models as m
    from buyerintel.db.audit import AUDIT_EXCLUDE

    assert AUDIT_EXCLUDE == {"work_item", "scrape_run", "search_run"}
    session.add(m.WorkItem(job_type="ENRICH_LIGHT"))
    session.add(m.ScrapeRun(url="https://example.com/list"))
    session.add(m.SearchRun(engine="duckduckgo", query="herbs"))
    session.commit()
    assert session.query(m.AuditLog).count() == 0

    session.add(m.Company(canonical_name="Audit Co"))
    session.commit()
    assert session.query(m.AuditLog).filter_by(table_name="company").count() > 0


def test_worker_heartbeat_and_ui_view_roundtrip(session):
    from buyerintel.db.models import UiView, WorkerHeartbeat

    heartbeat = WorkerHeartbeat(worker_id="w1", pid=4242)
    session.add(heartbeat)
    session.commit()
    got = session.get(WorkerHeartbeat, "w1")       # primary key is worker_id
    assert got is not None and got.pid == 4242 and got.current_job is None

    view = UiView(name="Tier 1 DE", filters={"country": ["DEU"]})
    session.add(view)
    session.commit()
    assert view.id is not None
    again = session.query(UiView).filter_by(name="Tier 1 DE").one()
    assert again.filters == {"country": ["DEU"]}


def test_import_batch_has_rows_done(session):
    from buyerintel.db.models import ImportBatch

    batch = ImportBatch(filename="suppliers.xlsx", sha256="ab" * 32)
    session.add(batch)
    session.commit()
    assert batch.rows_done == 0                    # spec s9.1: INTEGER DEFAULT 0
