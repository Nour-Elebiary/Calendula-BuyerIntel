"""access/config.py - load and validate `config/access.yaml` (05_M10
section 5, task M10.0.3).

Pydantic models with ``extra="forbid"`` everywhere: an unknown key - at
the top level or in any nested block - is a ValidationError, never a
silently ignored typo. The values shipped in ``config/access.yaml`` are
the ones written in 05_M10 sections 5 and 5.1; the provider base URLs
there are the spec's starting points and are re-verified against each
provider's documentation in the solver tasks (M10.4.4, M10.4.5, rule
A4), not here.

Authority split (05_M10 section 5, keys must not be renamed): the rung
on/off switches live in ``config/enrich.yaml`` under ``ladder:``; the
service flags live in ``config/engines.yaml`` under ``escalation:``;
everything new lives here.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from buyerintel.config import CONFIG_DIR

_FORBID = ConfigDict(extra="forbid")

PerHostPolicy = Literal["pool", "direct", "direct_then_pool"]


class _Strict(BaseModel):
    model_config = _FORBID


class BrowserConfig(_Strict):
    headless: bool | Literal["auto"] = True
    solve_cloudflare: bool = True
    real_chrome: bool = False
    hide_canvas: bool = True
    block_webrtc: bool = True
    allow_webgl: bool = True
    google_search_referer: bool = True
    disable_resources: bool = False
    max_concurrent: int = 2


class ProfilesConfig(_Strict):
    pool_size: int = 12
    rotate_after_requests: int = 40
    rotate_after_block: bool = True
    persist_dir: str = "data/profiles"


class PublicSourcesConfig(_Strict):
    enabled: bool = True
    urls: list[str] = Field(default_factory=list)
    max_pool: int = 200


class HealthConfig(_Strict):
    check_url: str = "https://www.google.com/generate_204"
    interval_s: int = 300
    timeout_s: int = 15
    tls_check: bool = True


class StickyConfig(_Strict):
    requests: int = 25
    minutes: int = 10


class CooldownConfig(_Strict):
    rate_limited: int = 600
    hard_block: int = 1800


class BudgetConfig(_Strict):
    mb_per_month: int = 0            # 0 = unlimited (05_M10 section 5)


class ProxiesConfig(_Strict):
    files: list[str] = Field(default_factory=lambda: ["config/proxies.txt"])
    gateways: list[dict] = Field(default_factory=list)
    public_sources: PublicSourcesConfig = Field(default_factory=PublicSourcesConfig)
    health: HealthConfig = Field(default_factory=HealthConfig)
    sticky: StickyConfig = Field(default_factory=StickyConfig)
    cooldown_s: CooldownConfig = Field(default_factory=CooldownConfig)
    per_host: dict[str, PerHostPolicy] = Field(default_factory=dict)
    per_country: dict[str, list] = Field(default_factory=dict)
    budgets: dict[str, BudgetConfig] = Field(default_factory=dict)


class SessionsConfig(_Strict):
    persist: bool = True
    dir: str = "data/sessions"


class ProviderConfig(_Strict):
    kind: Literal["task_api", "nopecha_token", "llm_vision", "local_ocr",
                  "hcaptcha_challenger"]
    base_url: str | None = None
    key_secret: str | None = None
    quota_per_day: int | None = None       # nopecha's free 100/day
    rolling_window_hours: float | None = None   # nopecha's ~23h renewal (05_M10 s6)
    task: str | None = None                # llm_vision's router task name
    types: list[str] | None = None         # llm_vision's challenge types
    # task_api: challenge kind -> the provider's task type
    # (the map taken from EACH provider's own docs, never from memory)
    task_types: dict[str, str] | None = None


class LimitsConfig(_Strict):
    daily_solves: int = 100                # 0 = unlimited
    monthly_solves: int = 2500             # 0 = unlimited
    max_wait_s: int = 180
    poll_s: int = 4


class CaptchaConfig(_Strict):
    enabled: bool = True
    order: list[str] = Field(default_factory=lambda: [
        "local_ocr", "nopecha", "llm_vision", "capsolver", "twocaptcha",
        "capmonster", "anticaptcha"])
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    proxyless: bool = True
    llm_vision: dict = Field(default_factory=dict)   # {min_len, max_len, charset}
    local_ocr: dict = Field(default_factory=dict)    # {min_len, max_len, charset} (ddddocr)


class FlareSolverrConfig(_Strict):
    url: str = "http://localhost:8191"
    session_ttl_min: int = 10
    max_timeout_s: int = 90
    use_sessions: bool = True


class BreakerConfig(_Strict):
    challenges: int = 3
    window_minutes: int = 10
    breaker_minutes: int = 60


class AccessConfig(_Strict):
    version: int = 1
    mode: Literal["auto", "pool", "direct"] = "auto"
    timeout_s: int = 30
    max_rotations: int = 3
    min_visible_chars: int = 500
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    profiles: ProfilesConfig = Field(default_factory=ProfilesConfig)
    proxies: ProxiesConfig = Field(default_factory=ProxiesConfig)
    sessions: SessionsConfig = Field(default_factory=SessionsConfig)
    captcha: CaptchaConfig = Field(default_factory=CaptchaConfig)
    flaresolverr: FlareSolverrConfig = Field(default_factory=FlareSolverrConfig)
    pacing: dict[str, tuple[int, int]] = Field(default_factory=dict)
    breaker: BreakerConfig = Field(default_factory=BreakerConfig)
    engine_order: list[str] = Field(default_factory=list)


def load_access_config(path: Path | str | None = None) -> AccessConfig:
    """Read ``config/access.yaml`` and validate it strictly.

    A missing file, an unknown key (top level or nested) or a wrong value
    type raises ``pydantic.ValidationError`` - the access layer refuses to
    start half-configured (05_M10 section 5).
    """
    file = Path(path) if path is not None else CONFIG_DIR / "access.yaml"
    with open(file, encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return AccessConfig.model_validate(data)
