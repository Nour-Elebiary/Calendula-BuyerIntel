"""Logging setup (04_M9 hard rule 9, task M9.0.5).

One configured logger for the whole system: a rotating file at
``data/logs/buyerintel.log`` (5 MB, 5 old files kept) and a console handler at
INFO. Called from the CLI callback (so every command and the future worker
subprocess log), the UI entry point and the scheduler loop.

Child loggers created with ``logging.getLogger(__name__)`` under the
``buyerintel`` namespace propagate to this logger, so modules never configure
logging themselves. Both handlers carry a ``RedactFilter`` (05_M10 rule A3),
so every record - including child loggers' - is passed through
``buyerintel.redact.redact`` before it is written.
"""
from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from buyerintel.config import DATA_DIR
from buyerintel.redact import RedactFilter

LOG_FILE = DATA_DIR / "logs" / "buyerintel.log"
MAX_BYTES = 5 * 1024 * 1024
BACKUP_COUNT = 5
_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"


def setup_logging(name: str = "buyerintel", *, path: Path | None = None,
                  level: int = logging.INFO) -> logging.Logger:
    """Configure the ``buyerintel`` logger once and return it.

    Idempotent: a second call returns the already-configured logger unchanged.
    The file is opened lazily (``delay=True``), so commands that never log do
    not create ``data/logs/``.
    """
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    log_path = Path(path) if path is not None else LOG_FILE
    log_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter(_FORMAT)
    redactor = RedactFilter()          # rule A3: no secret reaches a log
    file_handler = RotatingFileHandler(log_path, maxBytes=MAX_BYTES,
                                       backupCount=BACKUP_COUNT, encoding="utf-8",
                                       delay=True)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)
    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(formatter)
    console.addFilter(redactor)

    logger.addHandler(file_handler)
    logger.addHandler(console)
    logger.setLevel(level)
    return logger
