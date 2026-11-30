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

- Task: none in progress (M10.0.3 done and committed; see the Completed list).
- Files touched in M10.0.3: `src/buyerintel/access/__init__.py` (NEW package),
  `src/buyerintel/access/config.py` (NEW - strict pydantic models + `load_access_config`),
  `config/access.yaml` (NEW - the exact section-5 + 5.1 values), `config/enrich.yaml`
  (ladder rungs 4/5/6 -> true), `config/engines.yaml` (escalation flaresolverr +
  captcha_solver enabled -> true), `config/network.yaml` (`mode: auto`,
  `respect_robots_txt: false`), `tests/test_access_config.py` (NEW, 13 tests),
  `tests/test_config.py` (the mode:direct assertion updated to the 05_M10 §1 override),
  `docs/M10_CAPTURE_LOG.md` (+1 line), `docs/DECISIONS.md` (+1 row), this file.
- Next exact step: start M10.0.4 (browser setup: run `uv run scrapling install` (confirm
  with `uv run scrapling --help`), verify a Chromium is available to patchright, document
  the Windows 10 steps in the README; register the pytest markers `live` and `browser`.
  Acceptance: `uv run pytest -q` shows no unknown-marker warnings, and a
  `@pytest.mark.browser` smoke test fetches a local `http.server` page with
  `StealthyFetcher.fetch` and checks its text).

## Completed (task, date, proof)

Each line: the task, what it delivered, then the acceptance command and its real output.

- [x] **M10.0.3** (2026-11-30) (section 5) `src/buyerintel/access/config.py`: strict
  pydantic models (pydantic 2.14.3, `extra="forbid"` on every block - an unknown key at
  any level raises ValidationError) + `load_access_config()`. `config/access.yaml` created
  with the values of sections 5 and 5.1 verbatim (browser flags incl. solve_cloudflare
  true, proxies files/public_sources/health/sticky/cooldowns/budgets/per_host
  direct_then_pool for the google hosts, the free-first captcha order
  [nopecha, llm_vision, capsolver, twocaptcha, capmonster, anticaptcha], the pacing
  table, the breaker, engine_order). Ladder rungs 4/5/6 set to `true` in
  `config/enrich.yaml`; `escalation.flaresolverr.enabled` and
  `escalation.captcha_solver.enabled` set to `true` in `config/engines.yaml`;
  `config/network.yaml` now has `mode: auto` and `respect_robots_txt: false` (the file
  tells the truth; nothing reads it). The pre-existing `tests/test_config.py::
  test_network_egress_defaults_to_direct_never_tor` asserted the SUPERSEDED decision
  (mode: direct, 03_ADDITIONS 2026-11-14); updated to the 05_M10 section 1 override
  (mode: auto) with the never-tor assertions kept. Acceptance: a test loads `access.yaml`
  and rejects a copy with an unknown key; `Select-String -Path config/enrich.yaml
  -Pattern 'rung[456]'` shows `true`. Proof:

  ```text
  $ Select-String -Path config/enrich.yaml -Pattern 'rung[456]'
  config\enrich.yaml:42:  rung4_botasaurus: true      # rung reports 'unavailable: botasaurus not installed' until M10.5.3
  config\enrich.yaml:43:  rung5_flaresolverr: true    # also needs engines.yaml escalation flag
  config\enrich.yaml:44:  rung6_captcha: true         # also needs engines.yaml escalation flag

  $ uv run pytest tests/test_access_config.py -q
  13 passed   (junitxml: tests=13 failures=0 errors=0 - incl. unknown-top-level-key,
  unknown-nested-key, unknown-provider-key, wrong-type, bad-pacing-shape, bad-mode and
  bad-per-host-policy rejections)

  $ uv run pytest    # full suite after the last ruff pass
  1178 passed / 0 failed / 3 skipped   (junitxml: tests=1178 failures=0 errors=0 skipped=3)
  # the 3 skips are tests/test_coverage_gate.py without a .coverage (by design, M9.7.4)

  $ uv run ruff check src/buyerintel/access/ tests/test_access_config.py tests/test_config.py
  All checks passed!
  ```

  Rule A4: no external surface parsed in this task; every access.yaml value comes from
  the spec text (05_M10 sections 5 + 5.1, read 2026-11-30) - logged in
  `docs/M10_CAPTURE_LOG.md`. Provider base URLs are verified in their solver tasks.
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

(none - the README 'Security rules' paragraph flagged in M10.0.1 was corrected in
M10.0.3, when the config flags themselves flipped)

## Known issues

(none yet)

## Unverified items (per rule A4: hypotheses, not facts)

- Everything in 05_M10 section 2.3 (provider documents) and the section 9.1 detector
  signals: each needs a live capture or a provider page opened on the day of use, logged
  in `docs/M10_CAPTURE_LOG.md`.
