"""`buyerintel canary` (04_M9 s7.7 line 573 + s10.4 page 9's Canary tab,
task M9.7.1 - tests BEFORE implementation).

The canary re-runs every hand recipe against its saved fixture
(offline, must always pass) and - when online - re-probes up to 3
active sources, reporting any whose rows dropped under half of
last_rows. The report is written to data/canary.json and its failures
are listed on the System page.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml
from typer.testing import CliRunner

import buyerintel.sources.canary as canary
from buyerintel.db.models import Source

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

L1_FIXTURE = Path(__file__).resolve().parent.parent / "tests/fixtures/sites/L1/table.html"


def _db():
    from buyerintel.db.engine import get_session

    return get_session()


def _write_yaml(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    return path


def _good_recipe(fixture: Path | None = None) -> dict:
    return {
        "host": "example.com",
        "verified_on": "2026-11-27",
        "fixture": str(fixture or L1_FIXTURE),
        "scenarios": ["L1"],
        "list_url": "https://example.com/list",
    }


def _sites(tmp_path: Path) -> Path:
    sites = tmp_path / "sites"
    _write_yaml(sites / "example_com.yaml", _good_recipe())
    return sites


# ---------------------------------------------------------------- offline


def test_offline_passes_on_a_good_recipe(tmp_path):
    report = canary.run_offline(sites_dir=_sites(tmp_path))
    assert report["checked"] == 1
    assert report["passed"] == 1
    r = report["results"][0]
    assert r["recipe"] == "example_com"
    assert r["ok"] is True
    assert r["winner"] == "L1"
    assert r["rows"] >= 5
    assert report["ran_at"]


def test_offline_fails_on_a_missing_fixture(tmp_path):
    sites = tmp_path / "sites"
    _write_yaml(sites / "gone_com.yaml", _good_recipe(fixture=tmp_path / "nope.html"))
    report = canary.run_offline(sites_dir=sites)
    assert report["checked"] == 1 and report["passed"] == 0
    r = report["results"][0]
    assert r["ok"] is False
    assert "fixture" in " ".join(r["notes"]).lower()


def test_offline_fails_on_an_invalid_recipe(tmp_path):
    """A hand recipe without verified_on/fixture is IGNORED by the
    loader - the canary reports it as a failure (it must always pass)."""
    sites = tmp_path / "sites"
    _write_yaml(sites / "bad_com.yaml", {"host": "bad.example", "scenarios": ["L1"]})
    report = canary.run_offline(sites_dir=sites)
    assert report["checked"] == 1 and report["passed"] == 0
    assert report["results"][0]["ok"] is False


def test_offline_fails_when_no_scenario_wins(tmp_path):
    sites = tmp_path / "sites"
    empty = tmp_path / "empty.html"
    empty.write_text("<html><body><p>nothing here</p></body></html>", encoding="utf-8")
    _write_yaml(sites / "empty_com.yaml", _good_recipe(fixture=empty))
    report = canary.run_offline(sites_dir=sites)
    r = report["results"][0]
    assert r["ok"] is False
    assert r["rows"] == 0
    assert r["error_class"] in ("no_list", "parse_empty")


def test_learned_files_are_skipped_not_failed(tmp_path):
    sites = _sites(tmp_path)
    _write_yaml(
        sites / "_learned" / "learned_example.yaml",
        {
            "host": "learned.example",
            "learned_on": "2026-11-27",
            "scenario": "L1",
            "scenarios": ["L1"],
        },
    )
    report = canary.run_offline(sites_dir=sites)
    assert report["checked"] == 1  # only the hand recipe
    assert report["skipped"] == [
        {"recipe": "learned_example", "reason": "learned file (no fixture)"}
    ]


# ------------------------------------------------------------------- file


def test_report_roundtrip(tmp_path, monkeypatch):
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    assert canary.load_report() is None  # nothing written yet
    report = canary.run_offline(sites_dir=_sites(tmp_path))
    target = canary.save_report(report)
    assert target.exists() and target.name == "canary.json"
    loaded = canary.load_report()
    assert loaded["ran_at"] == report["ran_at"]
    assert loaded["passed"] == report["passed"]
    assert json.loads(target.read_text(encoding="utf-8"))["ran_at"]


# ----------------------------------------------------------------- online


def _seed_active_sources(n: int):
    from buyerintel.db.engine import get_session

    s = get_session()
    ids = []
    for i in range(n):
        row = Source(
            url=f"https://s{i}.example/list",
            host=f"s{i}.example",
            status="active",
            last_rows=100 if i == 0 else 40,
        )
        s.add(row)
        s.flush()
        ids.append(row.id)
    s.commit()
    s.close()
    return ids


def test_online_probe_limits_to_3_and_reports_drops(session_db, monkeypatch):
    from buyerintel.sources.probe import ProbeReport

    _seed_active_sources(4)
    reports = [
        ProbeReport(ok=True, status="active", rows_found=30),  # 30 < 50: drop
        ProbeReport(ok=True, status="active", rows_found=45),  # holds
        ProbeReport(ok=False, status="failing", error_class="blocked", rows_found=0),  # not ok
    ]
    monkeypatch.setattr(canary, "probe_source", lambda session, src: reports.pop(0))
    rows = canary.run_online_probe(_db(), limit=3)
    assert len(rows) == 3  # only 3 of the 4
    assert rows[0]["dropped"] is True  # under half of 100
    assert rows[1]["dropped"] is False
    assert rows[2]["dropped"] is True  # the probe failed


def test_online_probe_only_active_sources(session_db, monkeypatch):
    from buyerintel.db.engine import get_session
    from buyerintel.sources.probe import ProbeReport

    s = get_session()
    s.add(
        Source(
            url="https://dormant.example/", host="dormant.example", status="dormant", last_rows=10
        )
    )
    s.commit()
    s.close()
    _seed_active_sources(1)
    seen = []

    def _record(session, src):
        seen.append(src.url)
        return ProbeReport(ok=True, status="active", rows_found=50)

    monkeypatch.setattr(canary, "probe_source", _record)
    rows = canary.run_online_probe(_db(), limit=3)
    assert seen == ["https://s0.example/list"]  # only the active one
    assert all("dormant.example" not in r["url"] for r in rows)


# -------------------------------------------------------------------- CLI


def test_cli_canary_offline_pass(tmp_path, monkeypatch):
    import buyerintel.config as config
    from buyerintel.cli import app

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    runner = CliRunner()
    result = runner.invoke(app, ["canary", "--sites-dir", str(_sites(tmp_path))])
    assert result.exit_code == 0, result.output
    assert "checked 1" in result.output
    assert "passed 1" in result.output
    assert "failed 0" in result.output
    assert (tmp_path / "canary.json").exists()  # the System page's file


def test_cli_canary_offline_fails(tmp_path, monkeypatch):
    import buyerintel.config as config
    from buyerintel.cli import app

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    sites = tmp_path / "sites"
    _write_yaml(sites / "gone_com.yaml", _good_recipe(fixture=tmp_path / "nope.html"))
    runner = CliRunner()
    result = runner.invoke(app, ["canary", "--sites-dir", str(sites)])
    assert result.exit_code == 1, result.output
    assert "FAIL" in result.output
    assert "gone_com" in result.output


def test_cli_canary_online_probes(session_db, monkeypatch, tmp_path):
    import buyerintel.config as config
    from buyerintel.cli import app
    from buyerintel.sources.probe import ProbeReport

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    _seed_active_sources(2)
    monkeypatch.setattr(
        canary,
        "probe_source",
        lambda session, src: ProbeReport(ok=True, status="active", rows_found=60),
    )
    runner = CliRunner()
    result = runner.invoke(app, ["canary", "--sites-dir", str(_sites(tmp_path)), "--online"])
    assert result.exit_code == 0, result.output
    assert "probed 2" in result.output
    loaded = canary.load_report()
    assert len(loaded["online"]) == 2
    assert loaded["online"][0]["dropped"] is False  # 60 >= 100/2: holds
    assert loaded["online"][1]["dropped"] is False


# ------------------------------------------------ gap paths (M9.7.4)


def test_run_all_saves_and_returns(session_db, tmp_path, monkeypatch):
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    report = canary.run_all(_db(), online=False, sites_dir=_sites(tmp_path))
    assert report["checked"] == 1
    assert (tmp_path / "canary.json").exists()   # save_report ran
    assert canary.load_report()["ran_at"] == report["ran_at"]


def test_online_probe_crash_is_recorded_as_a_failure(session_db, monkeypatch):
    """A probe that RAISES becomes a failure entry (with the exception
    in the notes) - the canary reports breakage, it does not crash."""
    from buyerintel.db.models import Source as _S

    def _boom(session, src):
        raise RuntimeError("browser exploded")

    s = _db()
    s.add(_S(url="https://crash.example/", host="crash.example",
             status="active", last_rows=50))
    s.commit()
    s.close()
    monkeypatch.setattr(canary, "probe_source", _boom)
    rows = canary.run_online_probe(_db(), limit=3)
    assert len(rows) == 1
    assert rows[0]["ok"] is False and rows[0]["dropped"] is True
    assert "browser exploded" in " ".join(rows[0]["notes"])


def test_offline_unreadable_fixture_is_a_failure(tmp_path):
    sites = tmp_path / "sites"
    _write_yaml(sites / "dir_com.yaml",
                _good_recipe(fixture=tmp_path))   # a DIRECTORY, not a file
    report = canary.run_offline(sites_dir=sites)
    r = report["results"][0]
    assert r["ok"] is False
    assert "fixture unreadable" in " ".join(r["notes"])


def test_run_all_with_online_probes(session_db, tmp_path, monkeypatch):
    """run_all(online=True) runs the probe too (canary.py's branch)."""
    import buyerintel.config as config

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    seen = []

    def _fake_probe(session):
        seen.append(True)
        return [{"source_id": 1, "name": "x", "url": "u", "ok": True,
                 "rows_found": 5, "last_rows": 5, "dropped": False,
                 "notes": []}]

    monkeypatch.setattr(canary, "run_online_probe", _fake_probe)
    report = canary.run_all(_db(), online=True, sites_dir=_sites(tmp_path))
    assert seen == [True]
    assert report["online"] and report["online"][0]["dropped"] is False
