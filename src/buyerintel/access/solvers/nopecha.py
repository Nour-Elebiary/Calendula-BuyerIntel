"""access/solvers/nopecha.py - the NopeCHA Token API adapter (05_M10
sections 9.2/9.3, task M10.4.4).

Written against NopeCHA's CURRENT developer documentation
(nopecha.com/api-reference + developers.nopecha.com, opened 2026-12-02;
what was confirmed is in docs/M10_CAPTURE_LOG.md):

- ENDPOINTS: /v1/ per kind - POST {base}/v1/token/{path} to submit
  (response 200 {"data": "<job id>"}), GET the same URL with ?id= to
  retrieve (200 {"data": "<TOKEN>"}; HTTP 409 {"error": 14, "message":
  "Incomplete job"} = poll again after ~500 ms). The repo's old adapter
  (enrich/challenges.py) posts to https://api.nopecha.com/token/ -
  OUTDATED (the API Reference is authoritative; the quickstart page
  still shows the legacy endpoint - noted in the capture log).
- AUTH: `Authorization: Bearer <key>` header (literal Bearer, not
  Base64). The key NEVER rides the URL or the body (A3).
- TYPE PATHS: recaptcha2, recaptcha3, hcaptcha, turnstile.
- Turnstile REQUIRES a proxy (the docs: 'the IP address of the Turnstile
  solver must match that of the client submitting it, otherwise the
  token will be invalidated') - the adapter refuses a turnstile job
  without proxy info.
- ERRORS: 401/15 invalid key, 403/16 out of credit, 403/12 banned IP,
  429/11 rate limited, 402/18 feature unavailable, 400/10 invalid
  request - all SolverError (the chain moves on; our OWN ledger's caps
  raise QuotaExhausted).
- Free: 100 credits/day; free credits are unavailable from high-risk
  IPs - solver traffic is direct (S1), no proxy on the httpx client.

Polling: `poll_interval` seconds between GETs, `max_polls` tries
(the spec's node SDK: poll about once a second, up to 180 tries; the
chain wires the config's limits.poll_s / limits.max_wait_s).
"""
from __future__ import annotations

import logging
import time

import httpx

from buyerintel.access.types import Challenge, Solution, SolverError

log = logging.getLogger(__name__)

# challenge kind -> the v1 URL path (NopeCHA's API Reference, 2026-12-02)
KIND_PATHS = {
    "recaptcha_v2": "recaptcha2",
    "recaptcha_v3": "recaptcha3",
    "hcaptcha": "hcaptcha",
    "cloudflare_turnstile": "turnstile",
}


class NopeChaSolver:
    """9.2's Solver protocol for NopeCHA (9.3). Traffic is direct (S1):
    a plain httpx client, no proxy."""

    name = "nopecha"

    def __init__(self, *, base_url: str = "https://api.nopecha.com",
                 key: str | None = None, poll_interval: float = 1.0,
                 max_polls: int = 180, timeout: float = 30.0):
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.poll_interval = poll_interval
        self.max_polls = max_polls
        self.timeout = timeout

    def supports(self, challenge: Challenge) -> bool:
        return challenge.kind in KIND_PATHS

    def solve(self, challenge: Challenge, ctx) -> Solution:
        started = time.monotonic()
        if not self.key:
            raise SolverError("no nopecha key configured")
        path = KIND_PATHS[challenge.kind]
        if challenge.kind == "cloudflare_turnstile" and not (
                challenge.extra or {}).get("proxy"):
            raise SolverError(
                "turnstile requires a proxy (NopeCHA's docs: the solver's "
                "exit IP must match the client's)")
        url = f"{self.base_url}/v1/token/{path}"
        payload: dict = {"sitekey": challenge.sitekey,
                         "url": challenge.page_url}
        for key in ("enterprise", "data", "proxy", "useragent"):
            if (challenge.extra or {}).get(key):
                payload[key] = challenge.extra[key]
        headers = {"Authorization": f"Bearer {self.key}"}

        try:
            response = httpx.post(url, json=payload, headers=headers,
                                  timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise SolverError(f"network error: {exc}") from exc
        if response.status_code != 200:
            raise SolverError(
                f"submit failed: HTTP {response.status_code} "
                f"{response.text[:120]}")
        job_id = (response.json() or {}).get("data")
        if not job_id:
            raise SolverError("submit returned no job id")

        token = self._poll(url, job_id, headers)
        return Solution(kind="token", value=token, provider=self.name,
                        task_id=job_id,
                        ms=int((time.monotonic() - started) * 1000))

    def _poll(self, url: str, job_id: str, headers: dict) -> str:
        """GET ?id= until the token; HTTP 409 (app code 14, 'Incomplete
        job') means poll again after ~500 ms (the docs' recommended wait
        - our interval, >= 500 ms when polling a live server)."""
        interval = max(self.poll_interval, 0.0)
        for attempt in range(1, self.max_polls + 1):
            try:
                response = httpx.get(url, params={"id": job_id},
                                     headers=headers,
                                     timeout=self.timeout)
            except httpx.HTTPError as exc:
                raise SolverError(f"network error while polling: {exc}") \
                    from exc
            if response.status_code == 409:
                # 409/14 'Incomplete job' - keep polling
                if attempt == self.max_polls:
                    break
                if interval:
                    time.sleep(interval)
                continue
            if response.status_code != 200:
                raise SolverError(
                    f"poll failed: HTTP {response.status_code} "
                    f"{response.text[:120]}")
            token = (response.json() or {}).get("data")
            if token:
                return token
            # a 200 without data - poll again
            if interval:
                time.sleep(interval)
        raise SolverError(
            f"incomplete job after {self.max_polls} polls "
            f"(HTTP 409 'Incomplete job' kept returning)")
