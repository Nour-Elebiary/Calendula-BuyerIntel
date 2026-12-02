"""access/memory.py - per-host rung memory (05_M10 section 10.7, task
M10.5.1).

Records, per host, the last successful rung and when, persisted to
``data/access_memory.json``. It ONLY chooses where the access loop
starts (10.2 step 4: "the last rung that worked for this host within 7
days ... else rung 1"); it never skips a protective check - a response
from the remembered rung still goes through detection, the visible-text
check and the caller's ``accept``.

The file is JSON, human-readable, host -> {rung, at}; a corrupt or
missing file is an empty memory, never a crash.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

DEFAULT_PATH = Path("data/access_memory.json")
WINDOW = timedelta(days=7)      # 10.2 step 4: "within 7 days"


def load_memory(path: Path | str | None = None) -> dict:
    """The stored per-host memory ({host: {rung, at}}); an absent or
    corrupt file is an empty memory."""
    file = Path(path) if path is not None else DEFAULT_PATH
    try:
        with open(file, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def record_success(host: str, rung: int, *, now: datetime,
                   path: Path | str | None = None) -> None:
    """Note that `rung` succeeded for `host` at `now`. Writes the file;
    a failure to write is logged, never raised (memory is an
    optimization, not a guarantee)."""
    memory = load_memory(path)
    memory[host] = {"rung": int(rung),
                    "at": now.replace(microsecond=0).isoformat()}
    file = Path(path) if path is not None else DEFAULT_PATH
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes((json.dumps(memory, indent=1, sort_keys=True)
                          + "\n").encode("utf-8"))
    except OSError as exc:
        log.warning("access memory not written (%s): %s", file, exc)


def start_rung(host: str, *, now: datetime, purpose: str | None = None,
               hard: bool = False, path: Path | str | None = None) -> int | None:
    """Where the loop starts for this host (10.2 step 4): the last rung
    that worked within 7 days; for `serp`/`maps` purposes on a host
    configured as hard, rung 3; None = the caller's own default (rung
    1)."""
    entry = load_memory(path).get(host) or {}
    at = entry.get("at")
    if at:
        try:
            age = now - datetime.fromisoformat(str(at))
        except ValueError:
            age = None
        if age is not None and timedelta(0) <= age <= WINDOW:
            rung = entry.get("rung")
            if isinstance(rung, int) and 1 <= rung <= 6:
                return rung
    if purpose in ("serp", "maps") and hard:
        return 3
    return None
