# M10 Progress

The single memory between sessions (05_M10 section 0). Keep the current task, the proof
output of every finished task, files touched, the exact next step and every deviation
here. A task is done only when its acceptance command has been run and its real output
is pasted below.

Spec: `docs/05_M10_FULL_ACCESS.md`. Read order at session start: `01_SPEC.md`,
`02_WHAT_THE_USER_TOLD_ME.md`, `03_ADDITIONS.md`, `04_M9_PIPELINE.md` (sections 0-3 and
the sections a task cites), `05_M10_FULL_ACCESS.md`, `docs/M9_PROGRESS.md`, this file.

Live captures (rule A4) are logged in `docs/M10_CAPTURE_LOG.md`.

## Current

- Task: none in progress (M10.0.1 done and committed; see the Completed list).
- Files touched in M10.0.1: `docs/05_M10_FULL_ACCESS.md` (NEW - the owner-supplied M10
  spec saved byte-identical, sha256 `435AC5DE60E99D04AA1B7A1658FB0E8C0EEE9F29682160FDE332A77CF730AC6A`),
  `README.md` (+3 documentation-table rows), this file, `docs/M10_CAPTURE_LOG.md` (NEW),
  `docs/DECISIONS.md` (+4 rows: all-access-on overrides, free-tier-only, boundary A2,
  Windows 10 correction).
- Next exact step: start M10.0.2 (A3: `buyerintel/redact.py::redact(text)` + the logging
  filter; verify `.gitignore` covers `config/secrets.yaml`, `config/proxies.txt`, `data/`,
  `.env`; add `config/secrets.example.yaml` and extend `.env.example` with the section-5
  key names. Acceptance: `git check-ignore -v` prints a rule for each, and
  `uv run pytest tests/test_redact.py -q` passes).

## Completed (task, date, proof)

Each line: the task, what it delivered, then the acceptance command and its real output.

- [x] **M10.0.1** (2026-11-30) Spec at `docs/05_M10_FULL_ACCESS.md` (saved byte-identical
  from the owner-supplied file `docs/M10 Build Specification Full Access Layer, All Search
  Engines, Google Maps.md`; the owner-supplied copy was REMOVED after the byte-identical
  sha256 check - the M9.0.1 convention, DECISIONS 2026-11-23), README documentation-table
  rows, `docs/M10_PROGRESS.md` and `docs/M10_CAPTURE_LOG.md` created, DECISIONS rows for:
  (1) the owner's decision that all access capabilities are on (the section-1 overrides),
  (2) the free-tier-only constraint (section 5.1), (3) the retained boundary A2 (public
  pages only; never log in, never use the owner's cookies or accounts), (4) the correction
  that the owner's PC runs Windows 10 (earlier documents say Windows 11; treat them as
  Windows 10). Acceptance: 'the files exist and are committed'. Proof:

  ```text
  $ uv run python <temp>/m1001_save_spec.py
  src : 435AC5DE60E99D04AA1B7A1658FB0E8C0EEE9F29682160FDE332A77CF730AC6A
  dst : 435AC5DE60E99D04AA1B7A1658FB0E8C0EEE9F29682160FDE332A77CF730AC6A
  identical: True
  bytes: 122547

  $ git log -1 --format='%s'
  M10.0.1: M10 spec at docs/05_M10_FULL_ACCESS.md, progress + capture log, README + DECISIONS rows

  $ git status --porcelain
  (clean - everything committed)
  ```

  No ruff run: the touched files are Markdown (ruff does not lint Markdown; the R-loop's
  ruff step applies to code files).

## Open deviations (also in DECISIONS.md)

- The README 'Security rules' paragraph still says 'FlareSolverr and the CAPTCHA solver
  stay OFF by default behind their config flags' - superseded by 05_M10 section 1 (both
  are ON). It is corrected in task M10.0.3, when the config flags themselves flip; doing
  it here would make the README promise flags that are still false in config.

## Known issues

(none yet)

## Unverified items (per rule A4: hypotheses, not facts)

- Everything in 05_M10 section 2.3 (provider documents) and the section 9.1 detector
  signals: each needs a live capture or a provider page opened on the day of use, logged
  in `docs/M10_CAPTURE_LOG.md`.
