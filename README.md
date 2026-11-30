# Calendula Buyer Intel

Personal buyer and market intelligence system for **Calendula Herbs Group**
(Egyptian exporter of herbs, spices, herbal teas, seeds and botanicals).

Single user, local-first, free-sourced. English only. No always-on server.
Windows 10 + PowerShell. Every command below is PowerShell.

## The three doors

All companies enter through ONE intake (`intake_rows()` - P1, single
intake). The doors only gather rows:

- **Door A - websites** (expo, directory, association, B2B): the scenario
  ladder with site recipes (`config/sites/*.yaml`); the Sources page
  probes and mines them; every run writes a `scrape_run` report.
- **Door B - search engines** (google, maps, bing, ddg, yandex, baidu,
  naver, ...): the Search page's free query or plan builder; results are
  classified (company site / directory / expo / ...) and directories get
  registered as Door A sources.
- **Door C - files** (csv / xlsx chosen by the user): the Import page's
  smart parser (column detection, sheet roles, auto-confirm when sure).

## Pipeline

From the build spec (`docs/04_M9_PIPELINE.md`, section 3):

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
```

Principles: single intake (P1), the queue is the handoff (P2),
idempotent and resumable (P3), provenance everywhere (P4), richness
decides the route (P5), every failure explained (P6), config over code
for sites (P7), the UI observes and enqueues (P8), free and local (P9).

## Setup (Windows 10, PowerShell)

```powershell
# 1. Python 3.12 + uv (https://docs.astral.sh/uv/), then:
uv sync

# 2. Create the schema (alembic to head):
uv run buyerintel db-upgrade

# 3. Seed the 42-product catalog:
uv run buyerintel seed-products

# 4. Browser rungs (05_M10 task M10.0.4) - install scrapling's fetcher
#    dependencies and the Chromium build patchright drives:
uv run scrapling install

# 5. Optional starters - check status any time with db-status:
uv run buyerintel sources-seed     # seed sources for Door A
uv run buyerintel ingest-expo      # seed the 8 known expos
```

Browser notes (Windows 10): `scrapling install` downloads the Chromium that
the rung-3 fetcher (`StealthyFetcher`) drives through patchright; it lands in
`%LOCALAPPDATA%\ms-playwright\`. No admin rights needed. If a browser test
skips with 'no browser installed', re-run `uv run scrapling install`.
FlareSolverr (rung 5) is a separate download - see the run-the-worker section
when it ships.

Configuration lives in `config/` (`engines.yaml`, `schedules.yaml`,
`network.yaml`, `access.yaml`, `personas.yaml`, `weights.yaml`,
`sources.yaml`, `sites/*.yaml`). The database is `data/buyerintel.db`; logs in
`data/logs/buyerintel.log`; backups in `data/backups/`.

## Run the UI

```powershell
uv run buyerintel serve
```

This wraps `streamlit run src/buyerintel/ui/app.py` and opens the
browser. No login - one user, local. The pages: **Mission Control**
(the gates, the worker controls, needs-attention), **Import** (Door C),
**Sources** (Door A), **Search** (Door B), **Companies**, **People**,
**Outreach**, **Market**, **System** (Queue, Scheduler, Engines,
Canary, Audit, Backups, Logs, Database).

## Run the worker

The queue does the work (fetching, mining, enrichment); the worker
claims and runs its jobs:

```powershell
uv run buyerintel work --max-idle 30
```

Or press **Process queue now** on Mission Control - the UI spawns the
same worker as a background process. Watch it with:

```powershell
uv run buyerintel pipeline-status
```

Optional - the nightly schedules (backups, sweeps, refreshes):

```powershell
uv run buyerintel jobs-import      # seed config/schedules.yaml into the job table
uv run buyerintel scheduler        # run the scheduler loop (UTC cron)
```

## Key CLI commands

| Command | What it does |
| --- | --- |
| `import` | Import a csv/xlsx workbook (Door C headless) |
| `sources-add` / `sources-list` | Register / list Door A sources |
| `search-test` | Route one query through the engines (Door B headless) |
| `search-selftest` | One fixed harmless query per enabled engine |
| `canary` | Re-run every recipe against its saved fixture (offline; `--online` adds a 3-source probe) |
| `enrich` / `enrich-status` | Run / inspect the enrichment gates |
| `score-run` / `score-show` | Recompute / show the tiers |
| `backup` | Back up the database (keep the newest 14) |
| `db-status` / `db-upgrade` | Schema revision / migrate |
| `export` | Export the data |

## Troubleshooting

- **Jobs stuck or dead**: Mission Control flags them (STUCK / DEAD
  JOBS); the System page's Queue tab filters `work_item` and offers
  Retry / Cancel per row. Or check headless with `buyerintel
  pipeline-status`.
- **A source stopped yielding rows**: the Sources page shows the last
  `scrape_run` (rows, strategy, error class, notes) with a Re-probe
  button; `buyerintel canary --online` re-probes up to 3 active sources
  and reports drops under half of the last row count.
- **A search engine failing**: the System page's Engines tab shows per-
  engine health; run the Self-test (`buyerintel search-selftest`).
- **Recipes drifting from the sites**: `buyerintel canary` re-runs every
  recipe against its saved fixture - it must always pass; failures are
  listed on the System page's Canary tab.
- **Backups**: the scheduler backs up nightly (01:00 UTC); the System
  page's Backups tab backs up on demand (`buyerintel backup`); the
  newest 14 are kept.
- **What happened?**: the System page's Logs tab shows the last 200
  lines of `data/logs/buyerintel.log`; the Audit tab shows every UI
  write.
- **Schema problems**: `buyerintel db-status` (the revision), then
  `buyerintel db-upgrade`.

## Documentation

| File | Purpose |
| --- | --- |
| `docs/01_SPEC.md` | The full build spec (milestones M0-M8) |
| `docs/02_WHAT_THE_USER_TOLD_ME.md` | Record of the owner's instructions |
| `docs/03_ADDITIONS.md` | Living addendum - overrides the spec on any conflict |
| `docs/04_M9_PIPELINE.md` | M9 build spec: unified source-to-people pipeline (overrides `01_SPEC` on discovery, import, enrichment order, scheduling and the UI) |
| `docs/05_M10_FULL_ACCESS.md` | M10 build spec: full access layer - all search engines, Google Maps, proxies, fingerprints, CAPTCHA solving (overrides `04_M9` wherever it restricts access capabilities) |
| `docs/M10_PROGRESS.md` | M10 progress: the single memory between sessions |
| `docs/M10_CAPTURE_LOG.md` | M10 live-capture log: every external surface captured, per rule A4 |
| `docs/DECISIONS.md` | Log of every override and deviation |
| `docs/Calendula Herbs Group Buyer & Purchaser Personas.md` | 15 buyer personas + scoring signals (source of `config/personas.yaml` v2 and `config/weights.yaml` v2) |

## Security rules

- No paid APIs for the gates to work (P9); optional keys only improve
  speed or quality.
- `config/network.yaml`: `auto` is the default egress - direct first for easy
  hosts, the proxy pool for configured-hard hosts and after any block
  (05_M10, the owner's decision); the Tor exit node is never used.
  FlareSolverr and the CAPTCHA solver are ON (free-first chain; the paid
  providers run only if the owner adds a key).
- The system logs and recommends outreach - it NEVER sends.
- Nothing is posted automatically (the content drafts are manual).
