"""cli.py coverage (04_M9 M9.7.4 - tests BEFORE the run): the offline
commands driven through CliRunner against the tmp settings-DB (the
session_db convention). Network commands (market-*, llm-test,
shipments-fetch, channel-test) and the file-import commands (covered
by the import tests) are deliberately NOT driven here.
"""
from __future__ import annotations

import sys

import pytest
from typer.testing import CliRunner

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

runner = CliRunner()


def _invoke(*args):
    from buyerintel.cli import app

    return runner.invoke(app, list(args))


@pytest.fixture()
def seeded_company(session_db):
    from buyerintel.db.engine import get_session
    from buyerintel.db.models import Company

    s = get_session()
    row = Company(canonical_name="cli test gmbh", display_name="CLI Test GmbH",
                  country="DE", tier=1, score=80)
    s.add(row)
    s.commit()
    cid = row.id
    s.close()
    return cid


# ------------------------------------------------------------ db + setup


def test_init(session_db):
    result = _invoke("init")
    assert result.exit_code == 0, result.output
    assert "Database ready" in result.output


def test_db_upgrade_then_db_status(session_db):
    result = _invoke("db-upgrade")
    assert result.exit_code == 0, result.output
    result = _invoke("db-status")
    assert result.exit_code == 0, result.output


def test_seed_products(session_db):
    result = _invoke("seed-products")
    assert result.exit_code == 0, result.output


def test_dedupe_sweep(session_db):
    result = _invoke("dedupe")
    assert result.exit_code == 0, result.output
    assert "pairs=" in result.output


def test_backup_command(session_db, tmp_path, monkeypatch):
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    result = _invoke("backup")
    assert result.exit_code == 0, result.output
    assert "backup written" in result.output
    assert list((tmp_path / "backups").glob("*.db"))


# --------------------------------------------------------------- sources


def test_sources_add_and_list(session_db):
    result = _invoke("sources-add", "https://www.example.com/list",
                     "--kind", "directory", "--name", "Example")
    assert result.exit_code == 0, result.output
    assert "created #" in result.output
    assert "1 distinct URL(s)" in result.output
    result = _invoke("sources-add", "https://www.example.com/list")  # idempotent
    assert "updated #" in result.output, result.output
    result = _invoke("sources-list")
    assert result.exit_code == 0, result.output
    assert "example.com" in result.output


# ------------------------------------------------------ pipeline + queue


def test_pipeline_status_and_enrich_status(session_db):
    result = _invoke("pipeline-status")
    assert result.exit_code == 0, result.output
    result = _invoke("enrich-status")
    assert result.exit_code == 0, result.output
    assert "no companies yet" in result.output


def test_work_once_on_an_empty_queue(session_db):
    result = _invoke("work", "--once")
    assert result.exit_code == 0, result.output
    assert "worker finished" in result.output


# ------------------------------------------------------------- scheduler


def test_jobs_lifecycle(session_db):
    result = _invoke("jobs-import", "config/schedules.yaml")
    assert result.exit_code == 0, result.output
    result = _invoke("jobs")
    assert result.exit_code == 0, result.output
    result = _invoke("jobs-pause", "backup")
    assert result.exit_code == 0, result.output
    assert "backup: paused" in result.output
    result = _invoke("jobs-resume", "backup")
    assert result.exit_code == 0, result.output
    assert "backup: resumed" in result.output
    result = _invoke("jobs-pause", "no-such-job")
    assert result.exit_code == 1
    assert "not found" in result.output


def test_run_backup_job(session_db, tmp_path, monkeypatch):
    """`run backup` executes the offline backup task NOW."""
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert _invoke("jobs-import", "config/schedules.yaml").exit_code == 0
    result = _invoke("run", "backup")
    assert result.exit_code == 0, result.output
    assert list((tmp_path / "backups").glob("*.db"))


def test_catchup(session_db):
    result = _invoke("catchup")
    assert result.exit_code == 0, result.output


# ----------------------------------------------------------------- llm


def test_llm_health(session_db):
    result = _invoke("llm-health")
    assert result.exit_code == 0, result.output
    assert "enabled=" in result.output


# ---------------------------------------------------------- paid gate


def test_paid_gate_status(session_db):
    result = _invoke("paid-gate-status")
    assert result.exit_code == 0, result.output
    assert "credits=" in result.output


# --------------------------------------------------------------- search


def test_search_selftest_unknown_engine(session_db):
    result = _invoke("search-selftest", "--engine", "not-an-engine")
    assert result.exit_code == 1
    assert "unknown engine" in result.output


# ------------------------------------------------------------------ crm


def test_outreach_list_filters(session_db):
    result = _invoke("outreach-list")
    assert result.exit_code == 0
    assert "give --never-contacted or --company-id" in result.output
    result = _invoke("outreach-list", "--never-contacted")
    assert result.exit_code == 0
    assert "never contacted: 0" in result.output


def test_outreach_log_next_list(session_db, seeded_company):
    result = _invoke("outreach-log", "--company-id", str(seeded_company),
                     "--channel", "email", "--outcome", "replied")
    assert result.exit_code == 0, result.output
    assert "logged #" in result.output
    result = _invoke("outreach-next")
    assert result.exit_code == 0, result.output
    assert f"#{seeded_company}" in result.output
    result = _invoke("outreach-list", "--company-id", str(seeded_company))
    assert result.exit_code == 0
    assert "replied" in result.output


def test_sample_offer_and_status(session_db, seeded_company):
    result = _invoke("sample-offer", "--company-id", str(seeded_company))
    assert result.exit_code == 0, result.output
    assert "sample #1 offered" in result.output
    assert "terms:" in result.output
    result = _invoke("sample-status", "1", "shipped")
    assert result.exit_code == 0, result.output
    assert "sample #1: shipped" in result.output
    result = _invoke("sample-status", "999", "shipped")
    assert result.exit_code == 1
    result = _invoke("sample-status", "1", "not-a-status")
    assert result.exit_code == 1


def test_quote_log(session_db, seeded_company):
    result = _invoke("quote-log", "--company-id", str(seeded_company),
                     "--price", "12.5", "--incoterm", "FOB", "--qty", "500")
    assert result.exit_code == 0, result.output
    assert "quote #1" in result.output


def test_people_list(session_db):
    result = _invoke("people-list")
    assert result.exit_code == 0, result.output


def test_score_show_unknown_company(session_db):
    result = _invoke("score-show", "999")
    assert result.exit_code == 1
    assert "no company 999" in result.output


# ------------------------------------------------- forecasts + export


def test_forecast_needs_shipments(session_db):
    result = _invoke("forecast")
    assert result.exit_code == 0, result.output
    assert "no forecasts" in result.output


def test_export_workbook(session_db, tmp_path):
    result = _invoke("export", "--out", str(tmp_path / "export.xlsx"))
    assert result.exit_code == 0, result.output
    assert "workbook written" in result.output
    assert (tmp_path / "export.xlsx").exists()


def test_content_draft(session_db):
    result = _invoke("content-draft")
    assert result.exit_code == 0, result.output
    assert "trending" in result.output.lower()
