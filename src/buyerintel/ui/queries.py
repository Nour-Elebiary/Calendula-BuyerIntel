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

from typing import Any

import streamlit as st
from sqlalchemy import func, select

from buyerintel.db.engine import get_session
from buyerintel.db.models import Source, WorkerHeartbeat, WorkItem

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
    "Discover": ("SOURCE_SEED", "SEARCH_RUN", "EXPO_REFRESH"),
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
    return {
        "dead_jobs": int(dead),
        "failing_sources": [
            {"id": s.id, "name": s.name or s.host or s.url, "url": s.url} for s in failing
        ],
        "blocked_engines": sorted(e for e, ok in engines.items() if not ok),
        "canary_failures": [],  # the canary has no implementation yet
        "stale_worker": stale,
    }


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
        out.append(
            {
                "engine": name,
                "enabled": bool(cfg.get("enabled")),
                "best_for": cfg.get("best_for") or "",
                "last_ok": ok,
            }
        )
    return out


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
