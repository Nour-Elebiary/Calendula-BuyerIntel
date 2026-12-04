# Decisions Summary — every technology, feature and exclusion, and what it costs

The readable version of `docs/DECISIONS.md` (the full legal record, one row per
decision, ~150 rows 2026-11-14 → 2026-12-04). This document answers three questions
in one place:

1. **What was adopted** — every technology, library, service and feature, and why.
2. **Where the spec was overruled conservatively** — the spec (or an addendum) said X,
   the implementation did Y, and the reason.
3. **What is excluded for moral / ethical / legal / conservative reasons — and which of
   those exclusions cost performance.** The owner asked for this table explicitly:
   exclusions are not free; each row says what the pipeline gives up and what that means
   in practice.

Standing rule for every exclusion: an excluded capability must degrade EXPLICITLY
(a config flag, a `parser_pending` status, a skipped step with the reason recorded) —
never silently. No excluded behavior is "invented anyway" to make a number look better.

---

## 1. Adopted: the stack

| Technology | Where it is used | Why it was chosen | What was rejected / considered |
| --- | --- | --- | --- |
| Python 3.12 via `uv` | everything | pinned interpreter, fast installs, `uv sync --extra stealth` keeps the optional ladder deps present | system Python 3.14 (unpinned) |
| SQLite (WAL) + SQLAlchemy + Alembic | the whole data model | single-user local PC, zero server, resumable migrations; every write audited | Postgres/Server (overkill for one PC) |
| Typer CLI (`buyerintel`) | every command | typed commands, testable via `CliRunner` | click/raw argparse |
| Streamlit | the localhost UI | spec's choice; AppTest gives render-level tests | NiceGUI |
| APScheduler + SQLite job store | the scheduler (section 17) | built-in (the owner excluded Make.com/Zapier), misfire catch-up within a grace window | hosted schedulers |
| pytest + saved HTML/JSON fixtures | the whole test suite (1640 tests) | A7: no test touches the internet; fakes + 127.0.0.1 `http.server` | live network tests (marked `live`, skipped by default) |
| ruff | lint | zero-config, fast | flake8/pylint |
| rapidfuzz, phonenumbers, email-validator, dnspython, tldextract, Unidecode | matching/normalization/verification | the spec's section-3 stack; all verified with `inspect` before use | hand-rolled fuzzy matching |
| selectolax, trafilatura, pdfplumber, openpyxl, pandas | parsing/exports | rules and parsers FIRST, LLM only for ambiguity (the budget rule) | LLM-only extraction (costly, slow) |
| httpx (+ curl_cffi impersonation targets) | rung-1 fetch, rung-2 stealth | polite, cache-first, transparent UA | plain requests (no TLS impersonation) |
| Scrapling (plain/stealth/dynamic) | the crawler and rungs 2–3 | the owner's suggestion (accepted, DECISIONS 2026-11-16); adaptive selectors + `page_action` on patchright | raw Playwright scripts |
| patchright (Playwright fork) | rung-3 dynamic fetch, Maps scroll | the installed driver behind scrapling's `page_action` | vanilla playwright (more detectable) |
| botasaurus (optional `stealth` extra) | rung-4 browser sessions | spec/addendum; config-flagged, off without the extra | bundling it as a hard dependency (a bare `uv sync` PRUNES it — proven live; the setup script syncs with `--extra stealth`) |
| browserforge | fingerprint generation (8.1) | consistent header/UA/screen sets per profile; verified class names | random UA strings (inconsistent, detectable) |
| FlareSolverr | rung-5 Cloudflare solving | spec 12.1's ladder; installed+managed by the setup script (M10.A.1–A.3) with a versioned update policy and a worker watchdog | solving Cloudflare through the CAPTCHA vendors (per-solve cost) |
| NopeCHA / 2captcha / capsolver / capmonster / anticaptcha + LLM vision | rung-6 solvers | the chain (9.2): the key-carrying providers first, LLM vision as the fallback rung; daily caps | always-on solving (spends credits on every page) |
| Webshare (proxy API) | the proxy pool (7.1) | free datacenter tier, `Authorization: Token <key>` (verified live), daily sync job | free public proxy lists as the primary pool (unreliable) |
| DuckDuckGo (`ddgs`), Google CSE, SearXNG (optional) | the search router (M3) | official/free quotas first; SearXNG optional aggregation | scraping Google HTML as the FIRST choice (escalation only) |
| UN Comtrade free preview, Eurostat Comext | trade flows (M2) | verified live 2026-11-15 with the free-tier shapes encoded (one period/commodity per call, 1 req/s, EUR→USD at ingestion) | paid trade APIs |
| Frankfurter (`api.frankfurter.dev/v1/latest`) | FX | ECB reference; the old `.app` host 301s | storing one direction only (Comext needs the inverse too) |
| pytrends, PubMed E-utilities | demand signals | free, degrading gracefully (failures logged, never abort) | paid signal feeds |
| OpenAI-compatible raw httpx LLM router (9) | every LLM task | full control of key rotation, quotas, caching, schema validation; every path unit-testable offline | the `openai` SDK (hides exactly what the spec wants controlled) |
| mnfst/awesome-free-llm-apis catalog sync | the provider list | the live service wins over the seed table; never auto-edits the hand-maintained providers.yaml | auto-overwriting config |
| GeoNames (planned, M10.8.1) | the cities table for Maps | free, complete; licence/columns confirmed before use | scraping city lists |

---

## 2. Where the spec was overruled conservatively (spec said → we did → why)

| The spec / addendum said | The implementation does | Why (the risk that was refused) |
| --- | --- | --- |
| Merge on name similarity ≥ 0.93 + country + one signal | the merge policy (s5.3) fills only empty fields; conflicts become aliases/low-confidence contacts; state/tier/score never touched by a merge | a wrong merge destroys provenance and can never be undone cheaply |
| "Auto data miner" (owner request, 2026-11-16) | the miner runs through the probe→mine→intake pipeline with recipes, L1–L8 scenarios and idempotency — not an ad-hoc scraper | an uncontrolled miner breaks dedupe and floods the queue |
| Deferred connectors "as added" (USDA GATS, FAO, GDELT) | deferred to a later milestone with the interfaces reserved (`ShipmentSource`, the signal store) | building connectors against unverified endpoints = wrong numbers stored forever |
| The scheduler runs jobs directly (04_M9 6.4 was silent) | scheduler tasks are ENQUEUE-ONLY; the worker executes | a task that runs a job inline cannot defer, retry or dedupe |
| 12.1's e2e: "Probe, mine" in that order | the e2e enqueues MINE (with the expo payload) BEFORE the probe | the probe's chained MINE carries no expo_id and its re-intake would eat the expo attribution (0 appearances) — proven in the e2e work |
| "4+4+4 rows + one exhibitor appears twice" (12.1) | 4 full + 3 website-only + 4 profile-link + 1 duplicate = 12 rows | the spec's literal reading is 13 rows; the hard asserts (11 companies / 12 appearances) only all hold with the duplicate among the 12 |
| The breaker in memory (10.2) | the breaker's open state PERSISTS to `data/access_breaker.json` (M10.9.2) | the client is rebuilt per fetch and the UI is another process — an in-memory breaker reset on every fetch, defeating its purpose |
| `enrich_checkpoint` as the resume authority (M9.4.4 shim) | the shim syncs FROM company_stage and never decides pending work | two sources of truth for "what is pending" = double enrichment |
| 21 CFR/QSR-style absolute precision on HS codes | confidence scores are ORIENTATION ONLY, low-confidence codes flagged, "verify with a customs broker before quoting" in the YAML header | wrong HS codes would poison every trade-flow number |
| Eu AI-Act-style "verify endpoints, understand methodologies" standing rule | every connector's endpoint verified against the provider's own documentation on the day (Comtrade, Eurostat, Webshare, NopeCHA status, Frankfurter) — logged in the capture log | endpoint drift = silently wrong data |

Plus the liveness/checkpoint gap flagged during M10.9.4 and FIXED (2026-12-04): the
pipeline's `ENRICH_LIGHT` never persisted the crawl's page count into
`enrich_checkpoint.detail`, so `liveness` (which reads that key) passed only via
socials/registry — a reachable, social-less company site would be `defunct`-excluded.
The shim now promotes the light stage's `pages` count (`sync_checkpoint`), tests first.

---

## 3. EXCLUSIONS for moral / ethical / legal / conservative reasons — and their performance cost

This is the table the owner asked for. Impact on "the whole performance" = how much
throughput, yield or coverage the pipeline loses because of the exclusion.

| Exclusion | The concern | The boundary in code | Performance impact | Mitigation in place |
| --- | --- | --- | --- | --- |
| **Never run a Tor exit node** (the owner's ask was Tor; overridden to client-only) | an exit node carries strangers' traffic through the owner's PC — real legal exposure in most jurisdictions | `mode: direct` default; Tor is a per-host TARGETED fallback behind a flag; never a relay | **Low.** No throughput loss for normal targets; geo-blocked destinations fail as GEO_BLOCK instead of trying Tor | the proxy pool (Webshare) covers the "different IP" need |
| **holehe dropped** (spec section 7 skip list) | it triggers password-reset flows on OTHER PEOPLE'S accounts — abuse of their systems | never imported, never wired | **Small.** Email existence checks limited to syntax + MX (dnspython) + role-pattern detection; slightly lower verification confidence on emails with no published page | `verify_email`'s published/MX/pattern statuses; a bounce signal downgrades the contact |
| **twint skipped** (spec: "not abandoned, need a reconsideration") | dead/broken tooling risk | not in any requirements | **None** (Twitter/X isn't a pipeline source) | — |
| **LinkedIn LOGIN adapters off by default** (ADD-012) | ToS risk to the owner's real account; account bans | `linkedin.enabled: false`; if ever enabled: secondary account only, never the personal profile, Tier 1 only, hard daily caps, slow pacing | **Medium — the biggest ethical exclusion.** People discovery runs on public pages (the non-login scraper), CrossLinked-style search enumeration (no login) and job posts. Tier-1 person/title yield is lower than a logged-in scrape would give | the paid-tool gate (Apollo/Hunter, Tier 1 only, monthly credit budget) exists exactly to fill this gap when the owner allows it |
| **CAPTCHA solving capped and last-resort** (addendum 4.8 + 5.1) | solving CAPTCHAs at scale on private pages is the line between research and attack | rung 6 only after 5 rungs fail; daily call caps; public result pages only; solvers never touch logged-in sessions or key-carrying API calls (boundary A2) | **Medium on hard sites.** Sites whose only door is a CAPTCHA stay blocked after the daily cap; the engine is marked unhealthy and the router falls back | the fallback chain (other engines), the breaker deferring instead of hammering, free-tier solver keys |
| **LLM providers excluded by default**: Cohere trial, NVIDIA NIM, ModelScope, SiliconFlow (spec 9) | trials get withdrawn mid-run; ModelScope/SiliconFlow demand identity verification (privacy of the owner's ID) | not in providers.yaml; reconsideration required to add | **Small.** Fewer emergency fallbacks; when free quotas exhaust, jobs DEFER (never lose work) and resume next window | the router's defer-not-die design; ~8 free providers remain |
| **Private data only to private models** (spec 9 data classes) | free-tier prompts may be used by the provider (Gemini's terms) — Calendula's prices/strategy must never leak | the data-class gate in the LLM router; local Ollama for private | **Negligible** — pipeline content is public web data; private tasks are rare and local | the Ollama option |
| **Kilo Code: public-only, emergency fallback** | it may log prompts | restricted in providers.yaml to public data classes | **Negligible** | — |
| **Cold-email sending OFF** (spec 21) | spam/abuse law; Amazon SES suspends accounts for unsolicited mail | the module is optional and off by default; the core logs and RECOMMENDS, never sends | **None on the pipeline** — outreach is human-driven anyway | SPF/DKIM/warm-up checklist documented for when the owner enables it |
| **No Make.com / Zapier / hosted services** (owner scope decision) | external dependency + data leaving the PC | the scheduler is built in | **Small operational cost:** if the PC is off, jobs wait for the misfire grace window | coalescing + catch-up on startup |
| **No sanctions screening, no outreach-law/GDPR flags** (owner scope decision, deferred) | compliance surface the owner chose to defer | no suppression lists built | **None now** — but outreach RECOMMENDATIONS are the owner's legal responsibility in their markets | the audit log keeps the full contact provenance for when this lands |
| **ITC Trade Map: never scraped** (login-walled service) | circumventing a login wall violates the site's terms | user-downloaded CSV import with column mapping | **Operator time, not pipeline speed** — the owner downloads the CSV; the parser does the rest | the same import path is reused for any CSV source |
| **Politeness kept while the owner turned capabilities on** (05_M10 section 1) | hammering a host is what gets IPs banned and breaks sites for everyone | pacing buckets, per-domain rate limits, jitter, the breaker, cache-first | **This IS the performance budget.** The pipeline's throughput is bounded by politeness by design — roughly per-domain serial fetches at human-ish rates | the proxy pool, session reuse (8.4), and per-host budgets spread the load |
| **`respect_robots_txt: false`** (owner override, 05_M10) | the owner's explicit decision; the flag must tell the truth | the file says false; nothing reads it | **(already counted in the owner's override)** | the pacing/breaker layer remains the real safety |
| **Free-tier-only** (5.1) | the owner uses free tiers only | every quota ledgered (day/month/23-hour windows), demotion after bad solves, QuotaExhausted → Deferred | **The global ceiling.** Searches ~100/day (CSE) + engine quotas; LLM calls in the few-thousands/day; solver credits capped; proxies ~10. The pipeline paces itself inside these — a big batch takes days of windows, not hours | the deferral design (retry, never dead), the windows reset automatically |

**The one-line answer to the owner's question:** the exclusions that genuinely cost
performance are (a) the LinkedIn login ban (people yield), (b) the CAPTCHA caps (hard
sites), (c) the free-tier ceilings (global throughput), and (d) Tor-as-client-only
(geo-blocked targets fail rather than route). Everything else excluded costs nothing
the owner would notice day to day.

---

## 4. The owner's overrides that INCREASED capability (05_M10 section 1)

These were the owner's explicit decisions ("every access capability on, no workarounds,
no policy blocks"). They are recorded here with the conservative implementation each
got — capability restored, risk bounded:

| The override | The conservative implementation |
| --- | --- |
| Google Maps as a first-class source | the Maps machinery is M10.8 (fixture-first, A4) — nothing invented from memory |
| Google/Bing through the web page | escalation-only (the official/free APIs first), pacing + breaker |
| Proxy rotation, fingerprint control, CAPTCHA solving, FlareSolverr | all built (M10.2–M10.5) with the ledger, the caps and the A2 boundary (never logged-in sessions, never key-carrying calls) |
| Egress `auto` | direct first, pool for configured-hard hosts and after blocks — the pool is not the default for every host |
| Tor exit node ask | refused (see the table above); client-only |

---

## 5. Flagged gaps and open items

- **Engines with `parser_pending`** (yandex, baidu, naver, ...): registered, skipped by
  the router, parsers arrive with M10.7 after the M10.6 captures. No parser is written
  from memory (A4/R3).
- **MAPS_PLAN/MAPS_SEARCH handlers**: enqueue-only until M10.8.5; the UI and the e2e
  prove the wiring with the honest "no handler registered" state.
- **GDELT, USDA GATS, FAO**: deferred with interfaces reserved.
- **Auto-tuning (scoring)**: waits for ≥ 200 outcome-labelled leads (spec 13) — the
  logistic blend cannot run before the owner logs real outreach outcomes.
- **The live-capture campaign (M10.6)**: the owner's machine, real network; everything
  downstream (M10.7/M10.8 parsers) is gated on its fixtures.
