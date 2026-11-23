"""CLI smoke tests (bug B1 in 04_M9 s2.7, task M9.0.3).

`llm-test` and `llm-sync-catalog` crashed with `NameError: load_settings`
because the functions used it without importing it. Every registered command
must answer `--help` with exit code 0, and the two LLM commands must run
without a NameError when their network calls are stubbed out.
"""
from __future__ import annotations

from typer.testing import CliRunner

import buyerintel.db.engine as db_engine
from buyerintel.cli import app

runner = CliRunner()


def test_every_registered_command_answers_help():
    names = []
    for cmd in app.registered_commands:
        name = cmd.name or (cmd.callback.__name__.replace("_", "-") if cmd.callback else None)
        assert name, "a registered command has no name"
        names.append(name)
    assert len(names) >= 40          # 41 commands at commit b569d13
    for name in names:
        result = runner.invoke(app, [name, "--help"])
        assert result.exit_code == 0, f"{name} --help failed: {result.output}"
        assert "Usage" in result.output


def test_llm_test_runs_without_nameerror(tmp_path, monkeypatch):
    monkeypatch.setenv("BUYERINTEL_DB_URL", f"sqlite:///{tmp_path / 'smoke.db'}")
    # keep the module-global engine pointing where it was before this test
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    from buyerintel.llm.router import LLMRouter

    def fake_complete(self, prompt, task="default"):
        return f"pong:{prompt}"

    monkeypatch.setattr(LLMRouter, "complete", fake_complete)
    result = runner.invoke(app, ["llm-test", "hi"])
    assert result.exit_code == 0, result.output
    assert result.exception is None, repr(result.exception)
    assert "NameError" not in result.output
    assert "pong:hi" in result.output


def test_llm_sync_catalog_runs_without_nameerror(tmp_path, monkeypatch):
    monkeypatch.setenv("BUYERINTEL_DB_URL", f"sqlite:///{tmp_path / 'smoke.db'}")
    monkeypatch.setattr(db_engine, "_engine", None)
    monkeypatch.setattr(db_engine, "_session_factory", None)
    from buyerintel.llm import catalog

    monkeypatch.setattr(
        catalog, "sync_catalog",
        lambda: {"fetched_entries": 1, "matched": 1, "new": 0, "quota_updates": 0},
    )
    result = runner.invoke(app, ["llm-sync-catalog"])
    assert result.exit_code == 0, result.output
    assert result.exception is None, repr(result.exception)
    assert "NameError" not in result.output
    assert "fetched_entries=1" in result.output
