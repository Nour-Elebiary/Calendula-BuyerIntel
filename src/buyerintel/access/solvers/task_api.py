"""access/solvers/task_api.py - ONE generic client for the paid
task-API providers (05_M10 section 9.3, task M10.4.5): the services
that use the JSON createTask / getTaskResult protocol (2Captcha,
CapSolver, CapMonster Cloud, Anti-Captcha).

Written against Anti-Captcha's CURRENT developer documentation
(anti-captcha.com/apidoc, opened 2026-12-02; in
docs/M10_CAPTURE_LOG.md):

- POST {base_url}/createTask {"clientKey": KEY, "task": {"type": ...,
  "websiteURL": ..., "websiteKey": ...}} -> {"errorId": 0, "taskId": N};
  errorId > 0 -> errorCode / errorDescription.
- POST {base_url}/getTaskResult {"clientKey": KEY, "taskId": N} ->
  {"errorId", "status": "processing"|"ready", "solution": {...}};
  poll every `poll_s` seconds up to `max_wait_s` (the deadline from
  config limits.max_wait_s).
- The token from solution.gRecaptchaResponse, solution.token or
  solution.text - whichever the response contains (the spec's union;
  gRecaptchaResponse confirmed on the RecaptchaV2TaskProxyless page,
  text on the ImageToTextTask/getTaskResult example).
- `task_types` (challenge kind -> the provider's task type) is CONFIG
  DATA from each provider's documentation - the spec: 'names differ
  slightly between providers, so take them from each provider's
  documentation'. Anti-Captcha's are confirmed (2026-12-02):
  RecaptchaV2TaskProxyless, RecaptchaV3TaskProxyless,
  TurnstileTaskProxyless, ImageToTextTask; the other providers' maps
  stay EMPTY until their documentation is opened (A4: no names from
  memory) - an empty map supports NOTHING, so the provider is inert.

Disabled without a key (the chain's no_key skip, plus a defensive
SolverError here). Tested ONLY against a local fake HTTP server;
nothing in the app depends on the paid providers (9.3).
"""
from __future__ import annotations

import logging
import time

import httpx

from buyerintel.access.types import Challenge, Solution, SolverError

log = logging.getLogger(__name__)


class TaskApiSolver:
    """9.2's Solver protocol for one createTask/getTaskResult service.
    Traffic is direct (S1): a plain httpx client, no proxy."""

    name = "task_api"

    def __init__(self, name: str = "task_api", *, base_url: str = "",
                 key: str | None = None, task_types: dict | None = None,
                 poll_interval: float = 4.0, max_wait_s: float = 180.0,
                 timeout: float = 30.0):
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.key = key
        self.task_types = task_types or {}
        self.poll_interval = poll_interval
        self.max_wait_s = max_wait_s
        self.timeout = timeout

    def supports(self, challenge: Challenge) -> bool:
        """Only kinds with a DOCUMENTED task-type name in this
        provider's map; an empty map supports nothing (inert)."""
        return challenge.kind in self.task_types

    def solve(self, challenge: Challenge, ctx) -> Solution:
        started = time.monotonic()
        if not self.key:
            raise SolverError(f"no key configured for {self.name}")
        task_type = self.task_types[challenge.kind]
        task: dict = {"type": task_type,
                      "websiteURL": challenge.page_url,
                      "websiteKey": challenge.sitekey}
        if task_type == "ImageToTextTask":
            body = (challenge.extra or {}).get("image_b64")
            if not body:
                raise SolverError(
                    "ImageToTextTask needs the image bytes "
                    "(challenge.extra['image_b64'], base64)")
            task["body"] = body
        payload = {"clientKey": self.key, "task": task}

        try:
            response = httpx.post(f"{self.base_url}/createTask",
                                  json=payload, timeout=self.timeout)
        except httpx.HTTPError as exc:
            raise SolverError(f"network error: {exc}") from exc
        data = response.json() if response.status_code == 200 else {}
        if data.get("errorId"):
            raise SolverError(
                f"createTask error {data.get('errorId')} "
                f"{data.get('errorCode')}: {data.get('errorDescription')}")
        task_id = data.get("taskId")
        if task_id is None:
            raise SolverError(
                f"createTask returned no taskId (HTTP "
                f"{response.status_code} {response.text[:120]})")

        solution = self._poll(task_id)
        value = (solution.get("gRecaptchaResponse") or solution.get("token")
                 or solution.get("text"))
        if not value:
            raise SolverError(
                f"no token in the solution object (keys: "
                f"{sorted(solution)})")
        # an image-to-text answer is TEXT, not a form token (9.2's
        # Solution kinds: 'token' | 'text' | 'cookies')
        kind = "text" if challenge.kind == "generic_image_captcha" \
            else "token"
        return Solution(kind=kind, value=value, provider=self.name,
                        task_id=str(task_id),
                        ms=int((time.monotonic() - started) * 1000))

    def _poll(self, task_id) -> dict:
        """getTaskResult every poll_s seconds up to max_wait_s; status
        'processing' keeps polling, 'ready' returns the solution
        object."""
        deadline = time.monotonic() + self.max_wait_s
        while True:
            try:
                response = httpx.post(
                    f"{self.base_url}/getTaskResult",
                    json={"clientKey": self.key, "taskId": task_id},
                    timeout=self.timeout)
            except httpx.HTTPError as exc:
                raise SolverError(
                    f"network error while polling: {exc}") from exc
            data = response.json() if response.status_code == 200 else {}
            if data.get("errorId"):
                raise SolverError(
                    f"getTaskResult error {data.get('errorId')} "
                    f"{data.get('errorCode')}: "
                    f"{data.get('errorDescription')}")
            status = data.get("status")
            if status == "ready":
                return data.get("solution") or {}
            # 'processing' (or anything else): keep polling
            if time.monotonic() >= deadline:
                raise SolverError(
                    f"timeout: task {task_id} still "
                    f"{status or 'unanswered'} after max_wait_s="
                    f"{self.max_wait_s}")
            if self.poll_interval > 0:
                time.sleep(min(self.poll_interval,
                               max(0.0, deadline - time.monotonic())))
