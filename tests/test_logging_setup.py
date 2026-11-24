"""Logging setup tests (04_M9 rule 9, task M9.0.5).

- `setup_logging` builds one rotating file handler (5 MB x 5 files) and an
  INFO console handler, and is idempotent.
- A failing stage in `EnrichEngine` writes a log line with company + stage
  context (the stage exception is still recorded in `stats.errors`).
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from buyerintel.db.models import Company
from buyerintel.logging_setup import setup_logging


def test_setup_logging_writes_a_rotating_file(tmp_path):
    path = tmp_path / "logs" / "buyerintel.log"
    logger = setup_logging("m905-file-test", path=path)
    logger.info("hello from the test")
    for handler in logger.handlers:
        handler.flush()
    assert path.exists()
    assert "hello from the test" in path.read_text(encoding="utf-8")


def test_setup_logging_is_idempotent(tmp_path):
    path = tmp_path / "buyerintel.log"
    logger = setup_logging("m905-idem-test", path=path)
    before = list(logger.handlers)
    again = setup_logging("m905-idem-test", path=tmp_path / "other.log")
    assert again is logger
    assert list(logger.handlers) == before


def test_handler_kinds_levels_and_rotation(tmp_path):
    logger = setup_logging("m905-shape-test", path=tmp_path / "buyerintel.log")
    kinds = [type(h) for h in logger.handlers]
    assert RotatingFileHandler in kinds
    assert logging.StreamHandler in kinds
    file_handler = next(h for h in logger.handlers if isinstance(h, RotatingFileHandler))
    assert file_handler.maxBytes == 5 * 1024 * 1024
    assert file_handler.backupCount == 5
    console = next(h for h in logger.handlers if isinstance(h, logging.StreamHandler)
                   and not isinstance(h, RotatingFileHandler))
    assert console.level == logging.INFO


def test_failing_enrich_stage_writes_a_log_line(session, caplog, monkeypatch):
    """Rule 9: a stage exception must be logged with company + stage context."""
    from buyerintel.enrich.engine import EnrichEngine

    company = Company(canonical_name="Log Co", domain="logco.example", tier=2)
    session.add(company)
    session.commit()

    engine = EnrichEngine(session)

    def boom(_company):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(engine, "_stage_s1", boom)
    with caplog.at_level(logging.WARNING, logger="buyerintel.enrich.engine"):
        stats = engine.run()

    assert stats.errors, "the failure must still be recorded in stats.errors"
    assert "stage s1 failed" in caplog.text
    assert f"company {company.id}" in caplog.text
    assert "kaboom" in caplog.text
    assert any(r.levelno == logging.ERROR for r in caplog.records)
