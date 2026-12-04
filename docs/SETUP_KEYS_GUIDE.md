# The four dashboards: what each page is for, what to do, and what happens if you skip it

Why these pages exist at all: the setup-keys flow (M10.A.2) opens each provider's
sign-up page BEFORE prompting for the key (the spec's order), so every page you saw in
Brave is one of the four free-tier services the access layer can use. Each one fuels a
different part of the pipeline:

| Service | What it fuels | The key it produces |
| --- | --- | --- |
| Webshare | the proxy pool (every fetch that needs a different IP: rungs 2–5, blocked hosts, geo rotation) | `webshare_api_key` |
| Brave Search API | a search engine (door B, domain find) with its own independent index | `brave_api_key` |
| Programmable Search Engine by Google | the OFFICIAL Google search quota (100 queries/day) — the only legitimate Google results path | `google_cse_api_key` + `google_cse_id` |
| NopeCHA | a CAPTCHA solver (rung 6 — only reached after 5 rungs fail) | `nopecha_api_key` |

**None of them is required to run.** The system degrades explicitly: a missing key is
`skipped: no <name>_key` in the job result, the router skips the engine, and the solver
chain falls to the next provider. The pipeline runs fully on DuckDuckGo + the proxies +
rules/parsers without any of the four.

---

## 1. Webshare — sign-in required, then two clicks

- **URL:** `proxy.webshare.com` (the dashboard you saw).
- **Why sign-in:** the free proxies belong to an account.
- **What to do:**
  1. Sign in (Google or email — the free plan needs no card).
  2. Left sidebar → **API** (or `proxy.webshare.com/dashboard/api`) → copy the API key.
  3. Run `uv run buyerintel setup-keys` (or paste it into `config/secrets.yaml` as
     `webshare_api_key`).
  4. Then run `uv run buyerintel proxy-sync-webshare` (the daily job does this
     automatically) — it imports the proxies into the pool.
- **Free tier (published terms):** 10 datacenter proxies + 1 GB/month bandwidth, no
  card.
- **If skipped:** the proxy pool falls back to `config/proxies.txt` (manual entries).
  Blocked hosts have no second IP to rotate to → more `hard_block` outcomes on
  protected sites.

## 2. Brave Search API — changed in Feb 2026: a card is now required

- **URL:** `api-dashboard.search.brave.com`.
- **What changed (verified on the pricing pages, 2026-12-04):** there is no "Free" plan
  any more. What exists is **$5 of free credit every month** on the prepaid **Search**
  plan ($5 per 1,000 requests → the credit covers ~1,000 queries/month). **Activating
  the plan requires a credit card**, even if you never spend. The "2,000 free queries"
  number you may remember is the old (pre-Feb 2026) plan; only legacy subscribers keep
  it.
- **What to do (if you accept a card on file):**
  1. Create the account, then **Plans → activate the Search plan** (card required).
  2. Set the usage limit to $5 in the dashboard so it can never bill beyond the free
     credit.
  3. **API Keys** page → create → copy → `brave_api_key`.
  4. The attribution term: the free credit is tied to crediting the Brave Search API in
     the project's website/about pages (their launch blog; their pricing page is silent
     on it — if unsure, add the credit line).
- **If skipped (recommended under the free-tier-only constraint):** leave
  `brave_api_key` unset. `config/engines.yaml` already has `brave: enabled: false`
  (unverified), the router skips it, and the pipeline uses DuckDuckGo + Google CSE.
  **The engine stays off until M10.7.2 lands its parser anyway** — the key buys nothing
  today.
- **Note for M10.7.2:** the Brave quota in the config (if seeded as 2,000/mo) is OUT OF
  DATE — the vendor's Feb 2026 restructure made it ~1,000/mo of credit. The adapter
  task must fix the seed number (A4: the live service wins).

## 3. Programmable Search Engine by Google — signed in, but the home page is a blank form

- **URL:** `programmablesearchengine.google.com` (you were signed in but landed on the
  home page — it's a blank "create a search engine" form; here is the click path).
- **What to do:**
  1. On the control panel: **Add** a new search engine → in "Sites to search" choose
     **"Search the entire Web"** (this is the important toggle — the default searches
     only sites you list) → create.
  2. On the engine's page: **Copy the Search engine ID** (`cx`, a long string) → that is
     `google_cse_id`.
  3. The API key is NOT on this site — it lives in Google Cloud Console:
     `console.cloud.google.com` → create/select a project → **APIs & Services →
     Library → enable "Custom Search API"** → **Credentials → Create credentials → API
     key** → that is `google_cse_api_key`.
  4. Both go to `config/secrets.yaml` (or `uv run buyerintel setup-keys`).
- **Free tier:** 100 queries/day (the config budgets 90/day — deliberately under the
  vendor's cap).
- **If skipped:** Google results come only through the browser-rung page path (rung 5+,
  slow, heavy jitter) — the official free quota is the cheap and reliable Google path,
  so this one is the most valuable of the four for door B and domain find.

## 4. NopeCHA — NOT dead; degraded, and it dropped hCaptcha

- **What you saw:** the dashboard link down. Verified 2026-12-04:
  - The service is **alive** (status `nopecha.com` + `status.nopecha.com`: Degraded,
    19/20 services operational) but has recurring outages — "Dashboard & API
    Unavailable" (critical, Sept 21, resolved) and others. You hit it during (or
    shortly after) one of those windows. **Retry later or use the direct dashboard
    URL: `dash.nopecha.com`.**
  - **Where the key actually is:** `nopecha.com/manage` ("API key → Copy API key").
    The free tier is **up to 100 recognitions every 24 hours** — exactly what
    `config/access.yaml` budgets (`quota_per_day: 100`).
  - **hCaptcha is GONE:** NopeCHA **discontinued its hCaptcha API endpoint on
    Oct 2, 2026** (it answers HTTP 410, code 19) and is removing hCaptcha from the
    extension. Our `solve_captcha` historically defaulted to `captcha_type='hcaptcha'`
    — that default is now a dead endpoint. The solver chain covers this (a solver's
    failure falls through to the next provider), but:
    - **Action for M10.6/M10.9:** the captcha-test and the challenge fixtures must use
      reCAPTCHA/Turnstile targets for NopeCHA, and any captured hCaptcha challenge
      should route to capsolver/2captcha/capmonster/anticaptcha (all four list hCaptcha
      task types — to be confirmed from each vendor's docs when a key is added, A4) or
      LLM vision.
    - Log: this vendor fact is recorded in the capture log today.
- **If skipped:** rung 6 falls to `llm_vision` then the paid providers (only with
  keys). Rung 6 is only reached after 5 rungs fail, so the day-to-day impact is small.

---

## The minimum viable key set (free-tier-only)

| Priority | Key | Why |
| --- | --- | --- |
| 1 | `webshare_api_key` | the proxy pool — the biggest reliability win for blocked hosts (10 free proxies, no card) |
| 2 | `google_cse_api_key` + `google_cse_id` | the official Google quota (100/day) — the cheapest reliable door-B engine |
| 3 | `brave_api_key` | needs a card now; ~1,000 queries/mo — optional |
| 4 | `nopecha_api_key` | free 100/day, but rung 6 only; hCaptcha dropped |

Everything else in the system (DuckDuckGo, OSM/Nominatim maps, the LLM providers with
existing keys, rules/parsers) needs no new account.

## SearXNG (the owner's adoption, 2026-12-04 - the search rung)

One self-hosted instance aggregates ~261 search engines behind one JSON API. Free, no key; the rung is
enabled in engines.yaml (`http://127.0.0.1:8888`). Setup (Docker Desktop):

1. `settings.yml` next to where you run the container:

```yaml
use_default_settings: true
server:
  secret_key: "<paste the output of: openssl rand -hex 32>"
  limiter: false          # private instance; nothing external talks to it
  image_proxy: false
search:
  formats: [html, json]   # json is what turns the API on (default html only -> 403)
```

2. `docker run --name searxng -d -p 127.0.0.1:8888:8080 -v "${PWD}\settings.yml:/etc/searxng/settings.yml:ro" searxng/searxng`
   (the `-p 127.0.0.1:...` bind matters: an open instance is an open proxy to search engines).
3. Verify: `curl "http://127.0.0.1:8888/search?q=test&format=json"` -> a JSON body with `results`.

Caveats (recorded): upstream engines can CAPTCHA the instance's IP - the instance's own suspension
management handles it (`unresponsive_engines` in the response tells which engine failed and why);
never run it as a public instance; never enable the limiter without a Valkey DB + reverse proxy.

## camoufox (the owner's adoption, 2026-12-04 - the rung-3 browser option)

The patched Firefox build - the only stealth browser that passes headless detection. The rung-3 backend
switch is `config/enrich.yaml` ladder `rung3_backend: scrapling | camoufox` (default scrapling/patchright
Chromium). One-time runtime step (the browser binary, ~200MB):

```text
uv sync --extra stealth --extra stealth-camoufox
uv run python -m camoufox fetch
```

Then flip `rung3_backend: camoufox`. A run without the binary is a technical skip the ladder records
("unavailable: camoufox not installed") - the client escalates to rung 4/5 as always.

## hcaptcha-challenger (the owner's adoption, 2026-12-04 - the hCaptcha rung)

Fills the hole NopeCHA left (its hCaptcha endpoint was discontinued Oct 2026, HTTP 410). The rung needs:

```text
uv sync --extra stealth --extra stealth-hcaptcha
uv run playwright install chromium     # the browser binary, one time
```

And the owner's Gemini key in `config/secrets.yaml`: `gemini_api_key: <key>`. The agent runs on YOUR key
(the vendor's free tier's per-model RPM/TPM/RPD applies - that is the rung's vendor-side quota). Without the
key or the package the rung is an honest SolverError - the chain moves to the next provider.

## Translation - argos (the owner's adoption, 2026-12-04)

The translated query variants are ON: `config/translation.yaml` `engine: argos` (the local lib, fully
offline after the packs download on first use). Nothing to configure - but the first run of a search plan
per language downloads the pack (a few hundred MB across languages). Two knobs:

- Want a server instead? `docker run --name libretranslate -d -p 127.0.0.1:5000:5000 libretranslate/libretranslate`,
  then `engine: libretranslate` + `libretranslate_url: http://127.0.0.1:5000`.
- The LLM engine exists too (the router; `engine: llm`) - best quality, not free.

The contract (unchanged, M9.5.2): translation never blocks a search - a missing pack/failure = the English
query; English variants are always kept alongside.

# ONE ICON (2026-12-05): everything starts from a single shortcut

`scripts\start_all.ps1` is the idempotent launcher: it checks the
prerequisites (uv, .venv, secrets incl. gemini_api_key, the chromium +
camoufox binaries, the SearXNG container, Tor on 9050) and STARTS
nothing until they are all present - every MISSING line names the one
command that fixes it (all one-time). When the checks pass it starts
the scheduler + the worker HIDDEN (logs under data\logs; the worker's
watchdog starts FlareSolverr itself), skips anything already running,
then starts the Streamlit UI in a window and opens the browser on it.

Setup (once):
  powershell -ExecutionPolicy Bypass -File scripts\make_shortcut.ps1
  -> a "Calendula BuyerIntel" shortcut appears on the Desktop.

Check without starting anything:
  powershell -ExecutionPolicy Bypass -File scripts\start_all.ps1 -CheckOnly

Verified live 2026-12-05 (the -CheckOnly run on the owner's machine):
parse-clean, starts nothing, and honestly named the then-missing
gemini_api_key, the SearXNG container, the camoufox binary and the
Tor note.

## pdfplumber (the owner's adoption, 2026-12-04 - the PDF-list harvester)

Exhibitor catalogs and member directories ship as PDFs. The harvester:

```text
uv sync --extra pdf-lists   # pdfplumber, MIT, local (no key, no network beyond the PDF itself)
```

Then: `uv run buyerintel sources-harvest-pdf <pdf-url> --column 0` - the company names go into the
Company table (match-or-create, re-runs dedupe). No key, nothing to configure. Per-PDF column recipes
arrive with the per-source recipe work.

## Why the setup pages opened twice (the owner's report, 2026-12-04)

**The symptom:** running `buyerintel setup-keys` ended up with ~8
browser tabs instead of 4 - the four signup pages (NopeCHA, Webshare,
Brave, Programmable Search Engine) appearing twice.

**The cause (two stacked effects):**

1. The wizard DISCARDED keys pasted before an Enter-skip: Google needs
   two entries (the API key + the search-engine ID); paste the first,
   press Enter on the second, and the first was thrown away - the
   provider never completed, so EVERY re-run re-opened the same signup
   pages.
2. Brave's "continue where you left off" session restore then
   resurrected the previous run's 4 tabs on top of the new 4 - the
   visible ~8.

**The fix:** partial progress now persists - the keys entered in a
session are written even when the run is skipped, and already-set keys
are never re-prompted (and never re-opened). A re-run converges: each
run completes a bit more, and the signup pages stop coming back. The
skip row names exactly what is still missing. One verified fact from
the reproduction: a single `webbrowser.open` call on this machine
opens exactly one tab - the doubling was the flow, not the primitive.
