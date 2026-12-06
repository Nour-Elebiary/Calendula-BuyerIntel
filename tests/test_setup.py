"""SETUP tests (05_M10 section 17.3 + task M10.A.1 - tests BEFORE the
code, in scripts/setup.ps1 + buyerintel/setup.py + cli setup-check).

The acceptance:
- the PowerShell parses cleanly
  ([System.Management.Automation.Language.Parser]::ParseFile reports
  no errors);
- `setup.ps1 -DryRun` lists every step and changes NOTHING (a
  directory snapshot before/after);
- the Python part (setup-check's prerequisites) is tested here.

A7: no network - the parse and DryRun tests run local processes only
(DryRun never calls uv/python - see DECISIONS); the setup-check unit
tests fake the environment (shutil.which, the config files, the DB).
A3: no secret VALUE may appear in any output - pinned with a fake
key.
"""
from __future__ import annotations

import hashlib
import re
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "scripts" / "setup.ps1"
REGISTER = PROJECT_ROOT / "scripts" / "register_tasks.ps1"
UNREGISTER = PROJECT_ROOT / "scripts" / "unregister_tasks.ps1"

SNAPSHOT_ROOTS = ["config", "tools", "docs", "data"]
SNAPSHOT_FILES = [".env", ".gitignore"]


def _snapshot() -> dict:
    """relpath -> sha256 for everything under the snapshot roots that
    exists (data/ may be absent entirely)."""
    import os

    state: dict[str, str] = {}
    for entry in SNAPSHOT_FILES:
        p = PROJECT_ROOT / entry
        if p.is_file():
            state[entry] = hashlib.sha256(
                p.read_bytes()).hexdigest()
    for root in SNAPSHOT_ROOTS:
        base = PROJECT_ROOT / root
        if not base.is_dir():
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for fn in filenames:
                p = Path(dirpath) / fn
                rel = str(p.relative_to(PROJECT_ROOT))
                try:
                    state[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
                except OSError:
                    state[rel] = "<unreadable>"
    return state


# --------------------------------------------------- the parse test (A.1)

def test_setup_ps1_parses_cleanly():
    """[System.Management.Automation.Language.Parser]::ParseFile
    reports no errors - the acceptance's exact check, in a TEST."""
    assert SCRIPT.is_file()
    ps = f"""
$tokens = $null; $errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
    '{SCRIPT}', [ref]$tokens, [ref]$errors) | Out-Null
if ($errors -and $errors.Count -gt 0) {{
    $errors | ForEach-Object {{ Write-Output ("ERR: " + $_.Message) }}
    exit 1
}}
Write-Output 'PARSE-OK'
"""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                         capture_output=True, text=True, timeout=120)
    assert "PARSE-OK" in out.stdout, out.stdout + out.stderr


# ------------------------------------------- the extras guard (M10.9.15)

def test_setup_ps1_syncs_all_extras():
    """The regression pin (the 2026-12-05 live finding): setup's
    `uv sync` carried ONLY --extra stealth, so every extra adopted
    AFTER M10.A.1 (osint, captcha-local, stealth-camoufox,
    stealth-hcaptcha, translation, pdf-lists) was PRUNED on the next
    setup run - six capabilities silently gone. The sync line must be
    --all-extras (or name EVERY extras group in pyproject.toml)."""
    pyproject = SCRIPT.parent.parent / "pyproject.toml"
    text = pyproject.read_text(encoding="utf-8")
    m = re.search(r"\[project\.optional-dependencies\](.*?)(?:\n\[|\Z)",
                  text, re.S)
    assert m, "the optional-dependencies table not found"
    extras = set(re.findall(r"^([a-z][a-z0-9-]*) = \[", m.group(1), re.M))
    extras.discard("dev")   # the test tooling, not a capability
    assert extras, "no extras found - the regex broke"
    setup = SCRIPT.read_text(encoding="utf-8")
    if "--all-extras" in setup:
        return
    for extra in extras:
        assert f"--extra {extra}" in setup, (
            f"setup.ps1's uv sync would prune the {extra!r} extra - "
            "a bare/partial sync REMOVES optional dependencies (the "
            "M10.A.1 botasaurus finding, repeated 2026-12-05)")


# ------------------------------------------------ the DryRun test (A.1)

def test_setup_ps1_dryrun_lists_every_step_and_changes_nothing():
    """The acceptance: -DryRun lists every step and changes nothing - a
    directory snapshot before and after is IDENTICAL (no config files,
    no tools/, no data/logs, no .env)."""
    before = _snapshot()
    out = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(SCRIPT), "-DryRun", "-SkipFlareSolverr"],
        capture_output=True, text=True, timeout=600, cwd=str(PROJECT_ROOT))
    assert out.returncode == 0, (out.stdout + out.stderr)[-800:]
    after = _snapshot()
    assert before == after, (
        "DryRun changed: "
        + str({k: (before.get(k), after.get(k))
               for k in set(before) | set(after)
               if before.get(k) != after.get(k)})[:600])
    # EVERY step is listed
    for step in ("uv", "git", "uv sync", "browser", "config", "FlareSolverr",
                 "db-upgrade", "setup-keys", "proxy", "scheduled",
                 "capture-all", "access-selftest", "SETUP_REPORT"):
        assert step.lower() in out.stdout.lower(), (
            f"step {step!r} missing from the DryRun listing")


def test_setup_ps1_reset_removes_only_setup_created_files(tmp_path):
    """-Reset (the logic is in Python: setup.reset_created - the script
    is a thin wrapper): only what setup created goes - a config file
    byte-identical to its template (untouched), the tools folder, the
    setup logs. An owner-edited file is kept; a dry run removes
    nothing."""
    from buyerintel import setup as setup_mod

    untouched = tmp_path / "secrets.yaml"
    untouched.write_bytes(b"a: \nb: \n")           # == the template
    edited = tmp_path / "proxies.txt"
    edited.write_bytes(b"# my proxies\n1.2.3.4:80\n")
    template = tmp_path / "secrets.example.yaml"
    template.write_bytes(b"a: \nb: \n")
    tools = tmp_path / "tools" / "flaresolverr"
    tools.mkdir(parents=True)
    (tools / "flaresolverr.exe").write_bytes(b"x")
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "setup-1.log").write_bytes(b"x")

    for dry in (True, False):
        removed = setup_mod.reset_created(
            config_extras={"secrets.yaml": (untouched, template),
                           "proxies.txt": (edited, None)},
            tools_dir=tmp_path / "tools",
            logs_dir=logs, dry_run=dry)
        names = [p.name for p in removed]
        assert "secrets.yaml" in names and "proxies.txt" not in names
        if dry:
            # a dry run removes NOTHING - the would-list only
            assert untouched.is_file() and edited.is_file()
            assert tools.exists() and (logs / "setup-1.log").exists()
    assert not untouched.is_file()          # == template: setup's file
    assert edited.is_file()                 # owner-edited: kept
    assert not tools.exists()
    assert not (logs / "setup-1.log").exists()


# ------------------------------------------ the Python part (setup-check)

def test_prerequisites_reports_each_prerequisite(monkeypatch, tmp_path):
    from buyerintel import setup as setup_mod

    monkeypatch.setattr(setup_mod.shutil, "which",
                        lambda name: None)        # no git, no uv
    monkeypatch.setattr(setup_mod, "PROJECT_ROOT", tmp_path)
    rows = setup_mod.prerequisites()
    names = {r["name"] for r in rows}
    assert {"git", "uv", "python dependencies", "config access.yaml",
            "config secrets.yaml", "config proxies.txt", ".env",
            ".gitignore", "database revision", "FlareSolverr",
            "solver keys"} <= names
    by_name = {r["name"]: r for r in rows}
    assert by_name["git"]["state"] == "missing"
    assert by_name["uv"]["state"] == "missing"
    assert by_name["config access.yaml"]["state"] == "missing"
    assert by_name["FlareSolverr"]["state"] == "missing"


def test_prerequisites_ok_when_present(monkeypatch, tmp_path):
    from buyerintel import setup as setup_mod

    monkeypatch.setattr(setup_mod.shutil, "which",
                        lambda name: "C:/tools/fake")
    monkeypatch.setattr(setup_mod, "PROJECT_ROOT", tmp_path)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "access.yaml").write_text("proxies: {}\n")
    (tmp_path / "config" / "secrets.yaml").write_text(
        "nopecha_api_key: S3CRET-VALUE\n")
    (tmp_path / "config" / "proxies.txt").write_text("# none\n")
    (tmp_path / ".env").write_text("X=1\n")
    (tmp_path / ".gitignore").write_text(
        "tools/\n.env\nconfig/secrets.yaml\nconfig/proxies.txt\ndata/\n")
    # the keys state reads the real config/secrets.yaml (load_secrets is
    # not PROJECT_ROOT-aware) - the env fallback makes one key set
    monkeypatch.setenv("NOPECHA_API_KEY", "S3CRET-VALUE")
    rows = setup_mod.prerequisites()
    by_name = {r["name"]: r for r in rows}
    assert by_name["git"]["state"] == "ok"
    assert by_name["uv"]["state"] == "ok"
    assert by_name["config access.yaml"]["state"] == "ok"
    assert by_name["config secrets.yaml"]["state"] == "ok"
    assert by_name[".env"]["state"] == "ok"
    assert by_name[".gitignore"]["state"] == "ok"
    keys = by_name["solver keys"]
    assert "nopecha_api_key" in str(keys["detail"])
    # A3: never the value
    assert "S3CRET-VALUE" not in str(keys["detail"])
    assert "S3CRET-VALUE" not in str(rows)


def test_setup_check_cli_lists_prerequisites(session_db, capsys):
    from typer.testing import CliRunner

    from buyerintel.cli import app

    result = CliRunner().invoke(app, ["setup-check"])
    assert result.exit_code == 0, result.output
    for name in ("git", "uv", "access.yaml", "FlareSolverr"):
        assert name in result.output
    assert "missing" in result.output or "ok" in result.output


# ------------------------------------- the scheduled tasks (M10.A.6)

def test_register_and_unregister_tasks_parse_cleanly():
    """The A.1 parse check, applied to both task scripts."""
    for script in (REGISTER, UNREGISTER):
        assert script.is_file()
        ps = f"""
$tokens = $null; $errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
    '{script}', [ref]$tokens, [ref]$errors) | Out-Null
if ($errors -and $errors.Count -gt 0) {{
    $errors | ForEach-Object {{ Write-Output ("ERR: " + $_.Message) }}
    exit 1
}}
Write-Output 'PARSE-OK'
"""
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=120)
        assert "PARSE-OK" in out.stdout, script.name + ": " + out.stdout + out.stderr


def test_register_tasks_dryrun_lists_every_task_and_registers_nothing():
    """The A.6 acceptance: -DryRun prints the tasks and registers
    nothing - the five task names, the commands they would run, and
    NO BuyerIntel-* task existing afterwards."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(REGISTER), "-DryRun"],
        capture_output=True, text=True, timeout=180)
    assert "DRY RUN" in out.stdout, out.stdout + out.stderr
    for name in ("BuyerIntel-FlareSolverr", "BuyerIntel-Worker-Logon",
                 "BuyerIntel-Scheduler", "BuyerIntel-Worker-Nightly",
                 "BuyerIntel-Backup",
                 "BuyerIntel-Selftest", "BuyerIntel-SearchHeal"):
        assert name in out.stdout, name
    # the commands carry the nightly worker's max-idle and the backup
    assert "--max-idle 600" in out.stdout
    assert "backup" in out.stdout and "access-selftest --engines" in out.stdout
    # DryRun registers NOTHING: the BuyerIntel-* task list is IDENTICAL
    # before and after (the twice-run premise - on a machine where the
    # tasks ARE registered live, absence is not the assertion; identity
    # of state is)
    def _task_state():
        check = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-ScheduledTask -TaskName 'BuyerIntel-*' "
             "-ErrorAction SilentlyContinue | Select-Object -ExpandProperty "
             "TaskName) -join ','"],
            capture_output=True, text=True, timeout=120)
        return check.stdout.strip()
    before = _task_state()
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(REGISTER), "-DryRun"],
        capture_output=True, text=True, timeout=180)
    assert _task_state() == before   # DryRun changed nothing


# ------------------------------- the desktop UI launcher (M10.9.28)

UI_LAUNCHER = PROJECT_ROOT / "scripts" / "start_ui.ps1"
SHORTCUT_MAKER = PROJECT_ROOT / "scripts" / "make_desktop_shortcut.ps1"
UI_ICON = PROJECT_ROOT / "scripts" / "ui_icon.ico"


def test_ui_launcher_and_shortcut_scripts_parse_cleanly():
    """The A.1 parse check, applied to the launcher pair."""
    for script in (UI_LAUNCHER, SHORTCUT_MAKER):
        assert script.is_file(), f"{script.name} missing"
        ps = f"""
$tokens = $null; $errors = $null
[System.Management.Automation.Language.Parser]::ParseFile(
    '{script}', [ref]$tokens, [ref]$errors) | Out-Null
if ($errors -and $errors.Count -gt 0) {{
    $errors | ForEach-Object {{ Write-Output ("ERR: " + $_.Message) }}
    exit 1
}}
Write-Output 'PARSE-OK'
"""
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, text=True, timeout=120)
        assert "PARSE-OK" in out.stdout, script.name + ": " + out.stdout + out.stderr


def test_ui_launcher_is_the_guarded_start_with_the_browser_open():
    """The launcher's contract: (1) GUARDED - a UI already listening
    on 127.0.0.1:8501 is left alone (a second instance would fail to
    bind); (2) otherwise `uv run buyerintel serve` starts MINIMIZED;
    (3) the port is polled before the browser opens; (4) the browser
    opens at the local URL - never a remote host."""
    text = UI_LAUNCHER.read_text(encoding="utf-8")
    assert "8501" in text                          # the UI's port
    assert "buyerintel" in text and "serve" in text
    assert "Get-Command uv" in text                # the uv resolution
    assert "-WindowStyle Minimized" in text        # the console tucked away
    assert "Start-Process" in text and "http://127.0.0.1" in text
    # the guard: the TCP probe before starting
    assert "Net.Sockets.TcpClient" in text


def test_make_desktop_shortcut_dryrun_creates_nothing():
    """-DryRun prints what it would create and changes NOTHING: the
    desktop link's state (absence, or when present its size + mtime)
    is IDENTICAL before and after (the twice-run premise, like
    register_tasks). The check NEVER deletes the owner's icon."""
    probe = """
$desktop = [Environment]::GetFolderPath('Desktop')
$target = Join-Path $desktop 'Calendula BuyerIntel.lnk'
if (Test-Path $target) {
    $i = Get-Item $target
    Write-Output ("present:" + $i.Length + ":" + $i.LastWriteTimeUtc.Ticks)
} else {
    Write-Output "absent"
}
"""

    def lnk_state() -> str:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", probe],
                           capture_output=True, text=True, timeout=120)
        return r.stdout.strip()

    before = lnk_state()
    out = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
         "-File", str(SHORTCUT_MAKER), "-DryRun"],
        capture_output=True, text=True, timeout=180)
    assert "DRY RUN" in out.stdout, out.stdout + out.stderr
    assert "Calendula BuyerIntel.lnk" in out.stdout
    assert lnk_state() == before

