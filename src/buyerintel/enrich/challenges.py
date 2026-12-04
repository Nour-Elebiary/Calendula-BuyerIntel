"""Challenge/CAPTCHA escalation adapters (addendum 4.8, ADD-010).

Rung 5: FlareSolverr (headless-browser proxy for Cloudflare-style challenges).

OFF by default (config/engines.yaml escalation flags). It never receives
logged-in sessions, LinkedIn login adapters, or API traffic carrying keys
(addendum 4.8 ladder rules).

(Rung 6 / CAPTCHA solving lives in the M10 access layer:
access/solvers/ + config/access.yaml's provider chain. The legacy
NopeCHA adapter that lived here was removed in M9.8 - nothing called
it; its NopeCHA hCaptcha endpoint was discontinued Oct 2026 and the
solver chain supersedes it entirely.)
"""
from __future__ import annotations

import httpx

from buyerintel.config import load_yaml


class FlareSolverrError(Exception):
    pass


def flaresolverr_fetch(url: str, *, timeout: float = 75.0,
                       proxy_url: str | None = None) -> dict | None:
    """Solve a Cloudflare-style challenge for `url` via a local FlareSolverr.

    `proxy_url` is a CREDENTIAL-LESS proxy URL - request.get's `proxy`
    object is `{'url': scheme://host:port}` and the README (opened
    2026-12-02) says username/password are not supported for request.get;
    access/plumbing.py's flaresolverr_proxy_object refuses
    credential-bearing proxies and supplies the note for the attempt
    record.

    Returns the solution dict (cookies, userAgent, html) or None on refusal.
    Raises FlareSolverrError when the service is enabled but unreachable.
    """
    cfg = (load_yaml("engines.yaml").get("escalation") or {}).get("flaresolverr") or {}
    if not cfg.get("enabled"):
        return None
    base = (cfg.get("url") or "http://localhost:8191").rstrip("/")
    payload: dict = {"cmd": "request.get", "url": url,
                     "maxTimeout": int(timeout * 1000)}
    if proxy_url:
        payload["proxy"] = {"url": proxy_url}
    try:
        response = httpx.post(
            f"{base}/v1",
            json=payload,
            timeout=timeout + 15,
        )
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise FlareSolverrError(f"flaresolverr unreachable: {exc}") from exc
    payload = response.json()
    if payload.get("status") != "ok":
        return None
    return payload.get("solution") or {}
