# M10 Capture Log

Live evidence for every external format (05_M10 rule A4). One line per capture: the
date, the surface (which site, engine or provider document), the URL or query, the tool
and rung used, the proxy id (or `-` for direct), the outcome, the challenge seen (or
`-`), and a note (file saved, or what was confirmed). Hypotheses confirmed or corrected
against provider documents are logged here too.

| Date | Surface | URL or query | Tool | Rung | Proxy id | Outcome | Challenge | Note |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-11-30 | docs/05_M10 section 5 (config formats, read today) | `config/proxies.txt` format + the section-5 secret key names | file read (no network) | - | - | confirmed | - | No external surface parsed in this task (no HTML/challenge/solver payload). Redaction targets taken from the spec text itself: proxies.txt lines `scheme://user:pass@host:port` (+ optional space-separated tags, `#` comments); key names `twocaptcha_api_key`, `capsolver_api_key`, `capmonster_api_key`, `anticaptcha_api_key`, `nopecha_api_key`, `brave_api_key`, `google_cse_api_key`, `google_cse_id` - all seeded into `.env.example` and `config/secrets.example.yaml`. |
