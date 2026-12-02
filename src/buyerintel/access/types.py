"""access/types.py - the access layer's shared types (05_M10 task M10.1.2).

- `OutcomeClass`: the eleven outcome classes of section 4.2's decision
  table; every fetch attempt ends in exactly one.
- `Attempt`: one attempt record (section 4.3, plus `bytes` from S6) -
  proxy and profile are IDS, never URLs (rule A3).
- `Challenge` / `Solution`: sections 9.1 and 9.2.
- `FingerprintProfile`: section 8.1.
- `AccessError`: what `FetchLadder.fetch` raises when every rung fails -
  A8: it SUBCLASSES the ladder's `BlockedError`, so every existing
  `except BlockedError` handler keeps working.
- `Deferred` (S3 'not now') and `QuotaExhausted` (section 6): routing
  signals, not failures - the client moves on, jobs defer.

No secrets in any repr (rule A3): Solution masks its token value;
Attempt and AccessError carry proxy/profile ids only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from buyerintel.enrich.fetch import BlockedError


class OutcomeClass(StrEnum):
    """The eleven outcome classes of section 4.2's decision table."""

    OK = "ok"
    NETWORK = "network"
    RATE_LIMITED = "rate_limited"
    GEO_BLOCK = "geo_block"
    JS_SHELL = "js_shell"
    CONSENT_WALL = "consent_wall"
    CHALLENGE_CLOUDFLARE = "challenge_cloudflare"
    CHALLENGE_CAPTCHA = "challenge_captcha"
    CHALLENGE_UNKNOWN = "challenge_unknown"
    HARD_BLOCK = "hard_block"
    NOT_FOUND = "not_found"


OutcomeLike = OutcomeClass | str


@dataclass
class Attempt:
    """One fetch attempt (section 4.3 + S6's `bytes`). Stored in
    scrape_run.attempts / search_run without secrets: proxy ids, never
    proxy URLs."""

    rung: int
    outcome: OutcomeLike
    proxy_id: int | None = None
    profile_id: int | None = None
    http_status: int | None = None
    ms: int = 0
    bytes: int = 0
    challenge: str | None = None
    solver: str | None = None
    cost_usd: float = 0.0
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "rung": self.rung,
            "proxy_id": self.proxy_id,
            "profile_id": self.profile_id,
            "outcome": (self.outcome.value
                        if isinstance(self.outcome, OutcomeClass)
                        else str(self.outcome)),
            "http_status": self.http_status,
            "ms": self.ms,
            "bytes": self.bytes,
            "challenge": self.challenge,
            "solver": self.solver,
            "cost_usd": self.cost_usd,
            "note": self.note,
        }


@dataclass
class Challenge:
    """A detected anti-bot challenge (section 9.1). Detection is cheap and
    offline; one fixture per kind backs each detector."""

    kind: str
    page_url: str
    sitekey: str | None = None
    extra: dict = field(default_factory=dict)   # e.g. a reCAPTCHA data-s value
    evidence: list[str] = field(default_factory=list)  # the markers that matched
    confidence: float = 0.0


@dataclass
class Solution:
    """A solver's answer (section 9.2): a token, recognized text, or the
    cookies a service (FlareSolverr) returned. The repr masks `value` -
    a solved token is a credential (rule A3)."""

    kind: str            # 'token' | 'text' | 'cookies'
    value: str | dict
    provider: str
    task_id: str | None = None
    ms: int = 0

    def __repr__(self) -> str:
        return (f"Solution(kind={self.kind!r}, value=***, "
                f"provider={self.provider!r}, task_id={self.task_id!r}, "
                f"ms={self.ms})")

    __str__ = __repr__


@dataclass
class FingerprintProfile:
    """A browser fingerprint (section 8.1): consistent headers, TLS
    impersonation target, locale, timezone and viewport for one country.
    `impersonate` is a curl_cffi BrowserType name."""

    id: int | None = None
    country: str | None = None
    locale: str = "en-US"
    languages: list[str] = field(default_factory=lambda: ["en-US", "en"])
    timezone_id: str = "UTC"
    viewport: tuple[int, int] = (1920, 1080)
    platform: str = "windows"    # windows | macos | linux
    impersonate: str = "chrome131"
    user_agent: str = ""
    headers: dict = field(default_factory=dict)
    webgl: bool = True
    canvas_noise: bool = True
    webrtc_block: bool = True
    device_scale_factor: float = 1.0
    color_scheme: str = "light"


class AccessError(BlockedError):
    """Every rung failed (section 10.1). Subclasses the ladder's
    BlockedError, so existing `except BlockedError` handlers keep working
    (A8). `outcome_class` is the final outcome class; `attempts` is the
    full attempt list (ids only - no proxy URLs, rule A3)."""

    def __init__(self, outcome_class: OutcomeLike, attempts: list[Attempt],
                 *, message: str = ""):
        self.outcome_class = (outcome_class.value
                              if isinstance(outcome_class, OutcomeClass)
                              else str(outcome_class))
        self.attempts = list(attempts)
        self.rung = attempts[-1].rung if attempts else None
        text = message or f"all rungs failed ({self.outcome_class})"
        super().__init__(self.rung if self.rung is not None else 0, text)


class Deferred(Exception):
    """'Not now' (S3): the quota, the host cooldown or the breaker says
    retry at `until`. A job converts it with
    `pipeline/jobs/_defer.py::deferred_outcome(exc)`."""

    def __init__(self, until, reason: str):
        self.until = until
        self.reason = reason
        super().__init__(f"deferred until {until}: {reason}")


class QuotaExhausted(Exception):
    """A quota limit would be exceeded (section 6). Not a failure: the
    access client moves to the next provider in captcha.order, and when
    none is left the caller defers the job (S3). A cap of 0 = unlimited
    is never raised."""

    def __init__(self, scope: str, used: int, cap: int, resets_at):
        self.scope = scope
        self.used = used
        self.cap = cap
        self.resets_at = resets_at
        super().__init__(
            f"quota exhausted for {scope}: {used}/{used if cap == 0 else cap} "
            f"used, resets at {resets_at}")


class SolverError(Exception):
    """A solver failed (section 9.2): the chain moves to the NEXT solver.
    Not a quota signal - the provider's own out-of-credit (NopeCHA's
    403/16) is an ordinary SolverError; OUR ledger's caps raise
    QuotaExhausted."""


@dataclass
class Unsolved:
    """The chain's 'nothing solved it' answer (section 9.2): the client
    defers (S3) or escalates per the decision table. retry_at = the
    earliest quota reset among the quota skips (None when no quota
    signal)."""

    reason: str
    retry_at: datetime | None = None
    details: dict = field(default_factory=dict)
