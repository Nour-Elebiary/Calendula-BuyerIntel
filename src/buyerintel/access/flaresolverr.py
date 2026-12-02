"""access/flaresolverr.py - rung 5, the FlareSolverr adapter (05_M10
section 10.4, task M10.5.4; fixes bug B9).

The formats are the FlareSolverr README's (opened today 2026-12-02):

- health: `GET <url>/` answers JSON whose `msg` says it is ready (a
  community report per the spec's own words; the adapter accepts
  `msg` containing "ready" OR `status == "ok"`, so a version whose
  wording differs still passes). The READY result is cached for 60
  seconds; a DOWN result is NOT cached (a transient outage must
  recover on the next call - one tiny localhost GET per escalation
  while down). Down -> the rung reports reason `flaresolverr_down`
  (a technical skip; never an exception that aborts the ladder).
- request: `POST <url>/v1`, `{"cmd": "request.get", "url": ...,
  "maxTimeout": <ms>, "session": <id>, "session_ttl_minutes": <n>,
  "proxy": {"url": ...}, "cookies": [...]}`. request.get's proxy
  does NOT support username/password AND is IGNORED when `session`
  is set (README verbatim) - so with sessions the proxy (WITH its
  credentials; sessions.create supports them) rides on the create,
  and request.get carries none. plumbing's flaresolverr_proxy_object
  / flaresolverr_session_proxy_object assemble both forms.
- response: on `status == "ok"` the page is `solution["response"]`
  (NOT `solution["html"]`, which was bug B9 - the legacy
  enrich/fetch.py path read `html` and got nothing), the cookies are
  `solution["cookies"]`, the user agent `solution["userAgent"]`.
- sessions: with `use_sessions`, one FlareSolverr session per
  (host, profile, proxy) - the proxy is in the key because a
  session pins its exit IP (the spec's own clearance rule);
  `session_ttl_minutes` on every session request lets the service
  rotate expired ones; `destroy_for_profile` shuts them down on a
  profile's retirement (8.3).
- concurrency: FlareSolverr starts a browser per request when no
  session is used (the README's memory warning) - calls are limited
  to 1 at a time by default (a bounded semaphore).
- rule A2: only the public-site session cookies of 8.4 ride along;
  no account cookies, no logins.

The rung follows the M10.5.3 rung-4 conventions: `fn(url, ctx) ->
RungResponse`; a failure raises BlockedError (the M10.5.1 loop
records the attempt and escalates); the adapter is injectable for
the tests; no secrets in any log (A3 - the proxy objects travel
inside the request payloads only).
"""
from __future__ import annotations

import logging
import threading
import time
import uuid

import httpx

from buyerintel.access.plumbing import (
    flaresolverr_proxy_object,
    flaresolverr_session_proxy_object,
)
from buyerintel.enrich.fetch import BlockedError

log = logging.getLogger(__name__)

HEALTH_TTL_S = 60.0


class FlareSolverrError(Exception):
    """The service is down, or answered a non-ok status."""


class FlareSolverrAdapter:
    """One adapter per process (the health cache and the session map
    live on it); build with `get_adapter()` or directly in the tests."""

    def __init__(self, *, url: str = "http://localhost:8191",
                 max_timeout_ms: int = 60000, use_sessions: bool = True,
                 session_ttl_min: int = 10, concurrency: int = 1,
                 health_ttl_s: float = HEALTH_TTL_S,
                 session_prefix: str = "calendula") -> None:
        self.url = url.rstrip("/")
        self.max_timeout_ms = int(max_timeout_ms)
        self.use_sessions = bool(use_sessions)
        self.session_ttl_min = int(session_ttl_min)
        self.health_ttl_s = float(health_ttl_s)
        self.session_prefix = session_prefix
        self._sem = threading.BoundedSemaphore(max(1, int(concurrency)))
        self._health_cache: tuple[float, dict] | None = None
        # (host, profile_key, proxy_key) -> FlareSolverr session id
        self._sessions: dict[tuple, str] = {}

    # ------------------------------------------------------------ health

    def _get(self, url: str, *, timeout: float):
        return httpx.get(url, timeout=timeout)

    def _post(self, url: str, *, json: dict, timeout: float):
        return httpx.post(url, json=json, timeout=timeout)

    def health(self, *, force: bool = False) -> dict:
        """GET <url>/ - the readiness dict (version, userAgent) when
        the service says ready; FlareSolverrError('flaresolverr_down')
        otherwise. The READY answer is cached for health_ttl_s."""
        now = time.monotonic()
        if not force and self._health_cache is not None:
            cached_at, data = self._health_cache
            if now - cached_at <= self.health_ttl_s:
                return data
        try:
            resp = self._get(f"{self.url}/", timeout=10.0)
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("flaresolverr health failed: %s", exc)
            raise FlareSolverrError(
                f"flaresolverr_down: {self.url} unreachable "
                f"({type(exc).__name__})") from exc
        msg = str(data.get("msg") or data.get("message") or "")
        # the spec's check is the msg; `status: ok` is the other signal
        # the service sends - either means ready (see the module doc)
        ready = ("ready" in msg.lower()
                 or str(data.get("status") or "").lower() == "ok")
        if not isinstance(data, dict) or not ready:
            raise FlareSolverrError(
                f"flaresolverr_down: {self.url} not ready "
                f"(msg={msg[:60]!r})")
        self._health_cache = (now, data)
        return data

    # ---------------------------------------------------------- requests

    def request_get(self, url: str, *, session: str | None = None,
                    session_ttl_min: int | None = None,
                    proxy: dict | None = None, cookies: list | None = None,
                    max_timeout_ms: int | None = None) -> dict:
        """POST /v1 cmd=request.get -> the solution dict (response,
        cookies, userAgent). Raises FlareSolverrError on a non-ok
        status (the service's `message` travels with it)."""
        payload: dict = {"cmd": "request.get", "url": url,
                         "maxTimeout": int(max_timeout_ms
                                           or self.max_timeout_ms)}
        if session:
            payload["session"] = session
            if session_ttl_min is None:
                session_ttl_min = self.session_ttl_min
            payload["session_ttl_minutes"] = int(session_ttl_min)
        if proxy:
            payload["proxy"] = proxy
        if cookies:
            payload["cookies"] = [{"name": c.get("name"),
                                   "value": c.get("value", "")}
                                  for c in cookies if c.get("name")]
        # a browser per request without a session (the README's memory
        # warning) - the semaphore is the concurrency limit
        with self._sem:
            resp = self._post(f"{self.url}/v1", json=payload,
                              timeout=payload["maxTimeout"] / 1000 + 15)
        try:
            data = resp.json()
        except ValueError as exc:
            raise FlareSolverrError(
                "flaresolverr_down: /v1 answered no JSON") from exc
        if data.get("status") != "ok":
            message = str(data.get("message") or data.get("msg")
                          or "unknown error")
            raise FlareSolverrError(
                f"flaresolverr request failed: {message[:150]}")
        return data.get("solution") or {}

    # ---------------------------------------------------------- sessions

    def create_session(self, session: str | None = None, *,
                       proxy: dict | None = None) -> str:
        """POST /v1 cmd=sessions.create (the README: the session id is
        echoed; a proxy object rides HERE, credentials included)."""
        payload: dict = {"cmd": "sessions.create"}
        if session:
            payload["session"] = session
        if proxy:
            payload["proxy"] = proxy
        with self._sem:
            resp = self._post(f"{self.url}/v1", json=payload,
                              timeout=90.0)
        try:
            data = resp.json()
        except ValueError as exc:
            raise FlareSolverrError(
                "flaresolverr_down: /v1 answered no JSON") from exc
        if data.get("status") != "ok":
            raise FlareSolverrError(
                "flaresolverr session create failed: "
                f"{str(data.get('message') or 'unknown')[:150]}")
        return (data.get("session") or session
                or (data.get("sessions") or [None])[0] or "")

    def destroy_session(self, session: str) -> bool:
        """POST /v1 cmd=sessions.destroy; False when the service says
        no (a gone session is fine - it is being freed anyway)."""
        try:
            with self._sem:
                resp = self._post(f"{self.url}/v1",
                                  json={"cmd": "sessions.destroy",
                                        "session": session},
                                  timeout=30.0)
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.info("flaresolverr destroy of %s failed: %s", session,
                     exc)
            return False
        return data.get("status") == "ok"

    def session_for(self, host: str, *, profile_key,
                    proxy_key=None, proxy_object=None) -> str:
        """One FlareSolverr session per (host, profile, proxy) - the
        proxy is in the key: a session pins its exit IP (10.4's
        clearance rule), so a different exit needs its own session.
        The proxy object (credentials included) rides on the create:
        request.get IGNORES its proxy when a session is set."""
        key = (host, profile_key, proxy_key)
        sid = self._sessions.get(key)
        if sid is None:
            sid = (f"{self.session_prefix}-"
                   f"{uuid.uuid4().hex[:12]}")
            sid = self.create_session(sid, proxy=proxy_object)
            self._sessions[key] = sid
            log.info("flaresolverr session created host=%s profile=%s",
                     host, profile_key)
        return sid

    def destroy_for_profile(self, profile_key) -> int:
        """8.3: the profile's FlareSolverr sessions are destroyed when
        the profile retires. Never raises (a down service must not
        break a retire); returns the number destroyed."""
        destroyed = 0
        for key in [k for k in self._sessions if k[1] == profile_key]:
            if self.destroy_session(self._sessions.pop(key)):
                destroyed += 1
        return destroyed


# --------------------------------------------------------- the shared one

_adapter: FlareSolverrAdapter | None = None


def get_adapter() -> FlareSolverrAdapter:
    """The process adapter, built from access.yaml's flaresolverr
    block (url, session_ttl_min, max_timeout_s, use_sessions)."""
    global _adapter
    if _adapter is None:
        from buyerintel.access.config import load_access_config

        cfg = load_access_config().flaresolverr
        _adapter = FlareSolverrAdapter(
            url=cfg.url, max_timeout_ms=int(cfg.max_timeout_s * 1000),
            use_sessions=cfg.use_sessions,
            session_ttl_min=cfg.session_ttl_min)
    return _adapter


def destroy_profile_sessions(profile_key, *, adapter=None) -> int:
    """The retire hook (8.3): destroy the profile's FlareSolverr
    sessions - a down service is swallowed (a retire must never
    fail)."""
    try:
        return (adapter or get_adapter()).destroy_for_profile(profile_key)
    except Exception as exc:   # noqa: BLE001 - never break a retire
        log.info("flaresolverr sessions not destroyed for profile %s: %s",
                 profile_key, exc)
        return 0


# ------------------------------------------------------------------ rung 5

def rung5(url: str, ctx, *, adapter: FlareSolverrAdapter | None = None):
    """10.3 rung 5: fn(url, ctx) -> RungResponse - FlareSolverr
    (10.4, fixes bug B9)."""
    if adapter is None:
        adapter = get_adapter()
    # health first (cached 60 s): down = a technical skip, recorded
    # with its reason and escalated - never a ladder abort
    try:
        adapter.health()
    except FlareSolverrError as exc:
        raise BlockedError(5, f"unavailable: flaresolverr_down "
                              f"({exc})") from exc

    notes: list[str] = []
    proxy_create = flaresolverr_session_proxy_object(ctx.proxy_url)
    proxy_request: dict | None = None
    if not adapter.use_sessions:
        # no session -> request.get's proxy object, credential-less
        # only (the README; plumbing's helper refuses credentials and
        # supplies the 7.5 note)
        proxy_request, note = flaresolverr_proxy_object(
            ctx.proxy_url) if ctx.proxy_url else (None, "")
        if note:
            notes.append(note)

    session: str | None = None
    if adapter.use_sessions:
        host = urlsplit_hostname(url)
        session = adapter.session_for(
            host, profile_key=(ctx.profile or {}).get("id"),
            proxy_key=ctx.proxy_url,        # the proxy rode on the create
            proxy_object=proxy_create)
    solution = adapter.request_get(
        url, session=session, proxy=proxy_request, cookies=ctx.cookies)
    from buyerintel.access.client import RungResponse

    return RungResponse(
        html=solution.get("response") or "",   # B9: NOT solution.html
        status=solution.get("status"),
        headers=dict(solution.get("headers") or {}),
        final_url=solution.get("url"),
        cookies=list(solution.get("cookies") or []),
        user_agent=solution.get("userAgent"),
        notes=notes)


def urlsplit_hostname(url: str) -> str:
    from urllib.parse import urlsplit

    return urlsplit(url).hostname or url
