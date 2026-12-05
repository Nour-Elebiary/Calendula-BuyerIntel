"""The adaptive pacing (05_M10 17.5, M10.A.7 - tests BEFORE the
code). Acceptance: fake-clock-free count rules - the multiply (x1.5
after a challenge or a rate-limit), the cap (at most 4x starting),
the reduce (x0.9 after 20 clean), the floor (never below starting),
and persistence across a restart (a new Pacer reads the same file).
The client integration: the challenge outcomes multiply the pair's
delay (_pace applies the multiplier on top of the jittered table
row).
"""
from __future__ import annotations

import sys

import pytest

from buyerintel.access.pacing import (
    CAP,
    CLEAN_NEEDED,
    FLOOR,
    Pacer,
    load_state,
    pair_key,
    save_state,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TABLE = {"default": (1.0, 3.0), "search": (2.0, 4.0)}


def test_starting_interval_is_the_table_row_midpoint():
    p = Pacer(TABLE)
    assert p.starting_interval("search") == 3.0
    assert p.starting_interval("unknown-class") == 2.0   # the default row
    assert Pacer().starting_interval("search") == 0.0    # no table


def test_a_challenge_multiplies_by_one_point_a_half():
    p = Pacer(TABLE)
    p.record_outcome("direct", "search", "challenge")
    assert p.multiplier("direct", "search") == 1.5
    assert p.current_interval("direct", "search") == 4.5   # 3.0 * 1.5


def test_a_rate_limit_multiplies_too():
    p = Pacer(TABLE)
    p.record_outcome(7, "search", "rate_limited")
    assert p.multiplier(7, "search") == 1.5


def test_the_cap_is_four_times_the_starting():
    p = Pacer(TABLE)
    for _ in range(10):    # 1.5^10 would be 57x - capped at 4x
        p.record_outcome("direct", "search", "challenge")
    assert p.multiplier("direct", "search") == CAP
    assert p.current_interval("direct", "search") \
        == pytest.approx(3.0 * CAP)      # 4x the STARTING delay


def test_twenty_clean_reduce_by_ten_percent():
    p = Pacer(TABLE)
    p.record_outcome("direct", "search", "challenge")
    p.record_outcome("direct", "search", "challenge")
    assert p.multiplier("direct", "search") == pytest.approx(2.25)
    for _ in range(CLEAN_NEEDED - 1):
        p.record_outcome("direct", "search", "ok")
    assert p.multiplier("direct", "search") == pytest.approx(2.25)  # 19 clean
    p.record_outcome("direct", "search", "ok")                      # the 20th
    assert p.multiplier("direct", "search") == pytest.approx(2.025)  # -10%


def test_the_floor_is_the_starting_delay():
    """The reduce never goes below 1.0 - the starting delay."""
    p = Pacer(TABLE)
    p.record_outcome("direct", "search", "challenge")     # 1.5
    for _ in range(CLEAN_NEEDED * 5):                     # five reduce rounds
        p.record_outcome("direct", "search", "ok")
    assert p.multiplier("direct", "search") == FLOOR
    assert p.current_interval("direct", "search") == 3.0  # exactly starting


def test_other_outcomes_change_nothing():
    p = Pacer(TABLE)
    p.record_outcome("direct", "search", "network")
    p.record_outcome("direct", "search", "not_found")
    p.record_outcome("direct", "search", "hard_block")
    assert p.multiplier("direct", "search") == FLOOR


def test_persistence_across_a_restart(tmp_path):
    """The state file survives: a NEW Pacer (a fresh client, a fresh
    process) reads the learned multiplier."""
    path = tmp_path / "pacing_state.json"
    p1 = Pacer(TABLE, state_path=path)
    p1.record_outcome("direct", "search", "challenge")
    p1.record_outcome("direct", "search", "challenge")
    assert path.is_file()

    p2 = Pacer(TABLE, state_path=path)                    # the "restart"
    assert p2.multiplier("direct", "search") == pytest.approx(2.25)
    # and the counter continues from the file
    for _ in range(CLEAN_NEEDED):
        p2.record_outcome("direct", "search", "ok")
    assert p2.multiplier("direct", "search") == pytest.approx(2.025)

    p3 = Pacer(TABLE, state_path=path)
    assert p3.multiplier("direct", "search") == pytest.approx(2.025)


def test_a_corrupt_state_file_is_an_empty_state(tmp_path):
    path = tmp_path / "pacing_state.json"
    path.write_text("{not json", encoding="utf-8")
    assert load_state(path) == {}
    p = Pacer(TABLE, state_path=path)
    assert p.multiplier("direct", "search") == FLOOR


def test_pairs_are_independent():
    p = Pacer(TABLE)
    p.record_outcome(1, "search", "challenge")
    assert p.multiplier(1, "search") == 1.5
    assert p.multiplier(2, "search") == FLOOR
    assert p.multiplier(1, "default") == FLOOR
    assert pair_key(1, "search") == "1|search"


# ------------------------------------------------- the client integration

def test_the_client_pace_applies_the_multiplier(session_db, monkeypatch,
                                                tmp_path):
    """The client's _pace jitters the table row then scales by the
    pair's multiplier - a challenge-lengthened pair waits longer
    (the sleeps are captured, not slept; the SECOND call waits, the
    first never does)."""
    from buyerintel.access.client import AccessClient

    sleeps: list[float] = []
    path = tmp_path / "pacing_state.json"
    state = {"direct|search": {"multiplier": 2.0, "clean": 0}}
    save_state(state, path)
    client = AccessClient(
        session_db, config=None,
        rungs={1: lambda url, ctx: None},
        sleeper=sleeps.append, rand=lambda a, b: (a + b) / 2,
        pacing_path=path)
    client._pacer.table = {"search": (1.0, 3.0)}   # the table's row
    # call 1: no wait (the bucket's first attempt), the bucket set;
    # call 2: wait = jitter(midpoint 2.0) * multiplier 2.0 = 4.0
    client._pace("search", "direct")
    client._pace("search", "direct")
    assert sleeps and sleeps[-1] == pytest.approx(4.0)
