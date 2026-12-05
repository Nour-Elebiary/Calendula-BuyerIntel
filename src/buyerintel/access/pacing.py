"""access/pacing.py - the adaptive pacing (05_M10 17.5, M10.A.7).

Section 5.1's pacing table gives the STARTING delay for each
(exit, host class) - access.yaml's `pacing` [min, max] seconds. The
Pacer then adjusts a per-pair MULTIPLIER on top:

- after a challenge or a rate-limit outcome the multiplier × 1.5
  (at most 4.0 = four times the starting delay);
- after 20 clean requests in a row the multiplier × 0.9
  (never below 1.0 = the starting delay);
- the state persists in data/pacing_state.json (a restart keeps the
  learned multipliers).

The multiplier COMPOSES with the table's [min, max] jitter (the
client's _pace jitters then scales) - the bounds of 17.5 are exact:
cap at 4× the starting, floor at the starting. The UI Access tab
shows current-vs-starting per pair (the system learning, visible).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

DEFAULT_STATE = PROJECT_ROOT / "data" / "pacing_state.json"

MULTIPLY = 1.5          # after a challenge / rate-limit
CAP = 4.0               # at most 4x the starting delay
REDUCE = 0.9            # after 20 clean in a row
CLEAN_NEEDED = 20
FLOOR = 1.0             # never below the starting delay


def load_state(path=None) -> dict:
    """{pair_key: {multiplier: float, clean: int}} - a corrupt or
    missing file is an empty state (never a crash)."""
    path = path or DEFAULT_STATE
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(state: dict, path=None) -> None:
    path = path or DEFAULT_STATE
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(state, indent=2),
                              encoding="utf-8")
    except OSError:
        log.warning("pacing state not saved to %s", path)


def pair_key(exit_key, host_class: str) -> str:
    return f"{exit_key}|{host_class}"


class Pacer:
    """The per-(exit, host class) adaptive multiplier (17.5)."""

    def __init__(self, pacing_table: dict | None = None, *,
                 state_path=None):
        # the table's bounds [min, max] are the STARTING delays; a copy
        # so the client's dict is never mutated
        self.table = dict(pacing_table or {})
        self.state_path = state_path
        self.state = load_state(state_path)

    # ------------------------------------------------------------- read
    def starting_interval(self, host_class: str) -> float:
        """The starting delay: the midpoint of the table's [min, max]
        (the default row when the class is unknown)."""
        bounds = self.table.get(host_class) or self.table.get("default") \
            or (0, 0)
        return (float(bounds[0]) + float(bounds[1])) / 2.0

    def multiplier(self, exit_key, host_class: str) -> float:
        entry = self.state.get(pair_key(exit_key, host_class)) or {}
        m = float(entry.get("multiplier", FLOOR))
        return min(max(m, FLOOR), CAP)

    def current_interval(self, exit_key, host_class: str) -> float:
        """The pair's current delay (the table row × the multiplier) -
        what the UI's Access tab shows versus the starting."""
        return self.starting_interval(host_class) * \
            self.multiplier(exit_key, host_class)

    # ------------------------------------------------------------ write
    def record_outcome(self, exit_key, host_class: str, outcome: str) \
            -> None:
        """One attempt's outcome on the pair: a challenge or a
        rate-limit multiplies by 1.5 (cap 4x starting); an OK counts
        toward the 20-clean reduce-by-10-percent (floor at the
        starting). Other outcomes change nothing."""
        key = pair_key(exit_key, host_class)
        entry = self.state.get(key) or {"multiplier": FLOOR, "clean": 0}
        multiplier = float(entry.get("multiplier", FLOOR))
        clean = int(entry.get("clean", 0))
        if outcome in ("challenge", "rate_limited"):
            multiplier = min(multiplier * MULTIPLY, CAP)
            clean = 0
        elif outcome == "ok":
            clean += 1
            if clean >= CLEAN_NEEDED:
                multiplier = max(multiplier * REDUCE, FLOOR)
                clean = 0
        else:
            return                      # network / not_found: no signal
        self.state[key] = {"multiplier": round(multiplier, 4),
                           "clean": clean}
        if self.state_path is not None:
            save_state(self.state, self.state_path)
