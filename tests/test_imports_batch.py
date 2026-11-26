"""Import batch tests (04_M9 s9.1, task M9.2.4).

The IMPORT_FILE job, the `buyerintel import` CLI, `--mapping` (old importer
path) and `rows_done` bookkeeping. Acceptance: the 2.3 reproduction
(`messy_headers.csv`) creates companies with domain, country, an email
contact and a person for the row that has a contact person, queues
`ENRICH_LIGHT` for each row with a domain, and running it twice changes
nothing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

import buyerintel.db.engine as db_engine
from buyerintel.cli import app
from buyerintel.imports.batch import (
    create_batch,
    prepare_import,
    run_import_batch,
    safe_name,
)
from buyerintel.intake.config import load_intake_config

FIXTURES = Path(__file__).parent / "fixtures" / "imports"
MESSY = FIXTURES / "messy_headers.csv"

runner = CliRunner()


@pytest.fixture()
def imports_dir(tmp_path):
    return tmp_path / "imports"


# ------------------------------------------------------------- file staging


def test_safe_name_uses_base_and_rejects_unsafe():
    assert safe_name("C:\\data\\ok.csv") == "ok.csv"
    assert safe_name("plain.csv") == "plain.csv"
    assert safe_name("../evil.csv") == "evil.csv"  # base name only
    for bad in ("", ".", ".."):
        with pytest.raises(ValueError, match="file name"):
            safe_name(bad)


def test_create_batch_copies_file(tmp_path, session):
    data_dir = tmp_path / "imports"
    batch = create_batch(session, MESSY, data_dir=data_dir)
    import hashlib

    digest = hashlib.sha256(MESSY.read_bytes()).hexdigest()
    assert batch.sha256 == digest
    assert batch.filename == "messy_headers.csv"
    assert batch.status == "parsed"
    copies = list(data_dir.iterdir())
    assert len(copies) == 1
    assert copies[0].name.startswith(digest[:12])
    assert copies[0].read_bytes() == MESSY.read_bytes()


def test_create_batch_same_file_reuses_copy(imports_dir, session):
    create_batch(session, MESSY, data_dir=imports_dir)
    create_batch(session, MESSY, data_dir=imports_dir)
    assert len(list(imports_dir.iterdir())) == 1


# ------------------------------------------------- prepare (read + detect)


def test_prepare_import_detects_and_stores(session, imports_dir):
    prep = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    batch, proposals = prep.batch, prep.proposals
    assert batch.status == "parsed"
    assert batch.sheet == ""
    assert batch.header_row == 1
    assert batch.row_count == 3
    stored = batch.mapping
    part = stored["parts"][0]
    roles = {col: entry["role"] for col, entry in part["mapping"]["columns"].items()}
    assert roles == {
        "Company": "name",
        "Website URL": "website",
        "Country/Region": "country",
        "E-mail": "email",
        "Contact Person": "person_name",
        "Booth": "booth",
    }
    assert len(proposals) == 1
    assert proposals[0].confidence >= 0.85  # auto-confirm territory
    assert any(entry["role"] == "name" for entry in part["mapping"]["columns"].values())


def test_prepare_import_sheet_filter(session, imports_dir):
    multi = FIXTURES / "multi_sheet.xlsx"
    prep = prepare_import(
        session, multi, data_dir=imports_dir, sheet="Exhibitors", config=load_intake_config()
    )
    batch = prep.batch
    assert [p.sheet for p in prep.parts] == ["Exhibitors"]
    assert batch.sheet == "Exhibitors"


# --------------------------------------------------------- run (intake)


def test_run_import_batch_creates_enqueues_person(session, imports_dir):
    from buyerintel.db.models import Company, ContactPoint, Person, WorkItem

    prep = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    session.commit()
    batch = prep.batch
    outcome = run_import_batch(session, batch, config=load_intake_config(), data_dir=imports_dir)
    assert batch.status == "done"
    assert batch.rows_done == 3
    assert batch.rows_new == 3
    assert batch.rows_skipped == 0
    assert outcome["created"] == 3
    assert outcome["enqueued"] == 3

    companies = session.query(Company).all()
    assert len(companies) == 3
    by_name = {c.canonical_name: c for c in companies}
    herb = by_name["kräuter world"]
    assert herb.website_url == "kraeuterworld.de" or herb.domain
    assert herb.country == "Germany"
    # email contact point on the company
    kinds = {
        cp.kind
        for cp in session.query(ContactPoint)
        .filter_by(owner_type="company", owner_id=herb.id)
        .all()
    }
    assert "email" in kinds
    # a person for the row that has a contact person
    people = session.query(Person).all()
    assert len(people) == 1
    assert people[0].full_name == "Anna Müller"
    # ENRICH_LIGHT queued for every row with a domain (3 rows, all have one)
    jobs = session.query(WorkItem).filter_by(job_type="ENRICH_LIGHT").all()
    assert len(jobs) == 3


def test_second_run_changes_nothing(session, imports_dir):
    from buyerintel.db.models import Company, SourceRecord, WorkItem

    prep = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    session.commit()
    run_import_batch(session, prep.batch, config=load_intake_config(), data_dir=imports_dir)
    companies_before = session.query(Company).count()
    records_before = session.query(SourceRecord).count()
    jobs_before = session.query(WorkItem).count()

    prep2 = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    session.commit()
    outcome = run_import_batch(
        session, prep2.batch, config=load_intake_config(), data_dir=imports_dir
    )
    assert outcome["created"] == 0
    assert outcome["skipped"] == 3
    assert session.query(Company).count() == companies_before
    assert session.query(SourceRecord).count() == records_before
    assert session.query(WorkItem).count() == jobs_before


def test_chunk_resume_keeps_earlier_chunks(session, imports_dir, monkeypatch):
    """A failure after chunk 1 keeps its intake results; a resume run
    continues from rows_done."""
    import buyerintel.imports.batch as batch_mod

    prep = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    session.commit()
    batch = prep.batch
    real_intake = batch_mod.intake_rows
    calls = {"n": 0}

    def flaky(session, rows, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("disk full")
        return real_intake(session, rows, **kwargs)

    monkeypatch.setattr(batch_mod, "intake_rows", flaky)
    with pytest.raises(RuntimeError):
        run_import_batch(
            session, batch, config=load_intake_config(), chunk_size=2, data_dir=imports_dir
        )
    assert batch.rows_done == 2  # chunk 1 kept, committed
    assert batch.status == "failed"

    monkeypatch.setattr(batch_mod, "intake_rows", real_intake)
    run_import_batch(
        session, batch, config=load_intake_config(), chunk_size=2, data_dir=imports_dir
    )
    assert batch.rows_done == 3  # only the remaining row ran
    assert batch.status == "done"


# ---------------------------------------------------------- IMPORT_FILE job


def test_import_file_job_handler(session, imports_dir, monkeypatch):
    import buyerintel.config as config_mod
    from buyerintel.db.models import Company, WorkItem
    from buyerintel.imports.batch import run_import_file
    from buyerintel.pipeline.registry import REGISTRY

    assert "IMPORT_FILE" in REGISTRY  # registered at import

    def fake_load():
        settings = config_mod.Settings.__new__(config_mod.Settings)
        settings.data_dir = imports_dir.parent
        settings.db_url = "sqlite:///:memory:"
        return settings

    monkeypatch.setattr(config_mod, "load_settings", fake_load)

    prep = prepare_import(session, MESSY, data_dir=imports_dir, config=load_intake_config())
    session.commit()
    batch = prep.batch
    item = WorkItem(
        job_type="IMPORT_FILE", entity_type="import_batch", entity_id=batch.id, payload={}
    )
    session.add(item)
    session.commit()
    outcome = run_import_file(session, item)
    assert outcome.status == "done"
    assert session.query(Company).count() == 3


def test_import_file_job_missing_batch_is_valueerror(session):
    from buyerintel.db.models import WorkItem
    from buyerintel.imports.batch import run_import_file

    item = WorkItem(job_type="IMPORT_FILE", entity_type="import_batch", entity_id=99999, payload={})
    session.add(item)
    session.commit()
    with pytest.raises(ValueError, match="import batch 99999"):
        run_import_file(session, item)


# ------------------------------------------------------------------- CLI


@pytest.fixture()
def cli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("BUYERINTEL_DB_URL", f"sqlite:///{tmp_path / 'cli.db'}")
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)

    import buyerintel.config as config_mod

    real_load = config_mod.load_settings

    def fake_load():
        settings = real_load()
        settings.data_dir = tmp_path / "data"
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return settings

    monkeypatch.setattr(config_mod, "load_settings", fake_load)
    return tmp_path


def test_cli_import_acceptance(cli_env):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Company, ContactPoint, Person, WorkItem

    result = runner.invoke(app, ["import", str(MESSY), "--yes"])
    assert result.exit_code == 0, result.output
    assert "created=3" in result.output

    session = get_session(f"sqlite:///{cli_env / 'cli.db'}")
    companies = session.query(Company).all()
    assert len(companies) == 3
    herb = next(c for c in companies if c.canonical_name == "kräuter world")
    assert herb.domain == "kraeuterworld.de"
    assert herb.country == "Germany"
    kinds = {
        cp.kind
        for cp in session.query(ContactPoint)
        .filter_by(owner_type="company", owner_id=herb.id)
        .all()
    }
    assert "email" in kinds
    assert session.query(Person).count() == 1
    assert session.query(WorkItem).filter_by(job_type="ENRICH_LIGHT").count() == 3


def test_cli_import_twice_changes_nothing(cli_env):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Company, WorkItem

    assert runner.invoke(app, ["import", str(MESSY), "--yes"]).exit_code == 0
    session = get_session(f"sqlite:///{cli_env / 'cli.db'}")
    companies_before = session.query(Company).count()
    jobs_before = session.query(WorkItem).count()
    result = runner.invoke(app, ["import", str(MESSY), "--yes"])
    assert result.exit_code == 0, result.output
    assert "created=0" in result.output
    assert "skipped=3" in result.output
    assert session.query(Company).count() == companies_before
    assert session.query(WorkItem).count() == jobs_before


def test_cli_dry_run_reports_only(cli_env):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Company

    result = runner.invoke(app, ["import", str(MESSY), "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "Company" in result.output and "website" in result.output
    assert get_session(f"sqlite:///{cli_env / 'cli.db'}").query(Company).count() == 0


def test_cli_auto_confirms_high_confidence_without_yes(cli_env):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Company

    result = runner.invoke(app, ["import", str(MESSY)])
    assert result.exit_code == 0, result.output
    assert "created=3" in result.output  # confidence >= 0.85 + name
    assert get_session(f"sqlite:///{cli_env / 'cli.db'}").query(Company).count() == 3


def test_cli_mapping_uses_old_importer(cli_env, monkeypatch):
    import buyerintel.connectors.importer as importer_mod

    called = {}

    def fake_import_workbook(session, file_path, mapping_path, **kwargs):
        called["file"] = Path(file_path).name
        called["mapping"] = Path(mapping_path).name
        return importer_mod.ImportStats()

    monkeypatch.setattr(importer_mod, "import_workbook", fake_import_workbook)
    mapping = Path("config/expo_maps/_generic.yaml")
    result = runner.invoke(app, ["import", str(MESSY), "--mapping", str(mapping)])
    assert result.exit_code == 0, result.output
    assert called == {"file": "messy_headers.csv", "mapping": "_generic.yaml"}
