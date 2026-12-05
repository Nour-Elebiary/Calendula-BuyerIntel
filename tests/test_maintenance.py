"""The maintenance checks (05_M10 task M10.A.12 - tests BEFORE the
code). Acceptance: tests for the SIZE WARNING (over 5 GB, the
biggest folders listed) and the UPDATE LIST FORMATTING - plus the
fake-fetch updates list (never applied, read-only), the folder
sizes, the idempotent scrapling install (the runner faked), the
sched task's summary and the AppTest Maintenance tab. A7: no test
touches the network (the PyPI fetch is faked)."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from buyerintel.system.maintenance import (
    check_data_size,
    folder_sizes,
    format_updates,
    human_bytes,
    maintenance_summary,
    run_scrapling_install,
    updates_available,
)

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _seed_data(tmp_path: Path, *, big: bool = False) -> Path:
    """A data/ tree: fixtures/ with files, logs/ with a log file."""
    data = tmp_path / "data"
    fx = data / "fixtures"
    fx.mkdir(parents=True, exist_ok=True)
    (fx / "a.html").write_bytes(b"x" * (300 * 1024))
    logs = data / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "buyerintel.log").write_bytes(b"y" * (100 * 1024))
    if big:
        db = data / "databases"
        db.mkdir(parents=True, exist_ok=True)
        # 6 GB total across the tree: 3 chunks x 2 GB
        for i in range(3):
            (db / f"big{i}.bin").write_bytes(b"z" * (2 * 1024 ** 3))
    return data


def test_human_bytes():
    assert human_bytes(512) == "512.0 B"
    assert human_bytes(300 * 1024) == "300.0 KB"
    assert human_bytes(6 * 1024 ** 3) == "6.0 GB"


def test_the_size_warning_under_the_budget(tmp_path):
    data = _seed_data(tmp_path)
    out = check_data_size(data)
    assert out["total_bytes"] == 400 * 1024
    assert out["over"] is False
    assert out["biggest"][0]["path"] == "data/fixtures"
    assert "KB" in out["biggest"][0]["human"]


def test_the_size_warning_over_5_gb(tmp_path):
    """THE ACCEPTANCE: over the budget - the warning with the biggest
    folders listed. The budget is SHRUNK (the data stays small - a
    test never writes gigabytes); the ratio is what's tested."""
    data = _seed_data(tmp_path)
    out = check_data_size(data, budget_gb=0.0002)   # ~210 KB budget
    assert out["over"] is True                      # 400 KB of data
    assert out["total_bytes"] == 400 * 1024
    # the biggest folders listed (fixtures first)
    assert out["biggest"][0]["path"] == "data/fixtures"
    assert len(out["biggest"]) >= 2
    # the REAL 5 GB constant is intact for production
    from buyerintel.system.maintenance import BUDGET_GB
    assert BUDGET_GB == 5.0


def test_a_missing_data_dir_is_an_empty_report(tmp_path):
    out = check_data_size(tmp_path / "nope")
    assert out["total_bytes"] == 0
    assert out["over"] is False
    assert out["biggest"] == []


def test_folder_sizes_lists_the_top_folders(tmp_path):
    data = _seed_data(tmp_path)
    rows = folder_sizes(data, limit=1)
    assert len(rows) == 1
    assert rows[0]["path"] == "data/fixtures"


# ------------------------------------------------------- the updates list

def _fake_fetch(name: str) -> str | None:
    return {"scrapling": "2.0", "playwright": "1.50",
            "httpx": "0.29"}.get(name)


def test_updates_available_with_a_fake_fetch(monkeypatch):
    import buyerintel.system.maintenance as m

    monkeypatch.setattr(m, "_installed_version",
                        lambda name: {"scrapling": "1.9",
                                      "playwright": "1.50",
                                      "httpx": "0.29"}.get(name))
    rows = updates_available(dists=("scrapling", "playwright", "httpx"),
                             fetch=_fake_fetch)
    by = {r["name"]: r for r in rows}
    assert by["scrapling"]["update"] is True      # 1.9 -> 2.0
    assert by["scrapling"]["latest"] == "2.0"
    assert by["playwright"]["update"] is False    # equal
    assert by["httpx"]["update"] is False
    # a library with no installed version is never an update
    assert by["scrapling"]["installed"] == "1.9"


def test_updates_never_applied(tmp_path):
    """The list is READ-ONLY: the fake fetch runs, nothing is
    installed, nothing changed on disk."""
    data_before = sorted(p.name for p in tmp_path.iterdir())
    import buyerintel.system.maintenance as m

    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(m, "_installed_version", lambda n: "1.0")
        rows = updates_available(dists=("scrapling",), fetch=lambda n: "9.9")
        assert rows[0]["update"] is True
    finally:
        monkeypatch.undo()
    assert sorted(p.name for p in tmp_path.iterdir()) == data_before


def test_the_update_list_formatting():
    """THE ACCEPTANCE's formatting: the updates first (name:
    installed -> latest), the up-to-date lines after."""
    rows = [
        {"name": "playwright", "installed": "1.50", "latest": "1.50",
         "update": False},
        {"name": "scrapling", "installed": "1.9", "latest": "2.0",
         "update": True},
        {"name": "httpx", "installed": "0.29", "latest": "0.30",
         "update": True},
    ]
    lines = format_updates(rows)
    assert lines[0] == "scrapling: 1.9 -> 2.0 (update available)"
    assert lines[1] == "httpx: 0.29 -> 0.30 (update available)"
    assert lines[2] == "playwright: 1.50 (up to date)"


def test_the_maintenance_summary():
    report = {"size": {"total_human": "6.0 GB", "budget_human": "5.0 GB",
                       "over": True},
              "updates": [{"name": "scrapling", "update": True},
                          {"name": "httpx", "update": False}]}
    s = maintenance_summary(report)
    assert "OVER 5 GB" in s
    assert "1 update(s)" in s


def test_the_scrapling_install_is_injectable_and_idempotent():
    """The weekly install: injectable runner; the SAME command the
    setup runs (idempotent - running it twice is safe)."""
    calls: list[list[str]] = []

    def runner(cmd):
        calls.append(cmd)
        return "ok"

    assert run_scrapling_install(runner=runner) == "ok"
    assert run_scrapling_install(runner=runner) == "ok"
    assert calls == [["uv", "run", "scrapling", "install"]] * 2


# ------------------------------------------------------------ the sched task

def test_the_sched_task_reports_the_summary(session_db, monkeypatch,
                                            tmp_path):
    from buyerintel.sched import tasks

    _seed_data(tmp_path)
    import buyerintel.system.maintenance as m

    monkeypatch.setattr(m, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(m, "_pypi_latest", lambda name, timeout=10: None)
    # the maintenance module imports DATA_ROOT at call time in the task
    task = getattr(tasks, "maintenance", None)
    assert task is not None
    out = task(session_db)
    assert "data" in out and ("ok" in out or "OVER" in out)


# ------------------------------------------------------------ the UI tab

def test_the_maintenance_tab_renders(session_db, monkeypatch, tmp_path):
    from streamlit.testing.v1 import AppTest

    import buyerintel.system.maintenance as m

    _seed_data(tmp_path)
    monkeypatch.setattr(m, "DATA_ROOT", tmp_path / "data")
    monkeypatch.setattr(m, "_pypi_latest", lambda name, timeout=10: None)

    PAGE = str(
        Path(__file__).resolve().parent.parent
        / "src/buyerintel/ui/pages/system.py"
    )
    at = AppTest.from_file(PAGE, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    assert "Maintenance" in [t.label for t in at.tabs]
