# M10 Build Specification: Full Access Layer, All Search Engines, Google Maps

Calendula BuyerIntel · written for opencode · 2026-11-30 · continues from task M9.7.4 · external facts checked on 2026-11-30

## 0. How to use this document (read first, re-read after every context reset)

**What this is.** The owner has decided that every access capability must be switched on with no workarounds and no policy blocks: Google Maps as a first-class source, Google search through the web page, Bing through the web page, proxy rotation, browser fingerprint control, CAPTCHA solving through solver services, FlareSolverr, Cloudflare solving, and a real escalation path for the search router. This document specifies and sequences that work. It is milestone M10 and is built after task M9.7.4 and before M9.7.5.

**Where it lives and how to read it.** Save as `docs/05_M10_FULL_ACCESS.md`, add it to the documentation table in `README.md`, and at the start of every session read in this order: `docs/01_SPEC.md`, `docs/02_WHAT_THE_USER_TOLD_ME.md`, `docs/03_ADDITIONS.md`, `docs/04_M9_PIPELINE.md` (sections 0 to 3 in full, plus the sections a task cites), this file, `docs/M9_PROGRESS.md`, `docs/M10_PROGRESS.md` (created in task M10.0.1).

**Order of work.** M9.0 to M9.7.4 are done. Do M10.0 to M10.9 now. Then do M9.7.5 (the end-to-end test, which M10.9.4 extends) and M9.8 (cleanup).

**Precedence.** This file overrides `docs/04_M9_PIPELINE.md` and `docs/03_ADDITIONS.md` wherever they restrict access capabilities. The specific overrides are listed in section 1. Everything else in `04_M9` stays in force, including its thirteen hard rules R1 to R13 (read before write, verify libraries with `inspect`, no invented selectors, one task per commit, failing test first, no silent failures, one clock, idempotency, proof in the progress file). Log every override and deviation as a row in `docs/DECISIONS.md` (columns: Date, Area, Decision, Reason).

**Nine additional rules for M10.**

- **A1 No policy gates.** Do not add or keep any code, flag or default that disables, caps or skips a capability because of a terms-of-service concern. The owner has taken that decision. Only technical conditions may skip something: a failing health check, a missing resource (no proxy, no key, no browser), or a configured spending cap. Every skip is logged with its reason and shown in the UI.
- **A2 Public pages only (the one retained boundary).** Never log in to any site, never submit credentials, never use the owner's own browser cookies or accounts. This is the boundary already written in `enrich/challenges.py` (rungs 5 and 6 never receive logged-in sessions). It is not a capability block.
- **A3 Secrets.** API keys and proxy credentials are read through `buyerintel.config.get_secret` or from `config/proxies.txt`; never commit them, never log them, never store them in the database. Create `buyerintel/redact.py::redact(text)` that masks keys, passwords and proxy credentials, and pass every log message and every stored error text through it. Task M10.0.2 verifies that `config/secrets.yaml`, `config/proxies.txt` and `data/` are in `.gitignore`.
- **A4 Live evidence for every external format.** Every HTML parser, challenge detector and solver payload must come from a live capture saved by the tools built in M10.4.1 and used in M10.6, or from a provider document you opened on the day. Record the URL, date and outcome in `docs/M10_CAPTURE_LOG.md`. Where this document writes 'expected' or 'verify', that is a hypothesis, not a fact. If a capture is impossible even with the whole access stack (for example the site is down), set that engine's status to `parser_pending` (a technical state that the router skips automatically) and write it in `docs/M10_PROGRESS.md`; never write the parser from memory.
- **A5 Every access action is explained.** Each fetch records every attempt (rung, proxy id, profile id, outcome, milliseconds, challenge type). Section 4.3 defines the record.
- **A6 Costs are visible.** Every paid action (CAPTCHA solve, proxy gateway call) writes a ledger row (section 6).
- **A7 Offline tests.** Tests use fake transports and saved fixtures; no test calls the internet or an API. Live checks carry `@pytest.mark.live` and run only on request (`uv run pytest -m live`).
- **A8 Do not break existing interfaces.** `FetchLadder(session).fetch(url)`, `SearchRouter(session).search(...)`, `LLMRouter`, and every existing test keep working. M10 adds capability behind them.
- **A9 Windows 10**** and PowerShell.** Use `pathlib`, `subprocess.run([...], shell=False)`, explicit `encoding='utf-8'`. Scripts for the owner are `.ps1`.

**Working loop and memory** are exactly as in `04_M9` section 0: read the task and the sections it cites, grep for existing code, write tests first, implement, run `uv run pytest -q` and ruff on touched files, update `docs/M10_PROGRESS.md` with the real acceptance output, commit with the task ID (for example `M10.4.2`).

## 1. The owner's decision and exactly what it overrides

The previous specification made these choices on its own; the owner has reversed all of them. Each row says what changes.

| Where (in `04_M9_PIPELINE.md`) | Earlier choice | Now |
| --- | --- | --- |
| 1 (constraints) | FlareSolverr and the CAPTCHA solver stay off by default; direct egress is the default | Both are on. Egress mode is `auto` (section 5): direct first for easy hosts, proxy pool for hosts configured as hard and after any block |
| 7.8 | `solve_cloudflare=True` forbidden unless a new key exists | `solve_cloudflare` is on by default for the browser rung and used whenever a Cloudflare challenge is detected |
| 8.2 | Google HTML fallback tried at most once; a consent or CAPTCHA page counts as failure | Google HTML search is a primary access method. Consent walls are accepted automatically; CAPTCHA pages are solved; the page is retried through rotation (section 11) |
| 8.2, 8.3, 8.6 | Google Maps optional and unverified; OpenStreetMap the default for the `maps` purpose | Google Maps is the primary maps source with full coverage tooling (section 12). OSM stays as a second, complementary source; both run and results are merged |
| 8.2 | Bing by HTML, official API not to be built | Confirmed: Microsoft retired the Bing Search APIs on 11 August 2025 (Microsoft Learn lifecycle announcement), so Bing is HTML-only; it is enabled |
| 8.7 | `_escalate` either implemented or deleted | Deleted and replaced by the access layer (section 4); adapters never run their own HTTP |
| 7.8 | Browser rung only after a block | Already extended in M9.3.3 with JavaScript-shell escalation; M10 keeps that and adds challenge-aware routing |
| Not specified | Proxy rotation, CAPTCHA-farm solvers, fingerprint control | Fully specified here (sections 7 to 10) |
| `config/network.yaml` | `respect_robots_txt: true` (not read by any code) | Set to `false`, so the file tells the truth (task M10.0.3) |

## 2. Verified current state (ground truth at the start of M10)

Checked by running code or reading files on 2026-11-30, and by opening the cited pages. Re-check anything you rely on; if your check disagrees, trust your check and write a DECISIONS row.

### 2.1 What exists in the repo

- **Rung 6 (CAPTCHA) is a stub.** `enrich/fetch.py::_rung6_captcha` imports `solve_captcha` and then always raises `BlockedError(6, 'captcha solver requires a challenge key extracted from the blocked page; no key present for <url>')`. It never calls the solver. Turning its flag on today changes nothing.
- **No challenge detection and no sitekey extraction exist.** The only detector is `looks_blocked(status, html)` in `enrich/fetch.py` (a coarse status and marker check).
- **`enrich/challenges.py` (85 lines)** holds two adapters. `flaresolverr_fetch(url, *, timeout=75.0)` posts `{'cmd': 'request.get', 'url': url, 'maxTimeout': ms}` to `<base>/v1` (base from `engines.yaml` `escalation.flaresolverr.url`, default `http://localhost:8191`) and returns `payload['solution']` when `status == 'ok'`. `solve_captcha(site_key, page_url, *, captcha_type='hcaptcha')` supports only NopeCHA (`POST https://api.nopecha.com/token/` with JSON `{type, sitekey, url, key}`), enforces a daily cap with an in-memory counter `_DAILY_CALLS` (it resets on every restart and is not persisted), and reads the key with `get_secret('nopecha_api_key')`.
- **Bug B9: rung 5 can never return a page.** `_rung5_flaresolverr` reads `solution.get('html')`. FlareSolverr's documented response puts the page in `solution.response` (the object also has `url`, `status`, `headers`, `cookies`, `userAgent`; sources: the FlareSolverr README and its forks, read 2026-11-30; verify against https://github.com/FlareSolverr/FlareSolverr). So the HTML is always empty and the rung always reports no solution.
- **Rung 5 sends no proxy and no session, and never reuses the returned cookies or user agent.**
- **Proxy support does not exist.** `config/network.yaml` has `mode: direct | proxy | tor`, `proxy.enabled: false`, `proxy.pool: []` and a `tor:` block, but no Python code reads `mode`, `proxy` or `tor` (searched all of `src/`). The file's `respect_robots_txt` key is not read either.
- **Config flags today.** `config/enrich.yaml` `ladder:` has `rung2_scrapling_stealth: true`, `rung3_scrapling_dynamic: true`, `rung4_botasaurus: false`, `rung5_flaresolverr: false`, `rung6_captcha: false`. `config/engines.yaml` `escalation:` has `flaresolverr.enabled: false` (url `http://localhost:8191`) and `captcha_solver.enabled: false` (provider `nopecha`, `daily_cap: 100`).
- **Rung 4 cannot run.** It imports `botasaurus.browser`, but `botasaurus` is not in `uv.lock`, so the rung raises `BlockedError(4, 'botasaurus unavailable')`. PyPI does have `botasaurus 4.0.97` (a source distribution built from `setup.py`; checked 2026-11-30).
- **Rung map.** `enrich/fetch.py::RUNGS`: 1 plain `httpx.get` with a clear User-Agent; 2 `scrapling.fetchers.Fetcher.get(url)`; 3 `StealthyFetcher.fetch(url, headless=True, network_idle=True)`; 4 botasaurus; 5 FlareSolverr; 6 CAPTCHA. A rung runs only after the previous one raised `BlockedError` (task M9.3.3 adds the JavaScript-shell trigger).
- **Secrets.** `buyerintel.config.get_secret(name)` reads `config/secrets.yaml`; `.env.example` exists. The ledger table `paid_tool_call` is specific to Apollo and Hunter (columns ts, tool, company\_id, credits, outcome) and must not be reused for CAPTCHA spending.

### 2.2 What the installed libraries provide (introspected on the versions in `uv.lock`)

- **scrapling 0.5.1.** `scrapling.engines.toolbelt.ProxyRotator(proxies: list[str | dict], strategy=cyclic_rotation)` with methods `get_proxy()` and `proxies`. `Fetcher.get` and `StealthyFetcher.fetch` both accept `proxy` and `proxy_rotator`. `Fetcher.get` also accepts `impersonate`, `stealthy_headers`, `headers`, `cookies`, `http3`, `follow_redirects`, `retries`, `retry_delay`, `timeout`, `verify`. `StealthyFetcher.fetch` also accepts `solve_cloudflare`, `real_chrome`, `headless`, `hide_canvas`, `allow_webgl`, `block_webrtc`, `useragent`, `locale`, `timezone_id`, `dns_over_https`, `google_search`, `user_data_dir`, `extra_headers`, `extra_flags`, `init_script`, `page_action`, `page_setup`, `wait`, `wait_selector`, `network_idle`, `disable_resources`, `blocked_domains`, `cookies`, `pierce_shadow`, `max_pages`, `retries` and `timeout`. `scrapling.fetchers` also exports `FetcherSession`, `StealthySession`, `AsyncStealthySession`, `RemoteSession` and `AsyncRemoteSession`. The command `scrapling install` exists (it installs the fetcher dependencies and browsers).
- **curl\_cffi 0.17.0** impersonation targets include `chrome99` up to `chrome152` (with `_macos` and `_android` variants), `safari153` up to `safari270` (with `_ios` variants), `firefox133`, `edge99` and `edge101`. List the exact set at implementation time with `from curl_cffi.requests import BrowserType`.
- **browserforge** is installed and `from browserforge.fingerprints import FingerprintGenerator` imports; it generates consistent browser headers and fingerprints.
- **Playwright-family drivers** (`patchright`, `playwright`) are installed; scrapling's `page_action` callback receives a page object from that driver.

### 2.3 What external services document (opened 2026-11-30; confirm on the day you implement)

- **Bing.** Microsoft's lifecycle announcement states that the Bing Search APIs were retired on 11 August 2025 (https://learn.microsoft.com/en-us/lifecycle/announcements/bing-search-api-retirement). Bing is therefore reached through its web pages only.
- **Brave Search API.** A May 2025 report quoted a free tier of 2,000 calls per month. Verify the current tier and endpoint on Brave's own documentation before relying on it.
- **CAPTCHA solver services.** 2Captcha's API v2 (https://2captcha.com/api-docs) uses a JSON protocol with `createTask` and `getTaskResult`; CapSolver, CapMonster Cloud, Anti-Captcha and other services use the same shape. Task type names seen in provider documents and client libraries: `RecaptchaV2TaskProxyless`, `RecaptchaV3TaskProxyless`, `HCaptchaTaskProxyless`, `TurnstileTaskProxyless`, `ImageToTextTask`. A reCAPTCHA solution carries `solution.gRecaptchaResponse`. A 2Captcha Apify page quotes about 2.99 US dollars per 1,000 reCAPTCHA v2 solves and about 0.50 per 1,000 image CAPTCHAs, with failed solves not charged (verify on the provider's pricing page). NopeCHA's token API takes a sitekey and a page URL and returns a token in its `data` field (verify the current endpoint in its documentation).
- **FlareSolverr** (official, https://github.com/FlareSolverr/FlareSolverr). Recommended on Windows through Docker: `docker run -d --name=flaresolverr -p 8191:8191 -e LOG_LEVEL=info --restart unless-stopped ghcr.io/flaresolverr/flaresolverr:latest`. Endpoint `POST http://localhost:8191/v1`. Commands include `request.get`, `request.post`, `sessions.create`, `sessions.list` and `sessions.destroy`. Parameters: `url`, `maxTimeout` (default 60000), `session`, `session_ttl_minutes`, `cookies`, `returnOnlyCookies`, and `proxy` as an object `{'url': 'http://host:port'}` with the scheme mandatory (older READMEs say username and password are not supported; check the current README, because newer versions may accept `username` and `password` in the proxy object). The response's `solution` holds `url`, `status`, `headers`, `response` (the HTML), `cookies` and `userAgent`. A clearance cookie only works when the same User-Agent (and the same IP) is used afterwards.

## 3. What must be live when M10 is finished

| Capability | Done means |
| --- | --- |
| Fetch ladder, rungs 1 to 6 | all six rungs implemented and selectable; rungs 4, 5 and 6 really work; `buyerintel access-selftest` shows each as `ok` or with a named technical reason |
| Challenge detection | Cloudflare (interstitial and Turnstile), reCAPTCHA v2 and v3, hCaptcha, Google 'sorry' page, Yandex SmartCaptcha, generic image CAPTCHA, consent walls, rate-limit pages, JavaScript shells |
| CAPTCHA solving | a free-first solver chain (sections 5.1 and 9) with a daily and monthly solve-quota ledger, tokens injected and the page re-read |
| FlareSolverr | bug B9 fixed; proxy, session and cookie reuse; start script and health check |
| Proxies | pool from file, gateways, optional public lists; health checks; sticky sessions; per-host and per-country rules; rotation on block |
| Fingerprints | profile pool (headers, TLS impersonation, locale, timezone, viewport, WebGL, canvas, WebRTC) consistent with the proxy country; persistent browser profiles |
| Search engines | Google (web page, API optional), Bing, DuckDuckGo, Brave, Yandex, Baidu, Naver, Yahoo Japan, all enabled with parsers from live captures |
| Google Maps | full search, scrolling, place details, city tiling for national coverage, merged with OSM |
| Observability | every attempt stored, every cost stored, an Access tab in the UI, CLI self-tests |

## 4. Architecture: the access layer

New package `src/buyerintel/access/`. Everything that loads a page or runs a query goes through it. `FetchLadder` stays as the public entry point and delegates to the access layer, so existing callers do not change.

```text
  callers: sources/*, enrich/*, search/adapters/*, intake/*, imports (file links)
                  |
          FetchLadder.fetch(url, ...)     (public API unchanged; optional new arguments)
                  |
            AccessClient.get(request)      access/client.py  <- the policy engine
        +---------+-----------+-------------+--------------+
        v         v           v             v              v
   profiles    proxies    sessions     challenge.py     solvers/*
  (who we     (where we   (cookies,    (what blocked    (tokens from paid
   look like)  exit)      user-data)    us?)             services, FlareSolverr,
                                                         scrapling Cloudflare)
        |
        v
   rungs 1..6: httpx, scrapling Fetcher, StealthyFetcher, botasaurus,
               FlareSolverr, CAPTCHA-in-browser
```

### 4.1 Modules

| File | Responsibility |
| --- | --- |
| `access/config.py` | loads and validates `config/access.yaml` (pydantic; unknown keys are an error) |
| `access/profiles.py` | `FingerprintProfile`, the profile pool, selection (section 8) |
| `access/proxies.py` | proxy pool, health, selection, stickiness (section 7) |
| `access/sessions.py` | cookie and user-data persistence per host and profile (section 8.4) |
| `access/challenge.py` | `detect(...)` returning a `Challenge` or None, and sitekey extraction (section 9.1) |
| `access/solvers/` | `base.py`, `task_api.py`, `nopecha.py`, `cloudflare.py`, `flaresolverr.py`, `chain.py` (section 9) |
| `access/inject.py` | puts a solved token into a live browser page and continues (section 9.4) |
| `access/rungs.py` | the six rung functions, each taking an `AccessContext` (section 10) |
| `access/client.py` | `AccessClient`: classifies outcomes, chooses the next action (section 4.2), records attempts |
| `access/ledger.py` | spend ledger and budget checks (section 6) |
| `access/selftest.py` | the self-tests behind `buyerintel access-selftest` |

### 4.2 The decision table (the heart of `AccessClient`)

Every attempt ends in exactly one outcome class. The next action is looked up here, not improvised.

| Outcome class | How it is recognized | Next action (in order) |
| --- | --- | --- |
| `ok` | page returned and passes the caller's `min_visible_chars` and the challenge checks | return it |
| `network` | DNS, connection or TLS error, or a timeout | retry once on the same rung with a different proxy; then escalate one rung |
| `rate_limited` | HTTP 429, or 503 with a rate-limit marker, or a 'too many requests' page | mark the (host, proxy) pair cooling for the configured cooldown; rotate proxy and profile (up to `max_rotations`); wait with jitter; then escalate |
| `geo_block` | a page or status saying the content is unavailable in the region, or a consent or redirect page that differs by country | choose a proxy whose `country` matches the target country (or the engine's region list); retry |
| `js_shell` | 200 with too little visible text (`min_visible_chars`) | go straight to the browser rung (3), keeping the same proxy and profile |
| `consent_wall` | a consent page was recognized (section 9.1) | in the browser, accept it, persist the session so it is not shown again, re-read the page |
| `challenge_cloudflare` | Cloudflare interstitial detected | browser rung with `solve_cloudflare=True`; if still blocked, FlareSolverr (rung 5) and reuse its cookies and user agent; if a Turnstile widget remains, solve it through a solver (section 9) |
| `challenge_captcha` | reCAPTCHA, hCaptcha, Turnstile, SmartCaptcha or the Google 'sorry' page, with a sitekey | solve through the solver chain, inject the token, re-read the page (rung 6) |
| `challenge_unknown` | block page with no recognizable widget | rotate proxy and profile; try the browser rung headed (`headless: false`); then rung 4 (botasaurus); then stop with the class recorded |
| `hard_block` | 401, 403 or a firm refusal page with no challenge | rotate proxy and profile up to `max_rotations`, then escalate rung by rung; the final failure is recorded, never silent |
| `not_found` | 404 or 410 | stop (permanent; no rung can fix it) |

### 4.3 Attempt record

Every call returns an extended `FetchResult` with `attempts: list[Attempt]`, where `Attempt = {rung:int, proxy_id:int|None, profile_id:int|None, outcome:str, http_status:int|None, ms:int, challenge:str|None, solver:str|None, cost_usd:float, note:str}`. Callers that write run reports (`scrape_run.attempts`, `search_run`) store this list, without secrets: proxy ids, never proxy URLs.

## 5. Configuration (`config/access.yaml` and the existing files)

Authority is split like this, and existing keys must not be renamed: the on and off switches for rungs stay in `config/enrich.yaml` under `ladder:`; the service flags stay in `config/engines.yaml` under `escalation:`; everything new lives in `config/access.yaml`. Task M10.0.3 sets the existing flags to `true` and creates the new file.

```yaml
version: 1
mode: auto                 # auto | pool | direct
timeout_s: 30
max_rotations: 3           # proxy+profile rotations per URL before escalating a rung
min_visible_chars: 500     # below this a 200 page counts as a JavaScript shell
browser:
  headless: true           # true | false | auto (auto: headed after a headless challenge)
  solve_cloudflare: true
  real_chrome: false       # true needs Google Chrome installed
  hide_canvas: true
  block_webrtc: true
  allow_webgl: true
  google_search_referer: true
  disable_resources: false
  max_concurrent: 2        # simultaneous browsers
profiles:
  pool_size: 12
  rotate_after_requests: 40
  rotate_after_block: true
  persist_dir: data/profiles
proxies:
  files: [config/proxies.txt]
  gateways: []             # [{name: gw1, url: 'http://user:pass@host:port', country: ANY, sticky_minutes: 10}]
  public_sources: {enabled: true, urls: ['https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&protocol=http&proxy_format=protocolipport&format=text'], max_pool: 200}
  health: {check_url: 'https://www.google.com/generate_204', interval_s: 300, timeout_s: 15, tls_check: true}
  sticky: {requests: 25, minutes: 10}
  cooldown_s: {rate_limited: 600, hard_block: 1800}
  per_host: {}             # {'google.com': pool, 'www.google.com': pool, 'maps.google.com': pool}
  per_country: {}          # {CHN: [proxy_id_or_tag, ...]}
sessions: {persist: true, dir: data/sessions}
captcha:
  enabled: true
  order: [nopecha, llm_vision, capsolver, twocaptcha, capmonster, anticaptcha]   # free first; the paid providers run only if the owner adds a key
  providers:
    twocaptcha:  {kind: task_api, base_url: 'https://api.2captcha.com',    key_secret: twocaptcha_api_key}
    capsolver:   {kind: task_api, base_url: 'https://api.capsolver.com',   key_secret: capsolver_api_key}
    capmonster:  {kind: task_api, base_url: 'https://api.capmonster.cloud', key_secret: capmonster_api_key}
    anticaptcha: {kind: task_api, base_url: 'https://api.anti-captcha.com', key_secret: anticaptcha_api_key}
    nopecha:     {kind: nopecha_token, base_url: 'https://api.nopecha.com', key_secret: nopecha_api_key, quota_per_day: 100}
    llm_vision:  {kind: llm_vision, task: bulk_extraction, types: [image_text]}
  limits: {daily_solves: 100, monthly_solves: 2500, max_wait_s: 180, poll_s: 4}   # 0 = unlimited; counts successful solves across all providers
  proxyless: true          # use the *Proxyless task types unless a provider requires a proxy
flaresolverr: {url: 'http://localhost:8191', session_ttl_min: 10, max_timeout_s: 90, use_sessions: true}
```

The base URLs above are starting points based on each provider's public naming; verify every one against that provider's current documentation before use (rule A4) and fix them in this file, not in code. A provider is used only if its secret exists; providers without a key are skipped with the reason `no_key` and listed in the UI.

`config/proxies.txt` format: one proxy per line as `scheme://user:pass@host:port` (schemes `http`, `https`, `socks5`), optional tags after a space (`country=DE kind=residential`), and `#` starts a comment. The owner creates this file; git ignores it.

`.env.example` and the secrets documentation list these keys: `twocaptcha_api_key`, `capsolver_api_key`, `capmonster_api_key`, `anticaptcha_api_key`, `nopecha_api_key`, `brave_api_key`, `google_cse_api_key`, `google_cse_id`.

### 5.1 Free-tier operating model (the owner uses free tiers only; read before sections 7 to 13)

Everything in this document must work with free resources. Paid providers stay supported through the same interfaces but are never assumed. The facts below were read on 2026-11-30 from provider pages and third-party write-ups; confirm each on the provider's own page when you implement and record the date in `docs/M10_CAPTURE_LOG.md`.

| Resource | What the free tier offers | Consequence for the design |
| --- | --- | --- |
| NopeCHA solving | up to 100 solves a day; credits renew about every 23 hours; free credits are not given to non-residential IPs (datacenter, VPN and proxy IPs get 'Your IP is ineligible for free credits') | solver API calls always leave from the owner's own PC, never through a proxy (rule S1); 100 solves a day is the planning number |
| Webshare free proxies | 10 shared datacenter proxies, 1 GB a month, HTTP and SOCKS5, API access (third-party analyses; verify on webshare.io) | 10 IPs for easy hosts and as a fallback; 1 GB is small, so proxied browser loads block heavy resources and bytes are counted (rule S6) |
| Public proxy lists | ProxyScrape's endpoint `https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&protocol=http&proxy_format=protocolipport&format=text` (also mirrored on GitHub); GeoNode's list API needs a browser User-Agent | a 2026 third-party test found about 6 percent of a sampled list working (7 of 120): expect nearly all entries dead, validate every entry, use for easy hosts only |
| FlareSolverr | free and open source; a precompiled Windows x64 build is on its releases page (no Docker needed), or Docker | the free Cloudflare-challenge solver, run on the owner's PC |
| scrapling `solve_cloudflare`, botasaurus, curl\_cffi, browserforge | free libraries (installed, or installable) | first line of defence |
| Google Programmable Search API | a free daily quota (about 100 queries a day; verify) and keys | optional: Google results without a CAPTCHA |
| Brave Search API | a free monthly quota quoted at 2,000 calls (May 2025 report; verify) | optional low-friction engine if the owner creates a key |
| LLM providers already configured (Gemini, Groq and others in `providers.yaml`) | free tiers with rate limits | usable for the free image-CAPTCHA path (S2); the router has no image input today, a task adds it |

**Rules S1 to S9** (they refine, and where they conflict override, the defaults earlier in this document).

- **S1 Solver traffic is direct.** Calls to solver services (NopeCHA, any other) never go through a proxy. This keeps free credits eligible and keeps API keys off third-party proxies.
- **S2 Free-first solver order.** (1) Browser-based Cloudflare solving: scrapling `solve_cloudflare`, then FlareSolverr. (2) NopeCHA's free quota for reCAPTCHA, hCaptcha and Turnstile. (3) Free LLM vision through the existing router for simple image-text CAPTCHAs only (best effort: success is measured in `captcha_solve`, and the solver is demoted when most of its answers are rejected). (4) Avoidance: wait, rotate engine or profile, retry later (S3). (5) Paid providers only if a key exists. Image-grid CAPTCHAs (select all squares) are not attempted by the LLM path; they go to NopeCHA or are deferred.
- **S3 Capacity-aware deferral instead of failure.** When a job needs something that is out of quota, cooling down or blocked on every available route, it is not failed. The job returns `JobOutcome(status='retry', run_after=<time>)` where the time is the next quota reset, the end of the host cooldown, or 60 minutes with jitter, whichever fits. Task M10.0.5 makes the queue accept `run_after` in an outcome and not count such a deferral toward `max_attempts`. The UI shows 'deferred until \<Cairo time>: \<reason>'.
- **S4 Pacing.** `AccessClient` enforces a per-(exit IP, host class) token bucket before every attempt, using the `pacing` table below, so every caller is paced automatically. At the Google default a single IP does roughly 100 queries an hour, so large Google jobs are overnight batches.
- **S5 Engines by friction.** Spend scarce capacity last. Order: DuckDuckGo (ddgs), Brave (if a key exists), Bing page, the regional engines for their countries (Yandex, Baidu, Naver, Yahoo Japan), Google API (if keys exist), Google page, Google Maps. Purposes that need two engines (`find_domain`, `find_sources`) take the first two available in this order. Google page and Maps are used when the lower-friction engines returned fewer than `min_results` (default 5), and for the `maps` purpose, always with a sticky session, a persistent profile and pacing.
- **S6 Bandwidth budgets.** The attempt record gains `bytes: int`. `proxies.budgets` sets a monthly megabyte cap per proxy tag; the proxy layer sums bytes per tag and calendar month and stops choosing a tag whose budget is spent. Browser fetches through a budgeted proxy set `disable_resources=True` unless a task needs images.
- **S7 Protect the home IP.** The owner's own residential IP is the best free asset (accepted by free solver credits, keeps consent and clearance cookies). Add a `per_host` policy value `direct_then_pool` to section 7.3 (direct first; proxies only after a block on the direct IP) and make it the default for google.com, www.google.com and the Maps hosts. A circuit breaker per (exit, host) stops that host on that exit for `breaker_minutes` after `challenges` challenge or rate-limit outcomes inside `window_minutes`, and defers its jobs (S3). This is a technical safeguard against burning the IP, not a policy block (rule A1).
- **S8 Paid upgrade path (unused now).** Adding a paid provider or proxy means adding its key or entry and a quota. Nothing else changes, and nothing in M10 may assume it exists.
- **S9 Say what free achieves.** `buyerintel access-stats` and the UI Access tab show, per host and per rung, attempts, successes, challenges seen, solves used, bytes used and deferrals, so the owner sees what the free resources deliver and where they run out.

Additions to `config/access.yaml` (merge the `proxies` keys into the existing `proxies:` block; do not create a second one):

```yaml
pacing:                    # seconds between requests per exit IP and host class: [min, max]
  google_serp: [25, 45]
  google_maps_action: [5, 10]
  bing: [8, 15]
  brave: [5, 10]
  duckduckgo: [5, 10]
  yandex: [20, 40]
  baidu: [12, 25]
  naver: [12, 25]
  yahoo_japan: [10, 20]
  default: [2, 5]
breaker: {challenges: 3, window_minutes: 10, breaker_minutes: 60}
proxies:                   # merge into the existing block
  budgets: {webshare: {mb_per_month: 900}}
  per_host: {'google.com': direct_then_pool, 'www.google.com': direct_then_pool, 'maps.google.com': direct_then_pool}
engine_order: [duckduckgo, brave, bing, regional, google_api, google_html, google_maps]
```

These pacing numbers are starting points; tune them from `access-stats`.

**FlareSolverr on the owner's PC (Windows 10).** Prefer the precompiled Windows x64 build from the official releases page (https://github.com/FlareSolverr/FlareSolverr/releases): download the zip, extract it, run `flaresolverr.exe`; it needs a Chrome or Chromium it can find (verify in its README). The Docker route works too but on Windows 10 needs Docker Desktop with WSL 2 (verify the prerequisites); default to the executable. Task M10.5.4 adds `scripts/start_flaresolverr.ps1 -Mode exe|docker -Path <folder>` and a health check: a GET on `http://localhost:8191/` should return JSON whose `msg` says FlareSolverr is ready (community reports show this; verify with the version you run).

## 6. Data model and the ledger

One migration, created in task M10.1.1. Name it with the next free revision number (run `uv run buyerintel db-status` first and continue the sequence). Follow the migration rules of `04_M9` section 4: add tables only, nullable or defaulted columns, naive UTC datetimes through `timeutil`. All six tables (the five below plus access\_attempt from section 10.8) are high volume or sensitive: add their names to `AUDIT_EXCLUDE` in `db/audit.py`.

| Table | Columns (all exact; `id INTEGER PRIMARY KEY` implied) |
| --- | --- |
| `captcha_solve` | ts DATETIME, provider VARCHAR(30), challenge\_type VARCHAR(30), host VARCHAR(120), ok BOOLEAN, latency\_ms INTEGER, task\_id VARCHAR(80), error VARCHAR(300), reported\_bad BOOLEAN DEFAULT 0. Index on (ts), (provider, ts) |
| `proxy` | url\_hash VARCHAR(64) UNIQUE (sha256 of the normalized proxy URL), display VARCHAR(120) (scheme, host and port only, credentials masked), scheme VARCHAR(10), kind VARCHAR(12) (datacenter, residential, mobile, gateway, public, unknown), country VARCHAR(60), tags JSON, source VARCHAR(10) (file, gateway, public), status VARCHAR(12) DEFAULT 'active' (active, quarantined, dead), success\_ema FLOAT DEFAULT 0.5, latency\_ms\_ema INTEGER, fail\_streak INTEGER DEFAULT 0, uses INTEGER DEFAULT 0, last\_used, last\_ok, last\_checked, added\_at DATETIME, quarantine\_reason VARCHAR(80) |
| `proxy_host_state` | proxy\_id INTEGER FK proxy.id, host VARCHAR(120), cooling\_until DATETIME, fails INTEGER DEFAULT 0, oks INTEGER DEFAULT 0, UNIQUE (proxy\_id, host) |
| `fingerprint_profile` | spec JSON (the full profile, section 8.1), country VARCHAR(60), created\_at, last\_used\_at DATETIME, uses INTEGER DEFAULT 0, blocks INTEGER DEFAULT 0, retired BOOLEAN DEFAULT 0, user\_data\_dir VARCHAR(260) |
| `session_state` | host VARCHAR(120), profile\_id INTEGER FK fingerprint\_profile.id, proxy\_id INTEGER FK proxy.id NULL, cookies JSON, user\_agent VARCHAR(400), updated\_at DATETIME, expires\_at DATETIME, UNIQUE (host, profile\_id, proxy\_id) |

**Credentials never enter the database.** Proxy URLs with credentials live in `config/proxies.txt` or `config/access.yaml` and are held in memory keyed by `url_hash`; the table keeps only the masked `display`. Cookies in `session_state` are session cookies of public sites (for example consent or clearance cookies), never account cookies (rule A2).

**Quota ledger (`access/ledger.py`).** The owner uses free tiers, so the ledger counts solves and bytes, not dollars (there is deliberately no cost column; if a paid provider is ever added, add a nullable cost column in a new migration). `record_solve(...)` writes a `captcha_solve` row for every solver call, successful or not. `solves_today(provider=None)` and `solves_month(provider=None)` count rows with `ok = 1` (UTC day and calendar month). A provider with `quota_per_day` is also limited by its own quota; NopeCHA's free credits renew about every 23 hours, so give it a rolling 23-hour window (verify on its page). `check_quota(provider)` raises `QuotaExhausted(scope, used, cap, resets_at)` when a limit would be exceeded; a cap of 0 means unlimited. `QuotaExhausted` is not a failure: the access client moves to the next provider in `captcha.order`, and when none is left the caller defers the job (section 5.1, rule S3). When a site rejects a token, call the provider's report-incorrect operation if it has one (verify the name in its document) and set `reported_bad`; a provider whose last 20 solves were more than 60 percent bad is demoted for 24 hours.

## 7. Proxy rotation

Files: `access/proxies.py`, `access/proxy_health.py`. CLI: `proxy-import FILE`, `proxy-list`, `proxy-test [--all] [--id N]`, `proxy-remove ID` (section 13).

### 7.1 Sources

1. **File.** Each path in `proxies.files` is read at start and re-read when its modification time changes. Format in section 5. Entries are upserted by `url_hash`; entries that disappear from the file become `dead`.
2. **Gateways.** Rotating provider endpoints from `proxies.gateways` (one host and port that gives a new exit IP per connection or per session). A gateway is one `proxy` row with `kind='gateway'`; it is never quarantined for a single IP ban. Where a provider selects the exit through the username (a session suffix or a country suffix), the entry may carry `session_username_template` and `country_username_template`, filled by `proxies.py` when it needs a new exit or a specific country; the exact templates come from the provider's document and are written by the owner in the config.
3. **Public lists (on in the free setup).** `public_sources.urls` lists plain-text pages of `host:port` entries. They are fetched daily, validated, capped at `max_pool`, and stored with `kind='public'`. They are free but slow, short-lived and often already blocked by large search engines; use them for easy hosts only. Because a public proxy operator can read unencrypted traffic and tamper with it, public proxies are used only for HTTPS targets with certificate verification on, and never with any credentials or cookies other than public-site session cookies (this follows from rule A2).

### 7.2 Health

On load and every `health.interval_s`, and on demand through `proxy-test`, request `health.check_url` through each proxy with `httpx` (`proxy=` argument; confirm the name for httpx 0.28.1 with `inspect`), expecting status 200 or 204 within `health.timeout_s`. Update `latency_ms_ema` and `last_checked`. With `tls_check: true`, never pass `verify=False` through a proxy; a TLS verification error quarantines the proxy with reason `tls_untrusted` (a proxy that intercepts HTTPS presents a certificate your system does not trust). Detect the exit country by tag; if a proxy has no `country` tag and `access.yaml` defines `geo_check_url`, call it through the proxy once and store the result (choose a free service, record it in DECISIONS, and keep it optional).

### 7.3 Selection

`choose(host, *, country=None, exclude=(), session_key=None) -> Proxy | None`:

1. **Policy.** `mode: direct` returns None. `per_host[host]` of `pool` forces a proxy, `direct` forces None. In `auto`, return None for hosts that have had no block in the last 24 hours and are not listed in `per_host`; otherwise use the pool. If the pool is empty, return None and log `no_proxy_available` (a technical skip shown in the UI).
2. **Candidates.** `status = 'active'`, not cooling for this host (`proxy_host_state.cooling_until`), not in `exclude`, and matching `country` when one is requested (if none match, take any and log `country_fallback`).
3. **Stickiness.** If `session_key` has an active binding (fewer than `sticky.requests` requests and younger than `sticky.minutes`), return the bound proxy. Searches and Maps scrolling must pass a `session_key` so the whole operation keeps one exit IP.
4. **Weighted pick.** Weight = `max(0.05, success_ema) ** 2` divided by `max(1, latency_s)`, ties broken by least recently used. Record the binding.

### 7.4 Feedback

After every attempt `report(proxy, host, outcome)`: `ok` raises `success_ema` by `0.1 * (1 - ema)`, clears `fail_streak`, increments `oks`; `rate_limited` sets `cooling_until = now + cooldown_s.rate_limited` for that host and increments `fails`; `hard_block` and challenge outcomes set `cooldown_s.hard_block`; `network` lowers `success_ema` by `0.2 * ema` and increments `fail_streak`. Three network failures in a row quarantine the proxy for 30 minutes (reason `network`); ten mark it `dead` until the file or health check revives it. Quarantined proxies are re-tested by the health loop.

### 7.5 Plumbing (verify each with `inspect` and a test)

- Rung 1 (httpx): `httpx.get(url, proxy=<url>, headers=profile.headers, ...)`.
- Rung 2 (scrapling `Fetcher.get`): `proxy=<url or dict>`; check which forms are accepted and write a test that passes a local stub proxy.
- Rung 3 (scrapling `StealthyFetcher.fetch`): `proxy=`, which for browser drivers is commonly a string or a dict with `server`, `username` and `password`; confirm with `inspect` and the library's documentation and test with a stub.
- Rung 5 (FlareSolverr): the `proxy` parameter of `request.get`, `{'url': 'http://host:port'}` (see 2.3 about credentials; if the installed FlareSolverr version lacks credential support, the rung uses only proxies without credentials and says so in the attempt note).
- CAPTCHA tasks use the `*Proxyless` task types unless `captcha.proxyless: false`.
- scrapling's own `ProxyRotator` exists but is not used; selection is ours so that health, cooling and stickiness apply.

### 7.6 Tests

Pure unit tests with a fake clock for selection, stickiness, cooling, quarantine and revival; a table test for the policy rules; an integration test that sends a request through a tiny local forward proxy (plain HTTP target) to prove the `proxy=` plumbing for httpx and scrapling; no external network.

## 8. Fingerprint profiles and sessions

Files: `access/profiles.py`, `access/sessions.py`, `config/geo_profiles.yaml`.

### 8.1 The profile

`FingerprintProfile` (stored as JSON in `fingerprint_profile.spec`): `id`, `country`, `locale` (for example `en-US`), `languages` (the Accept-Language list), `timezone_id`, `viewport` (width and height), `platform` (`windows`, `macos`, `linux`), `impersonate` (a curl\_cffi target from the installed list), `user_agent`, `headers` (a dict generated with browserforge's header generator), `webgl` (bool), `canvas_noise` (bool), `webrtc_block` (bool), `device_scale_factor`, `color_scheme`.

**Generation.** Use `browserforge.fingerprints.FingerprintGenerator` (and its header generator; check the exact class names and arguments with `inspect`) to produce a consistent header set and screen size for a chosen browser and operating system. Then pick the curl\_cffi `impersonate` target whose browser and major version match the generated user agent (for example a Chrome 150 user agent gets `chrome150`, if present in `BrowserType`).

**Consistency rules (a validator `validate(profile)` enforces them and tests cover each).** The user agent's browser and major version equal the `impersonate` target's; the platform in the user agent equals the platform in the client-hint headers; `timezone_id` and `locale` follow the proxy's country from `config/geo_profiles.yaml` (a table of country to locale, Accept-Language list and IANA time zone; fill at least Egypt, United Arab Emirates, Saudi Arabia, Turkey, Germany, France, Italy, Spain, Netherlands, Belgium, United Kingdom, United States, Canada, Russia, China, South Korea, Japan, India, Brazil, Australia); a profile never mixes a Windows user agent with macOS fonts or an Android viewport.

### 8.2 Mapping a profile to each rung (all keys already verified in 2.2)

- **Rung 1 (httpx).** `headers=profile.headers`, proxy.
- **Rung 2 (`Fetcher.get`).** `impersonate=profile.impersonate`, `stealthy_headers=True`, `headers=profile.headers`, `cookies=<session cookies>`, `proxy=...`, `timeout=...`, `follow_redirects=True`.
- **Rung 3 (`StealthyFetcher.fetch`).** `headless=<browser.headless>`, `network_idle=True`, `locale=profile.locale`, `timezone_id=profile.timezone_id`, `useragent=profile.user_agent`, `allow_webgl=profile.webgl`, `hide_canvas=profile.canvas_noise`, `block_webrtc=profile.webrtc_block`, `real_chrome=<browser.real_chrome>`, `google_search=<browser.google_search_referer and target is not google>` (this makes the first navigation look like it came from a Google search), `solve_cloudflare=<browser.solve_cloudflare>`, `user_data_dir=<profile user_data_dir>`, `proxy=...`, `disable_resources=<browser.disable_resources>`, `cookies=...`, `page_action=...`. Pass only keys present in the verified list; a test asserts that every key the code can pass is in `StealthSession.__annotations__`.
- **Rung 4 (botasaurus).** Uses its own browser; pass the proxy and user agent where its API allows (read its documentation; if it cannot take them, record that in the attempt note).
- **Rung 5 (FlareSolverr).** `userAgent` is not set by us; we adopt the user agent FlareSolverr returns for any follow-up request (section 10.3).

### 8.3 Pool and rotation

Keep `profiles.pool_size` active profiles, created lazily and persisted. A request takes a profile that fits the proxy's country (generating one if none fits). A profile stays bound to one proxy for a session. After `rotate_after_requests` requests, or after a block when `rotate_after_block` is true, the profile is `retired` and a new one is generated; retired profiles keep their rows for statistics (`blocks`, `uses`).

### 8.4 Sessions and cookies

- The browser rung uses `user_data_dir = data/profiles/<profile id>` so consent and other session cookies persist between runs.
- For HTTP rungs, cookies are stored in `session_state` per (host, profile, proxy) with the user agent that earned them and an expiry (the cookie's own expiry, otherwise one hour).
- After a solved challenge (a Cloudflare clearance cookie, a Google consent cookie, a solver token exchange that sets cookies), store the resulting cookies immediately. A stored cookie set is reused only when the profile's user agent and the proxy match the ones stored, because clearance cookies are bound to both. Never store or send cookies from the owner's own browser (rule A2).
- `headless: auto` runs headless first and switches to a visible browser window for that URL after a headless challenge that was not solved, then returns to headless.

### 8.5 Tests

Validator tests for every consistency rule (build bad profiles and assert the specific error); a test that the generated profile's `impersonate` target exists in `BrowserType`; a test of the kwargs mapping (keys subset of the verified lists, no forbidden key such as `solve_cloudflare` when the flag is off); session store tests for expiry, matching rules and persistence.

## 9. Challenge detection and the free-first solver chain

Files: `access/challenge.py`, `access/solvers/*`, `access/inject.py`. Read section 5.1 first: the order of solvers, the direct-only rule for solver traffic (S1) and deferral (S3) come from there.

### 9.1 Detection

`detect(url, status, headers, html) -> Challenge | None`. `Challenge` holds `kind`, `sitekey` (when the kind has one), `page_url`, `extra` (kind-specific values such as a reCAPTCHA data-s value or an action name), `evidence` (the markers that matched) and `confidence`. Detection must be cheap (string and tag checks, no network) and must run on every response before it is cached or returned; a page with a challenge is never cached (check how `enrich/fetch.py` caches today and fix it if challenge pages can be stored).

The kinds, with the signals to start from. **Every signal here is a hypothesis taken from how these systems are commonly built; confirm and correct each one against a live capture saved in M10.4 or M10.6 (rule A4) before the detector ships, and keep one fixture per kind.**

| Kind | Signals to look for | What the solver needs |
| --- | --- | --- |
| `cloudflare_interstitial` | status 403 or 503; page title 'Just a moment...'; markers containing `cf-chl` or `challenge-platform`; a response header `cf-mitigated: challenge`; server header `cloudflare` | nothing: browser solving (`solve_cloudflare`) or FlareSolverr |
| `cloudflare_turnstile` | an element with class `cf-turnstile` and `data-sitekey`; a script from `challenges.cloudflare.com/turnstile` | sitekey, page URL |
| `recaptcha_v2` | an element with class `g-recaptcha` and `data-sitekey`; an iframe whose URL contains `recaptcha/api2/anchor` with a `k=` parameter | sitekey, page URL, sometimes a data-s value |
| `recaptcha_v3` | a script `recaptcha/api.js?render=<sitekey>` and no visible widget | sitekey, page URL, action name, minimum score |
| `hcaptcha` | an element with class `h-captcha` and `data-sitekey`; an iframe from `hcaptcha.com` | sitekey, page URL |
| `google_sorry` | the URL path starts with `/sorry/` on a Google host, or the page carries a reCAPTCHA widget inside a form that posts back to a `/sorry/` address | sitekey, page URL, the form's hidden fields (including any data-s value) |
| `yandex_smartcaptcha` | an element with class `smart-captcha` or a script from `smartcaptcha.yandexcloud.net`, with `data-sitekey`; a Yandex URL path containing `showcaptcha` | sitekey, page URL (support depends on the solver; see 9.3) |
| `baidu_verify` | a redirect to a Baidu verification host or a slider or rotation widget | usually unsupported by free solvers: defer and switch engine |
| `generic_image_captcha` | an `img` next to an input whose name or id contains `captcha`, with no known widget | the image bytes |
| `consent_wall` | a host such as `consent.google.com`, or a form and buttons whose text matches the accept list (English 'Accept all', 'I agree'; German 'Alle akzeptieren'; French 'Tout accepter'; Spanish 'Aceptar todo'; Italian 'Accetta tutto'; Turkish 'Kabul et'; Russian 'Принять все'; Chinese '全部接受'; extend from captures) | nothing: click accept in the browser |
| `rate_limit_page` | status 429 or a page whose text says too many requests or unusual traffic without a widget | nothing: cooldown, rotation |

Sitekey and parameter extraction is a function per kind (`extract_recaptcha_v2(html) -> sitekey, data_s`, and so on), tested on the fixtures. The coarse `looks_blocked(status, html)` in `enrich/fetch.py` stays as a fallback and maps to `challenge_unknown`.

### 9.2 Solver interface and chain

```python
@dataclass
class Solution:
    kind: str            # 'token' | 'text' | 'cookies'
    value: str | dict    # token, text, or cookie list
    provider: str
    task_id: str | None
    ms: int

class Solver(Protocol):
    name: str
    def supports(self, challenge: Challenge) -> bool: ...
    def solve(self, challenge: Challenge, ctx: AccessContext) -> Solution | None: ...   # raises SolverError, QuotaExhausted
```

`access/solvers/chain.py::solve(challenge, ctx)` walks `captcha.order`. A solver is skipped, with the reason recorded in the attempt note, when: it has no key (`no_key`), it does not support the challenge kind (`unsupported`), its quota is used (`quota`), or it is demoted (`demoted`). A `SolverError` moves to the next solver. If nothing solves the challenge the chain returns `Unsolved(reason, retry_at)` and the access client defers (S3) or escalates per the decision table. Every call writes a `captcha_solve` row. Solver traffic is direct (S1): the solvers build their own `httpx` client with no proxy.

### 9.3 The solvers

- **Browser Cloudflare solving (free).** Not a separate call: rung 3 passes `solve_cloudflare=True` to `StealthyFetcher.fetch`. After the call, run `detect` on the result; if a Cloudflare kind remains, go to FlareSolverr.
- **FlareSolverr (free).** Described in section 10.3. It returns cookies, the user agent and the page; the cookies and user agent are stored in `session_state` (section 8.4).
- **NopeCHA (free quota).** `access/solvers/nopecha.py`. Supported kinds: reCAPTCHA v2 and v3, hCaptcha, Turnstile (verify the list on its documentation). The repo's current adapter posts `{type, sitekey, url, key}` to `https://api.nopecha.com/token/`; before relying on it, read the current NopeCHA developer documentation (https://developers.nopecha.com) and confirm the endpoint, the authentication method, the type names (for example whether reCAPTCHA v2 is `recaptcha2`), whether a call returns the token directly or a job id that you poll, and the response field (community examples show the token in `data`). Write what you confirmed into `docs/M10_CAPTURE_LOG.md`. Enforce `quota_per_day` from `access.yaml` through the ledger (not an in-memory counter, which the old code used). Do not use NopeCHA for kinds it does not list; Yandex SmartCaptcha and Baidu verification fall through to deferral unless a solver that lists them is configured.
- **LLM vision (free, best effort).** `access/solvers/llm_vision.py`, for `generic_image_captcha` only. The existing `LLMRouter` has no image input. Task M10.4.6 adds an optional `images: list[bytes]` argument to `LLMRouter.complete_json`, honored only by providers that have `vision: true` in `config/providers.yaml` (start with Gemini; confirm on its documentation how inline images are sent and that the free tier allows them; providers without the flag are skipped). The solver screenshots or downloads the CAPTCHA image, asks for the characters only (`schema={'text': str}`), validates length and character set against `captcha.llm_vision: {min_len, max_len, charset}` in `access.yaml`, and submits. It never attempts image-grid challenges. Success is judged by whether the challenge disappears on the next page load, and the result goes to the ledger, so the solver demotes itself when it is mostly wrong. This path sends only the CAPTCHA image to the LLM provider, never a page or any other data.
- **Paid task-API providers (optional, off without a key).** `access/solvers/task_api.py`: one generic client for services that use the JSON `createTask` and `getTaskResult` protocol (2Captcha, CapSolver, CapMonster Cloud, Anti-Captcha). Configure `base_url`, the `key_secret` name, and a `task_types` map from challenge kind to the provider's task type name (for example `RecaptchaV2TaskProxyless`, `HCaptchaTaskProxyless`, `TurnstileTaskProxyless`, `RecaptchaV3TaskProxyless`, `ImageToTextTask`; names differ slightly between providers, so take them from each provider's documentation). Poll `getTaskResult` every `poll_s` seconds up to `max_wait_s`. Read the token from `solution.gRecaptchaResponse`, `solution.token` or `solution.text`, whichever the response contains. Test it only against a local fake HTTP server; it must be fully implemented so that adding a key later works, but nothing may depend on it.

### 9.4 Injecting a solution and continuing

`access/inject.py::apply(page, challenge, solution)` runs inside the browser rung's `page_action`:

1. Find the response field for the kind (for reCAPTCHA a textarea named `g-recaptcha-response`; for hCaptcha one named `h-captcha-response`; for Turnstile an input named `cf-turnstile-response`; confirm the names in the fixture), set its value, and dispatch `input` and `change` events.
2. If the widget declares a callback (a `data-callback` attribute or a callback in the page script, as the fixture shows), call it with the token through `page.evaluate`.
3. Otherwise submit the form that contains the widget. For `google_sorry` this is a normal form post back to the `/sorry/` handler with the hidden fields it already holds; after a pass, expect a redirect to the original search URL and new cookies (a cookie that exempts the session from further checks is the thing to look for in the live capture; record its name).
4. Wait for navigation or network idle, run `detect` again on the new HTML, and report success only if the challenge is gone.
5. On success, persist the cookies and user agent (section 8.4) so later requests from the same profile and exit do not meet the challenge again. This is the main way the free quota is stretched.
6. On failure, mark the solve `reported_bad` and call the provider's report operation if it has one.

The Playwright-style page API available inside `page_action` is the installed driver's (`patchright` 1.64.4); check method names with `inspect` before use (rule R2).

### 9.5 Tests

- Detector: one test per fixture asserting the kind, sitekey and extra fields; negative tests on ordinary pages (a news article that mentions CAPTCHA must not trigger).
- Chain: fake solvers cover no key, unsupported, quota exhausted, demoted, error then success, all failed (`Unsolved` with `retry_at`), and the order from config.
- Ledger: quota windows (UTC day, calendar month, rolling 23 hours for a provider that declares it).
- Injection: a local page served by `http.server` that contains a fake widget and a form that only accepts a request with the expected field; run the real `inject.apply` through a real browser when one is installed (mark `@pytest.mark.browser`, skipped when no browser is installed).
- Task API client: against a fake local server for create, poll, error, timeout.
- `captcha-test` (section 13): a live command, never run by tests.

## 10. Fetch ladder v2: AccessClient, rungs 1 to 6, FlareSolverr

Files: `access/client.py`, `access/rungs.py`, `access/flaresolverr.py` (the adapter moves here from `enrich/challenges.py`, which keeps thin wrappers so old imports work), `access/memory.py`.

### 10.1 Public API

`FetchLadder.fetch(url, *, min_visible_chars=None, purpose=None, session_key=None, country=None, host_class=None, actions=None, accept=None) -> FetchResult`. Every new argument is optional and the defaults reproduce today's behavior.

| Argument | Meaning |
| --- | --- |
| `min_visible_chars` | below this much visible text a 200 page counts as a JavaScript shell (default from `access.yaml`; M9.3.3 added the argument) |
| `purpose` | `page`, `serp`, `maps` or `profile`; chooses the pacing key and the default start rung |
| `session_key` | keeps one proxy and one profile for a multi-step operation (a search, a Maps scroll) |
| `country` | asks for an exit in that country when the pool has one |
| `host_class` | pacing key such as `google_serp`; defaults from the URL's host |
| `actions` | a list of named page actions for the browser rung (accept consent, scroll feed, click load more); implemented as `page_action` pipelines |
| `accept` | a callback `accept(html) -> bool` for caller-specific success (a SERP must contain results or the engine's no-results marker); a page that fails it is treated as a failed attempt, not returned |

`FetchResult` keeps its fields (`url`, `html`, `rung`, `from_cache`) and gains `attempts` (section 4.3 plus `bytes`), `status`, `final_url` and `cookies`. A new exception `AccessError(outcome_class, attempts)` subclasses whatever exception `FetchLadder.fetch` raises today when every rung fails (read `enrich/fetch.py` to find its name), so existing handlers keep working. A second exception `Deferred(until, reason)` means 'not now' (S3); jobs convert it with the helper `pipeline/jobs/_defer.py::deferred_outcome(exc)` into `JobOutcome(status='retry', run_after=until)`. Task M10.5.5 updates every job that fetches or searches to catch `Deferred`.

### 10.2 The loop inside `AccessClient.get`

1. **Cache.** Return a cached page when the caller allows it. Never cache a page that carries a challenge, fails `accept`, or is a JavaScript shell.
2. **Breaker and pacing.** If the circuit breaker is open for (exit, host) raise `Deferred`. Otherwise wait on the token bucket for (exit, host class) (S4).
3. **Pick the context.** Proxy by section 7.3 (with `session_key` stickiness), profile by section 8.3, stored session cookies by section 8.4.
4. **Start rung.** The last rung that worked for this host within 7 days (kept in `access/memory.py`, persisted to `data/access_memory.json`), else rung 1, else rung 3 for `serp` and `maps` purposes on hosts configured as hard. Skip rungs whose flag is off or that are unavailable (a technical skip with its reason).
5. **Attempt.** Run the rung, build an outcome class from status, `detect(...)`, `min_visible_chars` and `accept`, record the attempt, and give feedback to the proxy and profile (sections 7.4 and 8.3).
6. **Decide** with the table in section 4.2: retry with another proxy and profile, go to another rung, solve a challenge (section 9) and re-read, wait, or stop. After a solved challenge store the session cookies (8.4).
7. **End.** Return the first `ok` result. When every route is exhausted raise `AccessError` with the class of the last outcome, or `Deferred` when the cause is quota, cooldown or an open breaker. A failure is never silent: the attempts are stored (10.8).

### 10.3 The rungs

| Rung | Implementation (flags and keys verified in sections 2.1 and 2.2) | Notes |
| --- | --- | --- |
| 1 | `httpx.get(url, headers=profile.headers, proxy=..., timeout=..., follow_redirects=True)` | always on; replaces the clear-User-Agent request for hosts where that identity is refused (the `politeness.user_agent` stays for hosts that are not hard) |
| 2 | `Fetcher.get(url, impersonate=profile.impersonate, stealthy_headers=True, headers=..., cookies=..., proxy=..., timeout=..., follow_redirects=True)` | flag `rung2_scrapling_stealth` |
| 3 | `StealthyFetcher.fetch(url, ...)` with the keys of section 8.2 and a `page_action` pipeline: accept consent, detect and solve a challenge (section 9.4), then the caller's `actions` | flag `rung3_scrapling_dynamic`; limited by `browser.max_concurrent`; `solve_cloudflare` from `browser.solve_cloudflare` |
| 4 | botasaurus, imported lazily in `access/rung4.py` | flag `rung4_botasaurus`; see 10.5 |
| 5 | FlareSolverr (10.4) | flag `rung5_flaresolverr` plus `escalation.flaresolverr.enabled` |
| 6 | the solve-and-inject path inside rung 3's pipeline (section 9.4), triggered when the outcome is `challenge_captcha` | flag `rung6_captcha` plus `escalation.captcha_solver.enabled`; replaces the stub `_rung6_captcha` |

`enrich/fetch.py::RUNGS` and `_run_rung` keep their shape; the functions now delegate to `access/rungs.py`. Keep the existing names (`rung3_scrapling_dynamic` and so on) in config.

### 10.4 FlareSolverr (fixes bug B9)

Adapter `access/flaresolverr.py`:

- **Health.** `GET <url>/` should return JSON whose `msg` says it is ready (community reports show this; verify with the version you run). Cache the result for 60 seconds. If it is down the rung is unavailable with reason `flaresolverr_down` (a technical skip shown in the UI), never an exception that aborts the ladder.
- **Request.** `POST <url>/v1` with `{'cmd': 'request.get', 'url': url, 'maxTimeout': ms, 'session': <id when use_sessions>, 'proxy': {'url': 'http://host:port'}, 'cookies': [...]}`. Send the `proxy` object only when the chosen proxy has no credentials, or when the version you run supports credentials (2.3); otherwise skip proxies for this rung and note it.
- **Response.** On `status == 'ok'` read the page from `solution['response']` (not `solution['html']`, which was the bug), the cookies from `solution['cookies']`, and the user agent from `solution['userAgent']`. Write the test first with a fake server returning the documented shape.
- **Sessions.** With `use_sessions`, create one FlareSolverr session per (host, profile) with `session_ttl_minutes` and destroy it when the profile retires.
- **Cookie reuse.** Store the returned cookies and user agent in `session_state` for (host, profile, proxy). Later HTTP-rung requests to that host must send that exact user agent and the closest curl\_cffi `impersonate` target; if such a request is refused, go back to FlareSolverr for that request. A clearance cookie also depends on the exit IP, so reuse it only with the same proxy (or direct).
- **Concurrency.** FlareSolverr starts a browser per request when no session is used; limit calls to 1 at a time by default.
- **Never** send account cookies or log in (rule A2).

### 10.5 Rung 4 (botasaurus) as an optional extra

botasaurus is free but heavy and is not in `uv.lock`. Task M10.5.3 tries `uv add --optional stealth botasaurus` (pre-approved by this document; log a DECISIONS row), verifies that it installs and imports on the owner's Windows 10 and Python 3.12, and implements `access/rung4.py` by reading botasaurus's own documentation for the browser API (do not guess its decorator arguments). If it cannot be installed here, the rung reports `unavailable: botasaurus not installed` and `access-selftest` says so; the rest of the ladder is unaffected.

### 10.6 Tests

Use fake rung functions to test the whole loop: every outcome class in section 4.2 leads to the listed action; rotation counts stop at `max_rotations`; a JavaScript shell goes to rung 3 keeping the proxy and profile; a solved challenge stores cookies and the next request reuses them; the breaker opens after the configured number of challenges and the next call raises `Deferred`; a page that fails `accept` is never cached; `Deferred` becomes a `retry` outcome with the right `run_after`. A FlareSolverr fake server (local `http.server`) covers health, request, session create and destroy, proxy parameter, and the `response` field.

### 10.7 Per-host memory

`access/memory.py` records, per host, the last successful rung and when. It only chooses where to start; it never skips a protective check.

### 10.8 Attempt log and statistics

A sixth table, `access_attempt`, created with the other five in task M10.1.1: ts, host VARCHAR(120), host\_class VARCHAR(30), rung INTEGER, proxy\_id INTEGER NULL, profile\_id INTEGER NULL, outcome VARCHAR(24), http\_status INTEGER, ms INTEGER, bytes INTEGER, challenge VARCHAR(30), solver VARCHAR(30), note VARCHAR(200). Index on (ts) and (host, ts). A daily job deletes rows older than 30 days. `buyerintel access-stats [--days N]` and the UI Access tab aggregate it (S9). Notes pass through `redact`.

## 11. Search engines: all enabled, parsers from live captures

Files: `search/adapters/*.py` (the package from M9.5.1), `search/router.py`, `config/engines.yaml`. The owner wants every engine enabled. Enabled does not mean guessed: each adapter's parser comes from a live capture (rule A4), and until its fixture is merged the engine's `status` is `parser_pending` and the router skips it. That is a technical state, not a block, and tasks M10.6 and M10.7 clear it engine by engine.

### 11.1 Adapter rules

- Page-based adapters load pages only through `FetchLadder.fetch(url, purpose='serp', session_key=<one per query run>, country=..., host_class=<engine>, accept=<results or the engine's no-results marker>)`. No adapter runs its own HTTP for pages and nothing builds its own proxy, profile or CAPTCHA logic.
- API-based adapters (Google Programmable Search, Brave API) use `httpx` directly, because these are plain API calls, with quotas enforced by the budgets in `engines.yaml` (extend M9's per-day budgets with `per_month`).
- Exceptions: `EngineBlocked(outcome_class, retry_at)` (from `AccessError` or `Deferred`) and `EngineParseError` (the page loaded but the parser found nothing and the no-results marker is absent; this is stored with the HTML sample path for debugging, because it means the engine changed its layout).

### 11.2 Engines

Every URL pattern, parameter and region code in this table is a hypothesis to confirm with the live capture (rule A4). 'Friction' is the expected chance of meeting a challenge from a home IP.

| Engine | Access, in order | URL and parameters to confirm | Friction and challenge to expect | Pacing key |
| --- | --- | --- | --- | --- |
| `duckduckgo` | the existing `ddgs` adapter; then the HTML endpoint through the access layer | `https://html.duckduckgo.com/html/` with a `q` parameter | low | `duckduckgo` |
| `brave` | API if `brave_api_key` exists (verify endpoint, header name and free quota on Brave's documentation); else the page | `https://search.brave.com/search?q=...`, an offset parameter for paging | low to medium | `brave` |
| `bing` | the page through the access layer (the API is retired, section 2.3) | `https://www.bing.com/search?q=...`, language and country parameters (for example `setlang`, `cc`), a `first` parameter for paging | medium | `bing` |
| `google_api` | Programmable Search JSON API with `google_cse_api_key` and `google_cse_id` (existing adapter; confirm the free daily quota) | `https://www.googleapis.com/customsearch/v1` | none | budget only |
| `google_html` | the page through the access layer, browser rung preferred, consent accepted, `google_sorry` solved or deferred | `https://www.google.com/search?q=...` with `hl`, `gl`, `start` (and check whether `num` still works) | high: consent wall, reCAPTCHA on `/sorry/` | `google_serp` |
| `yandex` | the page, browser rung preferred | `https://yandex.com/search/?text=...`, a region parameter (`lr`) and a page parameter (`p`) | high: SmartCaptcha | `yandex` |
| `baidu` | the page; result links are Baidu redirect URLs that must be resolved (`Fetcher.get(url, follow_redirects=True)` and read the final URL) | `https://www.baidu.com/s?wd=...`, a `pn` offset | medium; verification pages (usually deferred) | `baidu` |
| `naver` | the page, browser rung preferred | `https://search.naver.com/search.naver?query=...`, a `start` offset | medium | `naver` |
| `yahoo_japan` | the page | `https://search.yahoo.co.jp/search?p=...`, a `b` offset | low to medium | `yahoo_japan` |

Routing and order follow section 5.1 rule S5 and the region table of `04_M9` section 8.3; queries for the regional engines are translated by the planner (`04_M9` section 8.4).

### 11.3 Parsing rules (all derived from the fixtures)

- Keep organic results only: title, URL, snippet, `rank`, `display_url`. Skip advertisements, 'people also ask' boxes and carousels unless a fixture shows they carry company data worth a separate result kind.
- **Google local pack and Maps-like blocks** become results of kind `local` with `extra` holding name, address, phone and website when the page shows them; they flow to intake as `IntakeRow`s with `door='B'`.
- Resolve redirect wrappers (Baidu) and strip tracking parameters. Deduplicate by normalized URL across pages.
- Paging: `serp_pages` (default 2, per engine in config). Stop early when a page repeats or has fewer than a handful of results.
- A result page is valid only if it has at least one result or the engine's documented no-results marker; otherwise it is blocked or changed (`EngineBlocked` or `EngineParseError`), never an empty success.

### 11.4 Router changes

Remove `_escalate` and its tests (decision logged in M9's DECISIONS; M10 replaces it). The router tries engines in the order of `engine_order` and the region table. `EngineBlocked` moves to the next engine; when every engine for the query is blocked or in quota or cooldown the router raises `Deferred` with the earliest `retry_at`. Health decay and cooldown stay; they now read the outcome classes. `search_run` gains `outcome` and `engine_chain` (the engines tried, with each outcome) through a small migration in M10.1.1.

### 11.5 `engines.yaml` per engine

```yaml
engines:
  google_html:
    enabled: true            # the owner's decision (rule A1): always true
    status: parser_pending   # ok | parser_pending (set by the capture task, never by hand)
    verified: none           # live | none
    last_capture: null
    serp_pages: 2
    min_results: 5
    host_class: google_serp
```

Keep the existing keys of each engine and add these; the router reads `status` and skips `parser_pending` engines with the logged reason.

### 11.6 Tests

Per engine fixtures under `tests/fixtures/search/live/`: `<engine>_normal.html`, `<engine>_no_results.html`, and where it happens `<engine>_consent.html` and `<engine>_challenge.html`. Tests assert at least 5 results with titles and URLs, the no-results marker, ranking, redirect resolution, and that the challenge and consent fixtures are detected by section 9. Router tests with fake adapters cover order, skip on `parser_pending`, block then next engine, all blocked then `Deferred`, and the `per_month` budget. `buyerintel search-selftest` is live and never run by tests.

## 12. Google Maps: primary maps source with national coverage

Files: `search/adapters/google_maps.py`, `geo/cities.py`, `pipeline/jobs/maps.py`. Google Maps is the primary source for the `maps` purpose; the OpenStreetMap adapter from `04_M9` task M9.5.5 stays enabled beside it and both run for the same plan (their rows are merged by intake). Pacing key `google_maps_action`, `per_host` policy `direct_then_pool`, always with a `session_key`, a persistent profile and the breaker (section 5.1, rules S4 and S7).

### 12.1 What one search does

`google_maps.search(query, *, lat=None, lng=None, zoom=None, country=None, max_results=120, detail=True) -> list[IntakeRow]` loads one Maps search page through `FetchLadder.fetch(url, purpose='maps', session_key=..., actions=[...])`, browser rung, and then:

1. **Consent.** Accept a consent wall if shown (section 9.1); the profile's persistent browser data keeps the answer for later runs.
2. **Wait for the results list.** The results panel is commonly a scrollable feed container (expected: an element with `role="feed"`; confirm in the fixture). Fail with `EngineParseError` when it never appears and the page is not a challenge.
3. **Scroll loop.** Scroll the feed container with `page_action` until an end-of-list marker appears, or the item count has not grown for 3 rounds, or `max_scroll_rounds` (default 40) is reached; pause a jittered 1 to 2 seconds between scrolls. Count items by their result-card selector from the fixture.
4. **Collect cards.** For every card read what the list shows (name, category, rating, review count, address fragment, and phone or website when displayed) and the link to its place page.
5. **Details (when `detail=True`).** For each place that lacks a website or a phone, open its place page in the same session (paced) and read name, category, address, phone, website, opening hours and the coordinates (the URL commonly carries them; confirm the pattern). Bound the work with `detail_per_search` (default: all, configurable) so one search stays within its time budget; places beyond the bound are returned with what the card gave.
6. **Optional speed-up, only after the DOM version works and is tested:** the results may also arrive in a JSON-like network response (the browser rung can capture responses as in `04_M9` scenario L8); if a fixture shows a stable structure, parse it as the first choice and keep the DOM path as the fallback. Do not build this from memory.

### 12.2 Output rows

Each place becomes an `IntakeRow` (`04_M9` section 5.1): `name`, `address`, `city` and `country` (from the address and the search's country), `phones`, `website` (unwrap Google redirect URLs and drop tracking parameters; a Maps or Google host is never a company website), `category`, `profile_url` = the place URL, and `extra` = `{rating, reviews, place_id, lat, lng, hours, maps_url}`. `place_id` is whatever stable identifier the place URL or page exposes (read it from the fixture). Source label `maps:google`, `door='B'`. Deduplicate inside a run by `place_id`, then by name plus address. Intake treats a place with a website and a phone as `rich`, and one without a website as `located`, so the existing router sends it to `DOMAIN_FIND` when needed.

### 12.3 Coverage: why tiling, and how

A single Maps search returns a limited number of places (commonly a little over 100; measure it in the capture and write the number in `docs/M10_CAPTURE_LOG.md`). National coverage therefore means many small searches.

- **Cities.** `geo/cities.py::load_cities(iso2, min_population)` reads `data/geo/cities_<ISO2>.csv`, built by `buyerintel geo-sync --country <ISO3>` from the free GeoNames dump (the `cities15000` file at https://download.geonames.org/export/dump/; confirm the file name, the columns and the licence terms on that page the day you implement it). Columns kept: name, ascii name, latitude, longitude, population, admin1. Convert between country formats with `resolve/countries.py`.
- **Tiles.** For a city of population at least `min_pop` (default 100,000; configurable) make one centre search; for large cities add a grid of N by N cells around the centre (default N = 2 above 1 million people, 3 above 3 million; configurable) at a closer zoom, so each cell is its own search.
- **Keywords.** The cross product of roles (wholesaler, importer, distributor, packer, supplier) and products (herbs, spices, herbal tea, seeds, medicinal plants, essential oils), taken from `ontology.py` and the planner (`04_M9` section 8.4), in English and in the local language where `search/translate.py` has a translation.
- **Jobs.** New job types extend the catalog in `04_M9` section 6.2: `MAPS_PLAN` (payload `{country, keywords?, min_pop?, grid?}`) expands into `MAPS_SEARCH` jobs (payload `{query, lat, lng, zoom, country, city, max_results, detail}`) with `dedupe_key = 'maps:<country>:<city>:<keyword>:<cell>'`, priority below interactive work. A `MAPS_SEARCH` job runs one search, sends the rows to `intake_rows(door='B', source='maps:google', run_id=...)` and records counts in its result. It returns `Deferred` through the helper when the breaker is open or the session meets an unsolved challenge, so the plan resumes by itself.
- **Throughput (free setup).** At the default pacing one search with scrolling and details takes roughly 10 to 20 minutes, so a single IP completes a few searches an hour. A whole country is a plan of days; it runs in the background and the UI shows progress (jobs done, rows found, deferred, next run).

### 12.4 OSM beside Google

The `osm` adapter runs for the same city and keyword plan (its own jobs, pacing default). Rows from both go through intake, which merges on domain, phone and name plus city. Do not suppress either source.

### 12.5 Tests

Fixtures (live captures, section 12.6): `maps_results_scrolled.html` (the results list after scrolling), `maps_place.html`, `maps_consent.html`, `maps_challenge.html` if one was met. Tests: card parser; place-page parser; website unwrapping and the rule that a Google host is never a website; the scroll loop against a fake page object that grows by a fixed number of items per scroll and stops after 3 flat rounds or the maximum; city loader on a 20-line sample file; tile generation (grid size by population, stable dedupe keys, no duplicate cells); plan expansion creates exactly the expected jobs and re-running it creates none; resume after `Deferred`; intake mapping (`rich` versus `located`).

### 12.6 What must be learned from the live capture (do not guess; rule A4)

The exact search URL form and the way a centre and zoom are given; the results container and card selectors; the end-of-list marker; the place-page selectors for phone, website, address and hours; where the coordinates and a stable place identifier sit; whether results arrive in a parsable network response; the number of places a search returns at most; how consent and any challenge look on this surface. Each answer goes into `docs/M10_CAPTURE_LOG.md` with the date.

## 13. CLI, scheduler jobs and UI additions

### 13.1 New CLI commands (none exists today except where noted)

| Command | What it does |
| --- | --- |
| `access-selftest [--rung N] [--engines] [--challenges]` | prints a table \`component |
| `access-stats [--days N]` | per host and rung: attempts, successes, challenges, solves used, bytes, deferrals (section 10.8) |
| `proxy-import FILE`, `proxy-list`, `proxy-test [--all] [--id N]`, `proxy-remove ID` | section 7 |
| `captcha-quota` | solves used and left today and this month per provider |
| \`captcha-test --kind recaptcha\_v2 | hcaptcha |
| `capture-page URL [--rung N] [--purpose P] [--out PATH] [--note TEXT]` | fetches through the access layer and saves the HTML, a metadata JSON (URL, time, rung, proxy id, outcome, challenge) and, with the browser rung, a screenshot, then appends a line to `docs/M10_CAPTURE_LOG.md` |
| `capture-serp --engine E --query Q [--country C] [--page N]` | the same for an engine's result page |
| `maps-search QUERY [--city C] [--lat X --lng Y --zoom Z] [--limit N] [--no-detail] [--dry-run]` | runs one Maps search now and prints the rows (`--dry-run` does not touch the database) |
| `maps-plan --country ISO3 [--min-pop N] [--grid N] [--keywords A,B]` | expands a plan into `MAPS_SEARCH` jobs and prints the counts |
| `geo-sync --country ISO3` | downloads and prepares the cities file |
| `flaresolverr-check` | health check with the version and user agent it reports |
| `search-selftest` | from `04_M9` M9.5.6; unchanged name, now implemented through the access layer |

### 13.2 New job types and scheduler tasks

Job types (extend `04_M9` section 6.2): `MAPS_PLAN`, `MAPS_SEARCH`, `ACCESS_SELFTEST` (payload `{engines: bool}`; result stored in the job's `result`), `PROXY_HEALTH`, `PROXY_REFRESH`, `ACCESS_PRUNE`. Mission Control maps `MAPS_*` to the Discover gate and the others to none (they are system jobs, shown on the System page). Scheduler tasks (only enqueue, per `04_M9` 6.4): `proxy_health` every `health.interval_s`, `proxy_refresh` daily, `access_prune` daily (deletes `access_attempt` rows older than 30 days and expired `session_state` rows), `engine_selftest` weekly (enqueues `ACCESS_SELFTEST` with `engines=true`; it spends a few queries of free capacity, which is acceptable).

### 13.3 UI

- **System page, new tab 'Access'.** Rung status; the proxy pool (id, masked display, kind, country, status, success rate, latency, bytes used this month against its budget, hosts it is cooling for); profiles (count, retired, blocks); solver quota (used and left today and this month, bad-answer rate, whether demoted); breaker state per host and exit (open until when); the last 50 attempts with outcome and challenge; engine table (enabled, status, verified, last capture, last result); and buttons 'Run self-test', 'Re-test proxies', 'Refresh public proxies', each enqueuing its job.
- **Mission Control 'Needs attention'** gains: the number of jobs deferred and the earliest time they resume with the reasons; a solver whose quota is used up and when it resets; a breaker open for a host; FlareSolverr down; engines in `parser_pending`; no usable proxy for a host that needs one.
- **Search page** shows each engine's `status` and `verified` labels in plain text, and a 'Maps' purpose with country, city and keyword pickers that enqueues a `MAPS_PLAN`. Times are shown in Cairo time (`04_M9` section 10.5).
- **Sources and Companies pages** are unchanged except that a company whose source is `maps:google` or `osm` shows the source label.

### 13.4 Tests

`CliRunner` smoke tests (`--help` exit 0) for every new command; `AppTest` for the Access tab and the new Mission Control lines on a seeded database (deferred jobs, open breaker, exhausted quota, down FlareSolverr); job tests for the new job types with fake access and fake adapters.

## 14. Milestones and tasks

Build in this order; a milestone starts when the previous one is done, with proof in `docs/M10_PROGRESS.md` (create it from the template in `docs/M9_PROGRESS.md`, adding a section 'Unverified items' and a section 'Engines pending'). Commands are PowerShell, run from the repo root. Every task follows the working loop in section 0. When a task needs the internet and your environment has none, build against fixtures, mark the live part `unverified` in the progress file, and continue; the live capture happens in M10.6 on the owner's machine.

### M10.0 Foundations

- **M10.0.1** Save this document as `docs/05_M10_FULL_ACCESS.md` and add it to the README documentation table. Create `docs/M10_PROGRESS.md` and `docs/M10_CAPTURE_LOG.md` (columns: date, surface, URL or query, tool, rung, proxy id, outcome, challenge, note). Add DECISIONS rows for: the owner's decision that all access capabilities are on (the overrides in section 1), the free-tier-only constraint (5.1), the retained boundary A2, and the correction that the owner's PC runs Windows 10 (earlier documents say Windows 11; treat them as Windows 10). *Acceptance:* the files exist and are committed.
- **M10.0.2** (A3) Create `buyerintel/redact.py::redact(text)` masking API keys, bearer tokens, `user:pass@` in URLs and query-string keys named key, token or password; use it in `logging_setup.py` as a log filter. Verify `.gitignore` covers `config/secrets.yaml`, `config/proxies.txt`, `data/` and `.env`; add `config/secrets.example.yaml` and extend `.env.example` with the key names of section 5. *Acceptance:* `git check-ignore -v config/proxies.txt config/secrets.yaml data/x` prints a matching rule for each, and `uv run pytest tests/test_redact.py -q` passes.
- **M10.0.3** (section 5) `access/config.py` (pydantic, unknown keys rejected) and `config/access.yaml` with the values of sections 5 and 5.1. Set the ladder flags `rung4_botasaurus`, `rung5_flaresolverr`, `rung6_captcha` to `true` in `config/enrich.yaml`; set `escalation.flaresolverr.enabled` and `escalation.captcha_solver.enabled` to `true` in `config/engines.yaml`; in `config/network.yaml` set `mode: auto` and `respect_robots_txt: false` (nothing reads it; the file must tell the truth). *Acceptance:* a test loads `access.yaml` and rejects a copy with an unknown key; `Select-String -Path config/enrich.yaml -Pattern 'rung[456]'` shows `true`.
- **M10.0.4** Browser setup. Run `uv run scrapling install` (confirm the command with `uv run scrapling --help`), verify a Chromium is available to patchright, and document the Windows 10 steps in the README. Register the pytest markers `live` and `browser` (skipped by default; `browser` tests also skip when no browser is installed). *Acceptance:* `uv run pytest -q` shows no unknown-marker warnings, and a `@pytest.mark.browser` smoke test fetches a local `http.server` page with `StealthyFetcher.fetch` and checks its text.
- **M10.0.5** (S3) Deferral in the queue. Let a job function return `JobOutcome(status='retry', run_after=...)`; the worker re-queues it at that time and does not count it toward `max_attempts` (decrement `attempts` and increment a new `deferrals` counter, added in M10.1.1). Add `pipeline/jobs/_defer.py::deferred_outcome(exc)`. *Acceptance:* a test defers one job 10 times in a row and it stays `queued`, never `dead`.

### M10.1 Data model and ledger

- **M10.1.1** (section 6, 10.8, 11.4, 0.5) One migration: the five tables of section 6, `access_attempt`, `work_item.deferrals`, and `search_run.outcome` plus `search_run.engine_chain`; models; `AUDIT_EXCLUDE`. *Acceptance:* the migration test upgrades a database that already contains M9 data and keeps it.
- **M10.1.2** `access/types.py`: `Attempt`, `Challenge`, `Solution`, `FingerprintProfile`, the outcome-class enum with the eleven classes of section 4.2, `AccessError`, `Deferred`, `QuotaExhausted`. *Acceptance:* unit tests for construction and serialization (no secrets in any repr).
- **M10.1.3** `access/ledger.py` quota functions (sections 5.1 and 6): day, month and rolling-23-hour windows, `QuotaExhausted` with `resets_at`, demotion after bad solves. *Acceptance:* `uv run pytest tests/test_ledger.py -q` with a fake clock.
- **M10.1.4** `access_attempt` writer, `redact` on notes, and the daily prune function. *Acceptance:* a test writes 3 rows, ages 2 of them past 30 days, and prune leaves 1.

### M10.2 Proxies (section 7)

- **M10.2.1** Loaders for the file, gateways and public sources; normalization, `url_hash`, masked display; credentials held only in memory. *Acceptance:* tests for every format variant and for a credential never appearing in a `repr`, a log line or the database.
- **M10.2.2** Health checks through `httpx` with the proxy argument confirmed by `inspect`, TLS-verification quarantine, country tags, revival. *Acceptance:* tests with a local stub proxy and a stub that presents an untrusted certificate (or a simulated TLS error).
- **M10.2.3** Selection, stickiness, feedback, cooling per host, budgets (S6) and the policies `pool`, `direct`, `direct_then_pool`, `auto`. *Acceptance:* fake-clock tests covering every rule of 7.3, 7.4 and S6.
- **M10.2.4** Plumbing for rung 1, 2, 3 and 5 (7.5): confirm each library's accepted proxy forms with `inspect`, write the results in DECISIONS, and test with a local forward proxy for a plain-HTTP target. *Acceptance:* `uv run pytest tests/test_proxy_plumbing.py -q`.
- **M10.2.5** CLI `proxy-import`, `proxy-list`, `proxy-test`, `proxy-remove`; jobs `PROXY_HEALTH` and `PROXY_REFRESH`; scheduler tasks. *Acceptance:* `CliRunner` tests; importing the same file twice creates no duplicates.

### M10.3 Fingerprints and sessions (section 8)

- **M10.3.1** `config/geo_profiles.yaml` (the countries listed in 8.1), the generator on browserforge (confirm class names with `inspect`), the validator. *Acceptance:* a test per consistency rule using deliberately bad profiles.
- **M10.3.2** The per-rung kwargs mapping. *Acceptance:* a test asserting every key the mapping can emit is in the verified key lists (`GetRequestParams` and `StealthSession` annotations) and that `solve_cloudflare` appears only when its flag is on.
- **M10.3.3** Session store, user-data directories, expiry and matching rules. *Acceptance:* tests for reuse only with the same user agent and proxy, expiry, and persistence across a reload.
- **M10.3.4** Profile pool, rotation, retirement. *Acceptance:* tests for rotation after N requests and after a block.

### M10.4 Capture tools, challenge detection, solvers (section 9)

- **M10.4.1** `capture-page` and `capture-serp` (13.1) using the existing `FetchLadder`, writing files and appending to `docs/M10_CAPTURE_LOG.md`. *Acceptance:* a test captures a local page and checks the three output files and the log line.
- **M10.4.2** Capture challenge fixtures with those tools: the public demo pages for reCAPTCHA, hCaptcha and Turnstile (take the URLs from the vendors' documentation), plus any real challenge or consent page that appears during M10.6. Save under `tests/fixtures/challenges/` with the date in the log. A kind with no fixture ships with `status: pending_fixture` in `config/challenge_kinds.yaml` and is listed under Unverified items. *Acceptance:* one fixture per available kind and a log line each.
- **M10.4.3** `access/challenge.py`: `detect` and the extraction functions, derived from the fixtures. *Acceptance:* positive tests per fixture and negative tests on ordinary pages.
- **M10.4.4** Solver interface, chain, NopeCHA adapter (after reading its current documentation and logging the answers of 9.3), quota through the ledger. *Acceptance:* chain tests (no key, unsupported, quota, demoted, error then next, all failed) and NopeCHA adapter tests against a fake local server.
- **M10.4.5** Generic task-API client with a fake server (create, poll, error, timeout), disabled without a key. *Acceptance:* `uv run pytest tests/test_task_api.py -q`.
- **M10.4.6** (S2) `LLMRouter.complete_json(images=...)`, the `vision` flag in `config/providers.yaml` (Gemini first, after reading its image-input documentation), and `llm_vision.py`. *Acceptance:* tests with a fake provider and the demotion rule; existing router tests unchanged.
- **M10.4.7** `access/inject.py` and the browser-backed tests (9.5); the `google_sorry` flow tested on its fixture served locally. *Acceptance:* `uv run pytest -m browser tests/test_inject.py -q` passes where a browser is installed.

### M10.5 Fetch ladder v2 (sections 4 and 10)

- **M10.5.1** `AccessClient`: cache rules, token-bucket pacing, breaker, decision table, memory, `Deferred` and `AccessError`. *Acceptance:* the loop tests of 10.6 with fake rungs.
- **M10.5.2** Rungs 1 to 3 on profiles and proxies, with the page-action pipeline (consent, challenge solving, caller actions). *Acceptance:* tests per rung with fake transports; a browser test (`-m browser`) for the pipeline on a local page.
- **M10.5.3** (10.5) Rung 4 as an optional extra. *Acceptance:* either `access-selftest` shows rung 4 `ok`, or it shows `unavailable: botasaurus not installed` and the DECISIONS row says why.
- **M10.5.4** (10.4, bug B9) FlareSolverr adapter fix and features, `scripts/start_flaresolverr.ps1 -Mode exe|docker -Path <folder>`, `flaresolverr-check`. *Acceptance:* a failing test first (the fake server returns `response`, the old code returned nothing), then green; the fake-server tests of 10.6.
- **M10.5.5** Extend `FetchLadder.fetch` (10.1); route every existing caller through it unchanged; make every fetching and searching job catch `Deferred`. *Acceptance:* the full existing suite still passes and a job-level test shows `Deferred` becoming `retry`.
- **M10.5.6** Config wiring for pacing and the breaker; `access-stats`. *Acceptance:* tests for the buckets and the breaker threshold, and a stats query over seeded rows.

### M10.6 Live capture campaign (on the owner's machine, with internet)

- **M10.6.1** Run `buyerintel access-selftest` and record the baseline in the progress file.
- **M10.6.2** For each engine capture, with `capture-serp`, one normal results page for an English product query and one for a region-specific query, one no-results page (a nonsense query), and any consent or challenge page that appears: DuckDuckGo (HTML endpoint), Brave, Bing, Google page, Yandex, Baidu, Naver, Yahoo Japan; capture one API response each for Google Programmable Search and Brave if keys exist (save without the key). Save under `tests/fixtures/search/live/` and log each capture.
- **M10.6.3** Capture the Maps surfaces of section 12.6 (`capture-page` with the browser rung and a scroll action) and answer each question there in the log.
- **M10.6.4** Answer every item of the unknowns register (section 16.2) in `docs/M10_CAPTURE_LOG.md`. If a capture is impossible after the whole stack and rotation, set that engine to `parser_pending` and write why in the progress file.
- *Acceptance:* fixtures and log lines exist per engine and per Maps surface; the progress file lists any pending engine.

### M10.7 Search engines (section 11)

- **M10.7.1** DuckDuckGo HTML fallback. **M10.7.2** Brave (API and page). **M10.7.3** Bing. **M10.7.4** Google Programmable Search (`per_month` and daily budgets). **M10.7.5** Google page (consent, `google_sorry`, local pack). **M10.7.6** Yandex. **M10.7.7** Baidu (with redirect resolution). **M10.7.8** Naver. **M10.7.9** Yahoo Japan. For each: the parser from its live fixtures, tests per 11.6, and `buyerintel engines-verify --engine <name>` (a new command that runs the parser tests on the fixtures and, only if they pass, sets `status: ok`, `verified: live` and `last_capture` in `engines.yaml`). *Acceptance per engine:* the parser tests pass and `engines.yaml` shows `status: ok`.
- **M10.7.10** Router: remove `_escalate`, read `engine_order` and the region table, `EngineBlocked`, `Deferred`, `per_month` budgets, `search_run.outcome` and `engine_chain`. *Acceptance:* the router tests of 11.6.

### M10.8 Google Maps (section 12)

- **M10.8.1** `geo/cities.py` and `geo-sync` (confirm the GeoNames file, columns and licence first). **M10.8.2** Card and place-page parsers from the fixtures. **M10.8.3** The scroll loop and the action pipeline. **M10.8.4** `maps-search`. **M10.8.5** `MAPS_PLAN` and `MAPS_SEARCH` jobs with dedupe keys, resume and deferral. **M10.8.6** OSM coexistence and the merge test. *Acceptance:* the tests of 12.5 and, live, `maps-search "spice wholesaler" --city Cairo --limit 30 --dry-run` prints rows (record the outcome in the log).

### M10.9 CLI, UI and the end-to-end proof

- **M10.9.1** Remaining CLI commands (13.1): `access-selftest`, `captcha-quota`, `captcha-test`, `engines-verify`. **M10.9.2** The UI Access tab and the Mission Control lines (13.3). **M10.9.3** Scheduler tasks and job types (13.2). **M10.9.4** Extend the end-to-end test of `04_M9` section 12.1 (M9.7.5) with a fake access layer: an engine blocked then the next engine used; every engine blocked giving a deferred job that resumes; a Maps plan producing rows through intake; a challenge solved by a fake solver and its cookies reused on the next request; the breaker opening. **M10.9.5** README: a Windows 10 free-tier setup guide (FlareSolverr executable, NopeCHA key, proxies file, `scrapling install`) and a troubleshooting table keyed by outcome class. **M10.9.6** Coverage: `access/` at least 90 percent, `search/adapters/` at least 85 percent, overall at least 80 percent. **M10.9.7** The final acceptance run of section 15.2.

Automation (section 17): do M10.A.1 to M10.A.4 right after M10.5, let M10.A.5 (capture-all) replace the manual work of M10.6, and do M10.A.6 to M10.A.12 after M10.9. Then do M9.7.5 and M9.8 from `04_M9`.

## 15. Definition of done and the owner's checklist

### 15.1 What the owner must provide (superseded by the missions in section 17.1; this list shows what the automation sets up for you)

1. **Internet access on the PC** during M10.6, which captures the live pages every parser is built from.
2. **FlareSolverr:** download the Windows x64 zip from the official releases page, extract it, and put its folder in `config/access.yaml` (key `flaresolverr.exe_path`, added by task M10.5.4) so the start script can launch it. Or run it with Docker.
3. **A free NopeCHA key** in `config/secrets.yaml` as `nopecha_api_key` (100 solves a day, residential IP only; section 5.1).
4. **Optional keys:** `brave_api_key` (Brave Search API free tier), `google_cse_api_key` and `google_cse_id` (Google Programmable Search free quota).
5. **Optional proxies:** the 10 free Webshare proxies, one per line in `config/proxies.txt` (format in section 5); the public proxy lists are already on in `config/access.yaml`.
6. **Google Chrome** installed (optional; enables `browser.real_chrome`).
7. **The PC left on overnight** for long Maps plans and for deferred jobs that resume by themselves.

### 15.2 Final acceptance (task M10.9.7; every line must hold, with the real output pasted into `docs/M10_PROGRESS.md`)

1. `uv run pytest -q` passes completely; coverage meets 14's M10.9.6 targets; `uv run --with ruff ruff check src tests` is clean.
2. `uv run buyerintel access-selftest --engines` prints, with no `fail` line: rungs 1 to 3 `ok`; rung 4 `ok` or `unavailable` with its reason; rung 5 `ok` when FlareSolverr is running (otherwise `flaresolverr_down`); rung 6 `ok` (at least one solver available: NopeCHA with a key, or LLM vision); proxies listed (or 'none configured' if the owner chose none); every engine `ok` with `verified=live`. At most two engines may remain `parser_pending`, each with a written reason from M10.6.4.
3. `uv run buyerintel maps-search "spice wholesaler" --city Cairo --limit 30 --dry-run` prints at least 15 places with names, at least 5 of them with websites (or the progress file records the outcome class and the attempts that prevented it).
4. `uv run buyerintel search-selftest` shows a truthful status for every engine, and a multi-engine query returns merged results.
5. `uv run buyerintel access-stats --days 1` shows attempts recorded by the runs above; `uv run buyerintel captcha-quota` shows the ledger.
6. A deliberately blocked engine (set one engine's host to a closed local port in a test config) is skipped and the next engine answers; when every engine is blocked the job is deferred with a `run_after` and resumes.
7. Mission Control shows the deferred jobs and their reasons, and the System page's Access tab shows rungs, proxies, solver quota, breaker state, recent attempts and engine status.
8. `git grep -n -i -E 'api_key|apikey|password|token' -- . ':!docs' ':!tests'` shows no real secret value (matches on variable names are fine), and a test proves `redact` masks keys and proxy credentials in logs.
9. `docs/M10_CAPTURE_LOG.md` has a dated entry for every engine and every Maps surface, and every item of section 16.2 is answered.

### 15.3 What 'done' does not promise

Done means the machinery works and is honest about itself. It does not promise any success rate: free tiers are small, home IPs get challenged, and sites change. The system's answer to scarcity is pacing, deferral and measurement (S3, S4, S9), not retrying harder.

## 16. Risks, things to learn live, and prompts

### 16.1 Risk register

| Risk | Effect | Built-in answer |
| --- | --- | --- |
| Search engines and Maps restrict automated access in their terms | blocks and challenges on the IP that does it; no account is used, so no account can be penalized | the owner has decided to proceed; pacing, the breaker, sticky sessions with persistent profiles and deferral keep the load low and the IP usable |
| The home IP is flagged | more challenges, longer cool-offs | breaker (S7), `direct_then_pool`, pool of free proxies as fallback, deferral |
| NopeCHA stops giving the IP free credits or changes its terms | no free solver for reCAPTCHA, hCaptcha, Turnstile | the quota ledger shows it, the chain moves to LLM vision (image CAPTCHAs only) or defers; a paid provider can be added later without code changes |
| Free public proxies are dead or tamper with traffic | wasted attempts; a hostile exit can read plain HTTP | validate every entry, HTTPS targets only with certificate checks, easy hosts only, quarantine on TLS errors |
| Webshare's 1 GB a month runs out | proxy tag excluded | bandwidth budget (S6), resource blocking on proxied browser loads |
| FlareSolverr or Chrome versions change | rung 5 or 3 stops working | health checks, `access-selftest`, rung skipped with a visible reason |
| A site changes its layout | a parser returns nothing | `EngineParseError` with a saved HTML sample, status goes to `parser_pending`, weekly `engine_selftest`, recapture with `capture-serp` |
| Secrets leak | stolen keys | `redact`, `.gitignore`, no secrets in the database or logs (A3) |
| Disk growth (`data/profiles`, fixtures, logs) | full disk | prune jobs, size note in `access-stats` |

### 16.2 Things that must be learned from live captures or provider documents (answer each in `docs/M10_CAPTURE_LOG.md`; do not guess)

1. For each challenge kind in 9.1: the real markers, the sitekey location, the response field names, whether a callback exists.
2. Google: the consent wall's accept control; the `/sorry/` form fields; the cookie set after a pass and its lifetime; whether `num` works; the paging parameter; the no-results marker; how a local pack is marked.
3. Bing, Brave, DuckDuckGo HTML, Yandex, Baidu, Naver, Yahoo Japan: URL parameters for language, region and paging; result-block selectors; ad markers; the no-results marker; redirect wrappers; what a challenge looks like.
4. NopeCHA: endpoint, authentication, type names, token versus job id, polling, response field, current free terms and the IP rule.
5. 2Captcha, CapSolver, CapMonster Cloud, Anti-Captcha: base URL, task type names, solution fields, report-incorrect operation, whether `cost` is returned (only needed if a paid provider is ever enabled).
6. FlareSolverr: the version run, the health response, whether proxy credentials are accepted, the executable's Chrome requirement.
7. Brave Search API: endpoint, header name, free quota and its reset. Google Programmable Search: free daily quota and error shape when exhausted.
8. Webshare free plan: the proxy list format and the limits as shown in the dashboard.
9. The accepted proxy forms for `httpx`, `Fetcher.get`, `StealthyFetcher.fetch`, and botasaurus.
10. botasaurus: install result on Windows 10 with Python 3.12 and its browser API.
11. LLM providers: which configured providers accept image input, the request format, and the free-tier limits.
12. Maps: every item of section 12.6.
13. GeoNames: the file name, columns and licence terms of the cities file.

### 16.3 When you are stuck

After three failed attempts at a task, write the failing output and your hypotheses in `docs/M10_PROGRESS.md` under Known issues and move on if the next task does not depend on it. Never invent a selector or a field name, never weaken or delete an assertion, never skip a protective check (redaction, breaker, quota), and never turn a technical failure into a silent success.

### 16.4 Glossary additions

- **Outcome class:** one of the eleven results of an attempt (section 4.2). **Exit:** the IP a request leaves from (the home IP or a proxy). **Session key:** a label that keeps one proxy and one profile for a multi-step operation. **Pacing:** the minimum delay between requests per exit and host class. **Breaker:** the per-host, per-exit stop after repeated challenges. **Deferral:** returning a job to the queue for later instead of failing it. **Quota ledger:** the count of free solver uses. **Capture:** a saved real page used to build a parser or detector. **Profile:** a consistent browser identity (headers, TLS impersonation, locale, time zone, viewport).

### 16.5 Prompts to give opencode

**Session start (paste at the beginning of every session):**

> You are continuing milestone M10 of Calendula BuyerIntel. Read, in order: `docs/01_SPEC.md`, `docs/02_WHAT_THE_USER_TOLD_ME.md`, `docs/03_ADDITIONS.md`, `docs/04_M9_PIPELINE.md` sections 0 to 3, `docs/05_M10_FULL_ACCESS.md` sections 0 to 5.1 in full, `docs/M9_PROGRESS.md` and `docs/M10_PROGRESS.md`. Then state the current task ID, its acceptance line and the sections it cites, and read those sections. Obey rules R1 to R13 of `04_M9` and A1 to A9 here. The owner uses free tiers only and runs Windows 10. Do not start any other task.

**Per task (replace the ID):**

> Do task M10.x.y only. Read the sections it cites. Before editing, grep for every name you will touch and show what exists. Write the tests first. Verify every library call with `inspect` and every external format with a live capture or a provider document opened today (rule A4); log what you confirmed in `docs/M10_CAPTURE_LOG.md`. When the acceptance command passes, run the full suite and ruff on touched files, update `docs/M10_PROGRESS.md` with the real output, add DECISIONS rows for any deviation, commit with the task ID, and stop. Never log or commit secrets. If the spec seems wrong or impossible, choose the more conservative technical option, log it in `docs/DECISIONS.md`, and continue; do not invent behavior.

**Self-check before each commit (answer each line in `docs/M10_PROGRESS.md`):** Did I read every file before editing it? Did I verify each third-party call with `inspect` and each external format with a capture? Did I invent any selector, endpoint, field or parameter? Does every failure produce a recorded attempt and a visible reason? Is the code idempotent and covered by a test that runs it twice? Do tests avoid the internet and paid APIs? Are secrets redacted everywhere? Is the acceptance output pasted?

## 17. Automation: three light missions for the owner, everything else runs itself

This section overrides 15.1. The principle: anything a script can do, a script does. The owner is left with the few things that need a human (signing up for a free account, pressing Enter, pasting a key) and one standing job (keep the PC on at night). All scripts are idempotent (running them twice changes nothing), print what they would do with `-DryRun`, log to `data/logs/` through `redact`, and finish with a plain-language summary of what worked, what was skipped and why.

### 17.1 The owner's missions (the lightest possible)

| Mission | When | Effort | What the owner does |
| --- | --- | --- | --- |
| **1. Run setup** | once | about 10 minutes of attention, then waiting | Open PowerShell in the repo folder and run `.\scripts\setup.ps1 -Capture`. Answer the two or three prompts (Enter skips any). It then works unattended: installs and checks everything, downloads and starts FlareSolverr, registers the nightly tasks, captures every search engine and Maps page that parsers need, and writes `docs/SETUP_REPORT.md`. Expect 30 to 90 minutes in the background |
| **2. Paste one key** | once, during mission 1 | about 3 minutes | When the key wizard opens the NopeCHA page, sign up (free) and paste the key. Optional and equally quick: the Webshare API key (it then fetches the 10 free proxies by itself), a Brave API key, a Google search key. Enter skips any |
| **3. Repair prompt** | only when a banner appears | 30 seconds | If an engine changes its page layout, the UI shows 'Engine X needs a parser update' with one ready-made line. Paste that line into opencode. Otherwise nothing |
| **Standing job** | always | none | Leave the PC on and logged in at night; the scheduled tasks do the rest |

No Docker, no manual downloads, no editing of YAML files, no copying of cookies or proxies by hand. What stays impossible to automate: creating accounts on other companies' websites (they need an email and often a CAPTCHA of their own), so the wizard opens the right page and takes the pasted key.

### 17.2 What gets automated

| Area | Automated behavior |
| --- | --- |
| Environment | install `uv` if missing (the official installer from https://docs.astral.sh/uv/; verify the command), `uv sync`, browser install (`uv run scrapling install`), `db-upgrade`, folder and config creation from templates, `.gitignore` check |
| FlareSolverr | download from `https://github.com/FlareSolverr/FlareSolverr/releases/latest/download/flaresolverr_windows_x64.zip` (checked 2026-11-30: the link resolves and the asset name is right), extract to `tools/flaresolverr/`, start it hidden, health-check it, write its path into `access.yaml`, restart it when it dies, update it weekly |
| Proxies | Webshare free list pulled through its API (`GET https://proxy.webshare.io/api/v2/proxy/list/?mode=direct&page=1&page_size=25` with header `Authorization: Token <api key>`; fields include `proxy_address`, `port`, `username`, `password`, `valid`; confirmed on apidocs.webshare.io), refreshed daily; public lists refreshed and validated daily; dead proxies removed |
| Keys | one wizard that opens each sign-up page, takes the pasted key without echoing it, tests it with one harmless call, and writes `config/secrets.yaml` with permissions limited to the owner |
| Live captures | `capture-all` produces every fixture that M10.7 and M10.8 need (17.3) |
| Scheduling | Windows Task Scheduler entries for FlareSolverr at logon, the worker at logon and nightly, the backup, the weekly self-test; no admin rights needed |
| Tuning | adaptive pacing (AIMD) replaces hand-tuned delays (17.5) |
| Coverage | `maps-plan --auto` picks countries and keeps a steady nightly trickle of Maps searches |
| Repairs | when a parser breaks the system freezes the engine, captures fresh pages, and prepares a one-line repair prompt (17.6) |
| Reports | `docs/SETUP_REPORT.md` after setup; a weekly summary in the UI; Windows notifications, at most three a day |

### 17.3 `scripts/setup.ps1` and `buyerintel capture-all`

**`scripts/setup.ps1 [-Capture] [-DryRun] [-SkipFlareSolverr] [-Reset]`** (Windows PowerShell 5.1 compatible; no admin). Steps, each reported `ok`, `skipped` or `failed` with a reason, and each safe to repeat: (1) check PowerShell, git and `uv` (install `uv` if absent); (2) `uv sync`; (3) browser install and a one-page smoke test; (4) create `config/access.yaml`, `config/secrets.yaml` (from `secrets.example.yaml`), `config/proxies.txt` (a commented template), `.env` if missing; (5) FlareSolverr download, extract, start, health check; (6) `buyerintel db-upgrade`; (7) run `buyerintel setup-keys` (skipped when keys exist; Enter skips each key); (8) `buyerintel proxy-sync-webshare` and `proxy-refresh` when a key or the public lists allow; (9) register the scheduled tasks (17.4); (10) with `-Capture`, run `buyerintel capture-all`; (11) `buyerintel access-selftest --engines`; (12) write `docs/SETUP_REPORT.md` and show a toast. The script is a thin wrapper: all logic worth testing lives in Python commands.

**`buyerintel capture-all [--only ENGINE] [--resume]`** is M10.6 done by the machine. It reads `config/capture_plan.yaml` (generated on first run: for every engine, two product queries from the ontology and planner, one region-specific query for the engines that have a region, and one nonsense query for the no-results page; for Maps, the city Cairo plus one more city and two keywords; for Google API and Brave API, one call each if keys exist). It runs through the access layer at normal pacing, saves each page under `tests/fixtures/search/live/` or `tests/fixtures/maps/` with its metadata and a screenshot when the browser rung ran, and appends to `docs/M10_CAPTURE_LOG.md`. Challenge and consent pages that appear are saved automatically as separate fixtures, so M10.4.2 is fed at the same time. It is resumable, defers on quota or breaker, and finishes with `data/capture_report.md`, a table of engine, pages captured, challenge kinds seen, parser tests present, and status. Then `buyerintel engines-verify --all` runs wherever a parser exists. The parsers themselves are still written by opencode from these fixtures (M10.7 and M10.8); capture-all only removes the manual capturing.

### 17.4 Automation tasks (milestone M10.A)

Order: **M10.A.1 to M10.A.4 right after M10.5** (they unlock live work), **M10.A.5 replaces the manual work of M10.6**, **M10.A.6 to M10.A.12 after M10.9**. Each task is small and independent; acceptance commands are PowerShell.

- **M10.A.1** `scripts/setup.ps1` with the steps above, `-DryRun`, `-Reset` (removes only what setup created), logging, and `buyerintel setup-check` (prints each prerequisite and its state). The PowerShell parses cleanly (`[System.Management.Automation.Language.Parser]::ParseFile` reports no errors in a test) and the Python part is tested. *Acceptance:* `.\scripts\setup.ps1 -DryRun` lists every step and changes nothing (a test compares a directory snapshot before and after); running the real script twice leaves the same state.
- **M10.A.2** `buyerintel setup-keys`: for each missing key, open its sign-up or key page with the default browser (NopeCHA dashboard, Webshare API settings, Brave API, Google Programmable Search console), prompt with hidden input (`getpass`), test the key with one harmless call, and write it to `config/secrets.yaml`, then restrict the file with `icacls` to the current user. Validation calls to confirm from the providers' documents: NopeCHA `GET <base>/status` with `Authorization: Bearer <key>` returning a `credit` field (the NopeCHA API now lives under `https://api.nopecha.com/v1/`, per its extension changelog of June 2026; confirm the exact path); Webshare `GET /api/v2/proxy/list/?mode=direct&page=1&page_size=1`; Brave and Google with one tiny query each. Enter skips a key. *Acceptance:* tests with fake local servers cover valid, invalid (401), skipped and network error, and assert the key never appears in output, logs or the process arguments.
- **M10.A.3** FlareSolverr lifecycle: `flaresolverr-install` (download, extract to `tools/flaresolverr/`, record the version it reports), `flaresolverr-start`, `flaresolverr-update` (find the newest tag from the redirect of `https://github.com/FlareSolverr/FlareSolverr/releases/latest`, which needs no API token, and replace the files when newer), and a watchdog inside the worker that checks health every 60 seconds and restarts the process once per 10 minutes at most. `tools/` is git-ignored. *Acceptance:* tests against a fake release server and a fake `flaresolverr` executable (a small script that serves the health JSON) cover install, start, health, crash and restart, update.
- **M10.A.4** `proxy-sync-webshare`: with `webshare_api_key`, page through the proxy list endpoint (mode `direct`), build `http://username:password@proxy_address:port` entries for valid proxies, write them to `data/proxies.webshare.txt` (git-ignored, read as one more file by the proxy loader), tag `kind=datacenter source=webshare`, and set the bandwidth budget tag. Scheduler task daily. *Acceptance:* a fake Webshare server test covers pagination, invalid proxies skipped, a 401 giving a clear message, and a credential never reaching a log or the database.
- **M10.A.5** `capture-all` and `config/capture_plan.yaml` as in 17.3, plus `data/capture_report.md`. *Acceptance:* with fake adapters and a local fixture server the command captures every planned page, writes the log lines and the report, resumes after an interruption without repeating finished captures, and a challenge page met on the way is saved as its own fixture.
- **M10.A.6** `scripts/register_tasks.ps1` and `unregister_tasks.ps1` using `Register-ScheduledTask` (no admin; run only when the user is logged on): FlareSolverr at logon (hidden); `buyerintel work --max-idle 600` at logon and every night at 01:00 local time; `buyerintel backup` at 03:30; `buyerintel access-selftest --engines` weekly; a stable task-name prefix `BuyerIntel-`. Settings: start when available after a missed run, do not stop on battery, optional wake to run. *Acceptance:* `-DryRun` prints the tasks; after registering, `Get-ScheduledTask -TaskName 'BuyerIntel-*'` lists them; unregister removes only those.
- **M10.A.7** Adaptive pacing (17.5). *Acceptance:* tests with a fake clock for the multiply, the reduce, the cap, the floor and persistence across a restart.
- **M10.A.8** Self-healing and notifications (17.6), plus `scripts/notify.ps1` (a Windows balloon notification through `System.Windows.Forms`, no extra module) with a limit of three notifications a day. *Acceptance:* a test breaks an engine's fixture-fed parser, runs the health pass, and sees: engine `parser_pending`, a fresh capture saved, an entry in `docs/M10_REPAIRS.md` with the repair line, and one notification call.
- **M10.A.9** `maps-plan --auto` and the nightly `maps_autoplan` task (17.7). *Acceptance:* with seeded companies and trade data the plan picks the expected countries, never enqueues more than the nightly limit, skips tiles searched within the refresh window, and finishes when the plan is done.
- **M10.A.10** `docs/SETUP_REPORT.md` generator and a 'Setup' panel on the System page: each prerequisite, version, state and the next missions. *Acceptance:* `AppTest` on a seeded state shows done, skipped and failed items with reasons.
- **M10.A.11 (optional, experimental)** NopeCHA browser-extension mode: the extension needs no key and gives 100 free solves a day counted by IP (NopeCHA's extension page, read 2026-11-30). Download the extension from its official releases page, load it into a persistent browser profile with the flags that the installed scrapling accepts (`extra_flags`, `user_data_dir`; extensions generally need a headed or new-headless browser; verify with a test), and treat it as a solver `nopecha_extension` that succeeds when the challenge disappears on its own. Do this only after the token solver works; it must not block anything else. *Acceptance:* a browser test on a local demo page, or a documented `unavailable` with the reason.
- **M10.A.12** Maintenance: a daily check that warns when `data/` exceeds 5 GB (with the biggest folders listed), a weekly `scrapling install` (idempotent) to keep browsers matched to the library, and a weekly 'updates available' list for the main libraries shown in the UI (never applied automatically). *Acceptance:* tests for the size warning and the update list formatting.

### 17.5 Adaptive pacing (replaces hand tuning)

Section 5.1's pacing table gives the starting delay for each (exit, host class). The access layer then adjusts it by itself: after a challenge or rate-limit outcome multiply the current delay for that pair by 1.5 (maximum 4 times the starting delay); after 20 clean requests in a row reduce it by 10 percent (never below the starting value). State persists in `data/pacing_state.json`. The UI Access tab shows current delay versus starting delay per pair, so the owner can see the system learning.

### 17.6 Self-healing: what happens when an engine changes its page

1. A search hits `EngineParseError` (page loaded, no results, no no-results marker) or the weekly self-test fails an engine; after 2 such events in 24 hours the engine becomes `parser_pending` (a technical state) and the router uses the next engine.
2. The system captures that engine's pages again with the access layer (a normal and a no-results query) into `tests/fixtures/search/regress/<engine>_<date>_*.html` and appends the capture log.
3. It writes a ticket in `docs/M10_REPAIRS.md`: engine, date, the failing test name, the fixture paths, and this ready line for mission 3: 'Repair the \<engine> parser from tests/fixtures/search/regress/\<engine>\_\<date>\_normal.html following docs/05\_M10\_FULL\_ACCESS.md rules R1 to R13 and A1 to A9; make its fixture tests pass, keep the old fixtures, run engines-verify.' The UI shows the banner with this line and a copy button; one Windows notification is sent.
4. After the repair, `engines-verify --engine <name>` runs the old and the new fixtures; only if all pass does the status return to `ok`.

No code is generated or applied without a person starting the repair session; this keeps the rules about live evidence (A4) intact.

### 17.7 Automatic Maps planning

`maps-plan --auto` chooses the countries, then expands tiles per section 12.3. Country choice, in order: countries of existing Tier 1 and Tier 2 companies by count; countries with the most trade value for the product families in the `trade_flow` table (read the schema before using it); the target countries in `config/personas.yaml` if they name any (that file is read-only, rule R8). It keeps the top `maps_auto.countries` (default 8). `maps_autoplan` (nightly) enqueues at most `maps_auto.nightly_searches` (default 30) new `MAPS_SEARCH` jobs, skipping tiles searched within `maps_auto.refresh_days` (default 90), so progress is steady and within pacing. The UI shows plan progress per country.

### 17.8 Corrections and additions to earlier sections found while preparing this one

- **NopeCHA (adds to 9.3).** Its extension changelog says its API endpoints moved to `https://api.nopecha.com/v1/`, so the old `https://api.nopecha.com/token/` in `enrich/challenges.py` is probably outdated. Its Node SDK shows the token API as POST then poll about once a second (up to 180 tries) and the balance call as `GET /status` with `Authorization: Bearer <key>` returning a `credit` number. Confirm all of it in the current developer documentation before coding (task M10.4.4).
- **NopeCHA free use without a key** exists through its extension (100 requests a day, counted by IP); the Token API for code uses a key (task M10.A.2 handles the paste).
- **FlareSolverr (adds to 2.3 and 10.4).** The Windows build is a single zip whose asset name is `flaresolverr_windows_x64.zip`; an older changelog says the binary packages ship their own Chromium, so Chrome may not be needed (verify on the version you download).
- **Webshare (adds to 5.1).** The API key is never challenged with two-factor, so it is safe to automate; the free plan's API access is stated by third-party write-ups and should be confirmed on the account page.
