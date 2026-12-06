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

- Task: M10.9.29 — THE DEDUPE MERGE FIXES (the full suite caught
  them: test_cli's `run dedupe_sweep` died on the dev DB — the owner's
  SUNAT leads pull created companies with M9-era children, and the
  merge never knew about those tables). TWO REAL LAYERS:
  (1) THE MISSING CHILD TABLES: _CHILD_TABLES predated the M9
  pipeline — company_stage (unique company_id+stage),
  enrich_checkpoint (unique company_id, one per company),
  company_persona (unique company_id+persona_id), forecast (unique
  company_id+product_key), content_suggestion, paid_tool_call — a
  duplicate carrying any of them crashed the sweep with 'FOREIGN KEY
  constraint failed' on the DELETE company. They joined as
  _SLOT_TABLES (the unique-per-slot four) + plain repoint (the two
  append tables); when the survivor ALREADY holds the slot, the
  duplicate's row is DROPPED (the survivor's is the canonical one),
  else repointed.
  (2) THE FLUSH-ORDER TRAP (isolated by debug, NOT guessed): the
  models define NO relationship() (bare FK columns only), so
  SQLAlchemy's unit of work has NO parent/child ordering — a child
  delete and the parent company delete in the SAME flush can emit
  the parent's FIRST ('DELETE FROM forecast' never emitted,
  'DELETE FROM company' first, FK failure — proven in a minimal
  2-row reproduction). FIX: the children's moves/deletes are flushed
  BEFORE the parent's delete.
  (3) THE ALIAS SIBLING: the duplicate's company_alias identical to
  one the survivor holds (unique company_id+alias+kind) is DROPPED,
  never repointed.
  The suite's test_cli pin then passed again AND the LIVE dev-DB
  sweep runs clean: `buyerintel run dedupe_sweep` -> ok (exit 0).
- Files touched: resolve/dedupe.py (the _SLOT_TABLES +
  _survivor_holds_slot + the child-flush-before-parent + the alias
  conflict), tests/test_dedupe.py (+3: the M9-era children move, the
  unique-slot conflicts drop, the identical-alias drop).
- Next exact step: nothing pending on this batch — the owner
  double-clicks the Desktop icon and the UI opens in the browser.
  Backlog on request: the Maps access-layer pacing
  (google_maps_action [5,10]), the MAPS_PLACE website-detail job, the bulk leads-pull button, the residual CLI
  captions on System/Mission-Control, the 2 stale scheduler rows
  (enrich_queue/expire_refresh), the Maps consent/challenge
  fixtures; A.11 (NopeCHA) awaits the owner's go/no-go.

## Completed (task, date, proof)

Each line: the task, what it delivered, then the acceptance command and its real output.

- [x] **M10.9.29** (2026-12-06) THE DEDUPE MERGE FIXES (the full
  suite caught them: test_cli's `run dedupe_sweep` died on the dev
  DB — the owner's SUNAT leads pull created companies carrying
  M9-era children, and the merge never knew those tables). (1) THE
  MISSING CHILD TABLES: _CHILD_TABLES predated the M9 pipeline —
  company_stage (unique company_id+stage), enrich_checkpoint
  (unique company_id), company_persona (unique
  company_id+persona_id), forecast (unique
  company_id+product_key), content_suggestion, paid_tool_call — a
  duplicate carrying any crashed the sweep with 'FOREIGN KEY
  constraint failed' on the DELETE company. They joined as
  _SLOT_TABLES (the unique-per-slot four; when the survivor ALREADY
  holds the slot the duplicate's row is DROPPED — the survivor's is
  canonical — else repointed) + plain repoint (the two append
  tables). (2) THE FLUSH-ORDER TRAP (isolated by a minimal 2-row
  reproduction, NOT guessed): the models define NO relationship()
  (bare FK columns only), so SQLAlchemy's unit of work has NO
  parent/child ordering — a child delete and the parent delete in
  the SAME flush emitted 'DELETE FROM company' FIRST (the
  'DELETE FROM forecast' never ran) and died on the FK; the legacy
  tables only ever passed by arbitrary sort luck. FIX: the
  children's moves/deletes are flushed BEFORE the parent's delete.
  (3) THE ALIAS SIBLING: the duplicate's company_alias identical to
  one the survivor holds (unique company_id+alias+kind) is DROPPED,
  never repointed.

  ```text
  $ uv run pytest tests/test_dedupe.py -q   (15 tests, 3 new)
  ..............                                                     [100%]

  $ uv run ruff check tests/test_dedupe.py src/buyerintel/resolve/dedupe.py
  All checks passed!

  $ uv run buyerintel run dedupe_sweep        (the LIVE dev DB)
  dedupe_sweep: ok
  exit=0
  (before the fix: two crashes — the FK on company_stage rows,
  then the company_alias unique on the re-imported alias)

  $ uv run pytest   (the FULL suite, junit_m10929_dedupe_final.xml)
  1859 passed / 0 failed / 3 skipped (the by-design skips; 6 new tests)
  ```

- [x] **M10.9.28** (2026-12-06) THE DESKTOP ICON: the tool opens like
  a normal Windows program (the owner's "not as a CLI tool or
  terminal tool, just as a normal UI tool"). The GUARDED LAUNCHER
  (scripts/start_ui.ps1): the TCP probe of 127.0.0.1:8501 first — a
  UI already listening is left alone and only the browser opens;
  otherwise `uv run buyerintel serve` starts MINIMIZED (serve is
  headless, it never opens a browser itself; close its console to
  stop the tool), the port is polled 40 x 750 ms, then the browser
  opens at http://127.0.0.1:8501. THE SHORTCUT MAKER
  (scripts/make_desktop_shortcut.ps1): WScript.Shell creates
  'Calendula BuyerIntel.lnk' on the Desktop → powershell.exe
  -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File
  scripts\start_ui.ps1, workdir = the repo, icon = scripts\
  ui_icon.ico; -DryRun prints and creates NOTHING. THE ICON
  (scripts/ui_icon.ico, 42,323 bytes, 16-256 px): drawn with Pillow
  — the image API is not available on this machine
  (OPENROUTER_API_KEY unset, the generation failed live) — the
  layered orange/gold calendula on the deep-teal rounded square,
  4x supersampled. TESTS FIRST (tests/test_setup.py): the A.1 parse
  check on both scripts, the launcher's content contract, and the
  DryRun check — WHICH WAS ITSELF FIXED MID-TASK: the first version
  DELETED the real desktop .lnk to prove "creates nothing" (it
  actually deleted the owner's icon during the first suite run);
  the final version snapshots the link's state (absence, or size +
  mtime) and asserts it unchanged — proven in BOTH states.

  ```text
  $ uv run pytest tests/test_setup.py -q   (state 1: icon absent)
  ............                                                        [100%]

  $ powershell -NoProfile -ExecutionPolicy Bypass -File scripts\make_desktop_shortcut.ps1
  created: C:\Users\Nour Eldin Elebiary\Desktop\Calendula BuyerIntel.lnk

  $ uv run pytest tests/test_setup.py -q   (state 2: icon present)
  ............                                                        [100%]

  $ uv run ruff check tests/test_setup.py
  All checks passed!

  (the .lnk re-read through WScript.Shell:)
  exists=True
  target=C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe
  args=-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "D:\Sales-Ultimate-Calendula\scripts\start_ui.ps1"
  workdir=D:\Sales-Ultimate-Calendula
  icon=D:\Sales-Ultimate-Calendula\scripts\ui_icon.ico,0
  desc=Calendula BuyerIntel - the local UI
  ```

- [x] **M10.9.27** (2026-12-06) THE UI PIVOT (the owner's direction:
  "not as a CLI tool or terminal tool, just a normal UI tool"): the
  SUNAT page NEW (pages/sunat.py, the nav's 10th page) — the
  availability map view (the partidas ranked by DUA count, the bar
  chart, the per-partida month expanders, the LOWER-BOUND honesty
  note, the sweep summary line), the 'Run availability sweep'
  button (the subprocess pattern — the ~1,300-consulta pass is
  network work, never in the page thread; the pid is reported),
  the 'Pull leads' form (the partida defaults to the map's top
  one, the window to the last 30 days — SUNAT's contract — the
  grouping selector Importador/Aduana/País; ONE consulta through
  the tc=5 leads library in the action, the honest result
  rendered, a non-results state creates NOTHING). The Search
  page's CLI-directed caption replaced with a real button ('Fill
  the Maps plan now' → the sched maps_autoplan task, enqueue-only
  pattern). Tests first (tests/test_ui_sunat.py: the map renders
  ranked, the no-map page is honest, the sweep spawns
  `sunat-availability --months 61 --all` (seam faked, A7), the
  leads pull calls the library once with the chosen window (faked,
  A7), the non-results honesty, the maps-autoplan action;
  test_ui_search.py updated to the new button order).

  ```text
  $ uv run pytest tests/test_ui_sunat.py tests/test_ui_search.py \
      tests/test_ui_actions.py tests/test_ui_queries.py tests/test_ui_app.py -q
  ...............                                                     [100%]

  $ uv run ruff check src/buyerintel/ui/queries.py src/buyerintel/ui/actions.py \
      src/buyerintel/ui/app.py src/buyerintel/ui/pages/sunat.py \
      src/buyerintel/ui/pages/search.py tests/test_ui_sunat.py tests/test_ui_search.py
  All checks passed!
  ```

- [x] **M10.8.5-completion (12.6)** (2026-12-06) the GOOGLE MAPS
  ADAPTER LIVE: the owner's two Ctrl+S saves diagnosed (the capture
  log has the rows) — "Webpage, HTML Only" saves the EMPTY SPA
  BOOTSTRAP (224/229 KB, zero rendered cards; the DOM is
  client-side), so the driven capture was built: camoufox (stealth
  Firefox — chromium is the wrong rung), hl=en forced, the consent
  wall handled, the scroll loop to the end-of-list marker, the
  ONE-TICK save (the feed's outerHTML AND the full DOM in the same
  tick — the first attempt lost the card anchors to serialization
  drift). Fixtures: tests/fixtures/maps/ (maps_feed_inner.html
  14 KB — 4 REAL cards; maps_results_scrolled.html 422 KB; two
  place pages). THE ADAPTER (tests first, A4 — against the real
  DOM): the card a.hfpxzc (the name aria-label, the ChIJ place_id
  + the CID pair + the lat/lng in the href) + the four W4Efsd
  blocks (the rating comma-safe or 'No reviews', 'category ·
  address', the hours + THE PHONE); the place panel's
  data-item-id buttons; THE NEIGHBOR RULE (the DOM preloads the
  neighbors' data — a website is taken ONLY when the anchor's
  label names THIS place); 12.2's unwrap rule (a Google host is
  never a website). WIRED: engines.yaml enabled true (VERIFIED +=
  google_maps; the maps purpose routes google_maps FIRST, osm the
  fallback); MAPS_SEARCH passes the tile's ORIGINAL phrase (the
  google engine searches it; the osm adapter retries the tail
  after ' in ' for its geocode); the intake mapper (the place-id
  dedupe, the phone on the row, rating/reviews in extra). A7: the
  tests inject the capture seam — no test touches the network; the
  selftest re-parses the repo's own fixture offline.

  ```text
  $ uv run buyerintel search-selftest --engine google_maps
  google_maps: ok: the live fixture re-parsed: 4 cards

  $ uv run python <temp>/m1085_live_roundtrip.py   (the LIVE proof)
  engine order attempted: ['google_maps']
  results: 4
    - Khedr El Attar            pid=ChIJZ-YJN55A cat=Organic shop  phone=010 29040095 rating=4.3
    - Heil-Herbs for import...  pid=ChIJ76eyvZ1B cat=Exporter      phone=010 94051818 rating=5.0
    - Harraz - حَـــرّاز...      pid=ChIJxXRGhqRA cat=Herb shop     phone=010 26000009 rating=4.4
    - HekaH                     pid=ChIJ8QqQT6U_ cat=Herb shop     phone=012 21810602 rating=None
  intake rows: 4

  $ uv run pytest  (the FULL suite, junit_m10927_ui_final.xml)
  1853 passed / 0 failed / 3 skipped (the 3 by-design skips)
  ```

  Full-suite note: two earlier runs are stale (junit_m1085_gmaps
  .xml stopped at -x on the then-pending test_access_selftest pin;
  junit_m1085_gmaps_final.xml was killed mid-run when the UI pivot
  landed on its tree); the m10927_ui_final run above is the real
  final one.

- [x] **M10.9.26** (2026-12-05) the SCHEDULER AT-LOGON TASK (the
  gap the batch's own wiring exposed: the schedules.yaml crons —
  the nightly maps_autoplan, the weekly sunat_availability, the
  market refresh, the maintenance — fire through the `buyerintel
  scheduler` process, which only started via start_all.ps1
  MANUALLY; nothing ran them by itself): scripts/start_scheduler
  .ps1 NEW (the GUARDED start — a live scheduler process is left
  alone, a second instance would double-fire the crons) +
  register_tasks.ps1's 7th task BuyerIntel-Scheduler (at logon,
  hidden) + the dry-run test's 7 names. REGISTERED LIVE and the
  scheduler STARTED: the 19-job cadence seeded (the jobs table
  lists sunat_availability Mon 02:30 UTC, maps_autoplan nightly
  02:15 — all enabled). Acceptance:

  ```text
  $ uv run pytest tests/test_setup.py -q
  9 passed

  $ powershell -File scripts\register_tasks.ps1
  registered: BuyerIntel-FlareSolverr
  registered: BuyerIntel-Worker-Logon
  registered: BuyerIntel-Scheduler
  ... (7 tasks)

  $ uv run buyerintel jobs
  sunat_availability  cron='30 2 * * 1' task=sunat_availability [enabled]
  maps_autoplan       cron='15 2 * * *' task=maps_autoplan [enabled]
  ```

- [x] **M10.9.24** (2026-12-05) the FULL-catalog availability sweep
  + the weekly schedule (the owner's "do them all", part b): all_
  partidas() — every DISTINCT code in hs_codes.yaml (22, primary
  AND secondary — the 42-product company profile's catalog),
  zero-padded to 10; `sunat-availability` CLI (--months 1-61,
  --all, --delay; the map + the ranked table); the sunat_
  availability weekly sched task (Monday 02:30 UTC = 04:30 Cairo,
  the FULL list, ~13 windows); test_sched_m9 total 17. THE 5-YEAR
  LIVE SWEEP RAN the same day (22 x 61 x 30-day windows, 1,342
  consultas, all answered, ZERO blocks): 1302200000 pectin 367
  DUAs / US$ 20.0M / 61 months, 0712200000 dried onion 315 / US$
  3.5M / 60 months, 0909610000 anise 251 / US$ 15.4M / 59 months,
  1214100000 alfalfa 46 / US$ 482k / 25 months, 0909620000
  coriander 24 / US$ 134k / 22 months; the other 17 genuinely 0
  across five years. The HONESTY NOTE added to the report: the
  DUAs/FOB sums cover the FIRST results page — a lower bound when
  importers exceed one page (the marker's importers count is
  exact). Acceptance:

  ```text
  $ uv run pytest tests/test_sunat_probe.py tests/test_sched_m9.py tests/test_cli.py -q
  23 passed

  $ uv run python <temp>/m109_sunat_full5y.py   # the LIVE sweep
  queries: 1342
  states: {'results': 1342}
  1302200000: 367 DUAs, US$ 19,995,563, 61 months
  0909610000: 251 DUAs, US$ 15,447,451, 59 months
  ```

- [x] **M10.9.25** (2026-12-05) the SUNAT tc=5 LEADS WIRING (part
  a): `shipments/sunat_leads.py` NEW — the partida view's grouped
  IMPORTER rows (name + RUC + FOB + DUA count, the LIVE-verified
  contract) become Company candidates + Shipment evidence through
  the csv_import pattern: match_or_create_company by normalized
  name, the RUC filled into registry_id (never overwriting), the
  'sunat' tag added, the window's aggregate evidence via upsert_
  shipment (source='sunat', hs_code=the padded partida, dest='PE',
  raw_json marks kind='sunat_group' — the group row is an
  AGGREGATE, not a bill of lading). Idempotent; a non-results state
  creates NOTHING. The `sunat-leads` CLI (--grupo 1/4/6).
  Acceptance:

  ```text
  $ uv run pytest tests/test_sunat_leads.py -q
  4 passed
  ```

- [x] **M10.8.5** (2026-12-05) THE MAPS HANDLERS (part c):
  `pipeline/jobs/maps.py` NEW — MAPS_PLAN (payload {country,
  keywords?, min_pop?, city?} expands into MAPS_SEARCH via
  expand_plan's new keyword_list/city params; the stable dedupe
  keys; priority 60; an explicit plan enqueues ALL fresh tiles —
  the nightly cap is the autoplan's, not the plan's; re-running
  creates none — the refresh-window skip catches them) and
  MAPS_SEARCH (ONE Maps search through the router's maps purpose —
  google_maps stays the A4 stub, SKIPPED until 12.6's fixtures, so
  OSM answers — the results -> IntakeRows -> intake door='B'
  source='maps:<engine>', the place-id dedupe then name+address,
  the counts in the result, a search_run recorded with the
  work-item link). TWO LIVE FINDS wired in: the keyword phrase is
  no Nominatim area AND 'Istanbul, TUR' (the ISO3) geocodes to a
  random company — the anchor is '<city>, <canonical country name>'
  (Istanbul, Turkiye -> the real bbox, 24 OSM results in the direct
  round-trip); Overpass 502s are transient — the handler records
  ok=False honestly, the plan resumes by itself. THE WORKER
  EXECUTES THE JOBS LIVE: the one-off worker claimed the enqueued
  tile, the router ran, the search_run landed (claim -> run ->
  honest result). Acceptance:

  ```text
  $ uv run pytest tests/test_maps_jobs.py tests/test_geo_plan.py -q
  19 passed

  $ buyerintel work --max-idle 5   # the live claim
  worker finished: processed=1 done=1 retried=0 deferred=0 dead=0
  ```

  The full suite (m1085_final.xml): `1842 passed /
  0 failed / 3 skipped`. The DECISIONS row: '2026-12-05 | SUNAT +
  Maps (M10.9.23-25, M10.8.5)'.

- [x] **M10.9.16** (2026-12-05) the scoring word-boundary fix (the
  review's item 3, "fix this one to be solid"): plain substring
  checks matched phantom certs in botanical/nutraceutical text —
  `usp` in "suspension", `iso` in "isolate"/"isoflavone", `bio` in
  "biology", `nop` in "nopal" — each phantom cert worth 2.5 points
  toward Tier 1. FIX: `_word_patterns` — every CERT_TOKENS and
  SPEC_FIT_STANDARDS needle compiled ONCE as a `\b`-bounded regex,
  matched against whitespace-normalized text (`_mentions`); the real
  names still hit (Bio GmbH, ISO 9001, NOP compliant, bio-certified —
  hyphenated forms included), the inside-word noise scores ZERO.
  German compounds without a separator ("Biohandels") are NOT
  matched — documented; the cert claims reach the score through the
  enrichment tags. Acceptance:

  ```text
  $ uv run pytest tests/test_score_scoring.py tests/test_export.py tests/test_cli_coverage.py -q
  37 passed (the boundary tests: the 4 reviewed false positives score 0, the true positives score their certs)

  $ uv run pytest    # full suite
  1757 passed / 0 failed / 3 skipped
  (junitxml: tests=1757 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/score/scoring.py src/buyerintel/export/workbook.py tests/test_export.py tests/test_score_scoring.py
  All checks passed!
  ```

- [x] **M10.A.7** (2026-12-05) the adaptive pacing (17.5):
  `access/pacing.py` NEW — the `Pacer` keeps a per-(exit, host
  class) MULTIPLIER over the pacing table's [min, max] jitter: a
  challenge or a rate-limit × 1.5 (capped at 4.0 = four times the
  starting), 20 clean in a row × 0.9 (floored at 1.0 = the
  starting), the state persisted in `data/pacing_state.json` (a
  restart keeps the learned multipliers; a corrupt file is an empty
  state, never a crash). The client's `_pace` jitters the table row
  THEN scales by the multiplier (the bounds of 17.5 are exact:
  cap at 4x the starting, floor at the starting); the outcome
  recording rides the attempt loop (OK → "ok", RATE_LIMITED →
  "rate_limited", the challenge outcomes → "challenge"; other
  outcomes change nothing); the production fetch passes
  data/pacing_state.json (`pacing_path=`). The UI Access tab gains
  the "Adaptive pacing" block (current vs starting per pair, the
  multiplier, the clean streak — the system learning, visible).
  The acceptance: tests with count-based rules for the multiply,
  the reduce, the cap, the floor, pairs' independence, persistence
  across THREE Pacer instances, and the client's `_pace` applying
  the multiplier (the sleeps captured). Acceptance:

  ```text
  $ uv run pytest tests/test_pacing.py tests/test_access_client.py -q
  32 passed (11 the Pacer + 21 the client suite untouched-green)

  $ uv run --with ruff ruff check src/buyerintel/access/pacing.py src/buyerintel/access/client.py src/buyerintel/enrich/fetch.py src/buyerintel/ui/queries.py src/buyerintel/ui/pages/system.py tests/test_pacing.py
  All checks passed!
  ```

- [x] **M10.9.22** (2026-12-05) THE WEBSHARE KEY IS IN (the owner
  pasted it live): written to config/secrets.yaml (gitignored) +
  icacls-restricted to the user (A3: the value never printed, never
  logged — the validation printed only the length and the outcome);
  validated with ONE harmless call (the list endpoint, page size 1 —
  200, valid=true, GB); `proxy-sync-webshare` synced **10 valid
  datacenter proxies** into data/proxies.webshare.txt + the DB
  (GB 1, US 8, DE 1); the live health sweep: 11 checked, 7 ok /
  4 network / 0 tls-untrusted; the Tor fallback honestly dead (no
  service on 9050 — the fallback row waits). THE REPORT'S TWO
  STALENESS BUGS the live run exposed, fixed: the WEBSHARE/GEMINI
  checks grepped the uppercase name in the file while the loader
  uses the snake case (both cases now read, from the SEEDED repo's
  files only — a test machine's env must not leak into a seeded
  report); the proxy-pool check counted ONLY config/proxies.txt —
  the pool is the files AND the DB's active rows (5.1's three
  sources; the version now shows 'N proxies (M active in the
  DB)'). The Setup report now reads **11 done / 1 skipped /
  0 failed** (only SearXNG pending Docker). The worker scheduled
  task STARTED (State: Running — the machinery is alive now, not
  just at the next logon). Acceptance:

  ```text
  $ uv run buyerintel proxy-sync-webshare
  webshare synced: 10 results, 10 valid written, 10 added to the proxy table

  $ uv run buyerintel setup-report
  setup-report: 11 done / 1 skipped / 0 failed

  $ uv run pytest tests/test_setup_report.py -q
  11 passed
  ```

  The full suite (m922_full.xml): `1815 passed /
  0 failed / 3 skipped`.

- [x] **M10.9.23** (2026-12-05) THE SUNAT DATA-AVAILABILITY ANSWER
  (the owner's request: "an automated test so we can pull and do
  requests as much as we want to know the actual amount of
  available data for our field"). THREE live finds, one commit:
  (1) THE FORM_SHELL MYSTERY — the first `_default_fetch` created a
  fresh httpx client per call, dropping the carga leg's session
  cookies before the POST; the two legs now ride ONE shared session
  (`_leg_fetcher`; the browser's rendered results had proven the
  contract). (2) THE CLASSIFY ORDER — the live response showed the
  results page ALSO carries the query form, so the first order
  misread every true results page as form_shell; the '1 a N de M'
  marker now decides before the form check. (3) THE REAL VIEW —
  with the machinery correct, EVERY partida still returned 0 rows
  (cars/coffee/rice controls too; the owner's MANUAL browser
  confirmed 0 for cars — the machinery matches the browser
  exactly), so the portal's own menu (FrmMenu.jsp) was read: 13
  consulta types; tipoConsulta=14 'Información Detallada' is
  declaration-by-declaration and its partida search is empty, while
  **tipoConsulta=5 'Partida Arancelaria' is the dedicated view WITH
  the data** (its captured JS: accion=consultarImportador, criterio
  = the partida >= 9 digits — 6-digit codes zero-padded to 10,
  grupo = 1 IMPORTADOR / 4 ADUANA / 6 PAÍS, orden=fob, donacion=1).
  The FIRST live grouped row (coriander, Oct 2024, grupo=1):
  LIMA RESTAURANT DEPOT S.A.C., RUC 20563656566, FOB US$ 453.02,
  CIF 479.72, 1 DUA — captured as tests/fixtures/sunat/
  partida_importers.html (A4: the parser is written against the
  real page, never invented). `sunat_partida_query` + `
  parse_partida_groups` in sunat.py; sunat_probe.py REWRITTEN on
  the tc=5 contract (the map: importers + DUAs + FOB per partida
  per month; the report data/sunat_availability.json/.md; the
  parser fixture auto-saved when missing; POLITE 1.2 s between
  consultas — the owner authorized the volume, the politeness stays
  anyway). The ImportYeti browser-rung capture verified: state ok,
  1 importer (Bodyceuticals Calendula Skincare) + the owner's own
  /supplier/ family (not leads) — the LIVE fixture pinned by
  tests/test_importyeti_live_fixture.py (the skeleton fixture stays
  skeleton; the supplier anchors never become companies).
  Acceptance:

  ```text
  $ uv run pytest tests/test_sunat_probe.py tests/test_sunat.py tests/test_importyeti_live_fixture.py -q
  13 passed

  $ uv run --with ruff ruff check src/buyerintel/shipments/ tests/test_sunat_probe.py tests/test_sunat.py tests/test_importyeti_live_fixture.py
  All checks passed!

  $ uv run pytest    # full suite (m923_full.xml)
  1824 passed / 0 failed / 3 skipped

  $ git log -1 --format='%h %s'
  05861a4 M10.9.23: the SUNAT tc=5 partida view (the LIVE FIND ...) + the availability probe + the shared-session fix
  ```

- [x] **M10.9.21** (2026-12-05) the capture-log TEST POLLUTION fix
  (the known cleanup candidate, observed live twice this week): the
  capture CLI commands had NO `--log` option — the tests invoked
  `capture-page`/`capture-serp` bare and each run appended the
  127.0.0.1 rows to the TRACKED docs/M10_CAPTURE_LOG.md (the tree
  dirty after every suite run). Both commands gain `--log` (the
  log_path passes through — the module's `_append_log` already
  wrapped `Path(log_path)`), the three CLI tests pass `--log` at
  tmp_path AND assert the row lands in the GIVEN file. THE PROOF:
  the suite over both capture test files leaves
  `git status docs/M10_CAPTURE_LOG.md` EMPTY (was +9 rows before).
  Acceptance:

  ```text
  $ uv run pytest tests/test_capture.py tests/test_capture_all.py -q
  23 passed
  $ git status --short docs/M10_CAPTURE_LOG.md
  (empty - the tracked log untouched)

  $ uv run --with ruff ruff check tests/test_capture.py src/buyerintel/cli.py
  All checks passed!
  ```

  The full suite (m921_full.xml): `1813 passed /
  0 failed / 3 skipped` — and the substitution
  script asserts the capture log untouched by the run (the fix's
  proof at scale).

- [x] **M10.A.9** (2026-12-05) the Maps autoplan (17.7 + 12.3):
  `src/buyerintel/geo/` NEW — `cities.py` (`load_cities(iso2,
  min_population)` reads data/geo/cities_<ISO2>.csv, the KEPT
  columns per 12.3; a missing file is the honest pending-geo-sync,
  never invented data — geo-sync itself is M10.8.1, not built) and
  `plan.py` (`choose_countries` — 17.7's IN-ORDER choice: the Tier
  1/2 company counts LEAD, the trade_flow value_usd by partner
  breaks the ties, personas.yaml's target_countries fill the rest,
  top maps_auto.countries (8); `grid_n` — 12.3's rule, 2 above 1M, 3
  above 3M; `tiles_for_city` — the centre + the N×N cells, stable
  dedupe keys `maps:<country>:<city>:<keyword>:<cell>`; the keywords
  are 12.3's cross product (5 roles × 6 categories); `expand_plan` —
  the tiles, the refresh-window skip (a work_item with the key
  within refresh_days=90), at most nightly_searches (30) MAPS_SEARCH
  jobs enqueued BELOW interactive priority (60), dry_run counts
  without enqueueing; `plan_progress` — the per-country grouping).
  `buyerintel maps-plan [--auto] [--country] [--dry-run]` NEW; the
  nightly maps_autoplan sched task + the maps_auto config block in
  schedules.yaml; the Search page's right column gains the Maps
  plan progress. THE HONEST LIMITS (recorded): the zoom in the
  payload is None (12.6 — the exact centre/zoom convention is a
  live-capture fact, the Maps capture is pending), the cell span is
  configurable (maps_auto.cell_span_deg, 0.05 — not yet learned),
  and the MAPS_SEARCH handlers are M10.8.5's — the enqueued jobs sit
  honest on the queue until then (DECISIONS M10.9.3's precedent).
  Acceptance: with seeded companies and trade data the plan picks
  the expected countries (tier counts lead, trade breaks ties),
  never more than the nightly limit across three simulated nights
  (10 + 10 + 10, the done tiles skipped by the window, the finish),
  and a country without cities is pending-geo-sync with zero tiles.

  ```text
  $ uv run pytest tests/test_geo_plan.py -q
  12 passed

  $ uv run --with ruff ruff check src/buyerintel/geo/ tests/test_geo_plan.py
  All checks passed!
  ```

- [x] **M10.A.12** (2026-12-05) the maintenance checks:
  `system/maintenance.py` NEW — `check_data_size` (the 5 GB warning
  with the biggest folders listed; the tests shrink the BUDGET, not
  the data — a test never writes gigabytes), `updates_available` +
  `format_updates` (the WEEKLY list for the main libraries, the
  updates first `name: installed -> latest`, read-only — NEVER
  applied; the PyPI fetch injectable, a test never touches the
  network), `run_scrapling_install` (the idempotent weekly install,
  the runner injectable), `run_maintenance` + the JSON report
  (data/maintenance_report.json — the UI reads the FILE, never PyPI
  on render). `buyerintel maintenance [--install-browsers]` NEW; the
  nightly maintenance sched task (the 5 GB warning sends a
  notification when over — the notify script's 3/day limit applies;
  MONDAYS also run the scrapling install + the updates list); the
  System page gains the Maintenance tab (the size line, the biggest
  folders, the updates list, the Refresh + the install buttons).
  LIVE on this machine: data 58.5 MB / 5.0 GB (ok); 7 update(s)
  available (scrapling 0.5.1→0.5.2, playwright 1.62.0→1.65.3, httpx,
  sqlalchemy, pydantic, streamlit, typer; alembic up to date) —
  listed, not applied. Acceptance:

  ```text
  $ uv run pytest tests/test_maintenance.py -q
  12 passed

  $ uv run buyerintel maintenance
  maintenance: data 58.5 MB / 5.0 GB (ok); 7 update(s) available

  $ uv run --with ruff ruff check src/buyerintel/system/ tests/test_maintenance.py
  All checks passed!
  ```

- [x] **M10.A.10** (2026-12-05) the SETUP_REPORT generator + the
  Setup panel: `system/setup_report.py` NEW — `collect_items` (the
  12 prerequisite checks: the toolchain, the config files, the keys
  (GEMINI done / Webshare skipped — the honest reasons), FlareSolverr
  (exe + health), the proxy pool count, the DB revision, the extras
  dists, the BuyerIntel-* tasks, SearXNG), states done/skipped/failed
  with the reason AND the exact next step each, `render_markdown`
  (the table + the Next missions read from M10_PROGRESS.md's Current
  block — no duplicated task list), `read_report` (the UI's parse),
  `generate` (collect + write). `buyerintel setup-report` NEW;
  setup.ps1 step 12 now calls it + the notify.ps1 toast (INSIDE the
  Step flow — the DryRun test caught my raw line firing a real toast
  and bumping data/notify_state.json during -DryRun; the
  changes-nothing contract restored). The System page gains the
  Setup tab (the counts, the dataframe, the Re-generate button, the
  next missions). The probes (FlareSolverr/SearXNG/schtasks/dist
  versions) are INJECTED in tests — A7 clean. THE LIVE RUN found two
  real machine facts: the task CSV names carry a `\` folder prefix
  (the parse fixed), and ALL SIX TASKS WERE DISABLED (they were
  Ready at registration; cause not reproduced — register_tasks.ps1
  now explicitly Enable-ScheduledTask-s after each register and the
  six are Ready again); plus the honest gap: the proxy pool is EMPTY
  (0 in proxies.txt, 0 in the DB — no Webshare key; the public lists
  need `buyerintel proxy-refresh`). Relation to setup.py's
  `prerequisites()` (M10.A.1): deliberate standalone — the report is
  a different artifact (its own state vocabulary, its own item set,
  full injectability); recorded in DECISIONS. Acceptance:

  ```text
  $ uv run pytest tests/test_setup_report.py -q
  10 passed (the seeded done/skipped/failed-with-reasons, the round
  trip, the generate counts, the AppTest Setup tab, the CLI test)

  $ uv run buyerintel setup-report
  setup-report: 9 done / 2 skipped / 1 failed  (the proxy pool the failed one)

  $ uv run --with ruff ruff check src/buyerintel/system/ tests/test_setup_report.py src/buyerintel/ui/pages/system.py src/buyerintel/cli.py
  All checks passed!
  ```

  The batch's ONE full-suite run (validating the A.7 + A.10 union
  tree; junit a7_full.xml): `1813 passed / 0 failed /
  3 skipped`.

- [x] **M10.A.8** (2026-12-05) the self-healing pass + the
  notifications (17.6): `search/health.py` NEW — `health_pass` runs
  every enabled engine's selftest; the failure events come from BOTH
  sources (the selftests + the SearchRun parse failures within the
  24h window); 2 events → the engine becomes `parser_pending` (the
  store data/engine_health.json, the router's `_usable` consults it —
  the next engine takes over), the pass recaptures the engine's
  pages (a normal + a no-results query) into
  tests/fixtures/search/regress/<engine>_<date>_<kind>.html through
  the access layer, writes the repair ticket in
  `docs/M10_REPAIRS.md` (the ready line for mission 3 verbatim) and
  sends ONE notification. `scripts/notify.ps1` NEW (the
  System.Windows.Forms balloon, no extra module, the HARD 3/day limit
  in data/notify_state.json). `clear_pending` (17.6.4): a passing
  engines-verify returns the engine to usable. The runtime trigger:
  `search-selftest --heal` + the WEEKLY BuyerIntel-SearchHeal
  scheduled task (the 6th task; registered live). THE ACCEPTANCE
  proven: a broken parser → 2 passes → pending + the captures +
  the ticket + ONE notification. The A7 lesson applied TWICE: the
  health pass's tests fake EVERY adapter's selftest (the live
  selftests are the worker's runtime job; the first draft let three
  real engines out — caught and fixed), and the
  fix-during-test-failure discovered the default-parameter binding
  bug class (store_path=DEFAULT bound at import time — the
  monkeypatched module attribute did nothing; all defaults now
  resolve at call time). Acceptance:

  ```text
  $ uv run pytest tests/test_search_health.py -q
  7 passed

  $ uv run pytest    # full suite
  1769 passed / 0 failed / 3 skipped
  (junitxml: tests=1769 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/search/health.py src/buyerintel/search/router.py src/buyerintel/cli.py tests/test_search_health.py tests/test_setup.py
  All checks passed!
  ```

- [x] **M10.9.20** (2026-12-05) the `proxy-refresh` CLI (the gap
  setup.ps1 step 8 exposed): the PROXY_REFRESH job's logic run NOW in
  the CLI — the proxy files, the gateways, the public lists, and the
  Tor fallback row (reachability) — printing the honest per-source
  counts. The scheduler's daily task enqueues the same job; the CLI
  is the synchronous path (the handler ignores the work item, so the
  CLI passes None). Acceptance:

  ```text
  $ uv run pytest tests/test_webshare.py -q
  13 passed (the new test: the CLI runs the job logic and prints the counts)

  $ uv run --with ruff ruff check src/buyerintel/cli.py tests/test_webshare.py
  All checks passed!
  ```

- [x] **M10.A.6** (2026-12-05) `scripts/register_tasks.ps1` +
  `unregister_tasks.ps1` (the Windows Scheduled Tasks — the
  set-and-forget layer): Register-ScheduledTask as the CURRENT USER
  (no admin, LogonType Interactive), the stable prefix `BuyerIntel-`:
  FlareSolverr at logon (hidden), `buyerintel work --max-idle 600` at
  logon AND nightly 01:00 (WakeToRun), `buyerintel backup` at 03:30
  (WakeToRun), `buyerintel access-selftest --engines` weekly Monday
  04:00; StartWhenAvailable + start on battery. unregister removes
  ONLY the `BuyerIntel-*` tasks. The A.1 discipline: the parse-clean
  test + the -DryRun acceptance test (the five task names + the
  command lines printed, NOTHING registered — asserted). Idempotent
  (-Force re-registers). Acceptance:

  ```text
  $ uv run pytest tests/test_setup.py -q
  9 passed (parse + DryRun: the five tasks listed, nothing registered)

  $ powershell -File scripts\register_tasks.ps1 -DryRun
  DRY RUN - nothing registered (the five BuyerIntel-* tasks + the command lines)

  $ uv run --with ruff ruff check tests/test_setup.py
  All checks passed!
  ```

  REGISTERED LIVE (2026-12-05, this machine) — `Get-ScheduledTask
  -TaskName 'BuyerIntel-*'` lists all five as Ready. Two machine
  quirks found and fixed live (both misleading 'Access is denied'):
  (1) the principal's UserId must be the SID — the display name with
  spaces ('Nour Eldin Elebiary') is unresolvable and denied;
  (2) the AtLogOn trigger must be SCOPED with -User (an any-user
  logon trigger needs admin; a scoped one doesn't). Both probed with
  the V1-V6 variants (the probe scripts in the temp folder), the
  full shape verified as V6 before the script fix.

- [x] **M10.9.19** (2026-12-05) the detached FlareSolverr spawn (the
  live lesson from the stuck-shell cleanup): `start_process` spawned
  the exe ATTACHED to its spawner's console — when the console's
  owner died (the taskkill on a zombie shell wrapper whose pipe the
  service held open), **the service died with it** (verified: 8191
  went down). FIX: on Windows
  `CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP` (its own hidden
  console), on POSIX `start_new_session=True` — pinned by a test
  capturing the Popen kwargs. Verified LIVE after the fix: the exe
  started, the CLI returned cleanly (no held pipe — the stuck-shell
  failure mode is gone), the service healthy (version 3.5.2,
  Chrome 153 UA) and SURVIVES its spawner. Acceptance:

  ```text
  $ uv run pytest tests/test_flaresolverr_admin.py -q
  15 passed

  $ uv run pytest    # full suite
  1759 passed / 0 failed / 3 skipped
  (junitxml: tests=1759 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/access/flaresolverr_admin.py tests/test_flaresolverr_admin.py
  All checks passed!
  ```

- [x] **M10.9.18** (2026-12-05) the export decision is the OWNER'S
  (the follow-up to 17): `export_workbook(..., include_people=)`
  + the `buyerintel export --include-people/--no-include-people`
  flag (default: NO - the company profile doc). WITH the flag the
  people detail rides too (the Contacts sheet's person rows with
  the full names + direct emails + mobiles, and the Changelog's
  person/contact rows); the CLI echoes WHICH mode was written so
  the file's nature is never ambiguous. The DB is never touched
  either way. Acceptance:

  ```text
  $ uv run pytest tests/test_export.py tests/test_score_scoring.py tests/test_cli_coverage.py -q
  38 passed (the opt-in test: with the flag the people rows ARE in the file, without it the same data is scrubbed)

  $ uv run pytest    # full suite (shared with M10.9.16/17)
  1757 passed / 0 failed / 3 skipped

  $ uv run --with ruff ruff check src/buyerintel/export/workbook.py src/buyerintel/cli.py tests/test_export.py
  All checks passed!
  ```

- [x] **M10.9.17** (2026-12-05) the export privacy scrub (the
  review's item 1): the one-click workbook IS the shareable company
  profile doc — it must carry ONLY the important company profile
  data, NO personal information. THREE leaks closed: (1) the
  Contacts sheet exported person-owned rows with the owner's FULL
  NAME ("person: Jane Buyer") + direct emails + mobile numbers —
  now company-level contact points ONLY (the general
  info@/phone/website; the people detail stays in the DB + the UI's
  People views for outreach, it never reaches the exported doc);
  (2) the Changelog dumped the RAW audit log — the `person` and
  `contact_point` tables' old/new values are names/emails/mobiles
  verbatim — those tables' rows excluded; (3) the leak that survived
  both: score_run's components JSON embedded
  `"decision_maker": "<full name>"` — the reachability breakdown now
  carries `"has_decision_maker": true` (the score-relevant FACT;
  the name lives in the people views) — pinned directly
  (test_score_breakdown_carries_no_personal_name). AMENDED by
  M10.9.18 the same day: the export decision is the OWNER'S —
  `--include-people` brings the people detail back into the file
  when wanted; the DEFAULT stays the scrubbed company profile doc.
  Acceptance:

  ```text
  $ uv run pytest tests/test_export.py tests/test_score_scoring.py tests/test_cli_coverage.py -q
  37 passed (the privacy test: no sheet carries the name/direct email/mobile; the company contacts stay; the changelog is clean)

  $ uv run pytest    # full suite (shared with M10.9.16)
  1757 passed / 0 failed / 3 skipped

  $ uv run --with ruff ruff check src/buyerintel/score/scoring.py src/buyerintel/export/workbook.py tests/test_export.py tests/test_score_scoring.py
  All checks passed!
  ```

- [x] **M10.9.15** (2026-12-05) the extras-pruning fix (found WHILE
  verifying 14: the full suite failed on
  `pdfplumber not installed (the pdf-lists extra)`). Root cause (the
  owner's setup run, live): setup.ps1's `uv sync` carried ONLY
  `--extra stealth` (the M10.A.1 note-(9) fix predates the later
  adoptions) — so the 2026-12-05 setup run PRUNED six extras the
  moment it ran: osint/holehe, captcha-local/ddddocr,
  stealth-camoufox, stealth-hcaptcha, translation/argos,
  pdf-lists/pdfplumber — the whole adoption stack silently gone.
  FIX: `uv sync --all-extras` (keeps the ladder complete whatever is
  adopted next) + the GUARD TEST (parses pyproject's
  optional-dependencies and asserts setup's sync covers every extra —
  a bare/partial sync fails the suite). The env restored live
  (`uv sync --all-extras`: all 7 modules import again). Shares the
  full-suite run with M10.9.14 (same setup.ps1).

- [x] **M10.9.14** (2026-12-05) the FlareSolverr repeated-download fix
  (the owner's report: ~378 MB re-downloaded on every setup run).
  Root cause (read off the LIVE machine): the real
  flaresolverr_windows_x64.zip wraps everything in a root folder, so
  extractall left `tools\flaresolverr\flaresolverr\flaresolverr.exe`
  while EVERY consumer checks the top level (`WATCHDOG_EXE`,
  setup.ps1's Test-Path) — the install looked missing forever:
  setup.ps1 re-downloaded each run AND the worker's watchdog never
  found the exe to start. FIX: `_flatten_single_root` in
  flaresolverr_admin.install (exactly one directory child + no exe →
  the child's contents hoisted up; the flat-zip case untouched),
  caught by a new test with the REAL nested-root zip shape (the old
  fixture was flat — why the bug survived its tests); setup.ps1's
  duplicated download logic REPLACED with `buyerintel
  flaresolverr-install` (the thin-wrapper principle) + a hard
  post-check that the exe exists. The LIVE machine's stuck install
  repaired in place (the nested contents moved up — no re-download;
  the exe now at the top level). Acceptance:

  ```text
  $ uv run pytest tests/test_flaresolverr_admin.py -q
  14 passed (the new nested-root flatten test included)

  $ uv run pytest    # full suite
  1757 passed / 0 failed / 3 skipped
  (junitxml: tests=1757 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/access/flaresolverr_admin.py tests/test_flaresolverr_admin.py
  All checks passed!
  ```

- [x] **M10.9.12** (2026-12-04) the setup-keys tab-doubling fix (the
  owner's report: the 4 signup pages opening twice, ~8 tabs in
  Brave). Root-caused LIVE: one `webbrowser.open` call opens exactly
  ONE tab on this machine (the reproduction) - the doubling was the
  FLOW: the wizard discarded keys pasted before an Enter-skip (the
  Google provider needs two entries; paste the key, skip the ID, and
  the key was thrown away) so every re-run re-opened the same signup
  pages, and Brave's session restore stacked the previous run's 4
  tabs on top. The fix in setup_keys.py: the partial progress
  PERSISTS (the keys entered in a session are written even when the
  run is skipped), already-set keys are never re-prompted (and never
  re-opened), and the skip row names exactly what is still missing -
  re-runs now converge. The explanation documented in
  SETUP_KEYS_GUIDE.md. Acceptance:

  ```text
  $ uv run pytest tests/test_setup_keys.py -q
  13 passed (2 new: the partial-skip persistence + the no-reprompt convergence)

  $ uv run pytest    # full suite
  1752 passed / 0 failed / 3 skipped
  (junitxml: tests=1752 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/setup_keys.py tests/test_setup_keys.py
  All checks passed!
  ```

- [x] **M10.9.11b.5** (2026-12-04) the SUNAT portal verification +
  connector (the BOL build order's LAST task): verified LIVE — the
  portal answers over plain http ONLY (https fails at TCP; the
  captured quirk), the detailed-import consulta form's REAL contract
  captured (search_form.html: POST /cl-ad-consdepa/
  ConsImpoIAServlet, accion=consultaporInformacionDetallada |
  exportarInformacionDetallada, tipoConsulta=14, tipo 1=IMPORTADOR /
  5=PARTIDA, documento <=11 digits, the dates dd/mm/yyyy ONE year,
  the pagination JSP) + the portal's own error page + the no-rows
  response banked as fixtures. `shipments/sunat.py` NEW
  (parse_sunat_form - the contract parser proven against the live
  fixture; build_consulta_payload - the field names ARE the form's;
  classify_sunat_response + sunat_import_query - the honest states:
  form_shell/error_page/results/empty, never invented rows) + the
  `shipments-sunat` CLI. THE RESULTS LEG (the rendered rows) needs
  the browser capture — then the row parser is written from THAT
  fixture (A4); the recipe FILE waits for it too (the recipes gate
  demands >=5 named rows per fixture — the form fixture can't; the
  contract lives in the module + the matrix's pe_sunat stub, its
  notes updated with the verification verdict). A7: fixtures local,
  the fetch faked. Acceptance:

  ```text
  $ uv run pytest tests/test_sunat.py tests/test_recipes.py tests/test_country_matrix.py -q
  18 passed

  $ uv run pytest    # full suite
  1752 passed / 0 failed / 3 skipped
  (junitxml: tests=1752 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/shipments/sunat.py src/buyerintel/cli.py tests/test_sunat.py
  All checks passed!
  ```

- [x] **M10.9.11b.4** (2026-12-04) the SHIPMENTS_SCAN job (the BOL
  build order's fourth task): `shipments/scan.py` NEW - per HS code,
  the importer set diffed between the last two shipment years: the
  NEW ENTRANTS tagged `new_entrant:<year>` + enqueued into the SCORE
  flow (work items, job_type='SCORE', the dedupe_key
  'score:<id>:<hs>:<year>' making the re-scan a no-op through the
  queue's partial unique index), the DROPPED importers (the churn
  context), the SUPPLIER SWITCHES (an importer active in both years
  whose dominant shipper changed), THE COMPETITOR MAP (shipper-side:
  the exporter ranking per HS persisted as market_signal
  source='shipments_scan', subject='HS:<hs>:competitors'). Reads the
  shipment history the sources landed; never fetches. + the
  `shipments-scan` CLI. A7: seeded sessions, no network. Acceptance:

  ```text
  $ uv run pytest tests/test_shipments_scan.py tests/test_cli.py -q
  9 passed

  $ uv run pytest    # full suite
  1743 passed / 0 failed / 3 skipped
  (junitxml: tests=1743 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/shipments/scan.py src/buyerintel/cli.py tests/test_shipments_scan.py
  All checks passed!
  ```

- [x] **M10.9.11b.3** (2026-12-04) the HS market tables (the BOL
  build order's third task): `market/hs_tables.py` NEW -
  `hs_market_table` (per-year size_usd/size_kg summed across the
  partners, the value-weighted unit_value, the yoy growth_pct, the
  first year's growth None honestly), `hs_seasonality` (the 12-month
  value profile from the monthly rows; the empty months None, no
  invented shape), `persist_hs_market` (market_signal rows
  source='hs_market', subject='HS:<hs>:market', the table + the
  seasonality in raw_json - the forecast + the SCORE's timing
  component consume without re-computing; idempotent). The period
  convention matches the forecast's own (annual = no dash; monthly =
  '%-%' - never double-counted into the size). + the
  `market-hs-table` CLI. The aggregate connectors themselves existed
  (comtrade/comext/bulk, M2 + M10.9.11.4) - this is the computed
  layer over them. A7: seeded sessions, no network. Acceptance:

  ```text
  $ uv run pytest tests/test_hs_tables.py tests/test_cli.py tests/test_market_report.py -q
  12 passed

  $ uv run pytest    # full suite
  1737 passed / 0 failed / 3 skipped
  (junitxml: tests=1737 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/market/hs_tables.py src/buyerintel/cli.py tests/test_hs_tables.py
  All checks passed!
  ```

- [x] **M10.9.11b.2** (2026-12-04) the country-matrix module (the
  BOL build order's second task): config/shipments.yaml
  `disclosure_countries` NEW - 15 portal stubs (PE SUNAT first,
  MX/PA/CR/CO/PY/UY/EC/CL, LK/PH/KE/IL `verify_live`; IN
  `restricted` ~2019; TW `vendor_only`) each with base_url + the
  recipe stub name + the legal notes (never pre-clearance or
  confidential-kept fields; per-portal pacing). `shipments/
  country_matrix.py` NEW (matrix_rows - one honest row per source:
  us_bol `built`, csv_import the named `fallback`, the portals
  `verify_live` with 'the live verification IS the fixture capture'
  as the what_is_needed) + the `shipments-sources` CLI (17 rows; the
  render console-encoding-sanitized - cp1256 crashed on the accented
  portal names, the data stays pure UTF-8). Config-only, no new
  capture needed (the plan doc, 4cb5d54). A7: no network. Acceptance:

  ```text
  $ uv run pytest tests/test_country_matrix.py tests/test_cli.py -q
  6 passed

  $ uv run pytest    # full suite
  1733 passed / 0 failed / 3 skipped
  (junitxml: tests=1733 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/shipments/country_matrix.py src/buyerintel/cli.py tests/test_country_matrix.py
  All checks passed!
  ```

- [x] **M10.9.11b.1** (2026-12-04) the ImportYeti product/HS search
  flow (the BOL build order's first task; the owner's adoption):
  `shipments/product_search.py` NEW - `parse_search_results` (the
  honest state machine: challenge (the captured CF managed challenge,
  marker `_cf_chl_opt`; the beacon path is on every page, NOT a
  state) / skeleton (the captured Next.js shell - the rows are
  client-rendered over plain HTTP, the JSON endpoints 403) / ok (the
  rendered `/company/<slug>` anchors, deduped) / empty); never
  invents rows. `parse_counterpart_table` (the REAL profile DOM from
  the captured company + supplier fixtures: the row cells [name+
  location+link, activity bar, shipments count + descriptions,
  filler]; the linked rows only - the 'Missing in source document'
  marker rows skipped honestly) -> the buyer's suppliers AND the
  supplier's customers (both directions of the lead map).
  `search_companies` (match-or-create candidates via the csv
  importer's helper) + `run_for_product` (search -> the existing
  per-company run). The fetch is a SEAM (`_default_search_fetch` =
  plain HTTP, the captured verdict: challenge/skeleton; the owner's
  rung-3 browser fetch plugs in without a redesign - the ladder
  handles the challenge). 4 fixtures banked (the company + supplier
  profiles, the search shell, the CF challenge). A7: no network.
  Acceptance:

  ```text
  $ uv run pytest tests/test_importyeti_product_search.py tests/test_shipments_base.py tests/test_shipments_us_bol.py -q
  21 passed

  $ uv run pytest    # full suite
  1730 passed / 0 failed / 3 skipped
  (junitxml: tests=1730 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/shipments/product_search.py tests/test_importyeti_product_search.py
  All checks passed!
  ```

- [x] **M10.9.11.5** (2026-12-04) the class templates (the owner's
  adoption; the last source-side kind): `config/templates/` NEW
  (exhibitor_list + member_directory SHIPPED as data - the selector
  ladders: classic table -> any table -> list -> cards -> fallback;
  the field mappings name/url/country) + recipes.py `SiteRecipe.template`
  + `load_template` + `apply_template` - a hand recipe inherits by
  reference (`template: exhibitor_list`) and every template value only
  FILLS AN EMPTY SLOT (the recipe's own values always win, the input
  never mutated); learned files never templated; an unknown template =
  honest warning, the recipe runs untemplated. The BOL portal recipes
  (M10.9.11b.5) reuse these ladders. No new capture needed - templates
  are DATA reusing the tested s7.5 loader (the capture-log row).
  Acceptance:

  ```text
  $ uv run pytest tests/test_recipe_templates.py tests/test_recipes.py -q
  14 passed

  $ uv run pytest    # full suite
  1721 passed / 0 failed / 3 skipped
  (junitxml: tests=1721 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/sources/recipes.py tests/test_recipe_templates.py
  All checks passed!
  ```

- [x] **M10.9.11.4** (2026-12-04) the bulk-dataset connector (the
  owner's adoption): `market/bulk.py` NEW (import_bulk_csv - one
  polite download through the 50 MB budget -> DELEGATES to the tested
  trademap importer via a temp file: the delimiter sniff, the preamble
  skip, the broad column aliases, the idempotent upserts - NO new
  parsing; a fetch failure/oversized body/non-CSV body/0-row result =
  an honest error entry) + the `market-bulk` CLI + the market.yaml
  `bulk` block. USDA GATS bulk/FAOSTAT bulk are plain published files
  (no live capture needed; the capture-log row records the pattern).
  A7: the fetch is faked. Acceptance:

  ```text
  $ uv run pytest tests/test_market_bulk.py tests/test_cli.py -q
  8 passed

  $ uv run pytest    # full suite
  1715 passed / 0 failed / 3 skipped
  (junitxml: tests=1715 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/market/bulk.py src/buyerintel/cli.py tests/test_market_bulk.py
  All checks passed!
  ```

- [x] **M10.9.11.3** (2026-12-04) the PDF-list harvester (the
  owner's adoption): `sources/pdf_lists.py` NEW (extract_pdf - the
  lazy pdfplumber import, raw bytes wrapped in io.BytesIO (pdfplumber
  rejects bare bytes: 'bytes' object has no attribute 'seek'), the
  corrupt/encrypted/missing-package honest errors; harvest_pdf_list -
  the table column -> the company names into the Company table via the
  shipments importer's match_or_create_company, the rows_seen/created/
  matched honest counts, the max_companies budget) + the
  `sources-harvest-pdf` CLI; the `pdf-lists` extra in pyproject. The
  extraction surface verified on the captured fixture
  (tests/fixtures/pdf/pdf-test.pdf, live fetch 2026-12-04; the
  capture-log row). A7: no network (the fixture is local; the fetch is
  faked). Acceptance:

  ```text
  $ uv run pytest tests/test_pdf_lists.py tests/test_cli.py -q
  9 passed

  $ uv run pytest    # full suite
  1710 passed / 0 failed / 3 skipped
  (junitxml: tests=1710 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/sources/pdf_lists.py src/buyerintel/cli.py tests/test_pdf_lists.py
  All checks passed!
  ```

- [x] **M10.9.11.2** (2026-12-04) the Wayback CDX discovery kind
  (the owner's adoption): `discover_cdx` in sources/discover.py —
  EVERY URL ever captured for `<domain>/<path-glob>`, DEAD SITES
  INCLUDED (the historic exhibitor lists); only status-200 text/html
  captures become Source rows (discovered_via='cdx'); the path glob
  applies client-side too (deterministic); the registry's dedupe; the
  error-body/fetch-failure honest handling; the `sources-discover-cdx`
  CLI. The shape captured LIVE from the CDX server (the capture-log
  row). A7: the fetch is faked. Acceptance:

  ```text
  $ uv run pytest tests/test_cdx_discover.py tests/test_sitemap_discover.py tests/test_cli.py -q
  16 passed

  $ uv run pytest    # full suite
  1704 passed / 0 failed / 3 skipped
  (junitxml: tests=1704 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/sources/discover.py src/buyerintel/cli.py tests/test_cdx_discover.py
  All checks passed!
  ```

- [x] **M10.9.11.1** (2026-12-04) the sitemap URL-discovery kind
  (the owner's adoption; the first source-side discovery kind):
  `sources/discover.py` NEW (parse_sitemap - both protocol shapes,
  urlset + sitemapindex, namespace-agnostic; discover_sitemap - the
  bounded-depth index recursion, fnmatch include/exclude filters, the
  same-host check, the per-run max_urls budget) -> the Source registry
  (discovered_via='sitemap'; the registry dedupes by normalized URL,
  'added' counts only genuinely-new rows) + the `sources-discover` CLI
  (`--include '*exhibitor*,*member*'`). The protocol shapes captured
  LIVE from sitemaps.org (the capture-log row). A7: the fetch is
  faked. Acceptance:

  ```text
  $ uv run pytest tests/test_sitemap_discover.py tests/test_cli.py -q
  10 passed

  $ uv run pytest    # full suite
  1698 passed / 0 failed / 3 skipped
  (junitxml: tests=1698 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/sources/discover.py src/buyerintel/cli.py tests/test_sitemap_discover.py
  All checks passed!
  ```

- [x] **M10.9.10** (2026-12-04) the GDELT connector (the owner's
  adoption, the first of the point-5 data connectors):
  `market/signals.py` `fetch_gdelt_news` — the DOC 2.0 artlist API
  (free, NO key; the response shape captured LIVE 2026-12-04): one
  `market_signal` per product (the article count as the value, the
  articles in raw_json), one bad product never stops the run (the
  pubmed pattern); it runs inside `fetch_signals` (the scheduler picks
  it up with no new wiring) + the `market-gdelt` CLI command
  (mirroring market-comtrade); the market.yaml `gdelt` block. The
  model's own comment already reserved the source ("trends|pubmed|fx|
  gdelt"). FAOSTAT/USDA GATS: FAOSTAT refused the probe transport
  (build-time capture), GATS ships bulk CSV (the trademap importer
  path) — both noted in the capture log for their own tasks.
  Acceptance:

  ```text
  $ uv run pytest tests/test_market_gdelt.py tests/test_market_report.py -q
  10 passed

  $ uv run pytest    # full suite
  1691 passed / 0 failed / 3 skipped
  (junitxml: tests=1691 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/market/signals.py src/buyerintel/cli.py tests/test_market_gdelt.py
  All checks passed!
  ```

- [x] **M10.9.9** (2026-12-04) translation ON (the owner's adoption):
  the M9.5.2 machinery was fully wired (search/translate.py +
  planner.py's translated variants, llm_cache, the never-block
  contract) - the open slot was the engine flag. config/translation.yaml
  `engine: none -> argos` (the local lib, the `translation` extra in
  pyproject; packs download on first use, then offline; a missing pack
  = the English query, unchanged); the LibreTranslate docker + the
  llm engine documented in SETUP_KEYS_GUIDE.md. Acceptance:

  ```text
  $ uv run pytest tests/test_search_translate.py -q
  12 passed

  $ uv run pytest    # full suite
  1686 passed / 0 failed / 3 skipped
  (junitxml: tests=1686 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check tests/test_search_translate.py
  All checks passed!
  ```

- [x] **M10.9.8** (2026-12-04) hcaptcha-challenger (the owner's
  adoption): the hCaptcha specialist rung that fills the hole
  NopeCHA's discontinued hCaptcha endpoint left (HTTP 410, the
  capture-log fact). `access/solvers/hcaptcha_challenger.py` NEW
  (HcaptchaChallengerSolver, hCaptcha ONLY): opens the challenge's
  page_url itself (playwright async chromium), drives QIN2DIM's AgentV
  on the owner's Gemini key (secrets gemini_api_key, exported to
  GEMINI_API_KEY for the lib), reads the injected token from
  `textarea[name='h-captcha-response']`; missing package/key/token =
  honest SolverError, the chain falls through (never a fake
  verification); the chain order sits it after llm_vision, before the
  paid vendors; the provider kind + the registry + the config order
  updated; the `stealth-hcaptcha` extra in pyproject. GPL-3.0 noted:
  internal use, never distribute. The surface introspected (the
  capture-log row). Acceptance:

  ```text
  $ uv run pytest tests/test_hcaptcha_challenger.py tests/test_solver_chain.py tests/test_access_config.py -q
  28 passed

  $ uv run pytest    # full suite
  1685 passed / 0 failed / 3 skipped
  (junitxml: tests=1685 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/access/solvers/hcaptcha_challenger.py src/buyerintel/access/solvers/chain.py src/buyerintel/access/config.py tests/test_hcaptcha_challenger.py
  All checks passed!
  ```

- [x] **M10.9.7** (2026-12-04) camoufox + patchright (the owner's
  adoption): **patchright is already IN the stack** - scrapling's
  StealthyFetcher (the rung-3 default) rides it; no new dependency.
  **camoufox** (the patched Firefox, MPL-2.0 - the ONLY stealth
  browser that passes headless detection, measured 2026-09) joins as
  the rung-3 BACKEND option: `access/camoufox_backend.py` NEW
  (fetch_via_camoufox + require_camoufox; the launcher surface
  introspected - the capture-log row) + `rungs.py rung3_camoufox` (the
  SAME rung-3 contract: the page-action pipeline, the RungResponse
  shape, key 3) selected by enrich.yaml's ladder
  `rung3_backend: scrapling|camoufox` (default scrapling - the rung
  names and the default behaviour unchanged); missing
  package/binary = BlockedError(3, "unavailable: camoufox not
  installed") - the rung4 technical-skip pattern, the client
  escalates; the `stealth-camoufox` extra in pyproject; the one-time
  binary step (`python -m camoufox fetch`) documented in
  SETUP_KEYS_GUIDE.md. A7: the tests fake the launcher (no browser).
  Acceptance:

  ```text
  $ uv run pytest tests/test_camoufox_backend.py tests/test_access_client.py tests/test_enrich_fetch.py -q
  41 passed

  $ uv run pytest    # full suite
  1680 passed / 0 failed / 3 skipped
  (junitxml: tests=1680 failures=0 errors=0 skipped=3)
  (first run: 1 failure - the rung3 edit had dropped the notes=
  argument on the scrapling return; restored, re-run clean)

  $ uv run --with ruff ruff check src/buyerintel/access/camoufox_backend.py src/buyerintel/access/rungs.py tests/test_camoufox_backend.py
  All checks passed!
  ```

- [x] **M10.9.6** (2026-12-04) the SearXNG engine rung (the owner's
  adoption): the M9 open slot (`enabled: false`, url "") is OPEN -
  `search/adapters/searxng.py` upgraded (the `language` param flows
  from the regional queries; the documented response fields are parsed
  with the provenance engines in the SearchResult's extra; the
  instance's refusals are honest EngineErrors - 403 = json format
  disabled, 429 = the limiter, unreachable - which the router records
  and moves past); engines.yaml `searxng.enabled: true` +
  `url: http://127.0.0.1:8888` (the owner's local instance - the
  settings.yml + docker run are in SETUP_KEYS_GUIDE.md's SearXNG
  section); the routing-selftest test's disabled stand-in moved from
  searxng to google_maps (the adoption enabled searxng). A7: the JSON
  is faked from the documented shape (the capture-log row cites the
  docs fetch). Acceptance:

  ```text
  $ uv run pytest tests/test_searxng_adapter.py tests/test_routing_selftest.py -q
  21 passed

  $ uv run pytest    # full suite
  1674 passed / 0 failed / 3 skipped
  (junitxml: tests=1674 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/search/adapters/searxng.py tests/test_searxng_adapter.py tests/test_routing_selftest.py
  All checks passed!
  ```

  LIVE step (the owner): start the instance per the guide, then
  `uv run buyerintel search-selftest` shows `searxng: ok`.

- [x] **M10.9.5** (2026-12-04) ddddocr as the FIRST solver rung (the
  owner's adoption, 2026-12-04): `access/solvers/local_ocr.py` NEW
  (LocalOcrSolver, `generic_image_captcha` only, the answer validation
  mirrors llm_vision: length + charset, an implausible read is a
  SolverError -> the chain falls through); the chain's registry +
  build_solvers gain the `local_ocr` kind and a generic
  ModuleNotFoundError guard (an optional package missing = the rung
  stays unbuilt, an honest skip); config/access.yaml `captcha.order`
  starts with `local_ocr` (no vendor, no key, no quota - the true
  uncapped first response) + the `local_ocr` bounds block; the
  `captcha-local` extra (ddddocr>=1.5.6) in pyproject; the provider
  config model accepts the new kind. A7: the tests fake `_import_dddd`
  (no ONNX inference in the suite). Acceptance:

  ```text
  $ uv run pytest tests/test_local_ocr_solver.py tests/test_solver_chain.py tests/test_access_config.py -q
  30 passed

  $ uv run pytest    # full suite
  1665 passed / 0 failed / 3 skipped
  (junitxml: tests=1665 failures=0 errors=0 skipped=3)

  Plus the point-3 residue the suite unmasked (the ddddocr install let
  the router's escalation get further than before):
  - `search/router.py` `_escalate` now catches FlareSolverrError - a
    DOWN FlareSolverr is a recorded failure the router moves past,
    never a crash out of the search (the rung5 adapter's semantics;
    the sources-seed CLI no longer dies on it) - 4 new tests
    (`tests/test_escalation_hardening.py`).
  - `enrich/challenges.py` `_daily_cap_reached`: 0 = UNLIMITED (the
    ledger's convention - the old `count >= 0` made a 0 cap mean
    "always reached", the opposite of the override) and
    `config/engines.yaml` `captcha_solver.daily_cap: 100 -> 0` (the
    last self-imposed cap the point-3 sweep had missed).
  - Note (M9.8 dead-code): the legacy `enrich/challenges.solve_captcha`
    (the OUTDATED /token/ endpoint, hcaptcha default) is superseded by
    `access/solvers/nopecha.py` (the /v1 API) - production calls
    nothing in it; its removal belongs to M9.8's dead-code pass.

  $ uv run --with ruff ruff check src/buyerintel/access/solvers/local_ocr.py src/buyerintel/access/solvers/chain.py src/buyerintel/access/config.py tests/test_local_ocr_solver.py tests/test_access_config.py
  All checks passed!
  ```

  A4: the ddddocr surface introspected on the installed wheel (the
  capture-log row).

- [x] **M10.9.4d** (2026-12-04) THE OWNER'S OVERRIDES (2026-12-04,
  the DECISIONS row) implemented:
  - **Tor as the egress fallback** (`access/tor.py` NEW +
    `httpx[socks]` in the deps + network.yaml `tor.enabled: true` +
    the PROXY_REFRESH wiring): the Tor CLIENT's SocksPort joins the
    proxy pool as ONE kind='tor' row - active while the port answers
    a TCP connect, dead when the service is down (honest), removed
    when disabled; PROXY_REFRESH keeps it in step on every daily
    sweep. The boundary STANDS: we are a client, never a relay/exit
    node. "Tor when Webshare falls" needs no new priority rule: a
    cooled/blocked Webshare row naturally loses the rotation to the
    healthy tor row (the vendor has no quota to run out of).
  - **holehe adopted** (`enrich/holehe_check.py` NEW + the `osint`
    extra in pyproject + config/enrich.yaml's `osint.holehe` block +
    the ENRICH_DEEP wiring via `_holehe_sweep`): the email-registration
    OSINT check (~120 password-recovery probes per email against the
    services - no account access) on the company's UNVERIFIED emails
    only; a `registered` hit raises the contact's confidence to 0.7+
    and marks the status `registered`; a miss changes NOTHING; the
    package missing is an honest skipped row. The probe cost is
    bounded by `emails_per_run` (3) - a budget guard, not a cap on
    what one email's check does. The risk recorded (DECISIONS).
  - **The CAPTCHA self-limits removed**: config/access.yaml
    `limits.daily_solves: 0`, `monthly_solves: 0`, nopecha
    `quota_per_day: 0` (the ledger's 0 = unlimited),
    `poll_s: 4 -> 2`. The chain walks the WHOLE provider order with
    fall-through on every failure. The PHYSICAL limits remain (the
    vendors' own free quotas - not ours to remove): when a vendor
    refuses the chain moves on; the job DEFERS only when every
    provider refuses - the deferral STAYS (it is the no-data-loss
    mechanism; a no-defer policy would kill the job). The config pin
    test updated to the owner's recorded values.
  - **Full capability**: the rungs/escalation/Maps/browser stack were
    already on (05_M10 s1); what remains is gated on external reality
    (the M10.6 fixtures, the Maps captures, the 200 labeled leads) -
    answered in DECISIONS_SUMMARY.md section 5 (the per-gap solve
    plan; GDELT/USDA/FAO are buildable NOW, free, no key - the next
    code task if wanted).
  Acceptance:

  ```text
  $ uv run pytest tests/test_tor_fallback.py tests/test_holehe_check.py -q
  13 passed   (7 tor + 6 holehe)

  $ uv run pytest tests/test_access_config.py tests/test_ledger.py tests/test_solver_chain.py -q
  39 passed   (the caps pins updated to the owner's values)

  $ uv run pytest    # full suite
  1654 passed / 0 failed / 3 skipped
  (junitxml: tests=1654 failures=0 errors=0 skipped=3)

  $ uv run --with ruff ruff check src/buyerintel/access/tor.py src/buyerintel/enrich/holehe_check.py src/buyerintel/pipeline/jobs/enrich.py src/buyerintel/pipeline/jobs/access.py tests/test_tor_fallback.py tests/test_holehe_check.py tests/test_access_config.py
  All checks passed!
  ```

  A4: the holehe library surface introspected on the installed source
  (the capture-log row); the config changes carry their loader/pin
  tests; A7: every test fakes the outbound calls.

- [x] **M10.9.4a** (2026-12-04) the liveness/checkpoint gap FIXED
  (flagged in the M10.9.4 DECISIONS row): the pipeline's
  `ENRICH_LIGHT` carried the crawl detail only in the company_stage
  row - `sync_checkpoint` copied just the STATUS map into
  `enrich_checkpoint.detail`, and `rules.liveness` (which reads
  `detail["pages"]`, a CLI-era key) passed on the pipeline path only
  via socials/registry - a reachable, social-less company site was
  `defunct`-excluded. FIX: `sync_checkpoint` now promotes the light
  stage's s2 `pages` count to the checkpoint detail's top level (both
  the advance and the never-move-backward branches; the latest crawl
  wins - the count is the crawl's size, not a depth; the rule and the
  job shapes unchanged). Tests first (+2 in `test_checkpoint_shim.py`:
  the promotion + the `liveness` pass on a bare social-less site; the
  jobs-level test extended).
  Acceptance:

  ```text
  $ uv run pytest tests/test_checkpoint_shim.py tests/test_enrich_jobs.py tests/test_pipeline_tier_flow.py -q
  20 passed   (was 18; the 2 new tests failed BEFORE the fix)

  $ uv run pytest    # full suite after the fix
  1641 passed / 0 failed / 3 skipped
  (junitxml: tests=1641 failures=0 errors=0 skipped=3)
  # the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/enrich/engine.py tests/test_checkpoint_shim.py
  All checks passed!
  ```

- [x] **M10.9.4b** (2026-12-04) `docs/DECISIONS_SUMMARY.md` (NEW):
  the readable synthesis of the ~150 DECISIONS rows - the adopted
  stack (every technology/library/service with the why and the
  rejected alternative), the conservative overrules (spec said ->
  implemented -> the risk refused), and THE OWNER'S TABLE: every
  exclusion for moral/ethical/legal/conservative reasons WITH its
  performance impact. The honest answer recorded there: the
  exclusions that genuinely cost performance are (a) the LinkedIn
  login ban (people yield), (b) the CAPTCHA caps (hard sites), (c)
  the free-tier ceilings (global throughput), and (d) Tor
  client-only (geo-blocked targets fail rather than route); holehe,
  twint, cold-email-off, no-Make/Zapier, Trade-Map-never-scraped and
  the LLM-provider exclusions cost little or nothing day to day.

- [x] **M10.9.4c** (2026-12-04) `docs/SETUP_KEYS_GUIDE.md` (NEW): the
  four dashboards (Webshare, Brave API, Programmable Search, NopeCHA)
  - what each fuels, the exact click path (incl. the 'signed in but a
  blank home page' cases), the free tier, the skip consequence. The
  two vendor facts verified live today (capture log): BRAVE dropped
  its free plan (Feb 2026: $5/month credit on a PREPAID plan, CARD
  REQUIRED, ~1,000 queries/mo - the 2,000/mo seed number is legacy;
  action for M10.7.2); NOPECHA is alive but degraded (the dashboard
  is dash.nopecha.com, the key at nopecha.com/manage, free 100/24h)
  and DISCONTINUED ITS hCaptcha endpoint Oct 2, 2026 (HTTP 410) - the
  M10.6 captures and captcha-test must use reCAPTCHA/Turnstile for
  NopeCHA; captured hCaptcha routes to the other solvers/llm_vision.

- [x] **M10.9.4** (2026-12-04) (04_M9 12.1 + M9.7.5, task line 702)
  `tests/test_e2e_pipeline.py` (NEW, 6 tests): the 12.1 sequence as
  ONE test (the three doors, the gates, the idempotency, the
  promotion) plus the five fake-access-layer scenarios (M10.9.4's
  task wording), each its own test:
  - Door A: a 12-row expo table on a local `http.server` (4 rows
    name+website+email, 3 name+website only, 4 name+profile-link
    only, +1 duplicate row of the first in different casing - the
    composition reading logged in DECISIONS); MINE with the expo
    payload enqueued BEFORE the probe (the probe's own chained MINE
    carries no expo_id - DECISIONS); asserts 11 companies (the
    duplicate merged), the expo + edition + 12 appearances, an ok
    scrape_run, and the 4 profile-link companies with website AND
    email through PROFILE_FOLLOW (D2 JSON-LD profile pages served on
    a SECOND loopback host, 127.0.0.2 - DECISIONS).
  - Door B: `SEARCH_RUN` with scripted results (one company site,
    one directory page, one expo page, two junk); asserts the
    classified counts (1/1/1/2), two new sources with probe jobs,
    the junk dropped, the one new company.
  - Door C: the messy CSV + the names-only sheet; asserts domain +
    country + email + person rows (Anna Mueller on Kraeuter World),
    the DOMAIN_FIND acceptance (2 accepted through the fake search),
    and the unverified `needs` for the rest.
  - Gates: after the queue is empty - every domain company has
    light=done, score=done, a tier; tier-1/2 have people done or a
    person; nothing dead/running/queued.
  - Idempotency: the whole sequence again - company/contact/
    appearance/source_record/source counts unchanged, nothing queued.
  - Promotion: the context flips TIER3 -> TIER1 for the re-score; a
    PEOPLE job appears and runs (the deadlock regression).
  - The access scenarios: (1) the REAL SearchRouter with fake module
    adapters - duckduckgo raises EngineError -> bing answers,
    stats.used shows both; (2) every route blocked ->
    FetchLadder.fetch raises Deferred -> the job re-queues with
    run_after + deferrals=1 -> resumes and completes; (3) a Maps plan
    producing rows through intake - fake MAPS_PLAN/MAPS_SEARCH
    handlers registered and REMOVED (the real ones are M10.8.5), the
    SourceRecord under source 'maps:google' proves the door-B
    intake; (4) a challenge solved by a fake solver - the cookies
    stored (8.4) and carried in the NEXT request's RungContext; (5)
    the breaker: three unsolved challenges -> Deferred, the open
    state PERSISTED to a tmp breaker file (M10.9.2's breaker_path) -
    a NEW client on the same file defers WITHOUT running a rung.
  The access layer's fake is a class-wide FetchLadder.fetch
  dispatcher: the two local servers' URLs go through the real rung-1
  HTTP, the company pages are scripted, everything else a 404; the
  search is a scripted fake router; the LLM a fake; learned recipes
  are pointed OUT of the repo (tmp_path). A7 holds: no test touches
  the network beyond 127.0.0.1/127.0.0.2. The file finishes in ~37 s
  (limit 90 s, offline).
  Acceptance:

  ```text
  $ uv run pytest tests/test_e2e_pipeline.py -q
  6 passed   (junitxml: tests=6 failures=0 errors=0 skipped=0; 36.8 s)

  $ uv run pytest    # full suite after the last ruff pass
  1640 passed / 0 failed / 3 skipped
  (junitxml: tests=1640 failures=0 errors=0 skipped=3)
  # the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check tests/test_e2e_pipeline.py
  All checks passed!
  ```

  Rule A4: no new external format - the mine/expo payload semantics,
  the intake merge, the liveness checkpoint reading, the breaker
  persistence and the RungContext fields verified by INSPECTING the
  installed code (the capture-log row). Deviations (one DECISIONS
  row, 7 choices): the 12-row composition reading; MINE before the
  probe; the second loopback host for the profiles; the door C
  domains served by the fake; the liveness/checkpoint gap OBSERVED
  not fixed; the fake MAPS handlers registered+removed; the breaker
  file in tmp_path.

- [x] **M10.9.3** (2026-12-03) (section 13.2 + 04_M9 6.2/6.4, task
  line 702) the scheduler tasks and job types. PROXY_HEALTH /
  PROXY_REFRESH already existed (M10.2.5) with their tasks and crons.
  NEW: `access_selftest_job` - payload {engines: bool} REQUIRED (a
  missing key raises ValueError -> dead, 04_M9 6.2's catalog rule),
  the component | state | detail rows stored in the job's result, the
  probes LIVE at runtime in the worker (monkeypatched in tests, A7);
  `access_prune_job` - prune_attempts(30) + the NEW
  `access.sessions.prune_sessions` (expired session_state only; rows
  without an expiry kept); the scheduler tasks `access_prune` (daily,
  03:00 UTC) and `engine_selftest` (weekly, Mon 03:30 UTC), both
  ENQUEUE-ONLY with dedupe keys, declared in `config/schedules.yaml`;
  the GATES map: MAPS_PLAN/MAPS_SEARCH -> Discover, the system jobs
  in NO gate. MAPS_PLAN/MAPS_SEARCH handlers are M10.8.5's - NOT
  invented (the Maps machinery does not exist; the worker's honest
  'no handler registered' is the outcome until then).
  Acceptance:

  ```text
  $ uv run pytest tests/test_access_jobs.py -q
  9 passed   (junitxml: tests=9 failures=0 errors=0 skipped=0)
  # ACCESS_SELFTEST: the rows in the result (rungs + proxies +
  #   engines); the missing payload key -> ValueError
  # ACCESS_PRUNE: 1 old attempt + 1 expired session deleted, the
  #   fresh/kept rows survive, idempotent (the second run deletes 0)
  # the gates: MAPS_* under Discover; ACCESS_*/PROXY_* in no gate;
  #   gate_counts shows a queued MAPS_PLAN on the Discover card
  # the tasks: access_prune/engine_selftest enqueue once and skip on
  #   the dedupe key; schedules.yaml declares both with the TASKS
  #   registry agreeing (daily/weekly crons pinned)

  $ uv run pytest    # full suite after the last ruff pass
  1634 passed / 0 failed / 3 skipped   (junitxml: tests=1634 failures=0 errors=0 skipped=3)
  # +9 over M10.9.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/pipeline/jobs/access.py src/buyerintel/access/sessions.py src/buyerintel/sched/tasks.py src/buyerintel/ui/queries.py config/schedules.yaml tests/test_access_jobs.py
  All checks passed!
  ```

  Rule A4: no new external format - the registry/worker/runner/task
  contracts, prune_attempts, the session store's expiry semantics and
  the schedules.yaml shape verified by INSPECTING the installed code
  and logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS
  row, 5 choices): the payload key required (the catalog rule); the
  cron times chosen (the spec gave none); MAPS_* handlers deferred to
  M10.8.5; the non-expiring session rows kept.

- [x] **M10.9.2** (2026-12-03) (section 13.3, task line 702) the UI
  Access tab and the Mission Control lines. `ui/queries.py`:
  `access_rung_rows` (from the RECORDED attempts - a page render never
  probes the web), `access_proxy_pool` (masked display, kind, country,
  status, success rate, latency, bytes this month against the config
  budget, the cooling hosts), `access_profiles`, `access_solver_quota`
  (the ledger's windows + the bad-answer rate), `access_breakers`
  (the client's persisted opens), `access_attempts` (the last 50),
  `access_engine_table` (enabled, status, verified, last capture =
  the newest fixture's mtime, last result); `needs_attention` gains
  the six access lines (deferred jobs + earliest resume + reasons, a
  quota used up + its reset, a breaker open, FlareSolverr down,
  engines parser_pending, no usable proxy for a pool-needing host).
  `ui/actions.py`: the three buttons enqueue ACCESS_SELFTEST
  {engines: true} / PROXY_HEALTH / PROXY_REFRESH (enqueue-only; the
  handlers land in M10.9.3) and `enqueue_maps_plan` (MAPS_PLAN, the
  M10.8.5 payload + the city). The Search page: the engines' status
  and verified labels in plain text + the Maps purpose (country,
  city, keyword pickers -> one MAPS_PLAN). The Companies table and
  the detail show the source labels (maps:google -> Google Maps, osm
  -> OpenStreetMap). THE BREAKER NOW PERSISTS: AccessClient is built
  per fetch (and the UI is another process), so an open breaker is
  persisted to data/access_breaker.json (opt-in via breaker_path -
  the production _fetch_v2 passes it; tests don't) - which also
  makes the breaker survive across fetches (a real gap, fixed).
  Acceptance:

  ```text
  $ uv run pytest tests/test_ui_access.py -q
  14 passed   (junitxml: tests=14 failures=0 errors=0 skipped=0)
  # the proxy pool: masked, bytes-vs-budget (600 MB of the 900 MB
  #   webshare budget), the cooling host; the profiles; the solver
  #   quota's bad rate (2/4) + the demotion flag
  # the breaker: 2 challenges on one (exit, host) -> the open state
  #   PERSISTED; a NEW client on the same path raises Deferred
  #   WITHOUT running a rung; needs_attention's six lines (a patched
  #   flare health + the per-host config)
  # the three buttons enqueue ACCESS_SELFTEST/PROXY_HEALTH/
  #   PROXY_REFRESH; the Maps purpose enqueues MAPS_PLAN with the
  #   speced payload + the city; the source labels

  $ uv run pytest    # full suite after the last ruff pass
  1625 passed / 0 failed / 3 skipped   (junitxml: tests=1625 failures=0 errors=0 skipped=3)
  # +14 over M10.9.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/ui/queries.py src/buyerintel/ui/actions.py src/buyerintel/ui/pages/system.py src/buyerintel/ui/pages/search.py src/buyerintel/ui/pages/mission_control.py src/buyerintel/access/client.py src/buyerintel/enrich/fetch.py tests/test_ui_access.py tests/test_ui_system.py
  All checks passed!
  ```

  Rule A4: no new external format - the models (Proxy/ProxyHostState/
  FingerprintProfile/AccessAttempt/CaptchaSolve/SearchRun), stats.py's
  deferred_jobs, quota_rows, VERIFIED, the budgets and the enqueue
  contract verified by INSPECTING the installed code and logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row, 9
  choices): the breaker persistence (above); the tab's rung status
  from recorded attempts (never live probes from a render); the
  buttons enqueue-only (M10.9.3 lands the handlers); the source
  FILTER keeps the raw strings (the labels are display-only); the
  MAPS_* gate mapping stays for M10.9.3.

- [x] **M10.9.1** (2026-12-03) (section 13.1 + line 422 + line 721,
  task line 702) the remaining CLI commands: access-selftest,
  captcha-quota, captcha-test, engines-verify. `access/selftest.py`
  (NEW): `selftest_rows` - the component | state | detail table:
  rungs 1-6 (ok / unavailable with a NAMED reason / flaresolverr_down
  - rung 4's probe is the import check with M10.5.3's wording; rung
  5 = the FlareSolverr health; rung 6 = at least one solver: a key
  or llm_vision), the proxies row ('none configured' honestly),
  --engines (VERIFIED -> ok 'verified=live'; the rest ->
  parser_pending WITH the adapter's own written reason) and
  --challenges (the captured kinds ok; the pending kinds honest);
  `quota_rows` - the ledger's UTC windows per provider (used/left
  today + this month, the caps from the config, the demotion);
  `run_captcha_test` - the LIVE solver smoke (never run by tests,
  line 422; requires --url - the vendors host no demo pages; the
  token printed ONLY masked). `access/verify.py` (NEW):
  `verify_rows` - the engines' SAVED FIXTURES re-parsed through the
  adapters (17.6.4; offline by design; zero parsed results = fail;
  exit 1 on a fail, 2 on a bad invocation; --all and --engine).
  Acceptance (line 721, run LIVE on this machine):

  ```text
  $ uv run buyerintel access-selftest
  ok                rung 1                 200, 577 bytes
  ok                rung 2                 impersonate, 573 bytes
  ok                rung 3                 browser page fetched, 1973 bytes
  ok                rung 4                 the stealth extra imports
  flaresolverr_down rung 5                 flaresolverr_down: http://localhost:8191 unreachable (ConnectError)
  ok                rung 6                 solvers available: llm_vision
  none configured   proxies                no active proxies (...)

  $ uv run buyerintel access-selftest --engines
  (the same rungs + every engine: bing/duckduckgo/naver/osm/
  yahoo_japan = ok verified=live; baidu/brave/google/google_maps/
  searxng/yandex = parser_pending with each adapter's written
  reason) - no fail line

  $ uv run buyerintel engines-verify --all
  ok           bing           fixtures=1   verified=live       10 results parsed
  ok           naver          fixtures=1   verified=live       19 results parsed
  ok           osm            fixtures=1   verified=live       fixtures present
  ok           yahoo_japan    fixtures=1   verified=live       9 results parsed
  no_fixtures  duckduckgo     fixtures=0   verified=live       ...
  pending      baidu/brave/google/google_maps/searxng/yandex (each with its reason)

  $ uv run buyerintel captcha-quota
  provider     used today left today used month left month  demoted
  anticaptcha           0        100          0       2500  false
  capmonster/capsolver/nopecha/twocaptcha (the same shape)

  $ uv run pytest tests/test_access_selftest.py -q
  15 passed   (junitxml: tests=15 failures=0 errors=0 skipped=0)
  # the rungs over INJECTED probes (A7 - the real probes hit the
  #   live web and belong to the command); --rung filters; the
  #   proxies row lists the pool; the engines' verified=live vs
  #   parser_pending rows; the challenge kinds' rows
  # captcha-quota: 2 today + 1 earlier-this-month seeded -> used
  #   today 2 / month 3 / left 98; the CLI prints the ledger
  # engines-verify: the REAL repo fixtures re-parsed; a garbage
  #   fixture -> fail + exit 1; an unknown engine -> exit 2
  # captcha-test: --help only (a live command, never run by tests)

  $ uv run pytest    # full suite after the last ruff pass
  1611 passed / 0 failed / 3 skipped   (junitxml: tests=1611 failures=0 errors=0 skipped=3)
  # +15 over M10.A.5; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/selftest.py src/buyerintel/access/verify.py src/buyerintel/cli.py tests/test_access_selftest.py tests/test_webshare.py
  All checks passed!
  ```

  Rule A4: no new external format - the plumbing contracts
  (rung2/rung3_kwargs's profile keys, generate_profile, the ledger's
  windows, build_solvers's key handling, VERIFIED + the fixtures
  layout) verified by INSPECTING the installed code and logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row, 9
  choices): the probe target example.com; rung 4 = the import
  check only; the proxies row rides the full run only; captcha-test
  requires --url and masks the token; AND the test-pollution fix -
  test_webshare's CLI test had synced the fake server's proxies
  into the dev DB (3 rows, now deleted; the test pinned to
  session_db).

- [x] **M10.A.5** (2026-12-03) (section 17.3 + 17.4, task line 830)
  capture-all + capture_plan.yaml + the capture report. `src/
  buyerintel/access/capture_all.py` (NEW): `generate_plan` (the plan
  on first run: for every engine two product queries from the
  ontology catalog - config/products.yaml - one region-specific
  query for the engines that have a region, one nonsense query for
  the no-results page; for Maps Cairo + Istanbul x two keywords;
  for Google API and Brave API one call each IF the keys exist) -
  the item URLs ONLY from the repo-documented formats (A4:
  router._ddg_url, capture.SERP_URLS, the CSE endpoint, the brave
  API, the Maps search URL confirmed LIVE today) - the engines
  WITHOUT one (brave HTML, yandex, baidu, google_html) are planned
  url=null and reported PENDING (never invented). `run_capture_all`
  (--only ENGINE, --resume): every page through the access layer AT
  NORMAL PACING (the v2 fetch - purpose/session_key/host_class
  through AccessClient: the pacing buckets, the breaker ->
  Deferred, the profiles), the fixtures under tests/fixtures/
  search/live/<engine>/ or tests/fixtures/maps/ with the metadata
  (browser_rung_ran from the attempts), the challenge/consent pages
  saved as THEIR OWN fixtures (M10.4.2's feed), the log lines
  appended to docs/M10_CAPTURE_LOG.md, resumable via
  data/capture_state.json (written after EVERY item), Deferred
  rows continue the run, and data/capture_report.md (engine |
  pages captured | challenge kinds seen | parser tests present |
  status) with the engines-verify note (the command is M10.9.1 -
  it runs via subprocess when it exists, pending until then).
  `buyerintel capture-all [--only ENGINE] [--resume]` (the CLI).
  Acceptance: with fake adapters and a local fixture server the
  command captures every planned page, writes the log lines and
  the report, resumes after an interruption without repeating
  finished captures, and a challenge page met on the way is saved
  as its own fixture. Proof:

  ```text
  $ uv run pytest tests/test_capture_all.py -q
  15 passed   (junitxml: tests=15 failures=0 errors=0 skipped=0)
  # the plan: every engine (2 product + 1 no-results), yandex's
  #   region item (Russia), Cairo+Istanbul x 2 keywords, NO api
  #   items without keys + WITH keys both api engines appear;
  #   url-less engines planned honestly (brave url=None, bing/
  #   duckduckgo url built); the plan generation is idempotent
  # THE RUN over the local fixture server: every planned page
  #   captured (fixture html + metadata), the log lines (one per
  #   processed item), the report's table (pages/challenge kinds/
  #   parser tests/status) + the engines-verify note
  # RESUME: the second run makes ZERO fetch calls; removing ONE
  #   item's state entry redoes EXACTLY that one (1 call)
  # the challenge page: detect() -> its OWN fixture under
  #   tests/fixtures/challenges/<kind>/, the kind in the row + log
  # Deferred (the breaker) -> the row deferred, the run CONTINUES;
  # BlockedError -> the outcome, no crash; --only bing -> only bing
  # the DEFAULT fetch: FetchLadder.fetch with purpose=session_key=
  #   host_class (the v2 pacing/breaker/profiles apply)
  # the api items: through the repo's adapters (fetch_api), the
  #   JSON results saved as the fixture
  # the CLI: --only bing -> the summary + the report path

  $ uv run pytest    # full suite after the last ruff pass
  1596 passed / 0 failed / 3 skipped   (junitxml: tests=1596 failures=0 errors=0 skipped=3)
  # +15 over M10.A.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/capture_all.py src/buyerintel/cli.py tests/test_capture_all.py
  All checks passed!
  ```

  Rule A4: the Maps search URL + the duckduckgo html endpoint
  verified LIVE today (200/202 with real pages - logged in
  `docs/M10_CAPTURE_LOG.md`); the other URL formats are the
  repo's own documented ones. Deviations (one DECISIONS row, 9
  choices): the url-less engines planned honestly (pending, never
  invented); the product queries from the ontology catalog in the
  persona's style; the live capture campaign itself is the
  OWNER's run (this session verified the formats live; the
  acceptance ran with fakes); the screenshot file rides the
  rung's page_action (the metadata records browser_rung_ran);
  engines-verify noted pending until M10.9.1.

- [x] **M10.A.4** (2026-12-03) (section 17.4, task line 829)
  proxy-sync-webshare. `src/buyerintel/access/webshare.py` (NEW):
  `fetch_webshare_proxies` (page through
  <base>/api/v2/proxy/list/?mode=direct&page=N&page_size=25 with
  `Authorization: Token <key>` - the Webshare docs' header,
  CONFIRMED from apidocs.webshare.io opened TODAY; pagination by
  the page counter stopping at a null `next`, max_pages=40),
  `build_webshare_entry` (VALID proxies only - valid=False and
  incomplete results skipped; the tags
  kind=datacenter source=webshare budget=webshare + country from
  country_code), `write_webshare_file` (data/proxies.webshare.txt,
  LF - the FILE carries the credentials, that is its gitignored
  purpose), `sync_webshare` (write + sync_file_proxies over the
  COMBINED files - sync_file_proxies kills file rows absent from
  the given entries, so config/proxies.txt's entries ride along).
  The proxy table holds url_hash + the masked display - the
  password reaches NO log, NO output, NO database row (each pinned
  by a test). `buyerintel proxy-sync-webshare` (the CLI: honest
  without a key - "run setup-keys"; exit 1 on a sync failure);
  `PROXY_SYNC_WEBSHARE` (the job - skipped honestly without a
  key) + the daily `proxy_sync_webshare` scheduler task (ONLY
  enqueues, dedupe key - 04_M9 6.4); config/access.yaml's
  proxies.files gains data/proxies.webshare.txt (the daily
  PROXY_REFRESH re-reads it automatically). AND the M10.A.2
  correction: setup_keys's Webshare probe now sends
  `Authorization: Token <key>` (the raw token was WRONG - the
  docs confirmed it; the M10.A.2 DECISIONS row amended as it
  reserved). Acceptance: a fake Webshare server covers pagination,
  invalid proxies skipped, a 401 giving a clear message, and a
  credential never reaching a log or the database. Proof:

  ```text
  $ uv run pytest tests/test_webshare.py tests/test_setup_keys.py -q
  23 passed   (junitxml: tests=23 failures=0 errors=0 skipped=0)
  # pagination: pages 1+2 fetched (mode=direct on every call,
  #   `Token good` on every call), 4 results
  # entries: 2 of page 1's 3 built (valid=False skipped), the tags
  #   kind/datacenter + source/webshare + budget/webshare
  # 401: "webshare 401: authentication failed - check
  #   webshare_api_key (...)" - and NEVER the key itself
  # the line format: http://u:p@addr:port country=US kind=datacenter
  #   source=webshare budget=webshare; the file LF, one line per proxy
  # the sync: written=2, added=2; the proxy ROWS contain NO password
  #   (display masked u:***@); the caplog carries NO password, no Token
  # the sync is idempotent (added=0 the second time); the OTHER
  #   files' proxies survive (3 rows active, none killed)
  # config: data/proxies.webshare.txt IS one of proxies.files
  # the CLI: honest without a key (setup-keys mentioned); with the
  #   fake: exit 0, the file written, the output masked (A3)
  # the daily task: TASKS['proxy_sync_webshare'](session) ->
  #   'enqueued=1', one PROXY_SYNC_WEBSHARE work item

  $ uv run pytest tests/test_proxy_cli.py tests/test_proxy_selection.py tests/test_proxy_loaders.py tests/test_sched.py tests/test_sched_m9.py tests/test_proxy_health.py tests/test_proxy_feedback.py tests/test_access_attempts.py
  100 passed   (the config change broke nothing)

  $ uv run pytest    # full suite after the last ruff pass
  1581 passed / 0 failed / 3 skipped   (junitxml: tests=1581 failures=0 errors=0 skipped=3)
  # +12 over M10.A.3; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check <the 7 touched files>
  All checks passed!
  ```

  Rule A4: the endpoint + header + response schema confirmed from
  the Webshare API docs (apidocs.webshare.io, opened TODAY); the
  401 shape captured live (M10.A.2's row) - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row, 7
  choices): the M10.A.2 auth-header correction (Token, not raw);
  the combined-files sync (the dead-mark interaction); the
  budget=webshare tag; the daily task enqueues (the repo's rule);
  the no-key paths are honest skips (exit 0), never failures.

- [x] **M10.A.3** (2026-12-03) (section 17.4, task line 828)
  FlareSolverr lifecycle. `src/buyerintel/access/
  flaresolverr_admin.py` (NEW): `latest_tag` (the releases/latest
  redirect - 302 -> tag/<tag>, NO API token; asset URL derived from
  the tag), `install` (download the zip, extract to
  tools/flaresolver/ REPLACING - never merging - and record the
  release tag into version.txt), `start_process` (spawn, poll the
  health JSON until ready, record the version the process REPORTS;
  kill + FlareSolverrError on timeout - honest), `maybe_update`
  (replace only when the latest tag is DEFINITELY newer - a parsed
  vA.B.C compare; never downgrade; unparseable = no-op), and
  `FlareWatchdog` (health every 60 s, restart at most once per
  10 min, only when the exe is installed; tick returns up |
  restarted | restart_skipped | down_no_exe | restart_failed with
  the now injected so the rate limit is testable). The worker:
  `run_worker` consults `maybe_start_watchdog` once at start - a
  daemon thread ONLY when tools/flaresolverr/flaresolverr.exe is
  installed (in CI: None - no thread, no HTTP; the existing worker
  tests untouched), stopped+joined at exit. CLI:
  flaresolverr-install / -start / -update (honest failures, exit 1).
  Acceptance: tests against a fake release server and a fake
  flaresolverr executable cover install, start, health, crash and
  restart, update. Proof:

  ```text
  $ uv run pytest tests/test_flaresolverr_admin.py -q
  13 passed   (junitxml: tests=13 failures=0 errors=0 skipped=0)
  # latest_tag from a 302 redirect (the fake release server's call
  #   recorded); install: download -> extract -> the tag recorded,
  #   the fetched URL ends with /releases/download/<tag>/
  #   flaresolverr_windows_x64.zip; install REPLACES (the stale
  #   file gone, never merged)
  # start with the fake exe: polls to ready, records the version it
  #   REPORTS (vTEST) into version.txt; a start with nothing
  #   listening: killed + FlareSolverrError within max_wait
  # update: v3.3.0 -> v9.9.9 replaced; == current: no download;
  #   v10.0.0 vs v9.9.9: NEVER downgrades
  # the watchdog: up while healthy; after the fake's crash ->
  #   restarted (the new process serves again); a second down
  #   5 s later -> restart_skipped (5 < 600); 700 s later ->
  #   restarted again; without the exe: down_no_exe, no restart
  # the worker hook: run_worker consults maybe_start_watchdog (a
  #   real run_worker(factory, once=True) call)

  $ uv run pytest tests/test_flaresolverr.py tests/test_worker.py
  (the neighbors: 26 + 13 - all pass with the hook in place)

  $ uv run pytest    # full suite after the last ruff pass
  1569 passed / 0 failed / 3 skipped   (junitxml: tests=1569 failures=0 errors=0 skipped=3)
  # +13 over M10.A.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/flaresolverr_admin.py src/buyerintel/pipeline/worker.py src/buyerintel/cli.py tests/test_flaresolverr_admin.py
  All checks passed!
  ```

  Rule A4: the releases/latest redirect followed LIVE today (302 ->
  tag/v3.5.2, no API token) - logged in `docs/M10_CAPTURE_LOG.md`
  (the health-JSON shape from M10.5.4's live capture). Deviations
  (one DECISIONS row, 6 choices): install records the TAG (the
  running process's reported version is recorded by start/watchdog
  - starting the exe at install time would need a Chrome);
  maybe_update never downgrades and never guesses on an
  unparseable version; a FAILED watchdog restart does not consume
  the 10-minute window (one ATTEMPT per 10 min for a wedged exe).

- [x] **M10.A.2** (2026-12-03) (section 17.2 Keys row + task line
  827) buyerintel setup-keys - the keys wizard. For each provider
  with a missing key: open its sign-up or key page with the default
  browser (NopeCHA dashboard, Webshare API keys, Brave API keys,
  Google Programmable Search control panel), prompt with hidden
  input (getpass), test the key with ONE harmless call, write it to
  config/secrets.yaml (a TEXT line edit - the comments survive),
  then restrict the file with icacls to the current user. Enter
  skips a key. `src/buyerintel/setup_keys.py` (NEW): the four
  providers (nopecha / webshare / brave / google - google takes the
  api key AND the cx id together), `validate_key` (the probe rides
  the key in a HEADER only - never a URL; states written | invalid |
  network | skipped | already), `write_secrets_key`,
  `restrict_file` (icacls /inheritance:r /grant:r; chmod 600
  elsewhere). A4: all four endpoints CONFIRMED LIVE today
  (unauthenticated, harmless - the shapes logged in the capture
  log): nopecha /v1/status 401 {"error":15,...}; webshare's
  proxylist 401 auth-required; brave's 422 names
  `x-subscription-token`; google's 400 via the X-goog-api-key
  HEADER. Acceptance: fake-local-server tests cover valid, invalid
  (401), skipped, network error, and the key never appears in
  output, logs or process arguments. Proof:

  ```text
  $ uv run pytest tests/test_setup_keys.py -q
  11 passed   (junitxml: tests=11 failures=0 errors=0 skipped=0)
  # valid: all four written, the comments kept, the sign-up pages
  #   opened (nopecha's first), exactly 4 validation calls, the rows
  #   carry NO key value
  # invalid (401): state invalid with the HTTP code in the detail,
  #   NOTHING written; skipped (Enter): state skipped, ZERO http
  #   calls; network error: state network, nothing written, no crash
  # already-set: left alone; the key never in sys.argv; the secrets
  #   writer preserves comments byte-for-byte (LF); restrict_file:
  #   the icacls command shape pinned + a REAL icacls run on a tmp
  #   file; the CLI: all skipped on empty input, and with a valid
  #   key: 'written' shown, the key value NEVER echoed (A3)

  $ uv run buyerintel setup-keys --help
  For each missing key: open its sign-up page, prompt with hidden
  input, test the key with one harmless call, write it to
  config/secrets.yaml and restrict the file to the current user ...

  $ uv run pytest    # full suite after the last ruff pass
  1556 passed / 0 failed / 3 skipped   (junitxml: tests=1556 failures=0 errors=0 skipped=3)
  # +11 over M10.A.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/setup_keys.py src/buyerintel/cli.py tests/test_setup_keys.py
  All checks passed!
  ```

  Rule A4: the four endpoints verified live TODAY (one harmless
  unauthenticated call each - no key exists yet), logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row, 8
  choices): `webshare_api_key` is a NEW secrets name (nothing reads
  it yet - M10.A.4 must read this name); google's key rides the
  `X-goog-api-key` header (never a URL); webshare auth = the RAW
  token (no Bearer prefix; amended if M10.A.4 shows otherwise); the
  nopecha path = /v1/status (both answered live); the secrets write
  keeps comments (text line edit, not a yaml re-dump); a skipped
  provider still had its page opened (the task's order).

- [x] **M10.A.1** (2026-12-03) (section 17 + 17.3, task line 826)
  scripts/setup.ps1 + buyerintel setup-check. `scripts/setup.ps1`
  (NEW, Windows PowerShell 5.1 compatible, no admin): the 12 steps -
  prerequisites (git, uv with the auto-install), setup-check, uv
  sync, scrapling install, the config files (secrets.yaml/proxies.txt
  /.env copied from the templates only when missing),
  FlareSolverr (download from the releases/latest stable URL, extract
  to tools/flaresolverr/, start, a 60 s ready poll), db-upgrade,
  setup-keys, the proxies, the scheduled tasks, capture-all (only
  with -Capture), access-selftest, SETUP_REPORT - each reporting ok /
  skipped / failed with a reason, logged to data/logs/setup-*.log
  (A3: names and outcomes only, never secret values), finishing with
  the plain-language summary. -DryRun lists every step and changes
  NOTHING (not even the log file); -SkipFlareSolverr leaves step 5
  out; -Reset removes ONLY what setup created (tools/flaresolverr/,
  the setup logs, the template-identical config files - an
  owner-edited file is KEPT). All the testable logic lives in
  `src/buyerintel/setup.py` (NEW): prerequisites() - 12 rows of
  {name, state: ok|missing|unknown, detail with the remedy, key NAMES
  only (A3)}; reset_created(); append_gitignore_needs(). `buyerintel
  setup-check` (cli.py) prints the rows + the counts. Acceptance:
  the PowerShell parses cleanly, -DryRun lists every step and changes
  nothing, running the real script twice leaves the same state.
  Proof:

  ```text
  $ [System.Management.Automation.Language.Parser]::ParseFile(setup.ps1)
  PARSE-OK   (no errors - the exact acceptance check, as a test)

  $ .\scripts\setup.ps1 -DryRun -SkipFlareSolverr
  [dry-run] would: prerequisites: git, uv (install uv if absent)
  [dry-run] would: uv sync
  [dry-run] would: browser install (uv run scrapling install)
  [dry-run] would: config files (access.yaml, secrets.yaml, proxies.txt, .env)
  [dry-run] would: buyerintel db-upgrade ... (every step listed; the
  # directory snapshot before/after IDENTICAL - the test asserts it)

  $ .\scripts\setup.ps1 -SkipFlareSolverr   # run 1: created secrets.yaml,
  # proxies.txt, .env; run 2: "all present" - the snapshot compare showed
  # run 2 changed NOTHING beyond run 1's created files

  $ uv run buyerintel setup-check
  ok       git                    C:\Program Files\Git\cmd\git.EXE
  ok       uv                     ...\uv.EXE
  ok       python dependencies    the project imports (uv sync done)
  unknown  scrapling browsers     ... - run uv run scrapling install
  ok       config access.yaml     config\access.yaml
  missing  config secrets.yaml    copy from config/secrets.example.yaml ...
  missing  config proxies.txt     optional; setup creates a commented template
  missing  .env                   copy from .env.example
  ok       .gitignore             the local state files are ignored
  ok       database revision      current at 0006_access_tables
  missing  FlareSolverr           not installed; setup downloads it ...
  missing  solver keys            no keys set yet - buyerintel setup-keys ...
  setup-check: 12 prerequisites (5 missing, 6 ok, 1 unknown)

  $ uv run pytest tests/test_setup.py -q
  6 passed   (junitxml: tests=6 failures=0 errors=0 skipped=0)
  # the parse test; the DryRun snapshot test (every step listed, no
  # change); reset_created (the template-identical file removed, the
  # owner-edited kept, the dry run removes nothing); the
  # prerequisites rows (every name, the states, A3: the fake key
  # VALUE never in the output); the setup-check CLI

  $ uv run pytest    # full suite after the last ruff pass
  1545 passed / 0 failed / 3 skipped   (junitxml: tests=1545 failures=0 errors=0 skipped=3)
  # +6 over M10.5.6; the 3 skips are tests/test_coverage_gate.py without a .coverage
  # NOTE: the FIRST full-suite run failed the two rung-4 library tests -
  # the real setup run's bare `uv sync` had pruned the stealth extra
  # (botasaurus); fixed (the script syncs --extra stealth) and re-run

  $ uv run ruff check src/buyerintel/setup.py src/buyerintel/cli.py tests/test_setup.py
  All checks passed!
  ```

  Rule A4: the script's one external format (the FlareSolverr
  download URL) verified LIVE today - a HEAD request to
  releases/latest/download/flaresolverr_windows_x64.zip returned 200
  with Content-Length 378135875 - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row, 9
  choices): the twice-run acceptance was demonstrated with
  -SkipFlareSolverr (the full un-skipped run - the 378 MB download +
  the browser downloads + the interactive setup-keys - is the
  owner's one-time run, not a CI action); -DryRun writes no log
  file; the not-yet-implemented commands (setup-keys,
  proxy-sync-webshare/proxy-refresh, register_tasks.ps1,
  capture-all, access-selftest, SETUP_REPORT) report skipped with
  the later task named; setup's sync step runs `uv sync --extra
  stealth` - the spec's bare `uv sync` (17.2) PRUNES the stealth
  extra (rung 4's botasaurus), proven live when the first full
  suite after a real setup run failed the two rung-4 library tests;
  setup must leave the ladder complete.

- [x] **M10.5.6** (2026-12-03) (section 5 + 10.2 step 2 + 10.8 + S9 +
  13.1, task line 681) config wiring for pacing and the breaker;
  access-stats. The config and the client internals were ALREADY
  shipped (M10.0.3's access.yaml block + M10.5.1's _pace/_breaker_*)
  - this task added the WIRING PINS the acceptance names and the
  stats. Pins: the shipped pacing table == the spec's section-5 table
  VERBATIM (as pydantic's tuples) and well formed; the breaker ==
  {challenges: 3, window_minutes: 10, breaker_minutes: 60}; the
  bucket hands rand() the configured [min, max] of ITS OWN
  host_class bucket; the breaker's WINDOW forgets hits older than
  window_minutes (two hits 11 min apart never open at challenges=2,
  two within 10 do), opens for exactly breaker_minutes (the
  Deferred.until asserted), and is per (exit, host). `access/
  stats.py` (NEW): access_stats(session, days) - per (host, rung):
  attempts, successes (outcome='ok'), challenges (challenge IS NOT
  NULL), solves used (solver IS NOT NULL), bytes - over the
  access_attempt rows of the last N days; deferred_jobs(session) -
  the deferrals as a SEPARATE aggregate from work_item (a deferral
  leaves NO access_attempt row and a WorkItem has no host - the
  DECISIONS row): deferred_now (queued rows with deferrals>0),
  total_deferrals, earliest_resume, the reasons. `buyerintel
  access-stats [--days N]` (13.1): the aligned host/rung table + the
  deferrals line; an empty DB prints 'no attempts recorded in the
  last N days'. Acceptance: tests for the buckets and the breaker
  threshold, and a stats query over seeded rows. Proof:

  ```text
  $ uv run buyerintel access-stats --days 7
  no attempts recorded in the last 7 days
  deferrals: 0 deferred now, 0 total; earliest resume -

  $ uv run pytest tests/test_access_stats.py -q
  10 passed   (junitxml: tests=10 failures=0 errors=0 skipped=0)
  # the shipped pacing table == the spec's (google_serp [25,45] ...
  # default [2,5]), well-formed bounds; the breaker == {3, 10, 60}
  # the bucket hands rand the configured bounds ([(25, 45), (2, 5)])
  # the breaker window: 11-min-apart hits never open, 5-min do, the
  # open duration == breaker_minutes, per (exit, host)
  # access_stats over seeded rows: per (host, rung) counts, the 8-day
  # row out at days=7, in at days=30; deferred_jobs: deferred_now=2,
  # total=4, the earliest resume, the reasons
  # the CLI: the table + the deferrals line (exit 0); an empty DB is
  # honest; --help covered by the smoke suite

  $ uv run pytest    # full suite after the last ruff pass
  1539 passed / 0 failed / 3 skipped   (junitxml: tests=1539 failures=0 errors=0 skipped=3)
  # +10 over M10.5.5; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/stats.py src/buyerintel/cli.py tests/test_access_stats.py
  All checks passed!
  ```

  Rule A4: no new external format - the shipped config, the client's
  bucket/breaker internals and the access_attempt columns verified by
  INSPECTING the installed code and reading sections 5/10.2/10.8/S9
  today - logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one
  DECISIONS row): the deferrals aggregate is a separate line from
  work_item, not a per-host column (no per-host deferral data exists).

- [x] **M10.5.5** (2026-12-03) (section 10.1 + task line 680)
  FetchLadder v2 + the jobs' Deferred catch. `FetchLadder.fetch`
  extended with section 10.1's optional arguments (purpose,
  session_key, country, host_class, actions, accept): ANY of them
  given routes the call through `AccessClient.get` - the loop of 10.2
  over the rungs built by build_rungs, with the REAL picker
  (`selection.make_pick_context`: the proxy from ProxySelector.choose
  - 7.3's policy, the sticky binding, the weighted pick - and the
  profile from take_profile + record_use, handed to the client as the
  SPEC dict keyed by the DB row's int id) and the proxy feedback
  report (`selection.make_report` - 7.4). With NONE of them the
  behavior is EXACTLY as before (A8's verbatim example; the old
  ladder stays the default path; the reading is a DECISIONS row).
  `Deferred` flows out of fetch() (it is NOT a BlockedError - the
  MROs verified) and the fetch helpers re-raise it ahead of their
  broad handlers (probe's _ladder_fetch - which would otherwise mask
  it as RuntimeError - and _load_page, expo_refresh._fetch_website,
  profile_follow, domain_find's verify loop, engine.fix_name_guess).
  `_defer.catches_deferred` (the spec's deferred_outcome conversion)
  applied to the 10 fetching/searching handlers: SOURCE_PROBE,
  MINE_SOURCE, EXPO_REFRESH, PROFILE_FOLLOW, DOMAIN_FIND, SEARCH_RUN,
  SOURCE_SEED, ENRICH_LIGHT, ENRICH_DEEP, PEOPLE. Acceptance: the
  full existing suite still passes and a job-level test shows
  Deferred becoming retry. Proof:

  ```text
  $ uv run pytest tests/test_ladder_v2.py -q
  26 passed   (junitxml: tests=26 failures=0 errors=0 skipped=0)
  # fetch(url) = the old ladder (the old rung runs, no client built);
  # EACH v2 argument routes through the client (session/config/rungs/
  # pick_context/report recorded); min_visible_chars/only_rung keep
  # the old path; AccessError propagates AS a BlockedError; Deferred
  # propagates; the v2 loop runs END TO END with the real client +
  # real picker over a fake rung (the FetchResult with the attempt)
  # make_pick_context: the proxy + the spec-dict profile (row id),
  # the sticky binding holds (the same session_key -> the same
  # proxy), direct mode goes direct; make_report records the feedback
  # the Deferred pass-through: _load_page, _ladder_fetch (never a
  # RuntimeError), _fetch_website, follow_profile, find_domain's
  # verify, fix_name_guess
  # THE ACCEPTANCE, job level: SOURCE_PROBE / SEARCH_RUN /
  # ENRICH_LIGHT with a Deferred-raising fetch -> JobOutcome(
  # status='retry', run_after=until, result.deferred=True); all 10
  # handlers audited for the catch; the REAL handler through the REAL
  # worker: deferred, status queued, attempts NOT consumed
  # (the decorator is registered - REGISTRY[job_type] is the wrapped fn)

  $ uv run pytest    # full suite after the last ruff pass
  1529 passed / 0 failed / 3 skipped   (junitxml: tests=1529 failures=0 errors=0 skipped=3)
  # +26 over M10.5.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check <the 12 touched files>
  All checks passed!
  ```

  Rule A4: no new external format - the contracts verified by
  INSPECTING the installed code (the client's profile-dict contract,
  the picker/report signatures, take_profile/record_use's commit and
  uuid-id facts, the Deferred/AccessError MROs) and reading section
  10.1 today - logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one
  DECISIONS row, 8 choices): the old ladder stays the default path
  (A8's verbatim example pins it) - the v2 loop serves the v2-style
  calls; the picker returns the spec dict keyed by the ROW id; the
  enrich engine's per-company isolation still swallows a side fetch's
  Deferred (one stage's deferral must not kill the sweep);
  capture_page/capture-serp keep only_rung (their v2 routing is
  M10.6's step).

- [x] **M10.5.4** (2026-12-02) (section 10.4 + task line 679, bug B9)
  FlareSolverr adapter fix and features. `access/flaresolverr.py` (NEW):
  the adapter with `health()` (GET /, the ready JSON cached 60 s; DOWN
  is not cached - a transient outage recovers on the next call; down ->
  the rung reports `unavailable: flaresolverr_down`, never an abort),
  `request_get` (POST /v1 with maxTimeout in MILLISECONDS, session,
  session_ttl_minutes, cookies as {name, value}, the credential-less
  proxy object), `create_session`/`destroy_session`/`session_for` (one
  session per (host, profile, PROXY); the proxy rides ON THE CREATE
  with credentials - the README: request.get refuses username/password
  AND ignores its proxy when a session is set), `destroy_for_profile`
  (wired into profiles.retire - a down service never breaks a retire),
  concurrency 1 (a bounded semaphore - the README: a browser per
  request without a session), and `rung5(url, ctx) -> RungResponse`
  reading the page from `solution['response']` - BUG B9: the old code
  read `solution['html']`, a key the documented shape has no entry
  for, and returned NOTHING; the legacy enrich path got the same fix
  (response before the old html fallback). `plumbing.py` gains
  flaresolverr_session_proxy_object (sessions.create's credential
  form). The CLIENT: RungResponse gains an additive user_agent field;
  _store_cookies prefers it (the earning UA is FlareSolverr's - the
  README's clearance warning: the cookie is bound to that UA); the
  CHALLENGE_CLOUDFLARE escalation to rung 5 marks the challenge solved
  so the returned cookies+UA land in session_state (10.6: a solved
  challenge stores cookies). `flaresolverr-check` (13.1) prints the
  version + userAgent, exits 1 when down; `scripts/
  start_flaresolverr.ps1` -Mode exe|docker -Path <folder> starts the
  service (the README's docker command verbatim, 127.0.0.1-bound) and
  waits for the health endpoint. Acceptance: the failing test first,
  then green; the fake-server tests of 10.6. Proof:

  ```text
  $ uv run pytest tests/test_flaresolverr.py -q
  26 passed   (junitxml: tests=26 failures=0 errors=0 skipped=0)
  # health: the version+userAgent reported, cached 60 s (3 answers, 1
  # GET), the cache expiry honored, down -> 'flaresolverr_down', a
  # JSON without the ready signal is not ready
  # request.get: the solution returned, cmd/url/maxTimeout(ms) on the
  # wire, an error status raises the service's message, the proxy
  # parameter credential-less only, session+session_ttl_minutes only
  # with a session
  # sessions: create+destroy recorded, one session per
  # (host, profile, proxy), destroy_for_profile clears the map and
  # survives a down service
  # concurrency: two threaded calls do NOT overlap (the semaphore)
  # BUG B9, the failing-test-first: rung5 reads solution['response']
  # (the fake carries NO 'html' key - the old code returned nothing)
  # -> RungResponse(html, status 200, cookies, user_agent, final_url)
  # rung5: down = the recorded technical skip; the credential proxy
  # dropped with the 7.5 note; with sessions the proxy rides the
  # CREATE (username/password present) and request.get carries none;
  # the stored cookies ride as {name, value}; build_rungs respects
  # the rung5 flag
  # the client: the rung-5 ok lands the cookies + FLARE UA in
  # session_state; the legacy enrich rung5 also reads response
  # flaresolverr-check: the version+agent printed (exit 0), down ->
  # exit 1 with the reason; the create-proxy-object credential form

  $ uv run pytest    # full suite after the last ruff pass
  1503 passed / 0 failed / 3 skipped   (junitxml: tests=1503 failures=0 errors=0 skipped=3)
  # +26 over M10.5.3; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/flaresolverr.py src/buyerintel/access/rungs.py src/buyerintel/access/plumbing.py src/buyerintel/access/client.py src/buyerintel/access/profiles.py src/buyerintel/enrich/fetch.py src/buyerintel/cli.py tests/test_flaresolverr.py
  All checks passed!
  ```

  Rule A4: the FlareSolverr README (opened today, fetched in full and
  saved) - solution.response/userAgent/cookies, request.get's params,
  the sessions.create credential support, the clearance-UA warning,
  the browser-per-request memory warning - logged in
  `docs/M10_CAPTURE_LOG.md`; the health endpoint is NOT in the README
  (the spec's own words: community reports; the adapter accepts either
  signal). Deviations (one DECISIONS row, 11 choices): the lenient
  health check, DOWN not cached, the session key +PROXY (a session
  pins its exit IP), random UUID session ids, the solved_challenge
  mark on the rung-5 escalation, the reuse half (later HTTP rungs
  SENDING the earning UA + closest impersonate) DEFERRED - it would
  change the M10.5.1 _load_cookies UA-match contract (M10.3.3's
  security property); the store side is done and FlareSolverr's own
  session retains the cookies internally (the README), the legacy path
  fixed not replaced, the script untested by automation (the
  acceptance's tests are the fake-server ones).

- [x] **M10.5.3** (2026-12-02) (section 10.5 + task line 678) rung 4 as
  an optional extra. `uv add --optional stealth botasaurus` ran
  (spec-pre-approved): botasaurus 4.0.97 under [project.optional-
  dependencies] stealth - it installs AND imports on this Windows 10 /
  Python 3.12 machine (a test pins the import). `access/rung4.py`:
  `rung4(url, ctx) -> RungResponse` (the M10.5.1 contract) - the
  decorator built per call with the README-documented options (the
  proxy in the FULL credential URL form, user_agent from the profile,
  headless with the client's headed override honored, output=None so no
  files are written, raise_exception=True so failures reach the loop,
  create_error_logs=False); the scrape fn calls driver.get itself (the
  probes proved botasaurus does NOT auto-navigate) and returns
  Driver.page_html (a property). plumbing.rung4_kwargs UPDATED - the
  M10.3.2 'not installed, no kwargs' premise no longer holds: the
  mapping now emits {proxy, user_agent} with an empty note (the two
  M10.3.2 pins updated). THE BRAVE FALLBACK (the owner's request,
  verified LIVE on localhost): Google Chrome is NOT on this machine -
  `_chrome_then_brave` tries Chrome first and on the Chrome-missing
  FileNotFoundError retries through BRAVE via the decorator's
  `chrome_executable_path` (browser_decorator.py:44; resolved from
  Brave's three standard Windows paths - found under %LOCALAPPDATA%
  here); any other error propagates; with NEITHER browser the rung
  raises and the loop escalates. build_rungs includes rung 4 when the
  ladder flag is on (lazy import - a machine without the extra is
  unaffected). Acceptance: the 10.5 branches tested; the real run
  verified. Proof:

  ```text
  $ uv run pytest tests/test_rung4.py tests/test_profile_kwargs.py -q
  25 passed   (junitxml: tests=25 failures=0 errors=0 skipped=0)
  # the factory contract (proxy in the full credential form, user_agent,
  # headless, the client's headed override); no proxy/UA = no keys; the
  # html returned as a RungResponse; the unavailable report (the import
  # fails -> 'unavailable: botasaurus not installed'); the import
  # premise pinned; build_rungs respects the rung4 flag; THE BRAVE
  # FALLBACK: Chrome-missing -> Brave via chrome_executable_path (the
  # call sequence [None, 'brave.exe']), neither browser -> the raise
  # propagates, OTHER errors never trigger the fallback, the path
  # resolver finds %LOCALAPPDATA%'s brave.exe and returns None without
  # it; the M10.3.2 mapping pins updated to the verified kwargs
  # THE -m BROWSER TEST RAN (no skip): the REAL botasaurus THROUGH
  # BRAVE fetched the LOCAL page - 'calendula rung4 ok' in page_html

  $ uv run pytest    # full suite after the last ruff pass
  1477 passed / 0 failed / 3 skipped   (junitxml: tests=1477 failures=0 errors=0 skipped=3)
  # +12 over M10.5.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/rung4.py src/buyerintel/access/rungs.py src/buyerintel/access/plumbing.py tests/test_rung4.py tests/test_profile_kwargs.py
  All checks passed!
  ```

  Rule A4: the README (opened today, fetched in full) + the decorator's
  signature inspected + the LIVE Brave probes (navigation + page_html
  verified on localhost) - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): the Brave fallback (Chrome preferred
  first, Brave on the Chrome-missing error - the owner's request); no
  mapping onto botasaurus's `profile=` (Chrome-profile names, ~100 MB -
  undocumented to map, session state stays 8.4); the acceptance's
  `access-selftest` mention is task M10.9.1's CLI command - this
  task's proof is the rung's own tests (the same ok/unavailable
  branches).

- [x] **M10.5.2** (2026-12-02) (section 10.3 + 8.2 + task line 677)
  `access/rungs.py` - rungs 1 to 3 on profiles and proxies, with the
  page-action pipeline. Rung 1: `httpx.get(url, headers=profile.headers,
  proxy=..., timeout=..., follow_redirects=True)` - always on. Rung 2:
  `Fetcher.get(url, impersonate=profile.impersonate,
  stealthy_headers=True, headers=..., cookies=<the session dict>,
  proxy=<split form>, follow_redirects=True)`. Rung 3:
  `StealthyFetcher.fetch(url, <the 8.2 key set through
  plumbing.rung3_kwargs>, page_action=THE PIPELINE)` - timeout passed as
  MILLISECONDS (scrapling takes ms). The pipeline
  (`page_action_pipeline`): accept consent (9.1's detection or the
  caller's accept_consent action; the click via Playwright's
  filter(has_text=) over challenge._ACCEPT_TEXTS) -> detect and solve a
  challenge (the INJECTED solver; the token injection is access/inject.py
  - task M10.4.7, absent, so the stage notes it and continues) -> the
  caller's named actions (scroll_feed = mouse.wheel 4000px,
  click_load_more = the load-more text list, an UNKNOWN action = a note).
  scrapling's contract (read in its Stealthy session source, today):
  page_action runs AFTER navigation, its return value is DISCARDED and
  its exceptions are swallowed - so the pipeline communicates through a
  closed-over notes list which lands on RungResponse.notes (additive);
  every stage is individually try/excepted into a note. The response
  shapes are normalized in one place (httpx's .cookies.jar vs scrapling's
  tuple-of-dicts OR dict cookies). `build_rungs(cfg, ladder,
  transports=, ...)` returns the rung dict for the M10.5.1 client - rung
  1 always, 2/3 per the enrich.yaml flags, `transports` replacing the
  real libraries per rung. Acceptance: tests per rung with fake
  transports + a browser test (-m browser) for the pipeline on a local
  page. Proof:

  ```text
  $ uv run pytest tests/test_rungs.py -q
  14 passed   (junitxml: tests=14 failures=0 errors=0 skipped=0)
  # rung 1: the profile headers + the raw-form proxy + timeout +
  # follow_redirects on the wire, the response fields extracted (incl.
  # the set-cookie jar), no-proxy = no key; rung 2: impersonation +
  # stealthy_headers + the cookie dict + the SPLIT proxy credentials
  # (proxy_auth tuple), the scrapling Response extracted (incl. the
  # plain-dict cookie shape); rung 3: the 8.2 browser kwargs
  # (user_data_dir = data/profiles/<id>, the {server} proxy dict form,
  # solve_cloudflare when on, the pipeline callable); the pipeline:
  # the consent click matched on the page's own text, scroll_feed +
  # click_load_more + the unknown-action note, the challenge detected
  # + solved with the injected solver and the token NOT injected
  # (M10.4.7's note), the notes landing on the RungResponse;
  # build_rungs respects the ladder flags and satisfies the client's
  # fn(url, ctx) contract
  # THE BROWSER TEST (-m browser, ran in a real Chromium, 7.7s): the
  # REAL rung 3 + the REAL pipeline on a LOCAL http.server page -
  # post-action DOM carries the load-more button's items

  $ uv run pytest    # full suite after the last ruff pass
  1465 passed / 0 failed / 3 skipped   (junitxml: tests=1465 failures=0 errors=0 skipped=3)
  # +14 over M10.5.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/rungs.py src/buyerintel/access/client.py tests/test_rungs.py
  All checks passed!
  ```

  Rule A4: the transports + the page_action contract verified by inspect
  and by reading scrapling's source (httpx 0.28.1, the scrapling Response
  class constructed from raw parts, the Stealthy session's
  page_action-after-navigation order, patchright's Page/Locator API,
  challenge._ACCEPT_TEXTS) - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): the challenge-solve stage calls the
  solver then defers the INJECTION to access/inject.py (M10.4.7 - a
  lazy import, absent today, noted in the pipeline notes); the rung-3
  timeout in ms; RungResponse.notes as the pipeline's channel.

- [x] **M10.5.1** (2026-12-02) (section 10 + task line 676) `access/
  client.py` - `AccessClient`, the fetch-ladder v2 loop: the 10.2 steps
  (cache rules - only an `ok` outcome is ever cached, detection runs on
  every response before the store; the (exit, host) circuit breaker -
  `breaker.challenges` blocking challenges within `window_minutes` open it
  for `breaker_minutes` and the next call raises `Deferred`; the (exit,
  host class) pacing token bucket from the `pacing` table, jittered, the
  first attempt never waits; the injected proxy/profile picker with 7.4
  feedback and 8.4 cookie reuse; the start rung from the 10.7 memory -
  the last rung that worked within 7 days - else rung 1, else rung 3 for
  serp/maps on the per_host-listed hosts) with section 4.2's decision
  table driving every next action (the eleven outcome classes: ok returns;
  not_found stops; js_shell -> rung 3 same context; consent_wall -> rung 3
  + accept_consent + session persist; challenge_cloudflare -> rung 3 then
  FlareSolverr; challenge_captcha -> solve, inject the token, re-read,
  store cookies; challenge_unknown -> rotate, headed rung 3, rung 4; the
  rotations stop at `max_rotations`). The end: the first `ok` result;
  otherwise `AccessError(last_outcome, attempts)` - or `Deferred` when the
  cause is quota (a solver's retry_at), the cooldown (rate_limited
  exhaustion) or an open breaker. Failures never silent: the Attempt list
  (4.3 objects) travels on the result AND the error, and every attempt
  lands in the access_attempt table (10.8). `access/memory.py` (10.7):
  {host: {rung, at}} JSON, the 7-day window, a corrupt file is an empty
  memory. FetchResult gains attempts/status/final_url/cookies (additive
  defaults - every existing caller unchanged). The rungs are INJECTED -
  the real rungs are M10.5.2/M10.5.3. Acceptance: the loop tests of 10.6
  with fake rungs. Proof:

  ```text
  $ uv run pytest tests/test_access_client.py -q
  21 passed   (junitxml: tests=21 failures=0 errors=0 skipped=0)
  # 10.6's loop list: ok/no-cache/no-escalation + the 10.8 table row; the
  # cached page served without rung calls; not_found stops immediately;
  # network retries the same rung on a DIFFERENT proxy then escalates;
  # rate_limited rotates (max_rotations=2 -> exactly 3 attempts, 3
  # proxies) then defers on the cooldown; geo_block retries with the
  # country; the js shell reaches rung 3 with the SAME proxy+profile;
  # consent_wall reaches rung 3 with accept_consent and persists the
  # session; cloudflare climbs to FlareSolverr; the captcha solves, the
  # token rides the re-read, the cookies are stored AND reused by the
  # next get (8.4); unknown rotates to a HEADED rung 3 then rung 4;
  # hard_block stops at max_rotations; the breaker opens after 3
  # challenges and the next call raises Deferred before any rung;
  # Deferred -> JobOutcome(retry, run_after) through the M10.0.5 helper;
  # the accept-failed page is never cached (a third get re-runs the
  # rung); the pacing bucket waits once on the same (exit, host class)
  # and never on a fresh one; the memory starts the next client at the
  # remembered rung and forgets after 7 days

  $ uv run pytest    # full suite after the last ruff pass
  1451 passed / 0 failed / 3 skipped   (junitxml: tests=1451 failures=0 errors=0 skipped=3)
  # +21 over M10.4.6; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/client.py src/buyerintel/access/memory.py src/buyerintel/enrich/fetch.py tests/test_access_client.py
  All checks passed!
  ```

  Rule A4: no new external format - the loop is internal machinery; the
  reused pieces (ProxySelector.choose/report, take_profile, store/load_
  cookies, detect, record_attempt, deferred_outcome) were verified by
  inspect and logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one
  DECISIONS row, 15 choices): 'hard hosts' = the proxies.per_host-listed
  hosts; the breaker is in-memory per client (checked after the context
  pick - the key needs the exit id); a raising rung is a `network`
  outcome; the accept-failed outcome string is outside the 11 classes;
  detect runs on final_url (a solved re-read's redirect); the pacing
  table's tuning is M10.5.6; the loop has a per-URL termination cap.

- [x] **M10.4.6** (2026-12-02) (section 9.3 llm_vision bullet + task line
  671) `LLMRouter.complete_json(images=...)` + `access/solvers/llm_vision.py`
  - image CAPTCHAs through the LLM. `complete_json` gained an optional
  `images: list[bytes]`: the user message becomes OpenAI-style content parts
  (text + image_url with base64 data URLs) ONLY when images is passed (the
  plain-string path is unchanged for every existing caller); with images the
  chain is filtered to providers with `vision: true` in providers.yaml (only
  gemini has the flag) - no vision provider left = LLMError; with images the
  response cache is BYPASSED (a captcha image varies per request - a cache
  hit would replay a wrong token). A4: Gemini's OpenAI-compatibility page
  (ai.google.dev/gemini-api/docs/openai, opened 2026-12-02) documents the
  same base_url Calendula already uses and image input as content parts with
  base64 data URLs; the rate-limits page confirms a FREE usage tier exists
  with no vision gating. `LlmVisionSolver` (9.2's Solver protocol): supports
  ONLY generic_image_captcha (never image-grid challenges, 9.3 verbatim);
  takes the image as challenge.extra['image_b64'] (base64, the task_api
  convention); a fixed characters-only prompt (only the CAPTCHA image leaves,
  never a page); validates the answer's length against captcha.llm_vision
  {min_len, max_len} and every character against the named charset
  (alnum/digits/lower/upper; unknown name falls back to the strictest) - an
  implausible answer is SolverError, never submitted; Solution(kind='text').
  The demotion is NOT new code: 9.3's 'demotes itself when it is mostly
  wrong' is the M10.1.3 ledger's existing rule (last 20 solves > 60 percent
  reported_bad) through the M10.4.4 chain's is_demoted skip - tested end to
  end. build_solvers builds ONLY the order's providers by their kind (the
  registry-wide build crashed on llm_vision's no-base_url constructor);
  build_solvers() with no cfg keeps the bare registry. Acceptance: uv run
  pytest tests/test_llm_vision.py -q. Proof:

  ```text
  $ uv run pytest tests/test_llm_vision.py -q
  11 passed   (junitxml: tests=11 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: images ride the OpenAI-compat content parts (verified on
  # the wire: text part + image_url data-URL part; groq dropped - no flag);
  # no vision provider -> LLMError; images bypass the cache (2 calls, no
  # hit); no-images keeps the plain string; the solver supports only
  # generic_image_captcha (recaptcha/hcaptcha/turnstile/consent refused);
  # characters-only prompt + schema, image as decoded bytes; implausible
  # answers refused (charset violation / too long / empty); min_len
  # enforced; missing image -> SolverError; the demotion rule skips
  # llm_vision after 20 marked solves (the solver never consulted);
  # build_solvers constructs it with the config bounds

  $ uv run pytest    # full suite after the last ruff pass
  1430 passed / 0 failed / 3 skipped   (junitxml: tests=1430 failures=0 errors=0 skipped=3)
  # +11 over M10.4.5; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/llm/router.py src/buyerintel/access/solvers/llm_vision.py src/buyerintel/access/solvers/chain.py tests/test_llm_vision.py
  All checks passed!
  ```

  Rule A4: the OpenAI-compat image-input shape + the free-tier allowance
  confirmed on Gemini's docs (opened 2026-12-02) - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): the schema is
  the repo's JSON-schema subset (not the spec's schema={'text': str}
  shorthand - a Python type is not json.dumps-able); the cache bypass for
  image calls; build_solvers builds only the order's providers; the config's
  llm_vision 'types' list left as documentation (the kind restriction is
  code).

- [x] **M10.4.5** (2026-12-02) (section 9.3 line 400) `access/solvers/
  task_api.py` - the generic task-API client: `TaskApiSolver(name, *,
  base_url, key, task_types, poll_interval, max_wait_s)` - ONE client for
  the createTask/getTaskResult services (2Captcha, CapSolver, CapMonster,
  Anti-Captcha). Written against Anti-Captcha's CURRENT docs (opened
  2026-12-02): POST {base}/createTask {"clientKey", "task": {type,
  websiteURL, websiteKey}} -> errorId/taskId (errorId > 0 -> SolverError
  with the errorCode); POST {base}/getTaskResult every poll_s up to
  max_wait_s as a WALL-CLOCK deadline -> status processing|ready; the token
  from solution.gRecaptchaResponse, .token or .text (the spec's union
  verbatim); the Solution kind is 'text' only for generic_image_captcha;
  ImageToTextTask needs challenge.extra['image_b64'] (base64 body). The
  task_types map is CONFIG DATA - only Anti-Captcha's names confirmed
  (RecaptchaV2TaskProxyless, RecaptchaV3TaskProxyless, TurnstileTaskProxyless,
  ImageToTextTask; NO hCaptcha type listed there); 2captcha/capsolver/
  capmonster stay EMPTY (names differ per provider - A4 forbids seeding the
  spec's examples unconfirmed); an empty map supports NOTHING (inert).
  build_solvers(cfg) now builds PER-PROVIDER instances with the key INJECTED
  from the provider's key_secret (the M10.4.4 chain checked the key but
  never passed it - a real wiring gap found while designing this task;
  build_solvers() with no cfg keeps the bare registry shape, the M10.4.4
  test unchanged). Disabled without a key (the no_key skip - nothing sent -
  plus a defensive SolverError). Acceptance: uv run pytest
  tests/test_task_api.py -q. Proof:

  ```text
  $ uv run pytest tests/test_task_api.py -q
  9 passed   (junitxml: tests=9 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE (fake 127.0.0.1 server): createTask (clientKey + task
  # body verified on the wire) -> poll getTaskResult (processing, then
  # ready) -> the token from gRecaptchaResponse, taskId 4242, provider
  # 'anticaptcha'; the token/text union (both fields); createTask errorId
  # -> SolverError with the code; the poll timeout (processing forever)
  # -> SolverError on the deadline (the poll count verified); disabled
  # without a key (NOTHING sent); supports only kinds with a documented
  # task type (an empty map supports nothing - inert); the image task
  # carries the base64 body, refuses without it; the chain runs a
  # task_api provider END TO END (the key injected, the ledger row
  # carries the provider's name) and skips it without a key (no_key,
  # the API never touched)

  $ uv run pytest    # full suite after the last ruff pass
  1419 passed / 0 failed / 3 skipped   (junitxml: tests=1419 failures=0 errors=0 skipped=3)
  # +9 over M10.4.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/solvers/task_api.py src/buyerintel/access/solvers/chain.py src/buyerintel/access/config.py tests/test_task_api.py
  All checks passed!
  ```

  Rule A4: the createTask/getTaskResult protocol + the solution field names
  confirmed on anti-captcha.com/apidoc (createTask, getTaskResult,
  RecaptchaV2TaskProxyless pages, opened 2026-12-02) - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): the task_types
  map config-data-only (only Anti-Captcha confirmed; the other three empty +
  inert); the wall-clock-deadline polling; the text-kind only for
  generic_image_captcha; ImageToTextTask's base64-body requirement; the
  build_solvers key-injection fix.

- [x] **M10.4.4** (2026-12-02) (sections 9.2/9.3) `access/solvers/` - the
  solver interface, the chain and the NopeCHA adapter: `SolverError` +
  `Unsolved(reason, retry_at, details)` in types.py (next to
  QuotaExhausted); `solvers/chain.py::solve(session, challenge, *, cfg, ctx=,
  now=, solvers=)` walks `captcha.order` (free first) with 9.2's four SKIPS -
  `no_key` (the provider's key_secret has no value; a provider WITHOUT a
  key_secret manages its own key), `unsupported`, `quota` (the M10.1.3
  ledger's check_quota: the global daily/monthly caps, then the provider's
  own), `demoted` (the ledger's 20-solve/60-percent rule) - a SolverError (or
  a None return) moves to the next solver, EVERY call writes a captcha_solve
  row (record_solve), nothing solved = Unsolved (retry_at = the EARLIEST
  quota reset among the quota skips, None otherwise); `ctx` passes through
  opaquely (AccessContext is section 10's object). `solvers/nopecha.py::
  NopeChaSolver` - written against NopeCHA's CURRENT developer documentation
  (opened 2026-12-02): the /v1/ per-kind endpoints (recaptcha2, recaptcha3,
  hcaptcha, turnstile - the repo's old enrich/challenges.py /token/ endpoint
  is OUTDATED), `Authorization: Bearer <key>` (the key never rides the body
  or URL, A3), submit 200 {"data": job_id} -> poll GET ?id= (409/14
  'Incomplete job' = keep polling; interval/max_polls wired from limits.
  poll_s/max_wait_s by the chain's defaults), errors 401/15, 403/16, 403/12,
  429/11, 402/18, 400/10 -> SolverError; turnstile REFUSED without a proxy
  (the docs require the solver's exit IP to match the client's); direct
  traffic, no proxy on the httpx client (S1). Acceptance: chain tests (no
  key, unsupported, quota, demoted, error then next, all failed) and NopeCHA
  adapter tests against a fake local server. Proof:

  ```text
  $ uv run pytest tests/test_solver_chain.py tests/test_nopecha_solver.py -q
  18 passed   (junitxml: tests=18 failures=0 errors=0 skipped=0)
  # THE CHAIN: the first solution in order; no_key / unsupported / quota
  # (the provider's own 23h rolling cap) / demoted (20 reported-bad rows)
  # each skip BEFORE any call (solve_calls == 0, only the next solver's
  # call on the ledger); the GLOBAL daily cap skips everyone -> Unsolved
  # with retry_at = the next UTC day start; SolverError -> the failed call
  # on the ledger (ok=False, error kept) then the next solver solves; all
  # failed -> Unsolved(reason names both, retry_at None); a None return
  # moves on; an empty order is Unsolved
  # THE ADAPTER (fake 127.0.0.1 server): POST /v1/token/hcaptcha with the
  # Bearer header + sitekey/url body (no key in the body), FIRST poll 409
  # then the token -> Solution(token, P0_SOLVED_TOKEN, nopecha, task_id);
  # supports only the four documented kinds; no key -> SolverError;
  # 401/15 and 403/16 -> SolverError; 409 forever -> SolverError after
  # max_polls (the count verified); turnstile without a proxy refused,
  # with extra['proxy'] the proxy object rides the body; the default
  # registry maps config's 'nopecha' name to the adapter

  $ uv run pytest    # full suite after the last ruff pass
  1410 passed / 0 failed / 3 skipped   (junitxml: tests=1410 failures=0 errors=0 skipped=3)

  $ uv run ruff check src/buyerintel/access/types.py src/buyerintel/access/solvers/ tests/test_solver_chain.py tests/test_nopecha_solver.py
  All checks passed!
  ```

  Rule A4: NopeCHA's CURRENT developer documentation opened 2026-12-02
  (nopecha.com/api-reference + developers.nopecha.com) - the full 9.3
  question list answered in `docs/M10_CAPTURE_LOG.md`: /v1/ endpoints,
  Bearer auth, the four type names, POST->job-id + poll->token (409/14 =
  poll after ~500 ms), the error-code table, GET /v1/status balance
  (credit/quota/duration), turnstile's proxy requirement, free = 100
  credits/day from trusted IPs. NO live API call (no key on this machine;
  the acceptance ran against the fake local server). Deviations (one
  DECISIONS row): ctx opaque; no_key semantics; retry_at = earliest reset;
  the provider's own out-of-credit is a SolverError (QuotaExhausted stays
  the ledger's signal); the 23h rolling window stands.

- [x] **M10.4.3** (2026-12-02) (section 9.1) `access/challenge.py` - the
  challenge detector: `detect(url, status=None, headers=None, html="") ->
  Challenge | None` - cheap string/tag checks over the first 8 KB, NO network.
  Covers all 9.1 kinds EXCEPT baidu_verify (no concrete marker named by 9.1;
  A4 forbids inventing one - it falls through to challenge_unknown). Order:
  interstitial (two cf signals, or one + server: cloudflare) -> URL-based
  (google /sorry/, consent host, showcaptcha, 429) -> widget kinds via the
  extract_* functions (v3's render= script BEFORE v2 - the v3 doc's example
  carries both) -> text-based (too many requests / unusual traffic; the
  accept list in a form = consent 0.6; img + captcha-named input =
  generic_image 0.6) -> the coarse looks_blocked fallback as
  challenge_unknown (0.4). Extraction per kind: extract_recaptcha_v2 ->
  (sitekey, data_s) [g-recaptcha tag, else the anchor iframe's k=; data_s
  from a hidden input], extract_recaptcha_v3 -> (sitekey, action)
  [render= param; data-action or grecaptcha.execute], extract_hcaptcha /
  extract_turnstile -> sitekey, extract_google_sorry -> (sitekey, hidden
  fields of the /sorry/ form). THE 9.1 CACHE RULE wired into
  FetchLadder.fetch: detect on EVERY rung result BEFORE _cache_put; a
  detected challenge raises BlockedError(captcha=True) - escalation
  proceeds, the page is NEVER cached, under only_rung it propagates to the
  capture tools. Acceptance: positive tests per fixture and negative tests
  on ordinary pages. Proof:

  ```text
  $ uv run pytest tests/test_challenge_detect.py -q
  20 passed   (junitxml: tests=20 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: a positive test per fixture (all 4 widget kinds detect
  # as their kind with the vendor-documented TEST sitekey, evidence non-
  # empty, confidence >= 0.75) and negative tests on ordinary pages (a
  # realistic contact page, empty html, a 404, the word 'captcha' in prose);
  # interstitial by status/title/markers/headers (server alone = nothing);
  # google_sorry by /sorry/ path (a plain google search URL = nothing);
  # yandex smart-captcha by class + showcaptcha path; rate_limit by 429 +
  # text; consent by consent. host (0.9) vs accept-text in a form (0.6);
  # generic_image needs img + captcha-named input; baidu has no detector;
  # looks_blocked's markers -> challenge_unknown (0.4);
  # extract_* on the fixtures (v2 sitekey, v2 data-s hidden field, the
  # anchor k= route, v3 action, hCaptcha/Turnstile sitekeys, None on no
  # widget); THE 9.1 CACHE RULE: a widget page from rung 1 raises and the
  # cache stays empty; escalation to a clean rung 3 result IS cached;
  # only_rung + challenge propagates uncached

  $ uv run pytest    # full suite after the last ruff pass
  1392 passed / 0 failed / 3 skipped   (junitxml: tests=1392 failures=0 errors=0 skipped=3)
  # +20 over M10.4.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/challenge.py src/buyerintel/enrich/fetch.py tests/test_challenge_detect.py
  All checks passed!   (4 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: the widget signals are the M10.4.2 fixtures' (vendor docs opened
  2026-12-02); the remaining kinds carry 9.1's named signals as hypotheses -
  logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row):
  baidu_verify has no detector; v3-before-v2 ordering; the confidence
  calibration table; the cache rule as BlockedError (ladder semantics
  extended - widget pages now block, where only CF-marker pages did); the
  detect import in fetch.py is LAZY (access/types.py imports BlockedError
  from enrich.fetch at module level per A8 - the first run caught the
  circular import).

- [x] **M10.4.2** (2026-12-02) (task list; feeds 9.1/A4) `config/challenge_kinds.yaml`
  + `tests/fixtures/challenges/` - the challenge-kind registry and the fixtures:
  ALL 11 kinds of 9.1's table (pinned verbatim by the tests, with the signal
  column carried into the config); the four widget kinds CAPTURED through the
  M10.4.1 tools (recaptcha_v2, recaptcha_v3, hcaptcha, cloudflare_turnstile -
  page.html + metadata.json each, outcome ok, rung 1) and the other seven
  shipped with status: pending_fixture (Unverified - M10.6 feeds them). THE KEY
  DEVIATION (DECISIONS): the vendors' documentation OPENED TODAY provides NO
  hosted demo-page URLs - Google's docs give code snippets, hCaptcha's and
  Cloudflare's give test keys + markup - so the fixture pages ARE the vendors'
  own documented example markup with their DOCUMENTED TEST sitekeys (reCAPTCHA
  FAQ's automated-testing pair, hCaptcha's test key set, Turnstile's dummy
  keys), SERVED LOCALLY and captured through the real tools; no URL or key from
  memory. Acceptance: one fixture per available kind and a log line each.
  Proof:

  ```text
  $ uv run python $TEMP/opencode/m1042_capture.py   # the capture run
  recaptcha_v2 ok rung 1
  recaptcha_v3 ok rung 1
  hcaptcha ok rung 1
  cloudflare_turnstile ok rung 1
  # -> 4 page.html + 4 metadata.json under tests/fixtures/challenges/
  # -> 4 log rows in docs/M10_CAPTURE_LOG.md (date 2026-12-02, purpose
  #    'challenge fixture', tool capture-page, rung 1, outcome ok)

  $ uv run pytest tests/test_challenge_fixtures.py -q
  4 passed   (junitxml: tests=4 failures=0 errors=0 skipped=0)
  # the config lists every 9.1 kind with a valid status + source + signals;
  # each captured fixture carries its kind's 9.1 markers AND the vendor-
  # documented TEST sitekey; the metadata is the tool's own output (localhost
  # URL, 2026-12-02, ok, rung 1); pending kinds declare why (no vendor demo)

  $ uv run pytest    # full suite after the last ruff pass
  1372 passed / 0 failed / 3 skipped   (junitxml: tests=1372 failures=0 errors=0 skipped=3)
  # +4 over M10.4.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check tests/test_challenge_fixtures.py
  All checks passed!
  ```

  Rule A4: three vendor-document ledger rows (reCAPTCHA display/v3/faq;
  docs.hcaptcha.com; Cloudflare Turnstile client-side-rendering/testing - each
  with what it confirmed and what it does NOT provide) + the capture summary
  row, in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): local
  vendor-markup pages instead of the nonexistent vendor demo URLs; the v2 test
  key rides v3's render= (no public v3 test key); 7 kinds pending_fixture;
  tests pin 9.1's kind list + markers.

- [x] **M10.4.1** (2026-12-02) (section 13.1, feeding section 9 + A4)
  `access/capture.py` - the capture tools: `capture_page(session, url, *, rung=,
  purpose=, out=, note=, log_path=, now=)` fetches through the EXISTING FetchLadder
  and saves page.html + metadata.json (url/captured_at/rung/proxy_id/outcome/
  challenge - proxy_id None until the access client wires proxies into the rungs,
  challenge None until the M10.4.3 detector) + screenshot.png ONLY with the browser
  rung (a page_action closure - scrapling's Response has NO screenshot attribute,
  verified by inspect), then appends ONE row to the capture log (the log PATH is a
  parameter; tests use a tmp copy; the header is written when the file is new). A
  BLOCKED fetch is a successful capture run (outcome='blocked', html absent,
  metadata + log still written). `serp_url` uses the REPO'S OWN adapter templates
  (bing/yahoo_japan/naver; country/page are RECORDED, never invented into URLs per
  A4; unknown engines raise listing the supported ones); `capture_serp` = serp_url +
  capture_page with the engine fields in the metadata. FetchLadder.fetch gained two
  BACKWARD-COMPATIBLE kwargs: `only_rung=N` ('capture what rung N sees' - the target
  rung runs regardless of the after-block escalation and its OWN BlockedError
  propagates) and `page_action` (8.2's rung-3 hook, passed to the rung only when
  set). Acceptance: a test captures a local page and checks the three output files
  and the log line. Proof:

  ```text
  $ uv run pytest tests/test_capture.py -q
  8 passed   (junitxml: tests=8 failures=0 errors=0 skipped=0)
  # rung 1: page.html + metadata.json + the log line (header + separator + ONE
  # row), no screenshot; the metadata carries url/time/rung/proxy_id/outcome/
  # challenge;
  # THE ACCEPTANCE (rung 3, @pytest.mark.browser, RAN - 0 skipped): THE THREE
  # FILES page.html + metadata.json + screenshot.png + the log line - the
  # screenshot was really saved through the page_action hook;
  # a blocked capture: outcome=blocked, html absent, metadata + log written;
  # serp_url: the repo's own bing/yahoo_japan/naver templates (%20 quoting),
  # unknown engine raises;
  # capture-serp records engine/query/country/page in the metadata + the log;
  # the CLI: capture-page + capture-serp through CliRunner, exit 0

  $ uv run pytest    # full suite after the last ruff pass
  1368 passed / 0 failed / 3 skipped   (junitxml: tests=1368 failures=0 errors=0 skipped=3)
  # +8 over M10.3.4; the 3 skips are tests/test_coverage_gate.py without a .coverage
  # HONEST LOOP NOTE: the FIRST full-suite run FAILED 2 existing ladder tests -
  # _run_rung passed the new page_action kwarg unconditionally and the tests'
  # single-arg monkeypatched rung fakes broke (TypeError); fixed by passing
  # page_action ONLY when set (compatibility item 9 in the DECISIONS row), then
  # the full suite was re-run green.

  $ uv run ruff check src/buyerintel/access/capture.py src/buyerintel/enrich/fetch.py src/buyerintel/cli.py tests/test_capture.py
  All checks passed!
  ```

  Rule A4: the page_action/screenshot mechanism captured LIVE (the rung-3 test
  saved a real screenshot.png of the local page; localhost only per A7); the SERP
  formats are the repo's own adapter templates read today (no URL params invented) -
  logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): only_rung
  semantics (exactly one rung, its own error propagates); page_action as the
  screenshot path; a blocked capture is a successful run; the log path parameterized
  (tests never touch the real log); serp_url restricted to the repo-documented
  engines with --country/--page recorded not invented; the metadata's proxy_id/
  challenge stay None until the access client / detector exist.

- [x] **M10.3.4** (2026-12-02) (section 8.3) the profile pool in
  `access/profiles.py`: `take_profile(session, country, *, profiles, now=)` - 8.3's
  LITERAL rule: the least-recently-used ACTIVE profile that fits the proxy's country
  (None = any country) is taken, 'generating one if none fits' (a fitting profile is
  REUSED until it rotates - the LRU order differentiates at the cap and after
  rotations); the generated row persists the full spec JSON + country + created_at +
  user_data_dir = persist_dir/<spec id> (8.4); the `pool_size` cap counts ACTIVE
  profiles across all countries - at the cap the LRU active (a never-used profile
  counts as least recently used) retires to fit a new country; a countryless proxy
  with an EMPTY pool falls back to the geo table's first country (EG). `record_use`
  (uses += 1, last_used_at; retired after `rotate_after_requests` - per profile),
  `record_block` (blocks += 1; retired immediately when `rotate_after_block`),
  `retire` (the ROW IS KEPT for statistics). Acceptance: tests for rotation after N
  requests and after a block. Proof:

  ```text
  $ uv run pytest tests/test_profile_pool.py -q
  9 passed   (junitxml: tests=9 failures=0 errors=0 skipped=0)
  # lazy generation + persistence (the spec passes the validator, the
  # user_data_dir exists); the fitting profile is REUSED until it rotates (8.3's
  # literal rule) and a retired one forces a fresh generation;
  # country fit (DE stays for DE, US generates its own);
  # a countryless proxy takes any active (empty pool -> EG);
  # THE ACCEPTANCE: rotation after N requests (rotate_after_requests=3: two uses
  # keep it active, the third retires it, the next take generates a fresh one,
  # the retired row keeps uses=3 for statistics);
  # rotation after a block (rotate_after_block=true retires immediately,
  # blocks=1; =false only counts and the profile keeps answering);
  # retire keeps the row (uses/blocks intact, never deletes);
  # the pool_size cap retires the LRU ACTIVE profile (the OLDEST last_used -
  # both were used, de at NOW and fr at NOW+1min, so de retired) to fit, the
  # active set stays at the cap;
  # the cap never counts retired rows

  $ uv run pytest    # full suite after the last ruff pass
  1360 passed / 0 failed / 3 skipped   (junitxml: tests=1360 failures=0 errors=0 skipped=3)
  # +9 over M10.3.3; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/profiles.py tests/test_profile_pool.py
  All checks passed!
  ```

  Rule A4: no external surface parsed (pool logic over our own fingerprint_profile
  table; generation is browserforge's local data files, captured live in M10.3.1;
  the config knobs are the seeded defaults pinned by test_access_config) - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): the literal reuse rule
  (no eager cycling - my first test draft assumed it; the TESTS were fixed to the
  spec); the cap counts actives across all countries and retires the LRU any-country
  profile; the countryless-empty-pool EG fallback; the stays-bound-to-one-proxy rule
  is the AccessClient's composition (no binding column in section 6's table);
  record_* commit; per-profile rotation counting.

- [x] **M10.3.3** (2026-12-02) (section 8.4) `access/sessions.py` - the HTTP
  rungs' cookie store over `session_state` per (host, profile, proxy):
  `store_cookies` (upsert on the UNIQUE key - a second store REPLACES the set and the
  earning user agent, never duplicates; the row's expires_at = the EARLIEST of the
  cookies' own expiries, a cookie without a usable one - including Playwright's
  expires <= 0 session cookies - gets the one-hour default; garbage cookies skipped),
  `load_cookies` (reuse ONLY when the profile's user agent AND the proxy match the
  ones stored, because clearance cookies are bound to both; an expired set is DELETED,
  never served), `cookies_as_dict` (the rung-2 dict[str, str] shape from the stored
  list - the conversion M10.3.2 left here), `ensure_user_data_dir` (8.4's
  data/profiles/<profile id>, created lazily, idempotent - persists across reloads by
  being a real directory). A2 by construction: the only writer is the fetch path.
  Acceptance: tests for reuse only with the same user agent and proxy, expiry, and
  persistence across a reload. Proof:

  ```text
  $ uv run pytest tests/test_sessions.py -q
  12 passed   (junitxml: tests=12 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: roundtrip store->load (same UA + proxy);
  # reuse REFUSED on a different user agent / different proxy / different host or
  # profile; an expired set (the one-hour default run out) is deleted, count == 0;
  # a cookie's OWN expiry holds the set at +90 minutes (over the one-hour default);
  # the EARLIEST expiry wins (30m cookie + 2h cookie + a session cookie) and a
  # Playwright session cookie (expires=-1) gets the one-hour default; garbage
  # cookies (no name, unparsable expiry) never poison the store;
  # a second store REPLACES (one row, new cookies + new UA; the OLD UA no longer
  # matches); persistence across a reload (store, close, a NEW get_session ->
  # the set returns); user_data_dir created lazily + idempotent; the rung-2
  # dict shape conversion

  $ uv run pytest    # full suite after the last ruff pass
  1351 passed / 0 failed / 3 skipped   (junitxml: tests=1351 failures=0 errors=0 skipped=3)
  # +12 over M10.3.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/sessions.py tests/test_sessions.py
  All checks passed!   (6 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: no external surface parsed (the cookie store over our own session_state
  table; the SetCookieParam expires shape comes from M10.3.2's introspection) -
  logged in `docs/M10_CAPTURE_LOG.md` WITH a repo-wide note the tests surfaced: a
  NAIVE utcnow() datetime passed to .timestamp() is interpreted in LOCAL time
  (UTC+2 here - a one-hour shift); every epoch built from a naive datetime must
  carry .replace(tzinfo=timezone.utc) first. Deviations (one DECISIONS row): earliest
  expiry wins; expires <= 0 = the one-hour default; expired sets deleted on load;
  A2 by construction (no name filtering - it would false-positive on clearance
  cookies); headless: auto escalation lands with the AccessClient (section 10).

- [x] **M10.3.2** (2026-12-02) (section 8.2, tests per 8.5) `access/plumbing.py`
  additions - the profile-driven per-rung kwargs mapping, every emittable key verified
  against the library's OWN list (introspected today: ALL of section 8.2's keys exist
  in GetRequestParams / StealthSession): `rung1_kwargs` (httpx - headers=profile.headers,
  the raw-form proxy, timeout; keys pinned against httpx.get's inspect signature),
  `rung2_kwargs` (Fetcher.get - impersonate=profile.impersonate, stealthy_headers=True,
  headers, follow_redirects=True, optional cookies (dict[str, str] form), proxy (the
  split-credentials form from M10.2.4) and timeout; optional keys stay ABSENT when not
  given), `rung3_kwargs` (StealthyFetcher.fetch - every 8.2 key verbatim: headless,
  network_idle, locale, timezone_id, useragent, allow_webgl, hide_canvas, block_webrtc,
  real_chrome, google_search (ALWAYS emitted, the 8.2 expression's value),
  solve_cloudflare (ONLY when the flag is on), user_data_dir = data/profiles/<id>
  (8.4), the {server, username, password} proxy dict form, disable_resources, cookies
  (Sequence[SetCookieParam] form), page_action), `rung4_kwargs` (botasaurus is NOT
  installed - its API cannot be verified with inspect (R2), so NO kwargs are emitted
  and the note says so, exactly 8.2's 'record that in the attempt note'),
  `user_data_dir` (8.4's data/profiles/<profile id>). Acceptance: a test asserting
  every key the mapping can emit is in the verified key lists (GetRequestParams and
  StealthSession annotations) and that solve_cloudflare appears only when its flag is
  on. Proof:

  ```text
  $ uv run pytest tests/test_profile_kwargs.py -q
  13 passed   (junitxml: tests=13 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: rung 2's emittable keys are a SUBSET of GetRequestParams,
  # rung 3's are a SUBSET of StealthSession (with every flag + optional on, the
  # emitted set equals the FULL 8.2 16-key set), and solve_cloudflare appears
  # ONLY when browser.solve_cloudflare is on (8.5's forbidden-key rule);
  # rung 1's keys are httpx.get params, headers come from the profile, the
  # minimal form is headers-only;
  # rung 2 maps impersonate/stealthy_headers/follow_redirects verbatim, the
  # cookies dict form passes through, optional keys stay absent;
  # rung 3 maps every profile field (locale/timezone_id/useragent/webgl/
  # canvas/webrtc), user_data_dir follows data/profiles/<id> (and a custom
  # persist_dir moves it), google_search False for google targets / flag off /
  # unknown target and True for a non-google target with the flag on, the proxy
  # dict form {server, username, password}, headless 'auto' passes through;
  # rung 4: {} + a note naming botasaurus, the note never carries the proxy

  $ uv run pytest    # full suite after the last ruff pass
  1339 passed / 0 failed / 3 skipped   (junitxml: tests=1339 failures=0 errors=0 skipped=3)
  # +13 over M10.3.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/plumbing.py tests/test_profile_kwargs.py
  All checks passed!   (2 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: the TypedDicts and httpx.get re-introspected today (every 8.2 key confirmed
  present; the cookie shapes differ - dict[str, str] vs Sequence[SetCookieParam]);
  botasaurus confirmed NOT installed today - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): google_search always emitted (solve_cloudflare is
  the only conditional key); optional keys absent when not given; each rung receives
  its own cookie shape (conversion is M10.3.3's); user_data_dir parameterized
  persist_dir/<id>; rung 4's note instead of kwargs; headless 'auto' passes through.

- [x] **M10.3.1** (2026-12-02) (section 8.1, tests per 8.5) `config/geo_profiles.yaml`
  (the 20 countries 8.1 names - Egypt, UAE, Saudi Arabia, Turkey, Germany, France,
  Italy, Spain, Netherlands, Belgium, UK, US, Canada, Russia, China, South Korea,
  Japan, India, Brazil, Australia - each with locale, Accept-Language list and IANA
  time zone) + `access/profiles.py`: `geo_profiles()`/`geo_profile(country)`,
  `generate_profile(country, *, platform=)` (browserforge's FingerprintGenerator -
  class names and arguments confirmed by inspect; the Browser(name, min_version,
  max_version) constraint pins chrome at the highest available curl_cffi target major
  so every generated UA has an EXACT impersonate target; bounded regeneration with a
  pinned fallback), `pick_impersonate` (8.1's rule verbatim: 'a Chrome 150 user agent
  gets chrome150, if present in BrowserType'; None when no exact major - the validator
  then rejects it), `parse_user_agent` (the TRAILING brand wins: Edg/ over Chrome/;
  Safari's real version from Version/), `impersonate_targets()` (the installed
  BrowserType list), `validate(profile)` - 8.1's four consistency rules, each with a
  named error. Acceptance: a test per consistency rule using deliberately bad
  profiles. Proof:

  ```text
  $ uv run pytest tests/test_profiles.py -q
  16 passed   (junitxml: tests=16 failures=0 errors=0 skipped=0)
  # the yaml: all 20 required countries with locale/languages/timezone
  # (Egypt -> Africa/Cairo ar-EG ...), unknown country -> None;
  # the UA parser: chrome/156, edge/150 (Edg wins over Chrome), firefox/147;
  # pick_impersonate: Chrome/150 -> chrome150 (the spec's example), Chrome/156
  # -> None (curl_cffi tops at 152 - the generator must never produce it);
  # the generated profile's impersonate target EXISTS in BrowserType (8.5);
  # the generator: valid profiles for all 20 countries, every 8.1 field in the
  # spec shape, all three platform choices generate + validate;
  # THE CONSISTENCY RULES, each with a deliberately bad profile:
  # V1 Chrome/156 UA + chrome150 -> ValueError(impersonate);
  #    Firefox UA + chrome target -> ValueError(impersonate);
  # V2 sec-ch-ua-platform macOS under a Windows UA -> ValueError(platform);
  #    macOS profile platform with a Windows UA -> ValueError(platform);
  # V3 wrong locale / wrong languages / wrong timezone_id (DE profile with
  #    US/JP values) -> ValueError(locale|languages|timezone); unknown
  #    country -> ValueError(country)

  $ uv run pytest    # full suite after the last ruff pass
  1326 passed / 0 failed / 3 skipped   (junitxml: tests=1326 failures=0 errors=0 skipped=3)
  # +16 over M10.2.5; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/profiles.py tests/test_profiles.py
  All checks passed!
  ```

  Rule A4: browserforge introspected + a generated fingerprint captured LIVE today
  (Chrome/156 UA, Win32, sec-ch-ua-platform Windows, 1920x1080 headers-as-dict);
  curl_cffi's BrowserTypeLiteral introspected (63 targets, chrome99..chrome152) -
  logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): desktop
  profiles only (android UAs rejected outright); the version-ceiling + regeneration
  + pinned fallback (8.1's 'if present' has no fallback rule and the validator's
  equality forbids Chrome 156 UAs); pick_impersonate never guesses closest-lower;
  webgl/canvas_noise/webrtc_block True, color_scheme light, uuid4 id, the screen's
  devicePixelRatio; geo keys are ISO-2 codes; the headers' Accept-Language stays
  browserforge's (V3 governs the profile fields).

- [x] **M10.2.5** (2026-12-02) (sections 13 + 13.2 + 7.1 + 7.2) the proxy
  operations surface: CLI `proxy-import FILE` (parse + upsert by url_hash; never
  echoes credentials; missing path -> exit 1), `proxy-list` (id/hash[:8]/masked
  display/kind/country/status/ema/uses - never a raw URL), `proxy-test [--all]
  [--id N]` (the on-demand check sweep, config's check_url/timeout_s/tls_check),
  `proxy-remove ID` (deletes the row + its proxy_host_state). Jobs
  (`pipeline/jobs/access.py`): `PROXY_HEALTH` (proxy_health.check_all with the
  config's health block) and `PROXY_REFRESH` (re-read every proxies.files entry,
  sync gateways, and when public_sources.enabled FETCH the list URLs with a browser
  UA, validate + cap at max_pool - section 7.1's daily maintenance; the only network
  call, made by the worker at runtime). Scheduler tasks (only enqueue, 04_M9 6.4):
  `proxy_health` (dedupe_key so a queued sweep is not duplicated) +
  `proxy_refresh` daily; `config/schedules.yaml` +2 jobs (proxy_health = */5 = the
  300s interval, proxy_refresh = 0 5 * * *). `read_proxy_file` added to
  access/proxies.py (local read only; missing file -> [] + WARNING). Acceptance:
  CliRunner tests; importing the same file twice creates no duplicates. Proof:

  ```text
  $ uv run pytest tests/test_proxy_cli.py -q
  15 passed   (junitxml: tests=15 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: proxy-import twice -> 3 rows both times, the second run
  # reports added=0 (url_hash upsert; the garbage line rejected);
  # import never echoes credentials; missing file fails cleanly;
  # proxy-list shows masked displays + statuses, never 's3cret-pw';
  # proxy-test --id N checks one (last_checked set, timeout from access.yaml),
  # --all AND no-flags sweep checked=3 ok=3, unknown id fails;
  # proxy-remove deletes row + host state, unknown id fails;
  # PROXY_HEALTH job checks the seeded pool (checked=3 ok=3, JobOutcome);
  # PROXY_REFRESH job: 3 file + 1 gateway + 3 public rows, public_added=3,
  # second run no duplicates; disabled public fetches nothing; max_pool=2 caps;
  # scheduler tasks enqueue with dedupe keys (a queued sweep is not duplicated),
  # schedules.yaml declares both crons, jobs-list shows them;
  # read_proxy_file is network-free (source inspection)

  $ uv run pytest    # full suite after the last ruff pass
  1310 passed / 0 failed / 3 skipped   (junitxml: tests=1310 failures=0 errors=0 skipped=3)
  # +15 over M10.2.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/proxies.py src/buyerintel/pipeline/jobs/access.py src/buyerintel/pipeline/jobs/__init__.py src/buyerintel/sched/tasks.py src/buyerintel/cli.py tests/test_proxy_cli.py tests/test_sched_m9.py
  All checks passed!   (7 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: no external surface parsed (CLI + job + scheduler wiring over our own DB;
  the public fetch and the health transport are monkeypatched in every test per A7;
  the ProxyScrape text format is the M10.2.1 parse capture) - logged in
  `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row): flag-less proxy-test
  sweeps; proxy-remove deletes; the jobs' handlers commit (monitoring state, safe
  incrementally); dedupe keys on the scheduler tasks; the static */5 cron documents
  its health.interval_s source; test_sched_m9's yaml count 10 -> 12; the Chrome UA +
  follow_redirects on the public fetch.

- [x] **M10.2.4** (2026-12-02) (section 7.5, tests per 7.6) `access/plumbing.py` -
  the per-rung proxy-argument assembly, every form confirmed with `inspect` (results
  in DECISIONS, as the task requires): rung 1 `httpx_kwargs` (proxy=<str>, credentials
  ride inside the URL); rung 2 `scrapling_fetcher_kwargs` (GetRequestParams types
  proxy as Optional[str] + proxy_auth as Optional[Tuple[str, str]] - a dict is NOT
  accepted, so the credentials are SPLIT out of the URL); rung 3
  `stealthy_fetcher_kwargs` (StealthSession: str | dict | tuple - the dict form
  {server, username, password} is built, the server key never carries credentials);
  rung 5 `flaresolverr_proxy_object` ({'url': scheme://host:port}, scheme mandatory -
  the README opened 2026-12-02 says request.get does NOT support username/password
  (sessions.create does), so a credential-bearing proxy is REFUSED with the attempt
  note, exactly 7.5's requirement) + `flaresolverr_fetch`'s backward-compatible
  `proxy_url=` kwarg in enrich/challenges.py. scrapling's ProxyRotator exists but is
  NOT used (7.5's last bullet - selection is ours). Acceptance: `uv run pytest
  tests/test_proxy_plumbing.py -q` - the local forward proxy proves the plumbing.
  Proof:

  ```text
  $ uv run pytest tests/test_proxy_plumbing.py -q
  12 passed   (junitxml: tests=12 failures=0 errors=0 skipped=0)
  # THE ACCEPTANCE: a tiny local FORWARD proxy relaying absolute-URI GETs to a local
  # plain-HTTP target, recording what it relays - httpx.get (rung 1) and scrapling's
  # Fetcher.get (rung 2) both fetched the target's body THROUGH the stub (a client
  # that ignored the proxy would leave the relay log empty);
  # the inspect evidence pinned in a test (httpx proxy= kwarg + both TypedDicts);
  # rung 2's proxy_auth tuple form accepted by the real Fetcher.get;
  # rung 3's dict form asserted (assembly) + the REAL StealthyFetcher.fetch through
  # the stub @pytest.mark.browser (ran - 0 skipped, Chromium installed);
  # rung 5: url-only proxy object for credential-less, socks5 scheme kept,
  # credentials REFUSED with the note, and the wired flaresolverr_fetch sends
  # {"proxy": {"url": ...}} in the POST json (proven against a LOCAL stub service);
  # the plumbing never logs credentials (caplog)

  $ uv run pytest    # full suite after the last ruff pass
  1295 passed / 0 failed / 3 skipped   (junitxml: tests=1295 failures=0 errors=0 skipped=3)
  # +12 over the M10.2.3 remainder; the 3 skips are tests/test_coverage_gate.py
  # without a .coverage

  $ uv run ruff check src/buyerintel/access/plumbing.py src/buyerintel/enrich/challenges.py tests/test_proxy_plumbing.py
  All checks passed!   (1 auto-fixable finding fixed BEFORE the full suite ran)
  ```

  Rule A4: the FlareSolverr README was opened TODAY (2026-12-02) - request.get's
  proxy takes NO credentials (supersedes the section 2.3 note's uncertainty);
  scrapling's TypedDicts introspected on the installed 0.5.1; the local forward-proxy
  capture is logged in `docs/M10_CAPTURE_LOG.md`. Deviations (one DECISIONS row):
  access/plumbing.py is a pure assembly layer - enrich/fetch.py's rungs are NOT
  rewired (the AccessClient, section 10, wires them); session.create's
  credential support is NOT built (request.get + session ignores the request-level
  proxy); rung 3's browser test proves the FORM (Chromium may bypass a proxy for
  loopback; the routed proof is rungs 1 and 2); captcha tasks stay Proxyless via
  captcha.proxyless: true.

- [x] **M10.2.3 remainder** (2026-12-02) (sections 7.4 + S6 - the rest of M10.2.3's
  acceptance line, found missing when M10.2.4's task list entry was re-read)
  `access/selection.py` additions: `report(session, proxy, host, outcome, *,
  cooldown_s, now=)` - section 7.4 VERBATIM: ok raises success_ema by 0.1*(1-ema),
  clears fail_streak, increments oks (on proxy_host_state); rate_limited sets
  cooling_until = now + cooldown_s.rate_limited for THAT host and increments fails;
  hard_block and challenge outcomes set cooldown_s.hard_block; network lowers ema by
  0.2*ema and increments fail_streak - three in a row quarantine (reason 'network'),
  ten mark dead; geo_block/js_shell/consent_wall/not_found are ignored (7.4 does not
  name them for the proxy). The 7.4 numbers are imported from proxy_health (one
  source). Plus `ProxySelector.report` (binds the config cooldowns) and the S6
  budgets: `spent_budget_tags` (bytes summed from access_attempt per UTC calendar
  month, per tag; 1 MB = 1,000,000 bytes; spent = >= cap; 0 = unlimited) filtering
  both the candidate pool AND sticky bindings. Acceptance: fake-clock tests covering
  every rule of 7.4 and S6. Proof:

  ```text
  $ uv run pytest tests/test_proxy_feedback.py -q
  14 passed   (junitxml: tests=14 failures=0 errors=0)
  # ok raises ema + clears streak + oks on proxy_host_state; rate_limited cools
  # THAT host only (selection excludes the pair, other hosts still pick it);
  # hard_block + the 3 challenge outcomes set the hard_block cooldown (4 outcomes);
  # network: ema down, 3 -> quarantined, 8 still quarantined, 10 -> dead;
  # ok in the middle resets the streak so a fresh 3 quarantine again;
  # unhandled outcomes change nothing; report never logs the raw URL/credentials
  # (caplog); the selector method binds the config cooldowns;
  # S6: a spent tag is not chosen (9 MB under a 10 MB cap chosen, 11 MB not),
  # calendar-month scoped (last month's bytes ignored) + the cap inclusive,
  # decimal MB (2,000,000 bytes of a 2 MB cap = spent), exhausted pool -> None +
  # no_proxy_available, sticky binding to a spent proxy dropped, cap 0 unlimited

  $ uv run pytest    # full suite after the last ruff pass
  1283 passed / 0 failed / 3 skipped   (junitxml: tests=1283 failures=0 errors=0 skipped=3)
  # +14 over M10.2.3; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/selection.py tests/test_proxy_feedback.py
  All checks passed!   (3 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: no external surface parsed (pure feedback/budget logic over our own tables;
  cooldown_s 600/1800 and `budgets: {webshare: {mb_per_month: 900}}` read today from
  config/access.yaml; BudgetConfig.mb_per_month 0=unlimited at config.py:79;
  AccessAttempt.bytes at models.py:835) - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): report() in selection.py next to choose(); numbers
  imported from proxy_health; oks/fails on proxy_host_state; unnamed outcomes ignored;
  quarantine has no timestamp (no column in section 6's table - the health loop's
  re-test lifts it); decimal MB + inclusive cap; tags must be key=value tokens (the
  parser drops bare tags); sticky respects budgets; S6's disable_resources=True is
  browser-fetch plumbing (section 8.2, M10.3).

- [x] **M10.2.3** (2026-12-01) (section 7.3, tests per 7.6) `access/selection.py`:
  `ProxySelector(session, config).choose(host, *, country=None, exclude=(),
  session_key=None, now=)` - section 7.3's signature exactly. POLICY (7.3.1): mode
  direct -> None, per_host 'pool' forces a proxy, 'direct' forces None, 'auto' None for
  hosts with no block in the last 24 hours and not listed in per_host (the block query
  rides access_attempt's (host, ts) index); pool empty -> None + log
  `no_proxy_available`. CANDIDATES (7.3.2): active, not cooling for THIS host
  (proxy_host_state.cooling_until), not in exclude (proxy ids), country matching with a
  `country_fallback` log when none match. STICKINESS (7.3.3): an active binding (fewer
  than sticky.requests uses, younger than sticky.minutes) returns the bound proxy; the
  bound proxy is re-validated (active, not excluded) and a dead binding is dropped;
  bindings live in an in-memory registry (section 6 defines NO binding table). WEIGHTED
  PICK (7.3.4): weight = max(0.05, success_ema) ** 2 / max(1, latency_s), ties broken
  by least recently used; a successful pick increments uses and sets last_used and
  records the binding. Acceptance: section 7.6's pure unit tests with a fake clock and
  a table test for the policy rules. Proof:

  ```text
  $ uv run pytest tests/test_proxy_selection.py -q
  21 passed   (junitxml: tests=21 failures=0 errors=0)
  # the 7.6 TABLE TEST for the policy rules (10 rows: direct mode, per_host pool/
  # direct/direct_then_pool x auto/pool x block/no-block, fake clock),
  # pool-empty -> None + no_proxy_available (caplog), cooling for THIS host excluded
  # but other hosts not + cooling-until-the-past not cooling, exclude + dead +
  # quarantined removed, country match + country_fallback + untagged fallback,
  # sticky reuse until sticky.requests exhausted, sticky expiry after sticky.minutes,
  # sticky binding to a dead proxy dropped, weighted pick prefers higher ema (and
  # flips when the weights flip), lower latency + LRU tie-break, uses/last_used/
  # binding recorded

  $ uv run pytest    # full suite after the last ruff pass
  1269 passed / 0 failed / 3 skipped   (junitxml: tests=1269 failures=0 errors=0 skipped=3)
  # +21 over M10.2.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/selection.py tests/test_proxy_selection.py
  All checks passed!   (1 auto-fixable finding fixed BEFORE the full suite ran)
  ```

  Rule A4: no external surface parsed (pure selection logic over our own tables; the
  config values were read today from `config/access.yaml` + `access/config.py` - mode,
  sticky 25/10, the PerHostPolicy Literal) - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): choose is a method on ProxySelector; sticky bindings
  in memory (no section 6 table); 'had a block' = a blocking outcome class on
  access_attempt within 24h; direct_then_pool = direct until a block in 24h then pool;
  pure-argmax weighted pick (no sampling scheme named); sticky re-validation of the
  bound proxy; uses/last_used written at pick time; exclude = proxy ids.

- [x] **M10.2.2** (2026-12-01) (section 7.2, feedback per 7.4) `access/proxy_health.py`:
  `check_proxy` (one check through one proxy - `httpx.get(check_url, proxy=<raw url>,
  timeout=health.timeout_s)`, the `proxy=` kwarg name verified by inspect for 0.28.1;
  200/204 within timeout_s is ok; ok updates latency_ms_ema + last_checked/last_ok,
  raises success_ema by 0.1*(1-ema), clears fail_streak and REVIVES a quarantined or
  dead proxy; a network failure lowers success_ema by 0.2*ema and increments
  fail_streak - three consecutive quarantine 30 min reason 'network', ten mark dead;
  a TLS verification error (ssl.SSLCertVerificationError anywhere in the cause chain)
  quarantines IMMEDIATELY with reason 'tls_untrusted'; `verify` is NEVER disabled -
  gated by a source-grep test), `check_all` (sweeps active + quarantined + dead,
  returns checked/ok/network/tls_untrusted counts), `resolve_country` (by tag only -
  geo_check_url has no live capture per A4, a documented no-op that never calls the
  network). Acceptance: tests with a local stub proxy and a stub that presents an
  untrusted certificate (or a simulated TLS error). Proof:

  ```text
  $ uv run pytest tests/test_proxy_health.py -q
  9 passed   (junitxml: tests=9 failures=0 errors=0)
  # THE ACCEPTANCE: a local ThreadingHTTPServer stub forward proxy - httpx's request
  # goes THROUGH proxy= and the 204 marks the proxy healthy (plumbing half);
  # a simulated ssl.SSLCertVerificationError (cryptography is not installed; the task
  # allows the simulated error) chained into httpx.ConnectError quarantines with
  # reason tls_untrusted (TLS half). Plus: success_ema rise capped at 1.0, network
  # failure lowers ema + 3rd failure quarantines 'network', 10 failures -> dead,
  # a passing check revives quarantined AND dead rows, check_all sweep counts,
  # country by tag only / geo hook a no-op, never-verify=False source grep

  $ uv run pytest    # full suite after the last ruff pass
  1248 passed / 0 failed / 3 skipped   (junitxml: tests=1248 failures=0 errors=0 skipped=3)
  # +9 over M10.2.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/proxy_health.py tests/test_proxy_health.py
  All checks passed!   (4 auto-fixable findings fixed BEFORE the full suite ran)
  ```

  Rule A4: `httpx.get`'s `proxy=` kwarg confirmed by inspect for 0.28.1 (section 7.2's
  explicit requirement); the TLS-error shape is simulated (cryptography not installed -
  the task text allows it), the plumbing half is a REAL capture (the local stub proxy
  answered httpx's through-the-proxy request) - logged in `docs/M10_CAPTURE_LOG.md`.
  Deviations (one DECISIONS row): health checks apply 7.4's ema/streak feedback in
  addition to 7.2's latency/last_checked update; non-200/204 = network failure;
  latency EMA 0.7*old + 0.3*new; geo_check_url unimplemented pending an A4 capture;
  no-raw-url-in-memory = logged technical skip; check_all sweeps all statuses (7.4's
  revival).

- [x] **M10.2.1** (2026-12-01) (sections 5 + 6 + 7.1) `access/proxies.py` - the three
  loaders: `parse_proxy_line` (section 5's format: scheme/user/pass/host/port +
  space-separated tags + `#` comments; blanks/garbage/bad-scheme/no-port lines
  rejected), `normalize_proxy_url` (scheme + host lowercased, userinfo case kept -
  urlsplit's `.hostname` is ALWAYS lowercase, verified with R2), `url_hash` (sha256 of
  the normalized URL, 64 chars, case-insensitive identity), `mask_display` (scheme,
  host and port; the password is `***`), `sync_file_proxies` (upsert by url_hash,
  idempotent; file-sourced rows that disappear become `dead` and revive when they
  return; public/gateway rows untouched), `sync_gateways` (one `kind='gateway'` row per
  config entry, idempotent), `parse_public_list` + `sync_public_proxies` (plain
  `host:port` lines of the ProxyScrape format, capped at `max_pool`, idempotent; NO
  network - the daily job fetches the text, M10.2.5). THE ACCEPTANCE'S core property:
  credentials never appear in a repr (ProxyEntry's repr carries url_hash + masked
  display only), a log line (caplog-verified) or the database (every row's repr +
  `__dict__` stringified and checked) - the raw URL lives only in the in-memory
  `get_raw_url(url_hash)` registry. Acceptance: tests for every format variant and for
  a credential never appearing in a repr, a log line or the database. Proof:

  ```text
  $ uv run pytest tests/test_proxy_loaders.py -q
  16 passed   (junitxml: tests=16 failures=0 errors=0)
  # format variants (plain/creds/tags/comments/garbage), normalization case+space,
  # url_hash == sha256 of the normalized URL, masked display, repr property,
  # registry-by-hash in memory, no-credential-in-log-line (caplog),
  # no-credential-in-database, file upsert idempotent + dead + revive,
  # gateway rows from the config block, public list parse + cap + idempotent

  $ uv run pytest    # full suite after the last ruff pass
  1239 passed / 0 failed / 3 skipped   (junitxml: tests=1239 failures=0 errors=0 skipped=3)
  # +16 over M10.1.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/proxies.py tests/test_proxy_loaders.py
  All checks passed!
  ```

  Rule A4: no external surface parsed (the public-list format is the ProxyScrape text
  shape named in 05_M10 section 5; no network fetch happens in this task - the daily
  job in M10.2.5 fetches, and A7 forbids network in tests) - logged in
  `docs/M10_CAPTURE_LOG.md`.

- [x] **M10.1.4** (2026-12-01) (section 10.8) `access/attempts.py`:
  `record_attempt(session, attempt, *, host, host_class, now=)` - one access_attempt row
  per fetch attempt; the note passes through `redact` (A3) and is trimmed to the
  column's 200; `outcome` stored as its string value; proxy/profile as IDS, never URLs;
  `cost_usd` stays in memory (the table deliberately has no cost column, section 6).
  `prune_attempts(session, *, days=30, now=)` - the DAILY JOB's function: delete rows
  with ts < now - 30d, return the count, idempotent. Acceptance: a test writes 3 rows,
  ages 2 of them past 30 days, and prune leaves 1. Proof:

  ```text
  $ uv run pytest tests/test_access_attempts.py tests/test_ledger.py -q
  22 passed   (junitxml: tests=22 failures=0 errors=0)
  # THE ACCEPTANCE: 3 rows (2 aged 31d/40d, 1 fresh) -> prune returns 2, 1 row left;
  # a row exactly 30d old is KEPT ('older than' is strict); re-prune returns 0;
  # a note containing 'proxy http://u:sekret@h1:9 key=K1234567890' is stored as
  # '...u:***@h1:9 key=***...'; a 500-char note is stored trimmed to 200; ts honors
  # the fake clock

  $ uv run pytest    # full suite after the last ruff pass
  1223 passed / 0 failed / 3 skipped   (junitxml: tests=1223 failures=0 errors=0 skipped=3)
  # +6 over M10.1.3; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/attempts.py tests/test_access_attempts.py
  All checks passed!
  ```

  Rule A4: no external surface parsed (writer + prune over our own schema) - logged in
  `docs/M10_CAPTURE_LOG.md`.

- [x] **M10.1.3** (2026-12-01) (sections 5.1 + 6) `access/ledger.py`: `record_solve`
  (a captcha_solve row for EVERY solver call, ok or not), `solves_today` /
  `solves_month` (ok=1 counts per UTC day / calendar month, per provider or global,
  capped at `now`), `solves_rolling` (the rolling window for a provider with a
  non-midnight renewal - NopeCHA's ~23h, CONFIG-DRIVEN via the new
  `providers.*.rolling_window_hours` key, seeded 23 in access.yaml),
  `check_quota(session, provider, captcha_cfg, now=)` raising
  `QuotaExhausted(scope, used, cap, resets_at)` in order: global daily (captcha:day),
  global monthly (captcha:month), provider's own (<provider>:day, rolling when the
  window is set, resets_at = the oldest in-window solve + window); cap 0 = unlimited.
  Demotion: `is_demoted` - the provider's LAST 20 solves MORE than 60 percent
  `reported_bad` AND its newest solve within 24 hours (stateless; a new solve shifts
  the window and starts repairing the ratio), `mark_reported_bad` flips the flag. Every
  function takes `now=` - the acceptance ran on a FAKE CLOCK. Acceptance:
  `uv run pytest tests/test_ledger.py -q` with a fake clock. Proof:

  ```text
  $ uv run pytest tests/test_ledger.py -q
  13 passed   (junitxml: tests=13 failures=0 errors=0)
  # record/count (UTC-day + calendar-month + rolling boundaries, ok-only),
  # check_quota (under cap, unlimited-at-0, provider cap, rolling resets_at = oldest+23h,
  # global daily across providers, global monthly), demotion (65% bad demoted,
  # exactly-60% NOT demoted, expires after 24h, needs 20 rows, per-provider isolation),
  # mark_reported_bad flip

  $ uv run pytest    # full suite after the last ruff pass
  1217 passed / 0 failed / 3 skipped   (junitxml: tests=1217 failures=0 errors=0 skipped=3)
  # +16 over M10.1.2; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/ tests/test_ledger.py
  All checks passed!
  ```

  Rule A4: no external surface parsed (ledger logic); the rolling-23h value is the
  spec's seed kept config-driven, to be re-verified against NopeCHA's documentation in
  M10.4.4 - logged in `docs/M10_CAPTURE_LOG.md`.

- [x] **M10.1.2** (2026-12-01) `access/types.py`: the eleven `OutcomeClass` members of
  section 4.2's decision table (ok, network, rate_limited, geo_block, js_shell,
  consent_wall, challenge_cloudflare, challenge_captcha, challenge_unknown, hard_block,
  not_found) as a StrEnum; `Attempt` (section 4.3's fields + S6's `bytes`;
  `to_dict()` emits the section-4.3 shape with the outcome string; ids only, never
  proxy URLs); `Challenge` (kind, page_url, sitekey, extra, evidence, confidence);
  `Solution` (token|text|cookies; the repr MASKS the value - a solved token is a
  credential, rule A3); `FingerprintProfile` (section 8.1's fields);
  `AccessError(outcome_class, attempts)` SUBCLASSING the ladder's `BlockedError`
  (fetch.py:55 - A8, existing handlers keep catching it; `rung` = the last attempt's
  rung); `Deferred(until, reason)` - the real class behind `_defer`'s duck-typed
  contract, proven end-to-end through `deferred_outcome()`; `QuotaExhausted(scope,
  used, cap, resets_at)`. Acceptance: unit tests for construction and serialization
  (no secrets in any repr). Proof:

  ```text
  $ uv run pytest tests/test_access_types.py tests/test_defer.py -q
  17 passed   (junitxml: tests=17 failures=0 errors=0)
  # 9 types tests: the 11-class set, Attempt to_dict + ids-never-URLs reprs,
  # Solution token/cookie repr masking, FingerprintProfile roundtrip,
  # AccessError isinstance-BlockedError + string class + clean repr,
  # Deferred -> deferred_outcome end-to-end, QuotaExhausted fields

  $ uv run pytest    # full suite after the last ruff pass
  1201 passed / 0 failed / 3 skipped   (junitxml: tests=1201 failures=0 errors=0 skipped=3)
  # +12 over M10.1.1; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/access/types.py tests/test_access_types.py
  All checks passed!
  ```

  Rule A4: no external surface parsed (pure types); the BlockedError subclass target was
  verified by reading (fetch.py:55) and by the isinstance test - logged in
  `docs/M10_CAPTURE_LOG.md`.

- [x] **M10.1.1** (2026-12-01) (sections 6, 10.8, 11.4) ONE migration
  `0006_access_tables`: the five section-6 tables (`captcha_solve` with (ts) +
  (provider, ts) indexes, `proxy` with the url_hash unique + masked display,
  `proxy_host_state` with the (proxy_id, host) unique, `fingerprint_profile`,
  `session_state` with the (host, profile_id, proxy_id) unique), the `access_attempt`
  log (s10.8, (ts) + (host, ts) indexes, proxy_id/profile_id as plain ids - never URLs),
  `work_item.deferrals` (server_default '0' - old rows backfill to 0),
  `search_run.outcome` + `search_run.engine_chain`. Models added for all six;
  AUDIT_EXCLUDE grew by the six names (all high volume or sensitive). `queue.defer()`
  now increments `deferrals` (the counter promised in M10.0.5). Three pre-existing
  tests asserted the old chain head / the old AUDIT_EXCLUDE exact set and were updated
  to the M10 truth (test_migrations HEAD + pending-revisions list, the audit-exact-set
  assertion, test_sources_registry's two 0005-head assertions). Acceptance: the
  migration test upgrades a database that already contains M9 data and keeps it. Proof:

  ```text
  $ uv run pytest tests/test_migrations.py -q
  # incl. THE ACCEPTANCE: test_m10_upgrade_from_m9_data_keeps_data - a DB at 0005 with
  # M9 company/work_item/search_run rows upgrades to 0006; the rows survive (company
  # canonical_name intact, work_item.deferrals == 0 from the server default, the new
  # search_run columns NULL); upgrade head twice more: no error.

  $ uv run pytest tests/test_migrations.py tests/test_defer.py tests/test_queue.py tests/test_worker.py -q
  48 passed   (junitxml: tests=48 failures=0 errors=0)

  $ uv run pytest    # full suite after the last ruff pass
  1189 passed / 0 failed / 3 skipped   (junitxml: tests=1189 failures=0 errors=0 skipped=3)
  # +3 over M10.0.5; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/db/ src/buyerintel/pipeline/queue.py migrations/versions/0006_access_tables.py tests/
  All checks passed!
  ```

  Rule A4: no external surface parsed (schema DDL only); the alembic chain head and the
  SQLite server_default backfill behavior were confirmed by execution and logged in
  `docs/M10_CAPTURE_LOG.md`.

- [x] **M10.0.5** (2026-11-30) (S3) Deferral in the queue: `JobOutcome` gained
  `run_after`; `worker._execute` defers when `status='retry'` carries a `run_after`
  (re-queue at that time, the claim's attempts increment UNDONE, never dead-lettered for
  deferring) and keeps the plain-retry backoff path when it does not; `queue.defer()` is
  the new primitive (rollback-first like `fail`, reason stored on the row); the
  `deferred` stats key flows through both worker dicts and the CLI `work` line;
  `pipeline/jobs/_defer.py::deferred_outcome(exc)` converts a
  `Deferred(until, reason)`-shaped exception into the retry outcome (duck-typed until
  M10.1.2 defines the real class; non-Deferred raises ValueError - the dead-letter path).
  The `deferrals` counter column itself is M10.1.1. Acceptance: a test defers one job 10
  times in a row and it stays `queued`, never `dead`. Proof:

  ```text
  $ uv run pytest tests/test_defer.py -v
  5 passed, 36 warnings in 6.05s
  # test_deferred_outcome_requeues_at_run_after, test_defer_ten_times_stays_queued_never_dead,
  # test_deferred_outcome_helper_converts_the_exception,
  # test_plain_retry_still_counts_toward_max_attempts (regression guard: a plain retry
  # WITHOUT run_after is still dead at attempts == max_attempts),
  # test_deferred_stats_key_in_worker_summary

  $ uv run pytest tests/test_defer.py tests/test_worker.py tests/test_queue.py -q
  29 passed   (junitxml: tests=29 failures=0 errors=0 - no worker/queue regressions)

  $ uv run pytest    # full suite after the last ruff pass
  1186 passed / 0 failed / 3 skipped   (junitxml: tests=1186 failures=0 errors=0 skipped=3)
  # +5 over M10.0.4; the 3 skips are tests/test_coverage_gate.py without a .coverage

  $ uv run ruff check src/buyerintel/pipeline/ tests/test_defer.py (touched files)
  All checks passed!
  ```

  Rule A4: no external surface parsed in this task (pure queue logic); the queue
  internals the change relies on were confirmed by reading (claim's attempts increment,
  fail's backoff, enqueue's run_after, claim's future-run_after skip) and logged in
  `docs/M10_CAPTURE_LOG.md`.
- [x] **M10.0.4** (2026-11-30) Browser setup: `uv run scrapling install` ran (EXIT=0;
  `install` confirmed via `uv run scrapling --help` as 'Install all Scrapling's Fetchers
  dependencies'); patchright Chromium verified by really launching it (156.0.8078.4,
  from `%LOCALAPPDATA%\ms-playwright\chromium-1255`); the Windows 10 browser steps
  documented in the README's Setup section (`uv run scrapling install`, where Chromium
  lands, the skip remedy; the README's 'Windows 11' heading corrected to Windows 10 per
  rule A9 and the DECISIONS 2026-11-30 Environment row). Pytest markers `live` and
  `browser` registered in pyproject `[tool.pytest.ini_options].markers`; `live` runs only
  on request (the CLI's explicit `-m live` overrides the addopts marker default),
  `browser` tests auto-skip at collection when no browser launches (conftest hook).
  Acceptance: `uv run pytest -q` shows no unknown-marker warnings, and a
  `@pytest.mark.browser` smoke test fetches a local `http.server` page with
  `StealthyFetcher.fetch` and checks its text. Proof:

  ```text
  $ uv run scrapling --help   # Commands: extract, install, mcp, shell
  $ uv run scrapling install
  Installing Installing browsers...
  Installing Installing browsers dependencies...
  EXIT=0

  $ uv run python -c "... p.chromium.launch(headless=True) ..."
  chromium launched: 156.0.8078.4

  $ uv run pytest -q
  1181 passed / 0 failed / 3 skipped   (junitxml: tests=1181 failures=0 errors=0 skipped=3)
  # +3 over M10.0.3 (test_browser_smoke.py); the 3 skips are tests/test_coverage_gate.py
  # without a .coverage (by design, M9.7.4)

  $ (pytest output checked) - no PytestUnknownMark warnings anywhere
  $ uv run pytest -m live -q   # live selection works; 0 live tests exist until M10.6
  live run: tests=0

  $ uv run pytest tests/test_browser_smoke.py -q
  3 passed, 0 skipped   # the browser smoke test RAN: StealthyFetcher fetched the local
                        # http.server page headlessly and read its text

  $ uv run ruff check tests/conftest.py tests/test_browser_smoke.py
  All checks passed!
  ```

  Rule A4: the scrapling CLI surface and the patchright launch were verified by real
  execution today (2026-11-30) and logged in `docs/M10_CAPTURE_LOG.md`.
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
