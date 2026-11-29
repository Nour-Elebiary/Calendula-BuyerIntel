"""The README rewrite (04_M9 M9.7.3 - tests BEFORE the rewrite).

The README must cover: setup, how to run the UI and the worker on
Windows (PowerShell commands - spec 12.5), the three doors, the
pipeline diagram from section 3, and troubleshooting. Every
`buyerintel <command>` mentioned must be a real CLI command.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import typer.main

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

README = Path(__file__).resolve().parent.parent / "README.md"


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def _section(title: str) -> str:
    """The text under one '## <title>' heading (case-insensitive)."""
    lines = _readme().split("\n")
    start = None
    for i, line in enumerate(lines):
        if line.startswith("## ") and title.lower() in line.lower():
            start = i + 1
            break
    assert start is not None, f"section '{title}' missing"
    end = len(lines)
    for j in range(start, len(lines)):
        if lines[j].startswith("## "):
            end = j
            break
    return "\n".join(lines[start:end])


def test_readme_has_the_required_sections():
    text = _readme()
    for heading in (
        "Setup",
        "UI",
        "worker",
        "three doors",
        "Pipeline",
        "Troubleshooting",
    ):
        assert any(
            line.startswith("## ") and heading.lower() in line.lower() for line in text.split("\n")
        ), heading


def test_readme_commands_are_real():
    """Every `buyerintel <cmd>` in the README is a registered command
    (docs vs code: no invented commands)."""
    from buyerintel.cli import app

    real = set(typer.main.get_command(app).commands)
    mentioned = set(re.findall(r"buyerintel\s+([a-z0-9-]+)", _readme()))
    assert mentioned, "no buyerintel commands in the README"
    unknown = mentioned - real
    assert not unknown, f"invented commands: {unknown}"


def test_readme_documents_the_three_doors_and_the_diagram():
    text = _readme()
    for marker in ("DOOR A", "DOOR B", "DOOR C", "INTAKE", "work_item"):
        assert marker in text, marker
    # the diagram's handoff principle (P2): the shared job queue
    assert "SHARED JOB QUEUE" in text


def test_readme_worker_command_matches_the_seam():
    """The worker section documents the same command the UI's spawn
    seam runs (`buyerintel work --max-idle ...`)."""
    section = _section("worker")
    assert "work" in section and "--max-idle" in section


def test_readme_setup_mentions_uv_and_the_schema():
    section = _section("Setup")
    assert "uv sync" in section
    assert "db-upgrade" in section


def test_readme_troubleshooting_names_the_real_remedies():
    section = _section("Troubleshooting")
    for remedy in ("pipeline-status", "search-selftest", "canary", "backup"):
        assert remedy in section, remedy
