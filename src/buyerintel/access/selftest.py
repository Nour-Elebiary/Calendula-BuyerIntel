"""access/selftest.py - the self-tests behind `buyerintel
access-selftest` and `captcha-quota` (05_M10 section 13.1 + the
acceptance at line 721 + line 126, task M10.9.1).

`selftest_rows` prints-as-data the table component | state | detail:
- rungs 1 to 6: ok, or unavailable with a NAMED technical reason
  (rung 4: 'unavailable: botasaurus not installed' - M10.5.3's
  wording; rung 5: flaresolverr_down when the service is not
  running; rung 6: at least one solver available - NopeCHA with a
  key, or LLM vision);
- proxies: listed (the active pool count) or 'none configured';
- --engines: every engine ok with `verified=live` (the engines whose
  adapters were written from live-captured fixtures -
  adapters.VERIFIED) or `parser_pending` WITH A WRITTEN REASON (the
  adapter's own unverified detail - R3: no parser is invented);
- --challenges: the challenge kinds (captured -> ok with the fixture
  count; pending_fixture -> honest).

The REAL rung probes hit the live web and belong to the COMMAND
alone (A7: every test injects `probes`; `captcha-test` is a live
command never run by tests - 05_M10 line 422).
"""
from __future__ import annotations

import logging

from buyerintel.config import PROJECT_ROOT

log = logging.getLogger(__name__)

PROBE_URL = "https://example.com"     # stable, tiny; the command's target
CHALLENGE_FIXTURES = (PROJECT_ROOT / "tests" / "fixtures" / "challenges")


# ------------------------------------------------------------- the probes

def _selftest_profile() -> dict:
    """A REAL profile (8.1's generator - no DB) for the rung-2/3
    probes; the id pinned so the browser data dir is one known
    folder (data/selftest_profile/selftest - gitignored)."""
    from buyerintel.access.profiles import generate_profile

    profile = dict(generate_profile("US"))
    profile["id"] = "selftest"
    return profile


def _default_probes():
    """The real rung probes (the live command only - never in tests).
    rung -> probe() -> (ok: bool, detail: str)."""

    def rung1():
        import httpx

        resp = httpx.get(PROBE_URL, timeout=15.0)
        return (resp.status_code == 200 and bool(resp.text),
                f"{resp.status_code}, {len(resp.text)} bytes")

    def rung2():
        from buyerintel.access.client import RungContext
        from buyerintel.access.rungs import rung2 as rung2_fn

        ctx = RungContext(profile=_selftest_profile())
        resp = rung2_fn(PROBE_URL, ctx)
        html = getattr(resp, "html", "") or ""
        return (bool(html), f"impersonate, {len(html)} bytes")

    def rung3():
        from buyerintel.access.client import RungContext
        from buyerintel.access.rungs import rung3 as rung3_fn

        ctx = RungContext(profile=_selftest_profile())
        resp = rung3_fn(PROBE_URL, ctx,
                        persist_dir="data/selftest_profile")
        html = getattr(resp, "html", "") or ""
        return (bool(html), f"browser page fetched, {len(html)} bytes")

    def rung4():
        try:
            import botasaurus  # noqa: F401 - the import IS the check
        except ImportError:
            return (False, "unavailable: botasaurus not installed")
        return (True, "the stealth extra imports")

    def rung5():
        from buyerintel.access.flaresolverr import (
            FlareSolverrError,
            get_adapter,
        )

        try:
            data = get_adapter().health()
        except FlareSolverrError as exc:
            return (False, str(exc)[:120])
        return (True, f"ready, version {data.get('version')}")

    def rung6():
        from buyerintel.access.solvers.chain import build_solvers

        solvers = build_solvers(_captcha_cfg())
        available = [name for name, solver in solvers.items()
                     if getattr(solver, "key", None)
                     or name == "llm_vision"]
        if not available:
            return (False, "no solver available - no key set and no "
                           "LLM vision configured (setup-keys)")
        return (True, f"solvers available: {', '.join(available)}")

    return {1: rung1, 2: rung2, 3: rung3, 4: rung4, 5: rung5, 6: rung6}


def _captcha_cfg() -> dict | None:
    try:
        from buyerintel.access.config import load_access_config

        return load_access_config().captcha.model_dump()
    except Exception as exc:    # noqa: BLE001 - a state, not a crash
        log.info("the captcha config could not be loaded: %s",
                 type(exc).__name__)
        return None


# ------------------------------------------------------------------ rows

def selftest_rows(session, *, rung: int | None = None,
                  engines: bool = False, challenges: bool = False,
                  probes: dict | None = None) -> list[dict]:
    """The table's rows: {component, state, detail}."""
    probes = probes if probes is not None else _default_probes()
    if callable(probes):        # a single probe fn: probe(rung)
        probe_fn = probes
        probes = {i: (lambda i=i: probe_fn(i)) for i in range(1, 7)}
    rungs = [rung] if rung is not None else sorted(probes)
    rows: list[dict] = []
    for index in rungs:
        component = f"rung {index}"
        probe = probes.get(index)
        if probe is None:
            rows.append({"component": component, "state": "unknown",
                         "detail": "no probe for this rung"})
            continue
        try:
            ok, detail = probe()
        except Exception as exc:    # noqa: BLE001 - a state, not a crash
            log.info("rung %d probe failed: %s", index,
                     type(exc).__name__)
            ok, detail = False, f"probe error: {type(exc).__name__}"
        state = "ok" if ok else ("flaresolverr_down" if index == 5
                                 else "unavailable")
        rows.append({"component": component, "state": state,
                     "detail": detail})
    if rung is None:            # the proxies row rides the FULL run only
        rows.append(_proxies_row(session))
    if engines:
        rows.extend(_engines_rows())
    if challenges:
        rows.extend(_challenges_rows())
    return rows


def _proxies_row(session) -> dict:
    from sqlalchemy import func, select

    from buyerintel.db.models import Proxy

    try:
        active = session.scalar(
            select(func.count()).select_from(Proxy)
            .where(Proxy.status == "active"))
    except Exception as exc:    # noqa: BLE001 - a state, not a crash
        log.info("the proxy count failed: %s", type(exc).__name__)
        return {"component": "proxies", "state": "unknown",
                "detail": "the proxy table is not readable"}
    if not active:
        return {"component": "proxies", "state": "none configured",
                "detail": "no active proxies (config/proxies.txt + "
                          "the webshare/public syncs feed the pool)"}
    rows = session.scalars(
        select(Proxy).where(Proxy.status == "active").limit(5)).all()
    listed = ", ".join(f"#{r.id} {r.display or r.url_hash[:12]}"
                       for r in rows)
    return {"component": "proxies", "state": "ok",
            "detail": f"{active} active: {listed}"
                      + ("..." if (active or 0) > 5 else "")}


def _engines_rows() -> list[dict]:
    from buyerintel.search.adapters import (
        ADAPTER_CLASSES,
        VERIFIED,
        get_adapter,
    )

    rows: list[dict] = []
    for engine in sorted(ADAPTER_CLASSES):
        if engine in VERIFIED:
            rows.append({"component": f"engine {engine}", "state": "ok",
                         "detail": "verified=live (the adapter was "
                                   "written from a live-captured "
                                   "fixture)"})
            continue
        adapter = get_adapter(engine)
        detail = (getattr(adapter, "_detail", None)
                  or "no response fixture (R3) - the parser is "
                     "written from a live capture (M10.7)")
        rows.append({"component": f"engine {engine}",
                     "state": "parser_pending", "detail": detail})
    return rows


def _challenges_rows() -> list[dict]:

    from buyerintel.config import load_yaml

    kinds = (load_yaml("challenge_kinds.yaml")
             or {}).get("challenge_kinds") or {}
    rows: list[dict] = []
    for kind, info in sorted(kinds.items()):
        status = (info or {}).get("status") or "unknown"
        if status == "captured":
            fixture_dir = CHALLENGE_FIXTURES / kind
            n = len(list(fixture_dir.glob("page.html"))) \
                if fixture_dir.is_dir() else 0
            rows.append({"component": f"challenge {kind}",
                         "state": "ok",
                         "detail": f"fixture captured ({n} page)"})
        else:
            rows.append({"component": f"challenge {kind}",
                         "state": "pending_fixture",
                         "detail": "no vendor-documented demo page; "
                                   "the real captures feed it (M10.6)"})
    return rows


# ---------------------------------------------------------- captcha-quota

def quota_rows(session, *, cfg: dict | None = None) -> list[dict]:
    """captcha-quota's rows (13.1): solves used and left today and
    this month per provider (the ledger's UTC windows)."""
    from buyerintel.access.ledger import (
        is_demoted,
        solves_month,
        solves_today,
    )

    cfg = cfg if cfg is not None else _captcha_cfg()
    if not cfg:
        return [{"provider": "-", "used_today": 0, "left_today": None,
                 "used_month": 0, "left_month": None, "demoted": False,
                 "detail": "the captcha config is not loadable"}]
    providers = cfg.get("providers") or {}
    limits = cfg.get("limits") or {}
    daily_cap = int(limits.get("daily_solves") or 0)
    monthly_cap = int(limits.get("monthly_solves") or 0)
    rows: list[dict] = []
    for name, pcfg in sorted(providers.items()):
        if (pcfg or {}).get("kind") == "llm_vision":
            continue                    # no quota ledger for LLM vision
        used_day = int(solves_today(session, name))
        used_month = int(solves_month(session, name))
        cap_day = int((pcfg or {}).get("quota_per_day") or 0) or daily_cap
        cap_month = monthly_cap
        demoted = bool(is_demoted(session, name))
        rows.append({
            "provider": name, "used_today": used_day,
            "left_today": max(0, cap_day - used_day) if cap_day else None,
            "used_month": used_month,
            "left_month": (max(0, cap_month - used_month)
                           if cap_month else None),
            "demoted": demoted,
            "detail": f"caps: day {cap_day or 'unlimited'}, "
                      f"month {cap_month or 'unlimited'}"})
    return rows


# ------------------------------------------------------------ captcha-test

def run_captcha_test(*, kind: str, url: str | None = None) -> list[dict]:
    """The LIVE solver smoke test (13.1; never run by tests - 05_M10
    line 422): fetch the demo page through the ladder, detect the
    challenge, solve through the chain. The token is NEVER printed
    (A3)."""
    from buyerintel.access.challenge import detect
    from buyerintel.access.solvers.chain import solve

    if not url:
        raise ValueError(
            "a LIVE demo page URL is required (--url) - the vendors "
            "host no demo pages (the capture log, 2026-12-02)")
    from buyerintel.config import load_settings
    from buyerintel.db.engine import get_engine, get_session, init_db

    settings = load_settings()
    init_db(get_engine(settings.db_url))
    session = get_session(settings.db_url)
    try:
        from buyerintel.enrich.fetch import FetchLadder

        result = FetchLadder(session).fetch(url)
    finally:
        session.close()
    challenge = detect(url, status=getattr(result, "status", None),
                       html=result.html)
    if challenge is None:
        raise ValueError(
            f"no challenge of kind {kind!r} detected on the page - the "
            "demo URL is wrong or the page changed")
    if challenge.kind != kind:
        raise ValueError(
            f"the page carries {challenge.kind!r}, not {kind!r}")
    session = get_session(settings.db_url)
    try:
        outcome = solve(session, challenge)
    finally:
        session.close()
    token = getattr(outcome, "token", None)
    masked = f"token=<masked len={len(token)}>" if token else "-"
    if token is not None:
        return [{"state": "solved", "provider": "chain",
                 "detail": f"{challenge.kind} solved, {masked}"}]
    detail = str(getattr(outcome, "reason", ""))[:120]
    return [{"state": "unsolved", "provider": "chain",
             "detail": f"{challenge.kind} not solved: {detail}"}]
