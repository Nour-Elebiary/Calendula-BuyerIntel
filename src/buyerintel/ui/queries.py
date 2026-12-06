"""UI queries (04_M9 s10.2, task M9.6.2).

ALL database reads for the UI go through here - cached with
`st.cache_data(ttl=30)` - and every write path calls `clear_all()`
afterwards (s10.5: after a write call queries.clear_all()).

Reads use plain `get_session()` (audit is write-only machinery) and each
read opens and closes its own short-lived session (the B7 fix: no shared
session). Tables with more than 5,000 rows are paged in SQL (s10.5) -
the paging parameters are part of every row-reading query from the
start. The module grows as pages are ported (M9.6.4+); this is the
foundational set for Mission Control and System (s10.4 pages 1 and 9).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import streamlit as st
from sqlalchemy import String, func, select

from buyerintel.db.engine import get_session
from buyerintel.db.models import (
    AccessAttempt,
    Proxy,
    ProxyHostState,
    SearchRun,
    Source,
    WorkerHeartbeat,
    WorkItem,
)

TTL_S = 30
PAGE_SIZE = 500  # s10.5: > 5,000 rows are paged in SQL - every table
# read takes limit/offset from the start


def clear_all() -> None:
    """Drop every cached read (called after every write, s10.5)."""
    st.cache_data.clear()


@st.cache_data(ttl=TTL_S)
def queue_counts() -> dict[str, dict[str, int]]:
    """Work-item counts per job_type and status (the gate cards' data)."""
    session = get_session()
    try:
        rows = session.execute(
            select(WorkItem.job_type, WorkItem.status, func.count()).group_by(
                WorkItem.job_type, WorkItem.status
            )
        ).all()
    finally:
        session.close()
    out: dict[str, dict[str, int]] = {}
    for job_type, status, n in rows:
        out.setdefault(job_type, {})[status] = n
    return out


@st.cache_data(ttl=TTL_S)
def recent_finished_jobs(limit: int = 15) -> list[dict[str, Any]]:
    """The `limit` most recent finished or failed work items (the Mission
    Control live area, s10.4)."""
    session = get_session()
    try:
        rows = session.scalars(
            select(WorkItem)
            .where(
                WorkItem.status.in_(("done", "failed", "dead", "cancelled")),
                WorkItem.finished_at.isnot(None),
            )
            .order_by(WorkItem.finished_at.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    return [
        {
            "id": r.id,
            "job_type": r.job_type,
            "status": r.status,
            "error": r.error,
            "finished_at": r.finished_at,
        }
        for r in rows
    ]


@st.cache_data(ttl=TTL_S)
def worker_status() -> list[dict[str, Any]]:
    """The worker_heartbeat rows, freshest first (Mission Control)."""
    session = get_session()
    try:
        rows = session.scalars(
            select(WorkerHeartbeat).order_by(WorkerHeartbeat.last_beat_at.desc())
        ).all()
    finally:
        session.close()
    return [
        {
            "worker_id": r.worker_id,
            "pid": r.pid,
            "started_at": r.started_at,
            "last_beat_at": r.last_beat_at,
            "current_job": r.current_job,
        }
        for r in rows
    ]


@st.cache_data(ttl=TTL_S)
def sources_table(limit: int = PAGE_SIZE, offset: int = 0) -> list[dict[str, Any]]:
    """The source rows for the Sources page (s10.4 page 2), paged in SQL."""
    session = get_session()
    try:
        rows = session.scalars(select(Source).order_by(Source.id).limit(limit).offset(offset)).all()
    finally:
        session.close()
    return [
        {
            "id": r.id,
            "name": r.name,
            "kind": r.kind,
            "host": r.host,
            "country": r.country,
            "status": r.status,
            "last_mined_at": r.last_mined_at,
            "rows_last": r.last_rows,
            "total_rows": r.total_rows,
            "fail_count": r.fail_count,
            "url": r.url,
        }
        for r in rows
    ]


# ------------------------------------------------- Mission Control (10.4)

# the s10.4 gate map: gate -> its job types
GATES: dict[str, tuple[str, ...]] = {
    # M10.9.3 (13.2): MAPS_* runs in the Discover gate; the system jobs
    # (ACCESS_SELFTEST, ACCESS_PRUNE, PROXY_*) map to NO gate - they
    # show on the System page's Queue instead.
    "Discover": ("SOURCE_SEED", "SEARCH_RUN", "EXPO_REFRESH",
                 "MAPS_PLAN", "MAPS_SEARCH"),
    "Mine": ("SOURCE_PROBE", "MINE_SOURCE"),
    "Intake": ("IMPORT_FILE", "URL_CLASSIFY", "PROFILE_FOLLOW", "DOMAIN_FIND"),
    "Enrich": ("ENRICH_LIGHT", "ENRICH_DEEP"),
    "People": ("PEOPLE",),
    "Score and act": ("SCORE", "PAID_GATE"),
}

WORKER_STALE_AFTER_S = 60  # a heartbeat older than this = stale worker


@st.cache_data(ttl=TTL_S)
def gate_counts() -> dict[str, dict[str, int]]:
    """Per gate (s10.4): queued, running, done in the last 24 h, dead."""
    from datetime import UTC, datetime, timedelta

    session = get_session()
    try:
        rows = session.execute(
            select(WorkItem.job_type, WorkItem.status, func.count()).group_by(
                WorkItem.job_type, WorkItem.status
            )
        ).all()
        done_rows = session.execute(
            select(WorkItem.job_type, func.count())
            .where(
                WorkItem.status == "done",
                WorkItem.finished_at >= datetime.now(UTC) - timedelta(hours=24),
            )
            .group_by(WorkItem.job_type)
        ).all()
    finally:
        session.close()
    by_type: dict[str, dict[str, int]] = {}
    for job_type, status, n in rows:
        by_type.setdefault(job_type, {})[status] = n
    done_by_type = dict(done_rows)
    out: dict[str, dict[str, int]] = {}
    for gate, types in GATES.items():
        counts = {"queued": 0, "running": 0, "done": 0, "dead": 0}
        for jt in types:
            for status in ("queued", "running", "dead"):
                counts[status] += by_type.get(jt, {}).get(status, 0)
            counts["done"] += done_by_type.get(jt, 0)
        out[gate] = counts
    return out


@st.cache_data(ttl=TTL_S)
def worker_running() -> bool:
    """True when some heartbeat beat within the staleness window."""
    from datetime import UTC, datetime, timedelta

    session = get_session()
    try:
        last = session.scalar(select(func.max(WorkerHeartbeat.last_beat_at)))
    finally:
        session.close()
    if last is None:
        return False
    if last.tzinfo is None:
        last = last.replace(tzinfo=UTC)
    return datetime.now(UTC) - last <= timedelta(seconds=WORKER_STALE_AFTER_S)


@st.cache_data(ttl=TTL_S)
def needs_attention() -> dict[str, Any]:
    """The s10.4 'Needs attention' lines: dead jobs, failing sources,
    blocked engines, canary failures, stale worker.

    Blocked engines: the engine whose most recent search_run is not ok.
    Canary failures: the canary has no implementation yet (s10.4 lists
    the line; the data source does not exist) - always [] until one
    lands, so the line simply never shows.
    """
    from datetime import UTC, datetime, timedelta

    from buyerintel.db.models import SearchRun

    session = get_session()
    try:
        dead = (
            session.scalar(
                select(func.count()).select_from(WorkItem).where(WorkItem.status == "dead")
            )
            or 0
        )
        failing = session.scalars(
            select(Source).where(Source.status == "failing").order_by(Source.id)
        ).all()
        # the most recent search_run per engine, then the not-ok ones
        engines: dict[str, bool] = {}
        for engine, ok in session.execute(
            select(SearchRun.engine, SearchRun.ok).order_by(SearchRun.id.desc())
        ).all():
            if engine not in engines:
                engines[engine] = bool(ok)
    finally:
        session.close()
    last_beat = None
    session2 = get_session()
    try:
        last_beat = session2.scalar(select(func.max(WorkerHeartbeat.last_beat_at)))
    finally:
        session2.close()
    stale = False
    if last_beat is not None:
        if last_beat.tzinfo is None:
            last_beat = last_beat.replace(tzinfo=UTC)
        stale = datetime.now(UTC) - last_beat > timedelta(seconds=WORKER_STALE_AFTER_S)
    # the M10.9.2 access lines (13.3): deferred jobs, a solver quota
    # used up (+ reset), a breaker open, FlareSolverr down, engines
    # parser_pending, no usable proxy for a host that needs one
    from buyerintel.access.stats import deferred_jobs as _deferred

    session3 = get_session()
    try:
        deferred = _deferred(session3)
    finally:
        session3.close()
    quota_exhausted = []
    for row in access_solver_quota():
        if row["left_today"] == 0 or row["left_month"] == 0:
            quota_exhausted.append({
                "provider": row["provider"],
                "resets_at": _next_quota_reset(row["left_today"] == 0),
            })
    breaker_open = access_breakers()
    flare_up, flare_detail = _flare_is_up()
    parser_pending = [
        e["engine"] for e in engine_health()
        if e["status"] == "parser_pending"
    ]
    no_proxy_hosts = []
    pool = access_proxy_pool()
    active = [p for p in pool if p["status"] == "active"]
    for host in sorted(_per_host_needing_pool()):
        if not active:
            no_proxy_hosts.append(host)
    return {
        "dead_jobs": int(dead),
        "failing_sources": [
            {"id": s.id, "name": s.name or s.host or s.url, "url": s.url} for s in failing
        ],
        "blocked_engines": sorted(e for e, ok in engines.items() if not ok),
        "canary_failures": [],  # the canary has no implementation yet
        "stale_worker": stale,
        "deferred_jobs": deferred,
        "quota_exhausted": quota_exhausted,
        "breaker_open": breaker_open,
        "flaresolverr_down": not flare_up,
        "flaresolverr_detail": flare_detail,
        "parser_pending_engines": parser_pending,
        "no_proxy_hosts": no_proxy_hosts,
    }


def _next_quota_reset(daily: bool) -> Any:
    """When the exhausted window resets: the next UTC midnight for a
    daily cap (the ledger's day window), next month start otherwise."""
    from datetime import datetime, timedelta

    from buyerintel.timeutil import utcnow

    now = utcnow().replace(tzinfo=None)
    if daily:
        return datetime(now.year, now.month, now.day) + timedelta(days=1)
    y, m = ((now.year + 1, 1) if now.month == 12
            else (now.year, now.month + 1))
    return datetime(y, m, 1)


def _flare_is_up() -> tuple[bool, str]:
    """The FlareSolverr readiness (13.3's 'FlareSolverr down' line) -
    a short, best-effort check (down is a state, never a crash)."""
    try:
        from buyerintel.access.flaresolverr import get_adapter

        data = get_adapter().health()
        return True, f"ready, version {data.get('version')}"
    except Exception as exc:  # noqa: BLE001 - the state IS the line
        return False, f"{type(exc).__name__}: {exc}"[:120]


def _per_host_needing_pool() -> set[str]:
    """The hosts whose per_host policy includes a pool ('pool' or
    'direct_then_pool') - the 'no usable proxy for a host that needs
    one' check."""
    try:
        from buyerintel.access.config import load_access_config

        cfg = load_access_config()
        return {host for host, policy in (cfg.proxies.per_host or {}).items()
                if policy != "direct"}
    except Exception:  # noqa: BLE001
        return set()


@st.cache_data(ttl=TTL_S)
def funnel() -> dict[str, dict[str, int]]:
    """Company counts by richness class and by tier (s10.4 'Funnel')."""
    from buyerintel.db.models import Company

    session = get_session()
    try:
        richness_rows = session.execute(
            select(Company.richness, func.count()).group_by(Company.richness)
        ).all()
        tier_rows = session.execute(select(Company.tier, func.count()).group_by(Company.tier)).all()
    finally:
        session.close()
    return {
        "richness": {str(r or 0): n for r, n in richness_rows},
        "tier": {f"T{t}" if t is not None else "-": n for t, n in tier_rows},
    }


@st.cache_data(ttl=TTL_S)
def outreach_suggestions(limit: int = 10) -> list[dict[str, Any]]:
    """The top outreach suggestions from the existing outreach-next logic
    (s10.4 'Today'; next_actions is reused, not reimplemented)."""
    from buyerintel.crm.outreach import next_actions

    session = get_session()
    try:
        return next_actions(session, limit=limit)
    finally:
        session.close()


# ------------------------------------------------- Import page (10.4 p4)


@st.cache_data(ttl=TTL_S)
def import_batches(limit: int = PAGE_SIZE, offset: int = 0) -> list[dict[str, Any]]:
    """The import_batch history, newest first (the Import page's result
    cards, s9.5); the per-part warnings come from the stored mapping."""
    from buyerintel.db.models import ImportBatch

    session = get_session()
    try:
        rows = session.scalars(
            select(ImportBatch).order_by(ImportBatch.id.desc()).limit(limit).offset(offset)
        ).all()
    finally:
        session.close()
    out = []
    for r in rows:
        parts = (r.mapping or {}).get("parts", [])
        warnings = [w for p in parts for w in (p.get("mapping", {}) or {}).get("warnings", [])]
        out.append(
            {
                "id": r.id,
                "filename": r.filename,
                "label": r.label,
                "status": r.status,
                "row_count": r.row_count,
                "rows_new": r.rows_new,
                "rows_merged": r.rows_merged,
                "rows_skipped": r.rows_skipped,
                "rows_error": r.rows_error,
                "richness_counts": dict(r.richness_counts or {}),
                "warnings": warnings,
                "started_at": r.started_at,
                "finished_at": r.finished_at,
                "error_rows": list(r.error_rows or []),
            }
        )
    return out


@st.cache_data(ttl=TTL_S)
def matches_existing(canonical_names: tuple[str, ...], domains: tuple[str, ...]) -> int:
    """How many preview rows already match an existing company by
    canonical name or domain (the Import page preview line)."""
    from buyerintel.db.models import Company

    names = [n for n in canonical_names if n]
    doms = [d for d in domains if d]
    if not names and not doms:
        return 0
    session = get_session()
    try:
        known_names = set()
        for i in range(0, len(names), 500):
            known_names.update(
                session.scalars(
                    select(Company.canonical_name).where(
                        Company.canonical_name.in_(names[i : i + 500])
                    )
                )
            )
        known_domains = set()
        for i in range(0, len(doms), 500):
            known_domains.update(
                session.scalars(select(Company.domain).where(Company.domain.in_(doms[i : i + 500])))
            )
    finally:
        session.close()

    def _hit(name: str | None, domain: str | None) -> bool:
        return bool(name and name in known_names) or bool(domain and domain in known_domains)

    return sum(1 for n, d in zip(canonical_names, domains, strict=False) if _hit(n, d))


# ------------------------------------------------ Sources page (10.4 p2)


@st.cache_data(ttl=TTL_S)
def source_runs(source_id: int, limit: int = 20) -> list[dict[str, Any]]:
    """A source's scrape_run history, newest first (the run-inspector
    dialog, s10.4 page 2)."""
    from buyerintel.db.models import ScrapeRun
    from buyerintel.timeutil import to_local

    session = get_session()
    try:
        rows = session.scalars(
            select(ScrapeRun)
            .where(ScrapeRun.source_id == source_id)
            .order_by(ScrapeRun.id.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    out = []
    for r in rows:
        started = to_local(r.started_at) if r.started_at else None
        out.append(
            {
                "id": r.id,
                "url": r.url,
                "started_at": r.started_at,
                "started_at_display": started.strftime("%Y-%m-%d %H:%M") if started else "-",
                "ok": bool(r.ok),
                "strategy": r.strategy,
                "rung": r.rung,
                "pages": r.pages,
                "rows_found": r.rows_found,
                "rows_new": r.rows_new,
                "attempts": list(r.attempts or []),
                "sample": list(r.sample or []),
                "error_class": r.error_class,
                "notes": r.notes,
            }
        )
    return out


@st.cache_data(ttl=TTL_S)
def expo_tables() -> dict[str, list[dict[str, Any]]]:
    """The upcoming and past expos for the Sources page's Expos tab,
    with the derived next-check date (s7.6: no next_check column - the
    window comes from next_start: within 120 days -> 7 days, later ->
    30 days, past -> 90 days; never checked = due now)."""
    from datetime import timedelta

    from buyerintel.db.models import Expo
    from buyerintel.sources.config import load_sources_config
    from buyerintel.timeutil import as_utc, utcnow

    days = load_sources_config().expo_check_days
    now = as_utc(utcnow())
    today = now.date()

    def _next_check(expo) -> str:
        if expo.next_start is not None:
            delta = (expo.next_start - today).days
            window = (
                days.past
                if delta < 0
                else (days.soon if delta <= days.soon_window_days else days.later)
            )
        else:
            window = days.later
        checked = as_utc(expo.last_checked_at) if expo.last_checked_at else None
        if checked is None:
            return "due now"
        due = checked + timedelta(days=window)
        return "due now" if due <= now else due.strftime("%Y-%m-%d")

    def _row(expo) -> dict[str, Any]:
        dates = "-"
        if expo.next_start is not None:
            dates = str(expo.next_start) + (f" - {expo.next_end}" if expo.next_end else "")
        return {
            "id": expo.id,
            "name": expo.name,
            "dates": dates,
            "venue": expo.venue or "",
            "country": expo.country or "",
            "list_url": expo.exhibitor_list_url or "",
            "last_mined_at": expo.last_mined_at,
            "count": expo.rows_last,
            "next_check": _next_check(expo),
        }

    session = get_session()
    try:
        rows = session.scalars(select(Expo).order_by(Expo.id)).all()
    finally:
        session.close()
    upcoming, past = [], []
    for expo in rows:
        is_upcoming = expo.status == "upcoming" or (
            expo.status is None and expo.next_start is not None and expo.next_start >= today
        )
        (upcoming if is_upcoming else past).append(_row(expo))
    return {"upcoming": upcoming, "past": past}


# -------------------------------------------------- Search page (10.4 p3)


@st.cache_data(ttl=TTL_S)
def ontology_terms() -> list[str]:
    """The ontology's English product names (the plan builder's product
    terms multi-select; the terms ARE the ontology's, the planner
    expands nothing)."""
    from buyerintel.db.models import ProductName

    session = get_session()
    try:
        rows = session.scalars(select(ProductName.name).where(ProductName.language == "en")).all()
    finally:
        session.close()
    return sorted({n for n in rows if n})


@st.cache_data(ttl=TTL_S)
def recent_search_runs(limit: int = 20) -> list[dict[str, Any]]:
    """The most recent search_run rows, newest first (the Search page's
    runs panel: engine, query, results, classified counts)."""
    from buyerintel.db.models import SearchRun
    from buyerintel.timeutil import to_local

    session = get_session()
    try:
        rows = session.scalars(select(SearchRun).order_by(SearchRun.id.desc()).limit(limit)).all()
    finally:
        session.close()
    out = []
    for r in rows:
        started = to_local(r.started_at) if r.started_at else None
        out.append(
            {
                "id": r.id,
                "engine": r.engine,
                "query": r.query,
                "ok": bool(r.ok),
                "result_count": r.result_count,
                "classified": dict(r.classified or {}),
                "started_at": r.started_at,
                "started_at_display": started.strftime("%Y-%m-%d %H:%M") if started else "-",
                "error": r.error,
            }
        )
    return out


@st.cache_data(ttl=TTL_S)
def engine_health() -> list[dict[str, Any]]:
    """Per search engine: enabled, best_for, and the latest run's verdict
    (health and status for the engines multi-select, s10.4 page 3)."""
    from buyerintel.config import load_yaml
    from buyerintel.db.models import SearchRun

    engines = (load_yaml("engines.yaml") or {}).get("engines") or {}
    session = get_session()
    try:
        latest: dict[str, bool] = {}
        for engine, ok in session.execute(
            select(SearchRun.engine, SearchRun.ok).order_by(SearchRun.id.desc())
        ).all():
            if engine not in latest:
                latest[engine] = bool(ok)
    finally:
        session.close()
    out = []
    for name in engines:
        cfg = engines.get(name) or {}
        ok = latest.get(name)
        # M10.9.2 (13.3): the engines' status and verified labels in
        # plain text - verified from the adapters' live-captured-fixture
        # registry (adapters.VERIFIED), status parser_pending for the rest
        from buyerintel.search.adapters import VERIFIED

        verified = "live" if name in VERIFIED else "unverified"
        out.append(
            {
                "engine": name,
                "enabled": bool(cfg.get("enabled")),
                "best_for": cfg.get("best_for") or "",
                "last_ok": ok,
                "verified": verified,
                "status": "ok" if name in VERIFIED else "parser_pending",
            }
        )
    return out


def source_label(source: str | None) -> str:
    """The human label for a source string (13.3: a company whose source
    is `maps:google` or `osm` shows the source label)."""
    labels = {"maps:google": "Google Maps", "osm": "OpenStreetMap"}
    if not source:
        return "-"
    return labels.get(source, source)


@st.cache_data(ttl=TTL_S)
def budget_usage(engines: tuple[str, ...]) -> dict[str, Any]:
    """Today's budget usage for the Search page's plan line: how many
    queries ran today for the given engines and what their combined
    per-engine daily budget is (s8.4 `budgets:`; empty engines = the
    enabled ones). Also carries per-engine used counts for the planner's
    used_today."""

    from buyerintel.config import load_yaml
    from buyerintel.db.models import SearchRun
    from buyerintel.search.planner import BUDGET_DEFAULTS
    from buyerintel.timeutil import utcnow

    cfg = load_yaml("engines.yaml") or {}
    raw = cfg.get("budgets") or {}
    per_day = dict(BUDGET_DEFAULTS["per_engine_per_day"])
    per_day.update(raw.get("per_engine_per_day") or {})
    default_day = raw.get("per_engine_per_day", {}).get(
        "default", BUDGET_DEFAULTS["default_per_engine_per_day"]
    )
    per_run = raw.get("per_run", BUDGET_DEFAULTS["per_run"])

    all_engines = [e.get("engine") for e in engine_health()]
    enabled = [e["engine"] for e in engine_health() if e["enabled"]]
    targets = list(engines) if engines else enabled

    midnight = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    session = get_session()
    try:
        used_rows: dict[str, int] = {}
        for engine, n in session.execute(
            select(SearchRun.engine, func.count())
            .where(
                SearchRun.engine.in_(targets or [""]),
                SearchRun.started_at >= midnight,
            )
            .group_by(SearchRun.engine)
        ).all():
            used_rows[engine] = n
    finally:
        session.close()

    per_engine = {
        e: {
            "used": used_rows.get(e, 0),
            "budget": per_day.get(e, default_day),
        }
        for e in targets
    }
    return {
        "used": sum(v["used"] for v in per_engine.values()),
        "budget": sum(v["budget"] for v in per_engine.values()),
        "per_run": per_run,
        "per_engine": per_engine,
        "all_engines": all_engines,
    }


@st.cache_data(ttl=TTL_S)
def country_options() -> list[str]:
    """The working set of country names (the plan builder's countries
    multi-select): the distinct countries already in the database
    (companies + sources) - the tool's target markets, not an invented
    world list."""
    from buyerintel.db.models import Company

    session = get_session()
    try:
        rows = session.scalars(select(Company.country).where(Company.country.isnot(None))).all()
        rows += session.scalars(select(Source.country).where(Source.country.isnot(None))).all()
    finally:
        session.close()
    return sorted({c.strip() for c in rows if c and c.strip()})


# ---------------------------------------------- Companies page (10.4 p5)

OUTREACH_WINDOW_DAYS = 30  # the 'recent (30d)' / 'stale (>30d)' filter


@st.cache_data(ttl=TTL_S)
def companies_table(
    filters: dict | None = None, limit: int = PAGE_SIZE, offset: int = 0
) -> dict[str, Any]:
    """The filtered Companies table (s10.4 page 5): rows + the matching
    count.

    Filters: country, tier, tags, richness, needs, has_email, has_phone,
    has_linkedin, outreach ('never'|'recent'|'stale'), source (the
    source_record.source string), batch_id (via the batch's
    'csv:<filename>' source - the s9.5 mechanism). Everything is SQL
    EXCEPT the outreach window: the max(ts) pairs are compared in
    PYTHON with the None/naive/aware-safe recency helpers - that is the
    B2 fix path (a raw datetime comparison crashed on aware events).
    """
    from buyerintel.crm.recency import is_recent, is_stale
    from buyerintel.db.models import Company, ContactPoint, ImportBatch, OutreachEvent, SourceRecord
    from buyerintel.timeutil import utcnow

    filters = filters or {}
    session = get_session()
    try:
        where = []
        if filters.get("country"):
            where.append(Company.country == filters["country"])
        if filters.get("tier") is not None:
            where.append(Company.tier == filters["tier"])
        if filters.get("richness"):
            where.append(Company.richness == filters["richness"])
        for tag in filters.get("tags") or []:
            where.append(Company.tags.cast(String).like(f'%"{tag}"%'))
        for need in filters.get("needs") or []:
            where.append(Company.needs.cast(String).like(f'%"{need}"%'))
        for kind, flag in (
            ("email", "has_email"),
            ("phone", "has_phone"),
            ("linkedin", "has_linkedin"),
        ):
            if filters.get(flag):
                where.append(
                    Company.id.in_(
                        select(ContactPoint.owner_id).where(
                            ContactPoint.owner_type == "company",
                            ContactPoint.kind == kind,
                        )
                    )
                )
        if filters.get("source"):
            where.append(
                Company.id.in_(
                    select(SourceRecord.company_id).where(SourceRecord.source == filters["source"])
                )
            )
        if filters.get("batch_id") is not None:
            batch = session.get(ImportBatch, filters["batch_id"])
            src = f"csv:{batch.filename}" if batch else "csv:<gone>"
            where.append(
                Company.id.in_(select(SourceRecord.company_id).where(SourceRecord.source == src))
            )

        outreach = filters.get("outreach")
        if outreach in ("recent", "stale"):
            pairs = session.execute(
                select(OutreachEvent.company_id, func.max(OutreachEvent.ts)).group_by(
                    OutreachEvent.company_id
                )
            ).all()
            now = utcnow()
            window = OUTREACH_WINDOW_DAYS
            ok = {
                cid
                for cid, ts in pairs
                if (
                    is_recent(ts, window, now=now)
                    if outreach == "recent"
                    else is_stale(ts, window, now=now)
                )
            }
            where.append(Company.id.in_(ok or [-1]))
        elif outreach == "never":
            contacted = {
                cid for (cid,) in session.execute(select(OutreachEvent.company_id).distinct()).all()
            }
            where.append(Company.id.not_in(contacted or [-1]))

        total = session.scalar(select(func.count()).select_from(Company).where(*where)) or 0
        rows = session.scalars(
            select(Company)
            .where(*where)
            .order_by(Company.score.desc(), Company.id)
            .limit(limit)
            .offset(offset)
        ).all()
        page_ids = [c.id for c in rows]
        kinds_by_company: dict[int, set[str]] = {}
        if page_ids:
            for owner_id, kind in session.execute(
                select(ContactPoint.owner_id, ContactPoint.kind).where(
                    ContactPoint.owner_type == "company",
                    ContactPoint.owner_id.in_(page_ids),
                )
            ).all():
                kinds_by_company.setdefault(owner_id, set()).add(kind)
        outreach_by_company: dict[int, Any] = {}
        if page_ids:
            for cid, ts in session.execute(
                select(OutreachEvent.company_id, func.max(OutreachEvent.ts))
                .where(OutreachEvent.company_id.in_(page_ids))
                .group_by(OutreachEvent.company_id)
            ).all():
                outreach_by_company[cid] = ts
    finally:
        session.close()

    out_rows = []
    for c in rows:
        kinds = kinds_by_company.get(c.id, set())
        flags = [k for k in ("email", "phone", "linkedin") if k in kinds]
        last_ts = outreach_by_company.get(c.id)
        out_rows.append(
            {
                "id": c.id,
                "name": c.display_name or c.canonical_name,
                "country": c.country or "-",
                "tier": c.tier,
                "score": c.score,
                "richness": c.richness or "-",
                "needs": ", ".join(c.needs or []) or "-",
                "last_enriched": _cairo_dt(c.last_enriched),
                "last_outreach": _cairo_dt(last_ts),
                "contacts": " + ".join(flags) if flags else "-",
                "source": source_label(c.first_source),
            }
        )
    return {"rows": out_rows, "count": int(total)}


def _cairo_dt(dt) -> str:
    """A naive-UTC datetime as a Cairo-time string ('-' for None)."""
    if dt is None:
        return "-"
    from buyerintel.timeutil import to_local

    return to_local(dt).strftime("%Y-%m-%d %H:%M")


@st.cache_data(ttl=TTL_S)
def company_detail(company_id: int) -> dict[str, Any] | None:
    """The s10.4 page 5 detail: overview, contacts, people, evidence and
    the pipeline (the stage history + the work items, newest first)."""
    from buyerintel.db.models import (
        Company,
        CompanyStage,
        ContactPoint,
        OutreachEvent,
        Person,
        WorkItem,
    )

    session = get_session()
    try:
        c = session.get(Company, company_id)
        if c is None:
            return None
        contacts = session.scalars(
            select(ContactPoint)
            .where(ContactPoint.owner_type == "company", ContactPoint.owner_id == company_id)
            .order_by(ContactPoint.kind)
        ).all()
        people = session.scalars(
            select(Person).where(Person.company_id == company_id).order_by(Person.id)
        ).all()
        events = session.scalars(
            select(OutreachEvent)
            .where(OutreachEvent.company_id == company_id)
            .order_by(OutreachEvent.ts.desc())
            .limit(50)
        ).all()
        stages = session.scalars(
            select(CompanyStage).where(CompanyStage.company_id == company_id)
        ).all()
        items = session.scalars(
            select(WorkItem)
            .where(WorkItem.entity_type == "company", WorkItem.entity_id == company_id)
            .order_by(WorkItem.id.desc())
            .limit(50)
        ).all()
    finally:
        session.close()
    return {
        "overview": {
            "name": c.display_name or c.canonical_name,
            "legal_name": c.legal_name or "-",
            "domain": c.domain or "-",
            "website": c.website_url or "-",
            "country": c.country or "-",
            "city": c.city or "-",
            "address": c.address or "-",
            "tier": c.tier,
            "score": c.score,
            "richness": c.richness or "-",
            "needs": list(c.needs or []),
            "tags": list(c.tags or []),
            "state": c.state,
            "state_reason": c.state_reason or "-",
            "size_band": c.size_band or "-",
        },
        "contacts": [
            {
                "kind": k.kind,
                "value": k.value,
                "verified": k.verified_status,
                "confidence": k.confidence,
            }
            for k in contacts
        ],
        "people": [
            {
                "name": p.full_name,
                "title": p.title or "-",
                "seniority": p.seniority or "-",
                "decision_maker": bool(p.is_decision_maker),
            }
            for p in people
        ],
        "evidence": {
            "first_source": source_label(c.first_source),
            "intake_door": c.intake_door or "-",
            "state_reason": c.state_reason or "-",
            "attributes": dict(c.attributes or {}),
        },
        "outreach": [
            {
                "channel": e.channel,
                "direction": e.direction or "-",
                "ts": _cairo_dt(e.ts),
                "subject": e.subject or "-",
                "outcome": e.outcome or "-",
            }
            for e in events
        ],
        "pipeline": {
            "stages": [
                {"stage": s_.stage, "status": s_.status, "updated_at": _cairo_dt(s_.updated_at)}
                for s_ in stages
            ],
            "items": [
                {
                    "id": w.id,
                    "job_type": w.job_type,
                    "status": w.status,
                    "error": (w.error or "")[:120],
                    "attempts": w.attempts,
                }
                for w in items
            ],
        },
    }


@st.cache_data(ttl=TTL_S)
def saved_views() -> list[dict[str, Any]]:
    """The saved Companies views (ui_view; s10.4 page 5)."""
    from buyerintel.db.models import UiView

    session = get_session()
    try:
        rows = session.scalars(select(UiView).order_by(UiView.id)).all()
    finally:
        session.close()
    return [{"id": v.id, "name": v.name, "filters": dict(v.filters or {})} for v in rows]


@st.cache_data(ttl=TTL_S)
def source_filter_options(limit: int = 200) -> list[str]:
    """The distinct source_record.source values (the Companies page's
    source filter)."""
    from buyerintel.db.models import SourceRecord

    session = get_session()
    try:
        rows = session.scalars(select(SourceRecord.source).distinct().limit(limit)).all()
    finally:
        session.close()
    return sorted(rows)


@st.cache_data(ttl=TTL_S)
def tag_options(limit: int = 200) -> list[str]:
    """The distinct company tags (the Companies page's tags multi-
    select)."""
    from buyerintel.db.models import Company

    session = get_session()
    try:
        rows = session.scalars(select(Company.tags)).all()
    finally:
        session.close()
    tags: set[str] = set()
    for row in rows:
        tags.update(t for t in (row or []) if t)
    return sorted(tags)[:limit]


# -------------------------------------- People / Outreach / Market (p6-p8)


@st.cache_data(ttl=TTL_S)
def people_table(
    filters: dict | None = None, limit: int = PAGE_SIZE, offset: int = 0
) -> dict[str, Any]:
    """The People table (s10.4 page 6): name, company (with its #id - the
    same reference the Companies page's picker uses), title, seniority,
    decision-maker flag, and the channels available (the person's
    contact-point kinds)."""
    from buyerintel.db.models import Company, ContactPoint, Person

    filters = filters or {}
    session = get_session()
    try:
        where = []
        if filters.get("seniority"):
            where.append(Person.seniority == filters["seniority"])
        if filters.get("decision_maker_only"):
            where.append(Person.is_decision_maker.is_(True))
        if filters.get("company_id") is not None:
            where.append(Person.company_id == filters["company_id"])
        total = session.scalar(select(func.count()).select_from(Person).where(*where)) or 0
        people = session.scalars(
            select(Person).where(*where).order_by(Person.id).limit(limit).offset(offset)
        ).all()
        ids = [p_.id for p_ in people]
        kinds: dict[int, set[str]] = {}
        companies: dict[int, tuple[str, str]] = {}
        if ids:
            for owner_id, kind in session.execute(
                select(ContactPoint.owner_id, ContactPoint.kind).where(
                    ContactPoint.owner_type == "person", ContactPoint.owner_id.in_(ids)
                )
            ).all():
                kinds.setdefault(owner_id, set()).add(kind)
        company_ids = [p_.company_id for p_ in people]
        if company_ids:
            for cid, name, display in session.execute(
                select(Company.id, Company.canonical_name, Company.display_name).where(
                    Company.id.in_(company_ids)
                )
            ).all():
                companies[cid] = (name, display)
    finally:
        session.close()
    rows = []
    for p_ in people:
        name, display = companies.get(p_.company_id, (None, None))
        label = display or name or "-"
        rows.append(
            {
                "id": p_.id,
                "name": p_.full_name,
                "company": label,
                "company_ref": f"{label} (#{p_.company_id})",
                "company_id": p_.company_id,
                "title": p_.title or "-",
                "seniority": p_.seniority or "-",
                "decision_maker": bool(p_.is_decision_maker),
                "channels": ", ".join(sorted(kinds.get(p_.id, set()))) or "-",
            }
        )
    return {"rows": rows, "count": int(total)}


@st.cache_data(ttl=TTL_S)
def seniority_options() -> list[str]:
    """The distinct person seniorities (the People page's filter)."""
    from buyerintel.db.models import Person

    session = get_session()
    try:
        rows = session.scalars(select(Person.seniority).distinct()).all()
    finally:
        session.close()
    return sorted({s_ for s_ in rows if s_})


@st.cache_data(ttl=TTL_S)
def company_options() -> list[dict[str, Any]]:
    """The companies for pickers (id + label), sorted by name - the
    People and Outreach pages' company selectboxes (and the prefill)."""
    from buyerintel.db.models import Company

    session = get_session()
    try:
        rows = session.execute(
            select(Company.id, Company.canonical_name, Company.display_name)
        ).all()
    finally:
        session.close()
    out = [{"id": cid, "label": display or name} for cid, name, display in rows]
    return sorted(out, key=lambda r: r["label"].lower())


@st.cache_data(ttl=TTL_S)
def next_action_rows(
    tiers: tuple[int, ...] | None = None, limit: int = 100
) -> list[dict[str, Any]]:
    """The next-action engine's recommendations (s10.4 page 7's log)."""
    from buyerintel.crm.outreach import next_actions

    session = get_session()
    try:
        return next_actions(session, tiers=list(tiers) if tiers else None, limit=limit)
    finally:
        session.close()


@st.cache_data(ttl=TTL_S)
def quotes_table(limit: int = PAGE_SIZE) -> list[dict[str, Any]]:
    """The quotes (s10.4 page 7)."""
    from buyerintel.db.models import Company, Quote

    session = get_session()
    try:
        q_rows = session.execute(
            select(Quote, Company.canonical_name, Company.display_name)
            .join(Company, Company.id == Quote.company_id)
            .order_by(Quote.id.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    return [
        {
            "id": q.id,
            "company": display or cname,
            "date": _cairo_dt(q.date),
            "price": q.price,
            "currency": q.currency,
            "incoterm": q.incoterm,
            "qty": q.qty,
            "status": q.status,
            "products": ", ".join(q.products or []) or "-",
        }
        for q, cname, display in q_rows
    ]


@st.cache_data(ttl=TTL_S)
def samples_table(limit: int = PAGE_SIZE) -> dict[str, Any]:
    """The samples (s10.4 page 7): rows for the st.data_editor (whose
    status column is the edit surface, not a typed id) + the row id
    order the editor's row indexes map to."""
    from buyerintel.db.models import Company, Sample

    session = get_session()
    try:
        s_rows = session.execute(
            select(Sample, Company.canonical_name, Company.display_name)
            .join(Company, Company.id == Sample.company_id)
            .order_by(Sample.id)
            .limit(limit)
        ).all()
    finally:
        session.close()
    rows = [
        {
            "id": s_.id,
            "company": display or cname,
            "date": _cairo_dt(s_.date),
            "status": s_.status or "offered",
            "terms": s_.shipping_terms or "-",
        }
        for s_, cname, display in s_rows
    ]
    return {"rows": rows, "ids": [r["id"] for r in rows]}


@st.cache_data(ttl=TTL_S)
def market_exports(year: str | None) -> list[dict[str, Any]]:
    """Egypt's exports by partner (the Market page's first table)."""
    from buyerintel.market import report

    session = get_session()
    try:
        flows = report.exports_by_partner(session, year=year or None)
    finally:
        session.close()
    return [
        {
            "period": f.period,
            "hs": f.hs,
            "partner": f.partner,
            "value_usd": f.value_usd,
            "qty": f.qty,
            "unit_value": f.unit_value,
        }
        for f in flows
    ]


@st.cache_data(ttl=TTL_S)
def market_imports(hs: str | None) -> list[dict[str, Any]]:
    """Destination imports per HS (EU27 from Egypt)."""
    from buyerintel.market import report

    session = get_session()
    try:
        flows = report.imports_by_year(session, hs=hs or None)
    finally:
        session.close()
    return [
        {
            "period": f.period,
            "hs": f.hs,
            "partner": f.partner,
            "value_usd": f.value_usd,
            "qty": f.qty,
            "unit_value": f.unit_value,
        }
        for f in flows
    ]


@st.cache_data(ttl=TTL_S)
def market_unit_values(year: str | None) -> list[tuple]:
    """Unit values (USD/kg) per period/hs/partner."""
    from buyerintel.market import report

    session = get_session()
    try:
        return report.unit_values(session, year=year or None)
    finally:
        session.close()


@st.cache_data(ttl=TTL_S)
def market_digest() -> dict[str, Any]:
    """The market digest metrics (trade rows, HS codes, latest EUR/USD)."""
    from buyerintel.market import report

    session = get_session()
    try:
        return report.market_digest(session)
    finally:
        session.close()


@st.cache_data(ttl=TTL_S)
def hs_options() -> list[str]:
    """The HS codes with product coverage (the imports filter)."""
    from buyerintel.market import report

    session = get_session()
    try:
        return [code for code, _products in report.hs_products(session)]
    finally:
        session.close()


@st.cache_data(ttl=TTL_S)
def market_signals() -> list[dict[str, Any]]:
    """The demand signals (trends, PubMed, FX, GDELT)."""
    from buyerintel.db.models import MarketSignal

    session = get_session()
    try:
        rows = session.scalars(
            select(MarketSignal).order_by(MarketSignal.source, MarketSignal.subject)
        ).all()
    finally:
        session.close()
    return [
        {"source": r.source, "subject": r.subject, "period": r.period, "value": r.value}
        for r in rows
    ]


@st.cache_data(ttl=TTL_S)
def shipments_table(
    company_id: int | None = None, hs_contains: str = "", limit: int = PAGE_SIZE
) -> list[dict[str, Any]]:
    """The shipments (the Market page's bottom-left table)."""
    from buyerintel.db.models import Company, Shipment

    session = get_session()
    try:
        query = select(Shipment)
        if company_id is not None:
            query = query.where(Shipment.company_id == company_id)
        if hs_contains:
            query = query.where(Shipment.hs_code.ilike(f"%{hs_contains}%"))
        ships = session.scalars(query.order_by(Shipment.date.desc()).limit(limit)).all()
        names: dict[int, str] = {}
        cids = [x.company_id for x in ships if x.company_id is not None]
        if cids:
            for cid, name, display in session.execute(
                select(Company.id, Company.canonical_name, Company.display_name).where(
                    Company.id.in_(cids)
                )
            ).all():
                names[cid] = display or name
    finally:
        session.close()
    return [
        {
            "company": names.get(x.company_id, "-"),
            "date": _cairo_dt(x.date),
            "hs": x.hs_code,
            "qty": x.qty,
            "unit": x.unit,
            "value_usd": x.value_usd,
            "origin": x.origin,
            "dest": x.dest,
            "shipper": x.shipper,
            "consignee": x.consignee,
            "source": x.source,
        }
        for x in ships
    ]


@st.cache_data(ttl=TTL_S)
def forecasts_table(company_id: int | None = None) -> list[dict[str, Any]]:
    """The per-company order forecasts."""
    from buyerintel.db.models import Company, Forecast

    session = get_session()
    try:
        query = select(Forecast)
        if company_id is not None:
            query = query.where(Forecast.company_id == company_id)
        fc = session.scalars(query.order_by(Forecast.company_id)).all()
        names: dict[int, str] = {}
        cids = [x.company_id for x in fc if x.company_id is not None]
        if cids:
            for cid, name, display in session.execute(
                select(Company.id, Company.canonical_name, Company.display_name).where(
                    Company.id.in_(cids)
                )
            ).all():
                names[cid] = display or name
    finally:
        session.close()
    return [
        {
            "company": names.get(x.company_id, "-"),
            "product": x.product_key,
            "n_shipments": x.n_shipments,
            "window": f"{x.window_start} - {x.window_end}",
            "qty": f"{x.qty_min} - {x.qty_max}",
            "value": f"${x.value_min_usd} - ${x.value_max_usd}",
            "unit_value": x.unit_value_usd,
            "uv_source": x.uv_source,
            "confidence": x.confidence,
        }
        for x in fc
    ]


# ------------------------------------------------- System page (10.4 p9)


def _last_run_cairo(last_run) -> str:
    """list_jobs' last_run is an isoformat string (naive UTC); '-' for
    None/unparseable."""
    if not last_run:
        return "-"
    from datetime import datetime

    from buyerintel.timeutil import to_local

    try:
        dt = last_run if isinstance(last_run, datetime) else datetime.fromisoformat(str(last_run))
    except ValueError:
        return str(last_run)
    return to_local(dt).strftime("%Y-%m-%d %H:%M")


@st.cache_data(ttl=TTL_S)
def work_items_table(
    filters: dict | None = None, limit: int = 200, offset: int = 0
) -> dict[str, Any]:
    """The filterable work_item explorer (the System page's Queue tab):
    filters job_type and status, newest first, with the attempts, the
    error and the Cairo timestamps."""
    from buyerintel.db.models import WorkItem

    filters = filters or {}
    session = get_session()
    try:
        where = []
        if filters.get("job_type"):
            where.append(WorkItem.job_type == filters["job_type"])
        if filters.get("status"):
            where.append(WorkItem.status == filters["status"])
        total = session.scalar(select(func.count()).select_from(WorkItem).where(*where)) or 0
        items = session.scalars(
            select(WorkItem).where(*where).order_by(WorkItem.id.desc()).limit(limit).offset(offset)
        ).all()
    finally:
        session.close()
    rows = [
        {
            "id": w.id,
            "job_type": w.job_type,
            "entity": f"{w.entity_type}#{w.entity_id}" if w.entity_type else "-",
            "status": w.status,
            "attempts": w.attempts,
            "error": (w.error or "")[:80],
            "run_after": _cairo_dt(w.run_after),
        }
        for w in items
    ]
    return {"rows": rows, "count": int(total)}


@st.cache_data(ttl=TTL_S)
def work_type_options() -> list[str]:
    """The distinct work_item job types (the Queue tab's filter)."""
    from buyerintel.db.models import WorkItem

    session = get_session()
    try:
        rows = session.scalars(select(WorkItem.job_type).distinct()).all()
    finally:
        session.close()
    return sorted(r for r in rows if r)


@st.cache_data(ttl=TTL_S)
def scheduler_jobs() -> list[dict[str, Any]]:
    """The scheduler jobs (sched.runner.list_jobs) + the NEXT FIRE of
    each cron in UTC and in Cairo time (s10.4 page 9)."""

    from apscheduler.triggers.cron import CronTrigger

    from buyerintel.db.models import Job
    from buyerintel.sched.runner import list_jobs
    from buyerintel.timeutil import to_local, utcnow

    session = get_session()
    try:
        jobs = list_jobs(session)
        crons = dict(session.execute(select(Job.job_id, Job.cron)).all())
    finally:
        session.close()
    now = utcnow()
    out = []
    for j in jobs:
        next_utc = next_cairo = None
        cron = j.get("cron") or crons.get(j["job_id"])
        if cron:
            try:
                trigger = CronTrigger.from_crontab(cron, timezone=UTC)
                fire = trigger.get_next_fire_time(None, now)
                if fire is not None:
                    next_utc = fire.strftime("%Y-%m-%d %H:%M UTC")
                    next_cairo = to_local(fire).strftime("%Y-%m-%d %H:%M")
            except ValueError:
                next_utc = next_cairo = None
        out.append(
            {
                "job_id": j["job_id"],
                "cron": cron or "-",
                "enabled": bool(j["enabled"]),
                "retries": j.get("retries"),
                "task": j.get("task") or "-",
                "last_run": j.get("last_run"),
                "last_run_cairo": _last_run_cairo(j.get("last_run")),
                "last_status": j.get("last_status") or "-",
                "next_run_utc": next_utc,
                "next_run_cairo": next_cairo,
            }
        )
    return out


@st.cache_data(ttl=TTL_S)
def audit_log_table(
    filters: dict | None = None, limit: int = 200, offset: int = 0
) -> dict[str, Any]:
    """The audit_log, READ-ONLY, with table/source filters (the System
    page's Audit tab)."""
    from buyerintel.db.models import AuditLog

    filters = filters or {}
    session = get_session()
    try:
        where = []
        if filters.get("table_name"):
            where.append(AuditLog.table_name == filters["table_name"])
        if filters.get("source"):
            where.append(AuditLog.source == filters["source"])
        total = session.scalar(select(func.count()).select_from(AuditLog).where(*where)) or 0
        rows = session.scalars(
            select(AuditLog).where(*where).order_by(AuditLog.id.desc()).limit(limit).offset(offset)
        ).all()
    finally:
        session.close()
    out = [
        {
            "id": r.id,
            "ts": _cairo_dt(r.ts),
            "table": r.table_name,
            "row": r.row_id or "-",
            "field": r.field,
            "old": r.old_value or "-",
            "new": r.new_value or "-",
            "source": r.source or "-",
        }
        for r in rows
    ]
    return {"rows": out, "count": int(total)}


@st.cache_data(ttl=TTL_S)
def audit_table_options() -> list[str]:
    """The distinct audited table names (the Audit tab's filter)."""
    from buyerintel.db.models import AuditLog

    session = get_session()
    try:
        rows = session.scalars(select(AuditLog.table_name).distinct()).all()
    finally:
        session.close()
    return sorted(r for r in rows if r)


@st.cache_data(ttl=TTL_S)
def log_tail(lines: int = 200) -> list[str]:
    """The last N lines of data/logs/buyerintel.log (the System page's
    Logs tab); an empty list when the file does not exist yet."""
    from buyerintel.logging_setup import LOG_FILE

    try:
        content = LOG_FILE.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return content.splitlines()[-lines:]


@st.cache_data(ttl=TTL_S)
def database_info() -> dict[str, Any]:
    """The Database tab: the alembic revision and a row count per table
    (the table names come from the database itself)."""
    from sqlalchemy import inspect as sa_inspect
    from sqlalchemy import text

    from buyerintel.config import load_settings
    from buyerintel.db.engine import current_revision, get_engine

    url = load_settings().db_url
    engine = get_engine(url)
    revision = current_revision(url)
    inspector = sa_inspect(engine)
    tables = []
    with engine.connect() as conn:
        for name in sorted(inspector.get_table_names()):
            if name == "alembic_version":
                continue
            try:
                n = conn.execute(text(f'SELECT COUNT(*) FROM "{name}"')).scalar()
            except Exception:
                n = None
            tables.append((name, int(n) if n is not None else None))
    return {"revision": revision, "tables": tables}


@st.cache_data(ttl=TTL_S)
def canary_results() -> dict[str, Any] | None:
    """The last canary report (data/canary.json, written by
    `buyerintel canary`); None when the canary never ran."""
    from buyerintel.sources.canary import load_report

    return load_report()


# ===================================================== the Access tab (13.3)

BREAKER_PATH = "data/access_breaker.json"   # the client's persisted opens


@st.cache_data(ttl=TTL_S)
def access_rung_rows() -> list[dict[str, Any]]:
    """Per rung 1-6: the attempts/successes/challenges/solves from the
    RECORDED access_attempt rows (the tab never probes the live web -
    the 'Run self-test' button does that as a job; DECISIONS M10.9.2)."""
    from buyerintel.access.stats import access_stats

    session = get_session()
    try:
        rows = access_stats(session, days=7)
    finally:
        session.close()
    by_rung: dict[int, dict[str, int]] = {
        r: {"attempts": 0, "successes": 0, "challenges": 0, "solves": 0,
            "bytes": 0}
        for r in range(1, 7)
    }
    for r in rows:
        bucket = by_rung.get(r["rung"])
        if bucket is None:
            continue
        for k in list(bucket):
            bucket[k] += int(r.get(k) or 0)
    return [{"rung": rung, **counts} for rung, counts in by_rung.items()]


@st.cache_data(ttl=TTL_S)
def access_proxy_pool() -> list[dict[str, Any]]:
    """The proxy pool (13.3): id, masked display, kind, country, status,
    success rate, latency, bytes used this month against its budget,
    and the hosts it is cooling for."""

    from buyerintel.timeutil import utcnow

    session = get_session()
    try:
        proxies = session.scalars(select(Proxy).order_by(Proxy.id)).all()
        now = utcnow().replace(tzinfo=None)
        month_start = now.replace(day=1, hour=0, minute=0, second=0,
                                  microsecond=0)
        bytes_by_proxy: dict[int, int] = {}
        for pid, n in session.execute(
            select(AccessAttempt.proxy_id, func.sum(AccessAttempt.bytes))
            .where(AccessAttempt.ts >= month_start,
                   AccessAttempt.proxy_id.is_not(None))
            .group_by(AccessAttempt.proxy_id)
        ).all():
            bytes_by_proxy[pid] = int(n or 0)
        cooling: dict[int, list[str]] = {}
        for state in session.scalars(
            select(ProxyHostState).where(
                ProxyHostState.cooling_until.is_not(None),
                ProxyHostState.cooling_until > now)
        ).all():
            cooling.setdefault(state.proxy_id, []).append(state.host or "")
    finally:
        session.close()

    # the budgets (config/access.yaml proxies.budgets: {tag: mb_per_month})
    budgets: dict[str, int] = {}
    try:
        from buyerintel.access.config import load_access_config

        raw = load_access_config().proxies.budgets or {}
        for tag, b in raw.items():
            mb = getattr(b, "mb_per_month", None)
            if mb is not None:
                budgets[tag] = int(mb)
    except Exception:  # noqa: BLE001 - no budgets = no caps shown
        budgets = {}

    out = []
    for p in proxies:
        tags = p.tags or {}
        budget_key = tags.get("budget") or (
            "webshare" if (tags.get("source") == "webshare"
                           or p.source == "webshare") else None)
        budget_mb = budgets.get(budget_key) if budget_key else None
        used_bytes = bytes_by_proxy.get(p.id, 0)
        out.append({
            "id": p.id,
            "display": p.display or p.url_hash[:12],
            "kind": p.kind or "unknown",
            "country": p.country or "-",
            "status": p.status or "unknown",
            "success_rate": p.success_ema,
            "latency_ms": p.latency_ms_ema,
            "bytes_month_mb": round(used_bytes / (1024 * 1024), 1),
            "budget_mb": budget_mb,
            "cooling_hosts": sorted(h for h in cooling.get(p.id, []) if h),
        })
    return out


@st.cache_data(ttl=TTL_S)
def access_profiles() -> dict[str, int]:
    """The fingerprint profiles (13.3): count, retired, blocks."""
    from buyerintel.db.models import FingerprintProfile

    session = get_session()
    try:
        total = session.scalar(
            select(func.count()).select_from(FingerprintProfile)) or 0
        retired = session.scalar(
            select(func.count()).select_from(FingerprintProfile)
            .where(FingerprintProfile.retired.is_(True))) or 0
        blocks = session.scalar(
            select(func.coalesce(func.sum(FingerprintProfile.blocks), 0))
        ) or 0
    finally:
        session.close()
    return {"total": int(total), "active": int(total) - int(retired),
            "retired": int(retired), "blocks": int(blocks)}


@st.cache_data(ttl=TTL_S)
def access_solver_quota() -> list[dict[str, Any]]:
    """The solver quota (13.3): used and left today and this month, the
    bad-answer rate (reported_bad / ok, the month) and whether demoted -
    the ledger's windows via access.selftest.quota_rows."""
    from buyerintel.access.ledger import solves_month
    from buyerintel.access.selftest import quota_rows

    session = get_session()
    try:
        rows = quota_rows(session)
        for r in rows:
            provider = r["provider"]
            bad = 0
            ok_n = 0
            if provider and provider != "-":
                from buyerintel.db.models import CaptchaSolve

                for ok_val, is_bad, n in session.execute(
                    select(CaptchaSolve.ok, CaptchaSolve.reported_bad,
                           func.count())
                    .where(CaptchaSolve.provider == provider,
                           CaptchaSolve.ts >= _month_start())
                    .group_by(CaptchaSolve.ok, CaptchaSolve.reported_bad)
                ).all():
                    if ok_val and not is_bad:
                        ok_n += int(n)
                    if is_bad:
                        bad += int(n)
                total_month = int(solves_month(session, provider))
            else:
                total_month = 0
            r["bad_rate"] = (bad / total_month) if total_month else 0.0
    finally:
        session.close()
    return rows


def _month_start() -> Any:
    """The UTC calendar month's start (the ledger's month window)."""
    from buyerintel.timeutil import utcnow

    now = utcnow()
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@st.cache_data(ttl=TTL_S)
def access_breakers(*, path: str | None = None) -> list[dict[str, Any]]:
    """The OPEN breakers per (exit, host) with their open-until (13.3),
    read from the client's persisted state (M10.9.2)."""
    from buyerintel.access.client import load_breaker_state

    state = load_breaker_state(path or BREAKER_PATH)
    rows = []
    for key, until in sorted(state.items()):
        exit_s, _, host = key.partition("|")
        try:
            dt = datetime.fromisoformat(str(until))
        except ValueError:
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        rows.append({"exit": exit_s, "host": host, "open_until": dt})
    return rows


@st.cache_data(ttl=TTL_S)
def access_pacing(*, state_path: str | None = None) -> list[dict[str, Any]]:
    """The adaptive pacing per (exit, host class): the starting delay
    (the table row's midpoint), the current delay (x the learned
    multiplier) - the 'system learning' view of 17.5 (M10.A.7)."""
    from buyerintel.access.config import load_access_config
    from buyerintel.access.pacing import DEFAULT_STATE, Pacer

    pacer = Pacer(load_access_config().pacing,
                  state_path=state_path or DEFAULT_STATE)
    rows = []
    for key, entry in sorted((pacer.state or {}).items()):
        if not isinstance(entry, dict) or "multiplier" not in entry:
            continue
        exit_s, _, host_class = str(key).partition("|")
        rows.append({
            "exit": exit_s, "host class": host_class,
            "starting": pacer.starting_interval(host_class),
            "current": pacer.current_interval(exit_s, host_class),
            "multiplier": float(entry.get("multiplier", 1.0)),
            "clean streak": int(entry.get("clean", 0)),
        })
    return rows


@st.cache_data(ttl=TTL_S)
def maps_plan_progress() -> list[dict[str, Any]]:
    """The Maps plan's progress per country (17.7, M10.A.9): the
    MAPS_SEARCH work_items grouped by the payload's country (done /
    queued-running / failed / total)."""
    from buyerintel.geo.plan import plan_progress

    session = get_session()
    try:
        return plan_progress(session)
    finally:
        session.close()


@st.cache_data(ttl=TTL_S)
def access_attempts(limit: int = 50) -> list[dict[str, Any]]:
    """The last `limit` access attempts with outcome and challenge
    (13.3's 'the last 50 attempts')."""
    from datetime import UTC

    from buyerintel.timeutil import to_local

    session = get_session()
    try:
        rows = session.scalars(
            select(AccessAttempt).order_by(AccessAttempt.ts.desc(),
                                           AccessAttempt.id.desc())
            .limit(limit)
        ).all()
    finally:
        session.close()
    out = []
    for a in rows:
        ts = a.ts
        if ts is not None and ts.tzinfo is None:
            ts = ts.replace(tzinfo=UTC)
        out.append({
            "id": a.id,
            "ts_display": to_local(ts).strftime("%Y-%m-%d %H:%M")
            if ts is not None else "-",
            "host": a.host or "-",
            "host_class": a.host_class or "-",
            "rung": a.rung,
            "outcome": a.outcome or "-",
            "http_status": a.http_status,
            "ms": a.ms,
            "challenge": a.challenge,
            "solver": a.solver,
        })
    return out


@st.cache_data(ttl=TTL_S)
def access_engine_table() -> list[dict[str, Any]]:
    """The engine table (13.3): enabled, status, verified, last capture
    (the newest saved fixture's mtime), last result (the latest
    search_run's verdict)."""
    from buyerintel.config import PROJECT_ROOT, load_yaml
    from buyerintel.search.adapters import ADAPTER_CLASSES, VERIFIED

    engines = (load_yaml("engines.yaml") or {}).get("engines") or {}
    session = get_session()
    try:
        latest: dict[str, bool] = {}
        for engine, ok in session.execute(
            select(SearchRun.engine, SearchRun.ok)
            .order_by(SearchRun.id.desc())
        ).all():
            if engine not in latest:
                latest[engine] = bool(ok)
    finally:
        session.close()

    fixtures_root = PROJECT_ROOT / "tests" / "fixtures" / "search"
    out = []
    for name in sorted(ADAPTER_CLASSES):
        cfg = engines.get(name) or {}
        # the last capture: the newest fixture file for the engine
        last_capture = "-"
        last_capture_reason = "no fixture yet (R3)"
        newest = None
        for candidate in (fixtures_root / f"{name}.html",
                          fixtures_root / "live" / name):
            if candidate.is_dir():
                files = sorted(candidate.glob("*.html"),
                               key=lambda p: p.stat().st_mtime)
                newest = files[-1] if files else None
                if newest is not None:
                    break
            elif candidate.is_file():
                newest = candidate
                break
        if newest is not None:
            from datetime import datetime as _dt

            last_capture = _dt.fromtimestamp(
                newest.stat().st_mtime, UTC).strftime("%Y-%m-%d %H:%M")
            last_capture_reason = newest.name
        out.append({
            "engine": name,
            "enabled": bool(cfg.get("enabled")),
            "status": "ok" if name in VERIFIED else "parser_pending",
            "verified": "live" if name in VERIFIED else "unverified",
            "last_capture": last_capture,
            "last_capture_reason": last_capture_reason,
            "last_result": ("ok" if latest.get(name)
                            else ("failed" if name in latest else "-")),
        })
    return out


# ====================================================== the SUNAT page (M10.9.27)

SUNAT_MAP_PATH = Path("data/sunat_availability.json")


@st.cache_data(ttl=TTL_S)
def sunat_availability() -> dict | None:
    """The last availability sweep's report (data/sunat_availability
    .json, written by the sweep); None when it never ran. The page
    renders None honestly ('no map yet')."""
    if not SUNAT_MAP_PATH.is_file():
        return None
    try:
        return json.loads(SUNAT_MAP_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
