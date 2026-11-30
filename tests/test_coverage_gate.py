"""The coverage gates (04_M9 M9.7.4 - tests BEFORE the measurement):
overall >= 80, intake/, pipeline/, imports/, sources/ >= 90, cli.py
>= 60. The test measures the EXISTING .coverage data (written by
`uv run pytest --cov=src/buyerintel`) and skips honestly when the run
was not a coverage run.
"""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# the spec's gates (M9.7.4)
PACKAGE_GATES: dict[str, int] = {
    "src/buyerintel/intake/": 90,
    "src/buyerintel/pipeline/": 90,
    "src/buyerintel/imports/": 90,
    "src/buyerintel/sources/": 90,
}
CLI_GATE = ("src/buyerintel/cli.py", 60)
OVERALL_GATE = 80


def _summaries() -> dict:
    """coverage json over the existing .coverage data."""
    from buyerintel.config import CONFIG_DIR

    repo = CONFIG_DIR.parent
    if not (repo / ".coverage").exists():
        pytest.skip("no .coverage - run `uv run pytest --cov=src/buyerintel`")
    out = repo / ".coverage_gate.json"
    proc = subprocess.run(
        [sys.executable, "-m", "coverage", "json", "-o", str(out),
         "--fail-under=0"],
        cwd=repo, capture_output=True, text=True)
    if proc.returncode not in (0, 2):
        pytest.fail(f"coverage json failed: {proc.stderr[-400:]}")
    return json.loads(out.read_text(encoding="utf-8"))


def _pct(summary: dict) -> float:
    return summary["percent_covered"]


def test_overall_coverage_gate():
    data = _summaries()
    overall = _pct(data["totals"])
    assert overall >= OVERALL_GATE, f"overall {overall:.1f}% < {OVERALL_GATE}%"


def test_package_coverage_gates():
    data = _summaries()
    files = data["files"]
    for prefix, gate in PACKAGE_GATES.items():
        covered = statements = 0
        for path, summary in files.items():
            norm = path.replace("\\", "/")
            if norm.startswith(prefix):
                covered += summary["summary"]["covered_lines"]
                statements += summary["summary"]["num_statements"]
        assert statements, f"no measured files under {prefix}"
        pct = 100.0 * covered / statements
        assert pct >= gate, f"{prefix} {pct:.1f}% < {gate}%"


def test_cli_coverage_gate():
    data = _summaries()
    for path, summary in data["files"].items():
        if path.replace("\\", "/").endswith("buyerintel/cli.py"):
            pct = _pct(summary["summary"])
            gate = CLI_GATE[1]
            assert pct >= gate, f"cli.py {pct:.1f}% < {gate}%"
            return
    pytest.fail("cli.py was not measured")
