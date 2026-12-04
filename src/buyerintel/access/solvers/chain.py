"""access/solvers/chain.py - the free-first solver chain (05_M10 section
9.2, task M10.4.4).

`solve(session, challenge, *, cfg, ctx=None, now=None, solvers=None)`
walks `cfg['order']` (config/access.yaml's `captcha.order`, free first).
Per 9.2: a solver is SKIPPED, with the reason recorded, when

- `no_key` - the provider's `key_secret` has no value in the secrets
  (a provider without a `key_secret` manages its own key - llm_vision),
- `unsupported` - `solver.supports(challenge)` is False,
- `quota` - the M10.1.3 ledger's `check_quota` raises QuotaExhausted
  (the global daily/monthly caps, then the provider's own),
- `demoted` - the ledger's `is_demoted` (its last 20 solves were more
  than 60 percent reported_bad).

A `SolverError` (or a solver returning None) moves to the NEXT solver.
EVERY call writes a `captcha_solve` row through the ledger
(`record_solve`). If nothing solves the chain returns
`Unsolved(reason, retry_at)`: retry_at is the EARLIEST quota reset among
the quota skips (the soonest a provider frees up; the client defers per
S3), None when no quota signal - then the client escalates per the
decision table.

`ctx` is the AccessContext (section 10 - it does not exist yet; the
chain passes it through opaquely and the current solvers do not need
it). Solver traffic is direct (S1) - the solvers build their own
clients.
"""
from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from buyerintel.access.ledger import check_quota, is_demoted, record_solve
from buyerintel.access.types import QuotaExhausted, Solution, SolverError, Unsolved
from buyerintel.config import get_secret, load_yaml
from buyerintel.timeutil import utcnow

if TYPE_CHECKING:
    from datetime import datetime

    from sqlalchemy.orm import Session

    from buyerintel.access.types import Challenge

log = logging.getLogger(__name__)

# the provider name -> the solver CLASS (only real ones). The task_api
# providers all share TaskApiSolver - the provider cfg carries the
# base_url / key_secret / task_types map; llm_vision rides the router's
# images= path (M10.4.6).
_REGISTRY = {
    "nopecha": "buyerintel.access.solvers.nopecha:NopeChaSolver",
    "twocaptcha": "buyerintel.access.solvers.task_api:TaskApiSolver",
    "capsolver": "buyerintel.access.solvers.task_api:TaskApiSolver",
    "capmonster": "buyerintel.access.solvers.task_api:TaskApiSolver",
    "anticaptcha": "buyerintel.access.solvers.task_api:TaskApiSolver",
    "local_ocr": "buyerintel.access.solvers.local_ocr:LocalOcrSolver",
    "llm_vision": "buyerintel.access.solvers.llm_vision:LlmVisionSolver",
    "hcaptcha_challenger":
        "buyerintel.access.solvers.hcaptcha_challenger:"
        "HcaptchaChallengerSolver",
}


def build_solvers(cfg: dict | None = None, session=None) -> dict:
    """Instantiate the registered solvers. With `cfg` (access.yaml's
    `captcha` block) the instances are built PER PROVIDER: the key from
    the provider's key_secret, the base_url, and the task_types map +
    the poll params (limits.poll_s / max_wait_s) for the task_api kind;
    llm_vision gets the session (its router needs one) + the
    captcha.llm_vision bounds. Without cfg: bare class-default instances
    (the registry shape)."""
    import importlib

    def _load(path: str):
        module_name, _, class_name = path.partition(":")
        module = importlib.import_module(module_name)
        return getattr(module, class_name)

    if cfg is None:
        return {name: _load(path)() for name, path in _REGISTRY.items()
                if name != "llm_vision"}

    limits = cfg.get("limits") or {}
    vision_cfg = cfg.get("llm_vision") or {}
    local_cfg = cfg.get("local_ocr") or {}
    solvers = {}
    # only the ORDER's providers are built - a name without a usable
    # provider cfg stays unbuilt (the chain records the skip)
    for name in cfg.get("order") or []:
        path = _REGISTRY.get(name)
        if path is None:
            continue
        pcfg = (cfg.get("providers") or {}).get(name) or {}
        cls = _load(path)
        kind = pcfg.get("kind")
        key = None
        if pcfg.get("key_secret"):
            key = get_secret(pcfg["key_secret"])
        try:
            if kind == "task_api":
                solvers[name] = cls(
                    name, base_url=pcfg.get("base_url") or "", key=key,
                    task_types=pcfg.get("task_types") or {},
                    poll_interval=float(limits.get("poll_s", 4) or 0),
                    max_wait_s=float(limits.get("max_wait_s", 180) or 0))
            elif kind == "llm_vision":
                solvers[name] = cls(
                    session=session, task=pcfg.get("task") or "bulk_extraction",
                    min_len=int(vision_cfg.get("min_len", 1)),
                    max_len=int(vision_cfg.get("max_len", 12)),
                    charset=str(vision_cfg.get("charset", "alnum")))
            elif kind == "nopecha_token":
                solvers[name] = cls(base_url=pcfg.get("base_url") or "", key=key)
            elif kind == "local_ocr":
                solvers[name] = cls(
                    min_len=int(local_cfg.get("min_len", 1)),
                    max_len=int(local_cfg.get("max_len", 12)),
                    charset=str(local_cfg.get("charset", "alnum")))
            elif kind == "hcaptcha_challenger":
                solvers[name] = cls()
        except ModuleNotFoundError as exc:
            # an optional dependency missing (e.g. ddddocr, the
            # captcha-local extra) = the rung stays unbuilt - the chain
            # records an honest skip, never a crash
            log.info("solver %s not built: %s", name, exc)
            continue
    return solvers


def _host(challenge) -> str:
    url = challenge.page_url or ""
    return url.split("//", 1)[-1].split("/", 1)[0][:120]


def solve(session: Session, challenge: Challenge, *, cfg: dict | None = None,
          ctx=None, now: datetime | None = None,
          solvers: dict | None = None) -> Solution | Unsolved:
    """Walk `captcha.order` (9.2). cfg is access.yaml's `captcha` block
    (default: loaded from config/access.yaml). Returns the first
    Solution or Unsolved with the per-solver skip reasons in details."""
    now = now if now is not None else utcnow()
    if cfg is None:
        cfg = (load_yaml("access.yaml").get("captcha") or {})
    order = cfg.get("order") or []
    providers = cfg.get("providers") or {}
    if solvers is None:
        solvers = build_solvers(cfg, session=session)

    details: dict = {}
    quota_resets: list = []
    for name in order:
        pcfg = providers.get(name) or {}
        solver = solvers.get(name)
        if solver is None:
            details[name] = "unknown provider (no solver registered)"
            log.info("solver %s skipped: unknown", name)
            continue
        key_secret = pcfg.get("key_secret")
        if key_secret and not get_secret(key_secret):
            details[name] = "no_key"
            log.info("solver %s skipped: no key (%s)", name, key_secret)
            continue
        if not solver.supports(challenge):
            details[name] = "unsupported"
            log.info("solver %s skipped: unsupported kind %s", name,
                     challenge.kind)
            continue
        try:
            check_quota(session, name, cfg, now=now)
        except QuotaExhausted as exc:
            quota_resets.append(exc.resets_at)
            details[name] = f"quota ({exc.scope})"
            log.info("solver %s skipped: %s", name, details[name])
            continue
        if is_demoted(session, name, now=now):
            details[name] = "demoted"
            log.info("solver %s skipped: demoted", name)
            continue

        started = time.monotonic()
        try:
            solution = solver.solve(challenge, ctx)
        except QuotaExhausted as exc:
            quota_resets.append(exc.resets_at)
            details[name] = f"quota ({exc.scope})"
            log.info("solver %s raised %s", name, details[name])
            continue
        except SolverError as exc:
            record_solve(session, name, challenge.kind, _host(challenge),
                         ok=False, latency_ms=int(
                             (time.monotonic() - started) * 1000),
                         error=str(exc), now=now)
            details[name] = f"error: {str(exc)[:120]}"
            log.info("solver %s failed: %s", name, details[name])
            continue
        ms = int((time.monotonic() - started) * 1000)
        if solution is None:
            record_solve(session, name, challenge.kind, _host(challenge),
                         ok=False, latency_ms=ms, error="returned None",
                         now=now)
            details[name] = "returned None"
            continue
        record_solve(session, name, challenge.kind, _host(challenge),
                     ok=True, latency_ms=ms,
                     task_id=getattr(solution, "task_id", None), now=now)
        return solution

    reason = "; ".join(f"{name}: {what}" for name, what in details.items())
    if not reason:
        reason = "no solver configured"
    retry_at = min(quota_resets) if quota_resets else None
    log.info("challenge %s UNSOLVED (%s)", challenge.kind, reason)
    return Unsolved(reason=reason, retry_at=retry_at, details=details)
