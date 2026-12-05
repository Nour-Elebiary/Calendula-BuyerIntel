"""Scheduler task registry (spec section 17).

Each task is a dotted-path importable callable ``task(session, **params)``
returning a short summary string. Failures NEVER crash the scheduler: the
runner catches, records JobRun(status=error) and honors the retry count.
"""

from __future__ import annotations

from collections.abc import Callable

from sqlalchemy.orm import Session

TASKS: dict[str, Callable[..., str]] = {}


def register_task(name: str, fn: Callable[..., str] | None = None) -> Callable:
    """Register (or replace) a task by name; usable as a decorator."""
    if fn is not None:
        TASKS[name] = fn
        return fn

    def deco(inner: Callable[..., str]) -> Callable[..., str]:
        TASKS[name] = inner
        return inner

    return deco


def _safe(label: str, fn: Callable[[], object]) -> str:
    try:
        result = fn()
        return f"{label}: {result}"
    except Exception as exc:  # noqa: BLE001 - a degraded source is not fatal
        return f"{label}: DEGRADED ({str(exc)[:120]})"


# ------------------------------------------------------- the typical jobs
@register_task("market_refresh")
def market_refresh(session: Session, **params) -> str:
    """Comtrade + Comext + signals + FX refresh (spec 17 typical jobs)."""
    from buyerintel.market import comext, comtrade, signals

    parts = [
        _safe("comtrade", lambda: str(comtrade.fetch_comtrade(session))),
        _safe("comext", lambda: str(comext.fetch_comext(session))),
        _safe("signals", lambda: str(signals.fetch_signals(session, include_trends=True))),
        _safe("fx", lambda: str(signals.fetch_fx_rates(session))),
    ]
    session.commit()
    return " | ".join(parts)


@register_task("pipeline_sweep")
def pipeline_sweep(session: Session, **params) -> str:
    """Enqueue ENRICH_LIGHT / SCORE / PEOPLE for companies whose
    company_stage rows are pending, capped at 500 per run (s6.4,
    task M9.4.5; replaces enrich_queue). PEOPLE only for tiers 1-2
    (s6.3: the job itself skips tier 3 / no tier)."""
    from sqlalchemy import select

    from buyerintel.db.models import Company, CompanyStage
    from buyerintel.pipeline.jobs.door_a import _priority
    from buyerintel.pipeline.queue import enqueue

    limit = int(params.get("limit", 500))
    pending = session.scalars(select(CompanyStage).where(CompanyStage.status == "pending")).all()
    companies = session.scalars(select(Company).order_by(Company.id)).all()
    stage_by_company: dict[int, set[str]] = {}
    for row in pending:
        stage_by_company.setdefault(row.company_id, set()).add(row.stage)

    enqueued = 0
    for company in companies[:limit]:
        stages = stage_by_company.get(company.id) or set()
        tier = company.tier
        if "light" in stages:
            if (
                enqueue(
                    session,
                    "ENRICH_LIGHT",
                    entity_type="company",
                    entity_id=company.id,
                    priority=_priority(50, company),
                    dedupe_key=f"company:{company.id}",
                )
                is not None
            ):
                enqueued += 1
        if "score" in stages:
            if (
                enqueue(
                    session,
                    "SCORE",
                    entity_type="company",
                    entity_id=company.id,
                    priority=_priority(70, company),
                    dedupe_key=f"company:{company.id}",
                )
                is not None
            ):
                enqueued += 1
        if "people" in stages and tier in (1, 2):
            if (
                enqueue(
                    session,
                    "PEOPLE",
                    entity_type="company",
                    entity_id=company.id,
                    payload={"deep": tier == 1},
                    priority=_priority(45, company),
                    dedupe_key=f"company:{company.id}",
                )
                is not None
            ):
                enqueued += 1
    session.commit()
    return f"enqueued={enqueued} cap={limit}"


@register_task("dedupe_sweep")
def dedupe_sweep(session: Session, **params) -> str:
    from buyerintel.resolve.dedupe import sweep

    result = sweep(session)
    session.commit()
    return str(result)


@register_task("score_recompute")
def score_recompute(session: Session, **params) -> str:
    """Re-score every active company (tiers, weights)."""
    from sqlalchemy import select

    from buyerintel.db.models import Company
    from buyerintel.score.scoring import score_company

    companies = session.scalars(select(Company).where(Company.state == "active")).all()
    for company in companies:
        score_company(session, company)
    session.commit()
    return f"scored={len(companies)}"


@register_task("forecast_refresh")
def forecast_refresh(session: Session, **params) -> str:
    from buyerintel.forecast import forecast_all

    rows = forecast_all(session)
    session.commit()
    return f"forecasts={len(rows)}"


@register_task("content_suggestions")
def content_suggestions(session: Session, **params) -> str:
    """Draft posts for trending herbs + refresh the send/skip suggestions."""
    from buyerintel.crm import content as content_mod

    drafts = content_mod.draft_for_trends(session)
    session.commit()
    items = session.scalars(select_content()).all()
    n_sug = 0
    for item in items:
        n_sug += len(content_mod.suggest_recipients(session, item))
    session.commit()
    return f"new_drafts={len(drafts)} suggestions={n_sug}"


def select_content():
    from sqlalchemy import select

    from buyerintel.db.models import ContentItem

    return select(ContentItem)


@register_task("archive_sweep")
def archive_sweep(session: Session, **params) -> str:
    """Archive.org snapshots for companies missing a recent one."""
    from datetime import timedelta

    from sqlalchemy import select

    from buyerintel.db.models import ArchiveSnapshot, Company
    from buyerintel.enrich.osint import store_archive
    from buyerintel.timeutil import as_utc, utcnow

    cutoff = utcnow() - timedelta(days=180)
    done = skipped = 0
    for company in session.scalars(select(Company)).all():
        if not company.domain:
            continue
        latest = session.scalar(
            select(ArchiveSnapshot.timestamp)
            .where(ArchiveSnapshot.url.like(f"%{company.domain}%"))
            .order_by(ArchiveSnapshot.timestamp.desc())
            .limit(1)
        )
        if latest is not None and as_utc(latest) > cutoff:
            skipped += 1
            continue
        _safe(f"{company.canonical_name}", lambda company=company: store_archive(company.domain))
        done += 1
        session.commit()
    return f"swept={done} fresh={skipped}"


@register_task("expo_refresh_enqueue")
def expo_refresh_enqueue(session: Session, **params) -> str:
    """Enqueue one EXPO_REFRESH per expo whose s7.6 check window has
    elapsed (replaces the old workbook-ingest expo_refresh). The expo
    table has no next_check_at column (s4.3), so the window is DERIVED:
    next_start within 120 days -> 7 days, later -> 30 days, past -> 90
    days (config sources.yaml expo_check_days); no dates -> the 30-day
    default cadence. An expo never checked is always due."""
    from datetime import timedelta

    from sqlalchemy import select

    from buyerintel.db.models import Expo
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.sources.config import load_sources_config
    from buyerintel.timeutil import as_utc, utcnow

    now = as_utc(params.get("now") or utcnow())
    today = now.date()
    days = load_sources_config().expo_check_days
    due = 0
    for expo in session.scalars(select(Expo)).all():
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
        if checked is not None and now < checked + timedelta(days=window):
            continue
        if (
            enqueue(
                session,
                "EXPO_REFRESH",
                entity_type="expo",
                entity_id=expo.id,
                payload={},
                priority=60,
                dedupe_key=f"expo:{expo.id}",
            )
            is not None
        ):
            due += 1
    session.commit()
    return f"due={due}"


@register_task("source_refresh")
def source_refresh(session: Session, **params) -> str:
    """Weekly: enqueue MINE_SOURCE for ACTIVE sources whose
    next_check_at <= now (s6.4). Sources without a next_check_at are
    never due."""
    from sqlalchemy import select

    from buyerintel.db.models import Source
    from buyerintel.pipeline.queue import enqueue
    from buyerintel.timeutil import as_utc, utcnow

    now = as_utc(params.get("now") or utcnow())
    enqueued = 0
    for source in session.scalars(select(Source).where(Source.status == "active")).all():
        if source.next_check_at is None:
            continue
        if as_utc(source.next_check_at) > now:
            continue
        if (
            enqueue(
                session,
                "MINE_SOURCE",
                entity_type="source",
                entity_id=source.id,
                payload={},
                priority=60,
                dedupe_key=f"source:{source.id}",
            )
            is not None
        ):
            enqueued += 1
    session.commit()
    return f"enqueued={enqueued}"


@register_task("backup")
def backup(session: Session, **params) -> str:
    """Nightly (M9.7.2, s10.4 page 9): copy the database with
    sqlite3.Connection.backup into data/backups/YYYYMMDD-HHMM.db, keep
    the newest 14.

    The ONE task that acts instead of enqueueing (the M9.4.5 rule is
    about the pipeline jobs): the backup must happen on the scheduler
    host - it is a file copy of the local sqlite file, not queue work.
    Runs outside the session (own connections); no dirty state.
    """
    from buyerintel.config import load_settings
    from buyerintel.db.engine import backup_database

    target = backup_database(load_settings().db_url)
    return f"backup written: {target}"


# ------------------------------------------------- M10 access-layer tasks
@register_task("proxy_health")
def proxy_health(session: Session, **params) -> str:
    """Every health.interval_s (05_M10 13.2): enqueue PROXY_HEALTH - the
    sweep job runs proxy_health.check_all. ONLY enqueues (04_M9 6.4); the
    dedupe key keeps a queued-but-unclaimed sweep from duplicating."""
    from buyerintel.pipeline.queue import enqueue

    if enqueue(session, "PROXY_HEALTH", payload={},
               dedupe_key="PROXY_HEALTH") is None:
        return "skipped (a sweep is already queued)"
    session.commit()
    return "enqueued=1"


@register_task("proxy_refresh")
def proxy_refresh(session: Session, **params) -> str:
    """Daily (05_M10 13.2): enqueue PROXY_REFRESH - the job re-reads the
    proxy files, syncs the gateways and fetches the public lists. ONLY
    enqueues (04_M9 6.4); the dedupe key keeps a queued-but-unclaimed
    refresh from duplicating."""
    from buyerintel.pipeline.queue import enqueue

    if enqueue(session, "PROXY_REFRESH", payload={},
               dedupe_key="PROXY_REFRESH") is None:
        return "skipped (a refresh is already queued)"
    session.commit()
    return "enqueued=1"


@register_task("proxy_sync_webshare")
def proxy_sync_webshare(session: Session, **params) -> str:
    """Daily (17.4, task M10.A.4): enqueue PROXY_SYNC_WEBSHARE - the
    job re-fetches Webshare's valid proxies and rewrites
    data/proxies.webshare.txt. ONLY enqueues (04_M9 6.4); the dedupe
    key keeps a queued-but-unclaimed sync from duplicating."""
    from buyerintel.pipeline.queue import enqueue

    if enqueue(session, "PROXY_SYNC_WEBSHARE", payload={},
               dedupe_key="PROXY_SYNC_WEBSHARE") is None:
        return "skipped (a webshare sync is already queued)"
    session.commit()
    return "enqueued=1"


@register_task("access_prune")
def access_prune(session: Session, **params) -> str:
    """Daily (05_M10 13.2, task M10.9.3): enqueue ACCESS_PRUNE - the
    job deletes the access_attempt rows older than 30 days and the
    expired session_state rows. ONLY enqueues (04_M9 6.4); the dedupe
    key keeps a queued-but-unclaimed prune from duplicating."""
    from buyerintel.pipeline.queue import enqueue

    if enqueue(session, "ACCESS_PRUNE", payload={},
               dedupe_key="ACCESS_PRUNE") is None:
        return "skipped (a prune is already queued)"
    session.commit()
    return "enqueued=1"


@register_task("engine_selftest")
def engine_selftest(session: Session, **params) -> str:
    """Weekly (05_M10 13.2, task M10.9.3): enqueue ACCESS_SELFTEST with
    engines=true - the rung probes plus the engines' rows. ONLY
    enqueues (04_M9 6.4); the dedupe key keeps a queued-but-unclaimed
    self-test from duplicating."""
    from buyerintel.pipeline.queue import enqueue

    if enqueue(session, "ACCESS_SELFTEST", payload={"engines": True},
               dedupe_key="ACCESS_SELFTEST") is None:
        return "skipped (a self-test is already queued)"
    session.commit()
    return "enqueued=1"

@register_task("maintenance")
def maintenance(session: Session, **params) -> str:
    """M10.A.12: the daily data-size check (the 5 GB warning with the
    biggest folders - a Windows notification when over, the notify
    script's own 3/day limit applies) + on MONDAYS the weekly
    scrapling install (idempotent) and the updates-available list
    (read-only, never applied). The report persists to
    data/maintenance_report.json - the UI's Maintenance tab reads the
    FILE, never PyPI on render."""
    import subprocess as sp
    import sys

    from buyerintel.system import maintenance as m

    weekly = params.get("install_browsers")
    if weekly is None:
        from buyerintel.timeutil import utcnow as _u

        weekly = _u().weekday() == 0        # the weekly pass on Mondays
    report = m.run_maintenance(
        install_browsers=bool(weekly),
        report_path=params.get("report_path"))
    if report["size"]["over"]:
        notify = m.PROJECT_ROOT / "scripts" / "notify.ps1"
        if notify.is_file():
            try:
                sp.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy",
                     "Bypass", "-File", str(notify),
                     "-Message",
                     f"BuyerIntel data folder {report['size']['total_human']} "
                     "exceeds the budget - see the System page's "
                     "Maintenance tab"],
                    creationflags=(sp.CREATE_NO_WINDOW
                                   if sys.platform == "win32" else 0),
                    start_new_session=(sys.platform != "win32"))
            except OSError:
                pass
    return m.maintenance_summary(report)


@register_task("maps_autoplan")
def maps_autoplan(session: Session, **params) -> str:
    """Nightly (17.7, M10.A.9): the auto plan - choose the countries
    (tier counts, then trade value, then personas targets), expand
    the tiles, skip those searched within refresh_days, enqueue at
    most maps_auto.nightly_searches (default 30) MAPS_SEARCH jobs -
    steady progress within pacing. The handlers are M10.8.5's; the
    jobs sit honest on the queue until then (DECISIONS M10.9.3)."""
    from buyerintel.geo.plan import expand_plan, maps_auto_config

    cfg = maps_auto_config()
    out = expand_plan(
        session, top_n=cfg["countries"], nightly=cfg["nightly_searches"],
        refresh_days=cfg["refresh_days"], min_pop=cfg["min_pop"],
        cell_span_deg=cfg["cell_span_deg"])
    pending = (",".join(out["pending_geo_sync"]) or "-")
    return (f"countries={','.join(out['countries']) or '-'} "
            f"tiles={out['tiles']} skipped={out['recent_skipped']} "
            f"enqueued={out['enqueued']} pending_geo_sync={pending}")


@register_task("sunat_availability")
def sunat_availability(session: Session, **params) -> str:
    """Weekly (M10.9.24): the FULL-catalog SUNAT availability sweep -
    every partida in hs_codes.yaml (the 42-product company profile's
    list) x ~the last year in 30-day windows, through the tc=5
    DEDICATED partida view (the LIVE FIND: tc=14 answers 0 rows for
    partida searches). The map lands in data/sunat_availability
    .json/.md. POLITE (1.2 s between consultas - ~290 consultas, a
    few minutes); a failed consulta is recorded, never invented."""
    from buyerintel.shipments.sunat_probe import probe_availability

    report = probe_availability(
        months=int(params.get("months", 13)),
        all_codes=bool(params.get("all_codes", True)))
    return (f"{report['queries']} consultas; states={report['states']}; "
            f"{sum(1 for i in report['partidas'].values() if i['total_duas'])} "
            f"partidas with rows")
