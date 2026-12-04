# M9 Progress

The single memory between sessions (M9 spec section 0). Keep the current task, the proof output of every finished task, files touched, the exact next step and every deviation here. A task is done only when its acceptance command has been run and its real output is pasted below.

Spec: `docs/04_M9_PIPELINE.md`. Read order at session start: `01_SPEC.md`, `02_WHAT_THE_USER_TOLD_ME.md`, `03_ADDITIONS.md`, `04_M9_PIPELINE.md` sections 0-3, this file.

## Current

- Task: none in progress - **M9 COMPLETE** (M9.0-M9.7.5 + M9.8 all
  done; see the Completed list and the M9.7.5/M9.8 proofs below).
- Files touched (M9.8): `src/buyerintel/enrich/challenges.py` (the
  dead nopecha adapter removed), `src/buyerintel/cli.py` (the enrich
  DEVELOPER help), tests (3 deleted with the dead code, +1 the help
  pin), `docs/DECISIONS.md` (the M9.8 row), this file.
- Next exact step: none - the push and the owner-side runtime steps
  (the browser captures for the pending legs) are what remain. See
  `docs/M10_PROGRESS.md` Current for the M10 state.

## Completed (task, date, proof)

Each line: the task, what it delivered, then the acceptance command and its real output.

- [x] **M9.0.1** (2026-11-23) Progress file, spec at `docs/04_M9_PIPELINE.md`, README row, DECISIONS row. Acceptance: 'the three files exist and `git status` shows them committed'. Proof:

  ```text
  $ @('docs\04_M9_PIPELINE.md','docs\M9_PROGRESS.md','README.md','docs\DECISIONS.md') | ForEach-Object { "{0}  exists={1}  bytes={2}" -f $_, (Test-Path $_), (Get-Item $_).Length }
  docs\04_M9_PIPELINE.md  exists=True  bytes=136655
  docs\M9_PROGRESS.md  exists=True  bytes=12425
  README.md  exists=True  bytes=8772
  docs\DECISIONS.md  exists=True  bytes=35060

  $ (Get-FileHash 'docs\04_M9_PIPELINE.md' -Algorithm SHA256).Hash
  C8119F0DCD663D33F3D76BF46C66FEC03102426C5AC892B02E33BD57803EDBA7   # identical to the owner-supplied original

  $ git log -1 --format='%s'
  M9.0.1: M9 progress file, spec at docs/04_M9_PIPELINE.md, README + DECISIONS rows

  $ git status --short --untracked-files=all
  (no output - everything committed)

  $ uv run pytest           # gate 12.3.1, docs-only change but the whole suite was run
  384 passed in 99.81s (0:01:39)
  ```

  No ruff run: the four touched files are Markdown, and ruff does not lint Markdown (gate 12.3.2 applies to code files).
- [x] **M9.0.2** (2026-11-23) `timeutil.py` (`utcnow`, `as_utc`, `to_local`) + `crm/recency.py` (`is_recent`, `is_stale`); the Companies filter and `sched/tasks.py` are wired to them. Fixes B2, B6. Acceptance: the two test files pass and no bare `datetime.now()` remains in `src`. Proof:

  ```text
  $ uv run pytest tests/test_timeutil.py tests/test_recency.py -q
  ......................                                                   [100%]
  exit=0

  $ uv run pytest tests/test_timeutil.py tests/test_recency.py
  22 passed in 0.18s

  $ git grep -n "datetime.now()" -- src
  (no output; exit 1)    # `grep` is not on PATH in this PowerShell; `git grep` is the same search

  $ uv run pytest
  407 passed in 88.39s (0:01:28)
  ```

  B6 regression: the test seeds a 179d23h-old snapshot and the old local-clock cutoff called it stale.

  ```text
  $ uv run python <temp>/m902_b6_probe.py
  local now: 2026-11-23T22:54:01.223696 | utc now: 2026-11-23T20:54:01.223696
  snapshot: 2026-05-27T21:54:01.223696
  old logic fresh? False
  new logic fresh? True

  $ uv run pytest tests/test_sched.py -q
  ...........                                                              [100%]
  ```

  Ruff: the new modules and their tests are clean. The remaining findings below are pre-existing in the four large files (B008/UP045/F821/FURB167 etc. are M9.0.6's cleanup); a per-file count against `HEAD` showed no new finding and two files improved.

  ```text
  $ uv run --with ruff ruff check src/buyerintel/timeutil.py src/buyerintel/crm/recency.py tests/test_timeutil.py tests/test_recency.py
  All checks passed!

  $ uv run --with ruff ruff check --statistics <the 9 touched files>
  Found 80 errors.
  # per-file HEAD-versus-now: sched/tasks.py 5=5, ui/app.py 5 -> 3,
  # cli.py 36=36, exhibitors/auto.py 33 -> 32, tests/test_sched.py 4=4
  ```
- [x] **M9.0.3** (2026-11-23) Missing `load_settings` import added to `llm_test` and `llm_sync_catalog`; `tests/test_cli_smoke.py` (41 commands x `--help`, plus llm-test and llm-sync-catalog with network stubs). Fixes B1. Acceptance: `uv run pytest tests/test_cli_smoke.py -q` passes; `uv run ruff check src --select F821` zero findings. Proof:

  ```text
  # before the fix, both new tests failed with the bug reproduced:
  #   AssertionError: assert 1 == 0
  #    +  where 1 = <Result NameError("name 'load_settings' is not defined")>.exit_code
  # and the ruff gate showed the same 4 undefined names:
  #   cli.py:370/371 and 428/429: F821 Undefined name `load_settings`  (4 errors)

  $ uv run pytest tests/test_cli_smoke.py -q
  ...                                                                      [100%]

  $ uv run pytest tests/test_cli_smoke.py
  3 passed in 3.56s

  $ uv run --with ruff ruff check src --select F821
  All checks passed!      # was: Found 4 errors (the two NameError sites)

  $ uv run pytest
  410 passed in 100.89s (0:01:40)

  $ uv run buyerintel llm-test hi          # B1's own evidence command, now live
  (no NameError; it now reaches providers and fails with a normal router error)
  HTTPStatusError: Client error '404 Not Found' for url
  'https://proxy.gonkabroker.com/v1/chat/completions'

  $ uv run --with ruff ruff check src/buyerintel/cli.py tests/test_cli_smoke.py
  # cli.py: 32 findings, all pre-existing style rules owned by M9.0.6
  # (was 36 at HEAD - the 4 F821 are gone); tests/test_cli_smoke.py: zero
  ```

  Inspect verification (rule 2): `typer==0.29.1`; `CliRunner.invoke(self, app, args, ..., catch_exceptions=True) -> Result` with `Result.exit_code/output/exception`; `app.registered_commands` is a list of 41 `CommandInfo` entries, every one with an explicit `.name`. The llm-sync-catalog test stubs `buyerintel.llm.catalog.sync_catalog` (network policy, s12.2), and the llm-test test patches `LLMRouter.complete`; both set `BUYERINTEL_DB_URL` to a tmp sqlite and reset the `db.engine` module globals so the tmp engine cannot leak into later tests.
- [x] **M9.0.4** (2026-11-24) Alembic 1.20.1 added, `migrations/` with `0001_baseline` (schema at `b569d13`, autogenerated against an empty DB), `init_db` now upgrades (pre-alembic DBs are stamped `0001_baseline`), `busy_timeout=30000`, `db-upgrade` and `db-status` commands, `tests/test_migrations.py` (8 tests). Fixes B4, B5. Acceptance: `uv run buyerintel db-status` prints the head revision; `uv run pytest tests/test_migrations.py -q` passes. Proof:

  ```text
  $ uv run buyerintel db-status
  current: 0001_baseline
  pending: 0

  $ uv run pytest tests/test_migrations.py -q
  ........                                                                 [100%]

  $ uv run pytest tests/test_migrations.py
  8 passed in 2.63s

  $ uv run pytest
  418 passed in 135.95s (0:02:15)

  $ uv run --with ruff ruff check src/buyerintel/db/engine.py migrations/env.py migrations/versions/0001_baseline.py tests/test_migrations.py
  All checks passed!
  # src/buyerintel/cli.py: 32 findings, all pre-existing style rules owned by
  # M9.0.6 (unchanged by this task)
  ```

  Notes:
  - Alembic API verified with `inspect` (rule 2): `command.upgrade(config, revision)`, `command.stamp(config, revision)`, `command.revision(config, message, autogenerate, rev_id=...)`, `Config(file_=None)` + `set_main_option`, `ScriptDirectory.from_config(...).walk_revisions()`, `MigrationContext.configure(conn).get_current_revision()`.
  - `0001_baseline` was generated by autogenerate against an empty temp sqlite; it contains exactly 33 `op.create_table` calls, one per table of s2.2, and the test asserts the upgraded table set equals s2.2 plus `alembic_version`.
  - Windows wrinkle: `str(engine.url)` percent-encodes the drive letter (`C%3A%5C...`), which breaks configparser interpolation in `Config.set_main_option`; `_alembic_config` doubles `%` -> `%%` before setting and `get_main_option` returns it unescaped (verified by probe).
  - The owner's real `data/buyerintel.db` (pre-alembic, created by `create_all`) was stamped `0001_baseline` by the live `db-upgrade` run; data intact, `schema_version` untouched.
- [x] **M9.0.5** (2026-11-24) `logging_setup.py::setup_logging` (rotating 5 MB x 5 file at `data/logs/buyerintel.log`, INFO console, lazy file open, idempotent), called from the CLI callback, the UI entry point and `sched/runner.serve_forever`; all 13 silent excepts (2 S110, 11 S112) now log a warning with context (company id, URL/token/platform, stage); `EnrichEngine` logs a failing stage with company + stage before re-raising. Acceptance: the ruff S110/S112 command reports zero findings and the EnrichEngine log-line test passes. Proof:

  ```text
  # before the fix the acceptance command showed the 13 sites:
  #   enrich/engine.py:374 S112, enrich/people/discovery.py:146 S112,
  #   enrich/social.py:44 S112, exhibitors/auto.py:283 S112, :301 S110,
  #   :327 S110, :555 S112, exhibitors/dynamic.py:80 S110, :94 S112,
  #   :163 S112, :222 S112, :235 S110, score/matching.py:161 S110

  $ uv run --with ruff ruff check src --select S110,S112 --output-format concise
  All checks passed!

  $ uv run pytest tests/test_logging_setup.py
  4 passed in 1.22s

  $ uv run pytest
  422 passed in 141.05s (0:02:21)

  $ uv run --with ruff ruff check src/buyerintel/logging_setup.py tests/test_logging_setup.py
  All checks passed!
  # per-file HEAD-vs-now: engine 2->1, discovery 2->1, social 1->0, auto 33->28,
  # dynamic 10->5, matching 2->1, runner 9->9, ui/app 3->3, cli 32->32 (no new)
  ```

  Library verification (rule 2): `RotatingFileHandler(filename, mode, maxBytes, backupCount, encoding, delay, errors)`, `StreamHandler`, `Formatter(fmt, ...)`, `logging.getLogger(name)`; a Typer `@app.callback()` runs before every command (probe: callback then command output).
- [x] **M9.0.6** (2026-11-24) `[tool.ruff.lint] select = ["E","F","I","UP","B","S110","S112"]` (line length 100, target py312) pinned in `pyproject.toml`, `ruff --fix` applied, the rest fixed by hand without behavior changes, `.github/workflows/ci.yml` added, `pandas>=3.1.1` declared and locked. No new unit tests: this task's gates are the two acceptance commands themselves. Acceptance: `uv run pytest -q` and `uv run --with ruff ruff check src tests` both pass with zero ruff findings. Proof:

  ```text
  $ uv run --with ruff ruff check src tests
  All checks passed!

  $ uv run pytest -q
  ........................................................................ [ 85%]
  ..............................................................           [100%]
  # 422 passed, exit 0 (summary line from the same run: "422 passed in 127s")

  # how zero was reached (the spec's select set, ruff 0.17.6):
  #   224 findings after the config landed
  #   -> 197 fixed by `ruff check src tests --fix` (F401 unused imports,
  #      I001 import order, UP017 UTC alias, UP045 X | None, UP035 abc imports)
  #   -> 76 fixed by hand:
  #        45 x E501   lines wrapped; string literals split by implicit
  #                    concatenation with byte-identical content
  #         8 x E741   `l` renamed to `last`/`lead`/`lang`
  #         8 x F841   dead assignments removed (workbook score_of, test locals)
  #         8 x B905   zip(..., strict=False) - behavior-preserving on purpose
  #                    (dates[1:] pairs are deliberately one shorter)
  #         2 x B023   loop variables bound as lambda defaults (both lambdas
  #                    are called synchronously in the same iteration)
  #         2 x B904   `raise typer.Exit(1) from exc`
  #         1 x B017   pytest.raises(Exception) narrowed to IntegrityError
  #         1 x E402   models.py moved the orm import to the top import block
  #         1 x B007   unused tuple element renamed to `_`
  #   -> 0 findings; the 17 "unsafe" auto-fixes were never used

  $ uv run python -c "import yaml; d = yaml.safe_load(open('.github/workflows/ci.yml', encoding='utf-8')); ..."
  keys: ['name', True, 'jobs']  # the on: key; YAML 1.1 quirk, GitHub parses it fine
  steps: checkout@v4 / setup-uv (pinned SHA, v10.4.0) / uv sync / pytest -q / ruff check src tests
  ```

  Notes: ruff 0.17.6's built-in default rule set is broader than the spec's list (it flagged FURB/RUF/PERF/SIM/PIE/C4 too); the explicit `select` pins exactly the spec's set. `setup-uv` publishes no floating major tags since v8, so the CI pins the full release by SHA with the version in a comment. pandas>=3.1.1 now resolves the direct import in `ui/app.py`; the whole suite passes against pandas 3.
- [x] **M9.0.7** (2026-11-24) `db/engine.py::backup_database` (sqlite3.Connection.backup snapshot into `data/backups/YYYYMMDD-HHMM.db`, Cairo-stamped filename, keeps the newest 14, same-minute re-run overwrites that minute's file) and the `buyerintel backup` command; `tests/test_backup.py` (4 tests). Acceptance: `uv run buyerintel backup` creates a file that opens and has the same table list. Proof:

  ```text
  $ uv run buyerintel backup
  backup written: D:\Sales-Ultimate-Calendula\data\backups\20261124-1640.db

  # verification of the real backup copy (temp script):
  #   backups: ['20261124-1640.db']
  #   same table list: True (35 tables)     # 33 spec tables + alembic_version + schema_version
  #   row counts match: True

  $ uv run pytest tests/test_backup.py
  4 passed in 4.02s

  $ uv run pytest
  426 passed in 183.95s (0:03:03)

  $ uv run --with ruff ruff check src/buyerintel/db/engine.py src/buyerintel/cli.py tests/test_backup.py
  All checks passed!
  ```

  Library verification (rule 2): `sqlite3 3.53.1`, `Connection.backup(target, *, pages=-1, progress=None, name='main', sleep=0.25)`; probe confirmed a backup into an existing destination replaces its content wholesale. The backup timestamp is Cairo time (`to_local(utcnow())`) so the filename shows the user's wall clock, matching the s10.4 `YYYYMMDD-HHMM` pattern.

- [x] **M9.1.1** (2026-11-24) Revision `0002_pipeline_tables` (`down_revision` = `0001_baseline`, autogenerated then hand-finished) with the 9 s4.3 tables (`pipeline_run`, `work_item`, `source`, `scrape_run`, `search_run`, `import_batch`, `column_mapping_memo`, `worker_heartbeat`, `ui_view`), the s4.3 columns added to `company`/`expo`/`expo_edition` (all nullable, data preserved), `import_batch.rows_done` (s9.1), models in lockstep, and `AUDIT_EXCLUDE = {"work_item", "scrape_run", "search_run"}` in `db/audit.py`. `tests/test_migrations.py` +5 tests. Acceptance: a populated baseline DB upgrades to head and keeps its data. Proof:

  ```text
  $ uv run pytest tests/test_migrations.py::test_populated_baseline_upgrades_to_head_and_keeps_data \
      tests/test_migrations.py::test_work_item_claim_index_and_partial_unique \
      tests/test_migrations.py::test_audit_excludes_high_volume_tables \
      tests/test_migrations.py::test_worker_heartbeat_and_ui_view_roundtrip \
      tests/test_migrations.py::test_import_batch_has_rows_done
  5 passed, 5 warnings in 4.55s

  $ uv run pytest tests/test_migrations.py
  13 passed, 11 warnings in 6.53s

  $ uv run pytest
  431 passed, 242 warnings in 262.52s (0:04:22)

  $ uv run --with ruff ruff check src/buyerintel/db/models.py src/buyerintel/db/audit.py \
      migrations/versions/0002_pipeline_tables.py tests/test_migrations.py
  All checks passed!

  $ uv run buyerintel db-status    # after uv run buyerintel db-upgrade
  current: 0002_pipeline_tables
  pending: 0
  ```

  Notes:
  - Raw SQL in the migration for what SQLite autogenerate cannot express: `uq_source_url_lower` (functional index on `lower(url)`, s4.3 line ~254) and the partial unique `uq_work_active` (`WHERE status IN ('queued','running') AND dedupe_key IS NOT NULL`). The model keeps the functional `Index(func.lower(url))`/`sqlite_where` Index so future autogenerates match the DB; SQLite reflects neither, hence the SAWarning on reflection of the existing DB (benign).
  - The two new FKs (`expo.source_id`, `expo_edition.source_id` -> `source.id`) are named (`fk_expo_source_id`, `fk_expo_edition_source_id`) so both upgrade and downgrade can drop them; alembic's autogenerated `drop_constraint(None)` would have failed.
  - `worker_heartbeat` uses `worker_id VARCHAR(40)` as PRIMARY KEY (s10.4 is specific; the general "every table has id" rule does not apply). `import_batch.rows_done` is `INTEGER` with `server_default="0"` (s9.1).
  - The pre-alembic-adoption and populated-baseline tests now seed rows with raw SQL (the ORM emits every mapped column and cannot insert into the narrower baseline schema); the pre-M9 schema is reproduced by upgrading to `0001_baseline` and dropping `alembic_version`. The 3 updated schema-expectation tests (`test_init_db_upgrades_an_empty_database`, `test_init_db_stamps_a_pre_alembic_database`, `test_db_status_and_db_upgrade_commands`) now expect head `0002_pipeline_tables`; assertions were strengthened, never weakened.

M9.1 data model, queue, worker, intake core:
- [x] **M9.1.2** (2026-11-24) Revision `0003_company_stage` (table per s4.3: company_id FK, stage, status, detail JSON, updated_at, UNIQUE (company_id, stage); model `CompanyStage`) and `0004_backfill` (display_name / website_url / richness per s4.4, `needs` NULL, `company_stage` rows derived from `enrich_checkpoint`). The s4.4 country inspection ran against the owner's real DB (DECISIONS row). `tests/test_migrations.py` +3 tests. Acceptance: the deadlock case (tier unset + s5 skip detail 'awaiting tier') gets `company_stage(people)=pending` after migration. Proof:

  ```text
  $ uv run pytest tests/test_migrations.py::test_backfill_deadlock_case_gets_people_pending \
      tests/test_migrations.py::test_backfill_maps_checkpoints_and_profile \
      tests/test_migrations.py::test_company_stage_table_shape_and_unique
  3 passed, 4 warnings in 3.90s

  $ uv run pytest tests/test_migrations.py
  16 passed, 14 warnings in 11.89s

  $ uv run pytest
  434 passed, 244 warnings in 274.22s (0:04:34)

  $ uv run --with ruff ruff check src/buyerintel/db/models.py \
      migrations/versions/0003_company_stage.py migrations/versions/0004_backfill.py \
      tests/test_migrations.py
  All checks passed!

  # live run on the owner's data (backup taken first, data/backups/20261124-2216.db):
  $ uv run buyerintel db-status          # after uv run buyerintel db-upgrade
  current: 0004_backfill
  pending: 0

  # backfill result on the real data (12 companies, 0 checkpoints, all tier NULL):
  #   company_stage rows: 60 (12 x 5 stages, all pending)
  #   profile: 'dary natury' -> display_name 'Dary Natury', richness 'located';
  #   'JGS' -> website_url https://jgs.de, richness 'site_only';
  #   display_name keeps alias text verbatim (e.g. 'Herbs \u2013 JGS' - UTF-8 intact)
  ```

  Notes:
  - Country inspection (s4.4): `SELECT country, COUNT(*) ... LIMIT 40` on `data/buyerintel.db` returned Germany 4, Italy 2, Greece/India/Netherlands/Poland 1 each, NULL 2 - the stored format is **full English country names**; `normalize_country` (M9.1.4) must emit full names. Recorded in DECISIONS.
  - Backfill mapping choices for what s4.4 does not name: `people=done` only when the checkpoint stage is exactly `s5` with a tier and no skip detail (checkpoints keep only the LAST stage's detail, so for s6/s7 the s5 outcome is unknowable -> conservative `pending`); a `tier 3` skip -> `skipped` with the detail kept (matches the PEOPLE job rule, s6.2 line 428); tier set -> `score=done` (inverse of the tier-NULL rule); `paid=done` only when s7 completed; companies WITHOUT a checkpoint row get all five stages `pending` (otherwise `pipeline-kickstart` would never find them). Richness precedence rich > site_only > located > name_only; `profile_link`/`url_only` are never produced (existing companies carry no profile data). All logged in DECISIONS.
  - The alias normalization for `display_name` (lowercase + whitespace collapse) is implemented inline in the migration - migrations must be frozen snapshots and may not import application code (rule: no app-code imports in `0004_backfill`).

M9.1 data model, queue, worker, intake core:

- [x] **M9.1.3** (2026-11-24) `config/intake.yaml` and `config/sources.yaml` exactly per s13.3 (with the s13.4 starter host lists and the s13.5 starter column aliases filled in), and the pydantic loaders `intake/config.py::load_intake_config` and `sources/config.py::load_sources_config` - every nested model has `extra="forbid"`, so unknown keys and wrong types raise a ValueError naming the offending key and the file. `tests/test_intake_sources_config.py` (6 tests). Acceptance: both files load and a malformed copy is rejected. Proof:

  ```text
  $ uv run pytest tests/test_intake_sources_config.py
  6 passed in 0.99s

  $ uv run pytest
  440 passed, 244 warnings in 276.98s (0:04:36)

  $ uv run --with ruff ruff check src/buyerintel/intake/__init__.py \
      src/buyerintel/intake/config.py src/buyerintel/sources/__init__.py \
      src/buyerintel/sources/config.py tests/test_intake_sources_config.py
  All checks passed!
  ```

  Library verification (rule 2): pydantic 2.14.3 - `ConfigDict(extra="forbid")` rejects unknown keys at every nesting level and the ValidationError message names the key; `Field(alias="import")` + `populate_by_name=True` keeps the YAML key `import:` (a Python keyword) while the attribute is `import_config`; `model_dump(by_alias=True)` round-trips.

- [ ] **M9.1.4** `resolve/countries.py::normalize_country` (60+ aliases, 25 negative cases). Proof: `uv run pytest tests/test_countries.py -q`.
- [x] **M9.1.4** (2026-11-24) `resolve/countries.py::normalize_country(text) -> str | None` backed by a built-in table of 128 countries: full English name as canonical (the stored format found by the M9.1.2 inspection), plus ISO-3 codes, the s5.2 alias list (UK, USA, U.S.A., Holland, Deutschland, Turkiye, Czechia, South Korea, Korea Republic, Russian Federation, UAE, Viet Nam, Cote d'Ivoire) and further trade-data aliases. Keys are folded (casefold, NFKD accent-stripped, dots/apostrophes dropped, separators collapsed) with table and lookup sharing the same function. `tests/test_countries.py` (153 tests, self-checks the 60+ aliases / 25 negative minimums). Acceptance: `uv run pytest tests/test_countries.py -q`. Proof:

  ```text
  $ uv run pytest tests/test_countries.py -q
  ........................................................................ [ 47%]
  ........................................................................ [ 94%]
  .........                                                                [100%]

  $ uv run pytest tests/test_countries.py
  153 passed in 0.21s

  $ uv run pytest
  593 passed, 244 warnings in 138.49s (0:02:18)

  $ uv run --with ruff ruff check src/buyerintel/resolve/countries.py tests/test_countries.py
  All checks passed!

  # real-DB round-trip (the M9.1.2 inspection values all normalize to themselves):
  #   'Germany'->'Germany' 'Italy'->'Italy' 'Greece'->'Greece' 'India'->'India'
  #   'Netherlands'->'Netherlands' 'Poland'->'Poland' None->None 'n/a'->None
  ```

  Library verification (rule 2): stdlib `unicodedata` probed before writing - `normalize("NFKD", ...)` + `combining()` folds "Côte d'Ivoire" -> "cote divoire", "TÜRKIYE" -> "turkiye", "U.S.A." -> "usa", "España" -> "espana", "Bosnia-Herzegovina" -> "bosnia herzegovina"; the positive table exercises each fold.

- [x] **M9.1.5** (2026-11-24) `pipeline/queue.py`: `enqueue` (dedupe on (job_type, dedupe_key) via the `uq_work_active` partial unique index with savepoint rollback -> None on duplicate), `claim` (atomic single-statement claim, priority DESC then id ASC, skips `run_after` in the future, records lock + started_at + attempts), `complete` (done + result), `fail` (session rollback first, backoff `60 s * 4**(attempts-1)` to queued, dead-letter at max_attempts), `recover_stale_locks` (running rows with `locked_at` older than 30 min - or NULL - return to queued), `backoff_delay`. New package `buyerintel/pipeline/`. `tests/test_queue.py` (11 tests incl. a 2-thread race test). Acceptance: `uv run pytest tests/test_queue.py -q`. Proof:

  ```text
  $ uv run pytest tests/test_queue.py -q
  ...........                                                            [100%]

  $ uv run pytest tests/test_queue.py
  11 passed, 115 warnings in 5.89s

  $ uv run pytest
  604 passed, 359 warnings in 261.16s (0:04:21)

  $ uv run --with ruff ruff check src/buyerintel/pipeline/__init__.py \
      src/buyerintel/pipeline/queue.py tests/test_queue.py
  All checks passed!
  ```

  Library verification (rule 2, probes on the real `make_engine` setup - WAL, busy_timeout 30000, check_same_thread=False): (1) SQLAlchemy 2.1.8 REJECTS `isolation_level="IMMEDIATE"` for sqlite (valid: READ UNCOMMITTED, SERIALIZABLE, AUTOCOMMIT) - see the DECISIONS row for the substitution; (2) `session.begin_nested()` (SAVEPOINT) works - a duplicate insert raises IntegrityError and the outer transaction stays usable; (3) the atomic claim statement under 2 threads x 10 rows claimed every row exactly once with no errors.

  Post-commit fix (2026-11-25, `M9.1.5-fix`): the first full-suite run predated the final commit (an F841 fix landed after the 604-passed run), and `claim`'s raw SQL bound naive datetime objects, adding ~105 sqlite3 default-adapter DeprecationWarnings (359 total). The timestamp is now bound as an ISO TEXT string in the exact format SQLAlchemy's DATETIME type stores (`now.isoformat(sep=" ")`), so the `run_after <= :now` comparison is unchanged and the warnings are gone. Re-run on the committed tree: 604 passed, 254 warnings; ruff clean.

- [ ] **M9.1.6** `pipeline/worker.py`, `pipeline/registry.py`, `buyerintel work`, `buyerintel pipeline-status`, heartbeat. Proof: fake job type, 20 items, `work --once` until empty, all done, none twice.
- [ ] **M9.1.6** `pipeline/worker.py`, `pipeline/registry.py`, `buyerintel work`, `buyerintel pipeline-status`, heartbeat. Proof: fake job type, 20 items, `work --once` until empty, all done, none twice.
- [x] **M9.1.6** (2026-11-25) `pipeline/worker.py` (`JobOutcome` with result/next_jobs/status done|retry|dead, `NextJob`, `run_worker` with once/max_jobs/types/concurrency/max_idle; done items get their `next_jobs` enqueued in the SAME transaction; ValueError -> dead-letter per s6.2, other exceptions -> backoff retry and are logged; `worker_heartbeat` written at start, current_job stamped per claim, row deleted on clean exit; stale locks recovered at start and every 5 minutes), `pipeline/registry.py` (`REGISTRY` + `@register`), `queue.claim` gained the `types` filter (atomic, expanding bindparam), CLI `work [--once] [--max-jobs N] [--max-idle SECONDS] [--types A,B] [--concurrency N]` and `pipeline-status` (counts per job type and status + queued/running/dead totals), `__main__.py` (`python -m buyerintel` for the UI's worker subprocess, s11). `tests/test_worker.py` (13 tests). Acceptance: fake job type, 20 items, `work --once` until empty, all done, none run twice. Proof:

  ```text
  $ uv run pytest tests/test_worker.py
  13 passed, 13 warnings in 10.03s

  $ uv run pytest tests/test_worker.py tests/test_queue.py
  24 passed, 23 warnings in 13.48s

  $ uv run pytest
  617 passed, 267 warnings in 197.00s (0:03:17)

  $ uv run --with ruff ruff check src/buyerintel/pipeline/registry.py \
      src/buyerintel/pipeline/worker.py src/buyerintel/pipeline/queue.py \
      src/buyerintel/cli.py src/buyerintel/__main__.py tests/test_worker.py
  All checks passed!

  # live sanity (fresh tmp db, via python -m buyerintel):
  $ uv run python -m buyerintel pipeline-status
  job_type        status    count
  queued: 0  running: 0  dead: 0
  $ uv run python -m buyerintel work --once
  worker finished: processed=0 done=0 retried=0 dead=0
  ```

  Library verification (rule 2): typer options match the s11 signature (probe: `work --help` shows --once/--max-jobs/--max-idle/--types/--concurrency); `text(...).bindparams(bindparam("types", expanding=True))` needed for the IN filter in raw SQL (plain list params do not expand); house pattern `init_db(get_engine(...))` confirmed from the `jobs` command before adding it to work/pipeline-status.

  Post-commit verification (2026-11-25, `M9.1.6-fix`): the 617-passed full-suite run predated the 9 ruff `--fix` import reorderings that were committed afterwards. The full suite was re-run on the committed tree: 617 passed, 267 warnings - the reordering is behavior-neutral, no code change needed.

- [x] **M9.1.7** (2026-11-25) `intake/normalize.py` (s5.2 rules as pure functions: clean_name/is_rejected_name, normalize_website with IDNA + non_company_hosts, email_validator with free-mail detection, phonenumbers E.164 with ISO-2 region hint, country via normalize_country), `intake/classify.py` (classify_richness with the six s5.4 classes + compute_needs from the fixed vocabulary), `intake/core.py` (IntakeRow/IntakeResult per the s5.1 contract; `intake_rows` with the s5.3 match order - domain, registries, email domain, E.164 phone, name+country, fuzzy via load_keys/find_candidates/decide_pair - the s5.3 merge policy, source_record idempotency, expo/edition/appearance, first-job enqueue by richness, and pending company_stage rows for new companies), plus `countries.country_to_iso2`. The named test groups: merge, idempotency, host, phone, grey-zone, expo, enqueue (22 tests in `tests/test_intake.py`). Acceptance: `uv run pytest tests/test_intake.py -q`. Proof:

  ```text
  $ uv run pytest tests/test_intake.py -q
  ......................                                                  [100%]

  $ uv run pytest tests/test_intake.py
  22 passed, 20 warnings in 13.63s

  $ uv run pytest
  639 passed, 287 warnings in 296.18s (0:04:56)

  $ uv run --with ruff ruff check src/buyerintel/intake/normalize.py \
      src/buyerintel/intake/classify.py src/buyerintel/intake/core.py \
      src/buyerintel/resolve/countries.py tests/test_intake.py
  All checks passed!
  ```

  Library verification (rule 2): email_validator 2.3.0 (`validate_email(v, check_deliverability=False).normalized`), phonenumbers 9.0.43 (`parse/format_number E164`, `is_valid_number`), IDNA encoding probed via `"müller.de".encode("idna")`; the existing title normalizer chain confirmed before use (`score/matching.py::normalize` + `enrich/people/seniority.py::classify_title`/`is_decision_maker`, exactly as s5.2.6 requires - no second normalizer written); `normalize_name("Bio Handels GesmbH")` probed to confirm GesmbH is NOT stripped, so the grey-zone pair really has distinct canonical names.

- [x] **M9.2.1** (2026-11-26) `imports/reader.py` (s9.2): `SheetPart` (sheet/label/header_row/header/rows/notes/hyperlinks), the weighted header-row score (short 0.30 / text 0.25 / unique 0.15 / width 0.15 / data-below 0.15, best row wins at >= 0.6, first 30 non-empty rows considered), two-line header join (group row ABOVE the header, score >= 0.5, >= 2 non-empty cells with repeats/empties -> "Group Col" merged names, duplicates numbered Name_2), title rows above the header kept as `notes`, empty row/column trim, multi-sheet: every visible sheet with a detected header becomes `<file>#<sheet>`, hidden sheets and cover pages skipped, `.xls` rejected with a "Save the file as .xlsx" message, 100 MB / 500,000-row guards, hyperlink recovery (read-only openpyxl hides hyperlinks - probed - so sheets are reopened in normal mode; columns with a link in the first 20 rows contribute (row, column) -> target maps). The ten s9.6 fixtures under `tests/fixtures/imports/` with golden `*.expected.json` (fixture 7 has an xlsx variant with real hyperlinks and a csv variant with a Profile URL column). Acceptance: per-fixture test of sheet, header row, column count. Proof:

  ```text
  $ uv run pytest tests/test_imports_reader.py -q
  ........................                                                 [100%]
  24 passed in 0.85s

  $ uv run pytest --tb=no -q              # full suite; this console drops pytest's
  ...............                                                          [100%]
  EXIT=0                                  # final summary line, so counts via --junitxml:
  tests=663 failures=0 errors=0 skipped=0   (639 before + 24 new)

  $ uv run ruff check src/buyerintel/imports/__init__.py \
      src/buyerintel/imports/reader.py tests/test_imports_reader.py
  All checks passed!
  ```

  Library verification (rule 2): openpyxl 3.1.5 - `ReadOnlyCell` has NO hyperlink attribute and `ws._hyperlinks` is absent in read-only mode (probed), `cell.hyperlink.target` works only in normal mode; `ReadOnlyWorksheet` has no `reset()` (AttributeError, found by the tests) but repeated `iter_rows` and re-entering a sheet after reading another sheet are safe (probed on the multi_sheet fixture); `.xls` is not readable with the installed libraries, hence the explicit rejection.

  Note: `uv run ruff check .` reports 24 pre-existing E501 findings in `migrations/versions/0001_baseline.py` that exist on the clean HEAD tree (verified by stashing); the task gate is ruff on touched files, which is zero findings. Not fixed here (one task per commit).

M9.2 Door C (files):

- [x] **M9.2.2** (2026-11-26) `imports/detect.py` (s9.3): the 20-role set with email/phone/social multi-assignable; header evidence from `config/intake.yaml: column_aliases` (exact 1.0 / all-tokens-contained 0.85 / `rapidfuzz.fuzz.token_set_ratio >= 88` 0.70, headers normalized lowercase + accents stripped + punctuation collapsed); value evidence from up to 200 sampled non-empty cells (first 100 + 100 evenly spaced) with the s9.3.2 thresholds (email 0.95, website 0.90, linkedin 0.95, social 0.90, profile_url 0.85, phone 0.90 with row-wise country-column region hints, country 0.90, booth 0.70, person_title 0.70, name 0.60); position bonus +0.15 name for the first text column with uniqueness > 0.9; combined `min(1, max(h,v) + 0.10*min(h,v) + p)`, greedy assignment at >= 0.60; memo (`column_mapping_memo`, signature = sha256 of sorted normalized headers) wins when every mapped role's raw value share still reaches 0.5, method `memo`; ONE masked LLM fallback call (schema `{'columns': {header: role-or-ignore}}`, task `bulk_extraction`, data_class `public`, values cut at 24 chars + digits->9 + email local->x) when no name was accepted or an unassigned column has two roles within 0.10, roles accepted only when in the set and not value-contradicted, method `llm`; confidence = mean of accepted name/website/country/email scores with a name score under 0.6 forcing 0; `to_storage()` emits the s9.3.9 shape `{column: {role, score, method}}` + `unmapped` + `warnings`. Goldens gained `expected_roles`. Acceptance: golden tests >= 95 percent of columns correct. Proof:

  ```text
  $ uv run pytest tests/test_imports_detect.py -q
  ............................                                             [100%]
  28 passed

  $ uv run pytest --tb=no -q              # full suite; this console drops
  EXIT=0                                  # pytest's summary line, so counts
                                          # via --junitxml:
  tests=691 failures=0 errors=0 skipped=0   (663 before + 28 new)

  $ uv run ruff check src/buyerintel/imports/detect.py tests/test_imports_detect.py
  All checks passed!
  ```

  Golden result: all 36 fixture columns across the ten s9.6 fixtures received the expected role (100 percent, not just 95).

  Library verification (rule 2): `rapidfuzz.fuzz.token_set_ratio` probed ("detaljer"/"details" = 66.7 < 88 so no false profile_url header hit; "info" matches alias "more info" as a token-subset at 0.70 - observed, spec rule applied as written); `hashlib.sha256`/`unicodedata` NFKD (stdlib, standard usage); evidence reuses the intake normalizers exactly (`normalize_email`, `normalize_phone(value, country_hint)`, `normalize_country`, `normalize_website`'s host semantics) - no second normalizer written; the LLM seam is the house DI pattern (`llm=` parameter, `FakeLLM` as in `tests/test_score_matching.py`), `complete_json(prompt, *, schema, task, data_class)` verified against `llm/router.py:364`.

- [x] **M9.2.3** (2026-11-26) `imports/rows.py` (s9.4): `rows_from_part(part, mapping)` -> `RowResult(rows, errors)`, accepting a `MappingProposal` or its `to_storage()` dict. Mixed contact cells split on `;` `,` newlines (and `/` + whitespace only for chunks that do not classify as a whole, so URLs and `+49 30 121314` survive) and every piece routed by value (email/phone/URL; a person_name cell keeps its text pieces and routes the rest); multi-value website cells keep the first URL, the rest go to `social_urls`; `Acme Ltd (UK)` moves the bracket to `country` when the bracket text normalizes and the row has no country yet; single-cell rows in the first/name column are group labels copied to `extra['group']` of the rows below until the next label; junk names (total/count/page, casefold), names under 2 characters, repeated header rows and missing names are skipped with `{row, reason}` errors (1-based sheet row numbers); name-cell hyperlinks become `profile_url` when >= 80 percent of the name-column targets share one host (source site), else `website` when the row has none, and never override a mapped `profile_url` column; roles without a dedicated IntakeRow field (description/registry_id/vat_id) land in `extra` under the role name, unmapped columns verbatim under the column header. Acceptance: fixtures 7-9 produce expected rows, no company from a title/section/total row. Proof:

  ```text
  $ uv run pytest tests/test_imports_rows.py -q
  .................                                                       [100%]
  17 passed

  $ uv run pytest tests/test_imports_rows.py tests/test_imports_detect.py \
      tests/test_imports_reader.py --junitxml=...
  tests=69 failures=0 errors=0            (all of Door C)

  $ uv run pytest --tb=no -q              # full suite; this console drops
  EXIT=0                                  # pytest's summary line, so counts
                                          # via --junitxml:
  tests=708 failures=0 errors=0 skipped=0   (691 before + 17 new)

  $ uv run ruff check src/buyerintel/imports/rows.py tests/test_imports_rows.py
  All checks passed!
  ```

  Library verification (rule 2): no new third-party calls - `re` (stdlib), plus the already-verified intake normalizers (`normalize_email`, `normalize_phone`, `normalize_country` from M9.1.4/M9.1.7) and detect's own `_is_url`/`_HOSTISH_RE` (exercised by the M9.2.2 tests); every rule is covered by a named test including the golden-driven fixtures 7-9.

- [x] **M9.2.4** (2026-11-26) `imports/batch.py` + the CLI (s9.1, s9.5, task M9.2.4): `create_batch` stages the file to `data/imports/<sha256-prefix>_<safe-name>` (base name only, `.`, `..` and empty rejected; same sha reuses the copy) and creates the `import_batch` row with status `parsed`; `prepare_import` reads + detects (9.2/9.3, optional `--sheet` filter) and stores `{"parts": [{sheet, header_row, label, mapping: {columns, unmapped, warnings, confidence}}]}` on the batch; `run_import_batch` converts rows (9.4) and calls `intake_rows` in chunks of 500 with a commit per chunk, updating `rows_done`/counts/`richness_counts` per chunk, resuming from `rows_done` on re-run, finishing with status `done`/`failed` and `error_rows` (conversion + intake errors, first 50); the `@register("IMPORT_FILE")` handler runs the batch from `entity_id` (payload `{}` per s6.2; missing batch raises ValueError -> dead-letter). CLI `buyerintel import FILE`: `--yes`, `--dry-run` (parse + report only), `--sheet`, `--label`, `--expo/--year`, `--no-enqueue`, and `--mapping FILE.yaml` which calls the old `connectors/importer.py::import_workbook` path unchanged; without `--yes` it auto-confirms when every part's confidence >= `import.auto_confirm_threshold` (0.85) and a name column was found, else prints the preview. Acceptance: the 2.3 reproduction. Proof:

  ```text
  $ uv run buyerintel import tests/fixtures/imports/messy_headers.csv --yes
      (BUYERINTEL_DB_URL pointed at a temp database so the owner's real
       data/buyerintel.db stays untouched; detection lines shown)
    Company -> name (1.00, evidence)
    Website URL -> website (0.99, evidence)
    Country/Region -> country (1.00, evidence)
    E-mail -> email (1.00, evidence)
    Contact Person -> person_name (1.00, evidence)
    Booth -> booth (1.00, evidence)
    confidence 1.00
  rows=3 created=3 merged=0 skipped=0 errors=0 enqueued=3

  $ uv run buyerintel import tests/fixtures/imports/messy_headers.csv --yes   # second run
  rows=3 created=0 merged=0 skipped=3 errors=0 enqueued=0

  $ uv run pytest tests/test_imports_batch.py --junitxml=...
  tests=15 failures=0 errors=0            (3 companies, domain+country+email
                                           contact, 1 person, 3 ENRICH_LIGHT;
                                           twice-changes-nothing; chunk
                                           resume keeps earlier chunks)

  $ uv run pytest --tb=no -q              # full suite; this console drops
  EXIT=0                                  # pytest's summary line, so counts
                                          # via --junitxml:
  tests=723 failures=0 errors=0 skipped=0   (708 before + 15 new)

  $ uv run ruff check src/buyerintel/imports/batch.py src/buyerintel/imports/rows.py \
      src/buyerintel/cli.py tests/test_imports_batch.py
  All checks passed!
  ```

  Library verification (rule 2): no new third-party calls - `hashlib`/`shutil`/`pathlib` (stdlib), Typer options in the documented parameter-default style (B008 exemption from M9.0.6), `CliRunner` env pattern from `tests/test_cli_smoke.py` (BUYERINTEL_DB_URL + db_engine cache reset); `intake_rows` confirmed flush-only (core.py:469) so the batch commits per chunk itself.

M9.3 Door A (websites, sources, scenarios):

- [x] **M9.3.1** (2026-11-26) `sources/scenarios.py`: `RenderResult(html, json_payloads, final_url)` (s7.8 shape, needed by `PageContext.render`'s signature), `ScenarioResult` (ok/rows/pages/notes/error_class/http_status, s7.4), `PageContext` (url/html/lazy scrapling `Selector`/fetch/render/recipe/seen, s7.4), the `@runtime_checkable Scenario` protocol (id, applies, run), and the five wrappers around the EXISTING `exhibitors/auto.py` functions unchanged: L2 (`exhibitors_from_cards`; applies = `find_similar` on card candidates yields >= 8 similar elements each with a link or heading), L4 (`exhibitors_from_json`; applies = `detect_embeds` next_data/nuxt/ldjson), L5 (the params strategy of `extract_with_ladder` reusing `param_variants`; rows only claimed when a parameter page ADDS new names), L8 (`exhibitors_from_payload_json` over `RenderResult.json_payloads`; applies = JavaScript shell: visible text < 500 chars with >= 3 scripts; without a browser it reports `needs_js`), L12 (`detect_embeds`; runs the inner extraction on the embed src and reports the embed host in `notes`). Dict rows convert to `IntakeRow` (name/website/country/city, the rest verbatim in extra, `source_url` = the row's page) de-duplicated on `ctx.seen`. Acceptance: `uv run pytest tests/test_exhibitors_auto.py -q` still passes unchanged. Proof:

  ```text
  $ uv run pytest tests/test_exhibitors_auto.py -q
  26 passed, 0 failed (junitxml: tests=26 failures=0 errors=0)

  $ uv run pytest tests/test_scenarios.py -q
  ....................                                                    [100%]
  20 passed

  $ uv run pytest --tb=no -q              # full suite; this console drops
  EXIT=0                                  # pytest's summary line, so counts
                                          # via --junitxml:
  tests=743 failures=0 errors=0 skipped=0   (723 before + 20 new)

  $ uv run ruff check src/buyerintel/sources/scenarios.py tests/test_scenarios.py
  All checks passed!
  ```

  Library verification (rule 2): scrapling `Selector.find_similar(similarity_threshold=0.2, ignore_attributes=('href','src'), match_text=False)` probed - it returns the sibling cards EXCLUDING the element itself (9 for a 10-card grid), so the s7.4 "8 or more similar elements" check is `len(similar) >= 8` over the returned siblings; `Selector.css`/`attrib`/`text` confirmed on 3.1.5-era scrapling; no other new library calls.

- [x] **M9.3.2** (2026-11-26) The eleven new scenarios (s7.4 table), each with a synthetic fixture under `tests/fixtures/sites/<id>/`, a test, and a `config/scenario_status.yaml` entry: **L1** static tables - >= 5 body rows and a name/company/exhibitor header cell; header cells map through the SAME Door C role detector (`detect_columns` + `rows_from_part` on a hand-built `SheetPart`). **L3** plain lists - >= 8 short linked `<li>`; text is the name, the link the resolved profile_url. **L6** alphabet/category index - >= 10 single-letter links; every letter page visited, L1-L4 run per page, rows unioned. **L7** load-more/infinite scroll - < 10 candidates plus a load-more/show-more/mehr/voir-plus button; the scroll-and-click loop lives in the page_action callable (s7.8) and stops after 2 stable rounds or `max_scroll_rounds` (40); without a render callable it reports `needs_js` with the verified note `browser unavailable; run: uv run scrapling install`. **L9** filter iteration - filter links (country first) + a result-cap notice; values visited one at a time, L1-L4 (plus payload mapping) per value, rows unioned. **L10** sitemap profiles - >= 20 URLs containing company/exhibitor/member/profile/supplier; one thin IntakeRow per URL (`name` from the slug, `profile_url`), capped at `max_profiles` (5000). **L11** downloadable lists - .csv/.xlsx handed to Door C's parser with label `file-link:<host>` (25 MB cap; `PageContext` gained `fetch_bytes`); PDF without a text extractor (pypdf NOT installed) is reported `unverified` and skipped, per spec. **L13** iframe/shadow-DOM content - iframe present AND < 10 candidates in the main document; runs the ladder on the iframe src. **D1** generic profile - website from a website-labelled block or bare-domain anchor text (external, non-company host), mailto:/tel: links + email/phone regexes (`PhoneNumberMatcher` with region None), address label regex over the body text (URL/email/social/heading stop markers), product lists under matching headings, social links. **D2** JSON-LD - Organization/LocalBusiness name/url/telephone/email/address/sameAs first, D1 fallback. **D3** XHR detail - captured payloads through `exhibitors_from_payload_json` + the Door C field detector; `needs_js` without a browser. Acceptance: `uv run pytest tests/test_scenarios.py -q`. Proof:

  ```text
  $ uv run pytest tests/test_scenarios.py -q
  40 passed, 0 failed (junitxml: tests=40 failures=0 errors=0; 20 new)
  $ uv run pytest tests/test_exhibitors_auto.py --junitxml=...
  tests=26 failures=0 errors=0            (M9.3.1 wrappers unchanged)
  $ uv run pytest --tb=no -q              # full suite; this console drops
  EXIT=0                                  # pytest's summary line, so counts
                                          # via --junitxml:
  tests=763 failures=0 errors=0 skipped=0   (743 before + 20 new)
  $ uv run ruff check src/buyerintel/sources/scenarios.py tests/test_scenarios.py
  All checks passed!
  ```

  Library verification (rule 2): scrapling probed - `el.text` misses nested markup, `el.xpath("string(.)")` returns text handlers (used as `_el_text`); `phonenumbers.PhoneNumberMatcher(text, region)` probed working; pypdf probed NOT installed (so L11's PDF path reports `unverified` without adding a dependency); `uv run scrapling --help` confirms `install` is the right sub-command for the s7.8 note.

- [x] **M9.3.3** (2026-11-26) **JS-shell escalation** (`enrich/fetch.py`): new `_visible_chars` (comments/scripts/styles/tags stripped, whitespace collapsed) and an optional `FetchLadder.fetch(min_visible_chars=...)` (default None, so every existing caller behaves as before): when given and a **rung-1 or rung-2** response is a 200 page with fewer visible chars, it raises `BlockedError` so the next rung - the rung-3 browser - runs (rung 3 IS the browser, never escalated past). **Real render** (`exhibitors/dynamic.py` + `sources/scenarios.py`): `_scrapling_scenario` refactored into `_stealthy_scenario(url, *, scrolls, settle_seconds, captured, actions, wait_selector) -> (html, final_url)` (the JSON capture + reload wiring unchanged; `actions` - the caller's scroll/click loops - run as page_action when given, else the existing default scroll-and-click rounds; `wait_selector` passed through to `StealthyFetcher.fetch`, verified via inspect); `_scrapling_scenario` kept as a thin str wrapper (`render_dynamic_capture` unchanged); new `render_browser(url, *, actions, scrolls, settle_seconds, wait_selector) -> (html, payloads, final_url)` raising `DynamicUnavailable("browser unavailable; run: uv run scrapling install")` when no browser; new `sources/scenarios.py::make_render(*, scrolls, settle_seconds, wait_selector)` returning the `render(url, *, actions) -> RenderResult(html, json_payloads, final_url)` callable, or **None** when `scrapling_available()` is false (the runner attaches nothing and the scenarios report `needs_js`). Response `.url` attribute verified via inspect for `final_url`. Acceptance: stub-`page_action` runner test (stubbed `_stealthy_scenario` runs the caller's loop) verifies L7's scroll loop stops after 2 stable rounds through the REAL render wiring. Proof:

  ```text
  $ uv run pytest tests/test_scenarios.py tests/test_enrich_fetch.py -q --junitxml=...
  tests=58 failures=0 errors=0 skipped=0    (40 scenarios + 5 escalation + 4 render)
  $ uv run pytest tests/test_exhibitors_auto.py tests/test_enrich_fetch.py --junitxml=...
  tests=40 failures=0 errors=0              (26 auto wrappers unchanged)
  $ uv run ruff check src/buyerintel/enrich/fetch.py src/buyerintel/exhibitors/dynamic.py src/buyerintel/sources/scenarios.py tests/test_enrich_fetch.py tests/test_scenarios.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=772 failures=0 errors=0 skipped=0    (763 before + 9 new)
  ```

  Library verification (rule 2): `inspect.signature(StealthyFetcher.fetch)` - kwargs include `page_action`, `wait_selector`, `disable_resources`, `solve_cloudflare` (scrapling 0.5.1); the Response class exposes `.url`/`.status`/`.html_content` (used for `final_url`); `playwright.sync_api.Page` has evaluate/wait_for_timeout/locator/click/on/reload.

- [x] **M9.3.4** (2026-11-26) **`sources/registry.py`** (new): `normalize_source_url` (strip tracking params - all `utm_*` plus fbclid/gclid/msclkid/dclid/yclid/twclid/igshid/mc_cid/mc_eid/_hsenc/_hsmi/vero_id/wickedid - and fragments, lowercase host, keep path; a query with only tracking params is dropped, a clean query is kept verbatim; a bare domain gets `https://`); `upsert_source(session, url, *, kind=None, name=None, country=None, discovered_via='manual') -> Source` - looks up by `lower(url)` (the `uq_source_url_lower` index), returns the existing row on collision filling only EMPTY kind/name/country fields (first `discovered_via`/`discovered_at` win), `status='new'`, kind validated against the s7.1 kinds. **Migration `0005_seed_sources`**: one `expo` row per `config/expo_maps` stem (excluding `_generic`), `status='unknown'`, no URL, NAMED from the map's `expo:` key (fallback stem) so `import_workbook` - which get-or-creates by that exact name - reuses the seeded row; case-insensitive skip makes it idempotent; real downgrade (deletes exactly the seeded, untouched rows). **CLI** (s7.2 method 5): `buyerintel sources-add URL... [--kind] [--name] [--country]` (manual; prints created/updated per URL), `sources-list [--kind] [--status]`, `sources-seed` (runs `upgrade_head` = executes 0005 once, reports the revision + expo total; the search part is M9.5.7). Acceptance: same URL twice with a tracking query and different case -> one row (unit + CLI). Proof:

  ```text
  $ uv run pytest tests/test_sources_registry.py -q --junitxml=...
  tests=11 failures=0 errors=0
  $ uv run pytest tests/test_migrations.py tests/test_expos.py tests/test_cli_smoke.py tests/test_sources_registry.py --junitxml=...
  tests=35 failures=0 errors=0
  $ uv run ruff check src/buyerintel/sources/registry.py migrations/versions/0005_seed_sources.py src/buyerintel/cli.py tests/test_sources_registry.py tests/test_migrations.py tests/test_expos.py tests/test_score_matching.py tests/test_score_scoring.py tests/test_exhibitors_auto.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=783 failures=0 errors=0 skipped=0    (772 before + 11 new)
  $ uv run buyerintel db-upgrade
  at revision: 0005_seed_sources
  $ uv run buyerintel sources-seed
  at revision: 0005_seed_sources
  expo rows seeded from config/expo_maps; total: 8
  ```

  Necessary-consequence test updates (logged in DECISIONS): `tests/test_migrations.py` HEAD constant -> `0005_seed_sources` (+ the pending-revisions list); the seeded expo rows now exist in every fresh test DB, so `tests/test_expos.py` counts the ingested expo by name, `tests/test_score_matching.py`/`test_score_scoring.py` reuse the seeded `Anuga` row (unique name collision), and `tests/test_exhibitors_auto.py::test_auto_mine_end_to_end_static` asserts the mine creates exactly one expo via a before/after count.
- [x] **M9.3.5** (2026-11-26) **`sources/probe.py`** (new): `probe_source(session, source, *, render, ladder_config)` - s7.3: fetch through `FetchLadder` (rung recorded), classify the kind from `sources.yaml` keywords (stored only when other/unset), run the ladder **dry** with `max_pages_probe` (2), follow up to **3** candidate list pages from `find_list_pages` when the start page is not a list (keep the most rows), write the `scrape_run` (attempts + first-5 sample), and decide the status: rows >= `min_rows` -> `active`, `fail_count=0`, `next_check_at=+7d`, MINE_SOURCE next; else `dormant` (`fail_count+=1`, `+30d`; 3 failed probes -> `failing`). `mine_source(..., expo_id, year)` - the ladder for real with `max_pages_mine` (50), rows into `intake_rows(door='A')` (+ `expo=(name, year)` -> editions/appearances), source bookkeeping (`last_mined_at`, `last_rows`, `total_rows`), scrape_run. **Fetch-level error classes first** (s7.7 first-match, in the order the steps happen): BlockedError -> `blocked`; JS shell (visible < 500 chars AND >= 3 scripts - the s7.4/L8 formulation) -> browser render if available else `needs_js`; other fetch failure -> `network`. **Ladder runner** (`scenarios.py`): `SCENARIOS` tuple (L1..L13), `run_ladder(ctx, *, min_rows, max_pages, max_scroll_rounds, recipe, scenarios) -> LadderReport(winner, result, attempts, error_class, applied)` - applies() for every scenario, descending score with a cheap-first cost order (DOM-only < sub-page fetches < downloads < browser), stops at the first scenario with >= min_rows rows; recipe `scenarios:` list overrides the order; s7.7 class by the table's own precedence (blocked > needs_js > network > timeout > no_list > parse_empty); `winner` only set when min_rows was reached. **Jobs** (`pipeline/jobs/door_a.py`, registered by importing `pipeline.jobs` from the worker): `SOURCE_PROBE` -> `JobOutcome(next_jobs=[MINE_SOURCE])` when a list was found (s6.1: gates never enqueue directly); `MINE_SOURCE` payload `{expo_id?, year?}` (unknown expo_id -> ValueError -> dead); handlers never commit (the worker owns the transaction). **Intake fix**: `_create_company` now actually stores `intake_door` (the door param was dead - even Door C rows had NULL). Acceptance (all four classes over a local `http.server`): proof:

  ```text
  $ uv run pytest tests/test_probe_mine.py -q --junitxml=...
  tests=11 failures=0 errors=0
  $ uv run pytest tests/test_probe_mine.py tests/test_scenarios.py --junitxml=...
  tests=55 failures=0 errors=0
  $ uv run ruff check src/buyerintel/sources/scenarios.py src/buyerintel/sources/probe.py src/buyerintel/pipeline/jobs src/buyerintel/pipeline/worker.py src/buyerintel/intake/core.py tests/test_probe_mine.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=794 failures=0 errors=0 skipped=0    (783 before + 11 new)
  ```

  Acceptance detail: `test_worker_runs_probe_then_mine_end_to_end` (SOURCE_PROBE enqueued -> worker -> MINE_SOURCE via next_jobs -> companies with `intake_door='A'`, two scrape_runs) and `test_mine_with_expo_creates_appearances` (MINE with the seeded BIOFACH expo_id + year 2026 -> >= 5 companies + >= 5 ExpoAppearances on one edition); `no_list` (empty page, dormant, no mine enqueued), `needs_js` (D3/shell.html with render=None; note carries `scrapling install`), `blocked` (403 route) all via the http.server thread with rungs 2+ disabled in the test ladder config.

- [x] **M9.3.6** (2026-11-27) **`sources/recipes.py`** (new, s7.5): `SiteRecipe` pydantic loader (`extra="forbid"`, house style) covering the full s7.5 shape (host/kind/verified_on/fixture/list_url/scenarios/item_selector/fields/pagination/api/detail/notes + the learned keys `scenario`/`learned_on`/`scroll_rounds`); `load_recipe(source)` - the explicit `source.recipe` stem in `config/sites/` first, else the learned file `config/sites/_learned/<host>.yaml`; a hand recipe without `verified_on` or `fixture` is IGNORED (warning, never fatal); a learned file without `learned_on` is ignored; `write_learned(host, scenario_id, scroll_rounds=...)` writes ONLY the winning id (+ `scenarios: [id]`, `scroll_rounds`, `learned_on`) and `delete_learned(host)`. **Wiring**: both probe and mine load the recipe and pass it to `run_ladder` (order override, s7.4); **learning happens in `mine_source` only** - after a successful ladder on a source without a hand recipe, the learned file is written; the relearn rule: `prev_last_rows` captured before the mine, and a learned run returning less than half of it deletes the file and re-runs the FULL ladder in the same mine (the fallback result is the one used; a successful fallback writes a fresh learned file). `upsert_source` gained the `recipe` kwarg (fill-empty-on-collision) - the `Source.recipe` column existed since 0002 but was unreachable. Acceptance: a learned recipe is written after a first successful mine and used first on the second (proved with a spy on `probe.run_ladder`: first mine -> recipe None, second mine -> `{'scenarios': ['L1']}`). Proof:

  ```text
  $ uv run pytest tests/test_recipes.py -q --junitxml=...
  7 passed, 0 failed
  $ uv run pytest tests/test_recipes.py tests/test_probe_mine.py tests/test_scenarios.py tests/test_sources_registry.py --junitxml=...
  tests=73 failures=0 errors=0
  $ uv run ruff check src/buyerintel/sources/recipes.py src/buyerintel/sources/probe.py src/buyerintel/sources/registry.py tests/test_recipes.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=801 failures=0 errors=0 skipped=0    (794 before + 7 new)
  ```

  Test details: the relearn test swaps the served page (mutable http.server routes) AND clears `search_cache` (the ladder caches 7 days, so a changed page needs a cache bust); the kept test proves the learned file survives when rows hold (6 >= 6/2); the hand-recipe test proves missing `verified_on`/`fixture` is ignored; `test_every_recipe_runs_on_its_fixture_with_five_named_rows` loops the REAL `config/sites/*.yaml` (none exist yet - vacuous until the first recipe; the machinery is proven by the tmp-dir tests). Follow-up (same day): the M9.3.5 worker tests leaked a learned file into the real `config/sites/_learned/` on the first post-wiring full-suite run - they now monkeypatch `recipes.DEFAULT_SITES_DIR` to a tmp dir (see the DECISIONS follow-up row); suite still 801 / 0 after the fix.
- [x] **M9.3.7** (2026-11-27) **`sources/expo_refresh.py`** (new, s7.6): `expo_refresh(session, expo, *, ladder_config, today)` - fetches `expo.website` through the ladder (no website / blocked / JS shell -> `ok=False`, nothing changed); extracts dates and edition years with the s7.6 precedence: **JSON-LD `Event` first** (own walker handles dicts/@graph/subEvent/itemListElement; startDate/endDate ISO, time parts tolerated), else **text dates near 'dates'/'when'** (160-char windows; formats: ISO, d.m.y, d/m/y, `15-19 October 2028` ranges, `15 October 2028`, US `October 15-19, 2028` / `October 15, 2027`; tag-stripping glue like `2028Dates:` is repaired by a digit/letter space insert), else **a year in the page title**; only dates between today minus 1 year and today plus 3 years are accepted. One candidate per year (JSON-LD wins), one edition per year (get-or-create; new year = a change); venue/city from JSON-LD `location` (no text fallback - the spec defines none); the exhibitor-list URL via `find_list_pages` (a CHANGED URL is a change); `next_start` = the earliest upcoming start (else the latest past one) with `status` upcoming/past; the **next-check window is COMPUTED and reported** (`summary['next_check_days']`: within 120 days -> 7, later -> 30, past -> 90, from `expo_check_days`) - the expo table has NO `next_check_at` column (s4.3), so nothing is stored; the M9.4.5 scheduler consumes the rule. `trigger_year` = the earliest new edition year (else the chosen one). **Job** (`door_a.py::EXPO_REFRESH`, payload `{}`): a change + `expo.source_id` -> `MINE_SOURCE` next-job `{expo_id, trigger_year}`; unknown expo -> ValueError -> dead. **s7.6 item 4 completed**: `mine_source` with an expo now writes `expo_edition.exhibitor_count`/`mined_at` and `expo.last_mined_at`/`rows_last`. Fixtures: `tests/fixtures/sites/expo_refresh/{event_jsonld,text_dates,past_dates,changed_list}.html` (static dates; tests inject `today` relative to them so they never rot). Proof:

  ```text
  $ uv run pytest tests/test_expo_refresh.py -q --junitxml=...
  tests=7 failures=0 errors=0
  $ uv run pytest tests/test_probe_mine.py tests/test_recipes.py tests/test_scenarios.py tests/test_worker.py tests/test_sched.py tests/test_cli.py --junitxml=...
  tests=89 failures=0 errors=0
  $ uv run ruff check src/buyerintel/sources/expo_refresh.py src/buyerintel/sources/probe.py src/buyerintel/pipeline/jobs/door_a.py tests/test_expo_refresh.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=808 failures=0 errors=0 skipped=0    (801 before + 7 new)
  ```

  Acceptance coverage: `soon` (+7d, JSON-LD fixture 68 days ahead, upcoming, venue/city/edition dates), `later` (+30d, plain-text fixture 400 days ahead, venue stays NULL), `past` (+90d, status past), and a changed list URL + new edition year both reported as changes with `trigger_year` 2028; the worker test (page built dynamically around the real today) proves `EXPO_REFRESH` -> `MINE_SOURCE` `{expo_id, year}` through the queue. Library verification (rule 2): `datetime.strptime` formats probed; the ISO regex trailing-`\b` bug (fails before "T" in `2027-02-03T09:00:00`) found by probe and fixed with `(?!\d)`.

- [x] **M9.3.8** (2026-11-27) **`intake/profile_follow.py`** (new, s5.6): `follow_profile(session, company, *, config, render, ladder_config, sites_dir) -> list[IntakeRow]` - reads the profile URL (the `contact_point(kind='profile')` written at intake, latest first), finds the `source` whose host matches (www-stripped, both variants) and loads its recipe (s7.5), fetches the page through `FetchLadder` (blocked / any fetch exception -> `[]`), a JS shell is rendered (injected render or `make_render`; no browser -> `[]`), then runs **D2** (JSON-LD Organization/LocalBusiness with the D1 fallback, `max_pages=1`) on a `PageContext` carrying the recipe. Empty return = failure signal.
  **`intake/classify.py::classify_company_url`** (s5.4): `normalize_website(url, non_company_hosts)` decides - a company site (or bare domain) sets `company.domain` ONLY when empty (never overwrite) + the normalized website_url and removes 'domain' from `needs`, route `site_only`; a non-company host becomes a contact point with the same kind intake itself stores (network name for social hosts, else 'social'/'profile') and CLEARS `website_url`, route `profile_link`; a **marketplace** host additionally `upsert_source(kind="marketplace", discovered_via="link")` and reports `source_id`.
  **Jobs** (`door_a.py`, payload `{}`, entity company): `URL_CLASSIFY` -> `ENRICH_LIGHT` (site_only, priority 50) / `SOURCE_PROBE` on the new source (marketplace) / `PROFILE_FOLLOW` (profile_link, priority 60); `PROFILE_FOLLOW` -> `follow_profile` rows re-fed through `intake_rows(source=<profile host>, door="A")` - intake's own `_FIRST_JOB` router then enqueues the first job for the NEW richness class (may be rich) - or failure -> `DOMAIN_FIND` (priority 60; dead-letters until M9.4.3 implements it). `_priority(base, company)` adds 20 for tier-1 companies (s5.4). Handlers never commit (worker owns the transaction); unknown entity -> ValueError -> dead. Proof:

  ```text
  $ uv run pytest tests/test_profile_jobs.py -q --junitxml=...
  tests=8 failures=0 errors=0
  $ uv run pytest tests/test_probe_mine.py tests/test_recipes.py tests/test_scenarios.py tests/test_intake.py tests/test_worker.py tests/test_cli_smoke.py --junitxml=...
  tests=100 failures=0 errors=0
  $ uv run ruff check src/buyerintel/intake/profile_follow.py src/buyerintel/intake/classify.py src/buyerintel/pipeline/jobs/door_a.py tests/test_profile_jobs.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=816 failures=0 errors=0 skipped=0    (808 before + 8 new)
  ```

  Acceptance coverage: a profile-only row (name + profile link) becomes a company with `domain == "acme-natur.example"` and the `info@acme-natur.example` email after `PROFILE_FOLLOW` runs through the real worker against the D1 fixture profile page (merged, not duplicated; richness re-classified); no-profile-contact -> `[]`; blocked fetch -> `[]`; site_only / facebook / alibaba / never-overwrite classify rules; the handler routing (URL_CLASSIFY -> ENRICH_LIGHT, PROFILE_FOLLOW failure -> DOMAIN_FIND with `ok=False`). Library verification (rule 2): `normalize_website` probed - the non-company tuple kind is the NETWORK NAME for social hosts (`('facebook', url)`), not 'social', so the contact point stores exactly what intake stores.

M9.4 Gates (enrichment, scoring, people, scheduler):

- [x] **M9.4.1** (2026-11-27) **`EnrichEngine.run_stages(company, stages)`** (s6.2): runs the named stage functions (`STAGES` ids; unknown -> ValueError) for one company and returns ``{stage: detail}``; a stage returning ``stop: True`` ends the run (light below the pre-score threshold stops before the crawl). The checkpoint engine (`run_company`/`run()`) is untouched and stays CLI-only. **`STAGE_JOB_STAGES`** maps job -> stages: light=[s0,s1,s2], deep=[s3,s4,s6] (s5 belongs to PEOPLE), people=[s5], paid=[s7]. **`mark_stage`** upserts `company_stage` (intake creates the five pending rows only for new companies - merged companies get get-or-create). **`fix_name_guess`** (s8.5): only when intake flagged the row (`extra['name_guess']` lands in `company.attributes`) and `display_name` is empty; fetches the site home page through the ladder; name order og:site_name -> `<title>` (longest non-generic separator part) -> legal-name pattern in the visible text; sets `display_name`, keeps the guessed name as an alias (kind trade); canonical_name untouched. **Jobs** (`pipeline/jobs/enrich.py`, entity company): `ENRICH_LIGHT` (s0-s2 + name fix + needs recompute from stored contacts; next `SCORE` 70), `ENRICH_DEEP` (s3,s4,s6; no next job - the 'SCORE again if new evidence changed the profile text' signal is undefined, deferred to M9.4.2), `PEOPLE` (payload `{deep: bool}` EXACT - missing key -> ValueError; tier 3 / no tier -> stage `skipped` detail 'tier 3', no next jobs; else `discover_people` with `deep` from the payload; next `SCORE` 70 + `PAID_GATE` 50 for tier 1), `PAID_GATE` (s7 unchanged; no next jobs). All next-job priorities get the +20 tier-1 bump (`_priority`). **s5 stop semantics** (s6.3): no tier -> `{'stop': True, 'skipped': 'awaiting tier'}` (an unscored company must not be marked complete - the old deadlock), tier 3 -> explicit `{'stop': False, ...}`. Handlers build the engine via `_make_engine` (LLMRouter + SearchRouter; tests inject a controlled engine). Proof:

  ```text
  $ uv run pytest tests/test_enrich_jobs.py -q --junitxml=...
  tests=8 failures=0 errors=0
  $ uv run pytest tests/test_enrich_engine.py tests/test_enrich_stages_m6.py tests/test_enrich_fetch.py tests/test_enrich_verify.py tests/test_worker.py tests/test_sched.py tests/test_cli.py tests/test_intake.py tests/test_profile_jobs.py tests/test_migrations.py --junitxml=...
  tests=109 failures=0 errors=0
  $ uv run ruff check src/buyerintel/enrich/engine.py src/buyerintel/pipeline/jobs/enrich.py src/buyerintel/pipeline/jobs/__init__.py tests/test_enrich_jobs.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=824 failures=0 errors=0 skipped=0    (816 before + 8 new)
  ```

  Acceptance coverage: existing enrichment tests still pass (regression cluster above); per-job tests with fake search (`FakeSearch` records queries) and fake fetch (ladder monkeypatch): light runs s0-s2 and stores the fixture email, fixes a flagged name guess from og:site_name + alias, recomputes needs, below-threshold stops before the crawl and still routes SCORE; deep runs s3/s4/s6 with the fake search; PEOPLE routes by tier (SCORE / +PAID_GATE tier 1) and skips tier 3 + unscored with detail 'tier 3'; PAID_GATE writes the paid stage; run_stages honors stop and rejects unknown stages.

- [x] **M9.4.2** (2026-11-27) **`SCORE` job** (`pipeline/jobs/enrich.py`, s6.2 + s6.3): wraps the EXISTING rule chain - `score.rules.run_rule_chain(session, company, _load_context(session))` with `_load_context` = `load_context(llm=LLMRouter(session))`, exactly what `score_run` in cli.py builds (reused, not duplicated); the chain writes `company.state`/`state_reason`/`score`/`tier` and a `ScoreRun` row itself. The job marks `company_stage('score')` done with detail `{rule, verdict, state, reason, score, tier, previous_tier, tier_changed, reason_requested?}` (payload `{reason?: str}` is optional per s6.2). **Routing** (s6.2 table + s6.3 rules, unified): `ENRICH_DEEP` (priority 40) when the tier is set and the deep stage is `pending`/`failed`; `PEOPLE` (priority 45, payload `{'deep': tier == 1}`) for tiers 1-2 when the people stage is `pending`/`failed`/`skipped` - a promotion (tier change) therefore re-queues a people stage that was skipped at tier 3, and done stages are never re-enqueued (all next_jobs carry `dedupe_key=company:{id}`, deduped on `(job_type, dedupe_key)` among active items). All priorities +20 for tier 1 (`_priority`). RuleResult verified via inspect: fields name/verdict/state/reason/detail; `assign_tier` reads injectable thresholds. Proof:

  ```text
  $ uv run pytest tests/test_pipeline_tier_flow.py -q --junitxml=...
  tests=5 failures=0 errors=0
  $ uv run pytest tests/test_worker.py tests/test_sched.py tests/test_cli.py tests/test_enrich_jobs.py tests/test_enrich_engine.py tests/test_enrich_stages_m6.py tests/test_score_rules.py tests/test_score_scoring.py tests/test_intake.py tests/test_profile_jobs.py tests/test_migrations.py --junitxml=...
  tests=115 failures=0 errors=0
  $ uv run ruff check src/buyerintel/pipeline/jobs/enrich.py tests/test_pipeline_tier_flow.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=829 failures=0 errors=0 skipped=0    (824 before + 5 new)
  ```

  Acceptance coverage (the s6.3 test, END TO END through the real worker): intake creates the company + five pending stages + ENRICH_LIGHT; the worker drains the whole chain - light (crawl stores the linkedin contact that satisfies the liveness rule), score assigns **Tier 1** (injected thresholds via the `_load_context` seam), PEOPLE created and run with a fake search router, PAID_GATE runs (no API keys -> `no_key`, no network); all five stages done, queue empty; re-scored to **Tier 3** -> tier changes, no further jobs appear, the done stages stay done. Plus per-tier routing (t1: ENRICH_DEEP 60 / PEOPLE 65 deep=True; t2: 40/45 deep=False; t3: deep only), promotion re-queues a skipped people stage, done stages never re-queued, and the score-stage detail.

- [ ] **M9.4.2** `SCORE` job wrapping the existing rule chain, tier-based next jobs, re-queue on tier change. Proof: `tests/test_pipeline_tier_flow.py`.
- [x] **M9.4.3** (2026-11-27) **`intake/domain_find.py`** (new, s5.5): `find_domain(session, company, *, search, llm, config) -> DomainResult` - returns early (`domain_exists`) when a domain exists (never overwritten). Queries (s5.5 item 1): `"<name>" <country> official website`, `"<name>" [<city>] <country>`, `"<name>" <product terms | herbs spices>` (the product hint is the first `ExpoAppearance.listed_products` entry, expanded via `search/querygen.py::product_terms` - the spec's 'ontology.py' home for it), plus a legal-name variant of query 1 when the legal name differs; **stop early** once a candidate reaches `accept`. Up to `max_candidates` (8) results per query; hosts in `non_company_hosts` dropped; reduced to registrable domains via `domain_of`. **Scoring** (sum, cap 1.0): `fuzz.partial_ratio(normalized_name, domain_label)/100 * 0.35` (name tokens with legal suffixes dropped), title token coverage >= 60 % -> +0.20, snippet contains the city or country -> +0.10, ccTLD match (ISO2 from `country_to_iso2`) or `.com` -> +0.05, phone-digit fragment (last 6 digits of a stored phone) or street token (first alpha token >= 4 chars of the address) in the snippet -> +0.10, rank bonus `min(0.10, max(0, 6-rank)*0.02)`, same domain from two engines or two queries -> +0.10. **Verification** of the top two via `FetchLadder`: title-or-h1 coverage -> +0.15, page phone digits or street token -> +0.20, legal name -> +0.10 (fetch failures add nothing, are logged). **Decision**: >= accept (0.75) -> accept (domain + `website_url=https://{domain}`, `domain` removed from needs); between review (0.55) and accept -> ONE LLM call (`complete_json`, schema `{same_company, confidence, reason}`, task judging, data_class public) with the row, the URL, the title and a 600-char excerpt - accept when `same_company` and `confidence >= llm_min_confidence` (0.7); below review, an LLM rejection or any LLM error -> the best candidate stored as `contact_point(kind='website', confidence=<score>)` and `needs += ['domain_unverified']`; no candidates -> the need only. **Job** (`door_a.py::DOMAIN_FIND`, payload `{}`): accepted -> `ENRICH_LIGHT` (50, +20 tier-1); otherwise no next job. Proof:

  ```text
  $ uv run pytest tests/test_domain_find.py -q --junitxml=...
  tests=8 failures=0 errors=0
  $ uv run pytest tests/test_intake.py tests/test_profile_jobs.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_worker.py tests/test_cli_smoke.py tests/test_normalize.py tests/test_discover.py --junitxml=...
  tests=96 failures=0 errors=0
  $ uv run ruff check src/buyerintel/intake/domain_find.py src/buyerintel/pipeline/jobs/door_a.py tests/test_domain_find.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=837 failures=0 errors=0 skipped=0    (829 before + 8 new)
  ```

  Acceptance coverage: accept at >= 0.75 (a 0.715 candidate pushed over by the verification fetch's title bonus), LLM tie-break in the 0.55-0.75 band (accepted; asked exactly once), LLM rejection and below-review both store the website contact (confidence == score) and set `domain_unverified`, below-review never calls the LLM, an LLM error degrades to the unverified path, a directory host (europages.com, in `non_company_hosts`) is never accepted, an existing domain is never overwritten (not even searched), and the job routes ENRICH_LIGHT on accept / nothing otherwise. Bug found by the tests (rule 2 probe): `"" in snippet` is always True when city AND country are empty - the snippet-location check now requires a non-empty value.

- [ ] **M9.4.4** `enrich_checkpoint` compatibility shim from `company_stage`. Proof: `buyerintel enrich-status` unchanged on a seeded DB.
- [ ] **M9.4.4** `enrich_checkpoint` compatibility shim from `company_stage`. Proof: `buyerintel enrich-status` unchanged on a seeded DB.
- [x] **M9.4.4** (2026-11-27) **`enrich_checkpoint` compatibility shim** (`enrich/engine.py::sync_checkpoint`, s4.3): keeps the old single-row checkpoint updated FROM `company_stage` so the existing coverage meters stay correct; the checkpoint is no longer used to decide what is pending. Rules: the deepest DONE stage wins via the reverse-of-0004 mapping (light->s2, score->s1, deep->s6, people->s5, paid->s7); `pending`/`skipped`/`failed` stages never advance it (matching the backfill's "s5 recorded WITHOUT a skip detail" rule); the stage never moves BACKWARD (a CLI-era checkpoint may be deeper - only the `company_stage` annotation is added); no checkpoint row is created until at least one stage is done; the row's old detail keys survive and the observed statuses are recorded under `detail['company_stage']`. Wired into `mark_stage` (every enrich-family job write therefore keeps the meters fresh - no extra call sites). `buyerintel enrich-status` renders exactly `coverage(session)` rows (verified in cli.py:341-361 - the meters ARE the output). Proof:

  ```text
  $ uv run pytest tests/test_checkpoint_shim.py -q --junitxml=...
  tests=6 failures=0 errors=0
  $ uv run pytest tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_enrich_engine.py tests/test_enrich_stages_m6.py tests/test_worker.py tests/test_cli.py tests/test_intake.py tests/test_migrations.py --junitxml=...
  tests=81 failures=0 errors=0
  $ uv run ruff check src/buyerintel/enrich/engine.py tests/test_checkpoint_shim.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=843 failures=0 errors=0 skipped=0    (837 before + 6 new)
  ```

  Acceptance coverage: deepest-done-stage mapping through light->s2 / deep->s6 / people (deepest stays s6) / paid->s7; skipped+pending never advance; a CLI-era s7 checkpoint is kept (annotated, not regressed); no row without done stages; `coverage()` counts a light-done company as enriched (1/2, 0.5) and the untouched one not - the same rows `enrich-status` prints (format `{tier, enriched, total, coverage}` unchanged, also asserted by the existing `test_coverage_meter`); the ENRICH_LIGHT job through the registry produces the s2-done checkpoint.

- [x] **M9.4.5** (2026-11-27) **Scheduler rewritten to enqueue-only** (s6.4): `pipeline_sweep` walks companies in id order (capped at 500 per run, `params['limit']` override) and enqueues `ENRICH_LIGHT` (50) for pending `light`, `SCORE` (70) for pending `score`, and `PEOPLE` (45, payload `{deep: tier == 1}`) for pending `people` **only when tier is 1 or 2** (s6.3 - the job itself skips tier 3 / no tier); `pending`/`running`/`done`/`skipped`/`failed`-stage companies are left alone (the acceptance: none for done ones); the `(job_type, company:{id})` dedupe key makes repeated sweeps idempotent while jobs are active. `expo_refresh_enqueue` (daily cron now - the task self-checks the windows, a monthly fire would delay due refreshes by weeks): enqueues one `EXPO_REFRESH` (60, dedupe `expo:{id}`) per expo whose s7.6 window has elapsed - the window is DERIVED from `next_start`/`today` (within 120 days -> 7d, later -> 30d, past -> 90d, from `sources.yaml expo_check_days`; no dates -> the 30d cadence) because the expo table has NO `next_check_at` column (s4.3; the M9.3.7 decision); never-checked expos are always due. `source_refresh` (weekly cron `0 2 * * 1`): `MINE_SOURCE` (60, dedupe `source:{id}`) for `status='active'` sources with `next_check_at <= now` (NULL -> never due). `enrich_queue` and the old workbook-ingest `expo_refresh` are DELETED from tasks.py. **`run_job` (bug B6)**: every failed attempt rolls the session back; retries sleep with exponential backoff (`BACKOFF_BASE_S=2`: 2 s, 4 s, 8 s, capped 60 s - injectable via `runner.time.sleep`); after the LAST failed attempt the rollback runs FIRST and the error JobRun is re-created afterwards, so the dirty state is discarded while the error record survives the caller's commit. The 8 cron jobs remain (2 replaced in place) + `source_refresh` = 9 in `config/schedules.yaml`. Proof:

  ```text
  $ uv run pytest tests/test_sched_m9.py -q --junitxml=...
  tests=8 failures=0 errors=0
  $ uv run pytest tests/test_sched.py tests/test_cli.py tests/test_cli_smoke.py tests/test_worker.py tests/test_pipeline_tier_flow.py tests/test_enrich_jobs.py tests/test_expo_refresh.py tests/test_probe_mine.py tests/test_migrations.py --junitxml=...
  tests=77 failures=0 errors=0
  $ uv run ruff check src/buyerintel/sched/tasks.py src/buyerintel/sched/runner.py tests/test_sched_m9.py tests/test_sched.py tests/test_cli.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=851 failures=0 errors=0 skipped=0    (843 before + 8 new)
  ```

  Acceptance coverage: `pipeline_sweep` enqueues pending-stage jobs (light+score for the all-pending company, PEOPLE with deep=True/False by tier, +20 tier-1) and NOTHING for done or skipped companies; a second sweep enqueues nothing (dedupe); 505 companies -> exactly 500 processed (500 lights + 500 scores). `expo_refresh_enqueue`: a soon expo checked 8 days ago is due (7d window), a later one is not (30d), a past one is due (90d), a never-checked one is due, and the 0005-seeded expos are due too. `source_refresh`: active+past-due enqueued, dormant/future/no-date not, idempotent. `run_job`: sleeps [2.0, 4.0] across three attempts, error row says 'attempt 3', the dirty Company from the failed task does NOT survive `session.commit()` while the error JobRun does; the ok path is unchanged. Spec-forced fallout: `test_sched.py::test_every_typical_task_dispatches` and `test_cli.py::test_jobs_list_shows_seeded_typical_jobs` updated to the new task ids.

- [x] **M9.4.6** (2026-11-27) **`buyerintel pipeline-kickstart [--limit N]`** (s4.4 + s6.4, cli.py): enqueues `ENRICH_LIGHT` / `SCORE` / `PEOPLE` for every company with pending `company_stage` rows - the post-migration kickstart (s4.4: "After upgrade the owner runs `buyerintel pipeline-kickstart`, which enqueues pending work"; migrations never enqueue). DELEGATES to the `pipeline_sweep` scheduler task (one rules home: pending stages only, PEOPLE for tiers 1-2 with `deep = tier == 1`, the 500-company cap, dedupe) with `--limit` mapping to `params['limit']`; session opened per the CLI convention (`load_settings` -> `init_db` -> `get_session` -> `install_audit`, rollback on error), output `kickstart: {summary}`. Proof:

  ```text
  $ uv run pytest tests/test_kickstart.py -q --junitxml=...
  tests=3 failures=0 errors=0
  $ uv run pytest tests/test_worker.py tests/test_sched_m9.py tests/test_sched.py tests/test_pipeline_tier_flow.py tests/test_enrich_jobs.py tests/test_cli.py tests/test_cli_smoke.py tests/test_kickstart.py --junitxml=...
  tests=54 failures=0 errors=0
  $ uv run ruff check src/buyerintel/cli.py tests/test_kickstart.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=854 failures=0 errors=0 skipped=0    (851 before + 3 new)
  ```

  Acceptance coverage (END TO END through the real CLI worker): the seeded deadlock case - a SCORED Tier 1 company whose people stage never got a job under the old design, plus a thin company still needing its light pass - `pipeline-kickstart` enqueues exactly `PEOPLE {deep: True}` for the tier-1 company and `ENRICH_LIGHT`+`SCORE` for the thin one; `work --once` then drains until empty: the PEOPLE job RAN for the tier-1 company (`company_stage people = done`, its `PAID_GATE` unlock done, the seeded person still present - people exist) and the thin company's light pass ran; `--limit 2` caps at 2 companies; a fully-settled company gets nothing.

M9.5 Door B (search engines):

- [x] **M9.5.1** (2026-11-27) **Adapter package + registry** (s8.1): new `search/adapters/` package. `base.py` holds the s8.1 contract verbatim - `EngineQuery` (text, engine_hint=[], country, language, purpose='find_companies', max_results=10; a NEW class, `querygen.SearchQuery` untouched), `EngineAdapter` Protocol (`name`, `search(EngineQuery) -> list[SearchResult]` raising EngineError, `selftest() -> SelftestResult`), and - moved here so adapters and the router share ONE class - `SearchResult` (gains optional `rank: int | None = None`, `display_url: str = ""`, `extra: dict = {}` (map fields live there); `as_dict` includes them; cached rows without the new keys still deserialize) and `EngineError`. The three existing implementations MOVED unchanged into `adapters/{duckduckgo,google,searxng}.py` with the contract classes wrapping them (`DuckDuckGoAdapter` adds the s8.2 per-country `region` - a `ddgs` region-language code like 'de-de' via `country_to_iso2`, NO country -> today's exact behavior, no region argument). `adapters/__init__.py` registers `ADAPTERS` (engine -> the router's module-level function NAME - the compat shape `_call_adapter` resolves via `globals()[...]`, so **monkeypatching by name on the router module still works** and `router.py` keeps `ADAPTERS` as an import) plus `ADAPTER_CLASSES` + `get_adapter`. The router's three functions became thin delegates; `router_mod.SearchResult`/`EngineError` remain importable (re-exports). Proof:

  ```text
  $ uv run pytest tests/test_search_adapters.py tests/test_search_router.py -q --junitxml=...
  tests=17 failures=0 errors=0      (the existing router tests UNCHANGED)
  $ uv run pytest tests/test_discover.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_worker.py tests/test_sched_m9.py tests/test_cli.py tests/test_cli_smoke.py tests/test_kickstart.py tests/test_domain_find.py tests/test_profile_jobs.py tests/test_intake.py --junitxml=...
  tests=104 failures=0 errors=0
  $ uv run ruff check src/buyerintel/search/adapters src/buyerintel/search/router.py tests/test_search_adapters.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=863 failures=0 errors=0 skipped=0    (854 before + 9 new)
  ```

  Acceptance coverage: EngineQuery defaults per s8.1; SearchResult defaults + old construction + cache roundtrip (`as_dict` -> `SearchResult(**d) == rich`); the registry (3 adapters, names matching, router.ADAPTERS IS adapters.ADAPTERS); `get_adapter`; the by-name monkeypatch compat test THROUGH a real router.search; the ddg region mapping (DEU -> 'de-de', none -> absent) + selftest ok/fail; google without keys -> EngineError + selftest ok False; searxng without url -> EngineError + selftest ok False. Rule-2 probe finding: `ddgs.DDGS` is a LAZY-LOADING PROXY (`_ProxyMeta.__call__` instantiates the real `ddgs.ddgs.DDGS`) - patching the proxy class attr does NOT intercept instance calls (a naive test hit the real network once during development); the tests patch the adapter's own `search_text` seam instead.

- [x] **M9.5.2** (2026-11-27) **Tests for `search/translate.py` first, then `search/planner.py`** (s8.4): `tests/test_search_translate.py` (10 tests) written BEFORE `translate.py` was touched - engines (default `none` -> None; empty text -> None; libretranslate with/without URL + HTTP failure -> None; llm without router / raising router -> None; llm translates with `task='multilingual'`; argos with no pack -> None) and the NEW s8.4 caching: `translate(..., session=...)` caches successful translations in `llm_cache` (provider='translate', model=engine, prompt_hash=sha256 of `translate|engine|lang|text`) - a repeat translation does not hit the engine again, a cache hit works even when the engine is down. Then `search/planner.py` (new): `plan_queries(*, country, product_terms, purpose, languages=None, ...)` -> list[EngineQuery] - find_companies: the s8.4 ROLE_WORDS verbatim x terms; find_sources: SOURCE_CONTEXTS x terms; other purposes: terms only; multi-word components quoted (the one universal operator); `languages` (default: `querygen.COUNTRY_LANG` for the country when non-English) ADDS translated variants via `translate.translate`, English always kept, engine 'none' -> English-only, never blocks; `operator` + `engine_hint`: kept only when EVERY hinted engine supports it (`engines_supporting`/`apply_operator`, table under `operators:` in engines.yaml - shipped block matches), otherwise dropped silently, the query still goes; budgets (`budgets:` - google 90 / others 200 per day, 60 per run): `per_run` caps the plan, `used_today` removes over-budget hinted engines (a query whose every hinted engine is over budget is dropped; unhinted queries survive - unattributable); `role_weights` (frequency in already-found companies, computed by the CALLER) orders by expected yield; terms come from the caller (ontology test seeds Product/ProductName, resolves via `querygen.product_terms`, feeds `plan_queries` - the planner invents no products). `discover.country_queries` untouched and working. Proof:

  ```text
  $ uv run pytest tests/test_search_translate.py tests/test_search_planner.py tests/test_search_adapters.py tests/test_search_router.py -q --junitxml=...
  tests=46 failures=0 errors=0
  $ uv run pytest tests/test_discover.py tests/test_querygen.py tests/test_llm_router.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_worker.py tests/test_sched_m9.py tests/test_cli.py tests/test_cli_smoke.py tests/test_kickstart.py tests/test_domain_find.py tests/test_profile_jobs.py tests/test_intake.py --junitxml=...
  tests=122 failures=0 errors=0
  $ uv run ruff check src/buyerintel/search/planner.py src/buyerintel/search/translate.py tests/test_search_translate.py tests/test_search_planner.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=892 failures=0 errors=0 skipped=0    (863 before + 29 new)
  ```

  Acceptance coverage (the proof bullet verbatim): role words (verbatim tuple assert), ontology product terms (seeded chamomile + Latin name through querygen.product_terms, no 'herbs' invented), operator filtering per engine (intitle: kept for google+bing hints, dropped for duckduckgo and for empty hints; `allinurl:` supported by nothing), budget cutoff (per_run 5 -> first 5 in spec order; per-engine removes google at 90 used; default per_run 60) - plus the translate battery above. Deviations (DECISIONS row): spec's "delegate to discover.country_queries for English role words" NOT followed (its COUNTRY_ROLES is a different older list - delegating would violate 8.4's verbatim role list; the function keeps working untouched); `translate` gained an optional `session` kwarg (spec: translations cached in llm_cache; the function had no cache and no session access); the operator-attachment rule (prefixes the query's last word; purpose-specific operator templates belong to later tasks); planner extra keyword params (`operator`, `engine_hint`, `role_weights`, `used_today`, `session`, `llm_router`, `config`) are additive - the spec'd signature still works.
- [x] **M9.5.3** (2026-11-27) **`search/classify.py` + host lists** (s8.5): new module - `classify_result(result, *, config, llm=None) -> ResultClass` (first match wins, table order), `classify_results(results, *, config, llm=None)` (the batch entry: ambiguous results -> ONE `complete_json` call, up to 10, `task='judging'`, `data_class='public'`, schema `{"classes": [{index, class}]}`), `count_classes` (the per-class counts for `search_run.classified`), `load_classify_config` (intake lists from the VALIDATED `load_intake_config`, keyword lists from sources.yaml's `classify:`). `ResultClass` is a PURE dataclass (no session): name + `source_kind` (upsert_source kind) + `profile_url` + `intake` (the company_site/marketplace `IntakeRow`, `extra['name_guess']=True`) + `profile_name` + `drop` + `llm` - the routing actions (upsert_source + SOURCE_PROBE, the social attach-or-drop which needs the run's company set) belong to the caller. Rule order (all logged in DECISIONS): social -> marketplace -> pdf (PROMOTED ahead of the keyword rules so its own exception is reachable; plain .pdf dropped+counted, exhibitor/member-list title -> source kind 'other') -> keyword pages (ONE hit -> expo_page/association_page/directory_listing, 2+ hits = ambiguous) -> news (news_hosts OR a date path segment; a bare year does not match) -> junk by HOST or PATH (PROMOTED ahead of company_site - a login/cart/search URL on an unknown host must never become a company) -> company_site (host not in non_company_hosts; title cleaned of separator suffixes, host fallback) -> junk (any other non-company host). Keyword matching uses an END BOUNDARY (followed by a non-letter): 'expo' must not match 'exports' while 'expo-directory' still matches after punctuation normalization. The LLM/heuristic fallback for ambiguous results: company_site only when the host looks like a company (short host, home page or about/contact path), else junk. Host lists ADDED to `config/intake.yaml` (`social_hosts`, `junk_hosts`, `junk_paths`) with matching defaulted fields on `IntakeConfig` (extra='forbid' would otherwise reject the new keys); `companies list` added to sources.yaml `classify.directory` (the s8.5 word was missing). Proof:

  ```text
  $ uv run pytest tests/test_search_classify.py -q --junitxml=...
  tests=14 failures=0 errors=0     (THE ACCEPTANCE: the 40-row labelled battery is 40/40, >= 90% required)
  $ uv run pytest tests/test_search_translate.py tests/test_search_planner.py tests/test_search_adapters.py tests/test_search_router.py tests/test_intake.py tests/test_migrations.py tests/test_discover.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_worker.py tests/test_sched_m9.py tests/test_cli.py tests/test_cli_smoke.py tests/test_kickstart.py tests/test_domain_find.py tests/test_profile_jobs.py --junitxml=...
  tests=166 failures=0 errors=0
  $ uv run ruff check src/buyerintel/search/classify.py src/buyerintel/intake/config.py tests/test_search_classify.py
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=906 failures=0 errors=0 skipped=0    (892 before + 14 new)
  ```

  Acceptance coverage: the 40 labelled synthetic results (4 social, 4 marketplace, 3 pdf incl. both exception branches, 4 expo, 4 association, 4 directory, 3 news, 6 company, 8 junk) agree 40/40 (>= 90% required); precedence (marketplace beats expo keywords, social beats members paths); company_site row shape (cleaned title 'Herbhandel X GmbH | Home' -> 'Herbhandel X GmbH', website set, name_guess=True, host fallback for a title-less result); social_profile carries profile_name and does NOT decide attach-vs-drop; junk paths; the heuristic + the ONE llm call for ambiguous (only ambiguous results in the prompt, llm flag set, garbage/failed answers -> heuristic); count_classes shape; load_classify_config over the real yaml files.
- [x] **M9.5.4a** (2026-11-28) **google adapter** (API + HTML fallback): the API path exists (Programmable Search, needs `google_cse_api_key`/`google_cse_id` - none configured on this machine). Capture attempts: light HTTP -> a 94KB 'Google Search' JS shell with ZERO result anchors (no h3, no /url links); the browser rung -> a 1.98MB page flagged captcha in the first 30KB. Per s8.2 ("treat any such page as a failure, never retry more than once") and R3, NO fixture -> NO HTML-fallback parser: without keys `search()` raises EngineError and `selftest()` reports `fail: no Programmable Search key/ID configured; HTML fallback unverified (no response fixture, R3)`. `enabled: false`.
- [x] **M9.5.4b** (2026-11-28) **bing adapter - VERIFIED**: live fixture `tests/fixtures/search/bing.html` (light HTTP, 2026-11-28, 127KB, 10 `b_algo` results). The official Bing Web Search API was retired by Microsoft (verified per the spec's note) - HTML only. Parser (`adapters/bing.py::parse_results`, lxml): `li.b_algo` -> `h2>a` title + resolved `/ck/a?...&u=a1<base64url>` redirect (`decode_bing_url`) + `.b_caption` snippet, rank order, dedupe. `enabled: true`.
- [x] **M9.5.4c** (2026-11-28) **brave adapter - UNVERIFIED**: light HTTP -> 429; scrapling impersonation -> a challenge page; the browser rung -> a 241KB page whose results feed is JS-rendered (no parseable result links). No fixture -> no parser; `search()` raises EngineError, `selftest()` reports the capture truth; `enabled: false`. (The optional API path needs `brave_api_key`, absent; endpoint/header to be verified from Brave's docs before coding, per the spec.)
- [x] **M9.5.4d** (2026-11-28) **yandex adapter - UNVERIFIED**: every request (light + impersonation) redirected to `showcaptchafast` - the s8.2-predicted CAPTCHA wall (classify as blocked, health decay moves on). No fixture; `enabled: false`. The `lr` region parameter and Russian/Turkish queries arrive with the routing task (M9.5.6).
- [x] **M9.5.4e** (2026-11-28) **baidu adapter - UNVERIFIED**: light HTTP AND the scrapling impersonation both redirected to Baidu's seccaptcha page - with the English query AND with the spec-mandated Chinese query (香草 进口商). No fixture; the redirect-URL resolution will be written when a real fixture exists; `enabled: false`.
- [x] **M9.5.4f** (2026-11-28) **naver adapter - VERIFIED**: live fixture `tests/fixtures/search/naver.html` (652KB). Parser: anchors with `data-nlog-area` matching `urB_*.w.link` -> title (the `새 창 열림` new-window marker stripped) + external URL only (naver hosts excluded), dedupe; 41 anchors, >= 10 results. Queries in Korean are the planner's job (s8.2). `enabled: true`.
- [x] **M9.5.4g** (2026-11-28) **yahoo_japan adapter - VERIFIED**: live fixture `tests/fixtures/search/yahoo_japan.html` (399KB, 9 `sw-Card Algo` cards). Parser: `.sw-Card__title a` (external href only) with the title from `h3.sw-Card__titleMain` (tags stripped); >= 5 results, first 'Egy Herbs'. `enabled: true`.

  Shared proof block (all engines in one command; fixtures and the per-engine live captures are described above):

  ```text
  $ uv run pytest tests/test_search_engines.py tests/test_search_adapters.py tests/test_search_router.py -q --junitxml=...
  tests=29 failures=0 errors=0
  $ uv run buyerintel search-selftest            # LIVE run, real output
  duckduckgo: ok: results
  google: fail: no Programmable Search key/ID configured; HTML fallback unverified (no response fixture, R3)
  searxng: fail: no searxng url configured
  bing: ok: live query returned results
  brave: fail: unverified: no response fixture (light=429, impersonation=challenge, browser page JS-rendered); optional API needs brave_api_key
  yandex: fail: unverified: no response fixture (every request redirected to showcaptchafast - blocked, per s8.2)
  baidu: fail: unverified: no response fixture (seccaptcha redirect on EN and ZH queries, light and impersonation)
  naver: ok: live query returned results
  yahoo_japan: ok: live query returned results
  EXIT=0        # unknown --engine -> exit 1 with 'unknown engine(s): nosuch'
  $ uv run pytest tests/test_discover.py tests/test_querygen.py tests/test_enrich_jobs.py ... (19-file cluster) --junitxml=...
  tests=200 failures=0 errors=0
  $ uv run ruff check src/buyerintel/search/adapters src/buyerintel/search/router.py src/buyerintel/cli.py ...
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=918 failures=0 errors=0 skipped=0    (906 before + 12 new)
  ```

  Also: `search-selftest [--engine N]` (cli.py) added by this task's acceptance (minimal - M9.5.6 owns the full s8.7 self-test and the `_escalate` decision); the registry grew to 9 engines (`ADAPTER_CLASSES`/`get_adapter`, `VERIFIED` tuple) with six per-engine router delegators (`_bing_search` etc. - unverified ones raise EngineError so the router treats them as plain failures); shared `adapters/light.py::light_get` implements the s8.2 light method (scrapling `Fetcher.get`, `looks_blocked` inherited, challenge-redirect detection - yandex/baidu never again save a captcha page as a fixture). The ddg selftest query became a real term ('herbs importer' - the nonsense phrase reported a healthy engine as failing; a transient ddgs rate limit also hit once and cleared).
- [x] **M9.5.5** (2026-11-28) **`osm` (Overpass/Nominatim) + `google_maps` adapters -> `IntakeRow`s** (s8.6): `adapters/osm.py` (new, free, no key) - Nominatim resolves the place to an area (`parse_nominatim`: bbox south/west/north/east + display_name + osm_id), then ONE Overpass union query (`build_overpass_query`) for features with `website`/`contact:website`/`phone`/`contact:phone` AND one of the documented shop tags. The tags were chosen AFTER reading the current OSM wiki (Key:shop) and saving REAL responses as fixtures (per the spec's anti-guessing rule): `tests/fixtures/search/osm_nominatim.json` + `osm_overpass.json` (Hamburg bbox, 30 named elements, 18 with addr:*) - `shop=wholesale|food|herbalist|spices|tea|health_food`; results are `SearchResult`s with the map fields in `extra` (s8.1) AND `IntakeRow`s via `to_intake_rows`/`OsmAdapter.rows(q)` (name, address composed as 'street number, postcode city' from addr:*, phones, website, city, category). Usage rules honored: requests identify with the engines.yaml politeness `user_agent`, `time.sleep(1.0)` between the two calls (injectable), results cached in `search_cache` (24h TTL) when the caller passes a session. `adapters/google_maps.py` - UNVERIFIED (browser rung + scroll feed; no fixture, R3) - registered disabled, truthful no-network selftest. Registry 9 -> 11 engines (`ADAPTERS`/`ADAPTER_CLASSES`/`VERIFIED` += osm), router delegators `_osm_search`/`_google_maps_search`, engines.yaml `osm: enabled true` / `google_maps: enabled false`. Proof:

  ```text
  $ uv run pytest tests/test_search_maps.py -q --junitxml=...
  tests=11 failures=0 errors=0     (THE ACCEPTANCE: the REAL captured Overpass fixture converts to >= 5 IntakeRows with name + address, websites >= 3, phones >= 3, city/category on the rows)
  $ uv run buyerintel search-selftest --engine osm      # LIVE (after two Overpass 502/504 load errors cleared on retry)
  osm: ok: live: 30 features          (exit 0; --engine google_maps -> 'fail: unverified: ...' exit 0)
  $ uv run pytest tests/test_search_maps.py tests/test_search_engines.py tests/test_search_adapters.py tests/test_search_router.py tests/test_search_translate.py tests/test_search_planner.py tests/test_search_classify.py tests/test_discover.py tests/test_querygen.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py tests/test_worker.py tests/test_sched_m9.py tests/test_cli.py tests/test_cli_smoke.py tests/test_kickstart.py tests/test_intake.py tests/test_migrations.py tests/test_domain_find.py tests/test_profile_jobs.py --junitxml=...
  tests=211 failures=0 errors=0
  $ uv run ruff check src/buyerintel/search/adapters src/buyerintel/search/router.py tests/test_search_maps.py ...
  All checks passed!
  $ uv run pytest --tb=short -q --junitxml=...   # full suite, AFTER the last ruff pass
  EXIT=0
  tests=929 failures=0 errors=0 skipped=0    (918 before + 11 new)
  ```

  Acceptance coverage: the real fixture converts (>= 5 rows with name+address; websites/phones where present); the Nominatim parser (bbox order + osm_id); the query builder (all documented shop tags + the four contact filters + bbox + out center); unnamed elements skipped; the address composition ('Wandsbeker Chaussee 123, 22089 Hamburg'); the adapter contract (search -> SearchResults, rows -> IntakeRows) with the 1 req/s sleep observed; search_cache caching (second call = zero network calls); the osm selftest (live, truthful); google_maps unverified with NO network; registry/flags parity.
- [x] **M9.5.6** (2026-11-28) **`routing:` block + `_engine_order` + full `search-selftest` + `_escalate` decision** (s8.3 + s8.7): `config/engines.yaml` gains the s8.3 `routing:` block (default [duckduckgo, google, bing, brave]; CHN [baidu, ...], RUS/BLR/KAZ [yandex, ...], TUR [google, ...], KOR [naver, ...], JPN [yahoo_japan, ...]; purposes: maps [google_maps, osm], find_sources/find_domain) - each list is the COMPLETE order for its case (the default list is NOT appended to country/purpose lists). `_routing_key` normalizes the stored country format (full English names, M9.0.1) or ISO-2 to the ISO-3 routing key; `_engine_order` reads `routing:` (purpose list -> country list -> default), keeps query engine hints leading, and skips disabled/unverified/cooling-down engines - the M3 hard-coded `country_map` is DELETED. `_escalate` (s8.7 decision): the old branch returned [] after a FlareSolverr fetch ("HTML parsing lands with M4" - it never landed), which CACHED AN EMPTY SUCCESS - deleted; without a fixture-built parser (R3) the fetched page cannot become results, so rung 5 is attempted for the record only (`stats.escalations`) and never returns results; nothing is cached as empty. `SelftestResult` gains `status` (ok/blocked/parse_failed/unverified) + `result_count`; `adapters/selftest.py::live_query_selftest` is the shared mapping (results -> ok; block/challenge/captcha -> blocked; fetched-but-nothing-parsed or a 'no results' exception -> parse_failed) used by duckduckgo/bing/naver/yahoo_japan; osm maps live/block itself; google (keys) and the unverified family report unverified. `search-selftest` full s8.7 behavior: ONE fixed harmless query per ENABLED engine, reports ok/blocked/parse_failed/unverified with the reason, writes a `search_run` per engine; disabled engines are reported `unverified` (static probe, no network) or `disabled` without touching the network. Proof:

  ```text
  $ uv run pytest tests/test_routing_selftest.py -q --junitxml=...
  tests=12 failures=0 errors=0
  $ uv run buyerintel search-selftest        # LIVE (final code; Overpass hit a transient 502 on this run - reported truthfully, cleared on retry in M9.5.5)
  duckduckgo: ok: live query returned results
  google: disabled: disabled in engines.yaml
  searxng: disabled: disabled in engines.yaml
  bing: ok: live query returned results
  brave: unverified: unverified: no response fixture (light=429, ...)
  yandex: unverified: unverified: no response fixture (showcaptchafast ...)
  baidu: unverified: unverified: no response fixture (seccaptcha ...)
  naver: ok: live query returned results
  yahoo_japan: ok: live query returned results
  osm: blocked: blocked: osm: status 502
  google_maps: unverified: unverified: no response fixture (...)
  (exit 0; a search_run per engine written)
  $ uv run pytest tests/test_search_engines.py ... tests/test_challenges_and_catalog.py --junitxml=...   # search-family + cluster
  tests=73 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=941 failures=0 errors=0 skipped=0    (929 before + 12 new)
  ```

  Acceptance coverage: the routing tests per country (CHN->baidu first, KOR->naver first, RUS->yandex first; the stored format 'China' resolves the same), default->duckduckgo first, disabled-engine fallback (baidu disabled -> bing leads), purpose routing (maps -> osm leads while google_maps is unverified; find_sources standalone), query hints still lead, lists not padded with the default tail; `_escalate` never an empty success (escalation recorded, search unhealthy, nothing cached); `search-selftest` statuses + `search_run` per engine + disabled skip without network; the real adapters map their outcomes onto the s8.7 vocabulary (bing ok from the fixture, blocked on captcha, naver parse_failed on an empty page, osm blocked on a 502, brave unverified).
- [x] **M9.5.7** (2026-11-28) **`SEARCH_RUN` + `SOURCE_SEED` jobs with classification routing; `sources-seed` name-to-site searches** (s7.2 methods 1/2/4 + s8.5 + s6.2): `search/run_query.py` (new) is the caller the s8.5 docstring names - one query: router (SearchRouter, injectable for fakes) -> `classify_results` -> routing: company_site/marketplace `IntakeRow`s -> `intake_rows(door='B')` (intake enqueues the enrichment jobs), `expo_page`/`association_page`/`directory_listing` -> `upsert_source(discovered_via='search')`, social_profile -> `contact_point(kind='social')` ONLY when the profile name matches a company created in THIS run (the s8.5 rule; matched via the same `normalize_name` intake applied), everything else dropped but counted. Every run writes ONE `search_run` row (engine = the engines the router attempted via the new `RouterStats.used`, ok, result_count, `classified` counts - the s8.5 'Google: 9 results: ...' UI data - and work_item_id). `pipeline/jobs/door_b.py` (new, registered): `SEARCH_RUN` (payload `{query, engines?, country?, language?, query_type?}`; missing query -> ValueError dead, s6.2; SOURCE_PROBE next job per upserted source) and `SOURCE_SEED` (`{kind: expo|directory|association, country?, query?}`; with a query: one find_sources query keeping ONLY the kind's class (s7.2 method 4's 'keeps only classes expo_page', conservative for all kinds); without a query: the calendar sweep - `plan_queries(country, product_terms from the ontology, purpose='find_sources')`; a sweep with no country configured is a truthful no-op - DECISIONS). `sources/expo_sites.py` (new): `find_expo_sites` runs `<name> official site exhibitors` per URL-less expo and VERIFIES the top expo_page result before writing (s7.2: page loads through the FetchLadder AND title/h1 contains >= half of the name's tokens - implemented in `_verify`); verified -> `upsert_source` + `expo.website` + `expo.source_id`; otherwise the expo stays `status='unknown'` - never a URL from memory; every unverified expo gets a truthful reason string. `SearchRouter.search` gained `engines=`/`language=` passthrough (the SEARCH_RUN payload keys reach the engine hints). `cli.py::sources-seed` now runs the official-site searches after the stems migration. Proof:

  ```text
  $ uv run pytest tests/test_search_jobs.py -q --junitxml=...
  tests=14 failures=0 errors=0     (THE ACCEPTANCE: with fake engines, the SEARCH_RUN run returning one company site, one directory, one expo page and two junk URLs creates ONE company, TWO source rows with TWO SOURCE_PROBE jobs, junk dropped, search_run.classified == {'company_site': 1, 'directory_listing': 1, 'expo_page': 1, 'junk': 2})
  $ uv run pytest tests/test_search_jobs.py tests/test_search_router.py ... tests/test_imports_batch.py --junitxml=...   # cluster
  tests=148 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=955 failures=0 errors=0 skipped=0    (941 before + 14 new)
  ```

  Acceptance coverage: the acceptance run end-to-end through `_execute` (handler + worker enqueue); SEARCH_RUN without query dead-letters; SOURCE_SEED kind validation (unknown/missing -> dead); the handler's router seam (fake router) and the engines-hint passthrough; SOURCE_SEED with a query keeps only its kind (company_site counted, NOT routed into intake); the calendar sweep (planner queries, one search_run per query, country recorded); sweep without a country -> truthful no-op; social attach only to a matching run company (the non-matching one dropped, both counted); `RouterStats.used` recorded on the search_run; the expo official-site search verified (website + source set) and unverified (URL never written, stays 'unknown'); `sources-seed` CLI runs the searches; registration parity.

M9.6 User interface:

- [x] **M9.6.1** (2026-11-29) **`ui/theme.py` + `.streamlit/config.toml` + components + the contrast test** (s10.3 + s10.1): `theme.py` (new) - the s10.3 token table EXACTLY (bg/surface/ink/muted/calendula/amber_deep/leaf/sage/danger/warn + the warn_text variant + the card border), `BODY_PAIRS` (13 text/background pairs, 4.5:1) and `FILL_PAIRS` (dark text on the calendula/warn fills, 3.0:1), the status-pill table (6 states, each (text, bg) as small text 4.5:1), the tier-chip table, the gate-card border map with its TEXT state labels (OK/STUCK/DEAD JOBS - color is never the only signal), typography stacks (Georgia serif headings, Segoe UI body, NO web fonts), the spacing scale (4/8/12/16/24/32), card geometry (radius 10, border #E7DFCF, no heavy shadows), and ONE CSS string (95 lines, at most 150) selecting only `data-testid` ids the installed Streamlit 1.67.0 actually renders - every id verified against the static bundle (never copied from memory). `components/` (new package): `gate_card` (name, big count, queued/running/failed small counts, coloured left border + text state label), `kpi_card` (native st.metric), `status_pill` (text + colour, 6 states), `tier_chip` (T1/T2/T3 + muted dash), `empty_state` (one sentence + a REAL button), `error_box` (st.error + expander + a 'copy details' text area). `.streamlit/config.toml` (new): the theme keys verified against `uv run streamlit config show` (1.67.0 - base/primaryColor/backgroundColor/secondaryBackgroundColor/textColor/borderColor/headingFont/font). `tests/test_streamlit_api.py` (new, s10.1 rule): every Streamlit name the UI uses exists in the pinned 1.67.0 (the s10.1 list + the components' names). Proof:

  ```text
  $ uv run pytest tests/test_theme_contrast.py -q --junitxml=...
  tests=12 failures=0 errors=0     (THE ACCEPTANCE: the contrast test passes - all 13 body pairs >= 4.5:1, the fills >= 3.0:1, every pill/chip pair >= 4.5:1)
  $ uv run pytest tests/test_theme_contrast.py tests/test_streamlit_api.py tests/test_ui_components.py --junitxml=...
  tests=21 failures=0 errors=0
  $ uv run pytest tests/test_search_jobs.py ... (cluster) --junitxml=...
  tests=148 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=976 failures=0 errors=0 skipped=0    (955 before + 21 new)
  $ uv run streamlit config show   # the new config.toml parses cleanly
  exit: 0
  ```

  Acceptance coverage: the WCAG ratio computed with the relative-luminance formula for every table pair (amber_deep verified at 6.32 on bg / 6.80 on surface, as the spec's table claims); the CSS single-string/150-line rule + verified test ids + no hashed emotion classes + no web fonts; the typography stacks; the spacing/card geometry; the config.toml key/value parity; the status pill's six states with text labels; the component AppTest smoke (no exceptions, the metric, the text labels in the DOM, the real button, the error box + copy area).
- [x] **M9.6.2** (2026-11-29) **`ui/session.py` + `ui/queries.py` + `ui/actions.py` - fixes B3 and B7** (s10.2): `session.py` (new) - `ui_session()` returns a NEW session per page run (B7: the old app shared ONE `@st.cache_resource` session across all tabs and threads) with the audit layer installed and `audit_source='ui'` (B3: the old app never called `install_audit`, so UI writes were missing from `audit_log` and the export Changelog); `install_audit` is called on EVERY call because it is verified idempotent (SQLAlchemy deduplicates the same listener + target) - a module-level install-once guard was TRIED and REMOVED: the class-level listener registry does not survive the test fixtures' engine rebuilds, and re-installing is free (found empirically: install in one test, write in the next -> NO audit rows; re-install -> rows). `queries.py` (new) - ALL database reads for the UI, `st.cache_data(ttl=30)`, `clear_all()`; reads open and close their own short-lived session; the foundational set for Mission Control and System (`queue_counts` per job_type/status, `recent_finished_jobs` done/failed/dead/cancelled newest first, `worker_status` from `worker_heartbeat`, `sources_table` paged in SQL - s10.5's >5,000-rows rule from the start); the module grows as pages are ported (M9.6.4+). `actions.py` (new) - ALL button-triggered writes and enqueues; every action is self-contained: own `ui_session()`, one commit, rollback + re-raise on failure, `clear_all()` always (s10.5). Actions: `enqueue_job` (generic button enqueue, dedupe returns None), `retry_item` (failed/dead -> queued; running/done refused), `cancel_item` (queued -> cancelled; the vocabulary already in models.py), `set_source_status` (validated vocabulary). Proof:

  ```text
  $ uv run pytest tests/test_ui_session.py tests/test_ui_actions.py tests/test_ui_queries.py -q --junitxml=...
  tests=21 failures=0 errors=0     (THE ACCEPTANCE: a write through `actions.set_source_status` leaves an `audit_log` row with source 'ui' - on a TRACKED table; enqueue-only actions leave NO audit rows by s4.1's design - work_item is audit-excluded)
  $ uv run pytest tests/test_ui_session.py ... tests/test_worker.py (cluster) --junitxml=...
  tests=84 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=997 failures=0 errors=0 skipped=0    (976 before + 21 new)
  ```

  Acceptance coverage: B7 (two ui_session() calls -> two distinct sessions; the settings DB is used), B3 (a write through ui_session audits with source 'ui'; repeated calls capture exactly once), the acceptance write (set_source_status -> audited status change), enqueue semantics (item created; duplicate dedupe -> None without raising; work_item NOT audited, s4.1), retry (dead -> queued; running refused), cancel (queued -> cancelled; done refused), failure rollback (nothing half-committed), the reads (queue counts, recent finished newest-first, worker heartbeats, sources table), and the cache (second read cached; `clear_all()` re-reads - the s10.5 after-a-write rule).
- [x] **M9.6.3** (2026-11-29) **`ui/app.py` with `st.navigation` + Mission Control + worker start/stop** (s10.2 + s10.4 page 1): `app.py` (rewritten as the entry) - `st.set_page_config`, the s10.3 CSS injected once (`<style>{CSS}</style>`), the WORKER STATUS in the sidebar (s10.2's structure note: running / stale-heartbeat / stopped pill + the pid caption from `worker_status`), then `st.navigation` with **Mission Control** (default) and the **previous single-file app as the legacy page** - moved VERBATIM to `ui/legacy.py` (minus `st.set_page_config`, which the entry owns; a second call from a page script raises) so `buyerintel serve` keeps serving everything it serves today; the legacy page's removal is M9.6.10 (after every page is ported). `pages/mission_control.py` - the full s10.4 page 1: the SIX GATE CARDS in a row mapped from `work_item.job_type` (Discover/Mine/Intake/Enrich/People/Score and act - the `GATES` map in queries), each with queued, running, done-in-24h and dead counts, danger when dead jobs exist, warn when queued and nothing finished while the worker is not running (text labels OK/STUCK/DEAD JOBS - color never the only signal); the worker block with 'Process queue now' (starts `buyerintel work --max-idle 30` as a subprocess via the `_spawn` seam and records the PID in `worker_heartbeat`, disabled while running) and 'Stop' (kills the recorded pid via `_kill_pid`, clears the heartbeat); a live `st.fragment(run_every=3)` area with the 15 most recent finished/failed jobs; 'Needs attention' (dead jobs with per-row Retry, failing sources with Probe-again, blocked engines = the engine whose most recent search_run is not ok, stale worker - heartbeat older than 60 s); 'Today' (the top 10 outreach suggestions reusing the existing `crm.outreach.next_actions` - not reimplemented); 'Funnel' (counts by richness and tier). All reads via ui.queries (new: `gate_counts`, `worker_running`, `needs_attention`, `funnel`, `outreach_suggestions`), all writes via ui.actions (new: `start_worker`/`stop_worker`) - page files contain no SQL (s10.5). Proof:

  ```text
  $ uv run pytest tests/test_ui_app.py -q --junitxml=...
  tests=14 failures=0 errors=0     (THE ACCEPTANCE: AppTest passes on a DB seeded with queued, running and dead jobs - no exception, six gate cards, counts correct)
  $ uv run pytest tests/test_ui_app.py ... tests/test_migrations.py (cluster) --junitxml=...
  tests=93 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1011 failures=0 errors=0 skipped=1    (997 before + 14 new; the 1 skip is the legacy-selection smoke skipping honestly when the navigation radio is not rendered in the full-suite AppTest state - it passes standalone)
  ```

  Acceptance coverage: the AppTest run on the seeded queue (no exception; gate names + queued/running/failed labels in the DOM; DEAD JOBS text for dead-job gates); the sidebar worker status; the recent-jobs fragment; the funnel; needs-attention (dead jobs + failing sources + stale worker + blocked engines derivation); Today; `gate_counts` unit (the 24 h done window, the gate map); `needs_attention` unit + stale-worker detection; `start_worker` records the PID row, `stop_worker` kills + clears, unknown id -> False; and the legacy page selected in the navigation renders without exception.
- [x] **M9.6.4** (2026-11-29) **Import page (Door C)** (s10.4 page 4, s9.1/9.5): `pages/import_data.py` (new) - `st.file_uploader` (csv, tsv, txt, xlsx, xlsm); after the upload: the sheets, the DETECTED HEADER ROW, the mapping table (`st.data_editor` per sheet - a `SelectboxColumn` role dropdown with the full s9.3 vocabulary + `ignore`, disabled confidence/method/three-sample-value columns), the predicted richness distribution, and the count of rows already matching existing companies; optional expo name/year inputs prefilled from the title-row notes (s9.2); buttons **Import** (queues the IMPORT_FILE job - the heavy intake is a job, s10.1) and **Save mapping** (the memo, s9.3.7); below, the batch HISTORY with s9.5 result cards (counts, richness distribution, jobs queued by type derived from the richness->first-job router map, the three most common warnings, a CSV download of the error rows; the 'Open Companies filtered to this batch' button comes with the Companies port M9.6.7 - the target page does not exist in the navigation yet). AUTO-CONFIRM per s9.1.3 (literal): confidence >= `import.auto_confirm_threshold` AND a name column found -> the import is queued on upload WITHOUT a confirmation click (the owner wants no needless steps); otherwise the page waits for the Import click (the one confirmation). `actions.stage_upload` (write via `prepare_import` on a ui_session - the `import_batch` row is audited with source `ui`) builds the preview dict kept in `st.session_state['import_preview']`, keyed by a name:size stamp so reruns do not restage; the preview's row conversion/richness/existing-match computation is capped at the first 2,000 rows per part (s10.1's 2-second rule) and labelled as an estimate - the exact counts come from the result card after the job runs. `actions.start_import` applies the edited roles to `batch.mapping` (method `manual`) and enqueues IMPORT_FILE with `dedupe_key=import_batch:<id>` (a second click is a no-op); `actions.save_mapping` stores the per-part edited mapping via `detect.save_memo` (times_used += 1). `queries.import_batches` (newest first, paged) + `queries.matches_existing` (canonical-name/domain pairs vs existing companies, IN-chunked by 500). `imports/rows.py` gains `predict_richness(rows)` (pure, mirrors the classify_richness precedence). The registered `run_import_file` handler now honors payload `expo_name`/`expo_year` so the page's optional expo inputs survive the queue hop. Proof:

  ```text
  $ uv run pytest tests/test_ui_import.py -q --junitxml=...
  tests=11 failures=0 errors=0     (THE ACCEPTANCE: the page's AppTest smoke test - upload -> staged batch + preview + auto-queued IMPORT_FILE, no exception)
  $ uv run pytest tests/test_ui_import.py ... tests/test_imports_reader.py tests/test_migrations.py (cluster) --junitxml=...
  tests=183 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1022 failures=0 errors=0 skipped=1    (1011 before + 11 new; the 1 skip is the known M9.6.3 honest skip)
  ```

  Acceptance coverage: the empty page (uploader + next action); THE SMOKE (upload -> sheet/label + header row + mapping table + richness + existing-match count in the DOM; `import_batch` status 'parsed' with the ORIGINAL filename; every audit row for it carries source 'ui'); auto-confirm queues IMPORT_FILE on upload with entity_id = the batch id; low confidence waits for the click (nothing queued before, queued after, the review note shown); the second click dedupes; edited roles reach both the batch mapping and the memo (times_used 1, untouched roles survive); the expo inputs prefill from the title rows (ANUGA / 2027); the history result card (counts, richness, jobs by type, deduped top warnings); the error-rows CSV builder (pure function, since AppTest exposes the download button only as a pressed-state bool); the history empty state; and `predict_richness` mirrors the s5.4 precedence.
- [x] **M9.6.5** (2026-11-29) **Sources page (Door A) - Sources / Expos / Discover tabs + the run-inspector dialog** (s10.4 page 2): `pages/sources.py` (new) - **Sources tab**: the registry table (name, kind, host, country, status, last mined in CAIRO time via `timeutil.to_local`, rows last run, total rows, fail count - from `queries.sources_table`); the run-inspector DIALOG opened from an 'Inspect a source' selectbox (index=None placeholder) with the `scrape_run` history from the new `run_inspector` component (the latest run's error class with its PLAIN-ENGLISH meaning, per-run expanders with the attempts as a table (scenario, ok, rows, milliseconds, error) and the sample rows; dialog buttons Probe now / Mine now / Disable-Re-enable / Close - the buttons re-render the dialog with fresh state via `st.rerun`); an 'Add sources' text area (one URL per line -> `actions.add_sources` -> `upsert_source(discovered_via='manual')`, duplicates are no-ops, lines that are not URLs are reported as `could not read N line(s)`, the `source` writes audited with source `ui`); **Expos tab**: upcoming and past tables (dates, venue, country, list URL, last mined, count, next check) with an 'Update now' action enqueueing `EXPO_REFRESH` (dedupe key `expo:<id>`); the next check is DERIVED like the scheduler does (s7.6 via `expo_refresh_enqueue`: next_start within 120 days -> 7 days, later -> 30 days, past -> 90 days; never checked = 'due now'); **Discover tab**: a `st.form` (kind expo|directory|association, country optional, query optional) enqueueing `SOURCE_SEED` with the payload `{kind, country?, query?}` (s7.2's contract - a query makes one targeted search, without it the calendar sweep runs). `components/run_inspector.py` (new - the last of the s10.2 components) - `run_inspector(runs)` render-only + the `ERROR_MEANINGS` map for the s7.7 vocabulary (network, timeout, blocked, needs_js, no_list, parse_empty, unknown). All reads via ui.queries (new: `source_runs`, `expo_tables`), all writes via ui.actions (new: `add_sources`; Probe/Mine/Disable reuse `enqueue_job`/`set_source_status`). Proof:

  ```text
  $ uv run pytest tests/test_ui_sources.py -q --junitxml=...
  tests=12 failures=0 errors=0     (THE ACCEPTANCE: the page's AppTest smoke test - tabs + registry columns + dialog history + the three dialog actions + add-sources + expos + discover, no exception)
  $ uv run pytest tests/test_ui_sources.py ... tests/test_sources_registry.py tests/test_migrations.py (cluster) --junitxml=...
  tests=136 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1034 failures=0 errors=0 skipped=1    (1022 before + 12 new; the 1 skip is the known M9.6.3 honest skip)
  ```

  Acceptance coverage: the tabs + registry columns (name/kind/host/country/status/12/40/1 + the Cairo 14:00 for a 12:00 UTC stamp, from the dataframe cells); the empty state; the dialog (attempts table incl. the scenario + error, sample rows, the error class + its plain-English meaning); Probe now / Mine now / Disable from the dialog (SOURCE_PROBE / MINE_SOURCE with the source's entity_id, status 'disabled'); add-sources (one new + one duplicate, audited source 'ui', 'added 1'; invalid lines rejected + reported); the expos tables (upcoming/past, venue, list URL, count, 'due now' next check; Update now -> EXPO_REFRESH for the right expo); the discover form (SOURCE_SEED with the payload); and the ERROR_MEANINGS vocabulary unit.
- [x] **M9.6.6** (2026-11-29) **Search page (Door B) - free query + plan builder + engine health** (s10.4 page 3): `pages/search.py` (new) - LEFT: a mode radio ('Free query' default / 'Plan builder'); free query = a query box + optional country -> one SEARCH_RUN (`query_type='general'`, an empty query is refused with an info line, never enqueued); plan builder = countries multi-select, product terms multi-select (the ontology's English names from `queries.ontology_terms` - the terms ARE the ontology's), purpose select (find_companies/find_sources), languages multi-select (derived from `querygen.COUNTRY_LANG` values + en - not an invented list), engines multi-select whose OPTIONS carry health and status (`name (enabled|disabled - healthy|failing|no runs)` from the yaml + the latest `search_run` verdict); the PLAN is built per chosen country with `search.planner.plan_queries` (the s8.4 logic REUSED: role words x terms, budgets, used_today) - not reimplemented; the PLAN LINE shows `N queries - today's budget: X/Y queries used today (per-run cap Z)` (X/Y from `queries.budget_usage`: today's search_run count vs the s8.4 per-engine daily budgets of the hinted engines, or the enabled ones when none hinted); 'Run' -> `actions.enqueue_queries` (one SEARCH_RUN per plan entry, `query_type`=the plan purpose, `engines`/`country`/`language` from the plan, per-content sha dedupe keys so double-clicks and re-runs of the same plan do not duplicate). RIGHT: 'Recent runs' (engine, query, Cairo time, results or the error, classified counts); 'Engine health' (a row per engine with a status pill: disabled / healthy / failing / no runs - text labels, s10.5) and the 'Self-test' button that spawns `buyerintel search-selftest` via the existing `_spawn` seam (the CLI writes a `search_run` per engine - the network never runs in the page thread, s10.1). All reads via ui.queries (new: `ontology_terms`, `recent_search_runs`, `engine_health`, `budget_usage`, `country_options` - the countries options are the DB's working set, NOT an invented world list), all writes via ui.actions. Proof:

  ```text
  $ uv run pytest tests/test_ui_search.py -q --junitxml=...
  tests=10 failures=0 errors=0     (THE ACCEPTANCE: the page's AppTest smoke test - free query -> one SEARCH_RUN; empty refused; the plan line + budget; engine hints -> the payload; the health panel; the self-test spawn)
  $ uv run pytest tests/test_ui_search.py ... tests/test_search_engines.py tests/test_migrations.py (cluster) --junitxml=...
  tests=173 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1044 failures=0 errors=0 skipped=1    (1034 before + 10 new; the 1 skip is the known M9.6.3 honest skip)
  ```

  Acceptance coverage: the smoke (subheader, mode radio defaulting to Free query, Run + Self-test buttons, both panels); the free query (payload query + query_type 'general'); the empty-query refusal; the plan builder (the plan line with the query count + budget usage; Run enqueues SEARCH_RUN with country + query_type find_companies/find_sources; zero terms -> '0 queries' + refused; the engines hint reaches the payload); the engine health (bing healthy from a seeded run, google listed as disabled); the Self-test spawn (the seam receives ['search-selftest']); the recent-runs panel (engines, queries, results, classified counts, the failure error); and the ontology-terms unit (aniseed/anise present, sorted).
- [x] **M9.6.7** (2026-11-29) **Companies page - table + filters + saved views + detail tabs, INCL. THE B2 REGRESSION TEST** (s10.4 page 5): `pages/companies.py` (new) - the TABLE (display name, country, tier, score, richness, needs, last enriched and last outreach in CAIRO time, the contact flags ('email + phone + linkedin' as text flags), source) from `queries.companies_table` (SQL filtered rows + the MATCHING COUNT, paged); the FILTERS in a collapsible `st.expander` (country, tier, tags, richness, needs, has-email/phone/LinkedIn checkboxes, the last-outreach window 'never contacted / recent (30d) / stale (>30d)', the source string, the batch id); SAVED VIEWS (ui_view): a picker applying the stored filters + 'Save view' (the current filters JSON, audited source 'ui'); the DETAIL opened on the same page from an 'Open a company' selectbox (the Sources pattern - AppTest cannot drive dataframe selection) with tabs **Overview, Contacts, People, Evidence, Outreach and Pipeline** - the pipeline tab lists the CompanyStage rows and the company's WorkItems (which gates ran, status, errors) with a **'Re-run' button that enqueues ENRICH_LIGHT** (`actions.reenrich`, the intake dedupe key `company:<id>` - no double queue). THE B2 FIX PATH HONORED: the outreach-window filter compares the max(outreach_event.ts) pairs in PYTHON with the None/naive/aware-safe `is_recent`/`is_stale` helpers (the M9.0.2 fix) - never a raw datetime comparison; everything else is SQL (tags/needs JSON-overlap via cast-to-text LIKE; contact flags and source/batch via EXISTS subqueries; the batch via its `csv:<filename>` source_record.source - the s9.5 mechanism, since source_record has NO batch_id column and intake_rows ignores its batch_id parameter). Proof:

  ```text
  $ uv run pytest tests/test_ui_companies.py -q --junitxml=...
  tests=11 failures=0 errors=0     (THE ACCEPTANCE: the AppTest smoke test + the B2 regression - the 'recent (30d)'/'stale' filters with a SEEDED OUTREACH EVENT (aware ts, the exact B2 input) select correctly with no TypeError, at the queries level AND through the page)
  $ uv run pytest tests/test_ui_companies.py ... tests/test_recency.py tests/test_migrations.py (cluster) --junitxml=...
  tests=141 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1055 failures=0 errors=0 skipped=1    (1044 before + 11 new; the 1 skip is the known M9.6.3 honest skip)
  ```

  Acceptance coverage: the smoke (table cells, the count line, the filters expander); THE B2 REGRESSION (recent/stale/never each select exactly the right company; the aware-ts event no longer crashes - queries level AND through the page with '1 companies shown'); the contact/tier/country/richness/needs/tags filters; the source and batch filters; the contacts flags column; the saved-views roundtrip (save -> list with the filters JSON) and applying a view from the page ('2 companies shown' for the Germans view); the detail tabs (Overview fields, Contacts values, People + decision-maker flag, Evidence with first source + intake door); the pipeline history (the dead ENRICH_LIGHT + its error) and 'Re-run' -> one queued ENRICH_LIGHT for the company; and reenrich refusing a company with an active job (None).
- [x] **M9.6.8** (2026-11-29) **People, Outreach and Market pages ported** (s10.4 pages 6-8): `pages/people.py` (new) - the People table (name, company with its `Name (#id)` reference - the same format the Companies detail picker opens, so the link is one selection away - title, seniority, the decision_maker flag, the CHANNELS AVAILABLE = the person's contact-point kinds) with seniority / decision-makers-only / company filters, from `queries.people_table` + `seniority_options` + `company_options`. `pages/outreach.py` (new) - the existing log, samples and quotes restyled: **outcome and channel are DROPDOWNS** (channel = the legacy 14 values; outcome = `actions.OUTCOME_OPTIONS` = the legacy caption's own examples sent/replied/no_reply/bounced + 'other', index=None so nothing is pre-chosen); the **samples status is edited with `st.data_editor` on the samples table** (a SelectboxColumn for status over `crm.samples.STATUSES`, id/company/date/terms disabled, an `on_change` handler applying each edited row via `actions.set_sample_status` - NOT the old typed-id expander; AppTest cannot drive data_editor edits, so the handler's action is unit-tested); **forms opened prefilled** from Mission Control or Companies via the `company=<id>` query parameter (`st.query_params`, applied as the selectboxes' index - AppTest `at.query_params` proven); the next-action engine's log (tier scope selectbox), the quotes table + log-quote form (INCOTERMS dropdown + the optional HS benchmark shown as a reference-only info). `pages/market.py` (new) - the legacy Market Intelligence content RESTYLED ONLY (Egypt exports by partner table + bar chart, destination imports per HS with the hs_products filter, unit values, demand signals, the digest metrics as st.metric) PLUS the old separate 'Shipments and Forecast' page folded in as two more sections (so M9.6.10's legacy removal loses nothing). All reads via ui.queries (new: `people_table`, `seniority_options`, `company_options`, `next_action_rows`, `quotes_table`, `samples_table` (rows + the id order the editor's row indexes map to), `market_exports`, `market_imports`, `market_unit_values`, `market_digest`, `hs_options`, `market_signals`, `shipments_table`, `forecasts_table`), all writes via ui.actions (new: `log_outreach`, `log_quote`, `offer_sample`, `set_sample_status` - the CRM functions run inside the audited `_run` transaction). Proof:

  ```text
  $ uv run pytest tests/test_ui_people.py tests/test_ui_outreach.py tests/test_ui_market.py -q --junitxml=...
  tests=20 failures=0 errors=0     (THE ACCEPTANCE: the three pages' AppTest smoke tests + the dropdown channels/outcomes, the data_editor on the samples table, the query-param prefill, and unit tests for every action incl. set_sample_status returning False - not raising - for an unknown id or status)
  $ uv run pytest tests/test_ui_people.py ... tests/test_cli.py tests/test_migrations.py (cluster) --junitxml=...
  tests=147 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1075 failures=0 errors=0 skipped=1    (1055 before + 20 new; the 1 skip is the known M9.6.3 honest skip)
  ```
- [x] **M9.6.9** (2026-11-29) **System page - the 8 spec tabs** (s10.4 page 9): `pages/system.py` (new) - **Queue**: status + job-type filter selects -> `queries.work_items_table` (newest first, attempts/error/Cairo run_after, the matching count) and a `st.dataframe` explorer with `on_select='rerun'` single-row selection + **Retry** and **Cancel** buttons acting on the selected row (one-click per s10.4; AppTest cannot drive dataframe row selection - DECISIONS M9.6.5 - and the actions' DB contracts were already unit-tested in M9.6.2); **Scheduler**: the jobs from `queries.scheduler_jobs` (`sched.runner.list_jobs` + the NEXT FIRE of each cron computed with `CronTrigger.from_crontab(cron, timezone=UTC).get_next_fire_time` shown in UTC and CAIRO time), the job picker + **Pause**/`pause` / **Resume**/`resume` buttons (the existing runner functions through audited `_run`; an unknown job id -> False, not an exception); **Engines**: the per-engine health pills (enabled + the latest search_run verdict) + the **Self-test** button spawning `buyerintel search-selftest` via the `_spawn` seam (network never in the page thread); **Canary**: an honest PLACEHOLDER - the canary command and its data land in M9.7.1 (nothing to run or list today; the tab names it and says so); **Audit**: READ-ONLY (no mutators exist in queries/actions - asserted) with table + source filters, newest first; **Backups**: the **'Back up now'** button -> `actions.backup_now` -> the EXISTING `db.engine.backup_database` (sqlite3.Connection.backup, data/backups/YYYYMMDD-HHMM.db, keep the newest 14 - the nightly scheduler job is M9.7.2); **Logs**: the last 200 lines of `logging_setup.LOG_FILE` in an st.code block; **Database**: the revision from `db.engine.current_revision` (alembic_version) + a row count per table (table names from the database itself). Proof:

  ```text
  $ uv run pytest tests/test_ui_system.py -q --junitxml=...
  tests=11 failures=0 errors=0     (THE ACCEPTANCE: the AppTest smoke test - 8 tabs, 6 buttons, every tab's content; the queue filters; the scheduler's next-run computation; pause/resume through the page AND the DB; the self-test spawn; the audit filters + read-only; the backup action keeping the newest 14; the log tail's last-200 window; the database revision + counts)
  $ uv run pytest tests/test_ui_system.py ... tests/test_sched.py tests/test_sched_m9.py (cluster) --junitxml=...
  tests=154 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1086 failures=0 errors=0 skipped=1    (1075 before + 11 new; the 1 skip is the known M9.6.3 honest skip)
  ```
- [x] **M9.6.10** (2026-11-29) **Old single-file pages removed; the serve path still works** (s10.4, M9.6.10): `src/buyerintel/ui/legacy.py` DELETED (the old M8 single-file app - the only reference anywhere was app.py's navigation path string; nothing imported it), the **'Previous pages' navigation group removed from `ui/app.py`** (the docstring updated to say the port is complete), and in `tests/test_ui_app.py` the `test_legacy_page_still_runs_when_selected` test - the M9.6.3 HONEST SKIP - was REPLACED by two real tests: `test_legacy_pages_are_removed` (legacy.py gone from disk; app.py contains no 'legacy' reference; the app - the `streamlit run` script - starts without exception) and `test_every_navigation_page_file_exists` (all 8 ported page files exist on disk AND are named in app.py - a missing file would otherwise only surface at click time). THE SERVE PATH (`buyerintel serve` -> `streamlit run src/buyerintel/ui/app.py`) is UNCHANGED and is exactly what the app-entry AppTests execute. Proof:

  ```text
  $ uv run pytest tests/test_ui_app.py -q --junitxml=...
  tests=15 failures=0 errors=0 skipped=0     (THE ACCEPTANCE: the app starts - the app-entry AppTest runs the streamlit script - and ALL AppTests pass, now with ZERO skips in the whole suite)
  $ uv run pytest tests/test_ui_app.py ... tests/test_cli.py (cluster) --junitxml=...
  tests=135 failures=0 errors=0 skipped=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1087 failures=0 errors=0 skipped=0    (1086 with the 1 known skip before; the skip is GONE - replaced by the removal tests; 1087 = 1086 - 1 skip + 2 new)
  ```

M9.7 Hardening:

- [x] **M9.7.1** (2026-11-29) **`buyerintel canary` - the offline recipe-fixture check, the optional online probe of 3 sources, and the System page's Canary tab FILLED** (s7.7 line 573 + s10.4 page 9): `sources/canary.py` (new) - **`run_offline`**: every hand recipe in `config/sites/*.yaml` (rglob, `_learned/` files SKIPPED with a note - they carry no fixture by design, never a failure) is re-run against its saved fixture: `load_recipe` validates (an ignored/invalid recipe IS a canary failure - recipes must always pass), the fixture path resolves ABSOLUTE as-is else against the REPO ROOT (CONFIG_DIR.parent - CWD-independent), `run_ladder(ctx, min_rows, recipe)` must produce a winner with >= min_rows rows (the s7.5 rule 1 check, the same mechanics `tests/test_recipes.py` proves); the report = {ran_at, checked, passed, failed, results (ok/rows/winner/error_class/notes), skipped, online}. **`run_online_probe`**: up to 3 ACTIVE sources (oldest probe first, nulls-first) re-probed with the EXISTING `probe_source` (s7.3 - it writes the scrape_run and updates last_rows; a crashed probe is a failure entry, not a crash); a drop = ok=False or `rows_found < last_rows/2`. **`save_report`/`load_report`**: data/canary.json (the file read at call time from buyerintel.config.DATA_DIR so tests patch it). `cli.py`: the **`canary` command** (`--online` adds the probe, `--sites-dir` for tests; echoes checked/passed/failed + per-recipe ok/FAIL/skip lines + per-probe lines; writes canary.json; **exit 1 on failures**). The System page's Canary placeholder tab now lists the report (text labels per s10.5: ok pills, `FAIL` pills + the error class and notes, skipped files, probe results, the last ran_at) and has a **'Run canary' button** spawning `buyerintel canary --offline` via the `_spawn` seam (offline only from the UI - no network, s10.1). Proof:

  ```text
  $ uv run pytest tests/test_canary.py tests/test_ui_system.py -q --junitxml=...
  tests=25 failures=0 errors=0     (THE ACCEPTANCE: the canary run output - 11 canary tests: offline passes on a good recipe; fails on missing fixture / invalid recipe / no-list ladder; learned files skipped not failed; the json roundtrip; the online probe limits to 3 and reports drops under half of last_rows, probes only active sources; the CLI exit 0 + canary.json written on pass, exit 1 + FAIL lines on failure, --online probes; + 3 System-tab tests: failures listed with FAIL labels, honest 'No canary' when nothing ran, the button spawning ['canary', '--offline'])
  $ uv run pytest tests/test_canary.py ... tests/test_recipes.py (cluster) --junitxml=...
  tests=164 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1101 failures=0 errors=0 skipped=0    (1087 before + 14 new)
  ```tput.
- [x] **M9.7.2** (2026-11-30) **The nightly backup job in `config/schedules.yaml`** (s10.4 page 9: "the scheduler also runs it nightly"): the **`backup` job added** - cron `0 1 * * *` (UTC, nightly; 01:00 UTC = 03:00 Cairo, outside the 05:00-08:00 job cluster), `task: backup`, enabled - and the **`backup` task registered in `sched/tasks.py`** (`@register_task`): it calls the EXISTING `db.engine.backup_database(load_settings().db_url)` (sqlite3.Connection.backup into data/backups/YYYYMMDD-HHMM.db, keep the newest 14 - the M9.0.7 implementation, unchanged) and returns `backup written: <target>`. The runner machinery needs NO change: `seed_jobs` upserts the yaml (total 10 now) and `run_job` dispatches `params['_task']` -> TASKS['backup'], records the JobRun and honors retries/backoff. The System page's Scheduler tab lists the job automatically (cron in UTC + the next run in Cairo time, M9.6.9) once the jobs are seeded. Proof:

  ```text
  $ uv run pytest tests/test_backup_schedule.py -q --junitxml=...
  tests=5 failures=0 errors=0     (THE ACCEPTANCE: the yaml has exactly one `backup` job whose cron fires ONCE PER DAY (two consecutive CronTrigger fires 24h apart), task backup, enabled; the task is in TASKS; run_job over a seeded Job writes ONE .db into tmp data/backups and records JobRun ok; a failing backup_database (disk full) is RECORDED (status error, message kept) and never raised; seed_jobs over the real yaml seeds the backup row with params['_task']=='backup')
  $ uv run pytest tests/test_backup_schedule.py tests/test_sched.py tests/test_sched_m9.py ... (cluster) --junitxml=...
  tests=67 failures=0 errors=0
  $ uv run ruff check ...   # on all touched files, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1106 failures=0 errors=0 skipped=0    (1101 before + 5 new; test_sched_m9's seed-count pin updated 9 -> 10 - M9.7.2's legitimate 10th job)
  ```
- [x] **M9.7.3** (2026-11-30) **README rewritten** (setup, run the UI and the worker on Windows (PowerShell commands - spec 12.5), the three doors, the pipeline diagram from section 3, troubleshooting): the M8-era README replaced; the section-3 diagram carried VERBATIM (the three doors -> INTAKE `intake_rows()` -> the SHARED JOB QUEUE (`work_item`) -> DOMAIN_FIND/PROFILE_FOLLOW/ENRICH_LIGHT/SCORE/ENRICH_DEEP -> PEOPLE -> READY) with the P1-P9 principles named; Setup (uv sync, `db-upgrade`, `seed-products`, the optional `sources-seed`/`ingest-expo`, the config/ and data/ layout); Run the UI (`buyerintel serve` = `streamlit run src/buyerintel/ui/app.py` + the 9-page list); Run the worker (`buyerintel work --max-idle 30` - the SAME command the UI's spawn seam runs - or Mission Control's 'Process queue now'; `pipeline-status`; the optional `jobs-import` + `scheduler` nightly loop); a key-commands table (all real commands); Troubleshooting (dead jobs -> the Queue tab's Retry/Cancel + `pipeline-status`; failing sources -> the scrape_run report + Re-probe + `canary --online`; engines -> the Self-test/`search-selftest`; recipes -> `canary`; backups; logs; schema -> `db-status`/`db-upgrade`). Proof:

  ```text
  $ uv run pytest tests/test_readme.py -q --junitxml=...
  tests=6 failures=0 errors=0     (THE ACCEPTANCE: the README-section tests - the 6 required sections present; EVERY `buyerintel <cmd>` mention is a REAL registered command (checked against typer.main.get_command(app).commands - a docs-vs-code gate, no invented commands); the doors + diagram markers; the worker section's --max-idle matching the spawn seam; Setup's uv sync + db-upgrade; Troubleshooting's real remedies pipeline-status/selftest/canary/backup)
  $ uv run pytest tests/test_readme.py tests/test_cli.py ... (cluster) --junitxml=...
  tests=25 failures=0 errors=0
  $ uv run ruff check ...   # on the touched test file, AFTER the last --fix/format pass
  All checks passed!
  $ uv run pytest -q --tb=short --junitxml=...   # FULL suite, after the last ruff pass
  EXIT=0
  tests=1112 failures=0 errors=0 skipped=0    (1106 before + 6 new)
  ```
- [x] **M9.7.4** Coverage: overall 80 percent; `intake/`, `pipeline/`, `imports/`, `sources/` 90 percent; `cli.py` 60 percent. **DONE** (2026-11-30): coverage config in `pyproject.toml` (`[tool.coverage.run] source=src/buyerintel`, `fail_under=80`) + `tests/test_coverage_gate.py` (a GATE TEST: reads the existing `.coverage` via `coverage json` and asserts the four package gates >= 90 and `cli.py` >= 60; skips honestly when no `.coverage` exists). Gaps closed by tests: `tests/test_cli_coverage.py` (23 CliRunner tests over the offline commands: init, db-status/db-upgrade, seed-products, dedupe, backup (patched DATA_DIR), sources-add/list, pipeline/enrich-status, work --once, jobs-import/jobs/pause/resume, run backup, catchup, llm-health, paid-gate-status, search-selftest bad engine, outreach log/next/list, sample offer/status, quote-log, people-list, score-show miss, forecast, export, content-draft), `tests/test_probe_mine.py` +3 (network error_class via a dead FetchLadder, hub-page candidate-list following, render-failure needs_js), `tests/test_canary.py` +4 (run_all save+load, run_all online branch, probe-crash recorded as a failure, unreadable fixture), `tests/test_recipes.py` +1 (learned recipe without learned_on ignored), `tests/test_expo_refresh.py` +5 (date-parsing helpers: _mk_date impossible dates, the ISO/dot/slash/us kinds, JSON-LD @graph walk + bad blocks, expo_sites fetch-failed/empty-page unverified, tokenless _verify). Commands NOT driven (network/file-fixture reasons, logged in DECISIONS): market-*, llm-test, channel-test, shipments-fetch, scheduler, import/import-workbook, ingest-expo. Proof (the real coverage run, `uv run pytest --cov=src/buyerintel`):
  - TOTAL 87.6% (13957 stmts, 1727 miss) - gate 80 OK; pyproject `fail_under=80` reached, EXIT=0
  - `src/buyerintel/intake/` 91.8% - gate 90 OK
  - `src/buyerintel/pipeline/` 92.6% - gate 90 OK
  - `src/buyerintel/imports/` 92.7% - gate 90 OK
  - `src/buyerintel/sources/` 90.8% - gate 90 OK (was 86.5% at baseline)
  - `src/buyerintel/cli.py` 64.4% - gate 60 OK (was 39.5% at baseline, 1019 stmts)
  - `uv run pytest tests/test_coverage_gate.py` with `.coverage` present: 3 passed; full suite after: 1151 passed / 0 failed / 3 skipped (the 3 are the gate tests skipping - no `.coverage` in that run).
- [x] **M9.7.5** `tests/test_e2e_pipeline.py` (12.1). **DONE**
  (2026-12-04): the test exists and passes offline - 6 scenarios
  (the three doors + the gates + idempotency + the promotion
  regression), the fake access layer (two loopback servers + scripted
  pages), A7-clean. Proof: the FIRST timed run was
  123.73 s - the 90 s budget blown - and the cProfile showed
  4,317 REAL SSL handshakes: the e2e's ENRICH_DEEP path reached
  the REAL holehe sweep (the `_holehe_check` seam never
  monkeypatched in the e2e) plus real DNS per email
  (verify.has_mx). FIXED in the e2e's fake layer (the seam's
  designed purpose; no assertion weakened) - the main test now
  finishes in 19.7 s offline (the budget is 90), ZERO
  real network in the e2e. Full suite (m98_full2):
  1750 passed / 0 failed / 3 skipped
  (junitxml: tests=1750 failures=0 errors=0 skipped=3).

M9.8 Cleanup:

- [x] **M9.8** **DONE** (2026-12-04): dead code removed - the legacy
  `enrich/challenges.py` NopeCHA adapter (`CaptchaError`,
  `_DAILY_CALLS`, `_daily_cap_reached`, `solve_captcha`; uncalled by
  any src code, superseded by the M10 access solver chain; its 3
  tests deleted with it, the DECISIONS row is the record) - the old
  `expo_refresh` was already deleted in M9.4.5 and the UI-helper scan
  found zero unused - `buyerintel enrich` help text now says
  DEVELOPER command and names the production path (pinned by a
  test) - DECISIONS updated (the M9.8 row + the deviations were
  logged in their own task rows throughout M9). Acceptance:

  ```text
  $ uv run pytest tests/test_cli.py tests/test_challenges_and_catalog.py tests/test_escalation_hardening.py tests/test_search_adapters.py tests/test_search_router.py tests/test_access_config.py -q
  42 passed

  $ uv run --with ruff ruff check src/buyerintel/enrich/challenges.py src/buyerintel/cli.py tests/test_cli.py tests/test_challenges_and_catalog.py tests/test_escalation_hardening.py
  All checks passed!

  $ uv run pytest    # full suite
  1750 passed / 0 failed / 3 skipped
  ```

## Open deviations (also in DECISIONS.md)

- 2026-11-23: the M9 spec was saved to `docs/04_M9_PIPELINE.md` and the owner-supplied copy `docs/M9 Build Specification Unified Source-to-People Pipeline.md` was removed only after a byte-identical sha256 check of both files (C8119F0D...57803EDBA7). Reason: one canonical spec path, clean `git status`. Logged in `docs/DECISIONS.md`.
- 2026-11-23 (M9.0.2): `to_local()` returns an aware datetime in `Africa/Cairo` (the spec only says `-> datetime`), and the acceptance grep forced three more `datetime.now()` removals than the task names: the two export filenames (`cli.py`, `ui/app.py`) and the expo year guess (`exhibitors/auto.py`) now use `to_local(utcnow())`, keeping the Cairo wall-clock value the old local call produced. `sched/tasks.py` uses `utcnow()` for its 180-day cutoff. Logged in `docs/DECISIONS.md`.

## Known issues

- None recorded yet. (Rule 12.3.6: if a test fails three times in a row, record the failing output and the hypotheses here.)

## Unverified items (synthetic fixtures, disabled engines, scenarios never run live)

- Section 2 of `docs/04_M9_PIPELINE.md` (ground truth) was verified by the spec author against commit `b569d13`, not re-verified by this session yet. Rule 2 applies: if my own check disagrees, trust the check and log a DECISIONS row.
- No scenarios, engines or adapters built yet, so nothing is `live`-verified in M9 so far.
