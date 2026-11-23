# M9 Build Specification: Unified Source-to-People Pipeline

Calendula BuyerIntel · written for opencode · 2026-11-23 · every fact in section 2 was verified against repo commit `b569d13` (2026-11-16)

## 0. How to use this document (read first, re-read after every context reset)

**Where it lives.** Save this file as `docs/04_M9_PIPELINE.md`, add it to the documentation table in `README.md`, and read the files in this order at the start of every session: `docs/01_SPEC.md`, `docs/02_WHAT_THE_USER_TOLD_ME.md`, `docs/03_ADDITIONS.md`, this file, then `docs/M9_PROGRESS.md` (created in task M9.0.1).

**Precedence.** The owner's instructions in `docs/02_WHAT_THE_USER_TOLD_ME.md` are never overridden. Where this file conflicts with `01_SPEC` or `03_ADDITIONS` about discovery, import, enrichment order, scheduling or the UI, this file wins, and the override is logged as a new row in `docs/DECISIONS.md` (columns: Date, Area, Decision, Reason). Where two parts of this file seem to conflict, the more specific section wins over the more general one.

**The thirteen hard rules.** Breaking any of these is a failed task, even if the tests pass.

1. **Read before you write.** Open a file before editing it. Never assume a function, class, column or config key exists: `grep -rn` for it first. Section 2 lists what exists; section 13 lists what does not.
2. **Verify third-party APIs against the installed version.** Before using any library call, run a one-line check such as `uv run python -c "import inspect, scrapling.fetchers as f; print(inspect.signature(f.Fetcher.get))"`. The exact versions are pinned in `uv.lock`. Do not use any API that section 13 lists as non-existent.
3. **Never invent selectors, endpoints or page structures.** For every website and search engine, first save a real response as a fixture under `tests/fixtures/` and derive selectors from that saved file. If the site cannot be fetched from this machine, ship that scenario or adapter with `enabled: false` and status `unverified` in its config, and say so in `docs/M9_PROGRESS.md`. Never write a CSS selector from memory of how a site 'usually' looks.
4. **No new dependency without a DECISIONS row.** Prefer what is already installed (section 2.1). Allowed without a row: nothing new. Candidates pre-approved in this file: `alembic` (section 4.2) only.
5. **Schema changes only through migrations** (section 4.2). Never edit a model without a migration. Never drop or rename a column; add new ones and leave old ones.
6. **One task at a time, one commit per task.** Task IDs look like `M9.2.3`. The commit message starts with the task ID. Tick the task in `docs/M9_PROGRESS.md` in the same commit.
7. **Bugs: failing test first.** Write a test that reproduces the bug, watch it fail, then fix it.
8. **Stay inside the task.** Do not refactor, rename or reformat code that the task does not name. Files you must not edit at all: `config/weights.yaml`, `config/personas.yaml`, `config/products.yaml`, `docs/01_SPEC.md`, `docs/02_WHAT_THE_USER_TOLD_ME.md`.
9. **No silent failures.** Never write `except Exception: pass` or `continue` without logging. Use the `logging` module (set up in M9.0.5), log with context (company id, URL, stage), and write the error text into the job row.
10. **One clock.** The database stores naive UTC datetimes (existing convention, DECISIONS 2026-11-16). All comparisons go through `buyerintel/timeutil.py` (created in M9.0.2). Never call `datetime.now()` without `timezone.utc`, and never compare a naive value with an aware one.
11. **Everything is idempotent.** Running any gate twice on the same input creates no duplicates and changes nothing. Every gate has a test that runs it twice.
12. **Ambiguity rule.** If a requirement is ambiguous, pick the more conservative reading (the one that deletes or overwrites less), write one DECISIONS row explaining the choice, and continue. The owner wants no human review gates, so do not stop to ask.
13. **Done means proven.** Do not mark a task done until its acceptance command has been run and its real output pasted into `docs/M9_PROGRESS.md`.

**The working loop for every task.** (1) Read the task and every section it cites. (2) `grep` for existing code. (3) Write the test. (4) Implement. (5) Run the whole suite: `uv run pytest -q`. (6) Run `uv run --with ruff ruff check <touched files>`. (7) Update `docs/M9_PROGRESS.md` and, if you deviated from anything, `docs/DECISIONS.md`. (8) Commit.

**Protection against losing context.** `docs/M9_PROGRESS.md` is the single memory between sessions. It must always contain: the current task ID, the list of completed tasks with their proof output, files touched in the current task, the exact next step, and open deviations. Write to it before starting a task and after finishing one, not only at the end. In commit messages and code comments cite the section number of this file (for example `see 04_M9 s7.3`).

## 1. Goal, constraints and non-goals

**Goal.** Turn the system from a set of separate buttons into one real pipeline. Companies enter through exactly three doors, converge into one intake function, and then flow gate by gate (enrich, people, score, act) with every gate handing its output to the next automatically.

- **Door A: websites.** Exhibition sites, business directories, association and chamber member lists, B2B marketplaces. Each site type needs its own scraping scenario, found automatically.
- **Door B: search engines.** Google, Google Maps, Bing, DuckDuckGo, Yandex, Baidu, Naver, Brave, Yahoo Japan. Each engine is used the way it works best for its region.
- **Door C: files.** CSV and Excel files chosen by the user, parsed automatically, with columns detected without hand-written mapping files.

Data that arrives thin (only a name, only a profile link, only a website) must be enriched automatically, by a route chosen from what the row already contains (section 5.4).

**Owner constraints from `docs/02_WHAT_THE_USER_TOLD_ME.md` that still apply:** single user; English-only interface; free sources only; local-first; no always-on server (the worker runs on the owner's PC, on demand or on a schedule); the tool must work without human review gates; prefer free tools and do not use credit-based tools (Apollo, Hunter) until a company is top tier (existing S7 gate stays as is); `config/network.yaml` rules stay (never a Tor exit node; `direct` is the default egress mode; FlareSolverr and the CAPTCHA solver stay off by default behind their existing config flags); Windows 11 with PowerShell, so no bash-only commands in docs, scripts or tests.

**Explicit non-goals for M9.** robots.txt handling, suppression or do-not-contact lists, GDPR flags (the owner declined these for now), the sales-assistant, an Arabic interface, multi-user login, a hosted server, and any change to scoring weights, personas or the product catalog.

## 2. Verified current state (ground truth at commit b569d13)

Everything in this section was checked by running code. Evidence commands are given so you can re-check. If your own check disagrees with a line here, trust your check, write a DECISIONS row, and carry on.

### 2.1 Stack and sizes

| Item | Fact |
| --- | --- |
| Language / tooling | Python 3.12, `uv`, package `buyerintel` under `src/buyerintel/`, CLI entry `buyerintel = buyerintel.cli:app` (Typer) |
| Pinned libraries (`uv.lock`) | sqlalchemy 2.1.8, streamlit 1.67.0, apscheduler 3.11.3 (3.x only, pyproject pins `<4.0`), scrapling 0.5.1, ddgs 9.16.1, httpx 0.28.1, curl-cffi 0.17.0, playwright 1.65.2, patchright 1.64.4, browserforge 1.2.4 |
| Also declared | pydantic, pyyaml, typer, rapidfuzz, phonenumbers, email-validator, openpyxl, pytrends, dnspython. `pandas` is imported directly by the file ui/app.py but is not declared in pyproject.toml (it only arrives through Streamlit); task M9.0.6 declares it |
| Database | SQLite file; `get_engine()` / `get_session()` / `init_db()` in `src/buyerintel/db/engine.py`; URL from env `BUYERINTEL_DB_URL` or `Settings.db_url` |
| UI | one file `src/buyerintel/ui/app.py`, 1,011 lines, 12 pages selected by a sidebar radio |
| CLI | `src/buyerintel/cli.py`, about 1,140 lines, 41 commands, 38 copies of the same four-line session bootstrap |
| Tests | the whole suite passes; line coverage about 71 percent; `cli.py` 18 percent, `ui/app.py` 0 percent, `exhibitors/dynamic.py` 27 percent, `enrich/social.py` 24 percent, `search/translate.py` 0 percent |
| Lint | `uv run --with ruff ruff check src` reports about 256 findings (about 206 auto-fixable), including 4 undefined names |
| CI | none (no `.github/`) |
| Streamlit theme | none (no `.streamlit/config.toml`) |
| Docs convention | every decision is a row in `docs/DECISIONS.md`; milestones are named M0 to M8; this work is M9 |

### 2.2 Database tables (all in `src/buyerintel/db/models.py`)

The tables and columns below are exact. Do not use any other table or column name without first adding it through a migration.

- `company`: id, canonical\_name, legal\_name, domain, country, city, address, registry\_id, vat\_id, lei, type, size\_band, tier, score, state, state\_reason, tags (JSON), parent\_company\_id, first\_seen, last\_enriched, confidence
- `company_alias`: id, company\_id, alias, script, kind
- `contact_point`: id, owner\_type, owner\_id, kind, value, source\_url, found\_at, verified\_status, confidence, is\_historical (owner\_type is 'company' or 'person')
- `person`: id, company\_id, full\_name, name\_local, title, title\_normalized, seniority, department, is\_decision\_maker, confidence
- `source_record`: id, source, expo\_edition\_id, raw\_hash, raw\_json, company\_id, ingested\_at
- `expo`: id, name (ONLY these two columns). `expo_edition`: id, expo\_id, year (ONLY these). `expo_appearance`: id, company\_id, edition\_id, booth, listed\_products (JSON)
- `enrich_checkpoint`: id, company\_id, stage, status, detail (JSON), updated\_at
- `score_run`: id, company\_id, ts, components (JSON), total, tier, weights\_version
- `search_cache`: id, cache\_key, engine, results\_json, fetched\_at (also used by `enrich/fetch.py` as the page cache, key from `_page_cache_key(url)`)
- `archive_snapshot`, `audit_log`, `job`, `job_run`, `llm_cache`, `llm_call_log`, `market_signal`, `trade_flow`, `shipment`, `forecast`, `product`, `product_name`, `product_match`, `hs_candidate`, `persona`, `company_persona`, `outreach_event`, `sample`, `quote`, `content_item`, `content_suggestion`, `paid_tool_call`
- There is no table for: a queue of work items, an expo registry with URLs and dates, website sources, import batches, column mappings, scrape runs, or search runs. Section 4 adds them.

### 2.3 Import (Door C today)

- Entry point: `src/buyerintel/connectors/importer.py::import_workbook(session, file_path, mapping_path, *, expo_name=None, expo_year=None) -> ImportStats`. CLI: `buyerintel import-workbook <file> <mapping.yaml>`. The UI Discovery page calls the same function.
- It requires a hand-written YAML mapping (examples in `config/expo_maps/*.yaml`, nine files: `_generic`, `anuga`, `biofach`, `fi_europe`, `fine_food_australia`, `foodex_japan`, `prodexpo`, `supplyside_west`, `world_food_istanbul`). Header names must match exactly (case-sensitive, no fuzzy matching).
- It reads only these mapped fields: name, legal\_name, domain, country, city, address, phone. Every other column is kept only inside `source_record.raw_json`. There is no email, contact person, booth, products or LinkedIn handling.
- Companies are matched only on exact `canonical_name`, never on domain. `canonical_name` is produced by `resolve/normalize.py::normalize_name`, which lowercases and strips legal forms, so 'Müller Kräuter GmbH' is stored as 'müller kräuter' and the UI shows it that way. The original name survives only in `company_alias` or `raw_json`.
- Reproduced: a CSV with headers `Company, Website URL, Country/Region, E-mail, Contact Person, Booth` imported with `config/expo_maps/_generic.yaml` created 2 companies with no domain, no country, 0 contact points, 0 people and 0 enrichment checkpoints. The generic map knows 'Website' and 'Country / Region' but not 'Website URL' or 'Country/Region'.
- Reading helpers that are good and must be reused: `src/buyerintel/textio.py::read_csv_dicts` (utf-8-sig, cp1252, latin-1 and delimiter sniffing) and `connectors/importer.py::read_rows` (xlsx via openpyxl, first sheet or named sheet; assumes the header is the first row).

### 2.4 Search (Door B today)

- `config/engines.yaml` lists nine engines: google, bing, duckduckgo, brave, yandex, baidu, sogou (disabled), naver, yahoo\_japan, plus searxng (disabled).
- `src/buyerintel/search/router.py` has `ADAPTERS = {'duckduckgo': '_ddgs_search', 'google': '_google_cse_search', 'searxng': '_searxng_search'}`. **Only these three exist.** `google` needs `google_cse_api_key` and `google_cse_id` in secrets and raises `EngineError` without them. `searxng` is disabled. Bing, Brave, Yandex, Baidu, Naver and Yahoo Japan are listed but not wired: `_usable()` returns False for any engine not in `ADAPTERS` (comment: 'registered but not wired yet'). In practice only DuckDuckGo works.
- `_engine_order` already routes by country code (RUS and TUR to yandex, CHN to baidu, KOR to naver, JPN to yahoo\_japan) but those engines are unusable, so the router always falls back to DuckDuckGo.
- `_escalate` calls FlareSolverr (off by default) and then returns an empty list without parsing HTML, so escalation never yields results.
- There is no Google Maps code anywhere (`grep -rniE 'google.?maps|places' src config` finds nothing relevant).
- Result type: `SearchResult(engine, title, url, snippet)`. Router entry: `SearchRouter(session).search(query, *, query_type, country, max_results, ...)` returning `(results, stats)`. Responses are cached in `search_cache` (TTL from `engines.yaml` politeness, default 60 minutes). Politeness defaults: delay 2.0 s, jitter 1.0 s, 3 retries, backoff factor 2.0.

### 2.5 Exhibitors and expos (Door A today)

- `src/buyerintel/exhibitors/auto.py` (766 lines) holds the automatic miner: `find_list_pages`, `detect_embeds`, `exhibitors_from_static`, `exhibitors_from_cards` (uses scrapling `find_similar`), `exhibitors_from_json`, `exhibitors_from_payload_json`, `param_variants`, `extract_with_ladder(fetch, url, *, max_pages=3, already=None, render=None) -> dict` (returns rows, strategy, pages, notes, embeds), and `auto_mine_expo(session, expo_url, *, expo_name=None, year=None, max_pages=3, fetch=None, render=None) -> dict`. It writes ingest files and then calls `import_workbook`. `exhibitors/dynamic.py` runs a scrapling `StealthyFetcher` scenario and captures XHR JSON.
- It is tested only against saved or synthetic fixtures in `tests/test_exhibitors_auto.py`. It has never been verified against live sites by this spec's author, and the UI gives no per-run explanation of why a site failed.
- `src/buyerintel/discover.py::expo_leads(...)` stores search hits as `source_record(source='expo_lead')` rows holding a title, URL and snippet. **Nothing reads those rows afterwards.** There is no step that turns an expo lead into an expo with an exhibitor-list URL, and no step that mines it.
- `discover.known_expos()` is just the file stems of `config/expo_maps/*.yaml`, used for a 'map available' badge.
- `src/buyerintel/sched/tasks.py::expo_refresh` (monthly cron) globs `config/expo_maps/*.*`, keeps only `.csv/.xlsx/.xls`, and that folder holds only `.yaml` files. Running it returns `expo_files=0`. Even if a file existed it calls `ingest_expo(session, path)` while `connectors/expos.py::ingest_expo(session, file_path, map_name, *, expo_year=None)` requires `map_name`, so it would raise a TypeError that `_safe(...)` swallows. **The expo list can never update itself today.**

### 2.6 The pipeline today

- `src/buyerintel/enrich/engine.py::EnrichEngine` has stages `s0` to `s7` (s0 normalize, s1 cheap pre-score, s2 website crawl and extraction, s3 multi-engine search passes, s4 socials, job posts and archive, s5 people discovery, s6 archive/shipments/news, s7 paid-tool gate). Work is checkpointed in `enrich_checkpoint`.
- **Confirmed deadlock (reproduced).** `_stage_s5` returns `{'skipped': 'awaiting tier (score-run first)'}` when `company.tier is None`. That return has no `stop` flag, so the engine marks s5 done and continues to s7. `_is_complete` is true when `stage == 's7'`, so the company never re-enters `pending_companies()`. After scoring later assigns Tier 1, the pending count is 0 and people discovery never runs for that company.
- The UI button 'Run enrichment (S0-S4)' runs only up to S4, so even manual runs never reach people discovery.
- The scheduler (`config/schedules.yaml`, UTC cron) has 8 independent jobs: market\_refresh, enrich\_queue (every 6 h), dedupe\_sweep, score\_recompute (daily 05:00), forecast\_refresh, content\_suggestions, archive\_sweep, expo\_refresh. None of them discovers, mines or imports, and none is triggered by another job's output.
- `discover.pipeline_counts()` only counts rows per stage for display. It moves nothing.

### 2.7 Confirmed bugs (fix in milestone M9.0 before any feature work)

| ID | Bug | Evidence |
| --- | --- | --- |
| B1 | `buyerintel llm-test` and `llm-sync-catalog` crash with `NameError: load_settings` (used without import near `cli.py` lines 371 and 429) | `uv run buyerintel llm-test hi` |
| B2 | Companies page filters 'recent (30d)' and 'stale' raise `TypeError: can't compare offset-naive and offset-aware datetimes` (SQLite returns naive datetimes; `ui/app.py` compares to `datetime.now(timezone.utc)`) | seed one `outreach_event`, run the same `select(func.max(...))` and compare |
| B3 | The UI never calls `install_audit`, so UI writes are missing from `audit_log` and the export Changelog | `grep -c install_audit src/buyerintel/ui/app.py` returns 0 |
| B4 | No SQLite `busy_timeout`; UI, scheduler and CLI can write at the same time ('database is locked') | read `db/engine.py` |
| B5 | `schema_version` table is stamped 1 and never used; `create_all` cannot alter existing tables | read `db/engine.py` |
| B6 | `sched/tasks.py::archive_sweep` mixes local `datetime.now()` with UTC values; `sched/runner.py::run_job` retries with no backoff and does not roll back after the final failure | read both files |
| B7 | The UI shares one SQLAlchemy `Session` through `@st.cache_resource` across all browser tabs and threads | `ui/app.py::_session` |
| B8 | The enrichment deadlock in section 2.6 and the `expo_refresh` no-op in section 2.5 | reproduced |

### 2.8 Scrapling 0.5.1: what is real

Verified by introspection of the installed package. Anything not on this list is unverified and must be checked with `inspect` before use.

- `scrapling.fetchers` exports exactly: `AsyncFetcher`, `AsyncRemoteSession`, `AsyncStealthySession`, `Fetcher`, `FetcherSession`, `RemoteSession`, `StealthyFetcher`, `StealthySession`.
- `Fetcher` (HTTP via curl\_cffi) public methods: `get`, `post`, `put`, `delete`, `configure`, `display_config`. `Fetcher.get(url, **kwargs)` accepts: auth, cert, cookies, follow\_redirects, headers, http3, impersonate, max\_redirects, params, proxies, proxy, proxy\_auth, proxy\_rotator, retries, retry\_delay, selector\_config, stealthy\_headers, timeout, verify.
- `StealthyFetcher` (patchright Chromium) public methods: `fetch`, `async_fetch`, `configure`, `display_config`. `StealthyFetcher.fetch(url, **kwargs)` accepts: additional\_args, allow\_webgl, block\_ads, block\_webrtc, blocked\_domains, cookies, disable\_resources, dns\_over\_https, executable\_path, extra\_flags, extra\_headers, google\_search, headless, hide\_canvas, init\_script, load\_dom, locale, max\_pages, max\_recorded\_requests, network\_idle, page\_action, page\_setup, pierce\_shadow, proxy, proxy\_rotator, real\_chrome, record\_requests, retries, retry\_delay, selector\_config, solve\_cloudflare, timeout, timezone\_id, user\_data\_dir, useragent, wait, wait\_selector, wait\_selector\_state.
- Both return a `Response` object (a `Selector` subclass). The repo reads rendered HTML with `response.html_content`.
- `Selector` public methods: css, xpath, find, find\_all, find\_similar, find\_by\_text, find\_by\_regex, find\_ancestor, get, getall, get\_all\_text, json, re, re\_first, urljoin, has\_class, iterancestors, extract, extract\_first, relocate, retrieve, save, prettify.
- The repo's browser scenario lives in `exhibitors/dynamic.py::_scrapling_scenario` and uses `StealthyFetcher.fetch(url, headless=True, network_idle=True, page_action=action, timeout=90000)` and attaches `page.on('response', ...)` inside `page_action` to capture JSON. The code comments note that scrapling's own navigation finishes before `page_action` runs, so a reload is needed to catch the first XHRs.

## 3. Target architecture

```text
 DOOR A: websites            DOOR B: search engines          DOOR C: files
 (expo, directory,           (google, maps, bing, ddg,       (csv / xlsx chosen
  association, B2B)           yandex, baidu, naver, ...)      by the user)
        |                              |                            |
  scenario ladder               engine adapters              smart parser
  (site recipes)                + result classifier          (column detection)
        |                              |                            |
        +-------------+----------------+----------------------------+
                      v
              INTAKE  intake_rows()   <- the ONLY way companies enter
   normalize, dedupe (domain first), merge, contacts, people,
   expo appearances, provenance, richness class
                      |
                      v
          SHARED JOB QUEUE  (table work_item)
                      |
   +------------------+------------------------------------------+
   v                  v                 v             v           v
 DOMAIN_FIND    PROFILE_FOLLOW     ENRICH_LIGHT    SCORE     ENRICH_DEEP
 (name only)    (link only)        (site, contacts) (tier)    (more crawl)
                                                                    |
                                                                    v
                                                         PEOPLE  ->  READY
   Side doors:  Door B result of type directory/expo/association
                registers a SOURCE for Door A (job SOURCE_PROBE).
   Refresh:     schedules only (re)seed sources and re-check expos.
```

**Principles (cite them as P1 to P9).**

- **P1 Single intake.** Every company, from any door, enters through `intake_rows()` (section 5). No door writes `company` rows directly.
- **P2 Queue as the handoff.** A gate never calls the next gate. It writes its result, then enqueues the next job in `work_item` (section 6). Nothing else triggers gates.
- **P3 Idempotent and resumable.** Each job can run twice safely; a crash resumes from the queue.
- **P4 Provenance.** Every fact stores where it came from (source URL, door, run id) in `source_record`, `contact_point.source_url`, or the job payload.
- **P5 Richness decides the route.** What a row already contains selects the enrichment route (section 5.4), not a fixed sequence.
- **P6 Explain every failure.** Every scrape or search run stores a report: what was tried, what happened, how many rows, why it failed (section 7.7). A blank result without a reason is a bug.
- **P7 Config over code for sites.** Site-specific knowledge lives in `config/sites/*.yaml` recipes (section 7.5), not in Python.
- **P8 The UI observes and enqueues.** The UI never runs long work in its own thread; it adds jobs and shows progress (section 10).
- **P9 Free and local.** No paid API is required for any gate to work. Optional keys only improve speed or quality.

## 4. Data model and migrations

### 4.1 Rules

- Add tables and columns only through migrations (section 4.2). Never edit `db/models.py` without a matching migration file in the same commit.
- New columns are nullable or have a server default, so old rows stay valid.
- Every datetime is naive UTC. Use `buyerintel/timeutil.py::utcnow()` (returns naive UTC) and `as_utc(dt)` (accepts naive or aware, returns naive UTC). Created in M9.0.2.
- Every new table is automatically audited because `db/audit.py::TRACKED` is built from `Base.registry.mappers`. Exception: `work_item`, `scrape_run` and `search_run` are high-volume logs. Exclude exactly those three from auditing by adding their table names to an `AUDIT_EXCLUDE` set in `db/audit.py` and testing that no `audit_log` rows are written for them.

### 4.2 Migration mechanism (task M9.0.4)

1. Add `alembic` (the only pre-approved new dependency). Log a DECISIONS row. Create `migrations/` with `env.py` that reads the URL from `buyerintel.config.load_settings().db_url` (and honors env `BUYERINTEL_DB_URL`), uses `target_metadata = Base.metadata`, and sets `render_as_batch=True` (required for SQLite ALTER operations).
2. Revision `0001_baseline` represents the schema at commit `b569d13`. Generate it with autogenerate against an empty database, then confirm that `alembic upgrade head` on an empty DB produces exactly the tables listed in section 2.2.
3. Change `init_db(engine)` in `db/engine.py` as follows: if the database has no tables, run `alembic upgrade head`. If it has tables but no `alembic_version` table, run `alembic stamp 0001_baseline` and then `alembic upgrade head`. If `alembic_version` exists, run `alembic upgrade head`. Keep the old `schema_version` table untouched.
4. Add to `_sqlite_pragmas` in `db/engine.py`: `PRAGMA busy_timeout=30000`. (WAL, foreign\_keys and synchronous are already set there.)
5. Test (`tests/test_migrations.py`): build a database from the baseline, insert one company, upgrade to head, assert the row survives and the new columns exist; then run `upgrade head` twice and assert no error.
6. CLI: add `buyerintel db-upgrade` (runs the same logic) and `buyerintel db-status` (prints current revision and pending revisions).

### 4.3 New tables (revision `0002_pipeline_tables`)

Types use SQLAlchemy names. `JSON` is SQLAlchemy `JSON`. Every table has `id INTEGER PRIMARY KEY`.

**`work_item`** (the queue; section 6)

| Column | Type | Notes |
| --- | --- | --- |
| job\_type | VARCHAR(40) NOT NULL | one of the job types in section 6.2 |
| entity\_type | VARCHAR(20) | company, expo, source, import\_batch, query, or NULL |
| entity\_id | INTEGER | id in the table named by entity\_type |
| payload | JSON | job inputs; shape per job type in section 6.2 |
| status | VARCHAR(12) NOT NULL DEFAULT 'queued' | queued, running, done, failed, dead, cancelled |
| priority | INTEGER NOT NULL DEFAULT 50 | 0 to 100, higher runs first |
| attempts | INTEGER NOT NULL DEFAULT 0 |  |
| max\_attempts | INTEGER NOT NULL DEFAULT 3 |  |
| run\_after | DATETIME | naive UTC; NULL means now |
| locked\_by | VARCHAR(40) | worker id |
| locked\_at | DATETIME |  |
| created\_at, started\_at, finished\_at | DATETIME |  |
| error | TEXT | last error, 2000 characters max |
| result | JSON | small summary only (counts, ids), never page bodies |
| parent\_id | INTEGER FK work\_item.id | the job that created this one |
| run\_id | INTEGER FK pipeline\_run.id |  |
| dedupe\_key | VARCHAR(200) | for example `company:41` |

Indexes: `ix_work_claim (status, run_after, priority)` and a partial unique index `uq_work_active ON work_item(job_type, dedupe_key) WHERE status IN ('queued','running') AND dedupe_key IS NOT NULL`. Create the partial index with `op.execute`, because SQLite partial indexes need raw SQL in Alembic.

**`pipeline_run`**: kind VARCHAR(20) (discover, mine, search, import, enrich, manual), door VARCHAR(1) NULL ('A','B','C'), label VARCHAR(200), params JSON, started\_at, finished\_at, status VARCHAR(12), counts JSON, notes TEXT. One row per user action or scheduled seed; its `counts` is updated by the jobs that carry its `run_id`.

**`source`** (registry of websites Door A can mine)

| Column | Type | Notes |
| --- | --- | --- |
| kind | VARCHAR(20) | expo, directory, association, chamber, marketplace, other |
| name | VARCHAR(200) |  |
| url | TEXT NOT NULL | normalized (scheme + host + path, no tracking query); unique index on lowercase url |
| host | VARCHAR(120) |  |
| country | VARCHAR(60) | where known |
| recipe | VARCHAR(60) | file stem in `config/sites/`, or NULL for fully automatic |
| status | VARCHAR(12) DEFAULT 'new' | new, active, dormant, failing, disabled |
| discovered\_via | VARCHAR(20) | seed, search, link, manual |
| discovered\_at, last\_probed\_at, last\_mined\_at, next\_check\_at | DATETIME |  |
| last\_rows, total\_rows, fail\_count | INTEGER |  |
| notes | TEXT |  |

**Columns added to `expo`**: source\_id INTEGER FK source.id, website TEXT, country VARCHAR(60), city VARCHAR(80), venue VARCHAR(200), industry\_tags JSON, status VARCHAR(12) (upcoming, past, unknown), next\_start DATE, next\_end DATE, exhibitor\_list\_url TEXT, list\_strategy VARCHAR(40), last\_checked\_at DATETIME, last\_mined\_at DATETIME, rows\_last INTEGER, created\_at DATETIME. **Columns added to `expo_edition`**: start\_date DATE, end\_date DATE, exhibitor\_list\_url TEXT, exhibitor\_count INTEGER, mined\_at DATETIME, source\_id INTEGER FK source.id.

**`scrape_run`** (Door A run inspector; section 7.7): source\_id FK, expo\_id FK, work\_item\_id FK, url TEXT, started\_at, finished\_at, ok BOOLEAN, strategy VARCHAR(40), rung INTEGER, pages INTEGER, rows\_found INTEGER, rows\_new INTEGER, attempts JSON (list of objects `{scenario, ok, rows, ms, http_status, error}`), sample JSON (first 5 rows), error\_class VARCHAR(30) (blocked, needs\_js, no\_list, parse\_empty, network, timeout, unknown), notes TEXT.

**`search_run`** (Door B log): engine VARCHAR(30), query TEXT, query\_type VARCHAR(20), country VARCHAR(60), language VARCHAR(10), started\_at, ok BOOLEAN, result\_count INTEGER, classified JSON (counts per result class, section 8.5), error TEXT, work\_item\_id FK.

**`import_batch`** (Door C; section 9): filename VARCHAR(260), sha256 VARCHAR(64), sheet VARCHAR(80), header\_row INTEGER, mapping JSON (role to `{column, confidence, method}`), row\_count INTEGER, rows\_new INTEGER, rows\_merged INTEGER, rows\_skipped INTEGER, rows\_error INTEGER, richness\_counts JSON, started\_at, finished\_at, status VARCHAR(12), error\_rows JSON (first 50 `{row, reason}`), label VARCHAR(120).

**`column_mapping_memo`**: signature VARCHAR(64) UNIQUE (sha256 of the normalized, sorted header list), mapping JSON, times\_used INTEGER DEFAULT 0, last\_used\_at DATETIME.

**Columns added to `company`**: display\_name VARCHAR(200), website\_url TEXT, richness VARCHAR(20), needs JSON (list of strings, section 5.4), intake\_door VARCHAR(1), attributes JSON (unmapped source columns, section 5.2), first\_source VARCHAR(80).

**`company_stage`** (replaces the single-row checkpoint for gating; revision `0003`): company\_id INTEGER FK, stage VARCHAR(20), status VARCHAR(12) (pending, running, done, skipped, failed), detail JSON, updated\_at DATETIME, UNIQUE (company\_id, stage). Stage names: light, score, deep, people, paid. The old `enrich_checkpoint` stays and is kept updated for the existing coverage meters (a small shim in `enrich/engine.py`); it is no longer used to decide what is pending.

### 4.4 Backfill (revision `0004_backfill`)

- Before writing it, inspect the data: `SELECT country, COUNT(*) FROM company GROUP BY 1 ORDER BY 2 DESC LIMIT 40;`. Whatever format dominates (full names, ISO-2 or ISO-3) is the stored format; section 5.2 says how to normalize new values to it. Record the finding in DECISIONS.
- `display_name`: the first `company_alias` with kind 'trade' whose lowercase form equals `canonical_name` after normalization; otherwise the first alias; otherwise `canonical_name.title()`.
- `website_url`: `'https://' + domain` where `domain` is not NULL.
- `richness`: computed with the function from section 5.4. `needs`: NULL.
- Create `company_stage` rows from `enrich_checkpoint`: stage s0 to s2 reached means light=done; s3 or s4 means deep=done; s5 recorded without a skip detail means people=done; companies with `tier IS NULL` get score=pending. A company whose s5 detail contains 'awaiting tier' gets people=pending. This fixes the deadlock for existing data.
- Do not enqueue any jobs in a migration. After upgrade the owner runs `buyerintel pipeline-kickstart` (task M9.4.6), which enqueues pending work.

## 5. Intake: the single entry point

File: `src/buyerintel/intake/core.py` (new package `buyerintel/intake/`). All three doors call it. It is the only code allowed to create `company` rows from external data.

### 5.1 Contract

```python
@dataclass
class IntakeRow:
    name: str                      # required, original casing
    website: str | None = None     # any URL or bare domain
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    country: str | None = None     # any name, ISO-2 or ISO-3
    city: str | None = None
    address: str | None = None
    legal_name: str | None = None
    person_name: str | None = None
    person_title: str | None = None
    booth: str | None = None
    products_text: str | None = None
    category: str | None = None
    linkedin_url: str | None = None
    social_urls: list[str] = field(default_factory=list)
    profile_url: str | None = None  # the company's page on the SOURCE site
    source_url: str | None = None   # the page this row was read from
    extra: dict = field(default_factory=dict)   # unmapped columns, verbatim

@dataclass
class IntakeResult:
    created: list[int]; merged: list[int]; skipped: int; errors: list[dict]
    richness: dict[str, int]       # counts per class from section 5.4
    enqueued: int                  # jobs created
    def summary(self) -> str: ...

def intake_rows(session, rows, *, source: str, door: str,
                run_id: int | None = None, batch_id: int | None = None,
                expo: tuple[str, int | None] | None = None,
                enqueue: bool = True) -> IntakeResult: ...
```

`source` is a label such as `csv:suppliers_2026.xlsx`, `expo:biofach-2026`, `search:duckduckgo` or `maps:google`. `door` is 'A', 'B' or 'C'. `expo` is `(expo_name, year)` and, when given, creates or finds the `expo` and `expo_edition` rows and one `expo_appearance` per row (with `booth` and `listed_products`). The function never calls the network. It commits nothing itself (the caller owns the transaction) but flushes.

### 5.2 Normalization (exact rules)

1. **Name.** Strip control characters and collapse whitespace. `display_name` keeps the cleaned original (the first non-empty value ever stored wins and is never overwritten by a lowercase variant). `canonical_name` is still `normalize_name(name)` from `resolve/normalize.py`; do not change that function. Reject rows whose cleaned name is shorter than 2 characters, is only digits, or matches a junk list in `config/intake.yaml` (`n/a`, `tbd`, `test`, `-`).
2. **Website and domain.** Accept `https://www.Acme.com/en/about`, `acme.com` and `www.acme.com`. Extract the host, lowercase it, strip `www.`, convert IDNA to ASCII if needed, and use `resolve/normalize.py::normalize_domain` as the final step. If the host is in the `non_company_hosts` list in `config/intake.yaml` (social networks, marketplaces, directories such as facebook.com, linkedin.com, instagram.com, alibaba.com, made-in-china.com, europages.com, 10times.com), it is NOT a company domain: store it as a `contact_point` (kind 'social' or 'profile') and keep `domain` empty. Starter list in section 13.4.
3. **Email.** Lowercase and trim; validate syntax with `email_validator.validate_email(value, check_deliverability=False)`; store as `contact_point(owner_type='company', kind='email', verified_status='published', confidence=0.6)`. Mark role mailboxes (info, sales, export, contact, office, hello) with `kind='email'` and detail in `source_url` unchanged; the PEOPLE gate treats personal addresses as higher value. If the email's domain is not a free-mail domain (list in `config/intake.yaml`: gmail.com, yahoo.com, outlook.com, hotmail.com, aol.com, proton.me, icloud.com, mail.ru, yandex.ru, qq.com, 163.com) and the company has no domain, use the email's domain as `domain` with confidence 0.5 and add `domain_from_email` to `needs`.
4. **Phone.** Parse with `phonenumbers` using the row's country as the region hint; store E.164 as `contact_point(kind='phone')`; if parsing fails keep the raw text with `confidence=0.3`.
5. **Country.** Normalize to the stored format found in M9.4's inspection (section 4.4). Create `buyerintel/resolve/countries.py::normalize_country(text) -> str | None` backed by a built-in table of ISO names plus common aliases (UK, USA, U.S.A., Holland, Deutschland, Turkiye, Czechia, South Korea, Korea Republic, Russian Federation, UAE, Viet Nam, Cote d'Ivoire). Unknown values are stored raw and flagged `country_unrecognized` in `needs`.
6. **Person.** If `person_name` is given, create `person(company_id, full_name, title, title_normalized, seniority, is_decision_maker, confidence=0.7)` using the existing title normalizer in `enrich/people/` (grep for `seniority` to find it; do not write a second one) and, when an email is on the same row, attach it to the person as `contact_point(owner_type='person')`.
7. **Everything else** (`extra`, unmapped columns) goes to `company.attributes` as `{source_label: {column: value}}` and also stays in `source_record.raw_json` exactly as received.

### 5.3 Matching and merging

For each row, find an existing company in this order and stop at the first hit:

1. exact normalized `domain`;
2. `registry_id` or `vat_id` if present in `extra` under keys `registry_id`, `vat`, `vat_id`, `lei`;
3. an email address whose domain equals an existing company domain (non-free-mail only);
4. an E.164 phone equal to an existing company phone `contact_point`;
5. same `canonical_name` and same normalized country (or either country empty);
6. fuzzy: build `MatchKeys` for the row and for each candidate returned by `resolve/dedupe.py::find_candidates`, call `decide_pair(a, b)`; accept only if the returned decision is a 'same company' verdict (read `Decision` in `resolve/dedupe.py` to see its fields; do not assume names).

If nothing matches, create a new company. Rows that fall in the grey zone (name similarity 0.85 to 0.92, no other key) create a new company and are left for the existing `dedupe_sweep` job; never force a merge on a weak signal.

**Merge policy** (when a match is found):

| Field | Rule |
| --- | --- |
| domain, country, city, address, legal\_name, display\_name | fill only if empty |
| a conflicting non-empty value | keep the existing value; store the new one as a `company_alias` (names) or `contact_point(kind='website', confidence=0.3)` (websites) |
| contacts and people | add if not already present (same kind and value); never delete |
| tags, attributes | union |
| `confidence` | `max(existing, new)` |
| `state`, `tier`, `score` | never touched by intake |

Every created or merged company gets one `source_record(source=<label>, raw_hash=<sha256 of canonical row JSON>, raw_json=<row>, company_id, expo_edition_id)`. A row whose `raw_hash` already exists for the same `source` is counted as `skipped` (idempotency, same rule as today).

### 5.4 Richness classes and the enrichment router

After merging, compute `company.richness` with `classify_richness(company, contacts, profile_url)`:

| Class | Definition | Typical origin |
| --- | --- | --- |
| `rich` | domain AND country AND (email OR phone) | full exhibitor tables, good CSVs |
| `site_only` | domain, but no email and no phone | name plus website lists |
| `located` | no domain, but country or city or address (and name) | Google Maps, local directories |
| `name_only` | only a name (country optional) | thin exhibitor lists, plain name lists |
| `profile_link` | no domain, but a `profile_url` on a source site | exhibition profile pages |
| `url_only` | the only usable field is a URL that is not yet classified | pasted link lists |

`company.needs` is a JSON list of what is missing, drawn only from: `domain`, `domain_unverified`, `domain_from_email`, `contacts`, `country`, `country_unrecognized`, `people`, `profile_detail`. The router decides the first job:

| Class | First job | What happens next |
| --- | --- | --- |
| `rich`, `site_only` | `ENRICH_LIGHT` | then `SCORE` |
| `located` | `DOMAIN_FIND` (uses address and phone as verification hints) | success: `ENRICH_LIGHT`; failure after 2 tries: set `needs += ['domain']`, run `SCORE` on name and country only |
| `name_only` | `DOMAIN_FIND` | same as `located` |
| `profile_link` | `PROFILE_FOLLOW` | success: row is re-fed to `intake_rows` (it may now be `rich`); failure: `DOMAIN_FIND` |
| `url_only` | `URL_CLASSIFY` | company site becomes `site_only`; a directory, expo or marketplace host becomes `profile_link` or a new `source` |

Priorities: `DOMAIN_FIND` 60, `PROFILE_FOLLOW` 60, `URL_CLASSIFY` 60, `ENRICH_LIGHT` 50, `SCORE` 70, `ENRICH_DEEP` 40, `PEOPLE` 45; add 20 to any job for a company whose current `tier` is 1.

### 5.5 DOMAIN\_FIND (for thin data; exact algorithm)

File: `src/buyerintel/intake/domain_find.py::find_domain(session, company, *, search, llm, config) -> DomainResult`. Thresholds live in `config/intake.yaml` under `domain_find:` so they can be tuned without code changes.

1. **Queries** (stop early when a candidate reaches the accept threshold): `"<display_name>" <country_name> official website`; `"<display_name>" <city> <country_name>`; `"<display_name>" herbs spices` (use the `product_terms` from `ontology.py` if a product hint exists); if the legal name differs, repeat the first query with the legal name. Engine selection for each query follows section 8.3 (region routing), and the first query also runs on a second engine when one is available.
2. **Candidates.** Collect up to 8 results per query. Drop any result whose host is in `non_company_hosts`. Reduce each to its registrable domain (use the existing `domain_of` in `discover.py`).
3. **Score each candidate domain** (sum, cap 1.0): name tokens vs domain label `rapidfuzz.fuzz.partial_ratio(normalized_name, domain_label)/100 * 0.35`; result title contains at least 60 percent of the name tokens: +0.20; snippet contains the city or country name: +0.10; TLD equals the country's ccTLD (or the domain ends in `.com` with no conflicting ccTLD): +0.05; the same domain appears from two different engines or two different queries: +0.10; best rank bonus `max(0, (6 - rank)) * 0.02`, max +0.10; phone or address fragment from the intake row appears in the snippet: +0.10.
4. **Verify the top two candidates** by fetching the homepage with `enrich/fetch.py::FetchLadder(session).fetch(url)`: page `<title>` or first `<h1>` contains at least 60 percent of the name tokens: +0.15; the page text contains the row's phone digits or the address's street token: +0.20; the page mentions the legal name: +0.10. Fetch failures add nothing and do not subtract.
5. **Decision.** Accept the best candidate when its total is at least `accept` (default 0.75). If it is between `review` (default 0.55) and `accept`, ask the LLM once: `llm.complete_json(prompt, schema={'same_company': bool, 'confidence': float, 'reason': str}, task='judging', data_class='public')` with the intake row, the candidate URL, the page title and a 600-character text excerpt; accept if `same_company` is true and `confidence >= 0.7`. Below `review`, or on any LLM error, do not set the domain: store the best candidate as `contact_point(kind='website', confidence=<score>)` and set `needs += ['domain_unverified']`.
6. **On accept**: set `company.domain` and `website_url`, remove `domain` from `needs`, record `DomainResult` (score components) in the job `result`, then enqueue `ENRICH_LIGHT`.
7. **Never** accept a directory, marketplace or social host as the domain, and never overwrite an existing non-empty domain.

### 5.6 PROFILE\_FOLLOW

File: `intake/profile_follow.py::follow_profile(session, company, *, config) -> list[IntakeRow]`. It loads the company's `profile_url`, finds the `source` whose host matches (to get its recipe, section 7.5), and runs that recipe's `detail` scenario (section 7.4, scenarios D1 and D2) to extract website, emails, phones, address, products and social links. It returns one enriched `IntakeRow`, which the job passes straight to `intake_rows(..., door='A')`, so the normal merge rules apply. If no recipe exists, it uses scenario D1 (generic detail-page extraction).

## 6. The pipeline engine (shared job queue)

### 6.1 Worker

Files: `src/buyerintel/pipeline/queue.py` (enqueue, claim, complete, fail), `pipeline/worker.py` (loop), `pipeline/jobs/*.py` (one module per job type), `pipeline/registry.py` (maps `job_type` to a function). CLI: `buyerintel work [--once] [--max-jobs N] [--types A,B] [--concurrency N]`.

- **Enqueue**: `enqueue(session, job_type, *, entity_type=None, entity_id=None, payload=None, priority=50, run_after=None, dedupe_key=None, parent_id=None, run_id=None) -> int | None`. If an active job with the same `(job_type, dedupe_key)` exists, return None (the partial unique index enforces it; catch `IntegrityError` and roll back to a savepoint).
- **Claim** (single transaction, SQLite-safe): `BEGIN IMMEDIATE`; select the highest-priority `queued` row with `run_after IS NULL OR run_after <= utcnow()` ordered by `priority DESC, id ASC`; set `status='running'`, `locked_by`, `locked_at`, `started_at`, `attempts = attempts + 1`; commit. Only one worker claims a row.
- **Run**: call the registered function `fn(session, item) -> JobOutcome`, where `JobOutcome` has `result: dict`, `next_jobs: list[NextJob]`, `status: 'done'|'retry'|'dead'`. The worker enqueues `next_jobs` in the same transaction that marks the item done. Gates never enqueue directly (principle P2) except through `next_jobs`.
- **Failure**: on an exception, set `error`, and if `attempts < max_attempts` set `status='queued'` with `run_after = utcnow() + backoff` where backoff = `60 s * 4**(attempts-1)` (60 s, 4 min, 16 min); otherwise `status='dead'`. Roll back the session before updating the row. Never swallow the exception without writing it to `error` and the log.
- **Stale locks**: at worker start and every 5 minutes, any `running` item whose `locked_at` is older than 30 minutes returns to `queued` (the process died).
- **Concurrency**: default 1 worker process; `--concurrency N` runs N threads with one session each. Network jobs take a per-host semaphore using `max_concurrency` from `config/network.yaml` (default 4 overall, 1 per host). No other rate limiting is added in M9.
- **Event triggers.** The worker polls every 2 seconds when idle. The UI enqueues jobs and the worker picks them up; no other trigger exists.

### 6.2 Job catalog (exact names)

Payload keys are exact. A missing key raises `ValueError` and the job goes to `dead` with a clear error.

| job\_type | entity | payload | What it does | Next jobs |
| --- | --- | --- | --- | --- |
| `SOURCE_SEED` | none | \`{kind: 'expo' | 'directory' | 'association', country?: str, query?: str}\` |
| `SOURCE_PROBE` | source | `{}` | Fetches the source URL, classifies its type, finds the list page and the detection report (section 7.3) | `MINE_SOURCE` if a list was found, else marks source `dormant` |
| `EXPO_REFRESH` | expo | `{}` | Re-checks dates, edition and exhibitor-list URL of one expo (section 7.6) | `MINE_SOURCE` when a new edition or changed list appears |
| `MINE_SOURCE` | source | `{expo_id?: int, year?: int}` | Runs the scenario ladder, writes a `scrape_run`, passes rows to `intake_rows(door='A')` | enrichment jobs through intake |
| `SEARCH_RUN` | none | `{query: str, engines?: [str], country?: str, language?: str, query_type?: str}` | Door B: runs one query on the routed engines, classifies results (section 8.5) | intake for companies; `SOURCE_PROBE` for directories, expos and associations |
| `IMPORT_FILE` | import\_batch | `{}` | Door C: parses the file with the stored mapping and calls intake in chunks of 500 rows (section 9) | enrichment jobs through intake |
| `URL_CLASSIFY` | company | `{}` | Classifies the company's only URL | `ENRICH_LIGHT` or `PROFILE_FOLLOW` or a new `source` |
| `PROFILE_FOLLOW` | company | `{}` | Section 5.6 | `ENRICH_LIGHT` or `DOMAIN_FIND` |
| `DOMAIN_FIND` | company | `{}` | Section 5.5 | `ENRICH_LIGHT` or `SCORE` |
| `ENRICH_LIGHT` | company | `{}` | EnrichEngine stages s0, s1, s2 (normalize, pre-score, website crawl and extraction, contacts) | `SCORE` |
| `SCORE` | company | `{reason?: str}` | Runs the existing rule chain for one company (reuse the code behind `buyerintel score-run`; read `score_run` in `cli.py` and `score/rules.py`, then wrap it; do not copy weights) and writes `score_run` and `company.tier` | `ENRICH_DEEP` for tiers 1 to 3 that still lack deep data; `PEOPLE` for tiers 1 and 2 |
| `ENRICH_DEEP` | company | `{}` | EnrichEngine stages s3, s4, s6 | `SCORE` again if new evidence changed the profile text |
| `PEOPLE` | company | `{deep: bool}` | `enrich/people/discovery.py::discover_people(session, search, company, llm=..., config=..., deep=...)`; deep is true for tier 1 | `SCORE` (people count is a scoring signal) and `PAID_GATE` for tier 1 |
| `PAID_GATE` | company | `{}` | Existing stage s7 logic and budget checks, unchanged | none |

### 6.3 Fixing the people deadlock and tier dependency

The order for a company is now: `ENRICH_LIGHT` (cheap, no tier needed) then `SCORE` (assigns the tier from what light enrichment found) then `ENRICH_DEEP` and `PEOPLE` (gated by tier). Rules:

- `PEOPLE` is enqueued only by `SCORE`, only when `tier in (1, 2)`; the tier is guaranteed set at that point. Tier 3 or no tier: `company_stage(people)` becomes `skipped` with detail `tier 3`.
- Whenever a `SCORE` job changes a company's tier, it enqueues the stages the new tier unlocks and that are not `done` (a promoted company re-enters the queue; this is what the old design could not do).
- `EnrichEngine` stays as a library of stage functions. Its `run()` queue loop is no longer called by the scheduler or the UI. Keep it for the CLI `buyerintel enrich` command until M9.8, but make `_stage_s5` return `{'stop': False, 'skipped': ...}` only for tier 3, and never mark a company complete while `company_stage(people)` is pending.
- Test (`tests/test_pipeline_tier_flow.py`): a company with no tier goes light, then score assigns Tier 1, then a `PEOPLE` job is created and runs with a fake search router. Then the same company is re-scored to Tier 3 and no further jobs appear.

### 6.4 Scheduler's new role (task M9.4.5)

The 8 cron jobs in `config/schedules.yaml` remain, but their tasks (`sched/tasks.py`) only enqueue work. Replace `enrich_queue` with `pipeline_sweep` (enqueues `ENRICH_LIGHT`/`SCORE`/`PEOPLE` for companies whose `company_stage` rows are pending, capped at 500 per run) and replace `expo_refresh` with a task that enqueues one `EXPO_REFRESH` per expo whose `next_check_at <= now` (section 7.6). Add `source_refresh` (weekly) enqueueing `MINE_SOURCE` for active sources whose `next_check_at <= now`. Cron times stay in UTC but the UI shows Cairo time (section 10). `run_job` in `sched/runner.py` gets exponential backoff and a final `session.rollback()` after a failed last attempt (bug B6).

## 7. Door A: websites (scraping scenarios)

Goal: given any website that lists companies, extract one `IntakeRow` per company with as many fields as the site offers, without a human writing selectors, and explain every failure. Code lives in `src/buyerintel/sources/` (new package); reuse `exhibitors/auto.py` and `exhibitors/dynamic.py` instead of rewriting them (task M9.3.1 moves their public functions behind the scenario interface in 7.4 without changing behavior; their existing tests must stay green).

### 7.1 Source types

| Kind | Examples of what it is | Typical list-page signals | Typical data per company |
| --- | --- | --- | --- |
| `expo` | trade fair exhibitor lists | URL contains exhibitor, aussteller, exposant, participants, catalogue, directory; cards or table; booth or hall numbers | name, country, booth, profile link, sometimes website |
| `directory` | business dictionaries, B2B directories | URL contains company, companies, supplier, suppliers, manufacturers, yellow, listing; category and country filters; pagination | name, address, phone, website, category, profile link |
| `association` | trade associations, federations | URL contains members, membership, member-list, our-members | name, country, website, sometimes contact person |
| `chamber` | chambers of commerce, export councils | members, member directory, register | name, address, sector, website |
| `marketplace` | B2B marketplaces | product listing then supplier page; heavy JavaScript | supplier name, country, product list, profile link |
| `other` | company lists on news or government pages, PDF catalogs | tables, lists, PDF links | name, sometimes website |

### 7.2 SOURCE\_SEED: finding sources automatically

The registry (`source`, `expo`, `expo_edition` tables) is filled by five methods. All of them end with the same upsert function `sources/registry.py::upsert_source(session, url, kind=None, name=None, country=None, discovered_via=...) -> Source` which normalizes the URL (strip tracking parameters and fragments, lowercase host, keep path) and enforces the unique URL index.

1. **Existing knowledge.** Migration `0005_seed_sources` (data migration, executed once by `buyerintel sources-seed`) creates one `expo` row per file stem in `config/expo_maps/` (excluding `_generic`) with `status='unknown'` and no URL. Then a `SEARCH_RUN` per expo name finds its official site (query `<expo name> official site exhibitors`, class `expo_page`), the top verified result becomes the `source` and sets `expo.website`. Verification: the page must load (HTTP 200 through `FetchLadder`) and its title or h1 must contain at least half of the expo name's tokens. Unverified names stay `status='unknown'`; never write a URL from memory.
2. **Search-driven.** `SOURCE_SEED` with `kind` runs `search/planner.py` queries of purpose `find_sources` (section 8.4) such as `<product term> trade fair exhibitors <year>`, `<country> herbs spices association members`, `<country> chamber of commerce members food importers`, `<product term> suppliers directory`. Result classes `expo_page`, `directory_listing` and `association_page` (section 8.5) become sources via `upsert_source(..., discovered_via='search')`.
3. **Link harvesting.** After each successful `MINE_SOURCE`, collect external links on the mined pages whose anchor text or URL contains partners, members, exhibitors, associations, sponsors, directory. Add up to 20 per mined source as `discovered_via='link'` with `status='new'`; they are probed once and dropped (`disabled`) if no list is found.
4. **Calendar sweeps.** `SOURCE_SEED` with `kind='expo'` and no query runs one query per target country and product family each quarter and keeps only classes `expo_page`. This is how new fairs appear without anyone editing a YAML file.
5. **Manual.** The UI Sources page (section 10) has a field to paste one URL or a list of URLs. They are upserted with `discovered_via='manual'` and probed immediately.

### 7.3 SOURCE\_PROBE

File: `sources/probe.py::probe_source(session, source) -> ProbeReport`. Steps:

1. Fetch the URL with `FetchLadder(session).fetch(url)` (section 7.8). Record `rung` and `from_cache`.
2. Classify the page kind using signals from 7.1 plus the page text (rules in `config/sources.yaml` under `classify:`, keyword lists per kind). Store the result in `source.kind` only if it was `other`/unset.
3. Find the list page: `exhibitors/auto.py::find_list_pages(html, url)` (read its docstring first). If the start page is not a list, follow up to 3 candidate list pages and keep the best (most rows from the scenario ladder in dry-run mode).
4. Run the scenario ladder (7.4) in **dry-run mode** (no intake) with `max_pages=2` and store a `scrape_run` with `sample`.
5. Decide: rows found at least `min_rows` (config `sources.yaml`, default 5) means `status='active'`, `next_check_at = now + 7 days`, and enqueue `MINE_SOURCE`; fewer rows means `status='dormant'`, `fail_count += 1`, `next_check_at = now + 30 days`, with the `error_class` from 7.7 stored in `notes`. After 3 failed probes, `status='failing'`.

### 7.4 The scenario ladder

Interface (file `sources/scenarios.py`):

```python
@dataclass
class ScenarioResult:
    ok: bool
    rows: list[IntakeRow]
    pages: int
    notes: list[str]            # human-readable, shown in the run inspector
    error_class: str | None     # see 7.7
    http_status: int | None = None

class Scenario(Protocol):
    id: str                     # 'L1', 'L2', ... 'D1'
    def applies(self, ctx: PageContext) -> float: ...   # 0.0 to 1.0 detection score
    def run(self, ctx: PageContext, *, max_pages: int) -> ScenarioResult: ...
```

`PageContext` carries: `url`, `html`, `selector` (a scrapling `Selector` built from the HTML, class `scrapling.parser.Selector`), `fetch(url) -> str`, `render(url, *, actions) -> RenderResult` (browser rung; section 7.8), `recipe` (dict or None), `seen` (set of normalized names for de-duplication). The ladder computes `applies()` for every scenario, runs them in descending score order (cheap, HTTP-only scenarios first when scores tie), stops at the first scenario that returns at least `min_rows` rows, and writes every attempt to `scrape_run.attempts`. A recipe's `scenarios:` list overrides the order. If all fail, the report is `ok=False` with the best partial result kept in `sample`.

**List-page scenarios.** Each row below is one class in `sources/scenarios.py`. Existing code in `exhibitors/auto.py` that implements the scenario is named; build on it.

| ID | Scenario | Detect when | Extraction (all selectors come from fixtures, rule R3) | Stop when |
| --- | --- | --- | --- | --- |
| L1 | Static table | at least one `<table>` with 5 or more body rows and a header cell matching name/company/exhibitor | map header cells to fields with the same role detector as Door C (section 9.3); one row per `<tr>` | all rows read |
| L2 | Static cards | `Selector.find_similar()` on the first card candidate yields 8 or more similar elements, each containing a link or heading | existing `exhibitors_from_cards`; name from the heading, profile link from the first `<a>`, text blocks scanned for country, booth, website | all cards read |
| L3 | Plain list | `<ul>/<ol>` with 8 or more `<li>` of short text and links | `<li>` text is the name; link is the profile | all items read |
| L4 | Embedded JSON-LD or state JSON | `<script type="application/ld+json">` with Organization or ItemList entries; or `<script id="__NEXT_DATA__">`; or an assignment such as `window.__INITIAL_STATE__ =` | existing `exhibitors_from_json`; walk the JSON, collect objects that have a name-like key and at least one of url, website, address, country | all objects read |
| L5 | Paginated by link or parameter | a rel=next link, a link whose text is Next/Weiter/Suivant/Siguiente or a number series, or a query parameter named page, p, pg, offset, start | follow with `max_pages` (config `sources.yaml`, default 50 for active mining, 2 for probes), run L1 to L4 on each page; existing `param_variants` generates parameter URLs; stop on a page with zero new names or a repeated page hash | no new names |
| L6 | Alphabet or category index | a row of single letters A to Z (or 0-9) as links, or a list of category links, each leading to sub-lists | visit every letter or category link, run L1 to L5 on each | all visited |
| L7 | Infinite scroll or Load more | the HTML shows fewer than 10 candidates but the page has a button whose text matches load more/show more/mehr/voir plus, or the scrolled DOM grows | browser rung with `page_action` that scrolls to the bottom and clicks the button until the item count stops growing for 2 rounds or `max_scroll_rounds` (default 40) | count stable |
| L8 | XHR/JSON API behind the page | the page is a JavaScript shell (visible text under 500 characters, many scripts) or L7 found a growing DOM | existing `exhibitors/dynamic.py` capture: attach `page.on('response')` in `page_action`, collect JSON responses whose body is a list or has a list of 10 or more objects; existing `exhibitors_from_payload_json` maps them; then **replay** the captured request URL through `Fetcher.get` with `params` to page through the API without the browser when possible (record the URL template in the learned recipe) | API exhausted |
| L9 | Filter iteration | a form or links with country/category/industry filters and a result cap per query (a notice such as showing first 100) | iterate the filter values one at a time (country first), run L1 to L8 per value, union the rows | all values done |
| L10 | Sitemap-driven profiles | `sitemap.xml` (linked in `robots.txt` text or at `/sitemap.xml`) or a sitemap index contains 20 or more URLs containing company, exhibitor, member, profile, supplier | collect the profile URLs, create one thin `IntakeRow(name=<slug title>, profile_url=...)` per URL (so the router sends them to PROFILE\_FOLLOW), up to `max_profiles` (default 5000 per run) | all URLs listed |
| L11 | Downloadable list | a link to `.xlsx`, `.xls`, `.csv`, or a PDF whose text contains Exhibitor/Member/Directory | download (cap 25 MB), hand `.csv`/`.xlsx` to Door C's parser (section 9) with label `file-link:<host>`; for PDF extract text with the tools already installed (check `pdftotext`/`pypdf` availability first; if none, mark `unverified` and skip) | file parsed |
| L12 | Embedded third-party exhibitor platform | existing `detect_embeds(html)` finds an iframe or script from a known exhibitor-list vendor | existing `auto_mine_expo` already handles embeds; keep that behavior and report the embed host in `notes` | list read |
| L13 | Shadow DOM or iframe content | cards exist only inside shadow roots or an iframe | browser rung with `pierce_shadow=True`; for an iframe, take its `src` and run the ladder on that URL | rows read |

**Detail-page scenarios** (used by PROFILE\_FOLLOW and when a list row has only a profile link):

| ID | Scenario | Extraction |
| --- | --- | --- |
| D1 | Generic profile page | website: the first external link (host different from the source host and not in `non_company_hosts`) inside a block whose text or attribute contains website, web, homepage, url, www; or a link whose anchor text is a bare domain. Emails: `mailto:` links and regex over text. Phones: `tel:` links and `phonenumbers.PhoneNumberMatcher` over text with the country hint. Address: the element after an icon or label matching address/anschrift/adresse/location, or JSON-LD `PostalAddress`. Products: lists under headings matching products/categories/range. Socials: links to linkedin.com, facebook.com, instagram.com, x.com, youtube.com, tiktok.com |
| D2 | Detail page with JSON-LD | read `Organization`/`LocalBusiness` first (name, url, telephone, email, address, sameAs), fall back to D1 for the rest |
| D3 | Detail page loaded by XHR | browser rung, capture JSON as in L8, map the object with the same field detector |

Rules for all scenarios: never follow a link to a different host except in L11 and L12; never fetch more than `max_pages`; strip tracking query strings; resolve relative links with `Selector.urljoin`; store the row's page as `source_url`; keep the original cell text of unmapped fields in `extra`.

### 7.5 Site recipes and learning

Optional file `config/sites/<host>.yaml` (host with dots replaced by underscores, for example `example_com.yaml`):

```yaml
host: example.com            # required
kind: expo                   # expo|directory|association|chamber|marketplace|other
verified_on: 2026-11-23      # REQUIRED; a recipe without it is ignored
fixture: tests/fixtures/sites/example_com/list_page_1.html   # REQUIRED
list_url: https://example.com/exhibitors
scenarios: [L5, L2]          # optional: force order
item_selector: 'div.exhibitor-card'
fields:                      # CSS selectors relative to one item
  name: 'h3 a'
  profile_link: 'h3 a::attr(href)'
  country: '.country'
  booth: '.booth'
pagination: {type: param, param: page, start: 1, max_pages: 80}
api: {url_template: 'https://example.com/api/exhibitors?page={page}', method: GET, rows_path: 'data.items'}
detail: {website: 'a.website::attr(href)', email: 'a[href^=mailto]::attr(href)'}
notes: free text
```

Rules: (1) a recipe is written only from a saved fixture and must pass `tests/test_recipes.py`, which loads every recipe, runs its scenario on its fixture and asserts at least 5 rows with names; (2) recipes are data, so adding one never needs Python changes; (3) the `::attr(name)` suffix syntax is scrapling's CSS extension; verify with `inspect` and one fixture test before using it in a recipe.

**Learning.** When the ladder succeeds on a source without a recipe, write `config/sites/_learned/<host>.yaml` containing only the winning scenario ID, its parameters (pagination type and parameter, API URL template, scroll rounds) and `learned_on`. Next run tries that scenario first. If a learned scenario returns less than half of `source.last_rows`, delete the learned file and fall back to the full ladder. Learned files are never edited by hand.

### 7.6 Expo registry and EXPO\_REFRESH

The expo list updates itself like this (this replaces the broken monthly `expo_refresh`):

1. `sources-seed` and `SOURCE_SEED` fill `expo` rows (7.2). One expo can have many editions; one edition is one year.
2. `EXPO_REFRESH` for an expo: fetch `expo.website`, extract dates and edition years (JSON-LD `Event` `startDate`/`endDate` first; otherwise date patterns near the words 'dates', 'when', or a year in the page title; accept only dates in the range today minus 1 year to today plus 3 years), venue and city, and the exhibitor-list URL (via `find_list_pages`). Update `expo`, create or update the `expo_edition` for each year found, set `expo.status` to `upcoming` when `next_start >= today` else `past`.
3. Schedule: `next_check_at` is 7 days ahead when `next_start` is within 120 days (lists fill up before a show), 30 days when later, 90 days for `past`. A change (new edition year, new exhibitor-list URL, or `exhibitor_count` up at least 10 percent compared with `expo_edition.exhibitor_count`) enqueues `MINE_SOURCE` with `{expo_id, year}`.
4. `MINE_SOURCE` writes `expo_edition.exhibitor_count`, `mined_at`, `expo.last_mined_at`, `rows_last`, and passes `expo=(expo.name, year)` to intake so appearances are recorded. Overlaps between expos and editions are handled by intake's matching, so a company that exhibits at three fairs is one company with three appearances.
5. The old `ingest_expo` CLI command and `connectors/expos.py` stay for manual files, but `sched/tasks.py::expo_refresh` is deleted (replaced in M9.4.5).

### 7.7 Run inspector and error classes

Every `MINE_SOURCE`, `SOURCE_PROBE` and PROFILE\_FOLLOW batch writes a `scrape_run`. The class decision table (first match wins):

| error\_class | Condition |
| --- | --- |
| `network` | DNS failure, connection error, TLS error |
| `timeout` | request or browser timeout |
| `blocked` | HTTP 401/403/429/503, or a challenge page matched by the existing marker list in `enrich/fetch.py`, on the last rung tried |
| `needs_js` | static fetch returned a JavaScript shell (visible text under 500 characters) and the browser rung is unavailable or also failed |
| `no_list` | the page loaded fine but no scenario scored above 0.2 in `applies()` |
| `parse_empty` | at least one scenario applied but every run returned fewer than `min_rows` rows |
| `unknown` | anything else (always include the exception text in `notes`) |

The UI (section 10.4) shows, per source: status, last run time, rows found, the strategy that won, the class and the human-readable notes of the last run, and a button that re-runs the probe. Nightly `buyerintel canary` re-runs every recipe against its saved fixture (offline, must always pass) and, when online, re-probes up to 3 active sources and reports any whose rows dropped under half of `last_rows`. Canary failures are listed on the System page.

### 7.8 Fetching: which rung to use and how

Use the existing `enrich/fetch.py::FetchLadder(session).fetch(url) -> FetchResult(url, html, rung, from_cache)` for all page loads. Do not add a second fetcher. Its rungs (read the file to confirm before editing): rung 1 is a plain httpx GET with a clear User-Agent (always on); rung 2 is scrapling Fetcher.get (curl\_cffi impersonation, on by default); rung 3 is scrapling StealthyFetcher.fetch(url, headless=True, network\_idle=True), a real browser (on by default); rung 4 is botasaurus (off, and botasaurus is not an installed dependency); rung 5 is FlareSolverr (off; it also needs its flag in config/engines.yaml); rung 6 is a CAPTCHA solver (off; same). The on/off switches are the ladder keys in config/enrich.yaml. IMPORTANT: a rung runs only after the previous rung raised BlockedError (status 403, 429 or 503, or a challenge page). A page that answers 200 with an empty JavaScript shell never reaches rung 3, which is a main reason JavaScript-rendered exhibitor lists come back empty today. Section 11 task M9.3.3 fixes this. Pages are cached 7 days in `search_cache`. Changes allowed in M9.3:

- Rung 2 (not rung 1, which stays plain httpx) may be tuned to use `scrapling.fetchers.Fetcher.get(url, impersonate=<value accepted by curl_cffi 0.17.0; check with inspect>, stealthy_headers=True, timeout=30, follow_redirects=True)`.
- The browser rung uses `scrapling.fetchers.StealthyFetcher.fetch(url, headless=True, network_idle=True, disable_resources=<bool>, wait_selector=<selector or None>, page_action=<callable>, timeout=90000)`. Never pass `solve_cloudflare=True` unless `engines.yaml` has `escalation.solve_cloudflare: true` (new key, default false; add a DECISIONS row).
- `render(url, *, actions)` in `PageContext` wraps that call, returns `RenderResult(html, json_payloads, final_url)`, and implements the scroll and click loops in `page_action` (the callable receives a Playwright page; its API is Playwright's, version 1.65.2; check method names with `inspect` before use).
- If no browser is installed (`exhibitors/dynamic.py::scrapling_available()` is false), scenarios that need it return `error_class='needs_js'` with the note `browser unavailable; run: uv run scrapling install` after you verify that this is the correct command for 0.5.1 (`uv run scrapling --help`).

## 8. Door B: search engines

Code lives in `src/buyerintel/search/`. Keep `SearchRouter` and its cache, health decay and cooldown. Add adapters, region routing, a query planner, a result classifier and a self-test.

### 8.1 Adapter contract

```python
@dataclass
class EngineQuery:
    text: str
    engine_hint: list[str] = field(default_factory=list)
    country: str | None = None       # ISO-3 or stored format
    language: str | None = None      # 'en', 'zh', 'ru', 'ko', 'ja', ...
    purpose: str = 'find_companies'  # find_companies|find_sources|find_domain|find_people|maps
    max_results: int = 10

class EngineAdapter(Protocol):
    name: str
    def search(self, q: EngineQuery) -> list[SearchResult]: ...   # raises EngineError
    def selftest(self) -> SelftestResult: ...
```

`SearchResult` gains optional fields `rank: int`, `display_url: str`, `extra: dict` (maps results store name, address, phone, website, rating, category there). Adding fields must not break existing code: give them defaults. NAME CLASH WARNING: search/querygen.py already defines SearchQuery (fields text, language, query\_type, engines) and QueryPlan, which SearchRouter.search uses today. Do not redefine, rename or edit them. EngineQuery above is a new, separate class used by adapters; it may hold an existing SearchQuery as a field if convenient. Each adapter lives in `search/adapters/<engine>.py` and is registered in a dict `ADAPTERS` in `search/adapters/__init__.py`; keep the old `ADAPTERS` name in `search/router.py` as an import so existing tests keep working (monkeypatching by name in tests must still work).

### 8.2 Engines and how to use each

Method order for every engine: official API if a key exists in `secrets`, then light HTTP (`Fetcher.get`), then the browser rung (`StealthyFetcher.fetch`). Parsers are written from saved fixtures only (R3). Until a fixture exists, the adapter is registered with `enabled: false` in `engines.yaml` and its status in the UI is `unverified`.

| Engine | Best for | Access method | Notes |
| --- | --- | --- | --- |
| duckduckgo | fast general search, first choice for English | existing `ddgs` adapter; add the `region` argument per country | keep as is; `ddgs` 9.16.1 |
| google | operators (site:, intitle:, quotes), broadest index | (1) Programmable Search API (existing adapter; free quota is about 100 queries per day; needs `google_cse_api_key` and `google_cse_id`); (2) fallback HTML via browser rung | the HTML fallback often meets consent pages and CAPTCHAs: treat any such page as a failure, never retry more than once |
| google\_maps | local businesses with address, phone, website | browser rung: open the maps search URL for `<query> in <city or country>`, scroll the results feed with `page_action` until stable, parse cards (name, category, rating, address, phone, website) | start with a fixture; parsing must tolerate missing fields; yields `IntakeRow` directly (class `located` or `rich`). Also implement the free fallback in 8.6 |
| bing | redundancy and different ranking | HTML via `Fetcher.get`, then browser rung | the official Bing Web Search API has been retired by Microsoft; verify this and do not build against it |
| brave | independent index | optional API (if `brave_api_key` exists in secrets; verify endpoint and header name from Brave's current documentation before coding), else HTML |  |
| yandex | Russia, CIS, Turkey | HTML via browser rung (`text=` query, `lr` region parameter); CAPTCHA pages are frequent: classify as `blocked` and let health decay move on | write the query in Russian for RUS and in Turkish for TUR |
| baidu | China | HTML via `Fetcher.get` or browser rung; result links are Baidu redirect URLs: resolve them with `Fetcher.get(url, follow_redirects=True)` and use the final response URL | queries must be in Chinese (8.4) |
| naver | Korea | HTML via browser rung; query in Korean |  |
| yahoo\_japan | Japan | HTML via `Fetcher.get`; query in Japanese |  |
| searxng | optional meta-search | existing adapter | stays disabled by default |
| sogou | China (second) | none | stays disabled |

### 8.3 Region routing

Add a `routing:` block to `config/engines.yaml` and make `SearchRouter._engine_order` read it instead of its hard-coded dict. Default content (country codes in the stored format; adjust after the check in section 4.4):

```yaml
routing:
  default:   [duckduckgo, google, bing, brave]
  CHN:       [baidu, bing, duckduckgo]
  RUS:       [yandex, google, duckduckgo]
  BLR:       [yandex, google, duckduckgo]
  KAZ:       [yandex, google, duckduckgo]
  TUR:       [google, yandex, duckduckgo]
  KOR:       [naver, google, duckduckgo]
  JPN:       [yahoo_japan, google, duckduckgo]
  purposes:
    maps:          [google_maps, osm]
    find_sources:  [google, duckduckgo, bing]
    find_domain:   [duckduckgo, google, bing]
```

Engines that are disabled, unverified or in cooldown are skipped. For `find_domain` and `find_sources` the router runs at least two engines when available and merges results by normalized URL, recording every engine that returned a URL in `SearchResult.extra['engines']`.

### 8.4 Query planning

File `search/planner.py::plan_queries(*, country, product_terms, purpose, languages=None) -> list[EngineQuery]`. It generalizes `discover.country_queries` (keep that function working; delegate to it for English role words).

- **Role words** (English): importer, distributor, wholesaler, buyer, purchasing, trader, packer, processor, manufacturer of herbal tea, private label; sourcing contexts for source finding: exhibitors, members, directory, suppliers list, trade fair.
- **Product terms**: from `ontology.py` common names and Latin names (use `load_index`/`resolve_term` to read them; do not hard-code product lists. Also reuse the existing functions in search/querygen.py, product\_terms(session, product\_name, max\_languages=16) and company\_name\_variants(name, domain=None, city=None), wherever they fit; do not duplicate them).
- **Languages**: for the countries in `routing` with non-English engines, translate role words and product terms with `search/translate.py` (it is untested today: task M9.5.2 first writes tests for it, then uses it; translations are cached in `llm_cache`). Always keep the English query as well.
- **Operators per engine** (table in `config/engines.yaml` under `operators:`): quotes supported by all; `site:` by google, bing, duckduckgo, brave, yandex; `intitle:` by google, bing; unsupported operators are dropped silently by the planner, never sent.
- **Budget**: `config/engines.yaml` `budgets:` gives a maximum number of queries per engine per day (defaults: google 90 when API is used, others 200) and per run (default 60). The planner orders queries by expected yield (role word frequency in already-found companies) and stops at the budget. `search_cache` prevents repeating a query inside its TTL.

### 8.5 Result classifier

File `search/classify.py::classify_result(result, *, config) -> ResultClass`. First match wins; rules and host lists live in `config/intake.yaml` and `config/sources.yaml`:

| Class | Rule | Routed to |
| --- | --- | --- |
| `social_profile` | host is a social network | attach as `contact_point(kind='social')` only if the profile name matches an existing company in the same run; otherwise dropped |
| `marketplace_listing` | host in `marketplace_hosts` | `IntakeRow(profile_url=...)` (class `profile_link`) |
| `expo_page` | URL path or title matches exhibitor, aussteller, exposant, trade fair, expo, messe, salon, show | `upsert_source(kind='expo')`, `SOURCE_PROBE` |
| `association_page` | members, membership, association, federation, council, chamber | `upsert_source(kind='association')`, `SOURCE_PROBE` |
| `directory_listing` | directory, suppliers, manufacturers, companies list, yellow pages, supplier database | `upsert_source(kind='directory')`, `SOURCE_PROBE` |
| `pdf_document` | URL ends in .pdf | dropped (counted) unless the title contains exhibitor/member list, then `source` with kind `other` |
| `article_news` | host in `news_hosts` or the URL has a date path segment | dropped (counted) |
| `company_site` | none of the above, and the page host is not in `non_company_hosts` | `IntakeRow(name=<cleaned title>, website=<url>)` with `extra['name_guess']=True` |
| `junk` | search engine, translation, cache, maps links, login or shopping URLs | dropped |

When two or more rules match with similar strength and the result is not obviously a company site, a single LLM call may classify up to 10 results at once (`llm.complete_json`, `task='judging'`, `data_class='public'`); if it fails, use `company_site` only when the host looks like a company (short host, home page or an about/contact path) else `junk`. A `company_site` row with `name_guess` is corrected by `ENRICH_LIGHT` from the site's `og:site_name`, then `<title>` and legal-name patterns; set `display_name` there and add the guessed name as an alias.

The classification counts of every `SEARCH_RUN` are stored in `search_run.classified` so the UI can show, for example, 'Google: 9 results: 3 company sites, 2 directories, 1 expo page, 3 junk'.

### 8.6 Maps and local discovery

Purpose `maps` combines two adapters, with the free one as the always-available default:

1. `osm` (new adapter, free, no key): query the Overpass API and Nominatim with `httpx`. Follow their usage rules (identify with the `user_agent` in `engines.yaml` politeness, at most 1 request per second, cache results in `search_cache`). Use Nominatim to resolve the country or city to an area, then an Overpass query for features with tag `website` or `contact:website` or `phone` and tags indicating wholesale, food, herbs, spices, tea or health products (the implementer must read the current OSM tag documentation and save a real response as a fixture before choosing tags; tag lists are not given here to avoid guessing). Each element becomes an `IntakeRow` with name, address (from `addr:*` tags), phone, website and city.
2. `google_maps` (section 8.2) as an optional higher-coverage source.

### 8.7 Health, escalation and self-test

- Keep health decay and cooldown (`COOLDOWN_SECONDS`, `HEALTH_DECAY`, `HEALTH_RECOVER`, `MIN_HEALTH` in `search/router.py`).
- `_escalate` today returns an empty list after a FlareSolverr fetch. Either implement HTML parsing for it through the same parser as the engine's browser method, or delete the dead branch and its tests (decide and log in DECISIONS). It must never silently return an empty success.
- `buyerintel search-selftest [--engine X]` runs one fixed harmless query per enabled engine (it is a new command, separate from the existing search-test, which routes one query you type), reports `ok`, `blocked`, `parse_failed` or `unverified` with the reason, and writes a `search_run` per engine. The UI System page shows the last result per engine.
- Adapter tests: for each adapter, a fixture file `tests/fixtures/search/<engine>_<case>.html` (or `.json`) and a test asserting at least 5 results with non-empty title and URL. Parsers must never use positional indexing on unknown pages; use selectors from the fixture and tolerate absent fields.

## 9. Door C: CSV and Excel files chosen by the user

Code lives in `src/buyerintel/imports/` (new package). It replaces the need for a hand-written mapping file. The old `connectors/importer.py::import_workbook` and `config/expo_maps/*.yaml` keep working: when the user (or CLI) supplies a mapping YAML it wins over detection, so nothing that exists today breaks.

### 9.1 Flow

1. The user selects a file in the UI Import page (or runs `buyerintel import FILE`). The file is copied to `data/imports/<sha256-prefix>_<safe-name>` (use only the base name; reject path separators) and an `import_batch` row is created with status `parsed`.
2. `imports/reader.py` reads it (9.2). `imports/detect.py` proposes a `MappingProposal` (9.3). `imports/rows.py` converts rows to `IntakeRow` objects (9.4).
3. If the overall confidence is at least `import.auto_confirm_threshold` (config `intake.yaml`, default 0.85) and a `name` column was found, the import proceeds without a click (the owner wants no needless human steps). Otherwise the UI shows the preview (10.4) and waits for one confirmation. CLI flags: `--yes` (skip confirmation), `--dry-run` (parse and report only), `--sheet NAME`, `--label TEXT`, `--expo NAME --year YYYY`, `--mapping FILE.yaml`, `--no-enqueue`.
4. A job `IMPORT_FILE` runs `intake_rows(rows, source='csv:<filename>', door='C', batch_id=..., expo=...)` in chunks of 500 rows with a commit per chunk, so a failure keeps earlier chunks and the job can resume from `import_batch.rows_done` (add column `rows_done INTEGER DEFAULT 0` to `import_batch` in revision 0002).
5. The batch finishes with counts, a richness distribution and an error list (first 50 rows with reasons), shown in the UI and available as a downloadable CSV.

### 9.2 Reading files

- Supported: `.csv`, `.tsv`, `.txt` (delimited), `.xlsx`, `.xlsm`. Check what `connectors/importer.py::read_rows` already accepts before extending it. `.xls` is not readable with the installed libraries: show the message 'Save the file as .xlsx and try again' and do not add a dependency without a DECISIONS row.
- Text files: reuse `textio.py::read_csv_dicts` logic (encodings utf-8-sig, cp1252, latin-1; delimiter sniffing) but read raw rows (list of lists), not dicts, because the header row is not known yet. Guard against huge files: refuse over 100 MB or 500,000 rows with a clear message.
- Excel: `openpyxl.load_workbook(path, read_only=True, data_only=True)`. List all sheets with row counts. Process every sheet whose header detection (below) succeeds; each becomes one part of the batch labelled `<file>#<sheet>`. Ignore hidden sheets. Cell values are converted with `str(value).strip()`; hyperlinks in cells matter: with `read_only=False` openpyxl exposes `cell.hyperlink.target`; for sheets that have a column whose cells contain hyperlinks (check the first 20 rows), reopen that sheet in normal mode to read the link targets and store them next to the cell text as `{text, url}`. This is how profile links hidden behind company names are recovered.
- **Header row detection.** Look at the first 30 non-empty rows. For each candidate row compute: `short_ratio` = share of non-empty cells with 1 to 40 characters and no more than 4 words; `text_ratio` = share of non-empty cells that are not numbers, not emails, not URLs; `unique_ratio` = share of non-empty cells that are unique in the row; `width` = number of non-empty cells divided by the widest of the next 20 rows; and `data_below` = share of the next 10 rows whose non-empty count is at least half of `width`. Score = `0.30*short_ratio + 0.25*text_ratio + 0.15*unique_ratio + 0.15*min(width,1) + 0.15*data_below`. The best row wins if its score is at least 0.6; rows above it are title rows and are dropped (keep their text as `batch.notes`, which often contains the expo name and year). If the best row and the row below it both score at least 0.5 and the upper row has repeated or empty cells (merged group headers), join the two rows with a space to form two-line headers. Duplicate header names become `Name`, `Name_2`, `Name_3`.
- Trim fully empty rows and columns. Drop repeated header rows found inside the data.

### 9.3 Column role detection (exact algorithm)

**Roles** (the complete set; anything else is not a role): `name`, `legal_name`, `website`, `email` (multiple allowed), `phone` (multiple allowed), `country`, `city`, `address`, `person_name`, `person_title`, `booth`, `products`, `category`, `linkedin`, `social` (multiple allowed), `profile_url`, `description`, `registry_id`, `vat_id`, `ignore`.

For every column and every role compute three evidence scores, then combine:

1. **Header evidence `h`.** Normalize the header (lowercase, strip accents, replace punctuation with spaces, collapse spaces). Exact match with an alias in `config/intake.yaml: column_aliases.<role>` gives 1.0; all tokens of an alias contained in the header gives 0.85; `rapidfuzz.fuzz.token_set_ratio >= 88` against an alias gives 0.70; otherwise 0. The starter alias lists are in section 13.5 and are meant to be extended by editing the YAML, not the code.
2. **Value evidence `v`** from up to 200 non-empty sample values of the column (the first 100 and 100 evenly spaced): `email` when at least 60 percent match `email_validator` syntax: 0.95; `website` when at least 60 percent look like a host or URL and their hosts are mostly not in `non_company_hosts`: 0.90; `linkedin` when the hosts contain linkedin.com: 0.95; `social` when the hosts are other social networks: 0.90; `profile_url` when at least 60 percent are URLs and at least 80 percent of them share one host that is not the company's own (the same host in nearly every row means it is the source site): 0.85; `phone` when at least 60 percent parse with `phonenumbers` (region hint: the column's country values if present, else none) and have 7 or more digits: 0.90 (a column of plain integers shorter than 7 digits is never a phone); `country` when at least 60 percent normalize with `resolve/countries.py::normalize_country`: 0.90; `booth` when at least 60 percent match `^[A-Za-z]{0,3}\s?[-/]?\s?\d{1,4}[A-Za-z]?$` or contain hall/stand/booth/halle: 0.70; `person_title` when at least 40 percent match the title lexicon used by `enrich/people/` (grep for the seniority or title word lists); `name` when the column is text, at least 90 percent non-empty and at least 90 percent unique, average length 3 to 60: 0.60.
3. **Position evidence `p`**: +0.15 to the `name` role for the first text column with uniqueness above 0.9.
4. **Combined score** = `min(1.0, max(h, v) + 0.10*min(h, v) + p)`.
5. **Assignment.** Sort all (column, role) pairs by score descending. Assign greedily; a role other than `email`, `phone`, `social` can be taken by one column only; each column takes one role. Accept only scores at or above 0.60. Unassigned columns are `unmapped` and preserved in `extra`.
6. **LLM fallback** (only when needed): if no `name` role was accepted, or an unassigned column with at least 3 non-empty values has two roles within 0.10 of each other, make ONE call `llm.complete_json(prompt, schema={'columns': {'<header>': '<role or ignore>'}}, task='bulk_extraction', data_class='public')`. Send only the header and up to 5 masked sample values per ambiguous column. Masking: cut each value at 24 characters, replace every digit with 9, and replace an email's local part with x. Accept an LLM role only if the role name is in the list above and the same value evidence does not contradict it (for example, never accept `email` for a column with no `@`). Method is recorded as `llm`.
7. **Memo.** `signature = sha256(sorted(normalized headers))`. If `column_mapping_memo` has this signature, validate it against the new sample (every mapped role's value evidence must still reach at least 0.5, where it applied) and use it with method `memo`. A mapping the user edits in the preview is saved to the memo with `times_used += 1`.
8. **Confidence** of the proposal: the mean of the accepted scores of the roles `name`, `website`, `country`, `email` that exist, with a `name` score under 0.6 forcing the overall confidence to 0.
9. The result is a `MappingProposal` that is stored in `import_batch.mapping` as `{column: {role, score, method}}` plus `unmapped` and `warnings`.

### 9.4 Row conversion rules

- Mixed contact cells (a column named Contact that holds emails, phones and URLs): split each cell on `;`, `,`, `/`, newlines and whitespace; classify every piece by value (email, phone, URL) and route it to the matching field.
- Multi-value cells: websites keep the first value as `website` and the rest as `social_urls` or additional `contact_point(kind='website')`; emails and phones keep all values.
- A company name followed by a country in brackets (for example `Acme Ltd (UK)`): if `country` is empty and the bracket text normalizes to a country, move it to `country` and remove it from the name.
- **Group rows** (common in exhibitor exports): a row with exactly one non-empty cell, in the first or name column, followed by normal rows, is a section label (hall, product group, country). Do not create a company from it; copy the label to `extra['group']` of the rows below it until the next label.
- Skip: completely empty rows, rows whose name is `total`, `count`, `page`, a repeated header, or fewer than 2 characters; the reason goes into `error_rows`.
- Hyperlinks: if a name cell has a hyperlink target (9.2) and the `profile_url` role is not mapped, use the target as `profile_url` when its host is the same for most rows (source site) or as `website` otherwise.
- A sheet whose only useful columns are name and a profile link produces `profile_link` rows (section 5.4), which the router sends to PROFILE\_FOLLOW. A sheet with only names produces `name_only` rows, which go to DOMAIN\_FIND. This is the intended behavior, not an error; the result card explains it ('412 rows had only a name; they are queued for website lookup').

### 9.5 Result card (what the user sees)

Rows read, created, merged into existing companies, skipped (already imported), rows with errors; the richness distribution (`rich`, `site_only`, `located`, `name_only`, `profile_link`); the jobs queued by type; the three most common warnings; a button to open Companies filtered to this batch (the filter uses `source_record.source = 'csv:<file>'` joined to `company`); and a download of the error rows.

### 9.6 Tests and fixtures for Door C

Create these fixtures in `tests/fixtures/imports/`, each with an expected-mapping golden file (`<name>.expected.json`) and expected counts. Every fixture is a small synthetic file written by you (no real personal data): (1) clean English headers; (2) German headers (Firma, Land, Webseite, Ansprechpartner, Telefon); (3) title rows and a merged group header above the real header; (4) two-line headers; (5) semicolon-delimited cp1252 CSV with accented names; (6) names only; (7) names with profile links (as hyperlinks in an xlsx, and as plain URLs in a CSV); (8) a mixed Contact column; (9) hall and section rows between data rows; (10) a multi-sheet workbook where one sheet is a cover page. Acceptance: on these fixtures at least 95 percent of columns receive the expected role; no fixture creates a company from a title, section or total row; importing any fixture twice changes nothing the second time; `import` of fixture 1 queues `ENRICH_LIGHT` for every row with a domain.

## 10. User interface specification

### 10.1 Constraints

- Streamlit is pinned at 1.67.0. Before using any Streamlit API, verify it exists: add `tests/test_streamlit_api.py` asserting `hasattr(streamlit, name)` for every name used: `navigation`, `Page`, `dataframe`, `data_editor`, `column_config`, `status`, `fragment`, `dialog`, `file_uploader`, `metric`, `container`, `tabs`, `pills`, `segmented_control`, `cache_data`, `session_state`, `rerun`, `download_button`. If one is missing, replace it with the closest existing API and log a DECISIONS row. Do not use experimental names without checking.
- Theme options live in `.streamlit/config.toml`; check the valid keys with `uv run streamlit config show` first.
- The UI is for one user on Windows. English only. No login.
- No page may run work longer than 2 seconds in the script thread. Long work is a job (section 6); the page shows progress from the `work_item` table.

### 10.2 Code structure

```text
src/buyerintel/ui/
  app.py            # entry: page config, theme, st.navigation, worker status in sidebar
  theme.py          # color tokens, CSS string, helpers (chips, cards)
  session.py        # ui_session(): new Session per page run, audit installed, audit_source='ui'
  queries.py        # ALL database reads for the UI, with st.cache_data(ttl=30) and clear_all()
  actions.py        # ALL database writes and job enqueues triggered by buttons
  components/       # kpi_card.py, gate_card.py, status_pill.py, tier_chip.py, empty_state.py, run_inspector.py
  pages/            # mission_control.py, sources.py, search.py, import_data.py, companies.py,
                    # people.py, outreach.py, market.py, system.py
```

Run command stays `uv run streamlit run src/buyerintel/ui/app.py`. Add `buyerintel ui` is cancelled: the existing command buyerintel serve already starts the UI (see cli.py) and must keep working. Do not add a ui command. Move existing page code into the new files page by page; behavior of Outreach, Market and Content pages does not change in M9 except theme, session handling (fixes B2, B3, B7) and select inputs instead of free-text where noted below.

### 10.3 Visual design

The current look is default Streamlit with buttons. The target is a calm, botanical, professional look that matches the Calendula brand.

| Token | Value | Use |
| --- | --- | --- |
| `bg` | `#FBF6EC` | page background (warm cream) |
| `surface` | `#FFFFFF` | cards and tables |
| `ink` | `#2B2A26` | body text |
| `muted` | `#6B6558` | secondary text |
| `calendula` | `#E8870F` | primary accent for fills, buttons, active gate (never for small text on white; contrast is too low) |
| `amber_deep` | `#8A4B00` | accent text and links (passes 4.5:1 on `bg` and `surface`; verify in the contrast test) |
| `leaf` | `#2F5D3A` | success, headers of the enrichment half |
| `sage` | `#DCE8D5` | soft fills for done states |
| `danger` | `#B3382C` | failures, dead jobs |
| `warn` | `#C98A00` | stuck, needs attention (text variant `#7A5200`) |

Typography: headings use the stack `Georgia, 'Times New Roman', serif`; body uses `'Segoe UI', system-ui, -apple-system, sans-serif`. No web fonts are downloaded (the tool is local-first and must work offline). Spacing scale 4, 8, 12, 16, 24, 32 px. Card radius 10 px, 1 px border `#E7DFCF`, no heavy shadows. Put all custom CSS in one string in `theme.py`, at most 150 lines, selecting only the Streamlit test ids that exist in 1.67.0 (find them by inspecting the rendered page; do not copy class names from memory). Provide `tests/test_theme_contrast.py` that computes the WCAG contrast ratio for every text/background pair in the table and requires at least 4.5 for body and small text, 3.0 for large text and fills with dark text.

Components: **gate card** (name, big count, three small counts: queued, running, failed; a coloured left border; text label for state so color is never the only signal); **KPI card**; **tier chip** (`T1`, `T2`, `T3` text with colour); **status pill** (text plus colour: active, dormant, failing, running, done, dead); **empty state** (one sentence and one action button); **error box** (`st.error` with an expander holding details and a 'copy details' text area).

### 10.4 Pages

**1. Mission Control (home).**

- Top: six gate cards in a row, in order Discover, Mine, Intake, Enrich, People, Score and act, mapped from `work_item.job_type` like this: Discover = `SOURCE_SEED`, `SEARCH_RUN`, `EXPO_REFRESH`; Mine = `SOURCE_PROBE`, `MINE_SOURCE`; Intake = `IMPORT_FILE`, `URL_CLASSIFY`, `PROFILE_FOLLOW`, `DOMAIN_FIND`; Enrich = `ENRICH_LIGHT`, `ENRICH_DEEP`; People = `PEOPLE`; Score and act = `SCORE`, `PAID_GATE`. Each card shows queued, running, done in the last 24 hours, and dead (failed for good). A gate card is `warn` when jobs are queued and nothing finished in 30 minutes while the worker is not running, and `danger` when it has dead jobs.
- Beside the cards: worker status (running or stopped, last heartbeat) and two buttons: 'Process queue now' (starts `buyerintel work --max-idle 30` as a subprocess and records its PID in `worker_heartbeat`) and 'Stop'. Create table `worker_heartbeat` (worker\_id VARCHAR(40) PRIMARY KEY, pid INTEGER, started\_at, last\_beat\_at, current\_job VARCHAR(80)) in revision 0002; the worker writes it every 10 seconds.
- A live area refreshed with `st.fragment(run_every=3)` showing the 15 most recent finished or failed jobs.
- Section 'Needs attention': dead jobs, failing sources, blocked engines, canary failures, stale worker. Each line has a one-click action (retry, probe again, open).
- Section 'Today': the top 10 outreach suggestions from the existing `outreach-next` logic, each with 'Open company' and 'Log outreach' (prefilled).
- Section 'Funnel': counts of companies by richness class and by tier.

**2. Sources (Door A).** Tabs: Sources, Expos, Discover. *Sources*: table with columns name, kind, host, country, status pill, last mined (Cairo time), rows last run, total rows, fail count; row selection opens a dialog with the run inspector (the `scrape_run` history, attempts as a list: scenario, ok, rows, milliseconds, error; sample rows; the error class with its plain-English meaning; buttons Probe now, Mine now, Disable). An 'Add sources' text area accepts one URL per line. *Expos*: upcoming and past tables with dates, venue, exhibitor-list URL, last mined, count, next check, and an 'Update now' action (enqueue `EXPO_REFRESH`). *Discover*: form (kind, country, optional query) that enqueues `SOURCE_SEED`.

**3. Search (Door B).** Left: either a free query box or a plan builder (countries multi-select, product terms from the ontology, languages, purpose, engines multi-select showing health and status for each). A line shows how many queries the plan has and how much of today's budget it uses. 'Run' enqueues `SEARCH_RUN` jobs. Right: recent runs (engine, query, results, classified counts) and the engine health panel with a 'Self-test' button (runs `search-selftest`).

**4. Import (Door C).** `st.file_uploader` (types csv, tsv, txt, xlsx, xlsm); after upload show sheets, the detected header row, the mapping table (`st.data_editor` with a role dropdown per column, a confidence column, the method, and three sample values), the predicted richness distribution, and how many rows already match existing companies. Buttons: Import, Save mapping. Below: history of batches with result cards (section 9.5). Expo name and year inputs are optional and prefilled from the title rows when found.

**5. Companies.** Table with columns display name, country, tier chip, score, richness, needs, last enriched, last outreach, contacts (email, phone, LinkedIn as small text flags), source. Filters in a collapsible panel (country, tier, tags, richness, needs, has email, has phone, has LinkedIn, last outreach window, source or batch), saved views stored in a small `ui_view` table (id, name, filters JSON), and a count of matching rows. Selecting a row opens the detail on the same page: tabs Overview, Contacts, People, Evidence, Outreach and Pipeline (the job and stage history for this company: which gates ran, results, errors, with a 'Re-run' button that enqueues `ENRICH_LIGHT`). Create the `ui_view` table in revision 0002.

**6. People.** Table of people with company, title, seniority, decision-maker flag, channels available; filters; a link to the company.

**7. Outreach.** The existing log, samples and quotes, with these changes: outcome and channel are dropdowns; sample status is edited with `st.data_editor` on the samples table instead of typing an id; every form can be opened prefilled from Mission Control or Companies.

**8. Market.** Existing content, restyled only.

**9. System.** Tabs: Queue (filterable `work_item` explorer with retry and cancel), Scheduler (jobs, cron in UTC and next run in Cairo time, enable or disable), Engines (self-tests), Canary, Audit (read-only audit log with filters), Backups (button 'Back up now' using `sqlite3.Connection.backup` to `data/backups/YYYYMMDD-HHMM.db`, keep the newest 14; the scheduler also runs it nightly), Logs (last 200 lines of `data/logs/buyerintel.log`), Database (revision from `alembic_version`, table row counts).

### 10.5 Behavior rules

- All reads go through `ui/queries.py` and all writes and enqueues through `ui/actions.py`; page files contain no SQL. After a write call `queries.clear_all()`.
- Times shown to the user are Cairo time: `timeutil.to_local(dt)` converts naive UTC using `zoneinfo.ZoneInfo('Africa/Cairo')` (the `tzdata` package is already in `uv.lock`; test it on Windows).
- Every page has a loading state, an empty state with one next action, and an error boundary: an exception in one section renders an error box for that section and the rest of the page still works. Exceptions are also logged.
- Tables with more than 5,000 rows are paged in SQL (`LIMIT/OFFSET`) rather than loaded whole.
- Color is never the only signal; every status has a text label.
- Keyboard: every action is a normal Streamlit widget (no custom JavaScript).

### 10.6 UI tests

Use `streamlit.testing.v1.AppTest` (verify the import path with `inspect`). For each page: seed a temporary database (fixture), run the page, assert no exception and the main elements exist. Regression tests: the Companies 'recent' and 'stale' filters with a seeded outreach event (bug B2); a write from the UI creates an `audit_log` row with source `ui` (bug B3). A visual smoke test (marked `slow`, optional) may open the app with Playwright and save screenshots to `tests/artifacts/` for the owner to look at; it is not required to pass in CI.

## 11. Milestones and tasks (the build order)

Build strictly in this order. A milestone starts only when the previous one is fully done (all its tasks ticked with proof in `docs/M9_PROGRESS.md`). Each task lists the sections to read, what to build, and an **Acceptance** line. 'Acceptance' commands are run from the repo root in PowerShell. If a task needs a network that is not available, build against fixtures and mark the live part `unverified` (rule R3); never claim a live check you did not run.

### M9.0 Foundations (bug fixes, no features)

- **M9.0.1** Create `docs/M9_PROGRESS.md` from the template in 13.7. Save this document as `docs/04_M9_PIPELINE.md`. Add a row for it in the `README.md` documentation table. Add a DECISIONS row 'M9 started: three-door pipeline' (Area `Pipeline`). *Acceptance:* the three files exist and `git status` shows them committed.
- **M9.0.2** (read 4.1, 2.7 B2 and B6) Create `src/buyerintel/timeutil.py` with `utcnow() -> datetime` (naive UTC), `as_utc(dt) -> datetime | None` (accepts naive or aware, returns naive UTC), `to_local(dt, tz='Africa/Cairo') -> datetime`. Create `src/buyerintel/crm/recency.py` with `is_recent(ts, days, *, now=None)` and `is_stale(ts, days, *, now=None)` that accept naive or aware values. Use them in the Companies page filter in `ui/app.py` (replace the direct comparisons) and replace `datetime.now()` in `sched/tasks.py` with `utcnow()`. Tests: `tests/test_timeutil.py`, `tests/test_recency.py` including the naive-versus-aware case that crashed. *Acceptance:* `uv run pytest tests/test_timeutil.py tests/test_recency.py -q` passes, and `grep -rn "datetime.now()" src` returns nothing.
- **M9.0.3** (B1) Add the missing `load_settings` import to `llm_test` and `llm_sync_catalog` in `cli.py`. Add `tests/test_cli_smoke.py` using `typer.testing.CliRunner` that runs `--help` for every registered command and asserts exit code 0, plus a test that invokes `llm-test` with the LLM router monkeypatched and asserts there is no `NameError`. *Acceptance:* `uv run pytest tests/test_cli_smoke.py -q` passes; `uv run ruff check src --select F821` reports zero findings.
- **M9.0.4** (4.2, B4, B5) Alembic, baseline revision, `init_db` change, `busy_timeout`, `db-upgrade` and `db-status` commands, migration test. *Acceptance:* `uv run buyerintel db-status` prints the head revision; `uv run pytest tests/test_migrations.py -q` passes.
- **M9.0.5** (rule R9) Create `src/buyerintel/logging_setup.py::setup_logging(name)` that writes to `data/logs/buyerintel.log` (rotating, 5 MB, 5 files) and to the console at INFO. Call it from the CLI callback, the UI entry point and the worker. Find every silent `except ...: pass` / `continue` in `src/` with `uv run ruff check src --select S110,S112 --output-format concise` and replace each with a logged warning that includes the context. *Acceptance:* the same ruff command reports zero findings, and a test asserts that a failing stage in `EnrichEngine` writes a log line.
- **M9.0.6** Add `[tool.ruff]` rules to `pyproject.toml`: `select = ['E','F','I','UP','B','S110','S112']`, line length 100. Run `uv run --with ruff ruff check src tests --fix` and fix the rest by hand, without behavior changes. Add `.github/workflows/ci.yml` (Ubuntu, `astral-sh/setup-uv`, `uv sync`, `uv run pytest -q`, `uv run --with ruff ruff check src tests`). *Acceptance:* both commands pass locally with zero ruff findings. Also declare pandas in the pyproject.toml dependencies (ui/app.py imports it directly but it is not listed today; add a DECISIONS row and run uv lock).
- **M9.0.7** Add `buyerintel backup` (uses `sqlite3.Connection.backup` into `data/backups/YYYYMMDD-HHMM.db`, keeps the newest 14) and a test on a temporary database. *Acceptance:* `uv run buyerintel backup` creates a file that opens and has the same table list.

### M9.1 Data model, queue, worker and intake core

- **M9.1.1** (4.3, plus `import_batch.rows_done`, `worker_heartbeat`, `ui_view` from sections 9.1 and 10.4) Revision `0002_pipeline_tables`; update `db/models.py`; add `AUDIT_EXCLUDE`. *Acceptance:* the migration test upgrades a baseline database with data to head and keeps the data.
- **M9.1.2** (4.4) Revisions `0003_company_stage` and `0004_backfill`. This task includes the 'inspection' of stored country formats that sections 4.4 and 5.2 refer to: run the query, write the dominant format in a DECISIONS row. *Acceptance:* a test seeds the deadlock case (company with tier unset and an s5 skip detail) and asserts `company_stage(people)` is `pending` after migration.
- **M9.1.3** (13.3) `config/intake.yaml`, `config/sources.yaml`, and loaders `intake/config.py` and `sources/config.py` that validate with pydantic and raise a clear error on unknown keys. *Acceptance:* a test loads both files and a malformed copy is rejected.
- **M9.1.4** (5.2 item 5) `resolve/countries.py::normalize_country`, with a table test of at least 60 aliases and 25 negative cases. *Acceptance:* `uv run pytest tests/test_countries.py -q`.
- **M9.1.5** (6.1) `pipeline/queue.py` and tests: enqueue with dedupe key, claim ordering by priority, backoff on failure, dead-lettering after `max_attempts`, stale-lock recovery, and a two-thread test where both threads try to claim the same single item and exactly one succeeds. *Acceptance:* `uv run pytest tests/test_queue.py -q`.
- **M9.1.6** `pipeline/worker.py`, `pipeline/registry.py`, CLI `buyerintel work [--once] [--max-jobs N] [--max-idle SECONDS] [--types ...] [--concurrency N]` and `buyerintel pipeline-status` (counts per job type and status). The worker writes `worker_heartbeat` every 10 seconds. *Acceptance:* a test registers a fake job type, enqueues 20 items, runs `work --once` until empty, and asserts all are `done`, none run twice.
- **M9.1.7** (section 5) `intake/core.py`, `intake/normalize.py`, `intake/classify.py` (richness), with the tests: every merge-policy row; idempotent second run; `non_company_hosts` handling; free-mail domain handling; E.164 phones; the grey-zone case creating a new company; appearances recorded for expo rows; `enqueue=True` creating exactly one job per new company with the right job type per class (5.4). *Acceptance:* `uv run pytest tests/test_intake.py -q`.

### M9.2 Door C: files

- **M9.2.1** (9.2) `imports/reader.py` with header-row detection, multi-sheet handling and hyperlink recovery; the ten fixtures from 9.6. *Acceptance:* a test per fixture checks detected sheet, header row and column count.
- **M9.2.2** (9.3) `imports/detect.py`, `column_mapping_memo` use, the masked LLM fallback (inject a fake LLM in tests). *Acceptance:* golden tests reach at least 95 percent of columns correct across the fixtures.
- **M9.2.3** (9.4) `imports/rows.py` (mixed contact cells, multi-values, bracketed country, group rows, skip rules, hyperlinks). *Acceptance:* fixtures 7 to 9 produce the expected rows and no company from a title, section or total row.
- **M9.2.4** (9.1, 9.5) The `IMPORT_FILE` job, CLI `buyerintel import`, support for `--mapping FILE.yaml` (calls the old importer path unchanged), `import_batch` bookkeeping with `rows_done`. *Acceptance:* the reproduction from 2.3: `uv run buyerintel import tests/fixtures/imports/messy_headers.csv --yes` creates companies with domain, country, an email contact and a person for the row that has a contact person, and queues `ENRICH_LIGHT` for each row that has a domain. Running it twice changes nothing.

### M9.3 Door A: websites, sources and scenarios

- **M9.3.1** (7.4) `sources/scenarios.py` interface and `PageContext`; wrap existing `exhibitors/auto.py` functions as L2, L4, L5 (parameter pagination via `param_variants`), L8 and L12 **without changing their behavior or tests**. *Acceptance:* `uv run pytest tests/test_exhibitors_auto.py -q` still passes unchanged.
- **M9.3.2** (7.4) New scenarios L1, L3, L6, L7, L9, L10, L11, L13 and detail scenarios D1 to D3. For each: a fixture in `tests/fixtures/sites/<scenario>/`, a test asserting at least 5 rows with names, and an entry in `config/scenario_status.yaml` with `verified: live | synthetic` and the date. A fixture saved from a real site is `live`; one you wrote by hand is `synthetic`, and the UI shows that status. *Acceptance:* `uv run pytest tests/test_scenarios.py -q`.
- **M9.3.3** (7.8) `PageContext.render` and the browser rung integration with the scroll and click loops; behavior when the browser is unavailable. Also add JavaScript-shell escalation to FetchLadder.fetch: a new optional argument min\_visible\_chars (default None, so every existing caller behaves as before); when it is given and the visible text of a 200 response is shorter, raise BlockedError so the next rung (the rung 3 browser) runs. Test it with a fake rung 1 that returns a 200 empty shell (`needs_js`). *Acceptance:* a test with a stub `page_action` runner verifies the scroll loop stops when the count stays stable for 2 rounds.
- **M9.3.4** (7.2 method 1 and 5, 4.3) `sources/registry.py::upsert_source`, CLI `buyerintel sources-add URL...`, `sources-list`, and `sources-seed` (creates `expo` rows from `config/expo_maps` stems; the search part comes in M9.5.7). *Acceptance:* adding the same URL twice (with a tracking query and different case) creates one row.
- **M9.3.5** (7.3, 7.7) `sources/probe.py`, the `SOURCE_PROBE` and `MINE_SOURCE` jobs, `scrape_run` writing and the error-class decision table. Use a local `http.server` thread in tests to serve the fixtures so the whole path runs over HTTP. *Acceptance:* `tests/test_probe_mine.py` shows: a good list becomes `active` and its rows reach intake with `door='A'` and appearances; an empty page gets `no_list`; a JS-shell page gets `needs_js` when the browser is unavailable; a 403 gets `blocked`.
- **M9.3.6** (7.5) Recipe loader, `tests/test_recipes.py`, learned recipes and the less-than-half relearn rule. *Acceptance:* a learned recipe is written after a first successful mine and used first on the second.
- **M9.3.7** (7.6) `EXPO_REFRESH` job with date, venue and list-URL extraction (fixtures for JSON-LD `Event` and for plain-text dates), `next_check_at` rules, new-edition detection. *Acceptance:* tests cover upcoming (weekly), later (30 days) and past (90 days), and a changed list URL enqueues `MINE_SOURCE`.
- **M9.3.8** (5.6, 5.4) `PROFILE_FOLLOW` and `URL_CLASSIFY` jobs. *Acceptance:* a profile-only row (name and profile link) becomes a company with website and email after the job runs against a fixture profile page.

### M9.4 Gates: enrichment, scoring, people, scheduler

- **M9.4.1** (6.2, 6.3) Refactor `enrich/engine.py` so stage functions can be called individually for one company (`run_stages(company, stages)`), keep `EnrichEngine.run()` for the CLI. Create jobs `ENRICH_LIGHT` (s0, s1, s2), `ENRICH_DEEP` (s3, s4, s6), `PEOPLE` (s5), `PAID_GATE` (s7). Each writes `company_stage`. `ENRICH_LIGHT` also fixes `name_guess` names (8.5) and sets `needs`. *Acceptance:* existing enrichment tests still pass; new tests run each job with fake search and fetch.
- **M9.4.2** (6.3) The `SCORE` job wraps the existing rule chain for one company (read `score_run` in `cli.py` and `score/rules.py`; reuse, do not duplicate) and enqueues `ENRICH_DEEP` and `PEOPLE` according to tier, including re-queue on tier change. *Acceptance:* `tests/test_pipeline_tier_flow.py` (6.3).
- **M9.4.3** (5.5) `intake/domain_find.py` and the `DOMAIN_FIND` job with fake search, fake fetch and fake LLM. *Acceptance:* tests for: accept at 0.75 or above; LLM tie-break between 0.55 and 0.75; reject below 0.55 sets `domain_unverified`; a directory host is never accepted; an existing domain is never overwritten.
- **M9.4.4** Compatibility shim writing `enrich_checkpoint` from `company_stage` for the coverage meters. *Acceptance:* `buyerintel enrich-status` output is unchanged for a seeded database.
- **M9.4.5** (6.4, 7.6) Rewrite `sched/tasks.py` so tasks only enqueue (`pipeline_sweep`, `expo_refresh_enqueue`, `source_refresh`); add exponential backoff and final rollback to `run_job`; delete the old `expo_refresh` and `enrich_queue`; update `config/schedules.yaml`. *Acceptance:* a test shows `pipeline_sweep` enqueues jobs for pending stages and none for done ones, capped at 500.
- **M9.4.6** `buyerintel pipeline-kickstart [--limit N]` enqueues `ENRICH_LIGHT`, `SCORE` and `PEOPLE` for every company with pending `company_stage` rows. *Acceptance:* on a seeded database containing the deadlock case, kickstart then `work` until empty creates people for the Tier 1 company.

### M9.5 Door B: search engines

- **M9.5.1** (8.1) Adapter package and registry; move the DuckDuckGo adapter; keep `search/router.py::ADAPTERS` importable and the existing search tests green; extend `SearchResult` with defaulted fields. *Acceptance:* `uv run pytest tests/test_search*.py -q`.
- **M9.5.2** (8.4) First write tests for `search/translate.py` (it has none; read it first), fix what they find, then write `search/planner.py`. *Acceptance:* planner tests for role words, product terms from the ontology, operator filtering per engine, and budget cutoff.
- **M9.5.3** (8.5) `search/classify.py` plus the host lists in `config/intake.yaml`. *Acceptance:* a table test of at least 40 labelled results (write them yourself as synthetic data) reaches at least 90 percent agreement.
- **M9.5.4** (8.2) Engine adapters, **one task per engine**, in this order: google (API plus HTML fallback), bing, brave, yandex, baidu, naver, yahoo\_japan (tasks M9.5.4a to M9.5.4g). For each: capture a real response fixture if this machine can fetch it (otherwise leave the adapter disabled and `unverified`), write the parser from the fixture, add the adapter test, set `enabled` in `engines.yaml` only if the test used a live-captured fixture. *Acceptance per engine:* its adapter test passes and `buyerintel search-selftest --engine <name>` prints a truthful status.
- **M9.5.5** (8.6) `osm` adapter (Overpass and Nominatim through `httpx`, with fixtures) and the `google_maps` adapter (browser rung, fixture, `unverified` until live-captured). Results are `IntakeRow`s. *Acceptance:* a fixture-based test converts at least 5 map results into rows with name, address and, where present, website and phone.
- **M9.5.6** (8.3, 8.7) Routing block in `engines.yaml`, `_engine_order` reading it, `search-selftest`, and the `_escalate` decision recorded in DECISIONS. *Acceptance:* routing tests per country (CHN to baidu first, KOR to naver first, default to duckduckgo first) and fallback when an engine is disabled.
- **M9.5.7** (7.2 methods 1, 2, 4; 8.5) The `SEARCH_RUN` job and the `SOURCE_SEED` job; classification results route to intake or to `upsert_source`; `sources-seed` now also runs the name-to-official-site searches. *Acceptance:* with fake engines, a run returning one company site, one directory and one expo page creates one company and two probe jobs.

### M9.6 User interface

- **M9.6.1** (10.3) `ui/theme.py`, `.streamlit/config.toml`, the component functions, `tests/test_theme_contrast.py`. *Acceptance:* the contrast test passes.
- **M9.6.2** (10.2) `ui/session.py` (fixes B3 and B7), `ui/queries.py`, `ui/actions.py`. *Acceptance:* a test performs a write through `actions` and finds an `audit_log` row with source `ui`.
- **M9.6.3** `ui/app.py` with `st.navigation` and Mission Control (10.4 page 1) including the worker start and stop buttons. *Acceptance:* `AppTest` for the page passes on a seeded database with queued, running and dead jobs.
- **M9.6.4** to **M9.6.9** Pages in this order: Import, Sources, Search, Companies, People and Outreach and Market (ported), System. Each has its `AppTest` smoke test, and Companies includes the B2 regression test. *Acceptance:* `uv run pytest tests/test_ui_*.py -q`.
- **M9.6.10** Remove the old single-file pages from `ui/app.py` once every page is ported; keep `streamlit run src/buyerintel/ui/app.py` working. *Acceptance:* the app starts and all `AppTest`s pass.

### M9.7 Hardening

- **M9.7.1** (7.7) `buyerintel canary` (offline recipe-fixture check, optional online probe of 3 sources) and its System page tab. **M9.7.2** nightly backup job in `config/schedules.yaml`. **M9.7.3** README rewrite: setup, how to run the UI and the worker on Windows, the three doors, the pipeline diagram from section 3, troubleshooting. **M9.7.4** Coverage: overall at least 80 percent, `intake/`, `pipeline/`, `imports/`, `sources/` at least 90 percent, `cli.py` at least 60 percent. **M9.7.5** The end-to-end test in 12.1.

### M9.8 Cleanup

- Remove dead code made obsolete by M9 (old `expo_refresh`, the unused `_escalate` branch if the decision was to delete it, unused UI helper functions). Mark `buyerintel enrich` as a developer command in its help text. Update `docs/DECISIONS.md` with every deviation made during M9 and tick the final boxes in `docs/M9_PROGRESS.md`.

## 12. Quality gates and the end-to-end proof

### 12.1 The end-to-end test (M9.7.5; this is the definition of 'the pipeline works')

`tests/test_e2e_pipeline.py`, using a temporary SQLite database, a local `http.server` thread serving fixture sites, a fake search router that returns scripted results, and a fake LLM. It must prove all three doors end to end:

1. **Door A.** Register a fixture expo site (list page with 12 exhibitors: 4 with name, website, email; 4 with name and website only; 4 with name and profile link only; one exhibitor appears twice with different casing). Probe, mine, then run the worker until the queue is empty. Assert: 11 companies (the duplicate merged); an `expo`, an `expo_edition` and 12 appearances; the 4 profile-link companies got website and email through `PROFILE_FOLLOW`; one `scrape_run` with `ok=True`.
2. **Door B.** Run `SEARCH_RUN` with scripted results containing one company site, one directory page, one expo page and two junk URLs. Assert: one new company, two new `source` rows with `SOURCE_PROBE` jobs, the junk dropped, `search_run.classified` counts correct.
3. **Door C.** Import the messy CSV fixture (`Company, Website URL, Country/Region, E-mail, Contact Person, Booth`) plus a names-only sheet. Assert: companies with domain, country, email and person; the names-only rows went through `DOMAIN_FIND` (fake search returns a matching site for 2 of them and nothing for 1 of them, which ends with `needs` containing `domain_unverified` or `domain`).
4. **Gates.** After the queue is empty: every company with a domain has `company_stage(light)=done` and `score=done` and a tier; every Tier 1 or Tier 2 company has `people` done or has at least one `person` row; no job is `dead`; no job is `running`; `pipeline-status` shows zero queued.
5. **Idempotency.** Run the entire sequence a second time with the same inputs: the counts of `company`, `contact_point`, `person`, `expo_appearance` and `source_record` are unchanged and no new jobs remain queued.
6. **Promotion.** Change one company's text so that it scores Tier 1 after re-scoring; assert a `PEOPLE` job appears and runs (this is the deadlock regression).

The test must finish in under 90 seconds without internet access.

### 12.2 Test pyramid and fixture policy

- Unit tests for every pure function (normalizers, detectors, classifiers, scoring of domain candidates, date parsing).
- Fixture-driven tests for every scenario, adapter, recipe and import file. **Fixture rule (R3).** A fixture is `live` if it was saved from a real response, `synthetic` if you wrote it. Name synthetic fixtures `*.synthetic.*` and record both kinds in `config/scenario_status.yaml` (scenarios) and `config/engines.yaml` (`verified: live|synthetic|none` per engine). The UI shows these labels. Synthetic fixtures prove the code path, not that a real site still works; never describe a synthetic result as 'verified against the site'.
- Integration tests with the local fixture server (no external network).
- UI tests with `AppTest`.
- No test may call the internet. A test that needs a network is marked `@pytest.mark.live`, is skipped by default (add the marker in `pyproject.toml`), and is run only on request with `uv run pytest -m live`.

### 12.3 Gates before every commit

1. `uv run pytest -q` passes completely (no skipped tests added without a DECISIONS row, no deleted tests; if a test is wrong, fix it and explain in DECISIONS).
2. `uv run --with ruff ruff check <touched files>` has zero findings.
3. If a model changed: a migration exists and `tests/test_migrations.py` passes.
4. If a config file changed: its loader test passes.
5. `docs/M9_PROGRESS.md` updated with the proof output. If a task was not finished, say exactly what is left.
6. If the same test fails three times in a row after changes, stop that task, write the failing output and your hypotheses into `docs/M9_PROGRESS.md` under Known issues, and move on only if the next task does not depend on it. Never weaken or delete an assertion to make a test pass.

### 12.4 Budgets

- `intake_rows` handles 5,000 rows in under 60 seconds on a normal PC.
- A worker with concurrency 1 uses under 500 MB of memory during a 1,000-company run (no page bodies in `work_item.result`; no unbounded lists held across jobs).
- A UI page renders in under 2 seconds on a database with 10,000 companies (measure with `AppTest` timing and paged queries).
- The queue claim query uses the `ix_work_claim` index (check with `EXPLAIN QUERY PLAN` in a test).

### 12.5 Windows notes

Use `pathlib.Path` for every path; never build paths with string concatenation or backslashes; open text files with `encoding='utf-8'` explicitly; never call a shell (`subprocess.run` with a list, `shell=False`); the worker subprocess started from the UI is launched with `[sys.executable, '-m', 'buyerintel', 'work', ...]` (add `src/buyerintel/__main__.py` that calls the Typer app if it does not exist) and its PID is stored in `worker_heartbeat`; use `psutil`-free process checks (`os.kill(pid, 0)` is not reliable on Windows, so rely on the heartbeat timestamp instead). Commands in docs and the README are PowerShell.

## 13. Appendices

### 13.1 Traps: names that do NOT exist (do not use them)

- Scrapling 0.5.1: `DynamicFetcher`, `scrapling.spiders`, `Spider`, `Fetcher.fetch` (use `Fetcher.get`), `StealthyFetcher.get` (use `StealthyFetcher.fetch`). Anything not listed in section 2.8 must be checked with `inspect`.
- Columns that do not exist: `Company.name`, `Company.website`, `Company.email`, `Company.phone`, `Person.email`, `Person.phone`. Use `canonical_name`/`display_name` (after migration `0002`), `domain`/`website_url` (after `0002`), and `contact_point` rows for emails and phones. `Expo.url`, `Expo.website`, `ExpoEdition.name` exist only after revision `0002`.
- Search: there are no adapters for Bing, Brave, Yandex, Baidu, Naver, Yahoo Japan or Google Maps until M9.5; the names appear in `engines.yaml` but are not wired. There is no Bing Web Search API to call.
- CLI: `buyerintel import`, `work`, `pipeline-status`, `pipeline-kickstart`, `sources-*`, `db-upgrade`, `db-status`, `backup`, `search-selftest`, `canary`, `ui` do not exist until the task that creates them, EXCEPT that the name ui in this list is cancelled (use the existing serve). Commands that already exist and must not be recreated: serve (starts the UI), run (one scheduler job), jobs, jobs-import, jobs-pause, jobs-resume, search-test (routes one typed query), llm-health, import-workbook, ingest-expo, enrich, enrich-status, score-run, outreach-next.
- Python: `datetime.utcnow()` and `datetime.now()` without timezone (use `timeutil.utcnow()`); legacy `session.query(...)` style is allowed only where the file already uses it, new code uses `select()`.
- Streamlit: `st.experimental_*` names; anything not in the API test of section 10.1.
- Behavior that does not exist: automatic re-enrichment when a tier changes (before M9.4.2), automatic expo updates (before M9.3.7), column auto-detection (before M9.2.2), and any live check of Google Maps, Yandex, Baidu, Naver, Bing or Brave parsing unless a `live` fixture exists.

### 13.2 File map (new and changed)

New packages and files: `src/buyerintel/{timeutil.py, logging_setup.py, __main__.py}`; `intake/{core.py, normalize.py, classify.py, domain_find.py, profile_follow.py, config.py}`; `imports/{reader.py, detect.py, rows.py}`; `sources/{scenarios.py, registry.py, probe.py, recipes.py, expo_refresh.py, config.py}`; `pipeline/{queue.py, worker.py, registry.py, jobs/*.py}`; `search/{planner.py, classify.py, adapters/*.py}`; `resolve/countries.py`; `crm/recency.py`; `ui/{theme.py, session.py, queries.py, actions.py, components/*, pages/*}`; `migrations/`; `config/{intake.yaml, sources.yaml, scenario_status.yaml, sites/*.yaml}`; `.streamlit/config.toml`; `.github/workflows/ci.yml`; `docs/{04_M9_PIPELINE.md, M9_PROGRESS.md}`.

Changed: `db/models.py`, `db/engine.py`, `db/audit.py`, `cli.py`, `sched/{tasks.py, runner.py}`, `enrich/engine.py`, `search/router.py`, `config/{engines.yaml, schedules.yaml}`, `connectors/importer.py` (kept, minor), `ui/app.py`, `pyproject.toml`, `README.md`, `docs/DECISIONS.md`.

Tables created by revision `0002`, complete list: `work_item`, `pipeline_run`, `source`, `scrape_run`, `search_run`, `import_batch` (including `rows_done`), `column_mapping_memo`, `worker_heartbeat`, `ui_view`, plus the added columns on `expo`, `expo_edition` and `company` from section 4.3. `0003` adds `company_stage`. `0004` is the backfill.

### 13.3 Config file shapes

`config/intake.yaml`:

```yaml
version: 1
junk_names: [n/a, na, tbd, test, '-', unknown]
free_mail_domains: [gmail.com, yahoo.com, outlook.com, hotmail.com, aol.com, proton.me, icloud.com, mail.ru, yandex.ru, qq.com, 163.com]
non_company_hosts: []        # fill from 13.4
marketplace_hosts: []        # B2B marketplaces (subset of non_company_hosts)
news_hosts: []
domain_find:
  accept: 0.75
  review: 0.55
  llm_min_confidence: 0.7
  max_candidates: 8
import:
  auto_confirm_threshold: 0.85
  max_rows: 500000
  max_file_mb: 100
column_aliases: {}           # role -> list of header aliases; fill from 13.5
```

`config/sources.yaml`:

```yaml
version: 1
min_rows: 5
max_pages_probe: 2
max_pages_mine: 50
max_scroll_rounds: 40
max_profiles_per_run: 5000
expo_check_days: {soon: 7, later: 30, past: 90, soon_window_days: 120}
classify:                    # keyword lists per source kind (lowercase)
  expo: [exhibitor, exhibitors, aussteller, exposant, participants, trade fair, expo, messe, salon]
  association: [members, membership, association, federation, council]
  chamber: [chamber of commerce, handelskammer, member directory]
  directory: [directory, suppliers, manufacturers, yellow pages, supplier database]
```

Both loaders reject unknown keys (rule: fail loudly, never ignore a typo).

### 13.4 Starter `non_company_hosts`

facebook.com, linkedin.com, instagram.com, x.com, twitter.com, youtube.com, tiktok.com, pinterest.com, wikipedia.org, wikidata.org, alibaba.com, made-in-china.com, indiamart.com, tradeindia.com, globalsources.com, europages.com, kompass.com, 10times.com, eventbrite.com, yelp.com, tripadvisor.com, amazon.com, ebay.com, google.com, bing.com, baidu.com, yandex.com, naver.com, duckduckgo.com, yahoo.com, translate.google.com, archive.org, github.com. `marketplace_hosts` is the subset alibaba.com, made-in-china.com, indiamart.com, tradeindia.com, globalsources.com, europages.com, kompass.com, amazon.com, ebay.com. Extend by editing the YAML only.

### 13.5 Starter column aliases (lowercase; matching rules are in 9.3)

- `name`: company, company name, name, firm, organisation, organization, exhibitor, exhibitor name, supplier, supplier name, business name, trade name, firma, unternehmen, firmenname, aussteller, entreprise, societe, raison sociale, exposant, empresa, razon social, expositor, azienda, ragione sociale, espositore, sirket, katilimci
- `legal_name`: legal name, registered name, full legal name, official name
- `website`: website, web site, web, url, homepage, home page, site, company website, webseite, internet, webadresse, site web, sitio web, sito web, web sitesi
- `email`: email, e-mail, mail, email address, contact email, e-mail-adresse, courriel, correo, posta
- `phone`: phone, telephone, tel, mobile, phone number, telefon, telephone, telefono, gsm
- `country`: country, country region, nation, land, pays, pais, paese, ulke
- `city`: city, town, ort, stadt, ville, ciudad, citta, sehir
- `address`: address, street, street address, anschrift, adresse, direccion, indirizzo, adres
- `person_name`: contact, contact person, contact name, representative, ansprechpartner, kontaktperson, persona de contacto, yetkili
- `person_title`: title, job title, position, role, function, jobtitel, funktion, poste, cargo
- `booth`: booth, stand, stand no, booth no, hall stand, halle, stand number
- `products`: products, product, product range, product categories, keywords, produkte, produits, productos, prodotti, urunler
- `category`: category, categories, sector, industry, segment, business type, kategorie, branche, secteur
- `linkedin`: linkedin, linkedin url, linkedin profile
- `social`: facebook, instagram, twitter, social, social media
- `profile_url`: profile, profile url, profile link, detail, details, more info, exhibitor page, listing url
- `description`: description, about, company description, beschreibung
- `registry_id`: registration number, company number, registry id, handelsregister, hrb, siren, siret, kvk, companies house
- `vat_id`: vat, vat id, vat number, ust-id, ustid, tva, nif, partita iva

A header such as `Contact` is ambiguous (person, email or phone); the value evidence in 9.3 and the mixed-contact rule in 9.4 decide.

### 13.6 Glossary

- **Door**: one of the three ways companies enter the system (A websites, B search engines, C files).
- **Gate**: one processing step in the pipeline (job types in 6.2).
- **Intake**: the single function `intake_rows` that creates and merges companies.
- **Richness class**: how complete a row is (5.4); it selects the first enrichment job.
- **Scenario**: one strategy for extracting a list from a site type (7.4).
- **Recipe**: optional YAML with site-specific parameters (7.5). **Learned recipe**: a recipe the system wrote itself.
- **Source**: a registered website that lists companies. **Expo**: a trade fair; **edition**: one year of it.
- **Rung**: a level of the fetch ladder (plain HTTP up to browser and optional bypass tools).
- **Fixture**: a saved page or file used by a test; `live` or `synthetic`.
- **Run inspector**: the UI view of `scrape_run` and `search_run` explaining why a run worked or failed.

### 13.7 `docs/M9_PROGRESS.md` template

```markdown
# M9 Progress

## Current
- Task: M9.x.y
- Files touched so far: ...
- Next exact step: ...

## Completed (task, date, proof)
- [ ] M9.0.1 ...  (paste the acceptance command and its output here)

## Open deviations (also in DECISIONS.md)
- ...

## Known issues
- ...

## Unverified items (synthetic fixtures, disabled engines, scenarios never run live)
- ...
```

Copy every task ID from section 11 into the Completed list as an unticked box when you create the file.

### 13.8 Prompts to give opencode

**Session start (paste at the beginning of every session):**

> You are continuing milestone M9 of Calendula BuyerIntel. Read, in order: `docs/01_SPEC.md`, `docs/02_WHAT_THE_USER_TOLD_ME.md`, `docs/03_ADDITIONS.md`, `docs/04_M9_PIPELINE.md` sections 0 to 3 in full, and `docs/M9_PROGRESS.md`. Then state the current task ID, its acceptance line, and the sections it cites, and read those sections. Obey the thirteen hard rules in section 0. Do not start any other task.

**Per task (replace the ID):**

> Do task M9.x.y only. Read the sections it cites. Before editing, grep for every name you will touch and show what exists. Write the tests first. Verify every library call with `inspect`. When the acceptance command passes, run the full suite and ruff on touched files, update `docs/M9_PROGRESS.md` with the real output, add DECISIONS rows for any deviation, commit with the task ID, and stop. If something in the spec seems wrong or impossible, choose the more conservative option, log it in `docs/DECISIONS.md`, and continue; do not invent behavior.

**Self-check before each commit (answer each line in `docs/M9_PROGRESS.md`):** Did I read every file before editing it? Did I verify each third-party call? Did I invent any selector, endpoint, table or column name? Did I add a migration for every model change? Did I log instead of swallowing errors? Is the code idempotent, and is there a test that runs it twice? Did I stay inside the task? Is the acceptance output pasted?
