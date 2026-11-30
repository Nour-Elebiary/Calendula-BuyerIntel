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
HEAD = "0006_access_tables"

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
    assert pending_revisions(url) == [
        BASELINE, "0002_pipeline_tables", "0003_company_stage", "0004_backfill",
        "0005_seed_sources", "0006_access_tables"]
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
            "ui_view", "company_stage"} <= tables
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
    # 0004 backfill fills the profile (s4.4): no aliases -> title(); domain ->
    # website_url; domain + country, no contacts -> site_only
    assert got.display_name == "Survivor Co"
    assert got.website_url == "https://survivor.example"
    assert got.richness == "site_only"
    assert got.needs is None                       # backfill leaves needs NULL
    stages = dict(session.execute(
        text("SELECT stage, status FROM company_stage WHERE company_id = :cid"),
        {"cid": company_id}).fetchall())
    assert stages == {"light": "pending", "score": "pending", "deep": "pending",
                      "people": "pending", "paid": "pending"}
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

    # 05_M10 s6/s10.8 (task M10.1.1): the six access tables are high volume
    # or sensitive - never audited.
    assert AUDIT_EXCLUDE == {"work_item", "scrape_run", "search_run",
                             "captcha_solve", "proxy", "proxy_host_state",
                             "fingerprint_profile", "session_state",
                             "access_attempt"}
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


def test_company_stage_table_shape_and_unique(session):
    """0003: company_stage per s4.3, UNIQUE (company_id, stage)."""
    from sqlalchemy.exc import IntegrityError

    from buyerintel.db.models import Company, CompanyStage

    cols = {c["name"] for c in inspect(session.get_bind()).get_columns("company_stage")}
    assert {"company_id", "stage", "status", "detail", "updated_at"} <= cols

    company = Company(canonical_name="Stage Co")
    session.add(company)
    session.commit()
    row = CompanyStage(company_id=company.id, stage="light", status="pending")
    session.add(row)
    session.commit()
    assert row.id is not None

    session.add(CompanyStage(company_id=company.id, stage="light", status="done"))
    try:
        session.commit()
        raised = False
    except IntegrityError:
        raised = True
        session.rollback()
    assert raised, "UNIQUE (company_id, stage) must collide on the same pair"
    session.add(CompanyStage(company_id=company.id, stage="score", status="pending"))
    session.commit()                               # a different stage is fine


def _seed_deadlock(url: str, companies: list[dict]) -> None:
    """Build a database at `0002_pipeline_tables` and seed companies + checkpoints.

    Needed because the ORM now emits every mapped column and cannot insert
    into the pre-0003 schema; rows go in with raw SQL instead.
    """
    from alembic import command

    command.upgrade(_alembic_config(url), "0002_pipeline_tables")
    engine = make_engine(url)
    with engine.begin() as conn:
        for c in companies:
            params: dict = {
                "name": c["name"], "tier": c.get("tier"),
                "domain": c.get("domain"), "country": c.get("country"),
                "city": c.get("city"), "address": c.get("address"),
            }
            conn.execute(text(
                "INSERT INTO company (canonical_name, tier, domain, country, "
                "city, address, state, first_seen, confidence) "
                "VALUES (:name, :tier, :domain, :country, :city, :address, "
                "'active', CURRENT_TIMESTAMP, 0.0)"), params)
            company_id = conn.execute(text(
                "SELECT id FROM company WHERE canonical_name = :n"),
                {"n": c["name"]}).scalar_one()
            if c.get("email"):
                conn.execute(text(
                    "INSERT INTO contact_point (owner_type, owner_id, kind, value, "
                    "found_at, verified_status, confidence, is_historical) VALUES "
                    "('company', :cid, 'email', :v, CURRENT_TIMESTAMP, "
                    "'published', 0.6, 0)"),
                    {"cid": company_id, "v": c["email"]})
            if c.get("alias"):
                conn.execute(text(
                    "INSERT INTO company_alias (company_id, alias, kind) "
                    "VALUES (:cid, :a, :k)"),
                    {"cid": company_id, "a": c["alias"], "k": c["alias_kind"]})
            if c.get("checkpoint") is not None:
                stage, status, detail = c["checkpoint"]
                conn.execute(text(
                    "INSERT INTO enrich_checkpoint "
                    "(company_id, stage, status, detail, updated_at) "
                    "VALUES (:cid, :s, :st, :d, CURRENT_TIMESTAMP)"),
                    {"cid": company_id, "s": stage, "st": status,
                     "d": detail})
    engine.dispose()


def _stage_status(conn, company_id: int, stage: str) -> str:
    return conn.execute(
        text("SELECT status FROM company_stage "
             "WHERE company_id = :cid AND stage = :s"),
        {"cid": company_id, "s": stage}).scalar()


def test_backfill_deadlock_case_gets_people_pending(tmp_path):
    """Acceptance (M9.1.2): the deadlock case (tier unset, s5 skip detail
    'awaiting tier') gets company_stage(people)=pending after migration."""
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.models import CompanyStage

    url = f"sqlite:///{tmp_path / 'dead.db'}"
    _seed_deadlock(url, [{
        "name": "Deadlock Co",
        "checkpoint": ("s5", "done", '{"skipped": "awaiting tier (score-run first)"}'),
    }])
    assert upgrade_head(url) == HEAD

    engine = make_engine(url)
    with engine.begin() as conn:
        assert _stage_status(conn, 1, "people") == "pending"
        assert _stage_status(conn, 1, "score") == "pending"   # tier IS NULL
        assert _stage_status(conn, 1, "light") == "done"      # s5 reached
        assert _stage_status(conn, 1, "deep") == "done"       # s3+ reached
        assert _stage_status(conn, 1, "paid") == "pending"

    session = sessionmaker(bind=engine)()
    people = session.query(CompanyStage).filter_by(
        company_id=1, stage="people").one()
    assert people.status == "pending"
    session.close()


def test_backfill_maps_checkpoints_and_profile(tmp_path):
    """s4.4: every checkpoint shape maps to the right company_stage status;
    display_name / website_url / richness follow the s4.4 rules."""
    url = f"sqlite:///{tmp_path / 'bf.db'}"
    _seed_deadlock(url, [
        # no checkpoint, tier NULL: everything pending, name_only
        {"name": "Nobody Co"},
        # s2 checkpoint, tier set: light done, deep/people pending, score done
        {"name": "Zwei GmbH", "domain": "zwei.example", "country": "DEU",
         "tier": 2, "email": "info@zwei.example", "alias": "Zwei GmbH",
         "alias_kind": "trade",
         "checkpoint": ("s2", "done", None)},
        # s5 without a skip detail and a tier: people done
        {"name": "Done People Co", "tier": 2,
         "checkpoint": ("s5", "done", '{"people_stats": {"found": 3}}')},
        # s5 tier-3 skip: people skipped with the detail kept
        {"name": "Tier3 Co", "tier": 3,
         "checkpoint": ("s5", "done",
                        '{"skipped": "tier 3: S5 applies to tier 2 and up"}')},
        # s7 complete: paid done
        {"name": "Complete Co", "tier": 1,
         "checkpoint": ("s7", "done", '{"done": true}')},
        # located: no domain, but city
        {"name": "Local Co", "city": "Hamburg", "country": "DEU"},
    ])
    assert upgrade_head(url) == HEAD

    engine = make_engine(url)
    with engine.begin() as conn:
        ids = {name: cid for cid, name in conn.execute(
            text("SELECT id, canonical_name FROM company")).fetchall()}

        nobody = ids["Nobody Co"]
        for stage in ("light", "score", "deep", "people", "paid"):
            assert _stage_status(conn, nobody, stage) == "pending"

        zwei = ids["Zwei GmbH"]
        assert _stage_status(conn, zwei, "light") == "done"
        assert _stage_status(conn, zwei, "score") == "done"   # tier set
        assert _stage_status(conn, zwei, "deep") == "pending"
        assert _stage_status(conn, zwei, "people") == "pending"
        assert _stage_status(conn, zwei, "paid") == "pending"

        done_people = ids["Done People Co"]
        assert _stage_status(conn, done_people, "people") == "done"

        tier3 = ids["Tier3 Co"]
        assert _stage_status(conn, tier3, "people") == "skipped"

        complete = ids["Complete Co"]
        assert _stage_status(conn, complete, "paid") == "done"

        # profile backfill (s4.4)
        row = conn.execute(text(
            "SELECT display_name, website_url, richness, needs FROM company "
            "WHERE id = :i"), {"i": zwei}).fetchone()
        assert row[0] == "Zwei GmbH"       # trade alias equal to canonical
        assert row[1] == "https://zwei.example"
        assert row[2] == "rich"            # domain + country + email
        assert row[3] is None

        # first alias wins when no trade alias equals the canonical form
        row = conn.execute(text(
            "SELECT display_name, richness FROM company WHERE id = :i"),
            {"i": ids["Local Co"]}).fetchone()
        assert row[0] == "Local Co"        # no aliases -> canonical_name.title()
        assert row[1] == "located"         # no domain, but city
        # Nobody Co: only a name
        row = conn.execute(text(
            "SELECT richness FROM company WHERE id = :i"),
            {"i": nobody}).fetchone()
        assert row[0] == "name_only"

    engine.dispose()

    upgrade_head(url)                  # idempotent: re-run does nothing
    upgrade_head(url)


# ==================================================== M10 access tables

M10_TABLES = {"captcha_solve", "proxy", "proxy_host_state",
              "fingerprint_profile", "session_state", "access_attempt"}


def test_m10_upgrade_from_m9_data_keeps_data(tmp_path):
    """Acceptance (M10.1.1): a database already containing M9 data (at
    0005) upgrades to head; the M9 rows survive; the new columns and the
    six access tables exist."""
    from alembic import command
    from sqlalchemy.orm import sessionmaker

    from buyerintel.db.models import Company

    url = f"sqlite:///{tmp_path / 'm9.db'}"
    command.upgrade(_alembic_config(url), "0005_seed_sources")
    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO company (canonical_name, country, state, first_seen, confidence) "
            "VALUES ('M9 Survivor Co', 'DEU', 'active', CURRENT_TIMESTAMP, 0.0)"))
        conn.execute(text(
            "INSERT INTO work_item (job_type, status, priority, attempts, "
            "max_attempts, created_at) "
            "VALUES ('ENRICH_LIGHT', 'done', 50, 1, 3, CURRENT_TIMESTAMP)"))
        conn.execute(text(
            "INSERT INTO search_run (engine, query, ok, result_count, started_at) "
            "VALUES ('duckduckgo', 'herbs importer', 1, 7, CURRENT_TIMESTAMP)"))
    engine.dispose()

    assert upgrade_head(url) == HEAD            # == 0006_access_tables

    engine = make_engine(url)
    tables = set(inspect(engine).get_table_names())
    assert M10_TABLES <= tables

    work_cols = {c["name"] for c in inspect(engine).get_columns("work_item")}
    assert "deferrals" in work_cols
    search_cols = {c["name"] for c in inspect(engine).get_columns("search_run")}
    assert {"outcome", "engine_chain"} <= search_cols

    from buyerintel.db.models import SearchRun, WorkItem

    session = sessionmaker(bind=engine)()
    got = session.get(Company, 1)
    assert got is not None and got.canonical_name == "M9 Survivor Co"
    item = session.query(WorkItem).one()
    assert item.status == "done"
    assert item.deferrals == 0                  # server default on the old row
    run = session.query(SearchRun).one()
    assert run.engine == "duckduckgo" and run.result_count == 7
    assert run.outcome is None and run.engine_chain is None   # new cols start NULL
    session.close()
    engine.dispose()

    upgrade_head(url)                           # idempotent
    upgrade_head(url)


def test_access_tables_roundtrip(session):
    """The six new tables' ORM roundtrip, with the spec's uniques."""
    from datetime import datetime

    from buyerintel.db import models as m

    now = datetime(2026, 12, 1, 12, 0, 0)

    proxy = m.Proxy(url_hash="a" * 64, display="http://proxy.example:8080",
                    scheme="http", kind="datacenter", country="DE",
                    tags={"kind": "residential"}, source="file")
    session.add(proxy)
    session.commit()
    assert proxy.id is not None and proxy.status == "active"
    assert proxy.success_ema == 0.5 and proxy.fail_streak == 0

    profile = m.FingerprintProfile(spec={"locale": "de-DE"}, country="DE",
                                   created_at=now)
    session.add(profile)
    session.commit()

    state = m.SessionState(host="google.com", profile_id=profile.id,
                           proxy_id=proxy.id, cookies={"CONSENT": "YES"},
                           user_agent="UA", updated_at=now)
    session.add(state)
    session.commit()

    host_state = m.ProxyHostState(proxy_id=proxy.id, host="google.com")
    session.add(host_state)
    session.commit()

    solve = m.CaptchaSolve(ts=now, provider="nopecha", challenge_type="hcaptcha",
                           host="example.com", ok=True, latency_ms=800,
                           task_id="t1")
    session.add(solve)
    attempt = m.AccessAttempt(ts=now, host="google.com", host_class="google_serp",
                              rung=3, proxy_id=proxy.id, profile_id=profile.id,
                              outcome="ok", http_status=200, ms=1500, bytes=42000,
                              challenge=None, solver=None, note="ok")
    session.add(attempt)
    session.commit()

    assert session.query(m.CaptchaSolve).one().reported_bad is False   # default 0
    assert session.query(m.ProxyHostState).one().fails == 0
    # the spec's uniques
    assert session.query(m.SessionState).filter_by(
        host="google.com", profile_id=profile.id, proxy_id=proxy.id).count() == 1
    assert session.query(m.Proxy).filter_by(url_hash="a" * 64).count() == 1


def test_defer_increments_deferrals_and_keeps_attempts(session_factory, monkeypatch):
    """The M10.0.5 defer() primitive now also increments the deferrals
    counter (added in this migration) - and still never consumes an
    attempt."""
    from datetime import timedelta

    from buyerintel.db.models import WorkItem
    from buyerintel.pipeline.queue import defer, enqueue
    from buyerintel.timeutil import utcnow

    session = session_factory()
    item_id = enqueue(session, "DEFER_COL", dedupe_key="DEFER_COL:1")
    session.commit()
    item = session.get(WorkItem, item_id)
    # simulate the claim's +1 (as the worker's claim would have done)
    item.attempts = 1
    session.commit()

    defer(session, item, utcnow() + timedelta(minutes=10), "cooling")
    assert item.status == "queued"
    assert item.attempts == 0                   # the +1 undone
    assert item.deferrals == 1                  # counted
    assert "cooling" in (item.error or "")
