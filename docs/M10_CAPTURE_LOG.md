# M10 Capture Log

Live evidence for every external format (05_M10 rule A4). One line per capture: the
date, the surface (which site, engine or provider document), the URL or query, the tool
and rung used, the proxy id (or `-` for direct), the outcome, the challenge seen (or
`-`), and a note (file saved, or what was confirmed). Hypotheses confirmed or corrected
against provider documents are logged here too.

| Date | Surface | URL or query | Tool | Rung | Proxy id | Outcome | Challenge | Note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-30 | docs/05_M10 section 5 (config formats, read today) | `config/proxies.txt` format + the section-5 secret key names | file read (no network) | - | - | confirmed | - | No external surface parsed in this task (no HTML/challenge/solver payload). Redaction targets taken from the spec text itself: proxies.txt lines `scheme://user:pass@host:port` (+ optional space-separated tags, `#` comments); key names `twocaptcha_api_key`, `capsolver_api_key`, `capmonster_api_key`, `anticaptcha_api_key`, `nopecha_api_key`, `brave_api_key`, `google_cse_api_key`, `google_cse_id` - all seeded into `.env.example` and `config/secrets.example.yaml`. |
| 2026-11-30 | docs/05_M10 sections 5 + 5.1 (read today; M10.0.3) | `config/access.yaml` values (browser flags, proxy pool defaults, captcha order, pacing table, breaker, engine_order) | file read (no network) | - | - | confirmed | - | Every value in `config/access.yaml` is copied from the 05_M10 §5 yaml block and the §5.1 additions verbatim; pydantic 2.14.3 introspected (model_config extra='forbid'). The provider BASE URLs (api.2captcha.com etc.) are the spec's starting points - each is re-verified against the provider's own documentation in its solver task (M10.4.4/M10.4.5) before any solver ships, per A4. |
| 2026-11-30 | scrapling CLI (installed 0.5.1) | `uv run scrapling --help` / `uv run scrapling install` | scrapling CLI | - | - | ok | - | `install` confirmed as the install subcommand ('Install all Scrapling's Fetchers dependencies'); ran clean, EXIT=0. |
| 2026-11-30 | patchright Chromium (local) | `p.chromium.launch(headless=True)` via `patchright.sync_api` | patchright launch | 3 | - | ok | - | Chromium 156.0.8078.4 launches headlessly from `%LOCALAPPDATA%\ms-playwright\chromium-1255` (installed earlier by `scrapling install` + playwright drivers). `StealthyFetcher.fetch` signature re-confirmed: `(url, **kwargs: StealthSession) -> Response`; `Response.get_all_text` confirmed by introspection. Smoke test `tests/test_browser_smoke.py::test_stealthy_fetcher_fetches_a_local_page` fetches a LOCAL http.server page (localhost only, A7). |
