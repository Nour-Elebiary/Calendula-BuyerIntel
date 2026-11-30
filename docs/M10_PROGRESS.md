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

- Task: none in progress (M10.0.2 done and committed; see the Completed list).
- Files touched in M10.0.2: `src/buyerintel/redact.py` (NEW - `redact(text)` +
  `RedactFilter`), `src/buyerintel/logging_setup.py` (the filter on both handlers),
  `tests/test_redact.py` (NEW, 14 tests), `.gitignore` (+`config/proxies.txt`),
  `config/secrets.example.yaml` (NEW), `.env.example` (+7 solver/search keys),
  `docs/M10_CAPTURE_LOG.md` (+1 line), `docs/DECISIONS.md` (+1 row), this file.
- Next exact step: start M10.0.3 (section 5: `access/config.py` (pydantic, unknown keys
  rejected) and `config/access.yaml` with the values of sections 5 and 5.1; set
  `rung4_botasaurus`/`rung5_flaresolverr`/`rung6_captcha` to `true` in `config/enrich.yaml`,
  `escalation.flaresolverr.enabled` + `escalation.captcha_solver.enabled` to `true` in
  `config/engines.yaml`, `mode: auto` + `respect_robots_txt: false` in `config/network.yaml`.
  Acceptance: a test loads `access.yaml` and rejects a copy with an unknown key;
  `Select-String -Path config/enrich.yaml -Pattern 'rung[456]'` shows `true`).

## Completed (task, date, proof)

Each line: the task, what it delivered, then the acceptance command and its real output.

- [x] **M10.0.2** (2026-11-30) (A3) `buyerintel/redact.py`: `redact(text)` masks
  `scheme://user:pass@host` (username kept), `Bearer <token>`, query params named
  key/token/password/apikey/api_key/access_token/client_secret, name/value pairs whose
  NAME has a secret-word component (`nopecha_api_key=...`, `api_key: ...`), and
  OpenAI-shaped `sk-` keys; a value that is itself a key NAME (e.g. `twocaptcha_api_key`,
  the `key_secret:` slot reference) is left alone so logs stay readable; idempotent,
  never raises. `RedactFilter` attached to BOTH handlers of `setup_logging` (handler
  filters apply to child loggers' records; logger filters do not). `.gitignore` now
  covers `config/proxies.txt`; `config/secrets.example.yaml` and the extended
  `.env.example` seed the section-5 key names (`twocaptcha`, `capsolver`, `capmonster`,
  `anticaptcha`, `nopecha`, `brave`, `google_cse_api_key`, `google_cse_id`). Acceptance:
  `git check-ignore -v config/proxies.txt config/secrets.yaml data/x` prints a matching
  rule for each, and `uv run pytest tests/test_redact.py -q` passes. Proof:

  ```text
  $ git check-ignore -v config/proxies.txt config/secrets.yaml data/x; echo "EXIT=$LASTEXITCODE"
  .gitignore:3:config/proxies.txt	config/proxies.txt
  .gitignore:2:config/secrets.yaml	config/secrets.yaml
  .gitignore:8:data/	data/x
  EXIT=0

  $ uv run pytest tests/test_redact.py -q
  ..............                                                           [100%]
  # 14 passed (junitxml: tests=14 failures=0 errors=0)

  $ uv run pytest    # full suite after the last ruff pass
  1165 passed, 3 skipped   (junitxml: tests=1165 failures=0 errors=0 skipped=3)
  # the 3 skips are tests/test_coverage_gate.py without a .coverage (by design, M9.7.4)

  $ uv run ruff check src/buyerintel/redact.py src/buyerintel/logging_setup.py tests/test_redact.py
  All checks passed!
  ```

  Rule A4: no external surface parsed in this task (no HTML parser, challenge detector
  or solver payload); the confirmed formats (proxies.txt line format, the section-5 key
  names) come from `docs/05_M10_FULL_ACCESS.md` section 5, read 2026-11-30 - logged as
  the first line of `docs/M10_CAPTURE_LOG.md`.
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
